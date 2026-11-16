from pathlib import Path
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest

from sfx_model_kit import runtime as runtime_module
from sfx_model_kit.paths import ModelPaths
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
from test_text_embedding_cache import CountingTextSession, CountingTokenizer, uncached_embedding


@pytest.fixture
def environment(tmp_path, monkeypatch):
    paths = ModelPaths.from_root(tmp_path / 'models')
    for path in (paths.text_encoder, paths.text_tokenizer):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'fixture-model-v1')
    monkeypatch.setattr(runtime_module.ModelPaths, 'validate', lambda self: None)
    monkeypatch.setattr(runtime_module.ort, 'get_available_providers', lambda: ['CPUExecutionProvider'])
    sessions, tokenizers = [], []

    def make_session(*args, **kwargs):
        session = CountingTextSession()
        sessions.append(session)
        return session

    def make_tokenizer(*args):
        tokenizer = CountingTokenizer()
        tokenizer.enable_padding = lambda **kwargs: None
        tokenizer.enable_truncation = lambda **kwargs: None
        tokenizers.append(tokenizer)
        return tokenizer

    monkeypatch.setattr(runtime_module.ort, 'InferenceSession', make_session)
    monkeypatch.setattr(runtime_module, 'Tokenizer', SimpleNamespace(from_file=make_tokenizer))
    return SimpleNamespace(paths=paths, cache=tmp_path / 'cache' / 'text.sqlite3', sessions=sessions, tokenizers=tokenizers)


def instance(environment, **kwargs):
    kwargs.setdefault('text_cache_path', environment.cache)
    return runtime_module.ClapRuntime(environment.paths.root, providers=['CPUExecutionProvider'],
                                      intra_op_threads=kwargs.pop('intra_op_threads', 1), **kwargs)


def test_second_instance_disk_hit_skips_lazy_tokenizer_and_onnx(environment):
    first = instance(environment)
    assert environment.sessions == environment.tokenizers == []
    expected = first.embed_text(['wind', 'door', 'wind'])
    second = instance(environment)
    actual = second.embed_text(['wind', 'door', 'wind'])
    np.testing.assert_array_equal(actual, expected)
    assert second._text_session is second._tokenizer is None
    assert len(environment.sessions) == len(environment.tokenizers) == 1
    actual[:] = 0
    np.testing.assert_array_equal(second.embed_text(['wind', 'door', 'wind']), expected)


def test_disk_hit_does_not_wait_for_text_initialization_lock(environment):
    from concurrent.futures import ThreadPoolExecutor

    expected = instance(environment).embed_text('door')
    current = instance(environment)
    with ThreadPoolExecutor(max_workers=1) as pool:
        current._text_lock.acquire()
        try:
            future = pool.submit(current.embed_text, 'door')
            actual = future.result(timeout=1)
        finally:
            current._text_lock.release()
    np.testing.assert_array_equal(actual, expected)
    assert current._text_session is current._tokenizer is None


def test_uncontended_memory_hit_does_not_add_a_disk_lookup(environment, monkeypatch):
    current = instance(environment)
    expected = current.embed_text('door')

    def unexpected(*args):
        raise AssertionError('memory hit read the disk cache')

    monkeypatch.setattr(current._text_restart, 'get', unexpected)
    np.testing.assert_array_equal(current.embed_text('door'), expected)


def test_occupied_lock_cache_hit_honors_cancellation(environment):
    instance(environment).embed_text('door')
    current = instance(environment)
    context = RequestContext()
    context.cancel()
    current._text_lock.acquire()
    try:
        with request_context(context), pytest.raises(RequestCancelled):
            current.embed_text('door')
    finally:
        current._text_lock.release()
    assert current._text_session is None


def test_default_and_zero_capacity_do_not_create_disk_cache(environment):
    first = instance(environment, text_cache_path=None)
    first.embed_text('door')
    second = instance(environment, text_cache_capacity=0)
    second.embed_text('door')
    second.embed_text('door')
    assert not environment.cache.exists()
    assert len(environment.sessions[-1].calls) == 2


def test_order_and_batch_shape_remain_exact(environment):
    first = instance(environment)
    first.embed_text('door')
    second = instance(environment)
    for texts in (['door', 'wind'], ['wind', 'door'], ['door', 'door']):
        np.testing.assert_array_equal(second.embed_text(texts), uncached_embedding(texts))
    assert len(environment.sessions[-1].calls) == 3


@pytest.mark.parametrize('target', ['text_encoder', 'text_tokenizer'])
def test_file_drift_latches_disk_off_even_after_restore(environment, target):
    first = instance(environment)
    expected = first.embed_text('door')
    second = instance(environment)
    path = getattr(environment.paths, target)
    original = path.read_bytes()
    path.write_bytes(original + b'-changed')
    second.embed_text('wind')
    path.write_bytes(original)
    assert second._text_restart.disabled
    np.testing.assert_array_equal(first.embed_text('door'), expected)
    assert first._text_restart.disabled
    assert len(first._text_session.calls) == 1


def test_drift_during_get_discards_hit_and_disables_disk(environment, monkeypatch):
    instance(environment).embed_text('door')
    second = instance(environment)
    original = second._text_restart._cache.get

    def changing_get(binding):
        payload = original(binding)
        environment.paths.text_encoder.write_bytes(b'changed-on-get')
        return payload

    monkeypatch.setattr(second._text_restart._cache, 'get', changing_get)
    second.embed_text('door')
    assert second._text_restart.disabled
    assert second._text_session is not None


def test_drift_during_inference_never_saves_under_new_binding(environment, monkeypatch):
    first = instance(environment)
    session = first.text_session
    original = session.run

    def changing_run(*args, **kwargs):
        output = original(*args, **kwargs)
        environment.paths.text_encoder.write_bytes(b'new-model-during-old-session')
        return output

    monkeypatch.setattr(session, 'run', changing_run)
    first.embed_text('door')
    assert first._text_restart.disabled
    assert not environment.cache.exists()
    first.embed_text('wind')
    assert not environment.cache.exists()
    second = instance(environment)
    second.embed_text('door')
    assert second._text_session is not None


@pytest.mark.parametrize('policy', ['threads', 'ort', 'tokenizers', 'length', 'pad', 'dimension', 'providers'])
def test_changed_runtime_policy_cannot_reuse_disk(environment, monkeypatch, policy):
    instance(environment).embed_text('door')
    options = {}
    if policy == 'threads':
        options['intra_op_threads'] = 2
    elif policy == 'ort':
        monkeypatch.setattr(runtime_module.ort, '__version__', 'different')
    elif policy == 'tokenizers':
        monkeypatch.setattr(runtime_module.tokenizers, '__version__', 'different')
    elif policy == 'length':
        monkeypatch.setattr(runtime_module, 'TEXT_SEQUENCE_LENGTH', 78)
    elif policy == 'pad':
        monkeypatch.setattr(runtime_module, 'TEXT_PAD_ID', 2)
    elif policy == 'dimension':
        monkeypatch.setattr(runtime_module, 'EMBEDDING_DIMENSION', 513)
    second = instance(environment, **options)
    if policy == 'providers':
        second.text_providers.append('different-provider')
    second.embed_text('door')
    assert second._text_session is not None


@pytest.mark.parametrize('kind', ['truncated', 'nan', 'zero', 'nonunit', 'wrong_shape', 'float64'])
def test_invalid_disk_payload_falls_through(environment, monkeypatch, kind):
    first = instance(environment)
    first.embed_text('door')
    second = instance(environment)
    store = second._text_restart
    from sfx_model_kit.text_embedding_restart import PAYLOAD_HEADER
    matrix = np.zeros((1, 512), dtype=np.float32)
    matrix[0, 0] = 1
    if kind == 'nan':
        matrix[0, 0] = np.nan
    elif kind == 'zero':
        matrix[0, 0] = 0
    elif kind == 'nonunit':
        matrix[0, 0] = 1.1
    elif kind == 'wrong_shape':
        matrix = np.ones((2, 512), dtype=np.float32)
    elif kind == 'float64':
        matrix = matrix.astype(np.float64)
    payload = PAYLOAD_HEADER + matrix.tobytes()
    if kind == 'truncated':
        payload = payload[:-1]
    monkeypatch.setattr(store._cache, 'get', lambda binding: payload)
    np.testing.assert_array_equal(second.embed_text('door'), uncached_embedding(['door']))
    assert second._text_session is not None


@pytest.mark.parametrize('operation', ['get', 'put'])
@pytest.mark.parametrize('error_type', [OSError, sqlite3.OperationalError])
def test_disk_failures_are_nonfatal(environment, monkeypatch, operation, error_type):
    current = instance(environment)

    def fail(*args):
        raise error_type('disk unavailable')

    monkeypatch.setattr(current._text_restart._cache, operation, fail)
    np.testing.assert_array_equal(current.embed_text('door'), uncached_embedding(['door']))
    current.embed_text('door')
    assert len(current._text_session.calls) == 1


def test_oversized_keys_and_invalid_inference_are_not_persisted(environment, monkeypatch):
    current = instance(environment)
    current.embed_text('x' * 4097)
    assert not environment.cache.exists()
    monkeypatch.setattr(current.text_session, 'run', lambda *args: [np.zeros((1, 512), dtype=np.float32)])
    current.embed_text('zero')
    assert not environment.cache.exists()


@pytest.mark.skipif(__import__('os').name != 'nt', reason='Windows path handling')
@pytest.mark.parametrize('path', ['C:/selected-text-cache.sqlite3', r'\\?\C:\selected-text-cache.sqlite3'])
def test_system_drive_cache_can_be_selected_without_creating_it(environment, path):
    current = instance(environment, text_cache_path=Path(path))
    assert current._text_restart._cache.path == Path(path).resolve()


def test_cache_payload_and_entry_bounds(environment):
    current = instance(environment)
    assert current._text_restart._cache.max_bytes == 4 * 1024 * 1024
    assert current._text_restart._cache.max_entries == 128
    for index in range(130):
        current.embed_text(str(index))
    with sqlite3.connect(environment.cache) as connection:
        count, total = connection.execute('SELECT count(*),sum(length(payload)) FROM entries').fetchone()
    assert count <= 128 and total <= 4 * 1024 * 1024


@pytest.mark.parametrize('stage', ['before', 'get', 'inference'])
def test_cancellation_propagates_without_retaining_result(environment, monkeypatch, stage):
    current = instance(environment)
    context = RequestContext()
    if stage == 'before':
        context.cancel()
    elif stage == 'get':
        monkeypatch.setattr(current._text_restart._cache, 'get', lambda binding: context.cancel())
    else:
        original = current.text_session.run

        def cancelling_run(*args, **kwargs):
            result = original(*args, **kwargs)
            context.cancel()
            return result

        monkeypatch.setattr(current.text_session, 'run', cancelling_run)
    with request_context(context), pytest.raises(RequestCancelled):
        current.embed_text('door')
    assert not environment.cache.exists()
    assert not current._text_cache


def test_constructor_cancellation_is_not_treated_as_io_failure(environment, monkeypatch):
    def cancel(self):
        raise InterruptedError('cancelled constructor')

    monkeypatch.setattr(runtime_module.ClapRuntime, '_text_checkpoint', cancel)
    with pytest.raises(InterruptedError, match='cancelled constructor'):
        instance(environment)


def test_constructor_stat_failure_latches_disk_off(environment, monkeypatch):
    from sfx_model_kit import text_embedding_restart
    original = text_embedding_restart.file_identity

    def denied(path):
        raise PermissionError('model stat denied')

    monkeypatch.setattr(text_embedding_restart, 'file_identity', denied)
    current = instance(environment)
    monkeypatch.setattr(text_embedding_restart, 'file_identity', original)
    current.embed_text('door')
    assert current._text_restart.disabled
    assert not environment.cache.exists()


def test_policy_drift_is_permanent_even_when_restored(environment, monkeypatch):
    current = instance(environment)
    original = runtime_module.ort.__version__
    monkeypatch.setattr(runtime_module.ort, '__version__', 'drift')
    current.embed_text('door')
    monkeypatch.setattr(runtime_module.ort, '__version__', original)
    current.embed_text('wind')
    assert current._text_restart.disabled
    assert not environment.cache.exists()


def test_corrupt_sqlite_cache_is_nonfatal(environment):
    environment.cache.parent.mkdir()
    environment.cache.write_bytes(b'not a sqlite database')
    current = instance(environment)
    np.testing.assert_array_equal(current.embed_text('door'), uncached_embedding(['door']))
    assert environment.cache.read_bytes() == b'not a sqlite database'


def test_payload_byte_budget_enforced_across_large_batches(environment):
    current = instance(environment)
    for index in range(17):
        current.embed_text([f'batch-{index}'] * 128)
    with sqlite3.connect(environment.cache) as connection:
        count, total = connection.execute('SELECT count(*),sum(length(payload)) FROM entries').fetchone()
    assert count < 17 and total <= 4 * 1024 * 1024


def test_129_row_request_bypasses_disk_but_preserves_memory_cache(environment):
    current = instance(environment, text_cache_capacity=256)
    texts = ['door'] * 129
    expected = current.embed_text(texts)
    np.testing.assert_array_equal(current.embed_text(texts), expected)
    assert len(current._text_session.calls) == 1
    assert not environment.cache.exists()


def test_cancellation_during_disk_put_does_not_fill_memory(environment, monkeypatch):
    current = instance(environment)
    context = RequestContext()
    monkeypatch.setattr(current._text_restart._cache, 'put', lambda *args: context.cancel())
    with request_context(context), pytest.raises(RequestCancelled):
        current.embed_text('door')
    assert not current._text_cache


def test_waiting_for_text_lock_is_cancellable(environment):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    current = instance(environment)
    current._text_lock.acquire()
    started = Event()
    context = RequestContext()

    def request():
        with request_context(context):
            started.set()
            return current.embed_text('door')

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(request)
            assert started.wait(2)
            context.cancel()
            with pytest.raises(RequestCancelled):
                future.result(timeout=2)
    finally:
        current._text_lock.release()
    assert not environment.cache.exists()


@pytest.mark.parametrize('stage', ['inference', 'memory', 'disk', 'bypass'])
def test_background_yield_never_runs_under_text_lock(environment, stage):
    current = instance(environment)
    if stage in ('memory', 'disk'):
        current.embed_text('door')
    if stage == 'disk':
        current = instance(environment)
    calls = []

    def background_yield():
        acquired = current._text_lock.acquire(blocking=False)
        assert acquired, 'background yield called while holding text lock'
        current._text_lock.release()
        calls.append(True)

    current.background_checkpoint = background_yield
    text = 'x' * 4097 if stage == 'bypass' else 'door'
    np.testing.assert_array_equal(current.embed_text(text), uncached_embedding([text]))
    assert calls
    if stage == 'disk':
        assert current._text_session is current._tokenizer is None


def test_background_yield_allows_foreground_text_request(environment):
    from concurrent.futures import ThreadPoolExecutor
    from threading import current_thread

    current = instance(environment)
    owner = current_thread()
    foreground = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        def background_yield():
            if current_thread() is owner:
                future = pool.submit(current.embed_text, 'foreground')
                foreground.append(future)
                future.result(timeout=2)

        current.background_checkpoint = background_yield
        actual = current.embed_text('background')
    assert foreground
    np.testing.assert_array_equal(actual, uncached_embedding(['background']))
    for future in foreground:
        np.testing.assert_array_equal(future.result(), uncached_embedding(['foreground']))


def test_prepare_text_initializes_after_disk_hit_without_running_inference(environment):
    instance(environment).embed_text('sound effect')
    current = instance(environment)
    current.embed_text('sound effect')
    assert current._tokenizer is current._text_session is None
    current.prepare_text()
    assert current._tokenizer is not None and current._text_session is not None
    assert current._text_session.calls == []
    current.prepare_text()
    assert len(environment.sessions) == len(environment.tokenizers) == 2
    current.embed_text('a brand new query')
    assert len(environment.sessions) == len(environment.tokenizers) == 2
    assert len(current._text_session.calls) == 1


@pytest.mark.parametrize('stage', ['before', 'tokenizer', 'session'])
def test_prepare_text_checks_cancellation_around_native_initialization(environment, monkeypatch, stage):
    current = instance(environment)
    context = RequestContext()
    if stage == 'before':
        context.cancel()
    elif stage == 'tokenizer':
        original = runtime_module.Tokenizer.from_file

        def tokenizer(*args, **kwargs):
            result = original(*args, **kwargs)
            context.cancel()
            return result

        monkeypatch.setattr(runtime_module.Tokenizer, 'from_file', tokenizer)
    else:
        original = runtime_module.ort.InferenceSession

        def session(*args, **kwargs):
            result = original(*args, **kwargs)
            context.cancel()
            return result

        monkeypatch.setattr(runtime_module.ort, 'InferenceSession', session)
    with request_context(context), pytest.raises(RequestCancelled):
        current.prepare_text()
    assert not current._text_lock.locked()
    if stage != 'session':
        assert current._text_session is None
    assert not environment.cache.exists()


def test_prepare_text_yields_only_outside_text_lock(environment):
    current = instance(environment)
    calls = []

    def background_yield():
        assert not current._text_lock.locked()
        calls.append(True)

    current.background_checkpoint = background_yield
    current.prepare_text()
    assert calls
