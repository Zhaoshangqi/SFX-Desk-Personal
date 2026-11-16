import json
import shutil
import subprocess
from pathlib import Path

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import connect, rebase_managed_generations, _relocated_generation_paths
from sfx_model_kit.index_compaction import compact_library
from sfx_model_kit.library_removal import cleanup_receipts, retry_cleanup
from test_profile_index_relocation import profile


@pytest.fixture
def compacted_profile(profile):
    original = profile / 'libraries/library-a/generations/generation-a'
    second = original.with_name('generation-b')
    shutil.copytree(original, second)
    with connect(profile / 'app.sqlite3') as connection:
        connection.execute("INSERT INTO vector_generations SELECT 'generation-b',library_id,embedding_space_id,dimension,state,row_count,?,?,created_at,activated_at FROM vector_generations WHERE id='generation-a'",
                           (str(second / 'vectors.bin'), str(second / 'local_ids.json')))
        connection.execute("DELETE FROM vector_rows WHERE generation_id='generation-a' AND file_id=2")
        connection.execute("INSERT INTO vector_rows VALUES('generation-b',1,2)")
    assert compact_library(profile / 'app.sqlite3', profile, 'library-a', min_generations=2)['state'] == 'completed'
    return profile


def snapshot(root):
    return {path.relative_to(root): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob('*') if path.is_file()}


def assert_no_receipts(root):
    with connect(root / 'app.sqlite3') as connection:
        assert connection.execute("SELECT count(*) FROM app_settings WHERE key GLOB 'removed_library_cleanup:*'").fetchone()[0] == 0


@pytest.mark.parametrize('separator', ['/', '\\'])
@pytest.mark.parametrize('traversal_field', [None, 'matrix', 'ids'])
def test_shared_path_validator_handles_root_case_without_normalizing_traversal(tmp_path, separator, traversal_field):
    original = str(tmp_path / 'Original Data')
    roots = {'matrix': original.upper(), 'ids': original.lower()}
    if traversal_field is not None:
        roots[traversal_field] += separator + 'outside' + separator + '..'
    tail = separator.join(('libraries', 'library-a', 'generations', 'generation-a'))
    matrix = roots['matrix'] + separator + tail + separator + 'vectors.bin'
    ids = roots['ids'] + separator + tail + separator + 'local_ids.json'
    destination = tmp_path / 'new data'
    result = _relocated_generation_paths(destination, 'library-a', 'generation-a', matrix, ids)
    if traversal_field is None:
        directory = destination / 'libraries/library-a/generations/generation-a'
        assert result == (directory / 'vectors.bin', directory / 'local_ids.json')
    else:
        assert result is None


@pytest.mark.parametrize('old_exists', [True, False])
def test_moved_active_and_retired_generations_remove_and_retry(compacted_profile, tmp_path, monkeypatch, old_exists):
    original = compacted_profile
    before = snapshot(original)
    sources = tmp_path / 'source audio'
    source_before = snapshot(sources)
    destination = tmp_path / 'moved data'
    shutil.copytree(original, destination)
    if not old_exists:
        retained = tmp_path / 'retained original'
        assert retained.resolve().is_relative_to(tmp_path.resolve())
        original.rename(retained)
        original = retained
    service = DesktopService(destination, tmp_path / 'unused-models')
    try:
        with connect(service.database) as connection:
            generations = connection.execute('SELECT * FROM vector_generations').fetchall()
        assert sorted(row['state'] for row in generations) == ['active', 'retired', 'retired']
        assert all(Path(row['matrix_path']).is_relative_to(destination) for row in generations)
        locked_path = destination / 'libraries/library-a/generations/generation-a/local_ids.json'
        unlink = Path.unlink

        def locked(path, *args, **kwargs):
            if path == locked_path:
                raise PermissionError('synthetic lock')
            return unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, 'unlink', locked)
            result = service.remove_library(library_id='library-a')
        assert result['removed'] and result['cleanupWarnings']
        assert locked_path.exists()
        assert not locked_path.with_name('vectors.bin').exists()
        assert retry_cleanup(service.database, destination) == []
        assert retry_cleanup(service.database, destination) == []
        assert_no_receipts(destination)
        assert not list((destination / 'libraries').rglob('*.bin'))
    finally:
        service.close()
    assert snapshot(original) == before
    assert snapshot(sources) == source_before


def test_pending_partial_cleanup_survives_data_move(compacted_profile, tmp_path, monkeypatch):
    service = DesktopService(compacted_profile, tmp_path / 'unused-models')
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path.name == 'local_ids.json':
            raise PermissionError('synthetic lock')
        return unlink(path, *args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, 'unlink', locked)
            assert service.remove_library(library_id='library-a')['cleanupWarnings']
    finally:
        service.close()
    before = snapshot(compacted_profile)
    source_before = snapshot(tmp_path / 'source audio')
    destination = tmp_path / 'moved pending cleanup'
    shutil.copytree(compacted_profile, destination)
    assert retry_cleanup(destination / 'app.sqlite3', destination) == []
    assert_no_receipts(destination)
    assert not list((destination / 'libraries').rglob('local_ids.json'))
    assert snapshot(compacted_profile) == before
    assert snapshot(tmp_path / 'source audio') == source_before


@pytest.mark.parametrize('damage', ['traversal', 'mixed_roots', 'wrong_library', 'reserved_id', 'owned_generation', 'owned_path', 'junction', 'symlink'])
def test_migrated_receipt_rejects_unsafe_targets(profile, tmp_path, damage):
    destination = tmp_path / 'moved unsafe data'
    shutil.copytree(profile, destination)
    database = destination / 'app.sqlite3'
    with connect(database) as connection:
        generation = dict(connection.execute('SELECT * FROM vector_generations').fetchone())
        connection.execute("DELETE FROM libraries WHERE id='library-a'")
        if damage in ('owned_generation', 'owned_path'):
            connection.execute("INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES('other','Other','unused','now','now')")
            owner_id = generation['id'] if damage == 'owned_generation' else 'other-generation'
            owner_matrix = destination / 'libraries/library-a/generations/generation-a/vectors.bin'
            connection.execute("INSERT INTO vector_generations(id,library_id,embedding_space_id,dimension,state,row_count,matrix_path,ids_path,created_at) VALUES(?,'other','clap-lora-v3',512,'active',2,?,?,'now')",
                               (owner_id, str(owner_matrix), str(owner_matrix.with_name('local_ids.json'))))
        elif damage == 'traversal':
            generation['matrix_path'] = str(profile) + '/outside/../libraries/library-a/generations/generation-a/vectors.bin'
        elif damage == 'mixed_roots':
            generation['ids_path'] = str(destination / 'libraries/library-a/generations/generation-a/local_ids.json')
        elif damage == 'wrong_library':
            generation['matrix_path'] = generation['matrix_path'].replace('library-a', 'other')
        elif damage == 'reserved_id':
            generation['id'] = 'CON'
        connection.execute('INSERT INTO app_settings VALUES(?,?,?)',
                           ('removed_library_cleanup:test', cleanup_receipts('library-a', [generation])[0], 'now'))
    directory = destination / 'libraries/library-a/generations/generation-a'
    target = tmp_path / 'foreign generation'
    if damage == 'junction':
        assert target.resolve().is_relative_to(tmp_path.resolve())
        directory.rename(target)
        result = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(directory), str(target)], capture_output=True)
        assert result.returncode == 0, result.stderr
    protected = target if damage == 'junction' else directory
    if damage == 'symlink':
        matrix = directory / 'vectors.bin'
        matrix.unlink()
        try:
            matrix.symlink_to(profile / 'libraries/library-a/generations/generation-a/vectors.bin')
        except OSError as error:
            pytest.skip(f'File symlinks unavailable: {error}')
    before = snapshot(protected)
    original_before = snapshot(profile)
    try:
        assert retry_cleanup(database, destination)
        assert snapshot(protected) == before
        assert snapshot(profile) == original_before
        with connect(database) as connection:
            assert connection.execute("SELECT 1 FROM app_settings WHERE key='removed_library_cleanup:test'").fetchone()
    finally:
        if damage == 'junction':
            directory.rmdir()


@pytest.mark.parametrize('damage', ['matrix_size', 'ids_mapping', 'manifest_owner'])
def test_retired_relocation_validates_local_files_atomically(compacted_profile, tmp_path, damage):
    destination = tmp_path / 'invalid retired data'
    shutil.copytree(compacted_profile, destination)
    database = destination / 'app.sqlite3'
    directory = destination / 'libraries/library-a/generations/generation-a'
    if damage == 'matrix_size':
        (directory / 'vectors.bin').write_bytes(b'broken')
    elif damage == 'ids_mapping':
        (directory / 'local_ids.json').write_text('[2, 1]')
    else:
        manifest = json.loads((directory / 'manifest.json').read_text())
        manifest['libraryId'] = 'other'
        (directory / 'manifest.json').write_text(json.dumps(manifest))
    with connect(database) as connection:
        before = [tuple(row) for row in connection.execute('SELECT * FROM vector_generations ORDER BY id')]
    originals = snapshot(compacted_profile)
    with pytest.raises(ValueError, match='Cannot relocate managed vector generation generation-a'):
        rebase_managed_generations(database, destination)
    with connect(database) as connection:
        assert [tuple(row) for row in connection.execute('SELECT * FROM vector_generations ORDER BY id')] == before
    assert snapshot(compacted_profile) == originals
