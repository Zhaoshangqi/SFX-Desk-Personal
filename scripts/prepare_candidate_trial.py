import argparse
import faulthandler
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

import numpy as np

from sfx_model_kit.runtime import ClapRuntime


def main():
    faulthandler.dump_traceback_later(60, repeat=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / ".cache"
    source = args.source.resolve(strict=True)
    output = args.output.resolve()
    if not source.is_relative_to(root) or not output.is_relative_to(root) or output.exists():
        raise ValueError("Use isolated cache source and fresh cache output")
    with closing(sqlite3.connect((source / "app.sqlite3").as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        groups = connection.execute("SELECT id,matrix_path,row_count FROM vector_generations WHERE state='active' ORDER BY id").fetchall()
        records = [(identifier, path, size, connection.execute(
            "SELECT row_index,file_id FROM vector_rows WHERE generation_id=? ORDER BY row_index", (identifier,)).fetchall())
            for identifier, path, size in groups]
    output.mkdir()
    total = sum(len(rows) for identifier, path, size, rows in records)
    vectors = np.lib.format.open_memmap(output / "vectors.npy", mode="w+", dtype=np.float32, shape=(total, 512))
    offset = 0
    for identifier, path, size, rows in records:
        matrix_path = Path(path).resolve(strict=True)
        if not matrix_path.is_relative_to(root):
            raise ValueError("Only isolated vector copies are allowed")
        matrix = np.memmap(matrix_path, mode="r", dtype="<f4", shape=(size, 512))
        for start in range(0, len(rows), 4096):
            selected = [row[0] for row in rows[start:start + 4096]]
            vectors[offset:offset + len(selected)] = matrix[selected]
            offset += len(selected)
    vectors.flush()
    print(json.dumps({"stage": "vectors_ready", "rows": total}), flush=True)
    queries = ["armor", "bow and arrow", "sword ringing", "spider web shooting", "heavy wooden door",
               "fire explosion", "water pouring", "glass breaking", "footsteps on gravel", "rain and thunder",
               "wind blowing", "engine starting", "metal scraping", "cloth rustling", "electronic laser shot",
               "robot movement", "crowd cheering", "bird wings flapping", "underwater bubbles", "magic spell impact"]
    runtime = ClapRuntime(args.models, providers=["CPUExecutionProvider"], intra_op_threads=2)
    embeddings = []
    for query in queries:
        print(json.dumps({"stage": "encoding", "query": query}), flush=True)
        embeddings.append(runtime.embed_text(query))
    embeddings = np.concatenate(embeddings)
    np.save(output / "queries.npy", embeddings, allow_pickle=False)
    binding = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    (output / "inputs.json").write_text(json.dumps({"generationId": binding, "rows": total, "queries": queries,
        "boundary": "isolated catalog vectors and selected English queries; not production acceptance"}, indent=2), encoding="utf8")
    print(json.dumps({"rows": total, "generationId": binding, "output": str(output)}), flush=True)
    faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    main()
