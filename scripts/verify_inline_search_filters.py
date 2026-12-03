"""Exercise the isolated desktop's real worker and UI with generated audio."""

import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from playwright.sync_api import expect, sync_playwright


def main():
    root = Path(sys.argv[1]).resolve(strict=True)
    if root.name != "candidate-combined-search" or root.drive.upper() != "E:":
        raise ValueError("Expected the dedicated E: candidate")
    data = root / "validation-profile"
    source = root / "validation-audio"
    if data.resolve(strict=True) != data or source.resolve() != source:
        raise ValueError("Validation must stay inside the standalone candidate")
    fixtures = {
        "metal_hit_tiny.wav": 90,
        "metal_hit_short.wav": 1999,
        "metal_hit_edge.wav": 2000,
        "metal_hit_long.wav": 6000,
        "metal_hit_other.flac": 900,
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:9332")
        page = next(p for ctx in browser.contexts for p in ctx.pages if p.url == "http://tauri.localhost/")
        page.set_default_timeout(90_000)

        def request(method, **params):
            envelope = page.evaluate(
                "async ({method,params}) => { try { return {result: await window.__TAURI_INTERNALS__.invoke('worker_request', {method,params})}; } catch(error) { return {error}; } }",
                dict(method=method, params=params),
            )
            if "error" in envelope:
                raise RuntimeError(f"{method}: {envelope['error']}")
            return envelope["result"]

        field = page.get_by_role("searchbox", name="搜索音效")
        field.wait_for()
        state = request("health")
        assert Path(state["dataRoot"]).resolve() == data.resolve(), state["dataRoot"]
        if not source.exists():
            assert state["files"] == 0, state["files"]
            source.mkdir()
            for name, duration in fixtures.items():
                t = np.arange(duration * 48) / 48000
                signal = sum(np.sin(2 * np.pi * frequency * t) for frequency in (690, 1105, 1730))
                sf.write(source / name, 0.15 * np.exp(-t * 4) * signal, 48000)
            job = request("start_scan", root=str(source))
            deadline = time.monotonic() + 150
            while True:
                status = next(item for item in request("jobs") if item["id"] == job["jobId"])
                if status["state"] == "completed":
                    assert status["failed"] == 0, status
                    break
                if status["state"] in ("failed", "paused", "cancelled") or time.monotonic() > deadline:
                    raise RuntimeError(status)
                time.sleep(0.5)
        else:
            assert set(path.name for path in source.iterdir()) == fixtures.keys()
            assert any(Path(job["library_root"]) == source and job["state"] == "completed" for job in request("jobs"))
        state = request("health")
        assert state["files"] == state["vectors"] == len(fixtures), state

        query = "金属撞击 dur:<2s type:wav"
        first = request("search", query=query, mode="hybrid", sort="name", limit=1)
        assert first["query"] == query
        assert first["total"] == 2 and first["hasMore"], first
        assert first["translatedQuery"] and "dur:" not in first["translatedQuery"], first
        second = request("search", session_id=first["sessionId"], offset=1)
        combined = first["results"] + second["results"]
        assert {item["fileName"] for item in combined} == {"metal_hit_tiny.wav", "metal_hit_short.wav"}
        assert all(item["semanticScore"] is not None and item["durationMs"] < 2000 for item in combined), combined
        inclusive = request("search", query="dur:<=2s type:wav")
        assert {item["fileName"] for item in inclusive["results"]} == {item["fileName"] for item in combined} | {"metal_hit_edge.wav"}
        wide = request("search", query="dur:<20s type:wav")
        assert wide["total"] == 4, wide

        page.get_by_label("检索策略", exact=True).select_option("all")
        field.fill(query)
        page.get_by_role("button", name="搜索", exact=True).click()
        for item in combined:
            expect(page.get_by_role("button", name=f"选择 {item['fileName']}", exact=True)).to_be_visible(timeout=90_000)
        for name in fixtures.keys() - {item["fileName"] for item in combined}:
            expect(page.get_by_role("button", name=f"选择 {name}", exact=True)).to_have_count(0)
        page.screenshot(path=str(root / "validation-ui.png"))
        field.fill("金属撞击 dur:<2kg type:wav")
        page.get_by_role("button", name="搜索", exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="时长条件无效")).to_be_visible(timeout=30_000)

        proof = {
            "files": state["files"], "vectors": state["vectors"], "query": query,
            "translatedQuery": first["translatedQuery"],
            "matches": [{key: item[key] for key in ("fileName", "durationMs", "semanticScore")} for item in combined],
            "inclusiveTotal": inclusive["total"], "expandedTotal": wide["total"],
            "uiVerified": True, "invalidInputRejected": True,
        }
        (root / "validation.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(proof, ensure_ascii=False))


if __name__ == "__main__":
    main()
