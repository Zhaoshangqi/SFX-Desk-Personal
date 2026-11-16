from contextlib import contextmanager
import threading


class SearchPriority:
    """Cooperative admission between bounded background steps, not preemption.

    Call wait outside shared resource locks before each step. A foreground
    request never waits for admitted background work, which may still be in
    native code. Cancellation is polled while foreground requests are active.
    """

    def __init__(self):
        self.condition = threading.Condition()
        self.active = 0

    @contextmanager
    def foreground(self):
        with self.condition:
            self.active += 1
        try:
            yield
        finally:
            with self.condition:
                self.active -= 1
                self.condition.notify_all()

    def wait(self, check_cancel):
        while True:
            check_cancel()
            with self.condition:
                if not self.active:
                    return
                self.condition.wait(.05)
