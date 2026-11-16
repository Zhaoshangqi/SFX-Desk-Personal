import threading
import time

import numpy as np
import pytest

from test_desktop_service import service
from test_desktop_store import fixture_store
from test_text_embedding_restart import environment, instance


def test_default_search_preparation_has_no_artificial_delay(service, monkeypatch):
    from sfx_model_kit import search_warmup

    observed = []
    original = search_warmup.SearchWarmupLanes

    def create(lanes, *, delay_seconds, priority):
        observed.append(delay_seconds)
        return original(lanes, delay_seconds=60, priority=priority)

    monkeypatch.setattr(search_warmup, 'SearchWarmupLanes', create)
    service.start_search_warmup()
    try:
        assert observed == [0]
    finally:
        service.search_warmup.close(timeout_seconds=2)


def test_exact_startup_does_not_start_unused_ann_worker(service, monkeypatch):
    starts = []
    monkeypatch.setattr(service.ann_preview, 'start', lambda: starts.append(True))
    service.start_search_warmup(delay_seconds=60)
    try:
        assert starts == []
        service.search('door', retrieval_policy={'version': 1, 'mode': 'focused'})
        assert starts == []
    finally:
        service.search_warmup.close(timeout_seconds=2)


def test_translation_starts_even_while_text_model_is_loading(service, monkeypatch):
    entered, release, translated = threading.Event(), threading.Event(), threading.Event()

    def blocked():
        entered.set()
        release.wait(5)
        return service.runtime

    monkeypatch.setattr(service, "models", blocked)
    monkeypatch.setattr(service, "_warm_translation", translated.set)
    try:
        service.start_search_warmup(delay_seconds=0)
        assert entered.wait(2)
        assert translated.wait(.5), "Translation must not queue behind CLAP initialization"
    finally:
        release.set()
        service.search_warmup.close(timeout_seconds=5)


def test_service_warmup_uses_foreground_priority(service, monkeypatch):
    from sfx_model_kit import startup_catalog

    called = threading.Event()
    monkeypatch.setattr(startup_catalog, "seed", lambda owner: called.set())
    with service.search_priority.foreground():
        service.start_search_warmup(delay_seconds=0)
        assert not called.wait(.15)
        service.search_warmup.cancel()
    assert service.search_warmup.close(timeout_seconds=2)
    assert not called.is_set()


def test_catalog_warmup_yields_between_expensive_components(service):
    class Warmup:
        def __init__(self):
            self.checks = 0

        def background_checkpoint(self):
            self.checks += 1

    warmup = Warmup()
    service.search_warmup = warmup
    try:
        service._warm_search_catalog()
        assert warmup.checks >= 4
    finally:
        service.search_warmup = None


def test_catalog_lane_never_loads_models_or_scores_vectors(service, monkeypatch):
    monkeypatch.setattr(service, 'models', lambda: pytest.fail('catalog must not load models'))
    monkeypatch.setattr(service.vector_cache, '_scoped_scores',
                        lambda *args: pytest.fail('zero-limit warmup must not score vectors'))
    original = service.vector_cache.search
    calls = []

    def search(connection, embedding, allowed, limit):
        assert limit == 0
        assert embedding.dtype == np.float32 and embedding.shape == (512,)
        assert np.isfinite(embedding).all()
        assert np.linalg.norm(embedding) == 1
        calls.append(True)
        return original(connection, embedding, allowed, limit)

    monkeypatch.setattr(service.vector_cache, 'search', search)
    service._warm_search_catalog()
    assert calls and service.vector_cache.matrices
    assert service.identity_cache.retained_rows > 0
    assert service.semantic_text_index.statistics['projectedRows'] > 0


@pytest.mark.parametrize('slow_stage', ['models', 'translation'])
def test_catalog_finishes_while_model_lane_is_blocked(service, monkeypatch, slow_stage):
    entered, release = threading.Event(), threading.Event()
    original = service.models

    def blocked():
        entered.set()
        assert release.wait(5)
        return original() if slow_stage == 'models' else None

    monkeypatch.setattr(service, 'models' if slow_stage == 'models' else '_warm_translation', blocked)
    if slow_stage == 'models':
        monkeypatch.setattr(service, '_warm_translation', lambda: None)
    try:
        service.start_search_warmup(delay_seconds=0)
        assert entered.wait(2)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if service.search_warmup.status().get('lanes', {}).get('catalog', {}).get('state') == 'ready':
                break
            time.sleep(.005)
        snapshot = service.search_warmup.status()
        assert 'catalog' in snapshot['completed'], snapshot
        assert snapshot['lanes']['catalog']['state'] == 'ready'
        assert service.identity_cache.retained_rows > 0
    finally:
        release.set()
        assert service.search_warmup.close(3)


def test_model_free_catalog_warmup_without_vectors_creates_no_search_products(service, monkeypatch):
    from sfx_model_kit.desktop_store import connect
    from test_search_warmup import finished_status

    with connect(service.database) as connection:
        connection.execute('DELETE FROM vector_rows')
        before = connection.execute('SELECT count(*) FROM user_search_history').fetchone()[0]
    nodes = service.list_search_nodes()
    sessions = list(service.search_sessions.snapshots)
    history = service.history.status(receipt_ids=[])

    def forbidden(*args, **kwargs):
        pytest.fail('model-free warmup cannot run models, translation or user search')

    for name in ('models', '_warm_translation', 'search'):
        monkeypatch.setattr(service, name, forbidden)
    service.start_search_warmup(delay_seconds=0)
    snapshot = finished_status(service.search_warmup)
    assert snapshot['state'] == 'ready'
    assert list(snapshot['lanes']) == ['catalog']
    assert snapshot['completed'] == ['startup_catalog', 'catalog']
    assert service.semantic_text_index.statistics['projectedRows'] > 0
    assert service.identity_cache.retained_rows > 0
    assert service.list_search_nodes() == nodes
    assert list(service.search_sessions.snapshots) == sessions
    assert service.history.status(receipt_ids=[]) == history
    with connect(service.database) as connection:
        assert connection.execute('SELECT count(*) FROM user_search_history').fetchone()[0] == before


def test_model_lane_verifies_then_prepares_before_warm_query(service, monkeypatch):
    from test_search_warmup import finished_status

    events = []

    class Runtime:
        def prepare_text(self):
            assert not service._model_lock._is_owned()
            events.append('prepare')

        def embed_text(self, text):
            assert text == 'sound effect'
            events.append('embed')

    def models():
        with service._model_lock:
            events.append('verified-models')
            return Runtime()

    monkeypatch.setattr(service, 'models', models)
    monkeypatch.setattr(service, '_warm_translation', lambda: None)
    service.start_search_warmup(delay_seconds=0)
    assert finished_status(service.search_warmup)['state'] == 'ready'
    assert events == ['verified-models', 'prepare', 'embed']


def test_cached_warm_query_still_prepares_real_runtime(service, environment, monkeypatch):
    from test_search_warmup import finished_status

    instance(environment).embed_text('sound effect')
    current = instance(environment)
    assert current._text_session is current._tokenizer is None
    service.runtime = current
    monkeypatch.setattr(service, '_warm_translation', lambda: None)
    service.start_search_warmup(delay_seconds=0)
    assert finished_status(service.search_warmup)['state'] == 'ready'
    assert current._text_session is not None and current._tokenizer is not None
    assert current._text_session.calls == []
    assert len(environment.sessions) == len(environment.tokenizers) == 2
    current.embed_text('previously unseen query')
    assert len(environment.sessions) == len(environment.tokenizers) == 2
    assert len(current._text_session.calls) == 1
