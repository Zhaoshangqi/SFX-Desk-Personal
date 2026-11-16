from sqlite3 import Connection
from threading import RLock


class CatalogStatusCache:
    """Keep one count pair per service, keyed by transaction-safe revision tokens.

    Random SQL tokens avoid revision reuse after an observed write is rolled back.
    The caller must provide one transaction snapshot for revisions and counts.
    """

    def __init__(self):
        self.lock = RLock()
        self._revisions = (None, None)
        self._counts = (0, 0)

    def counts(self, connection: Connection) -> dict[str, int]:
        with self.lock:
            revisions = tuple(connection.execute(
                "SELECT files_revision,vectors_revision FROM catalog_count_revisions WHERE id=1"
            ).fetchone())
            files, vectors = self._counts
            if revisions[0] != self._revisions[0]:
                files = connection.execute("SELECT count(*) FROM audio_files").fetchone()[0]
            if revisions[1] != self._revisions[1]:
                vectors = connection.execute(
                    "SELECT count(DISTINCT vector_row.file_id) FROM vector_rows AS vector_row "
                    "JOIN vector_generations AS generation ON generation.id=vector_row.generation_id "
                    "WHERE generation.state='active'"
                ).fetchone()[0]
            self._revisions = revisions
            self._counts = (files, vectors)
            return {"files": files, "vectors": vectors}

    def clear(self) -> None:
        with self.lock:
            self._revisions = (None, None)
            self._counts = (0, 0)
