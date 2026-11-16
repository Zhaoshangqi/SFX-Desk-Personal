import sqlite3
import time

from .desktop_store import connect
from .index_compaction import compact_library


class IncrementalMaintenance:
    def __init__(self, database, data_root, *, check_every=32):
        if type(check_every) is not int or check_every < 1:
            raise ValueError("Maintenance interval must be positive")
        self.database = database
        self.data_root = data_root
        self.check_every = check_every
        self.calls = {}
        self.retry_after = {}
        self.last_status = {}

    def step(self, library_id, check_cancel, *, cancel_check=None):
        check_cancel()
        count = self.calls.get(library_id, 0)
        self.calls[library_id] = count + 1
        if count % self.check_every or time.monotonic() < self.retry_after.get(library_id, 0):
            return {"state": "deferred"}
        try:
            result = self._step(library_id, check_cancel, cancel_check)
        except (OSError, sqlite3.Error, ValueError) as error:
            result = {"state": "deferred_error", "error": str(error)[:512]}
            self.retry_after[library_id] = time.monotonic() + 60
        self.last_status[library_id] = result
        return result

    def _step(self, library_id, check_cancel, cancel_check=None):
        tiers = ((1, 256, 64, 16384), (257, 4096, 4, 16384), (4097, 16384, 4, 65536))
        with connect(self.database) as connection:
            sizes = [row[0] for row in connection.execute(
                "SELECT row_count FROM vector_generations WHERE library_id=? AND state='active'", (library_id,))]
        for lower, upper, minimum, budget in tiers:
            check_cancel()
            if sum(lower <= size <= upper for size in sizes) >= minimum:
                return compact_library(self.database, self.data_root, library_id,
                                       min_generations=minimum, max_generations=128, max_rows=budget,
                                       min_source_rows=lower, max_source_rows=upper,
                                       background_checkpoint=check_cancel, cancel_checkpoint=cancel_check)
        return {"state": "not_needed"}
