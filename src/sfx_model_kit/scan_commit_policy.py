import os

from . import gpu_components


def vector_commit_size(paths):
    override = os.environ.get('SFX_SCAN_VECTOR_BATCH')
    if override is not None:
        try:
            limit = int(override)
        except ValueError:
            return 16
        return limit if limit in (16, 32, 64, 128) else 16
    return 16 if gpu_components.network_sources(paths) else 128
