import json
import subprocess
import sys


def test_worker_keeps_python_and_native_diagnostics_out_of_protocol():
    script = '''
import os
import sys
from sfx_model_kit import desktop_worker

class Service:
    def __init__(self, *args):
        print("initializing model")
    def start_search_warmup(self):
        print("*************** EP Error ***************")
    def dispatch(self, method, params):
        os.write(1, b"native provider diagnostic\\n")
        print("falling back to CPU")
        return {"provider": "CPUExecutionProvider"}
    def close(self):
        print("closed")

desktop_worker.DesktopService = Service
desktop_worker.WorkerOwnership = lambda *args: None
desktop_worker.configure_gpu_cache = lambda *args: None
sys.argv = ["worker", "--data", "unused", "--models", "unused"]
desktop_worker.main()
'''
    result = subprocess.run(
        [sys.executable, "-c", script],
        input='{"version":1,"id":"cpu","method":"health"}\n',
        text=True, encoding="utf-8", capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {"version": 1, "id": "cpu", "result": {"provider": "CPUExecutionProvider"}}
    ]
    for diagnostic in ("initializing model", "EP Error", "native provider diagnostic", "falling back to CPU", "closed"):
        assert diagnostic in result.stderr
