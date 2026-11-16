import json
from pathlib import Path
import uuid

import numpy as np

from diagnose_retrieval_projection import agreement, fuse, read_snapshot
from sfx_model_kit.runtime import ClapRuntime


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / ".cache" / ("natural-query-recall-" + uuid.uuid4().hex)
    output.mkdir()
    spider = json.loads((root / ".cache/spider-query-reference-9916d0564a03474d995438c95309df0c/report.json").read_text(encoding="utf-8"))
    armor = json.loads((root / ".cache/original-armor-query-20260909-eabdc43c5225/armor-query-evidence.json").read_text(encoding="utf-8"))
    controls = [
        ("The spiders fire.", ["spiders", "fire"], [row["id"] for row in spider["cases"][1]["savedResults"]]),
        ("armor", ["armor"], armor["saved_result_file_ids"]),
    ]
    with read_snapshot(root / ".cache/retrieval-projection-8e7a31985bfd/owned.sqlite3") as owned:
        generation = owned.execute("SELECT matrix_path,row_count FROM vector_generations WHERE state='active'").fetchone()
        rows = owned.execute("SELECT d.source_id,a.file_name,v.row_index FROM vector_rows v JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id WHERE a.available=1 AND COALESCE(json_extract(d.metadata_json,'$.is_primary'),1)!=0 ORDER BY v.row_index").fetchall()
    matrix = np.memmap(generation[0], dtype="<f4", mode="r", shape=(generation[1], 512))
    positions = np.asarray([row[2] for row in rows])
    names = {row[0]: row[1] for row in rows}
    runtime = ClapRuntime(root / "models", providers=["CPUExecutionProvider"], intra_op_threads=1)
    report = {"originalAlgorithmRecovered": False, "scope": len(rows), "cases": []}
    with read_snapshot(root / ".cache/original-query-contract-20260909-readonly/library.db") as catalog:
        for query, terms, references in controls:
            scores = np.asarray(matrix @ runtime.embed_text(query)[0])[positions]
            semantic = [rows[index][0] for index in np.argsort(-scores, kind="stable")]
            score_by_id = dict(zip((row[0] for row in rows), scores.tolist()))
            expression = " OR ".join('"' + term + '"*' for term in terms)
            lexical = catalog.execute("SELECT file_id,bm25(audio_files_fts) FROM audio_files_fts WHERE audio_files_fts MATCH ? ORDER BY bm25(audio_files_fts),file_id", (expression,)).fetchall()
            keyword = [row[0] for row in lexical if row[0] in names]
            matched = set(keyword)
            arms = {"semantic": semantic, "bm25ContentOr": keyword,
                    "equalRrfContentOr": [identifier for identifier, _ in fuse(keyword, semantic)],
                    "lexicalGateSemantic": [identifier for identifier in semantic if identifier in matched]}
            case = {"query": query, "diagnosticExpression": expression, "keywordCount": len(keyword), "arms": {}}
            for name, ranking in arms.items():
                case["arms"][name] = {"agreement": agreement(ranking, references), "top": [{"id": identifier, "fileName": names[identifier], "semanticScore": score_by_id[identifier]} for identifier in ranking[:12]]}
            report["cases"].append(case)
            print(json.dumps({"query": query, "keywordCount": len(keyword), "arms": {name: {"agreement": data["agreement"], "top3": data["top"][:3]} for name, data in case["arms"].items()}}, ensure_ascii=False), flush=True)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT=" + str(output / "report.json"), flush=True)


if __name__ == "__main__":
    main()
