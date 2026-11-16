import hashlib
import json
from pathlib import Path

from .restart_cache import file_identity


def translation_binding(model_root, prepared):
    folder = Path(model_root) / 'translation'
    try:
        raw = (folder / 'manifest.json').read_bytes()
        manifest = json.loads(raw)
        files = manifest['files']
        if not isinstance(files, dict) or any(Path(name).name != name for name in files):
            return None
        return ['marian-native-terms-beam4-runs-v4', prepared, hashlib.sha256(raw).hexdigest(),
                [file_identity(folder / name) for name in sorted(files)]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
