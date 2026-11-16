from __future__ import annotations

import hashlib
from .local_data_path import local_data_path
import json
import math
import os
import re
import shutil
import stat
import struct
import threading
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .audio import resolve_ffmpeg
from .preview_cancellation import run_ffmpeg
from .reference_preparation import _copy_source, _identity, _is_link, _OwnedDirectory, _source_path
from .request_context import checkpoint, commit


PREVIEW_POLICY = "reference-first-stream-stereo-48000-pcm16-listening-ffmpeg-v1"
SAMPLE_RATE = 48000
MAX_FRAMES = 3600 * SAMPLE_RATE
MAX_WAV_BYTES = (MAX_FRAMES + 1) * 4 + 4096
MAX_METADATA_BYTES = 65536
BLOCK_BYTES = 65536
DEMUXERS = {".wav": "wav", ".mp3": "mp3", ".flac": "flac",
            ".aif": "aiff", ".aiff": "aiff", ".ogg": "ogg"}


class _CheckpointAdapter:
    def is_set(self):
        checkpoint()
        return False


def _same_file(left, right):
    return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)


def _regular(path, limit):
    info = path.lstat()
    if (_is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or not 0 < info.st_size <= limit):
        raise ValueError("Reference preview requires bounded regular files without links")
    return info


@contextmanager
def _read_regular(path, limit):
    before = _regular(path, limit)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if _identity(os.fstat(stream.fileno())) != _identity(before):
            raise ValueError("Reference preview file identity changed before reading")
        yield stream
        if (_identity(os.fstat(stream.fileno())) != _identity(before)
                or _identity(_regular(path, limit)) != _identity(before)):
            raise ValueError("Reference preview file identity changed while reading")


def _hash_stream(stream):
    digest = hashlib.sha256()
    stream.seek(0)
    while True:
        checkpoint()
        block = stream.read(BLOCK_BYTES)
        if not block:
            return digest.hexdigest()
        digest.update(block)


def _decoder_identity(ffmpeg):
    parts = []
    for path in [ffmpeg, *sorted(ffmpeg.parent.glob("*.dll"))]:
        with _read_regular(path, 1024**3) as stream:
            parts.append((str(path), _hash_stream(stream)))
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()


class _DirectoryGuard:
    def __init__(self, path):
        self.identities = {}
        for directory in reversed((path, *path.parents)):
            if directory.resolve() != directory:
                raise ValueError("Reference preview directory must not traverse links")
            directory.mkdir(exist_ok=True)
            info = directory.lstat()
            if _is_link(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError("Reference preview requires an owned regular directory")
            self.identities[directory] = info
        self.check()

    def check(self):
        for path, identity in self.identities.items():
            current = path.lstat()
            if (_is_link(current) or not stat.S_ISDIR(current.st_mode)
                    or not _same_file(current, identity) or path.resolve() != path):
                raise ValueError("Reference preview refused a replaced owned directory")


class _Staging(_OwnedDirectory):
    def __init__(self, root, guard):
        guard.check()
        self.guard = guard
        self.root = root
        self.path = root / (".stage-" + uuid.uuid4().hex)
        self.path.mkdir()
        self.identity = self.path.lstat()
        self.files = {}

    def check(self):
        self.guard.check()
        current = self.path.lstat()
        if _is_link(current) or not _same_file(current, self.identity):
            raise RuntimeError("Reference preview staging directory was replaced")
        for path, identity in self.files.items():
            current = path.lstat()
            if (_is_link(current) or not stat.S_ISREG(current.st_mode)
                    or current.st_nlink != 1 or not _same_file(current, identity)):
                raise RuntimeError("Reference preview staging file was replaced or linked")

    def cleanup(self):
        self.check()
        super().cleanup()


def _inspect_audio(path, duration):
    with _read_regular(path, MAX_WAV_BYTES) as stream:
        byte_count = os.fstat(stream.fileno()).st_size
        header = stream.read(12)
        if (len(header) != 12 or header[:4] != b"RIFF" or header[8:] != b"WAVE"
                or struct.unpack("<I", header[4:8])[0] + 8 != byte_count):
            raise ValueError("Reference preview WAV is incomplete or invalid")
        chunks = []
        data_bytes = 0
        while stream.tell() < byte_count:
            checkpoint()
            chunk = stream.read(8)
            if len(chunk) != 8:
                raise ValueError("Reference preview contains a partial WAV chunk")
            kind, size = struct.unpack("<4sI", chunk)
            if kind not in {b"fmt ", b"data"} or kind in chunks:
                raise ValueError("Reference preview contains metadata or unexpected WAV chunks")
            chunks.append(kind)
            if kind == b"data":
                data_bytes = size
            stream.seek(size + size % 2, os.SEEK_CUR)
        if stream.tell() != byte_count or chunks != [b"fmt ", b"data"]:
            raise ValueError("Reference preview WAV chunks are incomplete")
        audio_hash = _hash_stream(stream)
        stream.seek(0)
        with wave.open(stream, "rb") as audio:
            frames = audio.getnframes()
            if (audio.getnchannels() != 2 or audio.getframerate() != SAMPLE_RATE
                    or audio.getsampwidth() != 2 or audio.getcomptype() != "NONE"
                    or not 0 < frames <= MAX_FRAMES or data_bytes != frames * 4):
                raise ValueError("Reference preview frames or stereo PCM16 format are invalid")
            if abs(frames - duration * SAMPLE_RATE) > 1 + 1e-7:
                raise ValueError("Reference preview duration does not match prepared frames")
            block_frames = max(1, (frames + 599) // 600)
            remaining = frames
            peaks = []
            while remaining:
                checkpoint()
                count = min(block_frames, remaining)
                block = audio.readframes(count)
                if len(block) != count * 4:
                    raise ValueError("Reference preview contains incomplete PCM frames")
                samples = np.frombuffer(block, dtype="<i2").astype(np.int32)
                peaks.append(float(np.abs(samples).max()) / 32768)
                remaining -= count
        checkpoint()
    return frames, peaks, audio_hash, byte_count


def _result(path, source_hash, frames, peaks):
    return {"version": 1, "path": str(path), "durationSeconds": frames / SAMPLE_RATE,
            "sampleRate": SAMPLE_RATE, "channels": 2, "frames": frames, "peaks": peaks,
            "sourceSha256": source_hash, "previewPolicy": PREVIEW_POLICY}


class ReferencePreviewCache:
    """Private, single-worker audition cache; no source grants, model work or eviction.

    prepare accepts the retained job's absolute source str/Path, lowercase SHA256 and
    finite positive prepared duration (at most one hour). It returns version, path,
    durationSeconds, sampleRate, channels, frames, peaks, sourceSha256, previewPolicy.
    Paths name immutable complete generations under data/cache/previews/reference-v1.
    Cache hits verify full WAV hashes/frames/peaks under the existing private-cache
    trust boundary, not an authentication boundary against a same-user disk writer.
    Corrupt/old generations are retained for global cache management, never pruned.
    Cancellation propagates RequestCancelled; a cancellation after atomic publication
    retains that complete generation and does not mark the request committed.
    """

    def __init__(self, data_root):
        self.data_root = Path(data_root)
        if not local_data_path(self.data_root) or self.data_root.resolve() != self.data_root:
            raise ValueError("Reference preview cache requires an unlinked absolute local data root")
        self.root = self.data_root / "cache" / "previews" / "reference-v1"
        self._guard = _DirectoryGuard(self.root)
        self._lock = threading.Lock()

    def prepare(self, source_path, source_sha256, duration_seconds):
        checkpoint()
        source = _source_path(str(source_path) if isinstance(source_path, Path) else source_path)
        if not isinstance(source_sha256, str) or not re.fullmatch("[0-9a-f]{64}", source_sha256):
            raise ValueError("Prepared reference SHA256 must be 64 lowercase hexadecimal characters")
        if (type(duration_seconds) not in (int, float) or not 0 < duration_seconds <= 3600
                or not math.isfinite(duration_seconds)):
            raise ValueError("Prepared reference duration must be finite, positive and at most one hour")
        while not self._lock.acquire(timeout=.05):
            checkpoint()
        try:
            checkpoint()
            self._guard.check()
            ffmpeg = resolve_ffmpeg()
            if ffmpeg is None:
                raise FileNotFoundError("FFmpeg is required for reference audition")
            ffmpeg = Path(ffmpeg)
            decoder = _decoder_identity(ffmpeg)
            key = hashlib.sha256(json.dumps([source_sha256, PREVIEW_POLICY, decoder,
                                            DEMUXERS[source.suffix.lower()]]).encode()).hexdigest()
            cached = self._cached(key, source_sha256, duration_seconds, decoder)
            if cached is not None:
                commit()
                return cached
            return self._generate(source, source_sha256, duration_seconds, ffmpeg, decoder, key)
        finally:
            self._lock.release()

    def _cached(self, key, source_hash, duration, decoder):
        for directory in sorted(self.root.glob(key + ".*")):
            checkpoint()
            self._guard.check()
            if not re.fullmatch(re.escape(key) + r"\.[0-9a-f]{32}", directory.name):
                continue
            try:
                identity = directory.lstat()
                if (_is_link(identity) or not stat.S_ISDIR(identity.st_mode)
                        or directory.resolve().parent != self.root):
                    continue
                with _read_regular(directory / "metadata.json", MAX_METADATA_BYTES) as stream:
                    metadata = json.load(stream)
                path = directory / "audio.wav"
                frames, peaks, audio_hash, byte_count = _inspect_audio(path, duration)
                expected = _result(path, source_hash, frames, peaks)
                required = {"version": 1, "key": key, "decoderIdentity": decoder,
                            "audioSha256": audio_hash, "bytes": byte_count, "result": expected}
                if json.dumps(metadata, sort_keys=True, allow_nan=False) != json.dumps(required, sort_keys=True):
                    continue
                current = directory.lstat()
                if _is_link(current) or not _same_file(current, identity):
                    continue
            except (OSError, ValueError, TypeError, KeyError, wave.Error, EOFError, RecursionError):
                continue
            checkpoint()
            self._guard.check()
            return expected
        return None

    def _generate(self, source, source_hash, duration, ffmpeg, decoder, key):
        owned = None
        staging = None
        published = False
        try:
            checkpoint()
            self._guard.check()
            owned = _OwnedDirectory(self.data_root)
            copied, copied_hash = _copy_source(source, owned, _CheckpointAdapter())
            if copied_hash != source_hash:
                raise ValueError("Reference source SHA256 changed since preparation")
            self._guard.check()
            with _read_regular(copied, 30 * 1024**2) as stream:
                if _hash_stream(stream) != source_hash:
                    raise ValueError("Reference audition copy SHA256 changed")
            staging = _Staging(self.root, self._guard)
            audio = staging.path / "audio.wav"
            with staging.open(audio.name):
                pass
            if shutil.disk_usage(staging.path).free < MAX_WAV_BYTES + MAX_METADATA_BYTES:
                raise ValueError("Insufficient free space for reference audition")
            checkpoint()
            staging.check()
            run_ffmpeg([str(ffmpeg), "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-y",
                "-protocol_whitelist", "file,pipe", "-threads", "1",
                "-f", DEMUXERS[source.suffix.lower()], "-i", str(copied),
                "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
                "-t", "3600.000020833", "-ac", "2", "-ar", str(SAMPLE_RATE), "-threads", "1",
                "-fflags", "+bitexact", "-flags:a", "+bitexact", "-c:a", "pcm_s16le", "-f", "wav",
                "-fs", str(MAX_WAV_BYTES), str(audio)])
            checkpoint()
            staging.check()
            frames, peaks, audio_hash, byte_count = _inspect_audio(audio, duration)
            if _decoder_identity(ffmpeg) != decoder:
                raise ValueError("Reference audition decoder identity changed")
            with _read_regular(copied, 30 * 1024**2) as stream:
                if _hash_stream(stream) != source_hash:
                    raise ValueError("Reference audition copy SHA256 changed during decoding")
            self._guard.check()
            owned.cleanup()
            owned = None
            destination = self.root / (key + "." + uuid.uuid4().hex)
            result = _result(destination / "audio.wav", source_hash, frames, peaks)
            metadata = {"version": 1, "key": key, "decoderIdentity": decoder,
                        "audioSha256": audio_hash, "bytes": byte_count, "result": result}
            staging.check()
            with audio.open("rb+") as stream:
                os.fsync(stream.fileno())
            with staging.open("metadata.json") as stream:
                stream.write(json.dumps(metadata, allow_nan=False).encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            if _inspect_audio(audio, duration) != (frames, peaks, audio_hash, byte_count):
                raise ValueError("Reference preview audio changed before publication")
            with _read_regular(staging.path / "metadata.json", MAX_METADATA_BYTES) as stream:
                if stream.read() != json.dumps(metadata, allow_nan=False).encode("utf-8"):
                    raise ValueError("Reference preview metadata changed before publication")
            checkpoint()
            staging.check()
            if destination.exists():
                raise FileExistsError("Reference preview publication destination is already occupied")
            staging.path.rename(destination)
            published = True
            self._guard.check()
            if not _same_file(destination.lstat(), staging.identity):
                raise ValueError("Reference preview publication directory was replaced")
            commit()
            return result
        finally:
            try:
                if owned is not None:
                    self._guard.check()
                    owned.cleanup()
            finally:
                if staging is not None and not published:
                    staging.cleanup()
