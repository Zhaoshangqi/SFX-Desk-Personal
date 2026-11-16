import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest

from sfx_model_kit.audio import resample_audio
from test_desktop_store import fixture_store


def run_fresh_python(code, *arguments):
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "SFX_DISABLE_SEARCH_WARMUP": "1"}
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code), *map(str, arguments)],
        cwd=Path(__file__).resolve().parents[1], env=environment,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize("module_name", ["sfx_model_kit", "sfx_model_kit.audio", "sfx_model_kit.desktop_worker"])
def test_fresh_import_does_not_load_scipy(module_name):
    observed = run_fresh_python("""
        import importlib, json, sys
        importlib.import_module(sys.argv[1])
        loaded = sorted(name for name in sys.modules if name == "scipy" or name.startswith("scipy."))
        print(json.dumps({"scipyModules": loaded}))
    """, module_name)
    assert observed["scipyModules"] == []


def test_fresh_service_workspace_and_empty_browse_do_not_load_scipy(fixture_store):
    database, _ = fixture_store
    observed = run_fresh_python("""
        import json, sys
        from pathlib import Path
        from sfx_model_kit.desktop_service import DesktopService
        profile = Path(sys.argv[1])
        service = DesktopService(profile, profile / "absent-models")
        try:
            workspaces = service.list_workspaces()
            result = service.search(query="", mode="hybrid", limit=200)
            assert service.runtime is None and service.model_hashes is None and service.translator is None
            assert service.jobs.thread is None and service.search_warmup is None
            loaded = sorted(name for name in sys.modules if name == "scipy" or name.startswith("scipy."))
            print(json.dumps({"scipyModules": loaded, "total": result["total"], "workspaces": workspaces}))
        finally:
            service.close()
    """, database.parent)
    assert observed == {"scipyModules": [], "total": 0, "workspaces": {"workspaces": [], "activeId": None}}


def test_fresh_same_rate_and_validation_do_not_load_scipy():
    observed = run_fresh_python("""
        import json, sys
        import numpy as np
        from sfx_model_kit.audio import resample_audio
        samples = np.arange(24, dtype=np.float64).reshape(4, 6)[:, ::2]
        result = resample_audio(samples, 48000)
        expected = np.ascontiguousarray(np.asarray(samples, dtype=np.float32).reshape(-1))
        assert result.dtype == np.float32 and result.flags.c_contiguous
        assert result.tobytes() == expected.tobytes()
        for samples, rate, message in [([], 48000, "Waveform must contain at least one sample"),
                                       ([1], 0, "Sample rate must be positive"),
                                       ([1], -1, "Sample rate must be positive")]:
            try:
                resample_audio(samples, rate)
            except ValueError as error:
                assert str(error) == message
            else:
                raise AssertionError("Invalid audio must still be rejected")
        print(json.dumps({"scipyModules": sorted(name for name in sys.modules
              if name == "scipy" or name.startswith("scipy."))}))
    """)
    assert observed["scipyModules"] == []


def test_fresh_first_resampling_loads_scipy_and_preserves_exact_output():
    observed = run_fresh_python("""
        import json, sys
        import numpy as np
        from sfx_model_kit.audio import resample_audio
        before = any(name == "scipy" or name.startswith("scipy.") for name in sys.modules)
        samples = np.linspace(-0.9, 0.9, 997, dtype=np.float32)
        first = resample_audio(samples, 44100)
        after = "scipy.signal" in sys.modules
        from scipy.signal import resample_poly
        expected = np.ascontiguousarray(resample_poly(samples, 160, 147), dtype=np.float32)
        assert first.tobytes() == expected.tobytes()
        assert resample_audio(samples, 44100).tobytes() == expected.tobytes()
        print(json.dumps({"loadedBefore": before, "loadedAfter": after}))
    """)
    assert observed == {"loadedBefore": False, "loadedAfter": True}


@pytest.mark.parametrize("sample_rate,target_rate", [(44100, 48000), (96000, 48000), (48000, 16000), (8000, 48000)])
@pytest.mark.parametrize("dtype", [np.float32, np.float64, np.int16])
def test_resampling_matches_existing_scipy_algorithm_byte_for_byte(sample_rate, target_rate, dtype):
    from scipy.signal import resample_poly

    samples = np.arange(1994, dtype=dtype)[::-2]
    original = samples.copy()
    divisor = math.gcd(sample_rate, target_rate)
    mono = np.asarray(samples, dtype=np.float32).reshape(-1)
    expected = np.ascontiguousarray(resample_poly(mono, target_rate // divisor, sample_rate // divisor), dtype=np.float32)
    actual = resample_audio(samples, sample_rate, target_rate)
    assert actual.dtype == np.float32 and actual.flags.c_contiguous
    assert actual.shape == expected.shape
    assert actual.tobytes() == expected.tobytes()
    np.testing.assert_array_equal(samples, original)
