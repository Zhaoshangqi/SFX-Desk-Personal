from sfx_model_kit.restart_cache import RestartCache


def test_restart_cache_reopens_and_rejects_wrong_binding(tmp_path):
    path = tmp_path / 'cache.sqlite3'
    cache = RestartCache(path, max_bytes=100)
    cache.put({'revision': 'one'}, b'value')
    assert RestartCache(path, max_bytes=100).get({'revision': 'one'}) == b'value'
    assert cache.get({'revision': 'two'}) is None


def test_restart_cache_bounds_and_detects_corruption(tmp_path):
    import sqlite3
    cache = RestartCache(tmp_path / 'cache.sqlite3', max_bytes=10)
    cache.put('one', b'123456')
    cache.put('two', b'abcdef')
    assert cache.get('one') is None
    assert cache.get('two') == b'abcdef'
    with sqlite3.connect(cache.path) as connection:
        connection.execute("UPDATE entries SET payload=x'616263'")
    assert cache.get('two') is None


def test_disposable_cache_does_not_force_durable_disk_flush(tmp_path, monkeypatch):
    import sqlite3
    statements = []
    connect = sqlite3.connect
    def observed(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection
    monkeypatch.setattr(sqlite3, 'connect', observed)
    cache = RestartCache(tmp_path / 'cache.sqlite3')
    cache.put('key', b'value')
    assert any(statement.upper() == 'PRAGMA SYNCHRONOUS=OFF' for statement in statements)
    assert cache.get('key') == b'value'
