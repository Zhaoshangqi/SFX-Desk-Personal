from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import desktop_service
from sfx_model_kit.audio_clips import source_identity
from sfx_model_kit.desktop_store import connect, digest
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_worker_scheduling import RunningServer


def indexed_audio(service, tmp_path):
    source = tmp_path / "metal.wav"
    sf.write(source, np.linspace(-0.2, 0.2, 48000), 48000, subtype="PCM_24")
    with connect(service.database) as connection:
        file_id = connection.execute("SELECT id FROM audio_files WHERE file_name='metal.wav'").fetchone()[0]
        connection.execute("UPDATE audio_files SET path=? WHERE id=?", (str(source), file_id))
    return source, file_id


@pytest.mark.parametrize("method", ["preview", "prepare_clip", "export"])
def test_actual_keyword_snapshot_completes_while_media_io_is_blocked(service, tmp_path, monkeypatch, method):
    source, file_id = indexed_audio(service, tmp_path)
    original_hash = digest(source)
    before = service.search("metal", mode="keyword")
    entered = threading.Event()
    release = threading.Event()
    if method == "export":
        target = tmp_path / "export"
        target.mkdir()
        original = desktop_service.shutil.copyfile

        def blocked_copy(*args, **kwargs):
            entered.set()
            assert release.wait(30)
            return original(*args, **kwargs)

        monkeypatch.setattr(desktop_service.shutil, "copyfile", blocked_copy)
        params = {"file_ids": [file_id], "destination": str(target)}
    else:
        process_method = "Popen" if method == "preview" else "run"
        original = getattr(desktop_service.subprocess, process_method)

        def blocked_ffmpeg(*args, **kwargs):
            entered.set()
            assert release.wait(30)
            return original(*args, **kwargs)

        monkeypatch.setattr(desktop_service.subprocess, process_method, blocked_ffmpeg)
        params = {"file_id": file_id}
        if method == "prepare_clip":
            params.update(start=0.25, end=0.75, source_identity=source_identity(source))
    server = RunningServer(service)
    try:
        server.input.send("media", method, params)
        assert entered.wait(3)
        server.input.send("search", "search", {"query": "metal", "mode": "keyword"})
        response = server.output.receive(timeout=10)
        assert response["id"] == "search", response
        assert response["result"]["results"] == before["results"]
        token = response["result"]["sessionId"]
        server.input.send("page", "search", {"session_id": token})
        assert server.output.receive(timeout=10)["result"]["results"] == before["results"]
        assert not release.is_set()
        release.set()
        result = server.output.receive(timeout=5)
        assert result["id"] == "media" and "error" not in result, result
        artifact = Path(result["result"]["paths"][0] if method == "export" else result["result"]["path"])
        assert artifact.is_file()
        if method == "prepare_clip":
            samples, sample_rate = sf.read(source, dtype="float32")
            clipped, clip_rate = sf.read(artifact, dtype="float32")
            assert clip_rate == sample_rate
            np.testing.assert_array_equal(clipped, samples[12000:36000])
        assert digest(source) == original_hash
    finally:
        release.set()
        server.close()
        service.close()


def test_background_preview_and_rpc_share_one_cache_publication_owner(service, tmp_path, monkeypatch):
    source, file_id = indexed_audio(service, tmp_path)
    entered = threading.Event()
    release = threading.Event()
    concurrent_decoder = threading.Event()
    calls = []
    original = desktop_service.subprocess.Popen

    def blocked_ffmpeg(*args, **kwargs):
        calls.append(threading.get_ident())
        if len(calls) > 1:
            concurrent_decoder.set()
        entered.set()
        assert release.wait(30)
        return original(*args, **kwargs)

    monkeypatch.setattr(desktop_service.subprocess, "Popen", blocked_ffmpeg)
    server = RunningServer(service)
    try:
        with ThreadPoolExecutor(max_workers=1) as background:
            preview = background.submit(service.preview, file_id)
            try:
                assert entered.wait(2)
                server.input.send("preview", "preview", {"file_id": file_id})
                server.input.send("query", "search", {"query": "metal", "mode": "keyword"})
                assert server.output.receive(timeout=10)["id"] == "query"
                assert not concurrent_decoder.wait(0.25), "background render and RPC both write the same .partial.wav"
            finally:
                release.set()
            expected = preview.result(timeout=5)
        response = server.output.receive(timeout=5)
        assert response == {"version": 1, "id": "preview", "result": expected}
        assert len(calls) == 1
        assert Path(expected["path"]).is_file()
    finally:
        release.set()
        server.close()
        service.close()
