import threading

import pytest

from sfx_model_kit.prepared_batches import PreparedBatches, directory_batches


def test_directory_batch_size_is_bounded_and_keeps_all_files(tmp_path):
    for position in range(70):
        (tmp_path / f'audio-{position}.wav').touch()
    errors = []
    batches = list(directory_batches(tmp_path, {'.wav'}, errors, lambda: None, 48))
    assert [len(batch) for batch in batches] == [48, 22]
    assert len({path for batch in batches for path in batch}) == 70
    assert errors == []


def test_directory_batch_size_must_be_positive(tmp_path):
    with pytest.raises(ValueError, match='positive'):
        list(directory_batches(tmp_path, {'.wav'}, [], lambda: None, 0))


def test_prepares_next_batch_while_current_batch_is_consumed():
    ahead = threading.Event()

    def prepare(batch, check_cancel):
        if batch == 1:
            ahead.set()
        return batch * 2

    with PreparedBatches(range(10), prepare, lambda: None) as batches:
        iterator = iter(batches)
        assert next(iterator) == 0
        assert ahead.wait(3)
        assert list(iterator) == list(range(2, 20, 2))


def test_early_exit_bounds_work_and_joins_producer():
    started = []

    def prepare(batch, check_cancel):
        started.append(batch)
        return batch

    with PreparedBatches(range(100), prepare, lambda: None) as batches:
        assert next(iter(batches)) == 0
    assert len(started) <= 3
    assert not batches.thread.is_alive()


def test_producer_error_follows_already_prepared_batches():
    def prepare(batch, check_cancel):
        if batch == 2:
            raise ValueError('broken source')
        return batch

    with PreparedBatches(range(6), prepare, lambda: None) as batches:
        iterator = iter(batches)
        assert next(iterator) == 0
        assert next(iterator) == 1
        with pytest.raises(ValueError, match='broken source'):
            next(iterator)
    assert not batches.thread.is_alive()


def test_close_signals_running_preparation():
    entered = threading.Event()

    def prepare(batch, check_cancel):
        if not batch:
            return batch
        entered.set()
        while True:
            check_cancel()
            threading.Event().wait(.01)

    with PreparedBatches(range(4), prepare, lambda: None) as batches:
        assert next(iter(batches)) == 0
        assert entered.wait(3)
    assert not batches.thread.is_alive()


def test_close_signals_directory_iteration_before_next_audio_batch():
    iterating = threading.Event()

    def directory(check_cancel):
        yield 0
        iterating.set()
        while True:
            check_cancel()
            threading.Event().wait(.01)

    with PreparedBatches(directory, lambda batch, checkpoint: batch, lambda: None) as batches:
        assert next(iter(batches)) == 0
        assert iterating.wait(3)
    assert not batches.thread.is_alive()
