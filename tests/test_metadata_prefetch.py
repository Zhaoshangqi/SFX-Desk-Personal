import threading

import pytest
from test_index_progress import fixture

from sfx_model_kit.metadata_prefetch import MetadataPrefetch, metadata_workers


def test_sixteen_worker_candidate_preserves_order_and_joins():
    barrier = threading.Barrier(16)
    threads = []

    def prepare(path, check_cancel):
        threads.append(threading.current_thread())
        if path < 16:
            barrier.wait(timeout=5)
        check_cancel()
        return path * 2

    with MetadataPrefetch(range(40), prepare, workers=16) as prepared:
        results = [(path, future.result()) for path, future in prepared]
    assert results == [(path, path * 2) for path in range(40)]
    assert not any(thread.is_alive() for thread in threads)


@pytest.mark.parametrize('workers', [0, 17, True, 2.5])
def test_metadata_candidate_rejects_unbounded_workers(workers):
    with pytest.raises(ValueError, match='Metadata workers'):
        MetadataPrefetch([], lambda path, checkpoint: path, workers=workers)


def test_prepares_four_files_concurrently_and_preserves_order():
    barrier = threading.Barrier(4)

    def prepare(path, check_cancel):
        if path < 4:
            barrier.wait(timeout=3)
        return path * 2

    with MetadataPrefetch(range(12), prepare) as prepared:
        results = [(path, future.result()) for path, future in prepared]
    assert results == [(path, path * 2) for path in range(12)]


def test_early_exit_submits_only_bounded_work_and_joins_workers():
    started = []
    workers = []

    def prepare(path, check_cancel):
        started.append(path)
        workers.append(threading.current_thread())
        return path

    with MetadataPrefetch(range(100), prepare) as prepared:
        path, future = next(iter(prepared))
        assert path == future.result() == 0
    assert len(started) <= 4
    assert not any(worker.is_alive() for worker in workers)


def test_failed_file_does_not_discard_following_results():
    def prepare(path, check_cancel):
        if path == 1:
            raise ValueError('bad metadata')
        return path

    results = []
    with MetadataPrefetch(range(6), prepare) as prepared:
        for path, future in prepared:
            if path == 1:
                with pytest.raises(ValueError, match='bad metadata'):
                    future.result()
            else:
                results.append(future.result())
    assert results == [0, 2, 3, 4, 5]


def test_empty_batch_does_not_prepare_anything():
    with MetadataPrefetch([], lambda path, check_cancel: pytest.fail('unexpected work')) as prepared:
        assert list(prepared) == []


@pytest.mark.parametrize('workers', [4, 16])
def test_close_interrupts_running_preparations(workers):
    barrier = threading.Barrier(workers)

    def prepare(path, check_cancel):
        barrier.wait(timeout=3)
        if path:
            while True:
                check_cancel()
                threading.Event().wait(.01)
        return path

    with MetadataPrefetch(range(workers * 2), prepare, workers=workers) as prepared:
        path, future = next(iter(prepared))
        assert future.result(timeout=3) == path == 0


def test_serial_path_runs_on_caller_without_read_ahead():
    started = []
    caller = threading.current_thread()

    def prepare(path, check_cancel):
        assert threading.current_thread() is caller
        started.append(path)
        return path

    with MetadataPrefetch(range(5), prepare, workers=1) as prepared:
        for path, future in prepared:
            assert started == list(range(path))
            assert future.result() == path
    assert started == list(range(5))


def test_storage_policy_uses_network_parallel_and_local_serial(tmp_path):
    assert metadata_workers([tmp_path / 'local.wav']) == 1
    assert metadata_workers([]) == 1
    assert metadata_workers([r'\\server\share\audio.wav']) == 4
    assert metadata_workers([tmp_path / 'local.wav', r'\\server\share\audio.wav']) == 4


@pytest.mark.parametrize('value,expected', [('8', 8), ('16', 16), ('0', 4), ('17', 4), ('bad', 4)])
def test_explicit_network_metadata_policy_is_bounded(tmp_path, monkeypatch, value, expected):
    monkeypatch.setenv('SFX_SCAN_METADATA_WORKERS', value)
    assert metadata_workers([r'\\server\share\audio.wav']) == expected
    assert metadata_workers([tmp_path / 'local.wav']) == 1


def test_scan_integration_reads_network_policy_concurrently(fixture, monkeypatch):
    from test_index_progress import run_scan
    from sfx_model_kit import desktop_indexer as indexer

    service, source, calls = fixture
    for position in range(3):
        (source / f'copy-{position}.wav').write_bytes((source / 'tagged.wav').read_bytes())
    barrier = threading.Barrier(4)
    reader = indexer.read_metadata

    def concurrent_reader(*args, **kwargs):
        barrier.wait(timeout=3)
        return reader(*args, **kwargs)

    monkeypatch.setattr(indexer, 'metadata_workers', lambda paths: 4)
    monkeypatch.setattr(indexer, 'read_metadata', concurrent_reader)
    result = run_scan(service, source)
    assert result['state'] == 'completed'
    assert result['progress']['metadata']['processed'] == 4
    assert result['progress']['vectors']['written'] == 4
