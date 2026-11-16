import threading

from sfx_model_kit.deferred_cache import DeferredCacheWrites
from sfx_model_kit.restart_cache import RestartCache


def test_put_does_not_wait_for_disk_and_close_joins(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = RestartCache._put
    def blocked(cache, binding, payload):
        entered.set()
        assert release.wait(5)
        original(cache, binding, payload)
    monkeypatch.setattr(RestartCache, '_put', blocked)
    writer = DeferredCacheWrites()
    cache = RestartCache(tmp_path / 'cache.sqlite3', write_queue=writer)
    try:
        cache.put('key', b'value')
        assert entered.wait(2)
        assert cache.get('key') == b'value'
        assert writer.pending <= 32
    finally:
        release.set()
        writer.close()
    assert cache.get('key') == b'value'
    assert not writer.alive
    assert not writer.submit(lambda: None, 1)


def test_queue_is_bounded_and_failure_does_not_kill_writer():
    entered, release = threading.Event(), threading.Event()
    writer = DeferredCacheWrites(max_items=2, max_bytes=10)
    def block():
        entered.set()
        release.wait(5)
    try:
        assert writer.submit(block, 1)
        assert entered.wait(2)
        assert writer.submit(lambda: None, 6)
        assert not writer.submit(lambda: None, 6)
        assert not writer.submit(lambda: None, 11)
    finally:
        release.set()
        writer.close()
    assert not writer.alive


def test_writer_recovers_after_optional_cache_error():
    writer = DeferredCacheWrites()
    done = threading.Event()
    def fail():
        raise OSError('unavailable disk')
    try:
        assert writer.submit(fail, 1)
        assert writer.submit(done.set, 1)
        assert done.wait(2)
    finally:
        writer.close()


def test_optional_writes_yield_to_foreground_and_close_cancels_wait():
    from sfx_model_kit.search_priority import SearchPriority
    priority = SearchPriority()
    writer = DeferredCacheWrites(priority=priority)
    written = threading.Event()
    with priority.foreground():
        assert writer.submit(written.set, 1)
        assert not written.wait(.1)
        writer.close(discard=True)
    assert not writer.alive
    assert not written.is_set()


def test_queued_write_keeps_original_path_and_binding(tmp_path, monkeypatch):
    callbacks = []
    class Queue:
        def submit(self, callback, size):
            callbacks.append(callback)
    original = tmp_path / 'original.sqlite3'
    cache = RestartCache(original, write_queue=Queue())
    binding = ['original']
    cache.put(binding, b'value')
    binding[0] = 'changed'
    cache.path = tmp_path / 'changed.sqlite3'
    callbacks[0]()
    assert RestartCache(original).get(['original']) == b'value'
    assert not cache.path.exists()
