import base64
import json
import sqlite3
import struct
import subprocess
import sys
import zlib
from collections import Counter
from contextlib import closing

import pytest

from sfx_model_kit.desktop_service import DesktopService
from sfx_model_kit.desktop_store import import_soundseeker
from sfx_model_kit import audio, isolated_process, package_cover as artwork
from sfx_model_kit.request_context import RequestCancelled, RequestContext, request_context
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


def lookup(catalog, file_id, **options):
    assert METHOD_LANES["package_cover"] == "thumbnail"
    return dispatch(catalog, "package_cover", file_id=file_id, **options)


def dispatch(catalog, method, **params):
    service = DesktopService.__new__(DesktopService)
    service.database = catalog
    return service.dispatch(method, params)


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


def test_batch_deduplicates_same_package_and_keeps_same_named_packages_distinct(catalog, tmp_path):
    root = tmp_path / "Catalog"
    left = root / "Publisher 1" / "Foley"
    right = root / "Publisher 2" / "Foley"
    for file_id, pack in ((1, left), (2, left), (3, right)):
        write(pack, "Foley.png")
        register(catalog, file_id, root, write(pack, f"wav/{file_id}.wav", b"audio"))
    register(catalog, 4, root, write(left, "wav/4.wav", b"audio"), available=False)
    before = catalog.read_bytes()

    result = dispatch(catalog, "package_covers", file_ids=[1, 2, 3, 4, 99, 1])
    left_id, right_id = result["byFile"]["1"], result["byFile"]["3"]
    assert left_id != right_id
    assert result == {"byFile": {"1": left_id, "2": left_id, "3": right_id, "4": None, "99": None},
                      "covers": {identifier: {"packageId": identifier, "packageName": "Foley",
                                             "libraryId": "Catalog", "pathPrefix": str(pack),
                                             "src": "data:image/png;base64," + base64.b64encode(PNG).decode()}
                                 for identifier, pack in ((left_id, left), (right_id, right))}}
    assert lookup(catalog, 2, include_package=True) == result["covers"][left_id]
    assert catalog.read_bytes() == before
    assert (left / "Foley.png").read_bytes() == PNG


def test_specific_route_owns_renamed_folder_in_indexed_coordinates(catalog, tmp_path):
    root = tmp_path / "Indexed Catalog"
    package = root / "Publisher" / "Indexed Pack"
    local = tmp_path / "Renamed On Disk"
    broad = tmp_path / "Broad Mapping"
    for mapped_pack in (local, broad / "Publisher" / "Indexed Pack"):
        write(mapped_pack, "Indexed Pack.png")
        write(mapped_pack, "wav/hit.wav", b"audio")
    register(catalog, 1, root, package / "wav" / "hit.wav")
    with closing(sqlite3.connect(catalog)) as db, db:
        db.executemany("INSERT INTO path_aliases VALUES (?,?,?)", [(root.name, str(root), str(broad)),
                                                                  (root.name, str(package), str(local))])
    cover = lookup(catalog, 1, include_package=True)
    assert (cover["libraryId"], cover["packageName"], cover["pathPrefix"]) == (root.name, package.name, str(package))
    assert lookup(catalog, 1) == {"packageName": package.name, "src": cover["src"]}

    # A route beginning inside the pack cannot prove where the pack lives on disk.
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute("UPDATE path_aliases SET original_root=?, replacement_root=? WHERE original_root=?",
                   (str(package / "wav"), str(local / "wav"), str(package)))
    assert lookup(catalog, 1, include_package=True) is None


def test_route_above_library_preserves_the_indexed_library_boundary(catalog, tmp_path):
    root = tmp_path / "Offline" / "Library"
    source_root = tmp_path / "Online"
    pack = root / "Weather"
    write(source_root / "Library" / "Weather", "Weather.png")
    write(source_root / "Library" / "Weather", "hit.wav", b"audio")
    register(catalog, 1, root, pack / "hit.wav")
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute("INSERT INTO path_aliases VALUES (?,?,?)", (root.name, str(root.parent), str(source_root)))
    assert lookup(catalog, 1, include_package=True)["pathPrefix"] == str(pack)


def test_batch_rejects_ambiguous_routes_and_does_not_inherit_catalog_art(catalog, tmp_path):
    root = tmp_path / "Catalog"
    write(root, "cover.png")
    register(catalog, 1, root, write(root / "Publisher" / "No Artwork", "wav/hit.wav", b"audio"))
    register(catalog, 2, root, root / "Ambiguous" / "hit.wav")
    for mapped in (tmp_path / "Mapping 1", tmp_path / "Mapping 2"):
        write(mapped, "Ambiguous.png")
        write(mapped, "hit.wav", b"audio")
        with closing(sqlite3.connect(catalog)) as db, db:
            db.execute("INSERT INTO path_aliases VALUES (?,?,?)", (root.name, str(root / "Ambiguous"), str(mapped)))
    result = dispatch(catalog, "package_covers", file_ids=[1, 2])
    assert result == {"byFile": {"1": None, "2": None}, "covers": {}}


@pytest.mark.parametrize("file_ids", [None, "1", {"1": 1}, [True], [1.0], ["1"], [0], [-1],
                                       [9_007_199_254_740_992], [1] * 65])
def test_batch_rejects_invalid_ids_and_raw_count_even_with_duplicates(catalog, file_ids):
    with pytest.raises(ValueError, match="file_ids"):
        dispatch(catalog, "package_covers", file_ids=file_ids)


def test_empty_batch_is_valid(catalog):
    assert dispatch(catalog, "package_covers", file_ids=[]) == {"byFile": {}, "covers": {}}


def test_batch_does_not_coalesce_conflicting_physical_origins(catalog, tmp_path):
    root = tmp_path / "Catalog"
    pack = root / "Pack"
    alternate = tmp_path / "Alternate"
    write(pack, "Pack.png")
    write(alternate, "Pack.png")
    register(catalog, 1, root, write(pack, "wav/a.wav", b"audio"))
    write(alternate, "wav/b.wav", b"audio")
    register(catalog, 2, root, pack / "wav/b.wav")
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute("INSERT INTO path_aliases VALUES (?,?,?)", (root.name, str(pack), str(alternate)))
    assert artwork._resolve_batch(catalog, [1, 2]) == {"byFile": {"1": None, "2": None}, "covers": {}}


def test_batch_does_not_inherit_publisher_named_art_across_an_unproven_branch(catalog, tmp_path):
    root = tmp_path / "Catalog"
    publisher = root / "Publisher"
    write(publisher, "Publisher.png")
    register(catalog, 1, root, write(publisher / "Pack Without Art", "wav/a.wav", b"audio"))
    assert artwork._resolve_batch(catalog, [1]) == {"byFile": {"1": None}, "covers": {}}


def test_batch_associates_named_art_across_the_matching_pack_wrapper(catalog, tmp_path):
    root = tmp_path / "Catalog"
    package = root / "Articulated.Sounds.Dice"
    wrapper = package / "Articulated_Sounds_Dice_(PACK)"
    write(package, "Articulated_Sounds_Dice_(Cover_Artwork).png")
    register(catalog, 1, root, write(wrapper, "DICE Electronic A, Roll, v1.wav", b"audio"))
    register(catalog, 2, root, write(wrapper, "nested/DICE Electronic A, Roll, v2.wav", b"audio"))

    batch = dispatch(catalog, "package_covers", file_ids=[1, 2])
    package_id = batch["byFile"]["1"]
    assert package_id is not None
    assert batch == {"byFile": {"1": package_id, "2": package_id}, "covers": {package_id: {
        "packageId": package_id, "packageName": package.name, "libraryId": root.name,
        "pathPrefix": str(package), "src": "data:image/png;base64," + base64.b64encode(PNG).decode(),
    }}}


@pytest.mark.parametrize(("branch", "image"), [
    ("Exact_Pack_(PACK)", "cover.png"),
    ("Other_Pack_(PACK)", "Exact_Pack_(Cover_Artwork).png"),
    ("Exact_Pack_Unrelated", "Exact_Pack_(Cover_Artwork).png"),
])
def test_pack_wrapper_needs_both_name_matches(catalog, tmp_path, branch, image):
    root = tmp_path / "Catalog"
    package = root / "Exact.Pack"
    write(package, image)
    register(catalog, 1, root, write(package / branch, "hit.wav", b"audio"))
    assert artwork._resolve_batch(catalog, [1]) == {"byFile": {"1": None}, "covers": {}}


@pytest.mark.parametrize(
    "title,audio_folder,art_subfolder,art_file",
    [
        ("Water", "1. Water", "", "Water_Flat.png"),
        ("Hard Surface", "1. Hard Surface - By A. Designer", "Hard Surface", "Hard Surface - Box Flat.png"),
        ("Robots 2", "1. Robots 2", "Robots 2 Artwork", "Publisher - Robots 2 - Box Art.png"),
    ],
)
def test_numbered_package_uses_its_own_artwork(catalog, tmp_path, title, audio_folder, art_subfolder, art_file):
    root = tmp_path / "Library"
    pack = root / f"Publisher - {title}"
    art = pack / "2. Artwork"
    write(art / art_subfolder, art_file)
    write(art / "Wallpapers", f"{title}.png")
    write(art, f"{title} - Desktop Banner.png")
    sources = [write(pack, f"{audio_folder}/{group}/hit.wav", b"audio") for group in ("Custom", "Source")]
    for file_id, source in enumerate(sources, 1):
        register(catalog, file_id, root, source)
    response = dispatch(catalog, "package_covers", file_ids=[1, 2])
    package_id = response["byFile"]["1"]
    assert package_id is not None and response["byFile"]["2"] == package_id
    cover = response["covers"][package_id]
    assert cover["pathPrefix"] == str(pack)
    assert cover["src"].endswith(base64.b64encode(PNG).decode())


def test_numbered_package_uses_bounded_published_variant(catalog, tmp_path, monkeypatch):
    root = tmp_path / "Library"
    pack = root / "Publisher - Water"
    write(pack, "2. Artwork/Water - Box Art - Flat.png", PNG + bytes(len(PNG)))
    write(pack, "2. Artwork/Water - Thumbnail.png")
    register(catalog, 1, root, write(pack, "1. Water/Misc/Hit.wav", b"audio"))
    monkeypatch.setattr(artwork, "_MAX_IMAGE_BYTES", len(PNG))
    response = artwork._resolve_batch(catalog, [1])
    assert response["covers"][response["byFile"]["1"]]["src"].endswith(base64.b64encode(PNG).decode())


@pytest.mark.parametrize(
    "audio_folder,art_dir,images",
    [
        ("1. Another Pack", "2. Artwork", ("Water_Flat.png",)),
        ("1. Water", "4. Wallpapers", ("Water_Flat.png",)),
        ("1. Water", "2. Artwork/Other Pack", ("Water_Flat.png",)),
        ("1. Water", "2. Artwork", ("Publisher - Other Pack - Box Art.png", "Water - Banner.png")),
        ("1. Water", "2. Artwork", ("Water_Flat.png", "Publisher - Water - Flat.png")),
    ],
)
def test_numbered_artwork_does_not_guess_or_cross_pack(catalog, tmp_path, audio_folder, art_dir, images):
    root = tmp_path / "Library"
    pack = root / "Publisher - Water"
    for name in images:
        write(pack / art_dir, name)
    register(catalog, 1, root, write(pack, f"{audio_folder}/Misc/Hit.wav", b"audio"))
    assert lookup(catalog, 1) is None


def test_grouped_pack_shares_exact_art_across_construction_and_designed(catalog, tmp_path):
    root = tmp_path / "Library"
    pack = root / "Publisher" / "Sample Collection"
    intended = PNG + b"source artwork"
    write(pack, "Sample_Collection.png", intended)
    write(pack, "cover.png", PNG + b"unqualified cover")
    for file_id, branch in enumerate(("Construction Kit", "Designed Effects"), 1):
        register(catalog, file_id, root, write(pack, f"{branch}/Nested/Hit.wav", b"audio"))
    result = dispatch(catalog, "package_covers", file_ids=[1, 2])
    package_id = result["byFile"]["1"]
    assert package_id is not None and result["byFile"]["2"] == package_id
    assert set(result["covers"]) == {package_id}
    cover = result["covers"][package_id]
    assert cover["pathPrefix"] == str(pack)
    assert cover["src"].endswith(base64.b64encode(intended).decode())


@pytest.mark.parametrize(
    "source_branch,second_branch,art_files",
    [
        ("Construction Kit", "Downloads", ("Sample Collection.png",)),
        ("Other Audio", "Designed Sounds", ("Sample Collection.png",)),
        ("Construction Kit", "Designed Sounds", ("cover.png",)),
        ("Construction Kit", "Designed Sounds", ("Sample Collection.png", "Sample Collection - Cover.png")),
    ],
)
def test_grouped_pack_does_not_inherit_unproven_or_ambiguous_art(
    catalog, tmp_path, source_branch, second_branch, art_files,
):
    root = tmp_path / "Library"
    pack = root / "Publisher" / "Sample Collection"
    for art in art_files:
        write(pack, art)
    write(pack, f"{second_branch}/subfolder/unindexed.wav", b"audio")
    register(catalog, 1, root, write(pack, f"{source_branch}/subfolder/hit.wav", b"audio"))
    assert lookup(catalog, 1) is None


def test_batch_scans_each_folder_and_reads_each_package_art_once(catalog, tmp_path, monkeypatch):
    pack = tmp_path / "Catalog" / "Pack"
    for file_id in (1, 2, 3):
        register(catalog, file_id, pack.parent, write(pack, f"wav/{file_id}.wav", b"audio"))
    write(pack, "Pack.png")
    scans, reads = Counter(), Counter()
    scan, image_src = artwork._Resolver._scan, artwork._image_src

    def count_scan(resolver, folder):
        scans[folder.name] += 1
        return scan(resolver, folder)

    def count_read(path, kind):
        reads[path.name] += 1
        return image_src(path, kind)

    monkeypatch.setattr(artwork._Resolver, "_scan", count_scan)
    monkeypatch.setattr(artwork, "_image_src", count_read)
    assert len(artwork._resolve_batch(catalog, [1, 2, 3])["covers"]) == 1
    assert scans == {"Pack": 1, "wav": 1}
    assert reads == {"Pack.png": 1}


def test_folder_budget_does_not_use_a_partial_directory_scan(catalog, tmp_path, monkeypatch):
    pack = tmp_path / "Pack"
    register(catalog, 1, pack, write(pack, "hit.wav", b"audio"))
    write(pack, "Pack.png")
    write(pack, "readme.txt", b"text")
    monkeypatch.setattr(artwork, "_MAX_FOLDER_ENTRIES", 2)
    assert artwork._resolve_batch(catalog, [1]) == {"byFile": {"1": None}, "covers": {}}


def test_response_budget_omits_whole_entries_and_keeps_deduplication(catalog, tmp_path, monkeypatch):
    root = tmp_path / "Catalog"
    for file_id, pack in ((1, root / "Pack 1"), (2, root / "Pack 1"), (3, root / "Pack 2")):
        register(catalog, file_id, root, write(pack, f"{file_id}.wav", b"audio"))
        write(pack, "cover.png")
    one_package = artwork._resolve_batch(catalog, [1, 2, 99])
    cap = len(json.dumps(one_package, separators=(",", ":")).encode()) + 32
    monkeypatch.setattr(artwork, "_MAX_RESPONSE_BYTES", cap)
    result = artwork._resolve_batch(catalog, [1, 2, 3])
    assert result["byFile"] == {"1": one_package["byFile"]["1"], "2": one_package["byFile"]["2"], "3": None}
    assert result["covers"] == one_package["covers"]
    assert len(json.dumps(result, separators=(",", ":")).encode()) <= cap


def test_resolver_deadline_returns_nulls(catalog, monkeypatch):
    monkeypatch.setattr(isolated_process, "isolated_command",
                        lambda *args: [sys.executable, "-B", "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(artwork, "_RESOLVER_TIMEOUT", .1)
    assert dispatch(catalog, "package_covers", file_ids=[1, 2]) == {"byFile": {"1": None, "2": None}, "covers": {}}


def test_resolver_does_not_swallow_cancellation(catalog, monkeypatch):
    context = RequestContext()

    def cancelled_during_probe(*args):
        context.cancel()
        return [sys.executable, "-B", "-c", "import time; time.sleep(30)"]

    monkeypatch.setattr(isolated_process, "isolated_command", cancelled_during_probe)
    with request_context(context), pytest.raises(RequestCancelled):
        dispatch(catalog, "package_covers", file_ids=[1])


def make_png(width, height, *, pixel_data=None):
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    if pixel_data is None:
        pixel_data = (b"\x00" + b"\x10\x80\x40\xc0" * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixel_data)) + chunk(b"IEND", b""))


@pytest.fixture
def ffmpeg():
    binary = audio.resolve_ffmpeg()
    if not binary or binary.stat().st_size < 1024:
        pytest.skip("Packaged FFmpeg binary is not available to this interpreter")
    return binary


@pytest.mark.parametrize(("suffix", "codec"), [("png", None), ("jpg", "mjpeg"), ("webp", "libwebp")])
def test_thumbnail_is_deterministic_and_preserves_indexed_package_and_aspect(catalog, tmp_path, ffmpeg, suffix, codec):
    pack = tmp_path / "Pack"
    original = make_png(192, 80)
    if codec:
        original = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "png_pipe", "-i", "pipe:0",
             "-frames:v", "1", "-c:v", codec, "-f", "image2pipe", "pipe:1"],
            input=original, capture_output=True, check=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    art = write(pack, f"Pack.{suffix}", original)
    register(catalog, 1, pack, write(pack, "wav/hit.wav", b"audio"))
    before = catalog.read_bytes()
    full = dispatch(catalog, "package_covers", file_ids=[1])
    package_id = full["byFile"]["1"]
    result = dispatch(catalog, "package_covers", file_ids=[1], thumbnail=True)
    thumb = result["covers"][package_id]
    assert result["byFile"] == full["byFile"]
    assert {**thumb, "src": full["covers"][package_id]["src"]} == full["covers"][package_id]
    assert base64.b64decode(full["covers"][package_id]["src"].split(",", 1)[1]) == original
    assert thumb["src"].startswith("data:image/png;base64,")
    payload = base64.b64decode(thumb["src"].split(",", 1)[1])
    assert len(payload) <= 48 * 1024
    assert struct.unpack(">II", payload[16:24]) == (96, 40)
    assert result == dispatch(catalog, "package_covers", file_ids=[1], thumbnail=True)
    assert dispatch(catalog, "package_covers", file_ids=[1], thumbnail=False) == full
    assert catalog.read_bytes() == before
    assert art.read_bytes() == original


@pytest.mark.parametrize("thumbnail", [None, "true", 1, 0, [], {}])
def test_thumbnail_option_is_a_strict_boolean(catalog, thumbnail):
    with pytest.raises(ValueError, match="thumbnail"):
        dispatch(catalog, "package_covers", file_ids=[], thumbnail=thumbnail)


def test_thumbnail_rejects_malformed_and_over_limit_pixel_counts(catalog, tmp_path, ffmpeg):
    pack = tmp_path / "Pack"
    register(catalog, 1, pack, write(pack, "hit.wav", b"audio"))
    for payload in (b"\x89PNG\r\n\x1a\ninvalid", make_png(8192, 8192, pixel_data=b"\x00")):
        write(pack, "cover.png", payload)
        assert dispatch(catalog, "package_covers", file_ids=[1], thumbnail=True) == {"byFile": {"1": None}, "covers": {}}


def test_missing_thumbnail_decoder_does_not_return_original(catalog, tmp_path, monkeypatch):
    pack = tmp_path / "Pack"
    register(catalog, 1, pack, write(pack, "hit.wav", b"audio"))
    write(pack, "cover.png", make_png(192, 80))
    monkeypatch.setattr(audio, "resolve_ffmpeg", lambda: None)
    assert dispatch(catalog, "package_covers", file_ids=[1], thumbnail=True) == {"byFile": {"1": None}, "covers": {}}
