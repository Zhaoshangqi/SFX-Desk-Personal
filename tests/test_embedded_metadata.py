import builtins
import importlib
import struct

import pytest


def test_extractor_module_exists():
    assert importlib.util.find_spec("sfx_model_kit.embedded_metadata") is not None


@pytest.fixture
def metadata():
    return importlib.import_module("sfx_model_kit.embedded_metadata")


def chunk(name, payload, endian="little"):
    return name + len(payload).to_bytes(4, endian) + payload + b"\0" * (len(payload) % 2)


def wave(*chunks):
    payload = b"WAVE" + chunk(b"fmt ", struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16))
    payload += b"".join(chunks) + chunk(b"data", b"\0\0")
    return b"RIFF" + len(payload).to_bytes(4, "little") + payload


def aiff(*chunks, kind=b"AIFF"):
    common = struct.pack(">hIh", 1, 1, 16) + bytes.fromhex("400bfa00000000000000")
    if kind == b"AIFC":
        common += b"NONE\0\0"
    payload = kind + chunk(b"COMM", common, "big") + b"".join(chunks)
    payload += chunk(b"SSND", b"\0" * 10, "big")
    return b"FORM" + len(payload).to_bytes(4, "big") + payload


def info(**tags):
    return chunk(b"LIST", b"INFO" + b"".join(chunk(key.encode("ascii"), value) for key, value in tags.items()))


def bext(description):
    return chunk(b"bext", description.ljust(256, b"\0") + b"\0" * 346)


def syncsafe(number):
    return bytes((number >> shift) & 127 for shift in (21, 14, 7, 0))


def frame(name, payload, version=4, flags=b"\0\0"):
    size = syncsafe(len(payload)) if version == 4 else len(payload).to_bytes(4, "big")
    return name + size + flags + payload


def id3(*frames, version=4, flags=0):
    payload = b"".join(frames)
    return b"ID3" + bytes((version, 0, flags)) + syncsafe(len(payload)) + payload


def flac_block(kind, payload, last=False):
    return bytes((kind | (128 if last else 0),)) + len(payload).to_bytes(3, "big") + payload


def flac(*entries):
    vendor = b"test encoder, not the sound-library vendor"
    comments = len(vendor).to_bytes(4, "little") + vendor + len(entries).to_bytes(4, "little")
    for entry in entries:
        encoded = entry.encode("utf-8")
        comments += len(encoded).to_bytes(4, "little") + encoded
    streaminfo = bytes.fromhex("00100010") + b"\0" * 6
    streaminfo += ((8000 << 44) | (15 << 36) | 1).to_bytes(8, "big") + b"\0" * 16
    return b"fLaC" + flac_block(0, streaminfo) + flac_block(4, comments, last=True)


def write_media(tmp_path, data, suffix=".wav"):
    path = tmp_path / ("synthetic" + suffix)
    path.write_bytes(data)
    return path


def test_api_and_bext_description(tmp_path, metadata):
    path = write_media(tmp_path, wave(bext(b"Metal door closes")))
    assert metadata.VERSION == "embedded-tags-v2"
    assert metadata.extract_metadata(path) == {
        "version": 1, "state": "extracted", "fields": {"description": "Metal door closes"},
        "provenance": {"description": "WAV:bext:Description"}, "warnings": [],
    }


@pytest.mark.parametrize("encoding", ["utf-8", "cp936"])
def test_riff_chinese_and_odd_padding(tmp_path, metadata, encoding):
    path = write_media(tmp_path, wave(chunk(b"JUNK", b"x"), info(
        ICMT="中文金属声".encode(encoding) + b"\0", IKEY="撞击; 门".encode(encoding), IPRD=b"Library")))
    result = metadata.extract_metadata(path)
    assert result["fields"] == {"description": "中文金属声", "keywords": "撞击; 门", "collection": "Library"}
    assert result["provenance"]["description"] == "WAV:INFO:ICMT"
    assert any(encoding in warning for warning in result["warnings"])


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "gbk"])
def test_ixml_namespaces_case_encoding_and_precedence(tmp_path, metadata, encoding):
    xml = ('<?xml version="1.0" encoding="' + encoding + '"?>'
           '<ix:BwFXML xmlns:ix="urn:test"><ix:User><ix:SoundMiner>'
           '<ix:description>大门关闭</ix:description><ix:KEYWORDS>金属; 门</ix:KEYWORDS>'
           '<ix:library>中国素材库</ix:library><ix:manufacturer>录音团队</ix:manufacturer>'
           '</ix:SoundMiner></ix:User></ix:BwFXML>').encode(encoding)
    path = write_media(tmp_path, wave(bext(b"short text"), info(ICMT=b"other"), chunk(b"iXML", xml)))
    result = metadata.extract_metadata(path)
    assert result["fields"] == {"description": "大门关闭", "keywords": "金属; 门", "collection": "中国素材库", "vendor": "录音团队"}
    assert result["provenance"]["description"] == "WAV:iXML:BWFXML/USER/SOUNDMINER/DESCRIPTION"
    assert any("conflict" in warning for warning in result["warnings"])


def test_ixml_ignores_unrelated_descriptions(tmp_path, metadata):
    xml = b"<BWFXML><DEVICE><DESCRIPTION>not the audio</DESCRIPTION></DEVICE><USER><KEYWORDS>rain</KEYWORDS></USER></BWFXML>"
    result = metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", xml))))
    assert result["fields"] == {"keywords": "rain"}


@pytest.mark.parametrize("kind", [b"AIFF", b"AIFC"])
def test_aiff_annotations_and_id3(tmp_path, metadata, kind):
    tags = id3(frame(b"TXXX", b"\x03KEYWORDS\0rain; wet"))
    path = write_media(tmp_path, aiff(chunk(b"ANNO", b"Rain recording", "big"), chunk(b"ID3 ", tags, "big"), kind=kind), ".aiff")
    result = metadata.extract_metadata(path)
    assert result["fields"] == {"description": "Rain recording", "keywords": "rain; wet"}
    assert result["provenance"]["description"] == "AIFF:ANNO"


def test_aiff_comt(tmp_path, metadata):
    comment = b"Door slam"
    payload = b"\0\1" + b"\0" * 6 + len(comment).to_bytes(2, "big") + comment + b"\0"
    result = metadata.extract_metadata(write_media(tmp_path, aiff(chunk(b"COMT", payload, "big")), ".aif"))
    assert result["fields"]["description"] == "Door slam"
    assert result["provenance"]["description"] == "AIFF:COMT"


def test_flac_utf8_explicit_tags_not_encoder_vendor(tmp_path, metadata):
    path = write_media(tmp_path, flac("description=打击声", "KEYWORDS=金属", "LIBRARY=素材集", "MANUFACTURER=录音室"), ".flac")
    result = metadata.extract_metadata(path)
    assert result["fields"] == {"description": "打击声", "keywords": "金属", "collection": "素材集", "vendor": "录音室"}
    assert result["provenance"]["description"] == "FLAC:VORBIS:DESCRIPTION"
    assert "vendor" not in metadata.extract_metadata(write_media(tmp_path, flac(), ".flac"))["fields"]


@pytest.mark.parametrize("version,encoding,marker", [(3, "utf-16", b"\x01"), (4, "utf-8", b"\x03"), (4, "utf-16-be", b"\x02")])
def test_mp3_comments_and_user_text(tmp_path, metadata, version, encoding, marker):
    comment = marker + b"zho" + "\0真实雨声".encode(encoding)
    keywords = marker + "KEYWORDS\0雨; 风".encode(encoding)
    tags = id3(frame(b"COMM", comment, version), frame(b"TXXX", keywords, version),
               frame(b"TALB", marker + "Field recordings".encode(encoding), version), version=version)
    result = metadata.extract_metadata(write_media(tmp_path, tags + b"\xff\xfb" + b"\0" * 128, ".mp3"))
    assert result["fields"] == {"description": "真实雨声", "keywords": "雨; 风", "collection": "Field recordings"}
    assert result["provenance"]["description"].startswith("MP3:ID3v2.")


@pytest.mark.parametrize("data,suffix", [(wave(), ".wav"), (aiff(), ".aiff"), (flac(), ".flac"), (id3(), ".mp3")])
def test_parsed_without_target_fields_is_empty(tmp_path, metadata, data, suffix):
    result = metadata.extract_metadata(write_media(tmp_path, data, suffix))
    assert result == {"version": 1, "state": "empty", "fields": {}, "provenance": {}, "warnings": []}


@pytest.mark.parametrize("data,suffix", [(b"OggS" + b"\0" * 30, ".ogg"), (b"RF64" + b"\xff" * 4 + b"WAVE", ".wav"),
                                        (id3(version=2), ".mp3"), (id3(flags=128), ".mp3"), (b"\xff\xfb" + b"\0" * 128, ".mp3")])
def test_unparsed_is_unsupported_not_empty(tmp_path, metadata, data, suffix):
    result = metadata.extract_metadata(write_media(tmp_path, data, suffix))
    assert result["state"] == "unsupported"
    assert result["fields"] == result["provenance"] == {}
    assert result["warnings"]


@pytest.mark.parametrize("data,suffix", [(b"RIFF", ".wav"), (wave()[:-1], ".wav"),
                                        (b"fLaC\x80\0\0\x22", ".flac"), (b"ID3\x04\0\0\x7f\x7f\x7f\x7f", ".mp3"),
                                        (wave(chunk(b"bext", b"short")), ".wav"), (wave(chunk(b"iXML", b"<BWFXML>")), ".wav")])
def test_corruption_is_error(tmp_path, metadata, data, suffix):
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, data, suffix))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_dtd_and_entities_rejected(tmp_path, metadata, encoding):
    xml = ('<?xml version="1.0" encoding="' + encoding + '"?><!DOCTYPE BWFXML [<!ENTITY bad "expanded">]>'
           '<BWFXML><USER><DESCRIPTION>&bad;</DESCRIPTION></USER></BWFXML>').encode(encoding)
    with pytest.raises(ValueError, match="DTD|entity"):
        metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", xml))))


def test_missing_file_is_oserror(tmp_path, metadata):
    with pytest.raises(OSError):
        metadata.extract_metadata(tmp_path / "missing.wav")


def test_cancellation_propagates_unchanged(tmp_path, metadata):
    path = write_media(tmp_path, wave(info(ICMT=b"door")))
    error = RuntimeError("cancel sentinel")
    calls = []

    def check_cancel():
        calls.append(True)
        if len(calls) == 4:
            raise error

    with pytest.raises(RuntimeError) as caught:
        metadata.extract_metadata(path, check_cancel)
    assert caught.value is error


def test_source_bytes_unchanged(tmp_path, metadata):
    data = wave(info(ICMT=b"unchanged"))
    path = write_media(tmp_path, data)
    before = path.stat().st_mtime_ns
    metadata.extract_metadata(path)
    assert path.read_bytes() == data
    assert path.stat().st_mtime_ns == before


def guarded_reads(monkeypatch, metadata, allowed):
    original_open = builtins.open
    reads = []

    class Guard:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.handle.close()

        def fileno(self):
            return self.handle.fileno()

        def seek(self, offset):
            return self.handle.seek(offset)

        def read(self, size):
            start = self.handle.tell()
            assert size >= 0
            assert any(low <= start and start + size <= high for low, high in allowed), (start, size)
            reads.append((start, size))
            return self.handle.read(size)

    def open_guard(path, mode, buffering):
        assert mode == "rb" and buffering == 0
        return Guard(original_open(path, mode, buffering=buffering))

    monkeypatch.setattr(metadata, "open", open_guard, raising=False)
    return reads


@pytest.mark.parametrize("container", ["wav", "aiff", "flac", "mp3"])
def test_no_audio_artwork_or_unknown_payload_reads(tmp_path, metadata, monkeypatch, container):
    if container == "wav":
        audio = chunk(b"data", b"audio-must-not-be-read")
        prefix = wave()[:-10]
        unknown = chunk(b"JUNK", b"private-must-not-be-read")
        tail = info(ICMT=b"after audio")
        body = prefix[8:] + audio + unknown + tail
        data = b"RIFF" + len(body).to_bytes(4, "little") + body
        allowed = [(0, len(prefix) + 8),
                   (len(prefix) + len(audio), len(prefix) + len(audio) + 8),
                   (len(prefix) + len(audio) + len(unknown), len(data))]
    elif container == "aiff":
        prefix = aiff()[:-18]
        audio = chunk(b"SSND", b"\0" * 8 + b"audio-must-not-be-read", "big")
        tail = chunk(b"ANNO", b"after audio", "big")
        body = prefix[8:] + audio + tail
        data = b"FORM" + len(body).to_bytes(4, "big") + body
        allowed = [(0, len(prefix) + 8), (len(prefix) + len(audio), len(data))]
    elif container == "flac":
        data = flac("DESCRIPTION=before audio") + b"audio-must-not-be-read"
        allowed = [(0, len(flac("DESCRIPTION=before audio")))]
    else:
        picture = frame(b"APIC", b"artwork-must-not-be-read")
        audio_frame = frame(b"GEOB", b"embedded-audio-must-not-be-read")
        tags = id3(picture, audio_frame, frame(b"COMM", b"\x03eng\0before audio"))
        data = tags + b"\xff\xfb" + b"audio-must-not-be-read"
        allowed = [(0, 20), (10 + len(picture), 20 + len(picture)),
                   (10 + len(picture) + len(audio_frame), len(tags))]
    path = write_media(tmp_path, data, "." + container)
    reads = guarded_reads(monkeypatch, metadata, allowed)
    result = metadata.extract_metadata(path)
    assert result["state"] == "extracted"
    assert reads


@pytest.mark.parametrize("tag", ["INFO", "XML", "ID3", "BEXT", "VORBIS"])
def test_oversize_declared_tag_rejected_before_payload_read(tmp_path, metadata, monkeypatch, tag):
    huge = metadata.MAX_TAG_BYTES + 2
    if tag == "ID3":
        prefix = b"ID3\x04\0\0" + syncsafe(huge)
        suffix = ".mp3"
    elif tag == "VORBIS":
        prefix = flac()[:42] + bytes((132,)) + huge.to_bytes(3, "big")
        suffix = ".flac"
    else:
        name = {"INFO": b"LIST", "XML": b"iXML", "BEXT": b"bext"}[tag]
        prefix = b"RIFF" + (huge + 12).to_bytes(4, "little") + b"WAVE" + name + huge.to_bytes(4, "little")
        suffix = ".wav"
    path = tmp_path / ("sparse" + suffix)
    with path.open("wb") as handle:
        handle.write(prefix)
        if tag == "INFO":
            handle.write(b"INFO")
        handle.seek(len(prefix) + huge - 1)
        handle.write(b"\0")
    allowed = [(0, len(prefix) + (4 if tag == "INFO" else 0))]
    guarded_reads(monkeypatch, metadata, allowed)
    with pytest.raises(ValueError, match="limit"):
        metadata.extract_metadata(path)


@pytest.mark.parametrize("budget,value", [("MAX_CHUNKS", 2), ("MAX_HEADER_BYTES", 20), ("MAX_TOTAL_TAG_BYTES", 5)])
def test_global_budgets(tmp_path, metadata, monkeypatch, budget, value):
    path = write_media(tmp_path, wave(info(ICMT=b"first", IKEY=b"second")))
    monkeypatch.setattr(metadata, budget, value)
    with pytest.raises(ValueError, match="limit"):
        metadata.extract_metadata(path)


@pytest.mark.parametrize("payload", [
    b"<BWFXML>" + b"<x>" * 33 + b"</x>" * 33 + b"</BWFXML>",
    b"<BWFXML>" + b"<x/>" * 4097 + b"</BWFXML>",
    b"<BWFXML><USER><DESCRIPTION>" + b"x" * 65537 + b"</DESCRIPTION></USER></BWFXML>",
], ids=["depth", "nodes", "field"])
def test_xml_complexity_limits(tmp_path, metadata, payload):
    with pytest.raises(ValueError, match="limit"):
        metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", payload))))


@pytest.mark.parametrize("data,suffix", [
    (b"RIFF\x04\0\0\0WAVE", ".wav"),
    (b"FORM\0\0\0\x04AIFF", ".aiff"),
    (wave(chunk(b"fmt ", b"bad")), ".wav"),
    (aiff(chunk(b"COMM", b"bad", "big")), ".aiff"),
    (b"fLaC" + flac_block(0, b"\0" * 34, last=True), ".flac"),
])
def test_mandatory_structural_headers_not_silently_empty(tmp_path, metadata, data, suffix):
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, data, suffix))


def test_nul_join_does_not_exceed_output_limit(tmp_path, metadata):
    text = b"x\0" * (metadata.MAX_TEXT_BYTES // 2)
    with pytest.raises(ValueError, match="limit"):
        metadata.extract_metadata(write_media(tmp_path, wave(info(ICMT=text))))


@pytest.mark.parametrize("payload", [b"", b"\0" * 9, b"ICMT\xff\xff\xff\xff", b"ICMT\x01\0\0\0x"])
def test_info_bad_children_and_missing_padding(tmp_path, metadata, payload):
    if not payload:
        payload = b"ICMT"
    data = wave(chunk(b"LIST", b"INFO" + payload))
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, data))


@pytest.mark.parametrize("variant", ["bad_syncsafe", "truncated_frame", "bad_padding", "zero_frame", "bad_footer"])
def test_id3_corruption_variants(tmp_path, metadata, variant):
    payloads = {
        "bad_syncsafe": b"ID3\x04\0\0\x80\0\0\0",
        "truncated_frame": id3(b"COMM\0\0\0\x70\0\0x"),
        "bad_padding": id3(b"\0" * 10 + b"x"),
        "zero_frame": id3(b"COMM" + b"\0" * 6),
        "bad_footer": id3(flags=16) + b"incorrect!",
    }
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, payloads[variant], ".mp3"))


def test_id3_valid_footer_and_partial_unsupported(tmp_path, metadata):
    tag = id3(frame(b"TXXX", b"\x03DESCRIPTION\0complete"), frame(b"COMM", b"compressed", flags=b"\0\x08"), flags=16)
    data = tag + b"3DI" + tag[3:10]
    result = metadata.extract_metadata(write_media(tmp_path, data, ".mp3"))
    assert result["fields"] == {"description": "complete"}
    assert result["state"] == "extracted"
    assert any("unsupported" in warning for warning in result["warnings"])


def test_conflicts_first_value_and_warning_cap(tmp_path, metadata):
    data = flac(*(f"DESCRIPTION=value{number}" for number in range(100)))
    result = metadata.extract_metadata(write_media(tmp_path, data, ".flac"))
    assert result["fields"]["description"] == "value0"
    assert len(result["warnings"]) <= metadata.MAX_WARNINGS


def test_cancel_inside_xml_and_file_closes(tmp_path, metadata, monkeypatch):
    xml = b"<BWFXML><USER><DESCRIPTION>cancel</DESCRIPTION></USER></BWFXML>"
    path = write_media(tmp_path, wave(chunk(b"iXML", xml)))
    error = OSError("cancel within XML")
    calls = []
    original_open = builtins.open
    handles = []

    def open_record(*args, **kwargs):
        handle = original_open(*args, **kwargs)
        handles.append(handle)
        return handle

    def check_cancel():
        calls.append(True)
        if len(calls) == 15:
            raise error

    monkeypatch.setattr(metadata, "open", open_record, raising=False)
    with pytest.raises(OSError) as caught:
        metadata.extract_metadata(path, check_cancel)
    assert caught.value is error
    assert all(handle.closed for handle in handles)


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be", "iso-8859-1"])
def test_xml_declared_encoding_variants(tmp_path, metadata, encoding):
    xml = ('<?xml version="1.0" encoding="' + encoding + '"?>'
           '<BWFXML><USER><DESCRIPTION>caf\u00e9 &amp; rain</DESCRIPTION></USER></BWFXML>').encode(encoding)
    result = metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", xml))))
    assert result["fields"]["description"] == "caf\u00e9 & rain"


@pytest.mark.parametrize("payload", [
    b'<?xml version="1.0" encoding="unknown-encoding"?><BWFXML/>',
    b'<!DOCTYPE BWFXML SYSTEM "file:///E:/never-read"><BWFXML/>',
    b'<BWFXML><USER><DESCRIPTION>&unknown;</DESCRIPTION></USER></BWFXML>',
    b'<BWFXML><USER><DESCRIPTION><nested>not plain text</nested></DESCRIPTION></USER></BWFXML>',
])
def test_xml_invalid_and_external_input(tmp_path, metadata, payload):
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", payload))))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_conflicting_bom_and_declaration_rejected(tmp_path, metadata, encoding):
    xml = '<?xml version="1.0" encoding="iso-8859-1"?><BWFXML><USER><DESCRIPTION>text</DESCRIPTION></USER></BWFXML>'
    bom = b"\xef\xbb\xbf" if encoding == "utf-8" else b""
    with pytest.raises(ValueError, match="encoding"):
        metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", bom + xml.encode(encoding)))))


def test_xml_undeclared_utf16_without_bom(tmp_path, metadata):
    xml = "<BWFXML><USER><DESCRIPTION>中文</DESCRIPTION></USER></BWFXML>".encode("utf-16-le")
    result = metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", xml))))
    assert result["fields"]["description"] == "中文"


@pytest.mark.parametrize("payload", [
    b"ICMT\xff\xff\xff\xff", b"data\xff\xff\xff\xff", b"JUNK\xff\xff\xff\xff",
])
def test_huge_truncated_riff_sizes(tmp_path, metadata, payload):
    body = wave()[:-10][8:] + payload
    data = b"RIFF" + len(body).to_bytes(4, "little") + body
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, data))


@pytest.mark.parametrize("variant", ["vendor_length", "item_count", "item_length", "utf8", "missing_equals", "trailing", "duplicate", "reserved"])
def test_flac_bad_comment_structures(tmp_path, metadata, variant):
    payloads = {
        "vendor_length": b"\xff" * 4,
        "item_count": b"\0" * 4 + b"\xff" * 4,
        "item_length": b"\0" * 4 + b"\1\0\0\0" + b"\xff" * 4,
        "utf8": b"\0" * 4 + b"\1\0\0\0" + b"\2\0\0\0" + b"=\xff",
        "missing_equals": b"\0" * 4 + b"\1\0\0\0" + b"\1\0\0\0" + b"X",
        "trailing": b"\0" * 9,
    }
    if variant == "duplicate":
        data = flac()[:42] + flac_block(4, b"\0" * 8) + flac_block(4, b"\0" * 8, last=True)
    elif variant == "reserved":
        data = flac()[:42] + flac_block(127, b"", last=True)
    else:
        data = flac()[:42] + flac_block(4, payloads[variant], last=True)
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, data, ".flac"))


@pytest.mark.parametrize("tag", ["COMM", "TXXX", "TALB"])
def test_transformed_only_target_is_unsupported(tmp_path, metadata, tag):
    tags = id3(frame(tag.encode("ascii"), b"encrypted", flags=b"\0\x04"))
    result = metadata.extract_metadata(write_media(tmp_path, tags, ".mp3"))
    assert result["state"] == "unsupported" and result["fields"] == {}


@pytest.mark.parametrize("name,payload", [
    (b"COMM", b"\x03en"), (b"COMM", b"\x03engno-separator"),
    (b"TXXX", b"\x03no-separator"), (b"TXXX", b"\x01no-bom"),
    (b"TALB", b"\x07bad-marker"), (b"TALB", b"\x03\xff"),
])
def test_id3_malformed_text(tmp_path, metadata, name, payload):
    with pytest.raises(ValueError):
        metadata.extract_metadata(write_media(tmp_path, id3(frame(name, payload)), ".mp3"))


def test_titles_artists_and_encoder_do_not_become_description_or_vendor(tmp_path, metadata):
    values = [
        (wave(info(INAM=b"Title", IART=b"Artist", ISFT=b"Encoder")), ".wav"),
        (flac("TITLE=Title", "ARTIST=Artist", "ENCODER=Encoder"), ".flac"),
        (id3(frame(b"TIT2", b"\x03Title"), frame(b"TPE1", b"\x03Artist"), frame(b"TSSE", b"\x03Encoder")), ".mp3"),
    ]
    for data, suffix in values:
        result = metadata.extract_metadata(write_media(tmp_path, data, suffix))
        assert result["state"] == "empty" and result["fields"] == {}


@pytest.mark.parametrize("suffix", [".wav", ".aiff", ".flac", ".mp3"])
def test_open_failures_propagate(tmp_path, metadata, monkeypatch, suffix):
    error = PermissionError("read denied")

    def denied(*args, **kwargs):
        raise error

    monkeypatch.setattr(metadata, "open", denied, raising=False)
    with pytest.raises(PermissionError) as caught:
        metadata.extract_metadata(tmp_path / ("denied" + suffix))
    assert caught.value is error


@pytest.mark.parametrize("failure", ["oserror", "short_read"])
def test_read_failures_not_empty(tmp_path, metadata, monkeypatch, failure):
    path = write_media(tmp_path, wave(info(ICMT=b"text")))
    original_open = builtins.open
    error = OSError("device read failure")
    handles = []

    class BrokenRead:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.handle.close()

        def fileno(self):
            return self.handle.fileno()

        def seek(self, offset):
            return self.handle.seek(offset)

        def read(self, size):
            if failure == "oserror":
                raise error
            return b""

    def broken_open(*args, **kwargs):
        handle = original_open(*args, **kwargs)
        handles.append(handle)
        return BrokenRead(handle)

    monkeypatch.setattr(metadata, "open", broken_open, raising=False)
    with pytest.raises(OSError if failure == "oserror" else ValueError) as caught:
        metadata.extract_metadata(path)
    if failure == "oserror":
        assert caught.value is error
    assert all(handle.closed for handle in handles)


def test_changed_file_detected_without_source_mutation(tmp_path, metadata, monkeypatch):
    path = write_media(tmp_path, wave())
    original_fstat = metadata.os.fstat
    calls = []

    def changed_fstat(descriptor):
        calls.append(True)
        actual = original_fstat(descriptor)
        if len(calls) == 1:
            return actual
        from types import SimpleNamespace
        return SimpleNamespace(st_size=actual.st_size + 1, st_mtime_ns=actual.st_mtime_ns)

    monkeypatch.setattr(metadata.os, "fstat", changed_fstat)
    with pytest.raises(OSError, match="changed"):
        metadata.extract_metadata(path)


@pytest.mark.parametrize("variant", ["uri", "declarations", "attribute_name"])
def test_xml_namespace_and_attribute_expansion_limits(tmp_path, metadata, variant):
    if variant == "uri":
        xml = b'<BWFXML xmlns:test="' + b"u" * 1025 + b'"><test:x/></BWFXML>'
    elif variant == "declarations":
        declarations = b" ".join(f'xmlns:ns{number}="urn:{number}"'.encode("ascii") for number in range(1025))
        xml = b"<BWFXML " + declarations + b"/>"
    else:
        xml = b"<BWFXML " + b"a" * 129 + b'="value"/>'
    with pytest.raises(ValueError, match="limit"):
        metadata.extract_metadata(write_media(tmp_path, wave(chunk(b"iXML", xml))))


def test_metadata_results_are_json_safe_and_do_not_infer_from_filename(tmp_path, metadata):
    import json

    path = tmp_path / "Huge explosion vendor-name collection-name.wav"
    path.write_bytes(wave())
    result = metadata.extract_metadata(str(path))
    assert json.loads(json.dumps(result, ensure_ascii=False)) == result
    assert result["fields"] == {}
