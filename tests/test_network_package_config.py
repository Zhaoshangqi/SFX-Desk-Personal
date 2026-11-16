import importlib.util
from pathlib import Path
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location('network_package', SCRIPTS / 'verify_network_package.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_pipeline_experiment_preserves_abba_configuration():
    assert module.parse_pipeline_batches('32,128,128,32') == [32, 128, 128, 32]
    assert module.parse_pipeline_batches('64,256,256,64') == [64, 256, 256, 64]


@pytest.mark.parametrize('value', ('', '32,128', '32,512,512,32', '32,128.0,128,32', '32,128,256,32', '16,128,128,16'))
def test_pipeline_experiment_rejects_unbounded_or_non_abba_inputs(value):
    with pytest.raises(ValueError):
        module.parse_pipeline_batches(value)
