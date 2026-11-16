from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from scripts.benchmark_executor_pool import ReusableWindowExecutors


def test_reuses_threads_without_changing_requested_concurrency():
    with ReusableWindowExecutors(ThreadPoolExecutor, 4) as pool:
        with pool.acquire(max_workers=2) as executor:
            first_executor = executor.executor
            first = executor.submit(threading.get_ident).result()
        with pool.acquire(max_workers=2) as executor:
            assert executor.executor is first_executor
            second = executor.submit(threading.get_ident).result()
        assert isinstance(first, int) and isinstance(second, int)
    assert not any(thread.name.startswith('sfx-window-benchmark') for thread in threading.enumerate())


def test_context_waits_for_running_tasks_on_error():
    finished = threading.Event()
    entered = threading.Event()
    release = threading.Event()

    def running():
        entered.set()
        assert release.wait(3)
        finished.set()

    with ReusableWindowExecutors(ThreadPoolExecutor, 2) as pool:
        with pytest.raises(ValueError, match='stop'):
            with pool.acquire(max_workers=2) as executor:
                executor.submit(running)
                assert entered.wait(3)
                threading.Timer(.02, release.set).start()
                raise ValueError('stop')
    assert finished.is_set()
    assert not any(thread.name.startswith('sfx-window-benchmark') for thread in threading.enumerate())


def test_rejects_increasing_concurrency_above_limit():
    with ReusableWindowExecutors(ThreadPoolExecutor, 4) as pool:
        with pytest.raises(ValueError):
            pool.acquire(max_workers=5)
