"""Optional exact-batch restart cache; never constructs a tokenizer or session.

Binding is captured once, before lazy text components load. Observed file or
runtime-policy drift permanently disables this instance; a binding is never
refreshed around an already-loaded session. File identities are filesystem
identities, not cryptographic model verification; model files must be immutable.
RestartCache bounds retained payloads to 4 MiB / 128 requests (SQLite page and
journal overhead are not included). Text keys retain order, whitespace and
duplicates, with <=4096 total characters and <=128 rows per request.
"""

import json
from pathlib import Path
import sqlite3

import numpy as np

from .request_context import checkpoint
from .local_data_path import local_data_path
from .restart_cache import RestartCache, file_identity


PAYLOAD_HEADER = b'SFX-TEXT-1:float32-le:512\x00'
MAX_BYTES = 4 * 1024 * 1024
MAX_ENTRIES = 128
MAX_CHARACTERS = 4096
DIMENSION = 512


class TextEmbeddingRestart:
    def __init__(self, path, text_encoder, text_tokenizer, policy, *, checkpoint_fn=checkpoint):
        self._cache = None
        self._paths = (Path(text_encoder), Path(text_tokenizer))
        self._policy = policy
        self._checkpoint = checkpoint_fn
        self.disabled = False
        self._binding = None
        self._checkpoint()
        try:
            source = Path(path).expanduser()
            resolved = source.resolve()
        except OSError:
            self.disabled = True
        if not self.disabled:
            if not local_data_path(resolved):
                raise ValueError('Text embedding cache requires a local absolute path')
            self._cache = RestartCache(resolved, max_bytes=MAX_BYTES, max_entries=MAX_ENTRIES)
            try:
                self._binding = self._capture()
            except (OSError, ValueError, TypeError):
                self.disabled = True
        self._checkpoint()

    def _capture(self):
        if not local_data_path(self._cache.path.resolve()):
            raise ValueError('Text embedding cache requires a local absolute path')
        identities = [file_identity(path) for path in self._paths]
        if any(len(identity) != 6 for identity in identities):
            raise ValueError('Missing model identity')
        return json.dumps(dict(schema='text-embedding-restart-v1', files=identities,
                               policy=self._policy()), sort_keys=True, separators=(',', ':'), allow_nan=False)

    def check_binding(self):
        self._checkpoint()
        if not self.disabled:
            try:
                if self._capture() != self._binding:
                    self.disabled = True
            except (OSError, ValueError, TypeError):
                self.disabled = True
        self._checkpoint()
        return not self.disabled

    def _key(self, texts):
        if (not 1 <= len(texts) <= MAX_ENTRIES or any(not isinstance(text, str) for text in texts)
                or sum(map(len, texts)) > MAX_CHARACTERS):
            return None
        return [self._binding, list(texts)]

    @staticmethod
    def _valid(matrix, rows):
        return (isinstance(matrix, np.ndarray) and matrix.dtype == np.float32
                and matrix.shape == (rows, DIMENSION) and np.isfinite(matrix).all()
                and np.all(np.abs(np.linalg.norm(matrix.astype(np.float64), axis=1) - 1.0) <= 1e-4))

    def get(self, texts):
        if not self.check_binding():
            return None
        key = self._key(texts)
        if key is None:
            return None
        try:
            payload = self._cache.get(key)
        except (OSError, sqlite3.Error, ValueError, TypeError):
            payload = None
        if not self.check_binding():
            return None
        expected_size = len(PAYLOAD_HEADER) + len(texts) * DIMENSION * 4
        if (type(payload) is not bytes or len(payload) != expected_size
                or not payload.startswith(PAYLOAD_HEADER)):
            return None
        matrix = np.frombuffer(payload, dtype='<f4', offset=len(PAYLOAD_HEADER)).reshape(len(texts), DIMENSION)
        if not self._valid(matrix, len(texts)):
            return None
        result = matrix.copy()
        return result if self.check_binding() else None

    def put(self, texts, matrix):
        if not self.check_binding():
            return
        key = self._key(texts)
        if key is None or not self._valid(matrix, len(texts)):
            return
        payload = PAYLOAD_HEADER + np.ascontiguousarray(matrix, dtype='<f4').tobytes()
        if not self.check_binding():
            return
        try:
            self._cache.put(key, payload)
        except (OSError, sqlite3.Error, ValueError, TypeError):
            pass
        self.check_binding()
