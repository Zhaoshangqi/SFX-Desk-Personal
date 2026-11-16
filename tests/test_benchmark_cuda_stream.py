from types import SimpleNamespace

from scripts.benchmark_cuda_stream import UnifiedAudioFactory


def test_only_changes_audio_cuda_stream_without_mutating_arguments():
    calls = []
    def factory(path, **kwargs):
        calls.append((path, kwargs))
        return SimpleNamespace(get_provider_options=lambda: {'CUDAExecutionProvider': {'use_ep_level_unified_stream': '1'}})
    wrapper = UnifiedAudioFactory(factory)
    options = [{'use_tf32': '0'}, {}]
    wrapper('audio.onnx', providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], provider_options=options)
    assert calls[0][1]['provider_options'][0] == {'use_tf32': '0', 'use_ep_level_unified_stream': '1'}
    assert options == [{'use_tf32': '0'}, {}]
    wrapper('clap_text_encoder_f16.onnx', providers=['CUDAExecutionProvider'], provider_options=[{'use_tf32': '0'}])
    assert calls[1][1]['provider_options'] == [{'use_tf32': '0'}]
