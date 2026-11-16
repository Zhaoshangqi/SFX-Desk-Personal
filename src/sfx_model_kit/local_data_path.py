import os
from pathlib import Path, PureWindowsPath


def local_data_path(path, *, windows=None):
    windows = os.name == "nt" if windows is None else windows
    if windows:
        parsed = PureWindowsPath(path)
        drive = parsed.drive.removeprefix("\\\\?\\")
        return parsed.is_absolute() and ".." not in parsed.parts and len(drive) == 2 and drive[0].isalpha() and drive[1] == ":"
    parsed = Path(path)
    return parsed.is_absolute() and ".." not in parsed.parts
