import importlib.util
from pathlib import Path


SPEC = importlib.util.spec_from_file_location('worker_entry', Path(__file__).resolve().parents[1] / 'scripts/worker_entry.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_frozen_worker_enables_measured_bounded_profile():
    environment = {}
    profile = module.configure_scan_profile(environment, frozen=True)
    assert profile == {'SFX_SCAN_PIPELINE': '1', 'SFX_SCAN_METADATA_WORKERS': '16', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH': '4'}
    assert environment == profile


def test_source_worker_keeps_experimental_defaults():
    environment = {}
    assert module.configure_scan_profile(environment, frozen=False) == {}
    assert environment == {}


def test_explicit_rollback_configuration_wins():
    environment = {'SFX_SCAN_PIPELINE': '0', 'SFX_SCAN_METADATA_WORKERS': '4', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH': '2', 'OTHER': 'unchanged'}
    module.configure_scan_profile(environment, frozen=True)
    assert environment == {'SFX_SCAN_PIPELINE': '0', 'SFX_SCAN_METADATA_WORKERS': '4', 'SFX_SCAN_AUDIO_PREFETCH_DEPTH': '2', 'OTHER': 'unchanged'}
