from sfx_model_kit import desktop_service
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_service_constructs_identity_restart_in_private_cache(service, monkeypatch):
    instances = []
    original = desktop_service.IdentityCache

    def cache(*args, **options):
        restart = options['restart']
        instances.append(restart)
        assert restart.database == service.database
        assert restart.path == service.data_root / 'cache/identity-signatures-v1.sqlite3'
        return original(*args, **options)

    monkeypatch.setattr(desktop_service, 'IdentityCache', cache)
    fresh = desktop_service.DesktopService(service.data_root, service.model_root)
    try:
        assert len(instances) == 1
        assert fresh.search_tree.identity_cache is fresh.identity_cache
    finally:
        fresh.close()


def test_models_keep_verification_and_pass_private_text_cache(service, monkeypatch):
    service.runtime = None
    service.model_hashes = None
    calls = []
    expected = object()

    def verify(*args):
        calls.append('verify')
        return {'verified': 'hash'}

    def runtime(root, **options):
        calls.append('runtime')
        assert root == service.model_root
        assert options['intra_op_threads'] == 4
        assert options['text_cache_path'] == service.data_root / 'cache/text-embeddings-v1.sqlite3'
        return expected

    monkeypatch.setattr(desktop_service, 'verify_models_cached', verify)
    monkeypatch.setattr(desktop_service, 'ClapRuntime', runtime)
    assert service.models() is expected
    assert service.models() is expected
    assert calls == ['verify', 'runtime']
