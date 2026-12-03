from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from sfx_model_kit import library_health


@pytest.fixture
def catalog(tmp_path):
    db = tmp_path / "index.sqlite3"
    root = tmp_path / "registered"
    root.mkdir()
    schema = Path(library_health.__file__).parent
    with closing(sqlite3.connect(db)) as connection, connection:
        schema_text = "\n".join((schema / name).read_text(encoding="utf-8")
                                for name in ("desktop_initial_schema.sql", "desktop_schema.sql"))
        connection.executescript("BEGIN;\n" + schema_text + "\nCOMMIT;")
        connection.executemany(
            "INSERT INTO libraries(id,name,root_path,created_at,updated_at) VALUES(?,?,?,?,?)",
            [("one", "Library One", str(root), "", ""),
             ("two", "Other Library", str(tmp_path / "other"), "", "")],
        )
    return db, root


def add_file(db, path, *, library="one", size=4, duration=140, available=1):
    with closing(sqlite3.connect(db)) as connection, connection:
        file_id = connection.execute(
            "INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,"
            "modified_ns,available,created_at) VALUES(?,?,?,?,?,?,?,0,?,'')",
            (library, str(path), path.name, path.stem, path.suffix, str(path.parent), size, available),
        ).lastrowid
        connection.execute("INSERT INTO audio_details(file_id,duration_ms) VALUES(?,?)", (file_id, duration))
    return file_id


def add_alias(db, source, destination, library="one"):
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("INSERT INTO path_aliases VALUES(?,?,?)", (library, str(source), str(destination)))


def test_offline_root_is_not_a_missing_file(catalog):
    db, root = catalog
    add_file(db, root / "unavailable.wav", available=0)
    root.rmdir()
    report = library_health.library_health(db, "one")
    assert report["root"]["status"] == "offline"
    assert report["counts"] == {"original": 0, "remapped": 0, "missing": 0, "inconclusive": 1}


def test_routes_match_playback_order_and_fall_back(catalog, tmp_path):
    from sfx_model_kit.source_path import read_routes, resolve_source

    db, root = catalog
    broad, specific, foreign = (tmp_path / name for name in ("broad", "specific", "foreign"))
    for directory in (root / "sub", broad / "sub", specific, foreign):
        directory.mkdir(parents=True)
    for directory, names in ((root / "sub", ("original.wav",)),
                             (broad / "sub", ("best.wav", "fallback.wav")),
                             (specific, ("original.wav", "best.wav")), (foreign, ("missing.wav",))):
        for name in names:
            (directory / name).write_bytes(b"test")
    ids = [add_file(db, root / "sub" / f"{label}.wav", available=0)
           for label in ("original", "best", "fallback")]
    add_file(db, root / "missing.wav")
    add_alias(db, root, broad)
    add_alias(db, root / "sub", specific)
    add_alias(db, root, foreign, library="two")

    report = library_health.library_health(db, "one")
    rows = report["rows"]
    assert [row["status"] for row in rows] == ["original", "remapped", "remapped", "missing"]
    with closing(sqlite3.connect(db)) as connection:
        assert [row["resolved_path"] for row in rows[:3]] == [
            str(resolve_source(read_routes(connection, file_id))) for file_id in ids
        ]


def test_offline_root_can_report_a_verified_mapping(catalog, tmp_path):
    db, root = catalog
    add_file(db, root / "found.wav")
    root.rmdir()
    target = tmp_path / "mapped"
    target.mkdir()
    (target / "found.wav").write_bytes(b"test")
    add_alias(db, root, target)
    report = library_health.library_health(db, "one")
    assert report["root"]["status"] == "offline"
    assert report["rows"][0]["status"] == "remapped"


def test_inaccessible_root_is_inconclusive_and_not_used_to_mark_missing(catalog, monkeypatch):
    db, root = catalog
    add_file(db, root / "file.wav")
    original_stat = Path.stat

    def deny_root(path, *args, **kwargs):
        if path == root:
            raise PermissionError("Denied synthetic root")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", deny_root)
    report = library_health.library_health(db, "one")
    assert report["root"]["status"] == "inconclusive"
    assert report["rows"][0]["status"] == "inconclusive"


def test_offline_mapping_prevents_a_missing_verdict_even_with_reachable_root(catalog, tmp_path):
    db, root = catalog
    add_file(db, root / "file.wav")
    add_alias(db, root, tmp_path / "absent")
    report = library_health.library_health(db, "one")
    assert report["root"]["status"] == "reachable"
    assert report["rows"][0]["status"] == "inconclusive"


def test_missing_probe_is_downgraded_if_root_drops_during_page(catalog, monkeypatch):
    db, root = catalog
    file = root / "file.wav"
    add_file(db, file)
    original_stat = Path.stat
    root_gone = False

    def offline_after_file(path, *args, **kwargs):
        nonlocal root_gone
        if path == file:
            root_gone = True
        if path == root and root_gone:
            raise FileNotFoundError("Synthetic disconnect")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", offline_after_file)
    report = library_health.library_health(db, "one")
    assert report["root"]["status"] == "offline"
    assert report["rows"][0]["status"] == "inconclusive"


def test_disconnected_alias_is_not_evidence_of_missing(catalog, tmp_path, monkeypatch):
    db, root = catalog
    target = tmp_path / "mapped"
    target.mkdir()
    add_file(db, root / "mapped.wav")
    (root / "unmapped").mkdir()
    add_file(db, root / "unmapped" / "still-missing.wav")
    # The narrower alias must not downgrade unrelated rows.
    add_alias(db, root / "mapped.wav", target / "ignored")
    (root / "branch").mkdir()
    add_file(db, root / "branch" / "mapped.wav")
    add_alias(db, root / "branch", target)
    original_stat = Path.stat
    disconnected = False

    def stat_after_disconnect(path, *args, **kwargs):
        nonlocal disconnected
        if path == target / "mapped.wav":
            disconnected = True
        if path == target and disconnected:
            raise FileNotFoundError("Synthetic alias disconnect")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat_after_disconnect)
    report = library_health.library_health(db, "one")
    assert [row["status"] for row in report["rows"]] == ["missing", "missing", "inconclusive"]


def test_page_cursor_bounds_work_and_never_includes_other_libraries(catalog, monkeypatch):
    db, root = catalog
    ids = [add_file(db, root / f"file-{index}.wav") for index in range(4)]
    add_file(db, root.parent / "other" / "elsewhere.wav", library="two")
    original_stat = Path.stat
    probed = []

    def record(path, *args, **kwargs):
        if path.suffix == ".wav":
            probed.append(path.name)
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", record)
    first = library_health.library_health(db, "one", limit=2)
    assert [r["file_id"] for r in first["rows"]] == ids[:2]
    assert probed == ["file-0.wav", "file-1.wav"]
    last = library_health.library_health(db, "one", after_id=first["next_after_id"], limit=2)
    assert [r["file_id"] for r in last["rows"]] == ids[2:]
    assert last["next_after_id"] is None
    with pytest.raises(ValueError):
        library_health.library_health(db, "one", limit=10000)


def test_probe_budget_marks_unchecked_rows_inconclusive(catalog, monkeypatch):
    db, root = catalog
    for i in range(6):
        add_file(db, root / f"{i}.wav")
    monkeypatch.setattr(library_health, "MAX_PROBES", 3)
    report = library_health.library_health(db, "one")
    assert report["probes"]["used"] == 3
    assert report["probes"]["limited"] is True
    assert report["counts"]["inconclusive"] > 0


def test_metadata_is_suspect_and_only_opt_in_hash_proves_exact(catalog, monkeypatch):
    db, root = catalog
    ids = []
    for name, content in (("a.wav", b"same"), ("b.wav", b"same"), ("c.wav", b"diff")):
        path = root / name
        path.write_bytes(content)
        ids.append(add_file(db, path))
    original_open = Path.open
    opened = []

    def watch(path, *args, **kwargs):
        if path.suffix == ".wav":
            opened.append(path.name)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", watch)
    report = library_health.library_health(db, "one")
    assert report["duplicates"]["suspect_groups"] == [ids]
    assert report["duplicates"]["exact_groups"] == []
    assert opened == []
    verified = library_health.library_health(db, "one", verify_exact=True)
    assert verified["duplicates"]["exact_groups"] == [ids[:2]]
    assert verified["duplicates"]["hash"]["verified"] == 3
    assert opened == ["a.wav", "b.wav", "c.wav"]


def test_hash_limits_never_open_over_budget_files(catalog, monkeypatch):
    db, root = catalog
    for index, content in enumerate((b"large", b"1234", b"1234")):
        path = root / f"{index}.wav"
        path.write_bytes(content)
        add_file(db, path)
    monkeypatch.setattr(library_health, "MAX_HASH_FILE_BYTES", 4)
    monkeypatch.setattr(library_health, "MAX_HASH_TOTAL_BYTES", 4)
    report = library_health.library_health(db, "one", verify_exact=True)
    assert report["duplicates"]["hash"]["attempted"] == 1
    assert report["duplicates"]["hash"]["verified"] == 1
    assert report["duplicates"]["hash"]["limited"] is True
    assert report["duplicates"]["exact_groups"] == []


def test_mapping_dry_run_inspects_only_proposed_library_route_without_writes(catalog, tmp_path):
    db, root = catalog
    proposal = tmp_path / "proposed"
    proposal.mkdir()
    (proposal / "found.wav").write_bytes(b"same")
    add_file(db, root / "found.wav")
    add_file(db, root / "absent.wav")
    # The registered root is offline, and the selected proposal must not be persisted.
    root.rmdir()
    before = db.read_bytes()
    result = library_health.preview_library_mapping(db, "one", str(proposal))
    assert result["mapping"] == {"original_root": str(root), "replacement_root": str(proposal), "status": "reachable"}
    assert [r["status"] for r in result["rows"]] == ["remapped", "inconclusive"]
    assert result["rows"][0]["resolved_path"] == str(proposal / "found.wav")
    assert result["rows"][1]["proposed_path"] == str(proposal / "absent.wav")
    assert db.read_bytes() == before
    assert library_health.library_health(db, "one")["counts"]["remapped"] == 0


def test_dry_run_rejects_unsafe_paths(catalog):
    db, root = catalog
    with pytest.raises(ValueError):
        library_health.preview_library_mapping(db, "one", str(root / ".." / "elsewhere"))
    with pytest.raises(ValueError):
        library_health.preview_library_mapping(db, "one", "relative")


def test_dry_run_does_not_map_a_sibling_with_the_same_text_prefix(catalog, tmp_path):
    db, root = catalog
    sibling = tmp_path / (root.name + "-other")
    sibling.mkdir()
    add_file(db, sibling / "file.wav")
    report = library_health.preview_library_mapping(db, "one", str(tmp_path / "proposal"))
    assert report["rows"][0]["status"] == "inconclusive"
    assert report["rows"][0]["proposed_path"] is None


def test_worker_dispatch_and_scheduler_accept_both_health_methods(catalog, tmp_path):
    from sfx_model_kit.desktop_service import DesktopService
    from sfx_model_kit.request_scheduler import METHOD_LANES

    db, _ = catalog
    service = object.__new__(DesktopService)
    service.database = db
    calls = {
        "library_health": {},
        "preview_library_mapping": {"replacement_root": str(tmp_path / "replacement")},
    }
    for method, params in calls.items():
        assert METHOD_LANES[method] == "maintenance"
        report = service.dispatch(method, {"library_id": "one", **params})
        assert report["library_id"] == "one"
