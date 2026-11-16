"""Read existing descriptive tags with bounded native/FFmpeg probes.

VERSION identifies extraction semantics; result version identifies the dict schema.
Fields are strings, never generated captions. Empty means the supported metadata
structures were walked without finding a target value, not that all possible tag
standards were understood. Unsupported metadata produces warnings and, if no
value was extracted, state unsupported. This is not an audio integrity validator.

Coverage: RIFF/WAVE bext, INFO, iXML and ID3; AIFF/AIFC ANNO, COMT and ID3;
native FLAC Vorbis comments; leading, untransformed ID3v2.3/2.4 in MP3.
RF64/BW64/RIFX/Wave64, Ogg and compressed formats use an optional bounded
FFmpeg stream-copy metadata probe (no sample decoding). Native parsing never
reads audio/artwork payloads. FFmpeg may inspect packets while probing headers.
Transformed ID3 remains explicitly unsupported by the native parser.
"""

import codecs
import os
import re
import stat
from pathlib import Path
from xml.parsers import expat

from .audio import FFmpegExitError, probe_audio_with_ffmpeg, resolve_ffmpeg


VERSION = "embedded-tags-v2"
MAX_CHUNKS = 4096
MAX_HEADER_BYTES = 64 * 1024
MAX_TAG_BYTES = 1024 * 1024
MAX_TOTAL_TAG_BYTES = 4 * 1024 * 1024
MAX_TEXT_BYTES = 64 * 1024
MAX_XML_BYTES = 1024 * 1024
MAX_XML_NODES = 4096
MAX_XML_DEPTH = 32
MAX_TAG_ITEMS = 1024
MAX_WARNINGS = 64

_NAMED_FIELDS = {
    "DESCRIPTION": ("description", 80), "COMMENT": ("description", 50),
    "COMMENTS": ("description", 50), "KEYWORDS": ("keywords", 80),
    "LIBRARY": ("collection", 80), "COLLECTION": ("collection", 80),
    "ALBUM": ("collection", 40), "MANUFACTURER": ("vendor", 80),
    "VENDOR": ("vendor", 80),
}
_INFO_FIELDS = {b"ICMT": "description", b"IKEY": "keywords", b"IPRD": "collection"}


def _limit(value, maximum, label):
    if value > maximum:
        raise ValueError(f"{label} limit exceeded ({maximum})")


class _Reader:
    def __init__(self, handle, check_cancel):
        self.handle = handle
        self.check_cancel = check_cancel
        self.initial_stat = os.fstat(handle.fileno())
        if not stat.S_ISREG(self.initial_stat.st_mode):
            raise OSError("Metadata input must be a regular seekable file")
        self.size = self.initial_stat.st_size
        self.header_bytes = 0
        self.tag_bytes = 0
        self.chunks = 0

    def check(self):
        if self.check_cancel is not None:
            self.check_cancel()

    def bounds(self, offset, size, end=None):
        if offset < 0 or size < 0 or offset + size > (self.size if end is None else min(end, self.size)):
            raise ValueError("Truncated or invalid metadata/container size")

    def read(self, offset, size, end=None, *, text=False, maximum=MAX_TAG_BYTES):
        self.check()
        self.bounds(offset, size, end)
        if text:
            _limit(size, maximum, "Tag/text bytes")
            _limit(self.tag_bytes + size, MAX_TOTAL_TAG_BYTES, "Total tag bytes")
            self.tag_bytes += size
        else:
            _limit(self.header_bytes + size, MAX_HEADER_BYTES, "Header bytes")
            self.header_bytes += size
        self.handle.seek(offset)
        data = self.handle.read(size)
        if len(data) != size:
            raise ValueError("Truncated metadata read")
        return data

    def item(self):
        self.check()
        _limit(self.chunks + 1, MAX_CHUNKS, "Chunk count")
        self.chunks += 1

    def stable(self):
        self.check()
        current = os.fstat(self.handle.fileno())
        if (current.st_size, current.st_mtime_ns) != (self.size, self.initial_stat.st_mtime_ns):
            raise OSError("Metadata input changed during extraction")


class _Result:
    def __init__(self):
        self.fields = {}
        self.provenance = {}
        self.priorities = {}
        self.warnings = []
        self.unparsed = False

    def warn(self, message):
        message = message[:1024]
        if message not in self.warnings:
            if len(self.warnings) < MAX_WARNINGS - 1:
                self.warnings.append(message)
            elif len(self.warnings) == MAX_WARNINGS - 1:
                self.warnings.append("Additional metadata warnings omitted")

    def unsupported(self, message):
        self.unparsed = True
        self.warn(message)

    def put(self, field, value, source, priority):
        _limit(len(value), MAX_TEXT_BYTES, "Field text")
        value = value.strip("\0 \t\r\n").lstrip("\ufeff")
        if not value:
            return
        if "\0" in value:
            self.warn(f"{source}: multiple NUL-separated values joined with semicolons")
            _limit(len(value) + value.count("\0"), MAX_TEXT_BYTES, "Joined field text")
            value = "; ".join(part for part in value.split("\0") if part)
        if field in self.fields:
            replace = priority > self.priorities[field]
            if self.fields[field] != value:
                kept = source if replace else self.provenance[field]
                other = self.provenance[field] if replace else source
                self.warn(f"{field} conflict: kept {kept}; ignored {other}")
            if not replace:
                return
        self.fields[field] = value
        self.provenance[field] = source
        self.priorities[field] = priority

    def finish(self):
        state = "extracted" if self.fields else ("unsupported" if self.unparsed else "empty")
        return {"version": 1, "state": state, "fields": self.fields,
                "provenance": self.provenance, "warnings": self.warnings}


def _legacy_text(data, source, result):
    data = data.rstrip(b"\0")
    try:
        value = data.decode("utf-8")
        if any(byte >= 128 for byte in data):
            result.warn(f"{source}: undeclared encoding; valid utf-8 preferred (ambiguous)")
        return value
    except UnicodeDecodeError:
        try:
            value = data.decode("cp936")
            result.warn(f"{source}: undeclared encoding; cp936 fallback (ambiguous)")
            return value
        except UnicodeDecodeError:
            result.warn(f"{source}: undeclared encoding; latin-1 fallback (ambiguous)")
            return data.decode("latin-1")


def _chunks(reader, start, end, endian):
    position = start
    while position < end:
        reader.item()
        header = reader.read(position, 8, end)
        size = int.from_bytes(header[4:], endian)
        payload = position + 8
        reader.bounds(payload, size + (size & 1), end)
        yield header[:4], payload, size
        position = payload + size + (size & 1)


def _info(reader, start, size, result):
    _limit(size + 4, MAX_TAG_BYTES, "INFO tag bytes")
    for name, offset, length in _chunks(reader, start, start + size, "little"):
        if name in _INFO_FIELDS:
            source = "WAV:INFO:" + name.decode("ascii")
            data = reader.read(offset, length, text=True, maximum=MAX_TEXT_BYTES)
            result.put(_INFO_FIELDS[name], _legacy_text(data, source, result), source, 40)


def _xml_text(data):
    if data.startswith(codecs.BOM_UTF32_LE):
        encoding = "utf-32-le"
    elif data.startswith(codecs.BOM_UTF32_BE):
        encoding = "utf-32-be"
    elif data.startswith(codecs.BOM_UTF16_LE):
        encoding = "utf-16-le"
    elif data.startswith(codecs.BOM_UTF16_BE):
        encoding = "utf-16-be"
    elif data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8"
    elif data.startswith(b"\0\0\0<"):
        encoding = "utf-32-be"
    elif data.startswith(b"<\0\0\0"):
        encoding = "utf-32-le"
    elif data.startswith(b"\0<"):
        encoding = "utf-16-be"
    elif data.startswith(b"<\0"):
        encoding = "utf-16-le"
    else:
        declaration = re.match(br"""(?:\xef\xbb\xbf)?<\?xml\s[^?]*encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""", data[:1024])
        encoding = declaration.group(1).decode("ascii") if declaration else "utf-8-sig"
    try:
        canonical = codecs.lookup(encoding).name
        if canonical not in {"utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be",
                             "utf-32", "utf-32-le", "utf-32-be", "ascii", "iso8859-1", "gbk", "gb18030"}:
            raise ValueError("Unsupported XML character encoding")
        xml = data.decode(encoding).lstrip("\ufeff").rstrip("\0")
        if xml.startswith("<?xml ") and "?>" not in xml[:1024]:
            raise ValueError("XML encoding declaration limit exceeded")
        declaration = re.match(r"""<\?xml\s[^?]*encoding\s*=\s*["']([A-Za-z0-9._-]+)["']""", xml[:1024])
        if declaration:
            declared = codecs.lookup(declaration.group(1)).name
            compatible = {canonical}
            if canonical == "utf-8-sig":
                compatible.add("utf-8")
            if canonical in {"utf-16-le", "utf-16-be"}:
                compatible.add("utf-16")
            if canonical in {"utf-32-le", "utf-32-be"}:
                compatible.add("utf-32")
            if declared not in compatible:
                raise ValueError("Conflicting XML character encoding declaration")
        return xml
    except (LookupError, UnicodeError) as error:
        raise ValueError("Invalid XML character encoding") from error


def _ixml(reader, start, size, result, container):
    data = reader.read(start, size, text=True, maximum=MAX_XML_BYTES)
    xml = _xml_text(data)
    parser = expat.ParserCreate(encoding="utf-8", namespace_separator="}")
    stack = []
    nodes = 0
    namespaces = 0
    selected = None
    fragments = []
    text_size = 0

    def reject(*args):
        raise ValueError("XML DTD/entity declarations are forbidden")

    def namespace(prefix, uri):
        nonlocal namespaces
        reader.check()
        namespaces += 1
        _limit(namespaces, MAX_TAG_ITEMS, "XML namespace count")
        _limit(len(prefix or ""), 128, "XML namespace prefix")
        _limit(len(uri or ""), 1024, "XML namespace URI")

    def start_element(name, attributes):
        nonlocal nodes, selected, fragments, text_size
        reader.check()
        nodes += 1
        _limit(nodes, MAX_XML_NODES, "XML node count")
        _limit(len(stack) + 1, MAX_XML_DEPTH, "XML depth")
        _limit(len(attributes), 64, "XML attributes")
        for attribute, value in attributes.items():
            _limit(len(attribute.rsplit("}", 1)[-1]), 128, "XML attribute name")
            _limit(len(value), MAX_TEXT_BYTES, "XML attribute text")
        local = name.rsplit("}", 1)[-1].upper()
        _limit(len(local), 128, "XML name")
        stack.append(local)
        if len(stack) == 1 and local != "BWFXML":
            result.unsupported(f"{container}:iXML: unsupported root element")
        if selected is not None:
            raise ValueError("Nested markup inside an iXML text field")
        parents = tuple(stack[:-1])
        if parents in {("BWFXML", "USER"), ("BWFXML", "USER", "SOUNDMINER"),
                       ("BWFXML", "SOUNDMINER", "USER")} and local in _NAMED_FIELDS:
            selected = (_NAMED_FIELDS[local][0], f"{container}:iXML:" + "/".join(stack), len(stack))
            fragments = []
            text_size = 0

    def characters(value):
        nonlocal text_size
        if selected is not None:
            text_size += len(value)
            _limit(text_size, MAX_TEXT_BYTES, "XML field text")
            fragments.append(value)

    def end_element(name):
        nonlocal selected
        if selected is not None and selected[2] == len(stack):
            result.put(selected[0], "".join(fragments), selected[1], 100)
            selected = None
        stack.pop()

    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    parser.StartNamespaceDeclHandler = namespace
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = characters
    try:
        for offset in range(0, len(xml), 4096):
            reader.check()
            parser.Parse(xml[offset:offset + 4096], False)
        parser.Parse("", True)
    except expat.ExpatError as error:
        raise ValueError("Malformed iXML") from error


def _aiff_comments(reader, start, size, result):
    _limit(size, MAX_TAG_BYTES, "COMT tag bytes")
    end = start + size
    count = int.from_bytes(reader.read(start, 2, end), "big")
    _limit(count, MAX_TAG_ITEMS, "Comment count")
    position = start + 2
    for _ in range(count):
        reader.item()
        header = reader.read(position, 8, end)
        length = int.from_bytes(header[6:], "big")
        position += 8
        reader.bounds(position, length + (length & 1), end)
        data = reader.read(position, length, end, text=True, maximum=MAX_TEXT_BYTES)
        result.put("description", _legacy_text(data, "AIFF:COMT", result), "AIFF:COMT", 60)
        position += length + (length & 1)
    if position != end:
        raise ValueError("Invalid AIFF COMT length")


def _container(reader, result, magic):
    header = reader.read(0, 12)
    endian = "little" if magic == b"RIFF" else "big"
    if header[8:] not in ({b"WAVE"} if magic == b"RIFF" else {b"AIFF", b"AIFC"}):
        result.unsupported("Unsupported RIFF/FORM type")
        return
    container = "WAV" if magic == b"RIFF" else "AIFF"
    size = int.from_bytes(header[4:8], endian)
    if size < 4:
        raise ValueError("Invalid RIFF/FORM size")
    end = 8 + size
    reader.bounds(0, end)
    if end < reader.size:
        result.unsupported(f"{container}: trailing bytes outside container not parsed")
    seen_format = False
    for name, offset, length in _chunks(reader, 12, end, endian):
        if (container == "WAV" and name == b"fmt ") or (container == "AIFF" and name == b"COMM"):
            minimum = 16 if container == "WAV" else (22 if header[8:] == b"AIFC" else 18)
            if length < minimum or seen_format:
                raise ValueError("Invalid or duplicate format/common chunk")
            seen_format = True
        elif container == "AIFF" and name == b"SSND" and length < 8:
            raise ValueError("Truncated AIFF SSND header")
        elif container == "WAV" and name == b"bext":
            _limit(length, MAX_TAG_BYTES, "BEXT tag bytes")
            if length < 602:
                raise ValueError("Truncated BEXT fixed structure")
            source = "WAV:bext:Description"
            data = reader.read(offset, 256, text=True)
            result.put("description", _legacy_text(data.split(b"\0", 1)[0], source, result), source, 60)
        elif container == "WAV" and name == b"LIST":
            list_type = reader.read(offset, 4, offset + length)
            if list_type == b"INFO":
                _info(reader, offset + 4, length - 4, result)
        elif name == b"iXML":
            _ixml(reader, offset, length, result, container)
        elif name in {b"ID3 ", b"id3 "}:
            _id3(reader, offset, offset + length, result, container)
        elif container == "AIFF" and name == b"ANNO":
            data = reader.read(offset, length, text=True, maximum=MAX_TEXT_BYTES)
            result.put("description", _legacy_text(data, "AIFF:ANNO", result), "AIFF:ANNO", 50)
        elif container == "AIFF" and name == b"COMT":
            _aiff_comments(reader, offset, length, result)
    if not seen_format:
        raise ValueError("Missing mandatory format/common chunk")


def _vorbis(reader, start, size, result):
    _limit(size, MAX_TAG_BYTES, "Vorbis tag bytes")
    end = start + size
    vendor_size = int.from_bytes(reader.read(start, 4, end), "little")
    _limit(vendor_size, MAX_TEXT_BYTES, "Vorbis encoder text")
    reader.bounds(start + 4, vendor_size, end)
    position = start + 4 + vendor_size
    count = int.from_bytes(reader.read(position, 4, end), "little")
    _limit(count, MAX_TAG_ITEMS, "Vorbis field count")
    position += 4
    for _ in range(count):
        reader.item()
        length = int.from_bytes(reader.read(position, 4, end), "little")
        position += 4
        raw = reader.read(position, length, end, text=True, maximum=MAX_TEXT_BYTES)
        position += length
        try:
            value = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Invalid Vorbis UTF-8") from error
        name, separator, value = value.partition("=")
        if not separator or not name or any(not 32 <= ord(char) <= 126 for char in name):
            raise ValueError("Invalid Vorbis field name")
        name = name.upper()
        if name in _NAMED_FIELDS:
            field, priority = _NAMED_FIELDS[name]
            result.put(field, value, "FLAC:VORBIS:" + name, priority)
    if position != end:
        raise ValueError("Invalid Vorbis comment length")


def _flac(reader, result):
    position = 4
    first = True
    seen_comments = False
    while True:
        reader.item()
        header = reader.read(position, 4)
        kind = header[0] & 127
        size = int.from_bytes(header[1:], "big")
        position += 4
        reader.bounds(position, size)
        if first and (kind != 0 or size != 34):
            raise ValueError("FLAC must start with a 34-byte STREAMINFO")
        if first:
            streaminfo = reader.read(position, 34)
            minimum = int.from_bytes(streaminfo[:2], "big")
            maximum = int.from_bytes(streaminfo[2:4], "big")
            packed = int.from_bytes(streaminfo[10:18], "big")
            if minimum < 16 or maximum < minimum or not packed >> 44 or not 3 <= (packed >> 36) & 31 <= 31:
                raise ValueError("Invalid FLAC STREAMINFO")
        if not first and kind == 0:
            raise ValueError("Duplicate FLAC STREAMINFO")
        if kind == 127:
            raise ValueError("Forbidden FLAC block type")
        if kind == 4:
            if seen_comments:
                raise ValueError("Duplicate FLAC Vorbis comments")
            seen_comments = True
            _vorbis(reader, position, size, result)
        elif kind > 6:
            result.unsupported("FLAC: reserved metadata block not parsed")
        position += size
        first = False
        if header[0] & 128:
            return


def _syncsafe(data):
    if any(byte & 128 for byte in data):
        raise ValueError("Invalid ID3 synchsafe integer")
    value = 0
    for byte in data:
        value = (value << 7) | byte
    return value


def _id3_text(data, encoding):
    try:
        if encoding == 1 and data and not data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            raise ValueError("ID3 UTF-16 text requires BOM")
        return data.decode({0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}[encoding])
    except (UnicodeError, KeyError) as error:
        raise ValueError("Invalid ID3 text encoding") from error


def _id3_value(data, name, source, result, version):
    if not data:
        raise ValueError("Missing ID3 text encoding")
    encoding = data[0]
    if encoding not in ({0, 1} if version == 3 else {0, 1, 2, 3}):
        raise ValueError("Invalid ID3 text encoding marker")
    if name == b"COMM":
        if len(data) < 4:
            raise ValueError("Truncated ID3 comment")
        text = _id3_text(data[4:], encoding)
        descriptor, separator, text = text.partition("\0")
        if not separator:
            raise ValueError("Unterminated ID3 comment descriptor")
        result.put("description", text.lstrip("\ufeff"), source + ":COMM", 50)
    elif name == b"TXXX":
        text = _id3_text(data[1:], encoding)
        descriptor, separator, text = text.partition("\0")
        if not separator:
            raise ValueError("Unterminated ID3 user text descriptor")
        descriptor = descriptor.upper()
        if descriptor in _NAMED_FIELDS:
            field, priority = _NAMED_FIELDS[descriptor]
            result.put(field, text.lstrip("\ufeff"), source + ":TXXX:" + descriptor, priority)
    else:
        result.put("collection", _id3_text(data[1:], encoding), source + ":TALB", 40)


def _id3(reader, start, end, result, container):
    header = reader.read(start, 10, end)
    if header[:3] != b"ID3":
        raise ValueError("Invalid embedded ID3 signature")
    version, revision, flags = header[3:6]
    if version == 255 or revision == 255:
        raise ValueError("Invalid ID3 version")
    size = _syncsafe(header[6:])
    _limit(size, MAX_TAG_BYTES, "ID3 tag bytes")
    footer = 10 if version == 4 and flags & 16 else 0
    reader.bounds(start + 10, size + footer, end)
    source = f"{container}:ID3v2.{version}"
    if version not in (3, 4):
        result.unsupported(f"{source}: unsupported version")
        return
    if flags & (31 if version == 3 else 15):
        raise ValueError("Invalid ID3 header flags")
    if flags & 224:
        result.unsupported(f"{source}: extended/unsynchronised/experimental tags unsupported")
        return
    position = start + 10
    tag_end = position + size
    if footer:
        if reader.read(tag_end, 10, end) != b"3DI" + header[3:]:
            raise ValueError("Invalid ID3 footer")
    count = 0
    while position < tag_end:
        reader.item()
        count += 1
        _limit(count, MAX_TAG_ITEMS, "ID3 frame count")
        identifier = reader.read(position, min(4, tag_end - position), tag_end)
        if not any(identifier):
            while position < tag_end:
                length = min(4096, tag_end - position)
                if any(reader.read(position, length, tag_end, text=True)):
                    raise ValueError("Nonzero ID3 padding")
                position += length
            return
        if len(identifier) != 4 or not all(48 <= byte <= 57 or 65 <= byte <= 90 for byte in identifier):
            raise ValueError("Invalid ID3 frame identifier")
        frame_header = reader.read(position + 4, 6, tag_end)
        length = _syncsafe(frame_header[:4]) if version == 4 else int.from_bytes(frame_header[:4], "big")
        if not length:
            raise ValueError("Zero-size ID3 frame")
        status_flags, format_flags = frame_header[4:]
        if (status_flags & (31 if version == 3 else 143) or
                format_flags & (31 if version == 3 else 176)):
            raise ValueError("Invalid ID3 frame flags")
        position += 10
        reader.bounds(position, length, tag_end)
        if identifier in {b"COMM", b"TXXX", b"TALB"}:
            if format_flags:
                result.unsupported(f"{source}: transformed {identifier.decode('ascii')} frame unsupported")
            else:
                data = reader.read(position, length, tag_end, text=True, maximum=MAX_TEXT_BYTES)
                _id3_value(data, identifier, source, result, version)
        position += length


def _ffmpeg_metadata(path, result, check_cancel):
    ffmpeg = resolve_ffmpeg()
    if ffmpeg is None:
        result.unsupported("FFmpeg metadata fallback unavailable")
        return None
    try:
        probe = probe_audio_with_ffmpeg(path, ffmpeg, check_cancel=check_cancel)
    except FFmpegExitError as error:
        result.unsupported(f"FFmpeg metadata fallback unavailable: {error}")
        return None
    text = probe["metadata"]
    if not text.startswith(";FFMETADATA1\n"):
        raise ValueError("Invalid FFmpeg metadata header")
    key, value = [], []
    in_value = False
    escaped = False
    section = "global"
    count = 0
    for character in text + "\n":
        if check_cancel is not None and character == "\n":
            check_cancel()
        target = value if in_value else key
        if escaped:
            target.append(character)
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == "=" and not in_value:
            in_value = True
        elif character == "\n":
            name = "".join(key).strip()
            if name.startswith("[") and not in_value:
                section = "stream" if name == "[STREAM]" else "ignored"
            elif in_value and section != "ignored":
                count += 1
                _limit(count, MAX_TAG_ITEMS, "FFmpeg tag count")
                mapping = _NAMED_FIELDS.get(name.upper())
                if mapping:
                    field, priority = mapping
                    result.put(field, "".join(value), f"FFmpeg:{section}:{name}", priority)
            key, value = [], []
            in_value = False
        else:
            target.append(character)
    for warning in probe["warnings"]:
        result.warn(warning)
    return probe["technical"]


def extract_metadata(path, check_cancel=None) -> dict:
    """Return version/state/fields/provenance/warnings from existing embedded tags.

    check_cancel is a no-argument checkpoint callback; its exceptions propagate.
    Invalid/truncated metadata and resource ceilings raise ValueError; OS/read
    errors raise OSError. Native parsing opens input read-only and unbuffered
    to prevent read-ahead into audio data. The optional FFmpeg fallback uses
    bounded stream-copy metadata probing, with no sample decoding.
    """
    if check_cancel is not None:
        check_cancel()
    result = _Result()
    technical = None
    with open(path, "rb", buffering=0) as handle:
        reader = _Reader(handle, check_cancel)
        if not reader.size:
            raise ValueError("Empty input file")
        prefix = reader.read(0, min(3, reader.size))
        if prefix == b"ID3":
            _id3(reader, 0, reader.size, result, "MP3")
        else:
            magic = reader.read(0, min(4, reader.size))
            if magic in {b"RIFF", b"FORM"}:
                _container(reader, result, magic)
            elif magic == b"fLaC":
                _flac(reader, result)
            elif magic in {b"RF64", b"BW64", b"RIFX", b"riff"}:
                technical = _ffmpeg_metadata(path, result, check_cancel)
            elif magic == b"OggS" or Path(path).suffix.lower() in {".ogg", ".opus", ".mp3", ".aac", ".m4a", ".wma"}:
                technical = _ffmpeg_metadata(path, result, check_cancel)
            elif Path(path).suffix.lower() in {".wav", ".wave", ".bwf", ".aif", ".aiff", ".aifc", ".flac"}:
                raise ValueError("Unrecognised or corrupt audio container header")
            else:
                result.unsupported("Unsupported format or no leading ID3v2 tag; audio/trailers not scanned")
        reader.stable()
    finished = result.finish()
    if technical is not None:
        finished["technical"] = technical
    return finished
