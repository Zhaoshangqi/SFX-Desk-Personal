import json
from pathlib import Path
import time
import uuid
from unittest.mock import patch

import numpy as np
import onnxruntime as ort

from diagnose_retrieval_projection import read_snapshot
from sfx_model_kit.runtime import ClapRuntime
from sfx_model_kit.translation import LocalTranslator, beam_decode


QUERIES = ("蛛丝发射", "FPS游戏中主角修甲时铁板与衣服接触摩擦声", "铠甲", "镭射枪", "小火堆轻轻噼啪作响", "狗在远处吠叫", "机械开关咔嗒响了两次", "小铃铛响起后逐渐消失", "铿锵金属碰撞")


def main():
    root = Path(__file__).resolve().parents[1]
    output = root / ".cache" / ("canonical-query-retrieval-" + uuid.uuid4().hex)
    output.mkdir()
    original_session = ort.InferenceSession

    def single_thread(path, options, **kwargs):
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        return original_session(path, options, **kwargs)

    with patch("sfx_model_kit.translation.ort.InferenceSession", side_effect=single_thread):
        translator = LocalTranslator(root / "models")
    assert translator.source_vocabulary is not None
    runtime = ClapRuntime(root / "models", providers=["CPUExecutionProvider"], intra_op_threads=1)
    with read_snapshot(root / ".cache/retrieval-projection-8e7a31985bfd/owned.sqlite3") as connection:
        generation = connection.execute("SELECT matrix_path,row_count FROM vector_generations WHERE state='active'").fetchone()
        rows = connection.execute("SELECT d.source_id,a.file_name,v.row_index FROM vector_rows v JOIN audio_files a ON a.id=v.file_id JOIN audio_details d ON d.file_id=a.id WHERE a.available=1 AND COALESCE(json_extract(d.metadata_json,'$.is_primary'),1)!=0 ORDER BY v.row_index").fetchall()
    matrix = np.memmap(generation[0], dtype="<f4", mode="r", shape=(generation[1], 512))
    positions = np.asarray([row[2] for row in rows])
    report = {"primaryVectors": len(rows), "originalRankingParityProven": False, "cases": []}
    for query in QUERIES:
        started = time.perf_counter()
        legacy_ids = translator.source.encode(query).ids + [0]
        hidden = translator.encoder.run(None, {"input_ids": np.asarray([legacy_ids], dtype=np.int64)})[0]

        def decode(ids, memory):
            return translator.decoder.run(None, {"decoder_ids": ids, "encoder_hidden": memory})[0]

        legacy_output = beam_decode(decode, hidden, translator.manifest["startId"], translator.manifest["eosId"], translator.manifest["padId"],
                                    translator.manifest["beamSize"], translator.manifest["maxTargetTokens"], translator.forbidden_ids)
        legacy_text = translator.target.decode(legacy_output, skip_special_tokens=True).strip()
        corrected = translator.translate(query)
        case = {"query": query, "legacyTranslation": legacy_text, "correctedTranslation": corrected, "arms": {}}
        for label, text in (("legacy", legacy_text), ("corrected", corrected)):
            scores = np.asarray(matrix @ runtime.embed_text(text)[0])[positions]
            ordered = np.argsort(-scores, kind="stable")
            case["arms"][label] = [{"id": rows[index][0], "fileName": rows[index][1], "semanticScore": float(scores[index])} for index in ordered[:12]]
        case["seconds"] = time.perf_counter() - started
        report["cases"].append(case)
        print(json.dumps({"query": query, "legacy": legacy_text, "corrected": corrected,
                          "beforeFirst": case["arms"]["legacy"][0], "afterFirst": case["arms"]["corrected"][0]}, ensure_ascii=False), flush=True)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT=" + str(output / "report.json"), flush=True)


if __name__ == "__main__":
    main()
