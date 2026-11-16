import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import statistics
import time

import numpy as np

from sfx_model_kit.native_rank import BM25_WEIGHTS, LEXICAL_LIMIT, compile_semantic_terms
from sfx_model_kit.vector_search import VectorSearchCache


class LegacyVectorCache(VectorSearchCache):
    def _relevant_generations(self, connection, generations, allowed_ids):
        relevant = set()
        for offset in range(0, len(allowed_ids), 800):
            batch = allowed_ids[offset:offset + 800].tolist()
            placeholders = ",".join("?" for _ in batch)
            relevant.update(row[0] for row in connection.execute(
                f"SELECT DISTINCT generation_id FROM vector_rows WHERE file_id IN ({placeholders})", batch))
        return relevant


def timed(action):
    started = time.perf_counter()
    result = action()
    return result, (time.perf_counter() - started) * 1000


def compare(old, new, rounds):
    expected = old()
    assert new() == expected, "Result/score/order mismatch"
    samples = {"oldMs": [], "newMs": []}
    for iteration in range(rounds):
        for name, action in (("oldMs", old), ("newMs", new)) if iteration % 2 == 0 else (("newMs", new), ("oldMs", old)):
            result, duration = timed(action)
            assert result == expected, "Result/score/order mismatch"
            samples[name].append(duration)
    return {"rows": len(expected), "exactParity": True,
            **{name: round(statistics.median(values), 3) for name, values in samples.items()},
            "samples": samples}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    arguments = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    report = arguments.report.resolve()
    if not report.is_relative_to(root / ".cache") or arguments.rounds < 1:
        raise ValueError("Reports must stay inside project cache; rounds must be positive")
    output = {"boundary": "read-only warm component benchmark, not UI or end-to-end", "lexical": {}, "vectors": {}}
    with closing(sqlite3.connect((arguments.data / "semantic-text-v1.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        tables = [row[0] for row in connection.execute("SELECT table_name FROM libraries ORDER BY library_id")]
        weights = ",".join(str(value) for value in BM25_WEIGHTS)

        def lexical(expression, optimized):
            hits = []
            for table in tables:
                if not table.startswith("lexical_") or any(character not in "0123456789abcdef" for character in table[8:]):
                    raise ValueError("Invalid table name")
                if optimized:
                    sql = f"SELECT file_id,rank FROM {table} WHERE {table} MATCH ? AND rank MATCH ? ORDER BY rank LIMIT ?"
                    params = (expression, "bm25(" + weights + ")", LEXICAL_LIMIT)
                else:
                    sql = f"SELECT file_id,bm25({table},{weights}) AS score FROM {table} WHERE {table} MATCH ? ORDER BY score LIMIT ?"
                    params = (expression, LEXICAL_LIMIT)
                hits.extend(connection.execute(sql, params).fetchall())
            return hits

        for query in ("armor", "spider web shooting", "sword", "heavy wooden door", "wind", "water"):
            expression = compile_semantic_terms(query)
            output["lexical"][query] = compare(lambda: lexical(expression, False), lambda: lexical(expression, True), arguments.rounds)
            print(query, output["lexical"][query]["oldMs"], output["lexical"][query]["newMs"], flush=True)
    with closing(sqlite3.connect((arguments.data / "app.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        old = LegacyVectorCache()
        new = VectorSearchCache()
        embedding = np.random.default_rng(22).normal(size=512).astype(np.float32)
        embedding /= np.linalg.norm(embedding)
        scopes = {"all": {row[0] for row in connection.execute("SELECT id FROM audio_files WHERE available=1")}}
        for row in connection.execute("SELECT id,name FROM libraries ORDER BY id"):
            scopes[row[1] + ":" + row[0]] = {item[0] for item in connection.execute("SELECT id FROM audio_files WHERE available=1 AND library_id=?", (row[0],))}
        for name, allowed in scopes.items():
            output["vectors"][name] = compare(
                lambda: old.search(connection, embedding, allowed, len(allowed)),
                lambda: new.search(connection, embedding, allowed, len(allowed)), arguments.rounds)
            print(name, output["vectors"][name]["oldMs"], output["vectors"][name]["newMs"], flush=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
