import threading
from types import SimpleNamespace

import numpy as np


def test_background_waits_for_foreground_and_then_resumes():
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    entered = threading.Event()
    done = threading.Event()

    def background():
        priority.wait(entered.set)
        done.set()

    with priority.foreground():
        thread = threading.Thread(target=background)
        thread.start()
        assert entered.wait(1)
        assert not done.wait(.1)
    thread.join(1)
    assert done.is_set()


def test_background_cancel_is_checked_while_search_is_active():
    from sfx_model_kit.search_priority import SearchPriority
    import pytest

    priority = SearchPriority()

    def cancelled():
        raise RuntimeError("cancelled")

    with priority.foreground(), pytest.raises(RuntimeError, match="cancelled"):
        priority.wait(cancelled)


def test_audio_window_inference_yields_between_windows(monkeypatch):
    from sfx_model_kit import runtime as module

    runtime = module.ClapRuntime.__new__(module.ClapRuntime)
    calls = []
    runtime.background_checkpoint = lambda: calls.append("yield")
    runtime._audio_session = SimpleNamespace(run=lambda *args: calls.append("infer") or [np.ones((1, 512), dtype=np.float32)])
    monkeypatch.setattr(module, "iter_model_windows", lambda *args, **kwargs: [(0, 1, np.ones(8)), (1, 2, np.ones(8))])
    runtime.embed_waveform_windows(np.ones(16), 8)
    assert calls == ["yield", "infer", "yield", "infer"]


def test_nested_foreground_exception_keeps_outer_search_active():
    import pytest
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    with priority.foreground():
        with pytest.raises(ValueError), priority.foreground():
            raise ValueError("search failed")
        assert priority.active == 1
    assert priority.active == 0


def test_cancellation_arriving_during_wait_does_not_need_search_to_finish():
    from sfx_model_kit.search_priority import SearchPriority

    priority = SearchPriority()
    entered = threading.Event()
    cancel = threading.Event()
    stopped = threading.Event()

    def check():
        entered.set()
        if cancel.is_set():
            raise RuntimeError("cancelled")

    def background():
        try:
            priority.wait(check)
        except RuntimeError:
            stopped.set()

    with priority.foreground():
        worker = threading.Thread(target=background, daemon=True)
        worker.start()
        assert entered.wait(1)
        cancel.set()
        assert stopped.wait(1)
    worker.join(1)
