import pytest

from sfx_model_kit import desktop_indexer as module
from test_index_cancel_signal import manager


def test_background_checks_reuse_database_state_for_fifty_milliseconds(monkeypatch):
    instance = manager()
    clock = [100.0]
    reads = []
    monkeypatch.setattr(module.time, 'monotonic', lambda: clock[0])
    instance._active = lambda job: reads.append(job) or True
    for attempt in range(100):
        instance._yield_to_search('current')
    assert reads == ['current']
    clock[0] += .051
    instance._yield_to_search('current')
    assert reads == ['current', 'current']
    instance._check('current')
    assert len(reads) == 3


def test_signal_interrupts_cached_checkpoint_immediately(monkeypatch):
    instance = manager()
    monkeypatch.setattr(module.time, 'monotonic', lambda: 100.0)
    instance._active = lambda job: True
    instance._yield_to_search('current')
    instance.requested_stop.set()
    with pytest.raises(module.ScanInterrupted):
        instance._yield_to_search('current')


def test_checkpoint_rechecks_different_job_and_does_not_cache_failure(monkeypatch):
    instance = manager()
    monkeypatch.setattr(module.time, 'monotonic', lambda: 100.0)
    reads = []
    instance._active = lambda job: reads.append(job) or job == 'current'
    instance._yield_to_search('current')
    for attempt in range(2):
        with pytest.raises(module.ScanInterrupted):
            instance._yield_to_search('other')
    assert reads == ['current', 'other', 'other']


def test_external_state_change_is_observed_at_next_poll(monkeypatch):
    instance = manager()
    clock = [100.0]
    active = [True]
    monkeypatch.setattr(module.time, 'monotonic', lambda: clock[0])
    instance._active = lambda job: active[0]
    instance._yield_to_search('current')
    active[0] = False
    clock[0] += .051
    with pytest.raises(module.ScanInterrupted):
        instance._yield_to_search('current')
