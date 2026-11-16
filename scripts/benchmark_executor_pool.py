from concurrent.futures import wait


class WindowLease:
    def __init__(self, executor):
        self.executor = executor
        self.pending = []

    def submit(self, *args, **kwargs):
        future = self.executor.submit(*args, **kwargs)
        self.pending.append(future)
        return future

    def __enter__(self):
        return self

    def __exit__(self, *args):
        for future in self.pending:
            future.cancel()
        wait(self.pending)
        self.pending.clear()


class ReusableWindowExecutors:
    def __init__(self, factory, capacity):
        self.capacity = capacity
        self.executor = factory(max_workers=capacity, thread_name_prefix='sfx-window-benchmark')

    def acquire(self, *, max_workers, thread_name_prefix=None):
        if not 1 <= max_workers <= self.capacity:
            raise ValueError('Requested concurrency exceeds the pool limit')
        return WindowLease(self.executor)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.executor.shutdown(wait=True, cancel_futures=True)
