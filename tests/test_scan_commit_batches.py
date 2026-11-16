import numpy as np
import soundfile as sf

from test_index_progress import fixture, run_scan


def test_local_scan_commits_complete_batch_and_final_remainder(fixture, monkeypatch):
    service, source, calls = fixture
    for position in range(40):
        sf.write(source / f'{position}.wav', np.zeros(480), 48000)
    batches = []
    original = service.jobs._commit_vectors
    def commit(library, records, hashes):
        batches.append(len(records))
        return original(library, records, hashes)
    monkeypatch.setattr(service.jobs, '_commit_vectors', commit)
    monkeypatch.delenv('SFX_SCAN_VECTOR_BATCH', raising=False)
    job = run_scan(service, source)
    assert job['state'] == 'completed'
    assert job['progress']['vectors']['written'] == 41
    assert batches == [41]


def test_network_policy_keeps_small_batch(monkeypatch):
    from sfx_model_kit import gpu_components
    from sfx_model_kit.scan_commit_policy import vector_commit_size
    monkeypatch.delenv('SFX_SCAN_VECTOR_BATCH', raising=False)
    monkeypatch.setattr(gpu_components, 'network_sources', lambda paths: True)
    assert vector_commit_size(['Z:/audio']) == 16


def test_explicit_benchmark_override_is_bounded(monkeypatch):
    from sfx_model_kit.scan_commit_policy import vector_commit_size
    for value, expected in [('16', 16), ('128', 128), ('99999', 16), ('invalid', 16), ('0', 16)]:
        monkeypatch.setenv('SFX_SCAN_VECTOR_BATCH', value)
        assert vector_commit_size(['F:/audio']) == expected


def test_pause_flushes_buffer_smaller_than_batch_and_resume_reuses_it(fixture, monkeypatch):
    from sfx_model_kit import desktop_indexer
    service, source, calls = fixture
    for position in range(20):
        sf.write(source / f'{position}.wav', np.zeros(480), 48000)
    original = desktop_indexer.ClapRuntime.embed_audio
    def embed(runtime, path):
        result = original(runtime, path)
        if calls['audio'] == 5:
            service.jobs.requested_stop.set()
        return result
    monkeypatch.setattr(desktop_indexer.ClapRuntime, 'embed_audio', embed)
    paused = run_scan(service, source)
    assert paused['state'] == 'paused'
    assert paused['progress']['vectors']['written'] == 4
    monkeypatch.setattr(desktop_indexer.ClapRuntime, 'embed_audio', original)
    resumed = run_scan(service, source)
    assert resumed['state'] == 'completed'
    assert resumed['progress']['vectors']['reused'] == 4
    assert resumed['progress']['vectors']['written'] == 17
