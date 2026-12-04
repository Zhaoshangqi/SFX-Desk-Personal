from __future__ import annotations

import copy
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, replace
from itertools import islice

import numpy as np

from .request_context import checkpoint


ROW_TYPE = np.dtype([("id", "<i8"), ("score", "<f8"), ("keyword", "<f8"), ("semantic", "<f8")])


class SearchSnapshotUnavailable(ValueError):
    pass


@dataclass(frozen=True)
class SearchSnapshot:
    token: str
    rows: np.ndarray
    metadata: dict
    expires_at: float
    executed_options: dict | None = None
    member_signatures: bytes | None = None
    parent_binding: tuple[str, str | None] | None = None
    binding: str | None = None
    tree_node_id: str | None = None


class SearchSessions:
    def __init__(self, max_sessions=8, max_rows=2_000_000, ttl=900):
        self.max_sessions = max_sessions
        self.max_rows = max_rows
        self.ttl = ttl
        self.snapshots = OrderedDict()
        self.lock = threading.RLock()

    def prune(self):
        with self.lock:
            current = time.monotonic()
            for token, snapshot in list(self.snapshots.items()):
                if snapshot.expires_at <= current:
                    del self.snapshots[token]

    def get(self, token):
        with self.lock:
            self.prune()
            if not isinstance(token, str) or token not in self.snapshots:
                raise SearchSnapshotUnavailable("搜索结果快照已过期或服务已重启，请取消结果内搜索后重新搜索；未扩大搜索范围")
            self.snapshots.move_to_end(token)
            return self.snapshots[token]

    def put(self, ranked, keyword, semantic, metadata):
        return self.publish(self.prepare(ranked, keyword, semantic, metadata))

    def prepare(self, ranked, keyword, semantic, metadata, **private):
        checkpoint()
        with self.lock:
            if len(ranked) > self.max_rows:
                raise ValueError("搜索结果超过快照容量，请先缩小素材库或筛选范围")
        keyword_score = keyword.get
        semantic_score = semantic.get
        missing = np.nan

        def records():
            iterator = iter(ranked)
            for start in range(0, len(ranked), 8192):
                checkpoint()
                for file_id, score in islice(iterator, 8192):
                    yield (file_id, missing if score is None else score,
                           keyword_score(file_id, missing), semantic_score(file_id, missing))

        rows = np.fromiter(records(), dtype=ROW_TYPE, count=len(ranked))
        checkpoint()
        return self.prepare_rows(rows, metadata, **private)

    def prepare_rows(self, rows, metadata, *, executed_options=None, member_signatures=None,
                     parent_binding=None, binding=None, tree_node_id=None):
        with self.lock:
            if rows.dtype != ROW_TYPE or rows.ndim != 1 or len(rows) > self.max_rows:
                raise ValueError("搜索结果超过快照容量或格式无效")
        if member_signatures is not None and (not isinstance(member_signatures, bytes) or len(member_signatures) != len(rows) * 32):
            raise ValueError("搜索结果身份签名无效")
        rows.flags.writeable = False
        token = str(uuid.uuid4())
        return SearchSnapshot(token, rows, copy.deepcopy(metadata), 0.0,
                              copy.deepcopy(executed_options), member_signatures,
                              parent_binding, binding or token, tree_node_id)

    def publish(self, prepared, metadata=None):
        copied_metadata = copy.deepcopy({**prepared.metadata, **(metadata or {})})
        with self.lock:
            if len(prepared.rows) > self.max_rows:
                raise ValueError("搜索结果超过快照容量，请先缩小素材库或筛选范围")
            self.prune()
            while self.snapshots and (len(self.snapshots) >= self.max_sessions or sum(len(value.rows) for value in self.snapshots.values()) + len(prepared.rows) > self.max_rows):
                self.snapshots.popitem(last=False)
            snapshot = replace(prepared, metadata=copied_metadata, expires_at=time.monotonic() + self.ttl)
            self.snapshots[snapshot.token] = snapshot
            return snapshot
