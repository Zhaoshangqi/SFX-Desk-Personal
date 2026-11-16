use sfx_desk_personal_core::state::AppState;

fn executable(root: &std::path::Path) -> std::path::PathBuf {
    #[cfg(feature = "portable-distribution")]
    for relative in [
        "resources/worker/sfx-worker.exe",
        "resources/webview2/msedgewebview2.exe",
    ] {
        let path = root.join(relative);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, b"marker, never executed").unwrap();
    }
    root.join("desktop.exe")
}

#[test]
fn initializes_a_database_and_cache_beside_the_selected_data_root() {
    let temp = tempfile::tempdir().expect("temp directory");
    let executable = executable(temp.path());
    #[cfg(not(feature = "portable-distribution"))]
    let data_root = temp.path().join("portable-data");
    #[cfg(feature = "portable-distribution")]
    let data_root = temp.path().join("data");

    let state = AppState::initialize(&executable, Some(&data_root)).expect("app state");

    assert_eq!(state.layout.data_root, data_root);
    assert!(state.layout.database_path.is_file());
    assert!(state.layout.preview_cache.is_dir());
    assert!(state.layout.webview_data_root.is_dir());
    assert!(state.layout.export_root.is_dir());
}

#[test]
fn a_second_desktop_cannot_open_the_same_data_root() {
    let temp = tempfile::tempdir().unwrap();
    let executable = executable(temp.path());
    let data_root = temp.path().join("data");
    let first = AppState::initialize(&executable, Some(&data_root)).unwrap();
    let metadata = std::fs::read(data_root.join(".desktop-owner.lock")).unwrap();
    let second = AppState::initialize(&executable, Some(&data_root));
    assert!(
        second.is_err(),
        "a second instance opened the active database"
    );
    assert_eq!(
        std::fs::read(data_root.join(".desktop-owner.lock")).unwrap(),
        metadata
    );
    let worker_clone = first.worker.clone();
    drop(first);
    assert!(AppState::initialize(&executable, Some(&data_root)).is_err());
    drop(worker_clone);
    assert!(AppState::initialize(&executable, Some(&data_root)).is_ok());
}

#[test]
fn separate_data_roots_can_run_together() {
    let temp = tempfile::tempdir().unwrap();
    let first = AppState::initialize(
        &executable(&temp.path().join("first-package")),
        Some(&temp.path().join("first")),
    )
    .unwrap();
    let second = AppState::initialize(
        &executable(&temp.path().join("second-package")),
        Some(&temp.path().join("second")),
    )
    .unwrap();
    assert_ne!(first.layout.database_path, second.layout.database_path);
}

#[test]
fn failed_database_startup_releases_ownership() {
    let temp = tempfile::tempdir().unwrap();
    let executable = executable(temp.path());
    let data_root = temp.path().join("data");
    std::fs::create_dir_all(data_root.join("app.sqlite3")).unwrap();
    assert!(AppState::initialize(&executable, Some(&data_root)).is_err());
    std::fs::remove_dir(data_root.join("app.sqlite3")).unwrap();
    assert!(AppState::initialize(&executable, Some(&data_root)).is_ok());
}

#[cfg(windows)]
#[test]
fn a_surviving_worker_blocks_database_initialization() {
    use std::os::windows::fs::OpenOptionsExt;
    let temp = tempfile::tempdir().unwrap();
    let executable = executable(temp.path());
    let data_root = temp.path().join("data");
    std::fs::create_dir(&data_root).unwrap();
    std::fs::write(
        data_root.join(".desktop-owner.lock"),
        "dead desktop session",
    )
    .unwrap();
    let worker = std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .share_mode(1)
        .open(data_root.join(".worker-owner.lock"))
        .unwrap();
    let attempt = AppState::initialize(&executable, Some(&data_root));
    assert!(attempt.is_err());
    assert!(!data_root.join("app.sqlite3").exists());
    assert!(!data_root.join("cache").exists());
    assert!(
        std::fs::read(data_root.join(".desktop-owner.lock"))
            .unwrap()
            .is_empty()
    );
    drop(worker);
    assert!(AppState::initialize(&executable, Some(&data_root)).is_ok());
}

#[cfg(windows)]
#[test]
fn path_case_and_dot_aliases_do_not_bypass_the_owner() {
    let temp = tempfile::tempdir().unwrap();
    let executable = executable(temp.path());
    let data_root = temp.path().join("data");
    let first = AppState::initialize(&executable, Some(&data_root)).unwrap();
    let alias = std::path::PathBuf::from(data_root.to_string_lossy().to_uppercase()).join(".");
    assert!(AppState::initialize(&executable, Some(&alias)).is_err());
    assert!(std::fs::remove_file(data_root.join(".desktop-owner.lock")).is_err());
    drop(first);
    assert!(AppState::initialize(&executable, Some(&alias)).is_ok());
}
