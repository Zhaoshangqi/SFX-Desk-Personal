import base64
import json
import sqlite3
from contextlib import closing

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import import_soundseeker
from sfx_model_kit.request_scheduler import METHOD_LANES
from test_desktop_store import fixture_store


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1kAAAAASUVORK5CYII=")


@pytest.fixture
def catalog(tmp_path):
    database = tmp_path / "catalog.db"
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
            CREATE TABLE libraries (id TEXT PRIMARY KEY, root_path TEXT);
            CREATE TABLE audio_files (id INTEGER PRIMARY KEY, library_id TEXT, path TEXT, available INTEGER);
            CREATE TABLE path_aliases (library_id TEXT, original_root TEXT, replacement_root TEXT);
        """)
    return database


def register(catalog, file_id, root, source, *, available=True):
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute("INSERT OR IGNORE INTO libraries VALUES (?,?)", (root.name, str(root)))
        db.execute("INSERT INTO audio_files VALUES (?,?,?,?)", (file_id, root.name, str(source), available))


def write(root, name, data=PNG):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def lookup(catalog, file_id):
    assert METHOD_LANES["package_cover"] == "thumbnail"
    service = DesktopService.__new__(DesktopService)
    service.database = catalog
    return service.dispatch("package_cover", {"file_id": file_id})


def test_uses_the_selected_pack_not_its_siblings_and_accepts_new_libraries(catalog, tmp_path):
    root = tmp_path / "Commercial Packs"
    dice = root / "Publisher" / "Articulated.Sounds.Dice"
    katana = root / "Publisher" / "KATANA"
    empty = root / "Publisher" / "No Cover"
    write(dice, "Articulated_Sounds_Dice_(Cover_Artwork).png")
    write(katana, "KATANA_image.png")
    write(empty, "screenshot.png")
    for file_id, package in enumerate((dice, katana, empty), 1):
        register(catalog, file_id, root, write(package, "wav/nested/hit.wav", b"audio"))
    assert lookup(catalog, 1) == {"packageName": dice.name, "src": "data:image/png;base64," + base64.b64encode(PNG).decode()}
    assert lookup(catalog, 2)["packageName"] == katana.name
    assert lookup(catalog, 3) is None

    new_pack = tmp_path / "Later Import"
    write(new_pack, "folder.png")
    register(catalog, 4, new_pack, write(new_pack, "wav/hit.wav", b"audio"))
    assert lookup(catalog, 4)["packageName"] == new_pack.name


def test_does_not_cross_library_root_or_use_invalid_or_ambiguous_art(catalog, tmp_path):
    write(tmp_path, "cover.png")
    root = tmp_path / "New Library"
    write(root, "cover.png", b"not a PNG")
    write(root, "unrelated.png")
    source = write(root, "wav/hit.wav", b"audio")
    register(catalog, 1, root, source)
    assert lookup(catalog, 1) is None
    write(root, "cover.png")
    write(root, "cover.webp", b"RIFF\x00\x00\x00\x00WEBP")
    assert lookup(catalog, 1) is None
    register(catalog, 2, root, source, available=False)
    assert lookup(catalog, 2) is None


def test_applies_existing_library_path_mapping(catalog, tmp_path):
    offline = tmp_path / "offline"
    online = tmp_path / "mapped"
    pack = online / "Lethal_Energies"
    write(pack, "Lethal Energies.png")
    write(pack, "wav/hit.wav", b"audio")
    register(catalog, 1, offline, offline / "Lethal_Energies" / "wav" / "hit.wav")
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute("INSERT INTO path_aliases VALUES (?,?,?)", (offline.name, str(offline), str(online)))
    assert lookup(catalog, 1)["packageName"] == pack.name


def test_new_soundseeker_import_resolves_original_art_without_index_changes(fixture_store, tmp_path):
    database, source = fixture_store
    root = tmp_path / "New Imports"
    pack = root / "Lethal_Energies"
    art = write(pack, "Lethal Energies.png")
    audio = write(pack, "Effects/metal.wav", b"audio")
    metadata = json.loads((source / "meta.json").read_text())
    metadata.update(active_source_path=str(root), source_path=str(root))
    (source / "meta.json").write_text(json.dumps(metadata))
    with closing(sqlite3.connect(source / "soundseeker.db")) as db, db:
        db.execute("UPDATE audio_files SET file_path=? WHERE file_name='metal.wav'", (str(audio),))
    import_soundseeker(database, database.parent, source, {"test": "fixture"})
    with closing(sqlite3.connect(database)) as db:
        asset = db.execute("SELECT id FROM audio_files WHERE path=?", (str(audio),)).fetchone()[0]
    before = database.read_bytes()
    assert lookup(database, asset)["packageName"] == pack.name
    assert database.read_bytes() == before
    assert art.read_bytes() == PNG
