import json
import threading
import time
from types import SimpleNamespace

import pytest

from sfx_model_kit import search_timing


def test_new_fixture_preserves_original_error_without_data_root():
    error = ValueError('original')

    @search_timing.trace_search
    def search(self):
        raise error

    with pytest.raises(ValueError) as caught:
        search(object.__new__(type('Service', (), {})))
    assert caught.value is error


def test_logging_failure_cannot_replace_success_or_original_error(tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError('diagnostic failure')

    monkeypatch.setattr(search_timing, 'write_record', broken)

    @search_timing.trace_search
    def search(self, fail=False):
        if fail:
            raise ValueError('original')
        return {'results': []}

    service = SimpleNamespace(data_root=tmp_path)
    assert search(service)['performance']['status'] == 'ok'
    with pytest.raises(ValueError, match='original'):
        search(service, True)


def test_watchdog_bounds_rate_and_stops_on_finish(tmp_path):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    records = []
    clock = [0.0]
    diagnostics = SearchDiagnostics(lambda root, record: records.append(record),
                                    clock=lambda: clock[0], slow_seconds=2,
                                    interval=5, max_samples=2, start=False)
    trace = search_timing.SearchTrace()
    diagnostics.register(trace, tmp_path)
    clock[0] = 2
    diagnostics.tick()
    diagnostics.drain_one()
    assert len(records) == 1
    clock[0] = 3
    diagnostics.tick()
    diagnostics.drain_one()
    assert len(records) == 1
    clock[0] = 7
    diagnostics.tick()
    diagnostics.drain_one()
    clock[0] = 12
    diagnostics.tick()
    diagnostics.drain_one()
    assert len(records) == 2
    trace.finish('ok')
    diagnostics.tick()
    assert diagnostics.active_count == 0


def test_stage_change_resets_slow_age_and_scrubs_arbitrary_labels(tmp_path):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    records = []
    clock = [0.0]
    diagnostics = SearchDiagnostics(lambda root, record: records.append(record),
                                    clock=lambda: clock[0], slow_seconds=2, start=False)
    trace = search_timing.SearchTrace()
    diagnostics.register(trace, tmp_path)
    clock[0] = 10
    trace.stage('keyword', detail='lexical')
    diagnostics.tick()
    diagnostics.drain_one()
    assert not records
    clock[0] = 12
    diagnostics.tick()
    diagnostics.drain_one()
    assert records[-1]['phase'] == 'keyword'
    assert records[-1]['detail'] == 'lexical'
    trace.stage('SECRET QUERY E:/private/audio.wav', detail='SECRET')
    finished = trace.finish('ok')
    assert 'SECRET' not in json.dumps([records, finished])
    assert all(set(frame) == {'module', 'function', 'line'} for frame in records[0]['stack'])


def test_registry_queue_and_stack_are_bounded(tmp_path):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    diagnostics = SearchDiagnostics(lambda *args: None, max_active=1, max_pending=2, start=False)
    assert diagnostics.register(search_timing.SearchTrace(), tmp_path)
    assert not diagnostics.register(search_timing.SearchTrace(), tmp_path)
    assert diagnostics.submit(tmp_path, {'version': 1})
    assert diagnostics.submit(tmp_path, {'version': 1})
    assert not diagnostics.submit(tmp_path, {'version': 1})
    assert diagnostics.pending_count == 2


def test_blocked_writer_does_not_hold_foreground(tmp_path, monkeypatch):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    entered, release, returned = threading.Event(), threading.Event(), threading.Event()

    def blocked(*args):
        entered.set()
        release.wait(3)

    diagnostics = SearchDiagnostics(blocked)
    monkeypatch.setattr(search_timing, '_diagnostics', diagnostics)

    @search_timing.trace_search
    def search(self):
        return {'results': []}

    def run():
        search(SimpleNamespace(data_root=tmp_path))
        returned.set()

    worker = threading.Thread(target=run)
    try:
        worker.start()
        assert returned.wait(1)
        assert entered.wait(1)
    finally:
        release.set()
        worker.join(3)
        diagnostics.close()


def test_real_watchdog_samples_active_search_only(tmp_path, monkeypatch):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    sampled, release = threading.Event(), threading.Event()
    records = []

    def writer(root, record):
        records.append(record)
        if record.get('kind') == 'slow-stage':
            sampled.set()

    diagnostics = SearchDiagnostics(writer, slow_seconds=.02, interval=.05)
    monkeypatch.setattr(search_timing, '_diagnostics', diagnostics)

    @search_timing.trace_search
    def search(self):
        search_timing.stage('snapshot')
        with search_timing.detail('identity_wait'):
            assert release.wait(2)
        return {'results': []}

    worker = threading.Thread(target=search, args=(SimpleNamespace(data_root=tmp_path),))
    try:
        worker.start()
        assert sampled.wait(1)
        assert records[0]['phase'] == 'snapshot'
        assert records[0]['detail'] == 'identity_wait'
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive()
    count = sum(record.get('kind') == 'slow-stage' for record in records)
    time.sleep(.25)
    assert sum(record.get('kind') == 'slow-stage' for record in records) == count
    assert diagnostics.active_count == 0
    diagnostics.close()


def test_scoped_detail_preserves_response_and_restores_nested_state():
    trace = search_timing.SearchTrace()
    token = search_timing._active.set(trace)
    try:
        search_timing.stage('keyword', 'lexical')
        with pytest.raises(ValueError), search_timing.detail('history_wait'):
            assert trace.watch_state == ('keyword', 'history_wait')
            raise ValueError('not logged')
        assert trace.watch_state == ('keyword', 'lexical')
        record = trace.finish('error')
        assert set(record) == {'version', 'traceId', 'status', 'totalMs', 'stagesMs', 'boundary'}
        assert sum(record['stagesMs'].values()) == pytest.approx(record['totalMs'], abs=.02)
    finally:
        search_timing._active.reset(token)


def test_writer_exception_and_saturation_do_not_kill_diagnostics(tmp_path):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    calls = []

    def broken(root, record):
        calls.append(record)
        raise ValueError('private path should not be logged')

    diagnostics = SearchDiagnostics(broken, max_pending=1, start=False)
    assert diagnostics.submit(tmp_path, {'version': 1})
    assert not diagnostics.submit(tmp_path, {'version': 1})
    assert diagnostics.drain_one()
    assert diagnostics.submit(tmp_path, {'version': 1})
    assert diagnostics.drain_one()
    assert len(calls) == 2
    diagnostics.close()
    assert not diagnostics.submit(tmp_path, {})


def test_watchdog_file_rotation_and_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(search_timing, 'MAX_LOG_BYTES', 100)
    record = {'kind': 'slow-stage', 'phase': 'history', 'traceId': '0' * 32}
    search_timing.write_record(tmp_path, record)
    search_timing.write_record(tmp_path, record)
    paths = sorted((tmp_path / 'logs').iterdir())
    assert {path.name for path in paths} == {'search-watchdog.jsonl', 'search-watchdog.jsonl.1'}
    assert all(path.stat().st_size <= 100 for path in paths)
    search_timing.write_record(tmp_path, {'oversized': 'x' * 20000})
    assert not (tmp_path / 'logs/search-performance.jsonl').exists()


@pytest.mark.parametrize('cancelled', [False, True])
def test_async_final_record_is_private_and_preserves_cancellation(tmp_path, monkeypatch, cancelled):
    from sfx_model_kit.search_watchdog import SearchDiagnostics
    from sfx_model_kit.request_context import RequestCancelled

    written = threading.Event()
    records = []

    def writer(root, record):
        search_timing.write_record(root, record)
        records.append(record)
        written.set()

    diagnostics = SearchDiagnostics(writer)
    monkeypatch.setattr(search_timing, '_diagnostics', diagnostics)
    error = RequestCancelled()

    @search_timing.trace_search
    def search(self, query, audio_path):
        search_timing.stage('keyword')
        if cancelled:
            raise error
        return {'results': [], 'total': 0}

    try:
        if cancelled:
            with pytest.raises(RequestCancelled) as caught:
                search(SimpleNamespace(data_root=tmp_path), 'PRIVATE_QUERY', 'E:/PRIVATE_AUDIO.wav')
            assert caught.value is error
        else:
            result = search(SimpleNamespace(data_root=tmp_path), 'PRIVATE_QUERY', 'E:/PRIVATE_AUDIO.wav')
        assert written.wait(2)
        assert records[0]['status'] == ('cancelled' if cancelled else 'ok')
        if not cancelled:
            assert result['performance'] == records[0]
        assert 'PRIVATE' not in (tmp_path / 'logs/search-performance.jsonl').read_text()
        assert diagnostics.active_count == 0
    finally:
        diagnostics.close()


def test_failed_diagnostics_initialization_is_nonfatal(tmp_path, monkeypatch):
    def broken():
        raise RuntimeError('cannot create thread')

    monkeypatch.setattr(search_timing, 'diagnostics', broken)

    @search_timing.trace_search
    def search(self):
        raise LookupError('original')

    with pytest.raises(LookupError, match='original'):
        search(SimpleNamespace(data_root=tmp_path))


def test_stack_is_bounded_and_does_not_expose_locals_or_source_paths():
    from sfx_model_kit.search_watchdog import MAX_FRAMES, stack_locations

    def nested(depth):
        private_path = 'E:/SECRET_FILE.wav'
        if depth:
            return nested(depth - 1)
        return stack_locations(threading.get_ident())

    result = nested(64)
    assert len(result) == MAX_FRAMES
    assert 'SECRET' not in json.dumps(result)
    assert all(set(frame) == {'module', 'function', 'line'} for frame in result)


def test_scoped_detail_does_not_undo_a_new_phase():
    trace = search_timing.SearchTrace()
    token = search_timing._active.set(trace)
    try:
        with search_timing.detail('identity'):
            search_timing.stage('history')
        assert trace.watch_state == ('history', None)
    finally:
        search_timing._active.reset(token)


def test_partial_worker_start_failure_stops_first_worker(monkeypatch):
    from sfx_model_kit.search_watchdog import SearchDiagnostics

    targets = []

    class FakeThread:
        def __init__(self, *, target, **kwargs):
            self.target = target

        def start(self):
            targets.append(self.target)
            if len(targets) == 2:
                raise RuntimeError('writer thread unavailable')

    monkeypatch.setattr(threading, 'Thread', FakeThread)
    with pytest.raises(RuntimeError):
        SearchDiagnostics(lambda *args: None)
    assert targets[0].__self__.stopped.is_set()
