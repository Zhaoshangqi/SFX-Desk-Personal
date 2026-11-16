import json
from pathlib import Path
import time
import uuid

import numpy as np

from diagnose_retrieval_projection import fuse, read_snapshot
from sfx_model_kit.desktop_service import fts_query
from sfx_model_kit.runtime import ClapRuntime


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / ".cache" / ("english-query-boundary-" + uuid.uuid4().hex)
    output.mkdir()
    snapshot = root / ".cache/retrieval-projection-8e7a31985bfd/owned.sqlite3"
    with read_snapshot(snapshot) as connection:
        matrix_path, row_count = connection.execute(
            "SELECT matrix_path,row_count FROM vector_generations WHERE state='active'"
        ).fetchone()
        rows = connection.execute(
            "SELECT a.id,a.file_name,v.row_index,d.source_id FROM vector_rows v "
            "JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id "
            "WHERE a.available=1 AND COALESCE(json_extract(d.metadata_json,'$.is_primary'),1)!=0 "
            "ORDER BY v.row_index"
        ).fetchall()
        assert len(rows) == 141638
        positions = np.asarray([row[2] for row in rows])
        by_id = {row[0]: row for row in rows}
        matrix = np.memmap(matrix_path, dtype="<f4", mode="r", shape=(row_count, 512))
        runtime = ClapRuntime(root / "models", providers=["CPUExecutionProvider"], intra_op_threads=1)
        queries = ["The spiders fire", "The spiders fire.", "the spiders fire", "the spiders fire.",
                   "laser gun firing", "laser gun firing.", "robot voice", "robot voice.",
                   "armor", "armor.", "fire", "fire."]
        report = {"snapshot": str(snapshot), "matrixPath": matrix_path,
                  "scope": len(rows), "productionChanged": False, "cases": []}
        embeddings = {}
        for query in queries:
            started = time.perf_counter()
            embedding = runtime.embed_text(query)[0]
            embeddings[query] = embedding
            scores = np.asarray(matrix @ embedding)[positions]
            order = np.argsort(-scores, kind="stable")
            semantic_ids = [rows[index][0] for index in order]
            expression = fts_query(query)
            lexical = connection.execute(
                "SELECT rowid,bm25(detail_fts) FROM detail_fts WHERE detail_fts MATCH ?", (expression,)
            ).fetchall()
            keyword = sorted(((row[0], -row[1]) for row in lexical if row[0] in by_id),
                             key=lambda item: (-item[1], item[0]))
            score_by_id = dict(zip((row[0] for row in rows), scores.tolist()))
            arms = {"semantic": semantic_ids, "keyword": [item[0] for item in keyword],
                    "hybrid": [item[0] for item in fuse([item[0] for item in keyword], semantic_ids)]}
            encoding = runtime.tokenizer.encode(query)
            case = {"query": query, "expression": expression, "keywordCount": len(keyword),
                    "ids": encoding.ids, "mask": encoding.attention_mask, "tokens": encoding.tokens,
                    "seconds": time.perf_counter() - started,
                    "arms": {label: [{"id": identifier, "sourceId": by_id[identifier][3],
                                      "fileName": by_id[identifier][1], "cosine": score_by_id[identifier]}
                                     for identifier in ranking[:16]] for label, ranking in arms.items()}}
            report["cases"].append(case)
            print(json.dumps({"query": query, "keywordCount": len(keyword),
                              "semanticTop3": case["arms"]["semantic"][:3],
                              "hybridSameTop16": arms["semantic"][:16] == arms["hybrid"][:16]},
                             ensure_ascii=False), flush=True)
        report["embeddingCosines"] = {query: {other: float(vector @ other_vector)
                                               for other, other_vector in embeddings.items()}
                                       for query, vector in embeddings.items()}
        visible_prefixes = ["MAFCK FIRE Firework Ground", "Samurai Kanata Slice Body In Half",
                            "lizard_man_hurt", "lizard_man_hurt", "Blood Classic Artery High Pressure Dismember 01",
                            "CA STADIUM 01 Huge Audience Applause Cheering 13 REAR LR",
                            "CA CONCERT HALL 01 Big Audience Applause 03 REAR LR",
                            "DSGNRise_Synth Bass Chord Short 01", "MADS Acid Ball 01 Hit", "WHOOSH_Wolf_Attack",
                            "CA GYMNASIUM 04 Medium Audience Applause Cheering 04 REAR LR",
                            "lizard_man_tense", "lizard_man_tense", "QP01 0000 Volume adjustment",
                            "QP01 0000 Volume adjustment", "CA CLUB 07 Medium Audience Applause Cheering 10 FRONT LR"]
        exact = report["cases"][0]
        report["screenshotReproduction"] = {
            "input": exact["query"], "app": "personal", "visibleMode": "hybrid",
            "orderedVisiblePrefixMatches": sum(row["fileName"].startswith(prefix)
                                               for row, prefix in zip(exact["arms"]["semantic"], visible_prefixes)),
            "expectedVisibleRows": len(visible_prefixes),
            "keywordCount": exact["keywordCount"],
            "semanticHybridTop16Identical": exact["arms"]["semantic"] == exact["arms"]["hybrid"],
        }
        assert report["screenshotReproduction"]["orderedVisiblePrefixMatches"] == len(visible_prefixes)
        assert report["screenshotReproduction"]["semanticHybridTop16Identical"]
        assert exact["keywordCount"] == 0
        reference_path = root / ".cache/spider-query-reference-9916d0564a03474d995438c95309df0c/report.json"
        reference = json.loads(reference_path.read_text(encoding="utf-8"))["cases"][1]
        assert reference["query"] == "The spiders fire."
        reference_ids = {item["id"] for item in reference["savedResults"]}
        report["preservedReferenceComparison"] = {
            "path": str(reference_path), "query": reference["query"],
            "modeAndPreferencesNotCaptured": True,
            "cases": [{"query": case["query"], "sameLiteralQuery": case["query"] == reference["query"],
                       "referenceTop50OverlapInSemanticTop16": sum(row["sourceId"] in reference_ids
                                                                   for row in case["arms"]["semantic"])}
                      for case in report["cases"][:4]],
        }
        np.savez(output / "embeddings.npz", **embeddings)
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report["screenshotReproduction"], ensure_ascii=False), flush=True)
    print("REPORT=" + str(output / "report.json"), flush=True)


if __name__ == "__main__":
    main()
