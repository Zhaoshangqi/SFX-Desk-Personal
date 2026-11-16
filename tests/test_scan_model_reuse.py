from sfx_model_kit import desktop_indexer as indexer
from test_index_progress import fixture, run_scan


def test_scan_selects_short_group_profile_once_per_runtime(fixture, monkeypatch):
    from sfx_model_kit import gpu_components
    service, source, calls = fixture
    selected = []
    monkeypatch.setattr(gpu_components, 'scan_audio_workers', lambda: selected.append(16) or 16)
    assert run_scan(service, source)['state'] == 'completed'
    assert service.jobs._scan_runtime.scan_group_workers == 16
    (source / 'new.wav').write_bytes((source / 'tagged.wav').read_bytes())
    assert run_scan(service, source)['state'] == 'completed'
    assert selected == [16]


def test_consecutive_scans_reuse_models_for_same_model_identity(fixture, monkeypatch):
    service, source, calls = fixture
    created = {'audio': 0, 'ucs': 0}

    def audio_init(instance, *args, **kwargs):
        created['audio'] += 1

    def ucs_init(instance, *args, **kwargs):
        created['ucs'] += 1

    monkeypatch.setattr(indexer.ClapRuntime, '__init__', audio_init)
    monkeypatch.setattr(indexer.UCSModels, '__init__', ucs_init)
    assert run_scan(service, source)['state'] == 'completed'
    (source / 'new.wav').write_bytes((source / 'tagged.wav').read_bytes())
    assert run_scan(service, source)['state'] == 'completed'
    assert created == {'audio': 1, 'ucs': 1}
    service.model_hashes = {'different': 'model'}
    (source / 'third.wav').write_bytes((source / 'tagged.wav').read_bytes())
    assert run_scan(service, source)['state'] == 'completed'
    assert created == {'audio': 2, 'ucs': 2}


def test_scan_uses_existing_verified_model_cache(fixture, monkeypatch):
    from sfx_model_kit import model_restart
    service, source, calls = fixture
    seen = []

    def verify(root, cache, verifier):
        seen.append(cache)
        return verifier(root)

    monkeypatch.setattr(model_restart, 'verify_models_cached', verify)
    assert run_scan(service, source)['state'] == 'completed'
    assert seen == [service.model_verification_restart]
