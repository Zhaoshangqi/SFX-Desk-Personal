import numpy as np
import pytest

from scripts.pinned_audio_pilot import validate_windows, PinnedAudioInference


def test_valid_windows_keep_signed_zero_without_conversion():
    values = np.full((2, 480000), -0., np.float32)
    assert validate_windows(values) is values
    assert np.signbit(values).all()


@pytest.mark.parametrize('values', [np.zeros((1, 48), np.float32), np.zeros((1, 480000), np.float64), np.zeros(480000, np.float32), np.zeros((0, 480000), np.float32)])
def test_rejects_invalid_window_contract(values):
    with pytest.raises(ValueError):
        validate_windows(values)


def test_rejects_nonfinite_windows():
    values = np.zeros((1, 480000), np.float32)
    values[0, 1] = np.nan
    with pytest.raises(ValueError):
        validate_windows(values)


def test_close_drains_and_releases_session_before_compute_stream():
    from types import SimpleNamespace
    events = []

    class Stream:
        def synchronize(self):
            events.append('synchronize')

        def __del__(self):
            events.append('stream_deleted')

    class Session:
        def __del__(self):
            events.append('session_deleted')

    candidate = object.__new__(PinnedAudioInference)
    candidate.compute = Stream()
    candidate.upload = Stream()
    candidate.download = Stream()
    candidate.session = Session()
    candidate.slots = []
    candidate.torch = SimpleNamespace(cuda=SimpleNamespace(synchronize=lambda: events.append('device_synchronized')))
    candidate.close()
    candidate.close()
    assert events.index('session_deleted') < events.index('stream_deleted')
    assert events[:3] == ['synchronize'] * 3
    assert candidate.session is None
