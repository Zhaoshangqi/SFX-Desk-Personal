import threading

import numpy as np


class BoundAudioInference:
    def __init__(self, session):
        self.session = session
        self.local = threading.local()

    def __call__(self, waveform):
        if not hasattr(self.local, 'binding'):
            self.local.output = np.empty((1, 512), dtype=np.float32)
            self.local.binding = self.session.io_binding()
            self.local.binding.bind_output(
                'audio_embedding', device_type='cpu', device_id=0,
                element_type=np.float32, shape=self.local.output.shape,
                buffer_ptr=self.local.output.ctypes.data,
            )
        self.local.binding.bind_cpu_input('waveform', waveform)
        self.session.run_with_iobinding(self.local.binding)
        return self.local.output.copy()
