import builtins
from pathlib import Path

import pytest

from sfx_model_kit.prepared_batches import directory_batches


@pytest.mark.parametrize('name', ['__MACOSX', '__macosx', '__MacOsX'])
def test_reserved_directory_names(name):
    from sfx_model_kit.audio_discovery import is_reserved_audio_directory

    assert is_reserved_audio_directory(name)


@pytest.mark.parametrize('name', ['audio', '__MACOSX_backup', 'my__MACOSX', '._audio'])
def test_other_directory_names_are_not_reserved(name):
    from sfx_model_kit.audio_discovery import is_reserved_audio_directory

    assert not is_reserved_audio_directory(name)


@pytest.mark.parametrize('name', ['._hit.wav', '._hit.WAV', '._', '._no_extension'])
def test_sidecar_prefix_is_reserved_independent_of_extension(name):
    from sfx_model_kit.audio_discovery import is_reserved_audio_filename

    assert is_reserved_audio_filename(name)


@pytest.mark.parametrize('name', ['hit.wav', '.hit.wav', '_hit.wav', 'hit._take.wav'])
def test_non_sidecar_filenames_are_preserved(name):
    from sfx_model_kit.audio_discovery import is_reserved_audio_filename

    assert not is_reserved_audio_filename(name)


@pytest.mark.parametrize(('header', 'expected'), [
    (b'\x00\x05\x16\x07', True),
    (b'\x00\x05\x16\x07\x00\x02\x00\x00', True),
    (b'\x00\x05\x16\x00', False),
    (b'\x07\x16\x05\x00', False),
    (b'RIFF\x00\x00\x00\x00WAVE', False),
    (b'', False),
    (b'\x00\x05\x16', False),
])
def test_appledouble_magic_uses_existing_header_bytes(header, expected):
    from sfx_model_kit.audio_discovery import has_appledouble_magic

    assert has_appledouble_magic(header) is expected


def test_directory_batches_prunes_reserved_entries_without_opening_files(tmp_path, monkeypatch):
    files = [
        'hit.WAV', '.hidden.wav', 'hit._take.wav', '._hit.wav',
        'nested/._hit.wav', 'nested/real.wav', 'nested/readme.txt',
        '__MACOSX/._hit.wav', '__MACOSX/real.wav',
        'nested/__macosx/deep/real.wav', '__MACOSX_backup/real.wav',
    ]
    for relative in files:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'RIFF\x00\x00\x00\x00WAVE')
    visited = []
    original_walk = __import__('os').walk

    def recording_walk(*args, **kwargs):
        for entry in original_walk(*args, **kwargs):
            visited.append(Path(entry[0]).relative_to(tmp_path).as_posix())
            yield entry

    def forbid_open(*args, **kwargs):
        pytest.fail('Discovery must not open audio or sidecar files')

    monkeypatch.setattr('sfx_model_kit.prepared_batches.os.walk', recording_walk)
    monkeypatch.setattr(builtins, 'open', forbid_open)
    monkeypatch.setattr(Path, 'open', forbid_open)
    errors = []
    batches = list(directory_batches(tmp_path, {'.wav'}, errors, lambda: None, 2))

    assert {path.relative_to(tmp_path).as_posix() for batch in batches for path in batch} == {
        'hit.WAV', '.hidden.wav', 'hit._take.wav', 'nested/real.wav',
        '__MACOSX_backup/real.wav',
    }
    assert all(len(batch) <= 2 for batch in batches)
    assert not any('__macosx' in parent.casefold().split('/') for parent in visited)
    assert errors == []


def test_explicit_macosx_root_is_excluded(tmp_path):
    root = tmp_path / '__MACOSX' / 'nested'
    root.mkdir(parents=True)
    (root / 'hit.wav').touch()

    assert list(directory_batches(root, {'.wav'}, [], lambda: None)) == []
