use std::{path::PathBuf, time::Instant};

use sfx_desk_personal_core::{
    db::{open_database, open_existing_database},
    library::list_libraries,
    soundseeker::inspect_default_index,
};

#[test]
fn original_index_inspection_does_not_run_on_the_ipc_thread() {
    let source = include_str!("../src/commands.rs");
    let command = source
        .split("#[tauri::command]")
        .find(|part| part.contains("fn inspect_soundseeker_index("))
        .unwrap();
    assert!(
        command.contains("pub async fn inspect_soundseeker_index("),
        "Original-index I/O must not synchronously block startup IPC"
    );
    assert!(
        command.contains("spawn_blocking") && command.contains(".await"),
        "The complete inspection must run on the blocking pool"
    );
}

#[test]
#[ignore = "Explicit isolated profile and read-only original-index diagnosis only"]
fn measure_isolated_native_startup_stages() {
    let project = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .canonicalize()
        .unwrap();
    let profile = PathBuf::from(std::env::var_os("SFX_STARTUP_BENCH_PROFILE").unwrap())
        .canonicalize()
        .unwrap();
    assert!(profile.starts_with(project.join(".cache")));
    let database = profile.join("app.sqlite3");
    assert!(database.is_file());
    let started = Instant::now();
    drop(open_database(&database).unwrap());
    let initialization = started.elapsed();
    let started = Instant::now();
    let connection = open_existing_database(&database).unwrap();
    let libraries = list_libraries(&connection).unwrap();
    let first_catalog = started.elapsed();
    let started = Instant::now();
    let original = inspect_default_index().unwrap();
    let inspection = started.elapsed();
    println!(
        "{}",
        serde_json::json!({
            "profile": profile,
            "initializationMs": initialization.as_secs_f64() * 1000.0,
            "firstLibraryListMs": first_catalog.as_secs_f64() * 1000.0,
            "originalIndexInspectionMs": inspection.as_secs_f64() * 1000.0,
            "libraries": libraries.len(),
            "originalLibraries": original.library_count,
            "originalSearchableCount": original.searchable_count,
            "scope": "Native stages only; no app, source database opening, vectors, audio, or UI rendering"
        })
    );
}
