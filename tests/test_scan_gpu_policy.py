import subprocess

import pytest

from sfx_model_kit import gpu_components


@pytest.mark.parametrize('free,expected', [('8500', 16), ('6144', 16), ('5000', 8), ('4096', 8), ('4095', 4), ('1200', 4), ('invalid', 4)])
def test_scan_workers_follow_available_gpu_memory(monkeypatch, free, expected):
    monkeypatch.setattr(gpu_components.ort, 'get_available_providers', lambda: ['CUDAExecutionProvider'])
    calls = []
    def query(command, **kwargs):
        calls.append((command, kwargs))
        return free
    monkeypatch.setattr(subprocess, 'check_output', query)
    assert gpu_components.scan_audio_workers() == expected
    assert '--id=0' in calls[0][0]
    assert calls[0][1]['timeout'] <= 2


def test_cpu_scan_does_not_launch_gpu_probe(monkeypatch):
    monkeypatch.setattr(gpu_components.ort, 'get_available_providers', lambda: ['CPUExecutionProvider'])
    def query(*args, **kwargs):
        pytest.fail('CPU probe must not launch subprocess')
    monkeypatch.setattr(subprocess, 'check_output', query)
    assert gpu_components.scan_audio_workers() == 4


@pytest.mark.parametrize('error', [FileNotFoundError(), subprocess.TimeoutExpired('nvidia-smi', 2), subprocess.CalledProcessError(1, 'nvidia-smi')])
def test_gpu_probe_failure_retains_conservative_limit(monkeypatch, error):
    monkeypatch.setattr(gpu_components.ort, 'get_available_providers', lambda: ['CUDAExecutionProvider'])
    def query(*args, **kwargs):
        raise error
    monkeypatch.setattr(subprocess, 'check_output', query)
    assert gpu_components.scan_audio_workers() == 4
