import sqlite3

import pytest

from sfx_model_kit import desktop_service
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from sfx_model_kit.request_scheduler import METHOD_LANES
from test_desktop_service import service
from test_desktop_store import fixture_store


def test_progress_poll_does_not_wait_on_query_lane():
    assert METHOD_LANES.get('search_progress') == 'control'


def test_exact_first_page_is_visible_before_signature_snapshot(service, monkeypatch):
    expected = service.search('door')['results']
    original = service.identity_cache.capture
    observed = []

    def capture(connection, ids):
        progress = service.dispatch('search_progress', {'progress_id': 'test-progress'})
        if progress['state'] == 'provisional':
            observed.append(progress)
        return original(connection, ids)

    monkeypatch.setattr(service.identity_cache, 'capture', capture)
    result = service.search('door', progress_id='test-progress')
    assert observed and observed[0]['stage'] == 'finalizing'
    assert observed[0]['approximate'] is False and observed[0]['total'] is None
    assert [row['id'] for row in observed[0]['results']] == [row['id'] for row in expected]
    assert result['results'] == expected and result['totalIsExact'] is True
    assert service.search_progress('test-progress')['state'] == 'complete'


def test_cancelled_search_removes_early_rows_and_publishes_no_snapshot(service, monkeypatch):
    context = RequestContext()
    before = len(service.search_sessions.snapshots)

    def capture(*args):
        assert service.search_progress('cancel')['state'] == 'provisional'
        context.cancel()
        raise RequestCancelled()

    monkeypatch.setattr(service.identity_cache, 'capture', capture)
    with request_context(context), pytest.raises(RequestCancelled):
        service.search('door', progress_id='cancel')
    assert service.search_progress('cancel')['state'] == 'cancelled'
    assert not service.search_progress('cancel')['results']
    assert len(service.search_sessions.snapshots) == before


@pytest.mark.parametrize('failure', [OSError, sqlite3.OperationalError])
def test_preview_hydration_failure_does_not_break_final_search(service, monkeypatch, failure):
    original = service._records
    calls = []

    def records(*args):
        calls.append(True)
        if len(calls) == 1:
            raise failure('preview-only transient')
        return original(*args)

    monkeypatch.setattr(service, '_records', records)
    assert service.search('door', progress_id='fallback')['total'] == 2
    assert service.search_progress('fallback')['state'] == 'complete'


def test_progress_does_not_change_legacy_api_or_allow_paging_tokens(service):
    result = service.search('door')
    with pytest.raises(ValueError, match='new searches'):
        service.search(session_id=result['sessionId'], progress_id='invalid')


def test_progress_rpc_is_delivered_while_snapshot_is_blocked(service, monkeypatch):
    import threading
    from test_worker_scheduler_review import ReviewServer

    entered, release = threading.Event(), threading.Event()
    original = service.identity_cache.capture

    def capture(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)

    monkeypatch.setattr(service.identity_cache, 'capture', capture)
    server = ReviewServer(monkeypatch, service.dispatch)
    try:
        server.input.send('search', 'search', params={'query': 'door', 'progress_id': 'poll'})
        assert entered.wait(3)
        server.input.send('poll', 'search_progress', params={'progress_id': 'poll'})
        status = server.output.frames.get(timeout=2)
        assert status['id'] == 'poll' and status['result']['state'] == 'provisional'
        assert status['result']['results'] and status['result']['total'] is None
        release.set()
        final = server.output.frames.get(timeout=3)
        assert final['id'] == 'search' and final['result']['totalIsExact'] is True
    finally:
        release.set()
        server.cleanup()


def test_ann_preview_precedes_exact_vector_work_without_changing_final(service, monkeypatch):
    expected = service.search('door')
    first = expected['results'][0]['id']
    from types import SimpleNamespace
    starts = []
    manager = SimpleNamespace(start=lambda: starts.append(True), refresh=lambda: None, search=lambda *args, **kwargs: [(first, 1.0)])
    monkeypatch.setattr(service, 'ann_preview', manager)
    original = service._semantic
    early = []

    def semantic(*args, **kwargs):
        early.append(service.search_progress('ann'))
        return original(*args, **kwargs)

    monkeypatch.setattr(service, '_semantic', semantic)
    final = service.search('door', progress_id='ann')
    assert starts == [True]
    assert early[0]['approximate'] is True and early[0]['results'][0]['id'] == first
    assert final['results'] == expected['results'] and final['total'] == expected['total']


def test_ann_failure_and_stale_out_of_scope_ids_cannot_change_final(service, monkeypatch):
    from types import SimpleNamespace
    expected = service.search('door')
    def broken(*args, **kwargs):
        raise OSError('bad index')
    monkeypatch.setattr(service, 'ann_preview', SimpleNamespace(start=lambda: None, refresh=lambda: None, search=broken))
    assert service.search('door', progress_id='broken')['results'] == expected['results']
    service.ann_preview.search = lambda *args, **kwargs: [(987654321, 1.0)]
    assert service.search('door', progress_id='stale')['results'] == expected['results']
