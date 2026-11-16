import uuid

import pytest

from sfx_model_kit import desktop_service
from test_desktop_service import service
from test_desktop_store import fixture_store
from sfx_model_kit.desktop_store import connect


FAST = dict(version=1, mode='fast')


def test_result_pages_do_not_fetch_unused_metadata_blobs(service):
    with connect(service.database) as connection:
        identifiers = [row[0] for row in connection.execute('SELECT id FROM audio_files')]
        expected = {identifier: service._record(connection, identifier) for identifier in identifiers}
        statements = []
        connection.set_trace_callback(statements.append)
        assert service._records(connection, identifiers) == expected
        assert all('d.*' not in statement and 'metadata_json' not in statement for statement in statements)


def test_complete_fallback_matches_focused_and_stays_visible(service):
    baseline = service.search('door', mode='semantic', retrieval_policy=dict(version=1, mode='focused'))
    response = service.search('door', mode='semantic', retrieval_policy=FAST)
    assert response['results'] == baseline['results']
    assert response['totalIsExact']
    assert response['searchExecution']['backend'] == 'complete'
    assert response['searchExecution']['fallbackReason'] == 'small_scope'
    assert response['retrieval']['requestedMode'] == 'fast'


def test_approximate_results_keep_provenance_in_pages_history_and_refinement(service, monkeypatch):
    baseline = service.search('door', mode='semantic')
    rows = [(record['id'], record['semanticScore']) for record in baseline['results']]

    def ready(*args):
        return rows, dict(backend='approximate', candidateLimit=6096, scopeCount=9000, qualityCertified=False)

    def no_full_scan(*args, **kwargs):
        pytest.fail('ready fast path executed full vector scan')

    monkeypatch.setattr(desktop_service, 'fast_candidates', ready)
    monkeypatch.setattr(service, '_semantic', no_full_scan)
    response = service.search('door', mode='semantic', retrieval_policy=FAST, limit=1)
    assert response['approximate'] and not response['totalIsExact']
    assert response['retrieval']['reason'] == 'fast_threshold'
    assert 'distribution' not in response['retrieval']
    page = service.search(session_id=response['sessionId'])
    assert page['approximate'] and not page['totalIsExact']
    node = str(uuid.uuid4())
    service.save_search_node(node, response['sessionId'])
    restored = service.search(tree_node_id=node)
    assert restored['approximate'] and not restored['totalIsExact']
    refined = service.search('', mode='keyword', within_session=response['sessionId'])
    assert refined['approximate'] and not refined['totalIsExact']


def test_keyword_and_browse_are_not_approximate(service):
    for query, mode in (('door', 'keyword'), ('', 'hybrid')):
        response = service.search(query, mode=mode, retrieval_policy=FAST)
        assert response['totalIsExact'] and not response['approximate']


def test_failed_complete_fallback_does_not_crash_policy(service, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError('fixture vector unavailable')

    monkeypatch.setattr(service, '_semantic', unavailable)
    response = service.search('door', mode='hybrid', retrieval_policy=FAST)
    assert response['warning'] == 'fixture vector unavailable'
    assert response['retrieval']['reason'] == 'semantic_unavailable'
