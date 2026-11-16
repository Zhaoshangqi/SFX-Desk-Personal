import os
import sys
import subprocess
from pathlib import Path

import onnxruntime as ort


def network_sources(paths):
    anchors = {Path(path).anchor for path in paths}
    if not anchors or any(not anchor or anchor.startswith(('\\\\', '//')) for anchor in anchors):
        return True
    try:
        if any(str(Path(anchor).resolve()).startswith(('\\\\', '//')) for anchor in anchors):
            return True
    except OSError:
        return True
    return False


def long_audio_batch(rows):
    return bool(rows) and all((row.get('duration_ms') or 0) > 10000 for row in rows)


def scan_window_workers(paths, profile):
    return 4 if network_sources(paths) else profile


def scan_audio_workers():
    if 'CUDAExecutionProvider' not in ort.get_available_providers():
        return 4
    try:
        available = int(subprocess.check_output([
            'nvidia-smi', '--id=0', '--query-gpu=memory.free', '--format=csv,noheader,nounits',
        ], text=True, timeout=2, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return 4
    return 16 if available >= 6144 else 8 if available >= 4096 else 4


def configure_gpu_cache(data_root):
    if "CUDAExecutionProvider" in ort.get_available_providers():
        directory = Path(data_root).resolve() / "cache" / "cuda"
        directory.mkdir(parents=True, exist_ok=True)
        os.environ["CUDA_CACHE_PATH"] = str(directory)


def prepare_audio_gpu(providers):
    if "CUDAExecutionProvider" not in providers:
        return
    if getattr(sys, "frozen", False):
        directory = Path(sys._MEIPASS) / "gpu-libs"
        if not directory.is_dir():
            raise RuntimeError("GPU 运行组件缺失，请使用完整 GPU 包或 CPU 版")
        location = str(directory)
    else:
        location = ""
    ort.preload_dlls(cuda=True, cudnn=True, msvc=False, directory=location)
