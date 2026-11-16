import json

import pytest

from sfx_model_kit.search_progress import ProgressRegistry, progressive_search, publish_preview
from sfx_model_kit.request_context import RequestCancelled


def test_preview_is_bounded_copied_and_never_a_snapshot():
    registry = ProgressRegistry()
    lease = registry.begin('query-1')
    records = [{'id': index, 'description': 'x' * 5000} for index in range(300)]
    assert registry.publish(lease, records, approximate=True, stage='candidates')
    records[0]['id'] = -1
    result = registry.status('query-1')
    assert result['state'] == 'provisional' and result['approximate'] is True
    assert result['total'] is None and 'sessionId' not in result
    assert len(result['results']) == 200 and result['results'][0]['id'] == 0
    assert len(json.dumps(result)) < 1024 * 1024
    result['results'].clear()
    assert len(registry.status('query-1')['results']) == 200


def test_finish_clear_and_expiry_prevent_late_publication():
    now = [0.0]
    registry = ProgressRegistry(ttl=2, clock=lambda: now[0])
    old = registry.begin('query')
    registry.finish(old, 'cancelled')
    assert not registry.publish(old, [{'id': 1}], approximate=True, stage='late')
    assert registry.status('query')['results'] == []
    with pytest.raises(ValueError):
        registry.begin('query')
    now[0] = 3
    fresh = registry.begin('query')
    assert not registry.publish(old, [{'id': 1}], approximate=True, stage='late')
    registry.clear()
    assert not registry.publish(fresh, [{'id': 1}], approximate=False, stage='late')
    assert registry.status('query')['state'] == 'missing'


def test_capacity_declines_preview_without_evicting_active_owner():
    registry = ProgressRegistry(capacity=1)
    first = registry.begin('first')
    assert registry.begin('second') is None
    assert registry.status('first')['state'] == 'running'
    registry.finish(first, 'complete')
    assert registry.begin('second') is not None


@pytest.mark.parametrize('token', ['', 'x' * 129, '../other', None, 2])
def test_invalid_token_rejected(token):
    with pytest.raises(ValueError):
        ProgressRegistry().begin(token)


@pytest.mark.parametrize('failure,state', [(None, 'complete'), (ValueError('bad'), 'failed'), (RequestCancelled(), 'cancelled')])
def test_decorator_preserves_final_or_error_and_removes_preview(failure, state):
    class Service:
        search_progress_store = ProgressRegistry()

        @progressive_search
        def search(self):
            assert publish_preview([{'id': 1}], approximate=True)
            assert self.search_progress_store.status('owned')['state'] == 'provisional'
            if failure:
                raise failure
            return {'total': 100, 'sessionId': 'final'}

    service = Service()
    if failure:
        with pytest.raises(type(failure)):
            service.search(progress_id='owned')
    else:
        assert service.search(progress_id='owned')['total'] == 100
    result = service.search_progress_store.status('owned')
    assert result['state'] == state and not result['results']
    assert not publish_preview([{'id': 2}], approximate=False)


def test_cancellation_at_publish_is_propagated():
    from sfx_model_kit.request_context import RequestContext, request_context
    registry = ProgressRegistry()
    lease = registry.begin('cancelled')
    context = RequestContext()
    context.cancel()
    with request_context(context), pytest.raises(RequestCancelled):
        registry.publish(lease, [{'id': 1}], approximate=False, stage='finalizing')
