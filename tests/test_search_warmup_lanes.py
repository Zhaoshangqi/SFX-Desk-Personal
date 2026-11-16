import threading
import time

import pytest

from sfx_model_kit.request_context import checkpoint
from sfx_model_kit.search_priority import SearchPriority
from test_search_warmup import finished_status


@pytest.fixture
def make_lanes():
    from sfx_model_kit.search_warmup import SearchWarmupLanes
    instances = []

    def create(lanes, **kwargs):
        instance = SearchWarmupLanes(lanes, delay_seconds=0, **kwargs)
        instances.append(instance)
        return instance

    yield create
    for instance in instances:
        assert instance.close(3)


def test_slow_model_does_not_gate_catalog_or_extension_lane(make_lanes):
    entered, release, catalog, extension = (threading.Event() for _ in range(4))

    def slow():
        entered.set()
        assert release.wait(3)

    instance = make_lanes({'models': [('text', slow)], 'catalog': [('identity', catalog.set)],
                           'ann': [('candidates', extension.set)]})
    try:
        instance.start()
        instance.start()
        assert entered.wait(1) and catalog.wait(1) and extension.wait(1)
        deadline = time.monotonic() + 1
        while instance.status()['lanes']['catalog']['state'] != 'ready' and time.monotonic() < deadline:
            threading.Event().wait(.001)
        snapshot = instance.status()
        assert snapshot['alive'] and snapshot['state'] == 'running'
        assert snapshot['total'] == 3
        assert 'identity' in snapshot['completed']
        assert snapshot['lanes']['catalog']['state'] == 'ready'
        snapshot['lanes']['catalog']['completed'].clear()
        assert instance.status()['lanes']['catalog']['completed'] == ['identity']
    finally:
        release.set()
    assert finished_status(instance)['state'] == 'ready'


def test_failed_lane_does_not_gate_other_lanes(make_lanes):
    called = threading.Event()

    def fail():
        raise RuntimeError('model unavailable')

    instance = make_lanes({'models': [('text', fail)], 'catalog': [('catalog', called.set)]})
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot['state'] == 'partial' and called.is_set()
    assert snapshot['errors'][0]['lane'] == 'models'


@pytest.mark.parametrize('operation', ['cancel', 'close'])
def test_all_lanes_cancel_during_foreground_wait(make_lanes, operation):
    priority = SearchPriority()
    called = []
    instance = make_lanes({name: [(name, lambda: called.append(True))]
                           for name in ('catalog', 'models', 'ann')}, priority=priority)
    with priority.foreground():
        instance.start()
        getattr(instance, operation)()
        snapshot = finished_status(instance)
    assert not called
    assert snapshot['state'] == ('closed' if operation == 'close' else 'cancelled')
    instance.start()
    assert not instance.status()['alive']


def test_close_has_one_budget_and_cancels_every_lane_before_join(make_lanes):
    entered = [threading.Event(), threading.Event()]
    release = threading.Event()
    cancelled = threading.Event()
    cooperative_entered = threading.Event()

    def blocked(index):
        entered[index].set()
        assert release.wait(3)
        checkpoint()

    def cooperative():
        try:
            cooperative_entered.set()
            while not release.wait(.005):
                checkpoint()
        finally:
            cancelled.set()

    instance = make_lanes({'first': [('native', lambda: blocked(0))],
                           'second': [('native', lambda: blocked(1))],
                           'third': [('cooperative', cooperative)]})
    try:
        instance.start()
        assert all(event.wait(1) for event in entered)
        assert cooperative_entered.wait(1)
        started = time.monotonic()
        assert not instance.close(.1)
        assert time.monotonic() - started < .3
        assert cancelled.wait(1)
        assert instance.status()['state'] == 'closed'
    finally:
        release.set()
    assert instance.close(2)


def test_close_from_lane_does_not_join_itself(make_lanes):
    results = []
    instance = make_lanes({'catalog': [('close', lambda: results.append(instance.close()))]})
    instance.start()
    assert finished_status(instance)['state'] == 'closed'
    assert results == [False]


def test_lane_checkpoint_yields_without_holding_status_lock(make_lanes):
    entered, release, yielded = (threading.Event() for _ in range(3))
    priority = SearchPriority()

    def stage():
        entered.set()
        assert release.wait(3)
        instance.background_checkpoint()
        yielded.set()

    instance = make_lanes({'catalog': [('catalog', stage)]}, priority=priority)
    try:
        instance.start()
        assert entered.wait(1)
        with priority.foreground():
            release.set()
            assert not yielded.wait(.1)
            assert instance.status()['state'] == 'running'
            assert instance.close(1)
    finally:
        release.set()
    assert not yielded.is_set()


@pytest.mark.parametrize('operation', ['cancel', 'close'])
def test_prestart_terminal_state_prevents_all_lanes(make_lanes, operation):
    called = []
    instance = make_lanes({'catalog': [('catalog', lambda: called.append(True))]})
    getattr(instance, operation)()
    instance.start()
    assert not called and not instance.status()['alive']


def test_empty_lanes_and_invalid_timeout(make_lanes):
    instance = make_lanes({})
    with pytest.raises(ValueError):
        instance.close(float('nan'))
    assert instance.status()['state'] == 'idle'
    instance.start()
    assert instance.status()['state'] == 'ready'
    instance.cancel()
    assert instance.status()['state'] == 'ready'


def test_lane_start_failure_isolated_and_reported(make_lanes, monkeypatch):
    original = threading.Thread.start
    attempts = []
    called = threading.Event()

    def start(worker):
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError('unavailable worker')
        return original(worker)

    monkeypatch.setattr(threading.Thread, 'start', start)
    instance = make_lanes({'models': [('text', checkpoint)], 'catalog': [('catalog', called.set)]})
    instance.start()
    snapshot = finished_status(instance)
    assert snapshot['state'] == 'partial' and called.is_set()
    assert snapshot['errors'] == [{'lane': 'models', 'stage': None,
                                  'error': 'RuntimeError: unavailable worker'}]


def test_start_close_race_never_reopens_lanes(make_lanes):
    from concurrent.futures import ThreadPoolExecutor

    for attempt in range(20):
        barrier = threading.Barrier(2)
        instance = make_lanes({'catalog': [('catalog', checkpoint)], 'models': [('text', checkpoint)]})

        def start():
            barrier.wait(timeout=2)
            instance.start()

        def close():
            barrier.wait(timeout=2)
            return instance.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            starting, closing = pool.submit(start), pool.submit(close)
            starting.result(timeout=3)
            assert closing.result(timeout=3)
        assert instance.status()['state'] == 'closed'
        instance.start()
        assert not instance.status()['alive']
