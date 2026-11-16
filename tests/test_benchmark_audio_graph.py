from pathlib import Path
from types import SimpleNamespace

from scripts.benchmark_window_ingestion import BenchmarkAudioPaths


def test_only_overrides_audio_encoder_path():
    original = SimpleNamespace(root=Path('original'), audio_encoder=Path('original/audio.onnx'), text_encoder=Path('original/text.onnx'), text_tokenizer=Path('original/tokenizer.json'))
    candidate = BenchmarkAudioPaths(original, Path('isolated/audio.onnx'))
    assert candidate.audio_encoder == Path('isolated/audio.onnx')
    assert candidate.root == original.root
    assert candidate.text_encoder == original.text_encoder
    assert candidate.text_tokenizer == original.text_tokenizer
    assert original.audio_encoder == Path('original/audio.onnx')
