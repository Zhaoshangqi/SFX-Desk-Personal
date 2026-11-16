import gc
import json
from pathlib import Path
import sqlite3
import time
import uuid

import numpy as np
import onnxruntime as ort

from sfx_model_kit.runtime import ClapRuntime
from sfx_model_kit.retrieval_policy import apply_retrieval_policy


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / ".cache" / ("spider-embeddings-" + uuid.uuid4().hex)
    output.mkdir()
    snapshot = root / ".cache/retrieval-projection-8e7a31985bfd/owned.sqlite3"
    with sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True) as connection:
        connection.execute("BEGIN")
        matrix_path, row_count = connection.execute("SELECT matrix_path,row_count FROM vector_generations WHERE state='active'").fetchone()
        rows = connection.execute("SELECT a.id,a.file_name,v.row_index FROM vector_rows v JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id WHERE a.available=1 AND COALESCE(json_extract(d.metadata_json,'$.is_primary'),1)!=0 ORDER BY v.row_index").fetchall()
    assert len(rows) == 141638
    matrix = np.memmap(matrix_path, dtype="<f4", mode="r", shape=(row_count, 512))
    positions = np.asarray([row[2] for row in rows])
    queries = ["The spiders fire.", "Spider web shooting.", "A spider shoots sticky silk.", "Spider-Man shooting a web.",
               "laser gun firing", "robot voice", "water dripping", "armor", "metal armor rubbing against clothes", "蛛丝发射"]
    report = {"snapshot": str(snapshot), "matrixPath": matrix_path, "primaryVectorCount": len(rows), "cases": []}
    vectors = {}
    for label, optimization in [("all", ort.GraphOptimizationLevel.ORT_ENABLE_ALL), ("disabled", ort.GraphOptimizationLevel.ORT_DISABLE_ALL)]:
        runtime = ClapRuntime(root / "models", providers=["CPUExecutionProvider"], intra_op_threads=1, text_cache_capacity=0)
        runtime.session_options.graph_optimization_level = optimization
        for query in queries:
            started = time.perf_counter()
            embedding = runtime.embed_text(query)[0]
            scores = np.asarray(matrix @ embedding)[positions]
            order = np.argsort(-scores, kind="stable")
            semantic = [(rows[index][0], float(scores[index])) for index in order]
            _, automatic = apply_retrieval_policy(semantic, [], semantic, {"version": 1, "mode": "auto"}, mode="semantic", has_query=True)
            encoded = runtime.tokenizer.encode(query)
            case = {"optimization": label, "query": query, "seconds": time.perf_counter() - started,
                    "ids": encoded.ids, "mask": encoded.attention_mask, "tokens": encoded.tokens,
                    "scoreMin": float(scores.min()), "scoreMax": float(scores.max()), "automatic": automatic,
                    "top": [{"id": rows[index][0], "fileName": rows[index][1], "score": float(scores[index])} for index in order[:12]]}
            if label == "all":
                vectors[query] = embedding.copy()
            else:
                case["embeddingCosineToAll"] = float(embedding @ vectors[query])
                case["maxAbsoluteEmbeddingDifference"] = float(np.max(np.abs(embedding - vectors[query])))
            report["cases"].append(case)
            print(json.dumps({key: case[key] for key in ("optimization", "query", "seconds", "scoreMax", "top")}, ensure_ascii=False), flush=True)
        del runtime
        gc.collect()
    report["queryCosines"] = {query: {other: float(embedding @ second) for other, second in vectors.items()} for query, embedding in vectors.items()}
    np.savez(output / "query-embeddings.npz", **vectors)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT=" + str(output / "report.json"), flush=True)


if __name__ == "__main__":
    main()
