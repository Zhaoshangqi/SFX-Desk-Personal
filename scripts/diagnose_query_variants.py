import sys

sys.dont_write_bytecode = True

import json
from pathlib import Path

from sfx_model_kit.desktop_service import DesktopService


def main():
    project = Path(__file__).resolve().parents[1]
    root = project / ".cache/query-match-b803546f92464480ac3e0da4562922bd"
    service = DesktopService(root / "data", project / "models")
    queries = ["armor", "metal armor plate rubbing against clothes", "The sound of metal armor plates rubbing against clothing while repairing armor in a first person shooter game.",
               "金属护甲与衣服摩擦的声音", "FPS游戏中主角修理护甲时铁板与衣服相互摩擦的声音", "铠甲", "metal door"]
    cases = []
    try:
        for query in queries:
            result = service.search(query, mode="semantic", limit=12)
            case = {"query": query, "translatedQuery": result.get("translatedQuery"),
                    "top": [{"fileName": row["fileName"], "semanticScore": row["semanticScore"]} for row in result["results"]]}
            cases.append(case)
            print(json.dumps(case, ensure_ascii=False), flush=True)
        (root / "variants.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        service.close()


if __name__ == "__main__":
    main()
