from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from sfx_model_kit import runtime


@pytest.fixture
def fake_runtime(monkeypatch, tmp_path):
    paths = SimpleNamespace(validate=lambda: None, audio_encoder=tmp_path / "audio.onnx", text_encoder=tmp_path / "text.onnx")
    monkeypatch.setattr(runtime.ModelPaths, "from_root", lambda root: paths)
    monkeypatch.setattr(runtime, "resolve_model_root", lambda root: tmp_path)
    monkeypatch.setattr(runtime.ort, "get_available_providers", lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
    session = Mock(return_value=SimpleNamespace(get_providers=lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]))
    monkeypatch.setattr(runtime.ort, "InferenceSession", session)
    return session


def test_gpu_package_does_not_change_default_text_provider(fake_runtime):
    engine = runtime.ClapRuntime()
    engine.text_session
    assert fake_runtime.call_args.kwargs["providers"] == ["CPUExecutionProvider"]


@pytest.mark.parametrize('visibility', ['-1', '', '  -1  '])
def test_hidden_cuda_devices_do_not_initialize_cuda(fake_runtime, monkeypatch, visibility):
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES', visibility)
    prepare = Mock()
    monkeypatch.setattr(runtime, 'prepare_audio_gpu', prepare)
    engine = runtime.ClapRuntime()
    assert engine.providers == ['CPUExecutionProvider']
    engine.audio_session
    prepare.assert_called_once_with(['CPUExecutionProvider'])
    assert fake_runtime.call_args.kwargs['providers'] == ['CPUExecutionProvider']


def test_audio_preloads_gpu_components_before_session(fake_runtime, monkeypatch):
    prepare = Mock()
    monkeypatch.setattr(runtime, "prepare_audio_gpu", prepare)
    engine = runtime.ClapRuntime()
    engine.audio_session
    engine.audio_session
    prepare.assert_called_once_with(["CUDAExecutionProvider", "CPUExecutionProvider"])
    assert fake_runtime.call_args.kwargs["providers"][0] == "CUDAExecutionProvider"
    assert fake_runtime.call_args.kwargs["provider_options"][0]["use_tf32"] == "0"


def test_cpu_does_not_load_cuda(monkeypatch):
    from sfx_model_kit.gpu_components import prepare_audio_gpu
    preload = Mock()
    monkeypatch.setattr(runtime.ort, "preload_dlls", preload, raising=False)
    prepare_audio_gpu(["CPUExecutionProvider"])
    preload.assert_not_called()


def test_frozen_gpu_only_uses_its_packaged_directory(monkeypatch, tmp_path):
    from sfx_model_kit import gpu_components
    directory = tmp_path / "gpu-libs"
    directory.mkdir()
    monkeypatch.setattr(gpu_components.sys, "frozen", True, raising=False)
    monkeypatch.setattr(gpu_components.sys, "_MEIPASS", str(tmp_path), raising=False)
    preload = Mock()
    monkeypatch.setattr(runtime.ort, "preload_dlls", preload, raising=False)
    gpu_components.prepare_audio_gpu(["CUDAExecutionProvider"])
    preload.assert_called_once_with(cuda=True, cudnn=True, msvc=False, directory=str(directory))


def test_frozen_missing_components_does_not_search_author_machine(monkeypatch, tmp_path):
    from sfx_model_kit import gpu_components
    monkeypatch.setattr(gpu_components.sys, "frozen", True, raising=False)
    monkeypatch.setattr(gpu_components.sys, "_MEIPASS", str(tmp_path), raising=False)
    with pytest.raises(RuntimeError, match="GPU"):
        gpu_components.prepare_audio_gpu(["CUDAExecutionProvider"])


def test_gpu_cache_stays_in_selected_data_root(monkeypatch, tmp_path):
    from sfx_model_kit import gpu_components
    monkeypatch.setattr(runtime.ort, "get_available_providers", lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"])
    monkeypatch.setenv("CUDA_CACHE_PATH", "C:/unwanted-cache")
    gpu_components.configure_gpu_cache(tmp_path)
    import os
    assert Path(os.environ["CUDA_CACHE_PATH"]) == tmp_path / "cache" / "cuda"
