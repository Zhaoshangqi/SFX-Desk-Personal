import threading

from test_index_progress import fixture, run_scan
from sfx_model_kit import desktop_indexer as indexer
from sfx_model_kit.desktop_store import connect
from sfx_model_kit.index_progress import read_progress


def populate(source, count):
    for position in range(count - 1):
        (source / f'copy-{position}.wav').write_bytes((source / 'tagged.wav').read_bytes())


def test_unmeasured_pipeline_is_not_enabled_by_default(fixture, monkeypatch):
    service, source, calls = fixture
    monkeypatch.delenv('SFX_SCAN_PIPELINE', raising=False)

    def rejected(*args, **kwargs):
        raise AssertionError('Experimental pipeline must be opt-in')

    monkeypatch.setattr(indexer.IndexManager, '_stream', rejected)
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    assert result['progress']['vectors']['written'] == 1


def test_vectors_start_before_all_metadata_and_only_scan_thread_writes(fixture, monkeypatch):
    service, source, calls = fixture
    populate(source, 70)
    preparing_second = threading.Event()
    indexing_first = threading.Event()
    metadata_reads = []
    writer_threads = []
    reader = indexer.read_metadata
    embed = indexer.ClapRuntime.embed_audio
    persist = indexer.persist_file

    def read(path, **kwargs):
        metadata_reads.append(path)
        if len(metadata_reads) == 33:
            preparing_second.set()
            assert indexing_first.wait(3)
        return reader(path, **kwargs)

    def audio(runtime, path):
        if not indexing_first.is_set():
            assert preparing_second.wait(3)
            assert len(metadata_reads) < 70
            indexing_first.set()
        return embed(runtime, path)

    def write(connection, *args):
        writer_threads.append(threading.current_thread())
        return persist(connection, *args)

    monkeypatch.setenv('SFX_SCAN_PIPELINE', '1')
    monkeypatch.setattr(indexer, 'read_metadata', read)
    monkeypatch.setattr(indexer.ClapRuntime, 'embed_audio', audio)
    monkeypatch.setattr(indexer, 'persist_file', write)
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    assert result['progress']['vectors']['written'] == 70
    assert result['progress']['metadata']['processed'] == 70
    assert all(thread is service.jobs.thread for thread in writer_threads)
    assert read_progress(service.data_root, result['id'])['vectors']['processed'] == 70
    assert not any(thread.name == 'sfx-scan-prepare' for thread in threading.enumerate())


def test_pause_after_first_vector_preserves_commits_and_resume_reuses(fixture, monkeypatch):
    service, source, calls = fixture
    populate(source, 70)
    embed = indexer.ClapRuntime.embed_audio

    def pause(runtime, path):
        vector = embed(runtime, path)
        service.jobs.stop.set()
        return vector

    monkeypatch.setenv('SFX_SCAN_PIPELINE', '1')
    monkeypatch.setattr(indexer.ClapRuntime, 'embed_audio', pause)
    result = run_scan(service, source)
    assert result['state'] == 'paused'
    with connect(service.database) as connection:
        metadata_count = connection.execute('SELECT count(*) FROM audio_files').fetchone()[0]
        assert metadata_count == 32
    monkeypatch.setattr(indexer.ClapRuntime, 'embed_audio', embed)
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    assert result['progress']['metadata']['reused'] == metadata_count
    assert result['progress']['vectors']['processed'] == 70
    assert calls['audio'] == 71


def test_unchanged_rescan_accumulates_reuse_once_per_file(fixture, monkeypatch):
    service, source, calls = fixture
    populate(source, 70)
    monkeypatch.setenv('SFX_SCAN_PIPELINE', '1')
    assert run_scan(service, source)['state'] == 'completed'
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    for stage in ('metadata', 'vectors', 'ucs'):
        assert result['progress'][stage]['reused'] == 70
        assert result['progress'][stage]['processed'] == 70
        assert result['progress'][stage]['total'] == 70
    assert calls['audio'] == calls['ucs'] == 70


def test_partial_discovery_preserves_unseen_assets_and_full_reuse_counts(fixture, monkeypatch):
    service, source, calls = fixture
    populate(source, 70)
    monkeypatch.setenv('SFX_SCAN_PIPELINE', '1')
    assert run_scan(service, source)['state'] == 'completed'
    names = [path.name for path in source.iterdir()]

    def partial(root, followlinks, onerror):
        yield str(root), [], names[:32]
        onerror(PermissionError(13, 'unreadable directory', str(source / 'offline-child')))

    monkeypatch.setattr(indexer.os, 'walk', partial)
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    assert result['progress']['discoveryPartial']
    assert result['progress']['metadata']['processed'] == 32
    assert result['progress']['vectors']['total'] == 70
    assert result['progress']['vectors']['reused'] == 70
    with connect(service.database) as connection:
        assert connection.execute('SELECT count(*) FROM audio_files WHERE available=1').fetchone()[0] == 70


def test_rescan_validates_each_generation_once(fixture, monkeypatch):
    service, source, calls = fixture
    populate(source, 70)
    monkeypatch.setenv('SFX_SCAN_PIPELINE', '1')
    assert run_scan(service, source)['state'] == 'completed'
    validated = []
    validate = indexer.validate_matrix

    def inspect(path, row_count):
        validated.append(path)
        return validate(path, row_count)

    monkeypatch.setattr(indexer, 'validate_matrix', inspect)
    assert run_scan(service, source)['state'] == 'completed'
    assert validated
    assert len(validated) == len(set(validated))
