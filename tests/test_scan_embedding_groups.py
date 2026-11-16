from pathlib import Path
from types import SimpleNamespace
import threading

import numpy as np
import pytest

from sfx_model_kit.scan_embedding_groups import ScanEmbeddingGroups
from sfx_model_kit import scan_embedding_groups as group_module


def setup_group(tmp_path, monkeypatch, durations=(1, 1, 1, 1, 1)):
    rows = []
    for position, duration in enumerate(durations):
        path = tmp_path / f'{position}.wav'
        path.write_bytes(b'audio')
        stat = path.stat()
        rows.append(dict(path=str(path), duration_ms=duration * 1000, size_bytes=stat.st_size, modified_ns=stat.st_mtime_ns))
    calls = []
    class Prefetch:
        def take(self, path):
            calls.append(('decode', Path(path).stem))
            return np.full(4, int(Path(path).stem), dtype=np.float32), 48000
        def discard(self, path):
            calls.append(('discard', Path(path).stem))
    def infer(windows, workers):
        windows = list(windows)
        calls.append(('infer', len(windows)))
        return np.asarray([[float(window[2][0]) + 1, 1] for window in windows], dtype=np.float32), []
    runtime = SimpleNamespace(_audio_prefetch=Prefetch(), _embed_parallel_windows=infer,
                              embed_audio=lambda path: np.array([[9., 1.]], dtype=np.float32),
                              embed_waveform=lambda waveform, rate: np.array([[8., 1.]], dtype=np.float32))
    monkeypatch.setattr('sfx_model_kit.scan_embedding_groups.iter_model_windows', lambda wave, rate: iter([(0, 1, wave)]))
    return ScanEmbeddingGroups(runtime, rows, lambda: None), rows, calls


def test_bounded_ordered_group_and_tail(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    first = group.get(rows[0])
    assert len([call for call in calls if call[0] == 'decode']) == 4
    assert calls[-1] == ('infer', 4)
    assert first.shape == (1, 2)
    for row in rows[1:]:
        group.get(row)
    assert [call[1] for call in calls if call[0] == 'infer'] == [4, 1]
    assert not group.cache


def test_high_gpu_profile_groups_sixteen_short_files(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch, (1,) * 19)
    group.runtime.audio_window_workers = 16
    for row in rows:
        group.get(row)
        assert len(group.cache) <= 15
    assert [call[1] for call in calls if call[0] == 'infer'] == [16, 3]
    assert not group.cache


def test_short_gpu_profile_does_not_change_long_file_path(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch, (35,))
    group.runtime.audio_window_workers = 4
    group.runtime.scan_group_workers = 16
    np.testing.assert_array_equal(group.get(rows[0]), [[9., 1.]])
    assert not calls


@pytest.mark.parametrize('network', (False, True))
def test_changed_cached_file_is_never_returned(tmp_path, monkeypatch, network):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: network)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')
    group.get(rows[0])
    Path(rows[1]['path']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='changed'):
        group.get(rows[1])


def test_network_source_checks_overlap_and_join(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch, (1,) * 4)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: True)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')
    barrier = threading.Barrier(4)
    observed = []
    counts = {}
    lock = threading.Lock()
    original = group.validate

    def validate(row):
        with lock:
            counts[row['path']] = counts.get(row['path'], 0) + 1
            first = counts[row['path']] == 1
            observed.append(threading.current_thread().name)
        if first:
            barrier.wait(timeout=3)
        return original(row)

    group.validate = validate
    for row in rows:
        assert group.get(row).shape == (1, 2)
    assert all(count == 3 for count in counts.values())
    assert len({name for name in observed if name.startswith('sfx-group-stat')}) == 4
    assert not any(thread.name.startswith('sfx-group-stat') for thread in threading.enumerate())


def test_parallel_source_check_failure_keeps_later_windows(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch, (1,) * 4)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: True)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')
    Path(rows[1]['path']).write_bytes(b'changed')
    group.get(rows[0])
    with pytest.raises(ValueError, match='changed'):
        group.get(rows[1])
    group.get(rows[2])
    group.get(rows[3])
    assert [call for call in calls if call[0] == 'infer'] == [('infer', 3)]
    assert not any(thread.name.startswith('sfx-group-stat') for thread in threading.enumerate())


def test_parallel_fatal_check_joins_workers(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: True)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')

    def validate(row):
        raise MemoryError('stop')

    group.validate = validate
    with pytest.raises(MemoryError, match='stop'):
        group.get(rows[0])
    assert not any(thread.name.startswith('sfx-group-stat') for thread in threading.enumerate())


def test_long_file_breaks_group_without_consuming_prefetch(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch, (1, 20, 1))
    group.get(rows[0])
    assert calls == [('decode', '0'), ('infer', 1)]
    np.testing.assert_array_equal(group.get(rows[1]), [[9., 1.]])


@pytest.mark.parametrize('workers', [4, 16])
@pytest.mark.parametrize('network', (False, True))
def test_bad_decode_is_local_and_later_files_survive(tmp_path, monkeypatch, workers, network):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: network)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')
    group.runtime.scan_group_workers = workers
    original = group.runtime._audio_prefetch.take
    def take(path):
        if Path(path).stem == '1':
            raise ValueError('bad file')
        return original(path)
    group.runtime._audio_prefetch.take = take
    group.get(rows[0])
    with pytest.raises(ValueError, match='bad file'):
        group.get(rows[1])
    assert group.get(rows[2]).shape == (1, 2)


def test_cancellation_is_not_cached_as_file_failure(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    def cancel():
        raise KeyboardInterrupt()
    group.checkpoint = cancel
    with pytest.raises(KeyboardInterrupt):
        group.get(rows[0])
    assert not calls and not group.cache


@pytest.mark.parametrize('workers', [4, 16])
@pytest.mark.parametrize('network', (False, True))
def test_inference_failure_falls_back_per_file(tmp_path, monkeypatch, workers, network):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: network)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')
    group.runtime.scan_group_workers = workers
    original = group.runtime._embed_parallel_windows
    def infer(windows, workers):
        windows = list(windows)
        if len(windows) > 1 or windows[0][2][0] == 1:
            raise ValueError('bad window')
        return original(iter(windows), workers)
    group.runtime._embed_parallel_windows = infer
    group.get(rows[0])
    with pytest.raises(ValueError, match='bad window'):
        group.get(rows[1])
    assert group.get(rows[2]).shape == (1, 2)


@pytest.mark.parametrize('network', (False, True))
def test_metadata_short_actual_long_uses_full_waveform(tmp_path, monkeypatch, network):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    monkeypatch.setattr(group_module, 'network_sources', lambda paths: network)
    monkeypatch.setenv('SFX_SCAN_GROUP_STAT_WORKERS', '4')
    monkeypatch.setattr('sfx_model_kit.scan_embedding_groups.iter_model_windows', lambda wave, rate: iter([(0, 10, wave), (5, 15, wave)]))
    np.testing.assert_array_equal(group.get(rows[0]), [[8., 1.]])
    assert calls == [('decode', '0')]


def test_scan_interrupted_during_decode_propagates(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch)
    class Interrupted(Exception):
        pass
    group.fatal_errors = (Interrupted, MemoryError)
    def take(path):
        raise Interrupted()
    group.runtime._audio_prefetch.take = take
    with pytest.raises(Interrupted):
        group.get(rows[0])
    assert not group.cache


def test_skipped_cached_rows_do_not_accumulate(tmp_path, monkeypatch):
    group, rows, calls = setup_group(tmp_path, monkeypatch, (1,) * 20)
    for row in rows[::4]:
        group.get(row)
        assert len(group.cache) <= 3
