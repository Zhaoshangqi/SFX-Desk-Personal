import sys
import json
import struct
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from sfx_model_kit import audio


@pytest.mark.parametrize('channels', [1, 2, 3, 6])
@pytest.mark.parametrize('rate', [44100, 96000])
def test_block_decode_preserves_every_sample_and_window(tmp_path, monkeypatch, channels, rate):
    samples = np.random.default_rng(28).normal(0, .2, (rate * 11 + 13, channels)).astype('f4')
    path = tmp_path / 'complete.wav'
    sf.write(path, samples, rate, subtype='FLOAT')
    original, _ = sf.read(path, dtype='float32', always_2d=True)
    expected = np.nan_to_num(audio.mix_audio_mono(original), copy=False)
    reads = []
    original_read = sf.SoundFile.read

    def checked_read(source, frames=-1, *args, **kwargs):
        assert 0 < frames <= 65536
        reads.append(frames)
        return original_read(source, frames, *args, **kwargs)

    monkeypatch.setattr(sf.SoundFile, 'read', checked_read)
    actual, actual_rate = audio.load_audio_mono(path)
    assert len(reads) > 1
    assert actual_rate == rate
    np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))
    for current, reference in zip(audio.iter_model_windows(actual, rate), audio.iter_model_windows(expected, rate), strict=True):
        assert current[:2] == reference[:2]
        np.testing.assert_array_equal(current[2].view('u4'), reference[2].view('u4'))


def test_oversized_mono_is_rejected_before_read_or_allocation(tmp_path, monkeypatch):
    path = tmp_path / 'large.wav'
    sf.write(path, np.zeros((1024, 6), dtype='f4'), 48000)
    monkeypatch.setattr(audio, 'MAX_DECODE_BYTES', 4095)
    monkeypatch.setattr(sf.SoundFile, 'read', lambda *args, **kwargs: pytest.fail('read before budget check'))
    monkeypatch.setattr(audio, 'resolve_ffmpeg', lambda: pytest.fail('memory rejection retried'))
    with pytest.raises(ValueError, match='mono.*limit'):
        audio.load_audio_mono(path)


def test_cancel_between_native_blocks_is_not_retried(tmp_path, monkeypatch):
    path = tmp_path / 'cancel.wav'
    sf.write(path, np.zeros((200000, 2), dtype='f4'), 48000)
    reads = []
    original = sf.SoundFile.read

    def read(*args, **kwargs):
        reads.append(1)
        return original(*args, **kwargs)

    def cancel():
        if reads:
            raise RuntimeError('cancelled')

    monkeypatch.setattr(sf.SoundFile, 'read', read)
    monkeypatch.setattr(audio, 'resolve_ffmpeg', lambda: pytest.fail('cancellation retried'))
    with pytest.raises(RuntimeError, match='cancelled'):
        audio.load_audio_mono(path, check_cancel=cancel)
    assert len(reads) == 1


def test_ffmpeg_error_is_not_retried_as_soundfile(monkeypatch):
    monkeypatch.setattr(audio.sf, 'SoundFile', lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('unsupported')))
    monkeypatch.setattr(audio, 'resolve_ffmpeg', lambda: 'ffmpeg')
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise audio.FFmpegError('decode limit')

    monkeypatch.setattr(audio, 'load_audio_with_ffmpeg', fail)
    with pytest.raises(audio.FFmpegError, match='decode limit'):
        audio.load_audio_mono('unsupported')
    assert len(calls) == 1


def test_isolated_process_kills_noncooperative_child(monkeypatch):
    from sfx_model_kit import isolated_process

    children = []
    original = isolated_process.subprocess.Popen

    def start(*args, **kwargs):
        child = original(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(isolated_process.subprocess, 'Popen', start)
    ready = threading.Event()
    timer = threading.Timer(.4, ready.set)
    timer.start()

    def cancel():
        if ready.is_set():
            raise RuntimeError('cancel child')

    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match='cancel child'):
            isolated_process.run_process_bounded([sys.executable, '-B', '-c', 'import time; time.sleep(60)'], check_cancel=cancel)
    finally:
        timer.cancel()
        timer.join()
    assert time.monotonic() - started < 5
    assert len(children) == 1 and children[0].poll() is not None


def test_isolated_decode_roundtrip_preserves_pcm(tmp_path, monkeypatch):
    path = tmp_path / 'child.wav'
    samples = np.random.default_rng(81).normal(0, .1, (170001, 6)).astype('f4')
    sf.write(path, samples, 44100, subtype='FLOAT')
    expected, rate = audio.load_audio_mono(path)
    monkeypatch.setattr(audio, '_is_network_path', lambda path: True)
    actual, actual_rate = audio.load_audio_mono(path, check_cancel=lambda: None)
    assert actual_rate == rate
    np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))


def test_blocked_native_read_is_killed_without_retry(tmp_path, monkeypatch):
    from sfx_model_kit import isolated_process

    path = tmp_path / 'blocked.wav'
    sf.write(path, np.zeros(100, dtype='f4'), 48000)
    marker = tmp_path / 'entered-read'
    program = (
        'import time; from pathlib import Path; import soundfile as sf; '
        'from sfx_model_kit.isolated_process import dispatch_main; '
        f'\ndef blocked(*args, **kwargs):\n Path({str(marker)!r}).write_text("ready"); time.sleep(60)\n'
        'sf.SoundFile.read = blocked\ndispatch_main()'
    )
    children = []
    original = isolated_process.subprocess.Popen

    def launch(command, **kwargs):
        child = original([sys.executable, '-B', '-c', program, *command[-4:]], **kwargs)
        children.append(child)
        return child

    started = time.monotonic()
    cancellation = RuntimeError('blocked native cancelled')

    def cancel():
        if marker.exists():
            raise cancellation
        if time.monotonic() - started > 10:
            raise TimeoutError('child did not enter native read')

    monkeypatch.setattr(isolated_process.subprocess, 'Popen', launch)
    monkeypatch.setattr(audio, '_is_network_path', lambda path: True)
    monkeypatch.setattr(audio, 'resolve_ffmpeg', lambda: pytest.fail('cancel retried'))
    with pytest.raises(RuntimeError) as caught:
        audio.load_audio_mono(path, check_cancel=cancel)
    assert caught.value is cancellation
    assert marker.exists()
    assert len(children) == 1 and children[0].poll() is not None
    assert children[0].stdout.closed and children[0].stderr.closed
    assert not any(thread.name == 'sfx-isolated-pipe' for thread in threading.enumerate())
    assert time.monotonic() - started < 10


def test_isolated_worker_entry_dispatch_skips_desktop_import(tmp_path):
    from sfx_model_kit import isolated_process

    path = tmp_path / 'entry.wav'
    sf.write(path, np.arange(200, dtype='f4') / 200, 44100, subtype='FLOAT')
    script = Path(__file__).parents[1] / 'scripts' / 'worker_entry.py'
    program = (
        'import builtins, runpy; original = builtins.__import__; '
        '\ndef guarded(name, *args, **kwargs):\n'
        ' if name == "sfx_model_kit.desktop_worker": raise AssertionError("desktop import")\n'
        ' return original(name, *args, **kwargs)\n'
        f'builtins.__import__ = guarded\nrunpy.run_path({str(script)!r}, run_name="__main__")'
    )
    payload = json.dumps({'path': str(path), 'max_output_bytes': 4096})
    output, errors = isolated_process.run_process_bounded([
        sys.executable, '-B', '-c', program, isolated_process.ENTRY_FLAG,
        'sfx_model_kit.audio', '_isolated_decode', payload,
    ])
    assert struct.unpack_from('<Q', output)[0] == 44100
    np.testing.assert_array_equal(np.frombuffer(output, dtype='f4', offset=8), np.arange(200, dtype='f4') / 200)
    assert not errors


def test_frozen_isolated_command_uses_worker_executable(monkeypatch):
    from sfx_model_kit import isolated_process

    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    command = isolated_process.isolated_command('sfx_model_kit.audio', '_isolated_decode', {'path': 'x'})
    assert command[:4] == [sys.executable, isolated_process.ENTRY_FLAG, 'sfx_model_kit.audio', '_isolated_decode']


@pytest.mark.parametrize('path, expected', [
    (r'\\server\share\audio.wav', True),
    (r'\\?\UNC\server\share\audio.wav', True),
    (r'\\?\unc\server\share\audio.wav', True),
    (r'\\?\E:\local\audio.wav', False),
])
def test_network_classification_does_not_stat_source(path, expected, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'stat', lambda *args, **kwargs: pytest.fail('classification stat source'))
        actual = audio._is_network_path(path)
    assert actual == expected


def test_ffmpeg_does_not_copy_the_full_mono_buffer(monkeypatch):
    output = bytearray(np.arange(1000, dtype='f4').tobytes())
    monkeypatch.setattr(audio, 'run_ffmpeg_bounded', lambda *args, **kwargs: (output, bytearray()))
    actual, rate = audio.load_audio_with_ffmpeg('fake', Path('ffmpeg'))
    assert rate == 48000
    assert np.shares_memory(actual, np.frombuffer(output, dtype='f4'))


def test_many_channel_decode_bounds_working_memory(tmp_path, monkeypatch):
    path = tmp_path / 'many-channel.wav'
    samples = np.random.default_rng(3).normal(0, .1, (40001, 64)).astype('f4')
    sf.write(path, samples, 48000, subtype='FLOAT')
    expected = np.nan_to_num(samples.mean(axis=1, dtype=np.float32))
    reads = []
    original = sf.SoundFile.read

    def read(source, frames, *args, **kwargs):
        assert frames * source.channels * 4 <= audio.MAX_READ_BYTES
        reads.append(frames)
        return original(source, frames, *args, **kwargs)

    monkeypatch.setattr(sf.SoundFile, 'read', read)
    actual, _ = audio.load_audio_mono(path)
    assert len(reads) > 1
    np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))


@pytest.mark.parametrize('channels', [1, 2, 6])
def test_real_float_file_retains_special_value_mixing(tmp_path, channels):
    path = tmp_path / 'float-bits.wav'
    samples = np.random.default_rng(7).integers(0, 2**32, size=(150003, channels), dtype='u4').view('f4')
    sf.write(path, samples, 48000, subtype='FLOAT')
    full, _ = sf.read(path, dtype='float32', always_2d=True)
    with np.errstate(all='ignore'):
        expected = np.nan_to_num(full.mean(axis=1, dtype=np.float32))
        actual, _ = audio.load_audio_mono(path)
    np.testing.assert_array_equal(actual.view('u4'), expected.view('u4'))


@pytest.mark.parametrize('callback, network', [(None, True), (lambda: None, False)])
def test_isolation_is_conditional_not_every_file(tmp_path, monkeypatch, callback, network):
    path = tmp_path / 'local-fastpath.wav'
    sf.write(path, np.ones(10, dtype='f4'), 48000, subtype='FLOAT')
    monkeypatch.setattr(audio, '_is_network_path', lambda path: network)
    monkeypatch.setattr(audio, 'run_isolated', lambda *args, **kwargs: pytest.fail('unnecessary child'))
    result, rate = audio.load_audio_mono(path, check_cancel=callback)
    assert rate == 48000
    np.testing.assert_array_equal(result, np.ones(10, dtype='f4'))


def test_extreme_header_frame_count_fails_before_numpy_allocation(monkeypatch):
    class Header:
        frames = 2**62
        channels = 6
        samplerate = 48000

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(sf, 'SoundFile', lambda *args, **kwargs: Header())
    monkeypatch.setattr(np, 'empty', lambda *args, **kwargs: pytest.fail('allocated corrupt frame count'))
    with pytest.raises(audio.AudioMemoryLimitError, match='mono allocation limit'):
        audio.load_audio_mono('bad-header.wav')


def test_cancellable_network_decode_uses_supplied_persistent_pool(monkeypatch):
    from types import SimpleNamespace

    expected = np.arange(150003, dtype='f4')
    calls = []
    checkpoint = lambda: None

    def decode(path, check_cancel):
        calls.append((path, check_cancel))
        return expected, 96000

    monkeypatch.setattr(audio, '_is_network_path', lambda path: True)
    monkeypatch.setattr(audio, '_read_isolated_mono', lambda *args: pytest.fail('per-file subprocess'))
    monkeypatch.setattr(audio, '_read_soundfile_mono', lambda *args, **kwargs: pytest.fail('parent native decode'))
    actual, rate = audio.load_audio_mono('network.wav', check_cancel=checkpoint, source_io=SimpleNamespace(decode=decode))
    assert actual is expected and rate == 96000
    assert calls == [('network.wav', checkpoint)]


@pytest.mark.parametrize('error', [audio.SoundFileDecodeError('unsupported'), RuntimeError('cancelled'), ValueError('mono allocation limit')])
def test_pool_decode_only_falls_back_for_soundfile_errors(monkeypatch, error):
    from types import SimpleNamespace

    expected = np.arange(15, dtype='f4')
    calls = []

    def decode(*args):
        raise error

    def ffmpeg(*args, **kwargs):
        calls.append(1)
        return expected, 48000

    monkeypatch.setattr(audio, '_is_network_path', lambda path: True)
    monkeypatch.setattr(audio, 'resolve_ffmpeg', lambda: Path('ffmpeg'))
    monkeypatch.setattr(audio, 'load_audio_with_ffmpeg', ffmpeg)
    if isinstance(error, audio.SoundFileDecodeError):
        actual, rate = audio.load_audio_mono('network.aac', check_cancel=lambda: None, source_io=SimpleNamespace(decode=decode))
        assert actual is expected and rate == 48000
        assert calls == [1]
    else:
        with pytest.raises(type(error)) as caught:
            audio.load_audio_mono('network.wav', check_cancel=lambda: None, source_io=SimpleNamespace(decode=decode))
        assert caught.value is error
        assert not calls
