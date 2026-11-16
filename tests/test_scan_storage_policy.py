from sfx_model_kit import gpu_components


def test_local_scan_uses_measured_profile(tmp_path):
    assert gpu_components.scan_window_workers([str(tmp_path / 'a.wav')], 16) == 16


def test_network_or_mixed_scan_keeps_four(tmp_path):
    assert gpu_components.scan_window_workers([r'\\server\audio\a.wav'], 16) == 4
    assert gpu_components.scan_window_workers([str(tmp_path / 'a.wav'), r'\\server\audio\a.wav'], 16) == 4


def test_unknown_paths_stay_conservative():
    assert gpu_components.scan_window_workers(['relative.wav'], 16) == 4
    assert gpu_components.scan_window_workers([], 16) == 4
