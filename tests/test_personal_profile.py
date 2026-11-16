import json
import sqlite3
from contextlib import closing
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare_personal_profile import prepare_profile, readonly_ownership


@pytest.fixture
def profile(tmp_path):
    source = tmp_path / "old" / "data"
    source.mkdir(parents=True)
    for name in (".desktop-owner.lock", ".worker-owner.lock"):
        (source / name).write_text("old owner", encoding="utf-8")
    generation = source / "libraries" / "library" / "generations" / "generation"
    generation.mkdir(parents=True)
    (generation / "vectors.bin").write_bytes(b"owned vectors")
    (generation / "local_ids.json").write_text("[1]", encoding="utf-8")
    with closing(sqlite3.connect(source / "app.sqlite3")) as connection, connection:
        connection.executescript("CREATE TABLE vector_generations(id TEXT,matrix_path TEXT,ids_path TEXT); CREATE TABLE audio_files(id INTEGER,path TEXT); CREATE TABLE preview_cache(proxy_path TEXT);")
        connection.execute("INSERT INTO vector_generations VALUES(?,?,?)", ("generation", str(generation / "vectors.bin"), str(generation / "local_ids.json")))
        connection.execute("INSERT INTO audio_files VALUES(1,?)", (r"Z:\source\door.wav",))
        connection.execute("INSERT INTO preview_cache VALUES(?)", (str(source / "cache" / "preview.wav"),))
    with closing(sqlite3.connect(source / "search-tree.sqlite3")) as connection, connection:
        connection.execute("CREATE TABLE history(query TEXT)")
        connection.execute("INSERT INTO history VALUES('门')")
    (source / "exports").mkdir()
    (source / "exports" / "door.wav").write_bytes(b"user export")
    (source / "cache").mkdir()
    (source / "cache" / "preview.wav").write_bytes(b"preview")
    return source, tmp_path / "personal-data" / "default"


def test_profile_copy_preserves_source_history_exports_and_only_remaps_owned_paths(profile):
    source, destination = profile
    original = {str(path.relative_to(source)): path.read_bytes() for path in source.rglob("*") if path.is_file()}
    report = prepare_profile(source, destination)
    assert report["status"] == "ready"
    assert original == {str(path.relative_to(source)): path.read_bytes() for path in source.rglob("*") if path.is_file()}
    assert (destination / "exports" / "door.wav").read_bytes() == b"user export"
    assert not (destination / ".desktop-owner.lock").exists()
    with sqlite3.connect(destination / "app.sqlite3") as connection:
        row = connection.execute("SELECT matrix_path,ids_path FROM vector_generations").fetchone()
        assert all(Path(value).is_relative_to(destination) and Path(value).is_file() for value in row)
        assert connection.execute("SELECT path FROM audio_files").fetchone()[0] == r"Z:\source\door.wav"
        assert connection.execute("SELECT proxy_path FROM preview_cache").fetchone()[0] == str(destination / "cache" / "preview.wav")
    with sqlite3.connect(destination / "search-tree.sqlite3") as connection:
        assert connection.execute("SELECT query FROM history").fetchone()[0] == "门"
    assert json.loads((destination / "profile-copy-report.json").read_text(encoding="utf-8"))["status"] == "ready"


@pytest.mark.parametrize("target", ["same", "nested", "existing"])
def test_profile_copy_never_overwrites_or_copies_into_source(profile, target):
    source, destination = profile
    if target == "same":
        destination = source
    elif target == "nested":
        destination = source / "new"
    else:
        destination.mkdir(parents=True)
    with pytest.raises((ValueError, FileExistsError)):
        prepare_profile(source, destination)


def test_readonly_ownership_prevents_writer_without_changing_lease(profile):
    source, _ = profile
    with readonly_ownership(source):
        with pytest.raises(PermissionError):
            (source / ".desktop-owner.lock").open("r+")
    assert (source / ".desktop-owner.lock").read_text(encoding="utf-8") == "old owner"
