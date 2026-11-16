import sys

sys.dont_write_bytecode = True

import json
from pathlib import Path

import numpy as np

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.runtime import normalize_rows


def main():
    project = Path(__file__).resolve().parents[1]
    root = project / ".cache/query-match-b803546f92464480ac3e0da4562922bd"
    service = DesktopService(root / "data", project / "models")
    cases = []
    try:
        runtime = service.models()
        with connect(service.database) as connection:
            names = dict(connection.execute("SELECT id,file_name FROM audio_files"))
            allowed = {row[0] for row in connection.execute(
                "SELECT a.id FROM audio_files a LEFT JOIN audio_details d ON d.file_id=a.id "
                "WHERE a.available=1 AND coalesce(json_extract(d.metadata_json,'$.is_primary'),1)=1")}
            encoding = runtime.tokenizer.encode("armor")
            token_count = sum(encoding.attention_mask)
            for pad_id in (1, 0, 2):
                for mask_kind in ("valid", "all"):
                    input_ids = np.asarray([encoding.ids], dtype=np.int64)
                    input_ids[:, token_count:] = pad_id
                    mask = (np.asarray([encoding.attention_mask], dtype=np.int64) if mask_kind == "valid"
                            else np.ones_like(input_ids))
                    embedding = normalize_rows(runtime.text_session.run(["text_embedding"],
                        {"input_ids": input_ids, "attention_mask": mask})[0])
                    ranking = service._semantic(connection, embedding, allowed, 12)
                    case = {"paddingId": pad_id, "mask": mask_kind, "tokenIds": encoding.ids[:token_count],
                            "top": [{"fileName": names[file_id], "semanticScore": score} for file_id, score in ranking]}
                    cases.append(case)
                    print(json.dumps(case, ensure_ascii=False), flush=True)
        (root / "text-inputs.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
        special_cases = []
        with connect(service.database) as connection:
            for query, specials in (("armor", False), (" armor", True), ("armor ", True), (" armor", False)):
                encoding = runtime.tokenizer.encode(query, add_special_tokens=specials)
                embedding = normalize_rows(runtime.text_session.run(["text_embedding"], {
                    "input_ids": np.asarray([encoding.ids], dtype=np.int64),
                    "attention_mask": np.asarray([encoding.attention_mask], dtype=np.int64)})[0])
                ranking = service._semantic(connection, embedding, allowed, 12)
                case = {"query": query, "specialTokens": specials, "tokenIds": encoding.ids[:sum(encoding.attention_mask)],
                        "top": [{"fileName": names[file_id], "semanticScore": score} for file_id, score in ranking]}
                special_cases.append(case)
                print(json.dumps(case, ensure_ascii=False), flush=True)
        (root / "text-special-tokens.json").write_text(json.dumps(special_cases, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        service.close()


if __name__ == "__main__":
    main()
