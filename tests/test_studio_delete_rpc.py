from sfx_model_kit.request_scheduler import METHOD_LANES
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_project_delete_is_exposed_and_scheduled(service):
    saved = service.studio.save({"name": "delete rpc", "layers": []})
    result = service.dispatch("delete_project", {"project_id": saved["id"], "expected_revision": saved["revision"]})
    assert result == {"id": saved["id"], "deleted": True}
    assert METHOD_LANES["delete_project"] == "maintenance"
    assert service.studio.list_projects() == []


def test_preset_delete_is_exposed_and_scheduled(service):
    preset = service.studio.presets("delete rpc", [])[0]
    result = service.dispatch("delete_effect_preset", {"name": preset["name"], "expected_revision": preset["revision"]})
    assert result == []
    assert METHOD_LANES["delete_effect_preset"] == "maintenance"
