"""Shared, I/O-free discovery policy for macOS archive metadata.

Discovery reserves the directory basename __MACOSX (case-insensitive for
Windows libraries) and the filename prefix ._, regardless of extension or
contents. These are naming exclusions, not proof of AppleDouble content.
A genuine WAV with a reserved name must be renamed/moved to be discovered;
checking every such file during traversal would add blocking filesystem I/O.
Metadata readers can independently check bytes they already read using
has_appledouble_magic. None of these helpers opens, modifies, or deletes files.
"""


def is_reserved_audio_directory(name: str) -> bool:
    """Return whether a directory basename is reserved for macOS metadata."""
    return name.casefold() == '__macosx'


def is_reserved_audio_filename(name: str) -> bool:
    """Return whether a filename basename uses the reserved sidecar prefix."""
    return name.startswith('._')


def is_reserved_indexed_audio(path: str, file_name: str = "") -> bool:
    parts = path.replace("\\", "/").split("/")
    return (is_reserved_audio_filename(file_name) or is_reserved_audio_filename(parts[-1])
            or any(is_reserved_audio_directory(part) for part in parts[:-1]))


# Searches and folder counts use catalog names without probing filesystem paths.
VISIBLE_INDEXED_AUDIO = ("a.file_name NOT GLOB '._*' AND "
                         "instr(lower('/' || replace(a.parent_path, char(92), '/') || '/'), '/__macosx/')=0")


def has_appledouble_magic(header: bytes) -> bool:
    """Check existing leading bytes for big-endian AppleDouble magic.

    This identifies a signature, not a fully validated AppleDouble structure.
    Short or nonmatching headers return False; this is independent of filename.
    Pass bytes starting at file offset zero during metadata reading, not paths.
    """
    return header.startswith(b'\x00\x05\x16\x07')
