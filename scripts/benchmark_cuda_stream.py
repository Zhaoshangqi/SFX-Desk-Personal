from pathlib import Path


class UnifiedAudioFactory:
    def __init__(self, original):
        self.original = original

    def __call__(self, path, *args, **kwargs):
        audio = Path(path).name in ('audio.onnx', 'clap_audio_encoder_f32.onnx')
        providers = kwargs.get('providers', ())
        changed = audio and 'CUDAExecutionProvider' in providers
        if changed:
            options = [dict(value) for value in kwargs['provider_options']]
            options[providers.index('CUDAExecutionProvider')]['use_ep_level_unified_stream'] = '1'
            kwargs = dict(kwargs, provider_options=options)
        session = self.original(path, *args, **kwargs)
        if changed:
            assert session.get_provider_options()['CUDAExecutionProvider']['use_ep_level_unified_stream'] == '1'
        return session
