from __future__ import annotations

import copy
from .local_data_path import local_data_path
import hashlib
import math
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path, PureWindowsPath

import numpy as np

from .audio import TARGET_SAMPLE_RATE, WINDOW_SAMPLES, repeat_pad, resolve_ffmpeg
from .desktop_store import verify_models
from .runtime import ClapRuntime, normalize_rows


MAX_SOURCE_BYTES = 30 * 1024**2
MAX_DURATION_SECONDS = 3600
DECODE_TIMEOUT_SECONDS = 300
STDERR_BYTES = 64 * 1024
BLOCK_BYTES = 64 * 1024
COMPLETED_CAPACITY = 16
CACHE_CAPACITY = 8
AUDIO_MODEL = "onnx/quantized/clap_audio_encoder_f32.onnx"
SPACE = "clap-lora-v3"
PREPROCESSING = "clap-lora-v3-mean-10s-hop5-ffmpeg-v1"
TERMINAL = {"completed", "failed", "cancelled"}


class _Cancelled(Exception):
    pass


def _check_cancel(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise _Cancelled()


def _source_path(value: str) -> Path:
    if not isinstance(value, str) or not value or len(value) > 32767:
        raise ValueError("Reference path must be a regular absolute path")
    windows = value.replace("/", "\\")
    if "://" in value or windows.startswith(("\\\\?\\", "\\\\.\\", "\\??\\")):
        raise ValueError("URLs and Windows device paths are not supported")
    parsed = PureWindowsPath(value)
    if parsed.is_absolute():
        components = windows[len(parsed.anchor):].split("\\")
        if parsed.drive.startswith("\\\\"):
            components += parsed.drive[2:].split("\\")
    elif os.name != "nt" and value.startswith("/") and not value.startswith("//"):
        components = value[1:].split("/")
    else:
        raise ValueError("Reference path must be absolute")
    for component in components:
        if (
            not component or component in {".", ".."} or component.endswith((" ", "."))
            or re.search(r'[<>:"|?*\x00-\x1f]', component)
            or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])",
                            component.partition(".")[0].rstrip(" "))
        ):
            raise ValueError("Reference path contains a device, stream or invalid component")
    if parsed.suffix.lower() not in {".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg"}:
        raise ValueError("Unsupported reference audio format")
    return Path(value)


def _identity(info) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _is_link(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _regular_source(path: Path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or _is_link(info):
        raise ValueError("Reference source must be a regular file, not a link or device")
    if not 0 < info.st_size <= MAX_SOURCE_BYTES:
        raise ValueError("Reference source must be nonempty and at most 30 MiB")
    return info


class _OwnedDirectory:
    def __init__(self, data_root: Path):
        self.root = data_root / "cache" / "reference-preparation"
        if data_root.resolve() != data_root or self.root.resolve() != self.root:
            raise ValueError("Reference cache must not traverse links or escape its owned data root")
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.resolve() != self.root:
            raise ValueError("Reference cache escaped its owned data root")
        self.path = self.root / str(uuid.uuid4())
        self.path.mkdir()
        self.identity = self.path.lstat()
        self.files = {}

    def open(self, name: str):
        path = self.path / name
        stream = path.open("xb")
        self.files[path] = os.fstat(stream.fileno())
        return stream

    def cleanup(self) -> None:
        current = self.path.lstat()
        if (
            _is_link(current) or self.path.resolve().parent != self.root
            or (current.st_dev, current.st_ino) != (self.identity.st_dev, self.identity.st_ino)
        ):
            raise RuntimeError("Reference cleanup refused a replaced owned directory")
        failures = []
        for path, identity in self.files.items():
            try:
                current = path.lstat()
                if _is_link(current) or (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                    raise RuntimeError("Reference cleanup refused a replaced owned file")
                path.unlink()
            except FileNotFoundError:
                pass
            except (OSError, RuntimeError) as error:
                failures.append(str(error))
        try:
            self.path.rmdir()
        except OSError as error:
            failures.append(str(error))
        if failures:
            raise RuntimeError("Reference cleanup failed: " + "; ".join(failures))


def _copy_source(source: Path, owned: _OwnedDirectory, cancel: threading.Event) -> tuple[Path, str]:
    before = _regular_source(source)
    copied = owned.path / ("source" + source.suffix.lower())
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    _check_cancel(cancel)
    with os.fdopen(os.open(source, flags), "rb") as original, owned.open(copied.name) as destination:
        if _identity(os.fstat(original.fileno())) != _identity(before):
            raise ValueError("Reference source changed before copying")
        copied_hash = hashlib.sha256()
        copied_bytes = 0
        while True:
            _check_cancel(cancel)
            block = original.read(BLOCK_BYTES)
            _check_cancel(cancel)
            if not block:
                break
            copied_bytes += len(block)
            if copied_bytes > MAX_SOURCE_BYTES or copied_bytes > before.st_size:
                raise ValueError("Reference source changed or exceeded the byte limit")
            destination.write(block)
            copied_hash.update(block)
        destination.flush()
        if copied_bytes != before.st_size or _identity(os.fstat(original.fileno())) != _identity(before):
            raise ValueError("Reference source changed while copying")
        original.seek(0)
        checked_hash = hashlib.sha256()
        checked_bytes = 0
        while True:
            _check_cancel(cancel)
            block = original.read(BLOCK_BYTES)
            _check_cancel(cancel)
            if not block:
                break
            checked_bytes += len(block)
            if checked_bytes > copied_bytes:
                raise ValueError("Reference source changed after copying")
            checked_hash.update(block)
        if (
            checked_bytes != copied_bytes or checked_hash.digest() != copied_hash.digest()
            or _identity(os.fstat(original.fileno())) != _identity(before)
            or _identity(_regular_source(source)) != _identity(before)
        ):
            raise ValueError("Reference source identity or hash changed while copying")
    return copied, copied_hash.hexdigest()


def _stop_process(process) -> None:
    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            if process.poll() is None:
                raise
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                if process.poll() is None:
                    raise
            process.wait(timeout=2)


def _decode(source: Path, owned: _OwnedDirectory, cancel: threading.Event) -> Path:
    max_pcm_bytes = (int(MAX_DURATION_SECONDS * TARGET_SAMPLE_RATE) + 1) * 4
    if shutil.disk_usage(owned.path).free < max_pcm_bytes + STDERR_BYTES + BLOCK_BYTES:
        raise ValueError("Insufficient free space for the maximum decoded PCM")
    ffmpeg = resolve_ffmpeg()
    if ffmpeg is None:
        raise FileNotFoundError("FFmpeg is required to prepare external references")
    demuxer = {".aif": "aiff", ".aiff": "aiff"}.get(source.suffix.lower(), source.suffix.lower()[1:])
    pcm_path = owned.path / "decoded.f32le"
    errors_path = owned.path / "decoder.stderr"
    failures = []
    readers = []
    process = None

    def drain(pipe, output, limit, reject_overflow):
        written = 0
        try:
            with pipe:
                while True:
                    block = pipe.read(BLOCK_BYTES)
                    if not block:
                        break
                    allowed = max(0, min(len(block), limit - written))
                    if allowed:
                        output.write(block[:allowed])
                        written += allowed
                    if reject_overflow and allowed != len(block):
                        failures.append(ValueError("Decoded PCM exceeds the duration limit"))
                        break
        except Exception as error:
            failures.append(error)

    with owned.open(pcm_path.name) as pcm, owned.open(errors_path.name) as errors:
        try:
            _check_cancel(cancel)
            deadline = time.monotonic() + min(300, DECODE_TIMEOUT_SECONDS)
            process = subprocess.Popen(
                [str(ffmpeg), "-hide_banner", "-nostdin", "-v", "error", "-xerror",
                 "-protocol_whitelist", "file,pipe", "-threads", "1", "-f", demuxer, "-i", str(source),
                 "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                 "-t", "3600.000020833", "-ac", "1", "-ar", str(TARGET_SAMPLE_RATE),
                 "-threads", "1", "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for pipe, output, limit, reject in (
                (process.stdout, pcm, max_pcm_bytes, True),
                (process.stderr, errors, STDERR_BYTES, False),
            ):
                reader = threading.Thread(target=drain, args=(pipe, output, limit, reject), daemon=True)
                reader.start()
                readers.append(reader)
            while True:
                _check_cancel(cancel)
                if failures:
                    raise failures[0]
                if time.monotonic() >= deadline:
                    raise TimeoutError("Reference decoder timed out")
                returncode = process.poll()
                if returncode is not None and not any(reader.is_alive() for reader in readers):
                    break
                cancel.wait(0.01)
            if failures:
                raise failures[0]
        finally:
            try:
                if process is not None:
                    _stop_process(process)
            finally:
                for reader in readers:
                    reader.join(timeout=2)
                if any(reader.is_alive() for reader in readers):
                    raise RuntimeError("Reference decoder pipes did not close")
    _check_cancel(cancel)
    if returncode != 0 or errors_path.stat().st_size:
        with errors_path.open("rb") as errors:
            message = errors.read(4096).decode("utf-8", errors="replace")
        raise ValueError(f"FFmpeg decoder error ({returncode}): {message}")
    byte_count = pcm_path.stat().st_size
    if not byte_count or byte_count % 4:
        raise ValueError("Decoded PCM is empty or contains a partial sample")
    if byte_count // 4 > MAX_DURATION_SECONDS * TARGET_SAMPLE_RATE:
        raise ValueError("Reference audio exceeds the one-hour duration limit")
    return pcm_path


def _validate_reference(reference: dict) -> None:
    if set(reference) != {
        "version", "fileName", "sha256", "modelSha256", "embeddingSpaceId",
        "preprocessing", "durationSeconds", "embedding",
    }:
        raise ValueError("Invalid reference descriptor fields")
    if (
        type(reference["version"]) is not int or reference["version"] != 1
        or not isinstance(reference["fileName"], str) or not reference["fileName"]
        or reference["embeddingSpaceId"] != SPACE or reference["preprocessing"] != PREPROCESSING
        or any(not isinstance(reference[key], str) or not re.fullmatch("[0-9a-f]{64}", reference[key])
               for key in ("sha256", "modelSha256"))
    ):
        raise ValueError("Invalid reference descriptor identity")
    duration = reference["durationSeconds"]
    if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 < duration <= MAX_DURATION_SECONDS:
        raise ValueError("Invalid reference duration")
    embedding = reference["embedding"]
    if (
        not isinstance(embedding, list) or len(embedding) != 512
        or any(type(value) is not float or not math.isfinite(value) for value in embedding)
        or not math.isclose(math.sqrt(sum(value * value for value in embedding)), 1.0, abs_tol=1e-5)
    ):
        raise ValueError("Reference embedding must be 512 finite L2-normalized floats")


class ReferencePreparation:
    """Single asynchronous reference job with 16 terminal snapshots and an 8-entry LRU.

    start does only lexical validation and schedules a daemon; busy/closed starts
    raise RuntimeError, invalid paths raise ValueError, and unknown IDs raise KeyError.
    Jobs expose id, state, phase, fileName, completedWindows and totalWindows.
    Completed jobs add reference; failed jobs add error. Cancellation is cooperative:
    a pending source/network read or model inference must return before cleanup.
    close requests cancellation and waits at most two seconds, never terminating
    a thread or a process it did not create. Only temporary source/PCM files in the
    owned E-drive cache are written; source files are opened read-only.

    The ffmpeg-v1 preprocessing tag identifies FFmpeg's mono downmix and 48 kHz
    resampling. These differ from the indexer's SoundFile arithmetic channel mean
    and scipy resample_poly; end-to-end embedding byte equivalence is not guaranteed.
    Given identical decoded 48 kHz mono PCM, window starts, final tail, repeat_pad,
    per-window normalization and normalized mean match ClapRuntime.embed_audio.
    """

    def __init__(self, data_root: Path, model_root: Path):
        self.data_root = Path(data_root)
        self.model_root = Path(model_root)
        if not local_data_path(self.data_root):
            raise ValueError("Reference cache requires an absolute local data root")
        self._lock = threading.Lock()
        self._jobs = OrderedDict()
        self._sources = {}
        self._cache = OrderedDict()
        self._active = None
        self._cancel = None
        self._worker = None
        self._closed = False
        self._runtime = None
        self._model_hash = None

    def start(self, path: str, *, display_name: str | None = None) -> dict:
        source = _source_path(path)
        file_name = source.name if display_name is None else display_name
        if display_name is not None and (
            not isinstance(display_name, str) or not display_name or len(display_name) > 255
            or any(ord(character) < 32 or character in '<>:"/\\|?*' for character in display_name)
            or display_name.endswith((" ", "."))
            or Path(display_name).suffix.lower() != source.suffix.lower()
        ):
            raise ValueError("Reference display name must be a valid matching audio filename")
        with self._lock:
            if self._closed:
                raise RuntimeError("Reference preparation is closed")
            if self._active is not None:
                raise RuntimeError("A reference preparation job is already active")
            job_id = str(uuid.uuid4())
            job = {"id": job_id, "state": "queued", "phase": "queued", "fileName": file_name,
                   "completedWindows": 0, "totalWindows": 0}
            cancel = threading.Event()
            worker = threading.Thread(target=self._run, args=(job_id, source, cancel), daemon=True,
                                      name=f"reference-preparation-{job_id}")
            self._jobs[job_id] = job
            self._sources[job_id] = source
            self._active, self._cancel, self._worker = job_id, cancel, worker
            try:
                worker.start()
            except Exception:
                del self._jobs[job_id]
                del self._sources[job_id]
                self._active = self._cancel = self._worker = None
                raise
            return copy.deepcopy(job)

    def status(self, job_id: str) -> dict:
        with self._lock:
            return copy.deepcopy(self._jobs[job_id])

    def source_for_preview(self, job_id: str) -> tuple[Path, str, float]:
        with self._lock:
            job = self._jobs[job_id]
            if self._closed or job["state"] != "completed":
                raise ValueError("Reference audition requires a completed retained job")
            reference = job["reference"]
            return self._sources[job_id], reference["sha256"], reference["durationSeconds"]

    def cancel(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs[job_id]
            if job_id == self._active:
                self._cancel.set()
                job["cancelRequested"] = True
            return copy.deepcopy(job)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._cancel is not None:
                self._cancel.set()
            worker = self._worker
            self._cache.clear()
            if self._active is None:
                self._runtime = None
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2)

    def _progress(self, job_id: str, phase: str, **values) -> None:
        with self._lock:
            self._jobs[job_id].update(state="running", phase=phase, **values)

    def _ensure_runtime(self, cancel: threading.Event):
        _check_cancel(cancel)
        if self._runtime is None:
            hashes = verify_models(self.model_root)
            model_hash = hashes.get(AUDIO_MODEL)
            if not isinstance(model_hash, str) or not re.fullmatch("[0-9a-f]{64}", model_hash):
                raise ValueError("Verified audio encoder SHA256 is missing or invalid")
            _check_cancel(cancel)
            runtime = ClapRuntime(model_root=self.model_root, intra_op_threads=2)
            _check_cancel(cancel)
            runtime.audio_session
            self._runtime, self._model_hash = runtime, model_hash
        _check_cancel(cancel)
        return self._runtime

    def _embed(self, job_id: str, pcm: Path, runtime, cancel: threading.Event) -> tuple[list, float, int]:
        sample_count = pcm.stat().st_size // 4
        last_start = max(0, sample_count - WINDOW_SAMPLES)
        starts = list(range(0, last_start + 1, TARGET_SAMPLE_RATE * 5))
        if starts[-1] != last_start:
            starts.append(last_start)
        self._progress(job_id, "embedding", totalWindows=len(starts))
        embeddings = []
        with pcm.open("rb") as stream:
            for start in starts:
                _check_cancel(cancel)
                stream.seek(start * 4)
                count = min(sample_count, WINDOW_SAMPLES)
                waveform = np.frombuffer(stream.read(count * 4), dtype="<f4").copy()
                if waveform.size != count or not np.isfinite(waveform).all():
                    raise ValueError("Decoded PCM must contain complete, finite samples")
                window = repeat_pad(waveform)
                _check_cancel(cancel)
                output = runtime.audio_session.run(["audio_embedding"], {"waveform": window[None, :]})[0]
                _check_cancel(cancel)
                output = np.asarray(output, dtype=np.float32)
                if output.shape != (1, 512) or not np.isfinite(output).all():
                    raise ValueError("Audio encoder returned an invalid or nonfinite embedding")
                normalized = normalize_rows(output)[0]
                if not np.isfinite(normalized).all() or not np.isclose(np.linalg.norm(normalized), 1, atol=1e-5):
                    raise ValueError("Audio encoder returned a non-normalizable embedding")
                embeddings.append(normalized)
                self._progress(job_id, "embedding", completedWindows=len(embeddings))
        mean = normalize_rows(np.asarray(embeddings, dtype=np.float32).mean(axis=0))[0]
        return mean.tolist(), sample_count / TARGET_SAMPLE_RATE, len(starts)

    def _run(self, job_id: str, source: Path, cancel: threading.Event) -> None:
        owned = None
        reference = None
        cache_key = None
        error = None
        cleanup_error = None
        total_windows = 0
        try:
            _check_cancel(cancel)
            self._progress(job_id, "copying")
            owned = _OwnedDirectory(self.data_root)
            copied, source_hash = _copy_source(source, owned, cancel)
            self._progress(job_id, "initializing")
            runtime = self._ensure_runtime(cancel)
            cache_key = (source_hash, self._model_hash, SPACE, PREPROCESSING)
            with self._lock:
                cached = copy.deepcopy(self._cache.get(cache_key))
            if cached is None:
                self._progress(job_id, "decoding")
                pcm = _decode(copied, owned, cancel)
                embedding, duration, total_windows = self._embed(job_id, pcm, runtime, cancel)
            else:
                embedding, duration, total_windows = cached
                self._progress(job_id, "embedding", completedWindows=total_windows, totalWindows=total_windows)
            _check_cancel(cancel)
            with self._lock:
                file_name = self._jobs[job_id]["fileName"]
            reference = {"version": 1, "fileName": file_name, "sha256": source_hash,
                         "modelSha256": self._model_hash, "embeddingSpaceId": SPACE,
                         "preprocessing": PREPROCESSING, "durationSeconds": duration, "embedding": embedding}
            _validate_reference(reference)
        except _Cancelled:
            pass
        except Exception as failure:
            error = str(failure)[:4096] or type(failure).__name__
        finally:
            if owned is not None:
                try:
                    owned.cleanup()
                except Exception as failure:
                    cleanup_error = str(failure)[:4096]
            with self._lock:
                job = self._jobs[job_id]
                if cleanup_error:
                    state = "failed"
                    job["error"] = cleanup_error
                elif cancel.is_set():
                    state = "cancelled"
                elif error is not None or reference is None:
                    state = "failed"
                    job["error"] = error or "Reference preparation produced no descriptor"
                else:
                    state = "completed"
                    job["reference"] = reference
                    self._cache[cache_key] = (reference["embedding"][:], reference["durationSeconds"], total_windows)
                    self._cache.move_to_end(cache_key)
                    while len(self._cache) > CACHE_CAPACITY:
                        self._cache.popitem(last=False)
                job.update(state=state, phase=state)
                self._active = self._cancel = None
                while len(self._jobs) > COMPLETED_CAPACITY:
                    expired_id, _ = self._jobs.popitem(last=False)
                    self._sources.pop(expired_id, None)
                if self._closed:
                    self._runtime = None
                    self._cache.clear()
