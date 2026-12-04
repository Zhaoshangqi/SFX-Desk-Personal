use std::fs;

use sfx_desk_personal_core::{
    db::open_database,
    library::{scan_library, search_audio_files},
};

#[test]
fn scans_supported_files_and_searches_filename_without_touching_sources() {
    let temp = tempfile::tempdir().expect("temp directory");
    let library_root = temp.path().join("Personal SFX");
    let nested = library_root.join("Doors");
    fs::create_dir_all(&nested).expect("fixture directory");

    let door = nested.join("Heavy Metal Door Slam.WAV");
    let wind = library_root.join("Cold Wind Loop.mp3");
    let ignored = library_root.join("notes.txt");
    fs::write(&door, b"door-source-bytes").expect("door fixture");
    fs::write(&wind, b"wind-source-bytes").expect("wind fixture");
    fs::write(&ignored, b"not audio").expect("ignored fixture");
    let door_before = fs::read(&door).expect("door hash input");

    let database_path = temp.path().join("app.sqlite3");
    let mut connection = open_database(&database_path).expect("database");
    let summary = scan_library(&mut connection, &library_root).expect("scan");

    assert_eq!(summary.discovered_files, 2);
    assert_eq!(summary.indexed_files, 2);
    assert_eq!(summary.failed_files, 0);

    let results = search_audio_files(&connection, "metal door", 20).expect("search");
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].file_name, "Heavy Metal Door Slam.WAV");
    assert_eq!(results[0].path, door.to_string_lossy());

    let browse_results = search_audio_files(&connection, "", 20).expect("browse");
    assert_eq!(browse_results.len(), 2);
    let browsed_door = browse_results
        .iter()
        .find(|record| record.id == results[0].id)
        .expect("door appears in the unscored browse");
    assert_eq!(browsed_door.path, results[0].path);
    assert_eq!(browsed_door.size_bytes, results[0].size_bytes);
    assert_eq!(browsed_door.score, None);
    assert!(results[0].score.is_some_and(|score| score > 0.0));
    assert_eq!(fs::read(&door).expect("door after scan"), door_before);
}

#[test]
fn rescanning_reuses_the_library_and_marks_missing_files_unavailable() {
    let temp = tempfile::tempdir().expect("temp directory");
    let library_root = temp.path().join("Library");
    fs::create_dir_all(&library_root).expect("fixture directory");
    let first = library_root.join("first.wav");
    let second = library_root.join("second.wav");
    fs::write(&first, b"first").expect("first fixture");

    let database_path = temp.path().join("app.sqlite3");
    let mut connection = open_database(&database_path).expect("database");
    let initial = scan_library(&mut connection, &library_root).expect("initial scan");

    fs::remove_file(&first).expect("remove first");
    fs::write(&second, b"second").expect("second fixture");
    let refreshed = scan_library(&mut connection, &library_root).expect("refresh scan");

    assert_eq!(initial.library_id, refreshed.library_id);
    let results = search_audio_files(&connection, "", 20).expect("browse");
    assert_eq!(results.len(), 1);
    assert_eq!(results[0].file_name, "second.wav");
    let unavailable: i64 = connection
        .query_row(
            "SELECT count(*) FROM audio_files WHERE available=0",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(unavailable, 1);
}
