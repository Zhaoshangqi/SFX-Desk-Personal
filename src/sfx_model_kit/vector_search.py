from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

import numpy as np

from .desktop_store import DIMENSION, SPACE
from .request_context import checkpoint


class InvalidSimilarity(ValueError):
    pass


@dataclass(frozen=True)
class GenerationMapping:
    identity: tuple
    positions: np.ndarray
    file_ids: np.ndarray

    @property
    def nbytes(self):
        return self.positions.nbytes + self.file_ids.nbytes


class VectorSearchCache:
    def __init__(self, max_generations=8192, max_mapping_bytes=64 * 1024 * 1024,
                 max_matrix_bytes=256 * 1024 * 1024, max_selection_bytes=16 * 1024 * 1024):
        self.max_generations = max_generations
        self.max_mapping_bytes = max_mapping_bytes
        self.max_matrix_bytes = max_matrix_bytes
        self.cached_mapping_bytes = 0
        self.cached_matrix_bytes = 0
        self.matrix_costs = {}
        self.matrices = {}
        self.mappings = OrderedDict()
        self.selections = OrderedDict()
        self.max_selection_bytes = max_selection_bytes
        self.cached_selection_bytes = 0
        self.lock = RLock()

    def clear(self):
        with self.lock:
            self.matrices.clear()
            self.mappings.clear()
            self.matrix_costs.clear()
            self.cached_mapping_bytes = 0
            self.cached_matrix_bytes = 0
            self.selections.clear()
            self.cached_selection_bytes = 0

    def _discard(self, generation_id):
        for key in list(self.selections):
            if key[0] == generation_id:
                _, cost = self.selections.pop(key)
                self.cached_selection_bytes -= cost
        self.matrices.pop(generation_id, None)
        mapping = self.mappings.pop(generation_id, None)
        if mapping is not None:
            self.cached_mapping_bytes -= mapping.nbytes
        self.cached_matrix_bytes -= self.matrix_costs.pop(generation_id, 0)

    def _load(self, connection, generation):
        generation_id = generation["id"]
        if generation["embedding_space_id"] != SPACE or generation["dimension"] != DIMENSION:
            self._discard(generation_id)
            raise ValueError("Active generation is incompatible with current CLAP")
        path = Path(generation["matrix_path"])
        stat = path.stat()
        row_count = generation["row_count"]
        if row_count <= 0 or stat.st_size != row_count * DIMENSION * 4:
            self._discard(generation_id)
            raise ValueError("Active vector generation has invalid size")
        identity = (str(path.absolute()), stat.st_size, stat.st_mtime_ns, stat.st_dev, stat.st_ino,
                    row_count, generation["mapping_revision"])
        cached = self.mappings.get(generation_id)
        if cached is not None and cached.identity == identity and generation_id in self.matrices:
            self.mappings.move_to_end(generation_id)
            return cached, self.matrices[generation_id]
        self._discard(generation_id)
        rows = connection.execute("SELECT row_index,file_id FROM vector_rows WHERE generation_id=? ORDER BY row_index", (generation_id,)).fetchall()
        pairs = np.asarray([tuple(row) for row in rows], dtype=np.int64).reshape(-1, 2)
        positions = pairs[:, 0].copy()
        file_ids = pairs[:, 1].copy()
        if np.any(positions < 0) or np.any(positions >= row_count):
            raise ValueError("Active vector generation has an invalid row index")
        positions.flags.writeable = False
        file_ids.flags.writeable = False
        mapping = GenerationMapping(identity, positions, file_ids)
        matrix_cost = stat.st_size if stat.st_size <= 1024 * 1024 else 0
        if matrix_cost:
            matrix = np.fromfile(path, dtype="<f4").reshape(row_count, DIMENSION)
            matrix.flags.writeable = False
        else:
            matrix = np.memmap(path, dtype="<f4", mode="r", shape=(row_count, DIMENSION))
        if (self.max_generations > 0 and mapping.nbytes <= self.max_mapping_bytes
                and matrix_cost <= self.max_matrix_bytes):
            while self.mappings and (len(self.mappings) >= self.max_generations or
                                    self.cached_mapping_bytes + mapping.nbytes > self.max_mapping_bytes or
                                    self.cached_matrix_bytes + matrix_cost > self.max_matrix_bytes):
                self._discard(next(iter(self.mappings)))
            self.mappings[generation_id] = mapping
            self.matrices[generation_id] = matrix
            self.matrix_costs[generation_id] = matrix_cost
            self.cached_mapping_bytes += mapping.nbytes
            self.cached_matrix_bytes += matrix_cost
        return mapping, matrix

    @contextmanager
    def _search_lock(self):
        while not self.lock.acquire(timeout=.05):
            checkpoint()
        try:
            checkpoint()
            yield
        finally:
            self.lock.release()

    def _selected_positions(self, generation_id, mapping, allowed_ids, scope_key=None):
        checkpoint()
        key = (generation_id, mapping.identity, allowed_ids.tobytes() if scope_key is None else scope_key)
        cached = self.selections.get(key)
        if cached is not None:
            self.selections.move_to_end(key)
            return cached[0]
        matches = np.searchsorted(allowed_ids, mapping.file_ids)
        candidates = np.flatnonzero(matches < len(allowed_ids))
        included = candidates[allowed_ids[matches[candidates]] == mapping.file_ids[candidates]]
        included.flags.writeable = False
        checkpoint()
        cost = len(key[2]) + included.nbytes + 256
        if cost <= self.max_selection_bytes:
            while self.selections and (self.cached_selection_bytes + cost > self.max_selection_bytes or len(self.selections) >= 32):
                _, (_, previous_cost) = self.selections.popitem(last=False)
                self.cached_selection_bytes -= previous_cost
            self.selections[key] = (included, cost)
            self.cached_selection_bytes += cost
        return included

    def _relevant_generations(self, connection, generations, allowed_ids, scope_key=None):
        if 0 < len(allowed_ids) <= 800 and sum(len(mapping.file_ids) for mapping in self.mappings.values()) > 4096:
            checkpoint()
            placeholders = ",".join("?" for _ in allowed_ids)
            return {row[0] for row in connection.execute(
                f"SELECT DISTINCT generation_id FROM vector_rows WHERE file_id IN ({placeholders})", allowed_ids.tolist())}
        relevant = set()
        unknown = set()
        for generation in generations:
            checkpoint()
            mapping = self.mappings.get(generation["id"])
            if (mapping is None or mapping.identity[0] != str(Path(generation["matrix_path"]).absolute())
                    or mapping.identity[5:] != (generation["row_count"], generation["mapping_revision"])):
                unknown.add(generation["id"])
                continue
            if self._selected_positions(generation["id"], mapping, allowed_ids, scope_key).size:
                relevant.add(generation["id"])
        if (0 < len(unknown) <= 64 and len(allowed_ids) > 4096
                and len(allowed_ids) * 4 >= sum(generation["row_count"] for generation in generations)):
            for generation_id in tuple(unknown):
                checkpoint()
                cursor = connection.execute("SELECT file_id FROM vector_rows WHERE generation_id=?", (generation_id,))
                try:
                    rows = cursor.fetchmany(800)
                    if rows:
                        checkpoint()
                        file_ids = np.fromiter((row[0] for row in rows), dtype=np.int64, count=len(rows))
                        positions = np.searchsorted(allowed_ids, file_ids)
                        candidates = positions < len(allowed_ids)
                        if np.any(allowed_ids[positions[candidates]] == file_ids[candidates]):
                            relevant.add(generation_id)
                            unknown.remove(generation_id)
                finally:
                    cursor.close()
            checkpoint()
        for offset in range(0, len(allowed_ids) if unknown else 0, 800):
            checkpoint()
            batch = allowed_ids[offset:offset + 800].tolist()
            placeholders = ",".join("?" for _ in batch)
            relevant.update(row[0] for row in connection.execute(
                f"SELECT DISTINCT generation_id FROM vector_rows WHERE file_id IN ({placeholders})", batch)
                if row[0] in unknown)
        return relevant

    @staticmethod
    def _top_positions(scores, limit):
        if limit <= 0:
            return np.empty(0, dtype=np.int64)
        if len(scores) <= limit or not np.all(np.isfinite(scores)):
            return np.argsort(-scores, kind="stable")[:limit]
        threshold = np.partition(scores, len(scores) - limit)[len(scores) - limit]
        greater = np.flatnonzero(scores > threshold)
        equal = np.flatnonzero(scores == threshold)[:limit - len(greater)]
        selected = np.sort(np.concatenate((greater, equal)))
        return selected[np.argsort(-scores[selected], kind="stable")]

    @staticmethod
    def _scoped_scores(matrix, positions, embedding):
        query = embedding.reshape(DIMENSION)
        if matrix.shape[0] >= 4096 and len(positions) * 4 < matrix.shape[0]:
            scores = np.empty(len(positions), dtype=np.float32)
            for start in range(0, len(positions), 2048):
                checkpoint()
                batch = positions[start:start + 2048]
                scores[start:start + len(batch)] = matrix[batch] @ query
            return scores
        return (matrix @ query)[positions]

    @staticmethod
    def _merge_scores(parts, limit, strict_scores):
        checkpoint()
        if not parts or limit == 0:
            return []
        file_ids = np.concatenate([part[0] for part in parts])
        scores = np.concatenate([part[1] for part in parts])
        if not len(scores):
            return []
        if not np.all(np.isfinite(scores)):
            unique = {}
            for start in range(0, len(scores), 4096):
                checkpoint()
                for file_id, score in zip(file_ids[start:start + 4096].tolist(), scores[start:start + 4096].tolist()):
                    unique[file_id] = max(unique.get(file_id, score if strict_scores else -1), score)
            result = sorted(unique.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]
            checkpoint()
            return result
        order = np.argsort(file_ids, kind="stable")
        file_ids = file_ids[order]
        scores = scores[order]
        starts = np.flatnonzero(np.r_[True, file_ids[1:] != file_ids[:-1]])
        merged = np.maximum.reduceat(scores, starts)
        if np.any(merged == 0):
            zero_positions = np.flatnonzero(scores == 0)
            groups = np.searchsorted(starts, zero_positions, side="right") - 1
            groups, first = np.unique(groups, return_index=True)
            selected = merged[groups] == 0
            merged[groups[selected]] = scores[zero_positions[first[selected]]]
        scores = merged
        file_ids = file_ids[starts]
        if not strict_scores:
            scores = np.maximum(scores, -1)
        checkpoint()
        order = VectorSearchCache._top_positions(scores, limit)
        checkpoint()
        result = list(zip(file_ids[order].tolist(), scores[order].tolist()))
        checkpoint()
        return result

    def prepare(self, connection, *, max_rows=500_000, max_generations=32):
        if not connection.in_transaction:
            raise ValueError('Vector preparation requires a pinned catalog')
        with self._search_lock():
            generations = connection.execute(
                "SELECT g.*,COALESCE(r.revision,0) AS mapping_revision FROM vector_generations g "
                "LEFT JOIN vector_mapping_revisions r ON r.generation_id=g.id WHERE g.state='active' "
                "ORDER BY g.id LIMIT ?", (max(0, min(max_generations, self.max_generations)),)
            ).fetchall()
            remaining = min(max_rows, self.max_mapping_bytes // 16)
            for generation in generations:
                checkpoint()
                if generation['row_count'] > remaining:
                    continue
                self._load(connection, generation)
                remaining -= generation['row_count']

    def search(self, connection, embedding, allowed, limit, *, strict_scores=False):
        with self._search_lock():
            generations = connection.execute(
                "SELECT g.*,COALESCE(r.revision,0) AS mapping_revision FROM vector_generations g "
                "LEFT JOIN vector_mapping_revisions r ON r.generation_id=g.id WHERE g.state='active'"
            ).fetchall()
            active_ids = {generation["id"] for generation in generations}
            for generation_id in set(self.matrices) | set(self.mappings) | {key[0] for key in self.selections}:
                if generation_id not in active_ids:
                    self._discard(generation_id)
            allowed_ids = np.fromiter(allowed, dtype=np.int64, count=len(allowed))
            allowed_ids.sort()
            scope_key = allowed_ids.tobytes()
            relevant_generations = self._relevant_generations(connection, generations, allowed_ids, scope_key)
            scored = []
            for generation in generations:
                checkpoint()
                if generation["id"] not in relevant_generations:
                    continue
                mapping, matrix = self._load(connection, generation)
                checkpoint()
                if limit == 0:
                    continue
                included = self._selected_positions(generation["id"], mapping, allowed_ids, scope_key)
                if not included.size:
                    continue
                selected_scores = self._scoped_scores(matrix, mapping.positions[included], embedding)
                if strict_scores:
                    decisions = selected_scores.astype(np.float64)
                    if not np.all(np.isfinite(decisions) & (decisions >= -1 - 1e-5) & (decisions <= 1 + 1e-5)):
                        raise InvalidSimilarity("CLAP similarity must be finite and within [-1, 1] with 1e-5 roundoff tolerance")
                if len(included) > limit:
                    order = self._top_positions(selected_scores, limit)
                    included = included[order]
                    selected_scores = selected_scores[order]
                if len(generations) == 1:
                    selected_ids = mapping.file_ids[included]
                    if not strict_scores:
                        selected_scores = np.fmax(selected_scores, -1)
                    order = np.lexsort((selected_ids, -selected_scores))[:limit]
                    return list(zip(selected_ids[order].tolist(), selected_scores[order].tolist()))
                scored.append((mapping.file_ids[included], selected_scores))
            checkpoint()
            return self._merge_scores(scored, limit, strict_scores)
