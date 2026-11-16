import pytest

from sfx_model_kit.desktop_store import connect
from test_desktop_service import service
from test_desktop_store import fixture_store
from test_external_reference import reference


def test_external_reference_search_preserves_full_ranking_scope_and_saved_snapshot(service):
    descriptor = reference()
    service.model_hashes = {"onnx/quantized/clap_audio_encoder_f32.onnx": descriptor["modelSha256"]}
    original = service.search("door", mode="semantic")
    service.runtime.embed_text = lambda value: pytest.fail("External search must not re-encode text")
    service.runtime.embed_audio = lambda value: pytest.fail("Prepared reference must not reopen audio")
    result = service.search(mode="audio", external_reference=descriptor)
    assert result["results"] == original["results"]
    assert result["externalReference"]["fileName"] == "reference.wav"
    assert "embedding" not in result["externalReference"]
    assert service.search(session_id=result["sessionId"])["results"] == result["results"]
    child = service.search(mode="audio", external_reference=descriptor, within_session=result["sessionId"], limit=1)
    assert child["withinResults"] and child["total"] == result["total"]
    service.organization.save_search("external", {"mode": "audio", "externalReference": descriptor})
    assert service.organization.summary()["savedSearches"][0]["options"]["externalReference"] == descriptor
    with pytest.raises(ValueError, match="模型"):
        service.search(mode="audio", external_reference={**descriptor, "modelSha256": "c" * 64})
    with pytest.raises(ValueError, match="分页"):
        service.search(session_id=result["sessionId"], external_reference=descriptor)
    service.history.flush(timeout=3)
    with connect(service.database) as connection:
        assert connection.execute("SELECT count(*) FROM user_search_history").fetchone()[0] == 2
