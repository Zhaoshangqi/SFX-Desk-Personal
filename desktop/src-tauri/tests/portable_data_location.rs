#![cfg(not(feature = "portable-distribution"))]

use sfx_desk_personal_core::{db::open_database, portable::resolve_layout, state::AppState};
use std::{
    fs,
    path::{Path, PathBuf},
};

fn executable(root: &Path) -> PathBuf {
    fs::create_dir_all(root).unwrap();
    root.join("never-launched.exe")
}

fn configure(executable: &Path, root: &Path) {
    fs::write(
        executable.parent().unwrap().join("data-location.json"),
        serde_json::to_vec(&serde_json::json!({"version": 1, "dataRoot": root})).unwrap(),
    )
    .unwrap();
}

#[test]
fn configured_existing_profile_is_selected_without_creating_default_data() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    let profile = directory.path().join("persistent-profile");
    fs::create_dir(&profile).unwrap();
    fs::write(profile.join("app.sqlite3"), b"owned sentinel").unwrap();
    configure(&executable, &profile);
    let layout = resolve_layout(&executable, None).unwrap();
    assert_eq!(layout.data_root, profile);
    assert_eq!(layout.database_path, profile.join("app.sqlite3"));
    assert_eq!(
        layout.resource_root,
        executable.parent().unwrap().join("resources")
    );
    assert!(!executable.parent().unwrap().join("data").exists());
    assert_eq!(fs::read(layout.database_path).unwrap(), b"owned sentinel");
    assert!(!profile.join("cache").exists());
}

#[test]
fn explicit_override_takes_precedence_over_even_a_malformed_sidecar() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    fs::write(
        executable.parent().unwrap().join("data-location.json"),
        b"not json",
    )
    .unwrap();
    let explicit = directory.path().join("explicit");
    assert_eq!(
        resolve_layout(&executable, Some(&explicit))
            .unwrap()
            .data_root,
        explicit
    );
    assert!(!explicit.exists());
    assert!(resolve_layout(&executable, Some(Path::new("relative"))).is_err());
}

#[test]
fn invalid_sidecar_fields_versions_and_paths_never_fall_back() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    let profile = directory.path().join("profile");
    fs::create_dir(&profile).unwrap();
    fs::write(profile.join("app.sqlite3"), b"owned sentinel").unwrap();
    let root = serde_json::to_string(&profile).unwrap();
    let payloads = vec![
        format!("[1,{root}]"),
        String::new(),
        "not json".into(),
        "null".into(),
        "[]".into(),
        "{}".into(),
        format!("{{\"dataRoot\":{root}}}"),
        "{\"version\":1}".into(),
        format!("{{\"version\":2,\"dataRoot\":{root}}}"),
        format!("{{\"version\":0,\"dataRoot\":{root}}}"),
        format!("{{\"version\":1.0,\"dataRoot\":{root}}}"),
        format!("{{\"version\":\"1\",\"dataRoot\":{root}}}"),
        format!("{{\"version\":true,\"dataRoot\":{root}}}"),
        format!("{{\"version\":1,\"version\":1,\"dataRoot\":{root}}}"),
        format!("{{\"version\":1,\"dataRoot\":{root},\"dataRoot\":{root}}}"),
        format!("{{\"version\":1,\"dataRoot\":{root},\"extra\":true}}"),
        format!("{{\"version\":1,\"dataRoot\":{root}}} trailing"),
        "{\"version\":1,\"dataRoot\":null}".into(),
        "{\"version\":1,\"dataRoot\":42}".into(),
        "{\"version\":1,\"dataRoot\":\"\"}".into(),
        "{\"version\":1,\"dataRoot\":\"relative\"}".into(),
    ];
    for payload in payloads {
        let config = executable.parent().unwrap().join("data-location.json");
        fs::write(&config, payload.as_bytes()).unwrap();
        let result = resolve_layout(&executable, None);
        assert!(result.is_err(), "accepted {payload}");
        assert_eq!(fs::read(&config).unwrap(), payload.as_bytes());
        assert_eq!(
            fs::read(profile.join("app.sqlite3")).unwrap(),
            b"owned sentinel"
        );
        assert!(!executable.parent().unwrap().join("data").exists());
    }
}

#[cfg(windows)]
#[test]
fn drive_relative_configured_paths_are_rejected() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    for root in [
        r"E:relative",
        r"\rooted",
    ] {
        configure(&executable, Path::new(root));
        let error = resolve_layout(&executable, None).unwrap_err().to_string();
        assert!(
            error.contains("absolute"),
            "{root}: {error}"
        );
    }
}

#[test]
fn missing_configured_database_is_rejected_even_when_default_data_exists() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    let fallback = executable.parent().unwrap().join("data");
    fs::create_dir(&fallback).unwrap();
    fs::write(fallback.join("app.sqlite3"), b"do not select fallback").unwrap();
    for profile in [
        directory.path().join("missing"),
        directory.path().join("empty-profile"),
    ] {
        if profile.ends_with("empty-profile") {
            fs::create_dir(&profile).unwrap();
        }
        configure(&executable, &profile);
        let error = AppState::initialize(&executable, None)
            .unwrap_err()
            .to_string();
        assert!(error.contains("app.sqlite3"), "{error}");
        assert!(!profile.join("app.sqlite3").exists());
        assert!(!profile.join(".desktop-owner.lock").exists());
        assert_eq!(
            fs::read(fallback.join("app.sqlite3")).unwrap(),
            b"do not select fallback"
        );
    }
    assert!(!directory.path().join("missing").exists());
}

#[test]
fn sidecar_directory_and_database_directory_are_errors_not_absent_config() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    let config = executable.parent().unwrap().join("data-location.json");
    fs::create_dir(&config).unwrap();
    assert!(resolve_layout(&executable, None).is_err());
    fs::remove_dir(config).unwrap();
    let profile = directory.path().join("profile");
    fs::create_dir_all(profile.join("app.sqlite3")).unwrap();
    configure(&executable, &profile);
    assert!(resolve_layout(&executable, None).is_err());
    assert!(!executable.parent().unwrap().join("data").exists());
}

#[test]
fn side_by_side_candidates_reopen_the_same_owned_profile_and_keep_library_rows() {
    let directory = tempfile::tempdir().unwrap();
    let profile = directory.path().join("profile");
    let connection = open_database(&profile.join("app.sqlite3")).unwrap();
    connection
        .execute(
            "INSERT INTO libraries(id,name,root_path,created_at,updated_at)
        VALUES('owned','kept library','E:/synthetic-not-read','kept','kept')",
            [],
        )
        .unwrap();
    drop(connection);
    for name in ["candidate-one", "candidate-two"] {
        let executable = executable(&directory.path().join(name));
        configure(&executable, &profile);
        let state = AppState::initialize(&executable, None).unwrap();
        assert_eq!(state.layout.data_root, profile);
        let reader = rusqlite::Connection::open_with_flags(
            &state.layout.database_path,
            rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
        )
        .unwrap();
        assert_eq!(
            reader
                .query_row("SELECT name FROM libraries WHERE id='owned'", [], |row| row
                    .get::<_, String>(0))
                .unwrap(),
            "kept library"
        );
        assert!(!executable.parent().unwrap().join("data").exists());
    }
}

#[test]
fn uninitialized_configured_database_is_not_bootstrapped_or_claimed() {
    for payload in [b"".as_slice(), b"not sqlite".as_slice()] {
        let directory = tempfile::tempdir().unwrap();
        let executable = executable(&directory.path().join("candidate"));
        let profile = directory.path().join("profile");
        fs::create_dir(&profile).unwrap();
        fs::write(profile.join("app.sqlite3"), payload).unwrap();
        configure(&executable, &profile);
        assert!(AppState::initialize(&executable, None).is_err());
        assert_eq!(fs::read(profile.join("app.sqlite3")).unwrap(), payload);
        assert!(!profile.join(".desktop-owner.lock").exists());
        assert!(!executable.parent().unwrap().join("data").exists());
    }
}

#[test]
fn configured_owned_schema_six_is_upgraded_without_default_profile_creation() {
    let directory = tempfile::tempdir().unwrap();
    let executable = executable(&directory.path().join("candidate"));
    let profile = directory.path().join("owned-v6-profile");
    fs::create_dir(&profile).unwrap();
    let connection = rusqlite::Connection::open(profile.join("app.sqlite3")).unwrap();
    connection.execute_batch("BEGIN").unwrap();
    connection
        .execute_batch(include_str!("../src/db/migrations/0001_initial.sql"))
        .unwrap();
    let shared = include_str!("../../../src/sfx_model_kit/desktop_schema.sql");
    let marker = "VALUES(6,strftime('%Y-%m-%dT%H:%M:%fZ','now'));";
    connection
        .execute_batch(&shared[..shared.find(marker).unwrap() + marker.len()])
        .unwrap();
    connection
        .execute_batch("UPDATE schema_migrations SET applied_at='kept'; COMMIT")
        .unwrap();
    drop(connection);
    configure(&executable, &profile);
    let state = AppState::initialize(&executable, None).unwrap();
    assert_eq!(state.layout.data_root, profile);
    let reader = rusqlite::Connection::open_with_flags(
        state.layout.database_path,
        rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
    )
    .unwrap();
    assert_eq!(
        reader
            .query_row("SELECT max(version) FROM schema_migrations", [], |row| row
                .get::<_, i64>(
                0
            ))
            .unwrap(),
        8
    );
    assert_eq!(
        reader
            .query_row(
                "SELECT count(*) FROM schema_migrations WHERE applied_at='kept'",
                [],
                |row| row.get::<_, i64>(0)
            )
            .unwrap(),
        6
    );
    assert!(!executable.parent().unwrap().join("data").exists());
}
