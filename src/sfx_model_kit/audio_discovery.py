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


def has_appledouble_magic(header: bytes) -> bool:
    """Check existing leading bytes for big-endian AppleDouble magic.

    This identifies a signature, not a fully validated AppleDouble structure.
    Short or nonmatching headers return False; this is independent of filename.
    Pass bytes starting at file offset zero during metadata reading, not paths.
    """
    return header.startswith(b'\x00\x05\x16\x07')
