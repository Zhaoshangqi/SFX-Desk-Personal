import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import onnxruntime as ort

from sfx_model_kit.translation import LocalTranslator, contains_chinese


class InputCaptured(Exception):
    pass


def main():
    root = Path(__file__).resolve().parents[1]
    oracle_path = root / ".cache/reference-tokenizer-audit.json"
    oracle = json.loads(oracle_path.read_text(encoding="utf-8"))
    original = ort.InferenceSession

    def single_thread(path, options, **kwargs):
        options.intra_op_num_threads = 1
        return original(path, options, **kwargs)

    with patch("sfx_model_kit.translation.ort.InferenceSession", side_effect=single_thread):
        translator = LocalTranslator(root / "models")
    captured = []

    def capture(outputs, inputs):
        captured.append(inputs["input_ids"][0].tolist())
        raise InputCaptured()

    translator.encoder = SimpleNamespace(run=capture)
    checked = []
    for case in oracle["translationCases"]:
        query = case["query"]
        captured.clear()
        if contains_chinese(query):
            try:
                translator.translate(query)
            except InputCaptured:
                pass
            assert captured == [case["official"]], (query, captured, case["official"])
            checked.append({"query": query, "officialSourceIdsExact": True})
        else:
            assert translator.translate(query) == query.strip() and not captured
            checked.append({"query": query, "englishPassthrough": True})
    report = {"oracleSha256": hashlib.sha256(oracle_path.read_bytes()).hexdigest(), "cases": checked,
              "modelInferencePerformed": False, "count": len(checked), "passed": True}
    path = root / ".cache/production-token-contract.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(path), "count": len(checked), "passed": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
