import ctypes
import os
import shutil

from .request_context import checkpoint


COPY_BLOCK_BYTES = 1024 * 1024
MAX_STAGING_BYTES = 64 * 1024 * 1024
FREE_SPACE_RESERVE_BYTES = 64 * 1024 * 1024


def is_network_source(source):
    if os.name != "nt":
        return False
    drive_type = ctypes.windll.kernel32.GetDriveTypeW
    drive_type.argtypes = [ctypes.c_wchar_p]
    drive_type.restype = ctypes.c_uint
    return drive_type(source.anchor) == 4


def stage_preview_source(source, destination):
    checkpoint()
    if not is_network_source(source):
        return source
    size = source.stat().st_size
    if size > MAX_STAGING_BYTES or shutil.disk_usage(destination.parent).free < size + FREE_SPACE_RESERVE_BYTES:
        return source
    created = False
    try:
        with source.open("rb") as reader:
            with destination.open("xb") as writer:
                created = True
                remaining = size
                while remaining:
                    checkpoint()
                    block = reader.read(min(COPY_BLOCK_BYTES, remaining))
                    checkpoint()
                    if not block:
                        raise ValueError("源文件在生成波形时发生变化，请重新选择素材")
                    writer.write(block)
                    remaining -= len(block)
                checkpoint()
                if reader.read(1):
                    raise ValueError("源文件在生成波形时发生变化，请重新选择素材")
                checkpoint()
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    return destination
