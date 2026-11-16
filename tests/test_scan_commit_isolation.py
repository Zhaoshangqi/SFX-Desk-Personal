import importlib.util
from pathlib import Path
import pytest


def load_probe():
    script = Path(__file__).parents[1] / 'scripts/audit_scan_boundaries_20261022.py'
    spec = importlib.util.spec_from_file_location('scan_probe', script)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    return probe


@pytest.mark.parametrize('case', ['disappears_before_commit', 'partial_write'])
def test_bad_file_does_not_rollback_other_files(tmp_path, case):
    result = load_probe().probe(tmp_path, case)
    assert result['job']['state'] == 'completed', result
    assert result['indexedFiles'] == ['second.wav'], result


@pytest.mark.parametrize('case', ['disk_full', 'database_locked'])
def test_systemic_failure_is_not_silently_skipped(tmp_path, case):
    result = load_probe().probe(tmp_path, case)
    assert result['job']['state'] == 'failed', result
    assert result['indexedFiles'] == [], result


@pytest.mark.parametrize('pipeline', ['0', '1'])
def test_both_scan_modes_ignore_reserved_sidecars(tmp_path, monkeypatch, pipeline):
    monkeypatch.setenv('SFX_SCAN_PIPELINE', pipeline)
    result = load_probe().probe(tmp_path, 'appledouble')
    assert result['job']['state'] == 'completed', result
    assert set(result['indexedFiles']) == {'first.wav', 'second.wav'}, result


@pytest.mark.parametrize('pipeline', ['0', '1'])
def test_network_scan_helpers_preserve_files_and_exit(tmp_path, monkeypatch, pipeline):
    import sfx_model_kit.desktop_indexer as indexer
    from sfx_model_kit.source_io import SourceIOPool
    pools = []
    def create_pool():
        pool = SourceIOPool(timeout=10)
        pools.append(pool)
        return pool
    monkeypatch.setenv('SFX_SCAN_PIPELINE', pipeline)
    monkeypatch.setattr(indexer, 'network_path', lambda path: True)
    monkeypatch.setattr(indexer, 'SourceIOPool', create_pool)
    result = load_probe().probe(tmp_path, 'appledouble')
    assert result['job']['state'] == 'completed', result
    assert set(result['indexedFiles']) == {'first.wav', 'second.wav'}, result
    assert pools and all(pool.closed for pool in pools)
    assert all(client.process.poll() is not None for pool in pools for client in pool.clients.values())
