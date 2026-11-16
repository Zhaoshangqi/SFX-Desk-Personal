#![cfg(feature = "portable-distribution")]

use std::{fs, path::Path, process::Command};

use sfx_desk_personal_core::{portable::resolve_layout, state::AppState};

fn resource(root: &Path, relative: &str) {
    let path = root.join(relative);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, b"test fixture, never executed").unwrap();
}

#[test]
fn ignores_sidecar_and_explicit_profile_overrides_without_reading_them() {
    let directory = tempfile::tempdir().unwrap();
    let executable = directory.path().join("desktop.exe");
    let sidecar = directory.path().join("data-location.json");
    fs::create_dir(&sidecar).unwrap();
    for override_root in [
        None,
        Some(Path::new(r"C:\private")),
        Some(Path::new("relative")),
    ] {
        let layout = resolve_layout(&executable, override_root).unwrap();
        assert_eq!(layout.data_root, directory.path().join("data"));
        assert_eq!(
            layout.webview_data_root,
            directory.path().join("data/cache/webview")
        );
        assert!(!layout.requires_existing_database);
    }
    assert!(sidecar.is_dir());
    assert!(!directory.path().join("data").exists());
}

#[test]
fn missing_worker_fails_before_creating_data_even_inside_a_developer_tree() {
    let directory = tempfile::tempdir().unwrap();
    resource(directory.path(), "src/sfx_model_kit/desktop_worker.py");
    resource(directory.path(), ".venv/Scripts/python.exe");
    let error = AppState::initialize(&directory.path().join("desktop.exe"), None)
        .unwrap_err()
        .to_string();
    assert!(
        error.contains("resources") && error.contains("sfx-worker.exe"),
        "{error}"
    );
    assert!(!directory.path().join("data").exists());
}

#[test]
fn missing_fixed_browser_fails_before_creating_data() {
    let directory = tempfile::tempdir().unwrap();
    resource(directory.path(), "resources/worker/sfx-worker.exe");
    let error = AppState::initialize(&directory.path().join("desktop.exe"), None)
        .unwrap_err()
        .to_string();
    assert!(
        error.contains("webview2") && error.contains("msedgewebview2.exe"),
        "{error}"
    );
    assert!(!directory.path().join("data").exists());
}

#[test]
fn complete_resource_markers_initialize_only_sibling_data() {
    let directory = tempfile::tempdir().unwrap();
    resource(directory.path(), "resources/worker/sfx-worker.exe");
    resource(directory.path(), "resources/webview2/msedgewebview2.exe");
    fs::write(
        directory.path().join("data-location.json"),
        b"malformed ignored binding",
    )
    .unwrap();
    let outside = directory.path().join("must-not-create");
    let state =
        AppState::initialize(&directory.path().join("desktop.exe"), Some(&outside)).unwrap();
    assert_eq!(state.layout.data_root, directory.path().join("data"));
    assert!(state.layout.database_path.is_file());
    assert!(state.layout.webview_data_root.is_dir());
    assert!(!outside.exists());
}

#[test]
fn from_environment_ignores_inherited_data_root_in_an_isolated_process() {
    const CHILD: &str = "SFX_PORTABLE_STATE_TEST_CHILD";
    if std::env::var_os(CHILD).is_some() {
        let state = AppState::from_environment().unwrap();
        let executable = std::env::current_exe().unwrap();
        assert_eq!(
            state.layout.data_root,
            executable.parent().unwrap().join("data")
        );
        assert!(state.layout.database_path.is_file());
        return;
    }
    let directory = tempfile::tempdir().unwrap();
    let package = directory.path().join("中文 portable test");
    resource(&package, "resources/worker/sfx-worker.exe");
    resource(&package, "resources/webview2/msedgewebview2.exe");
    fs::create_dir(package.join("data-location.json")).unwrap();
    let executable = package.join("portable-tests.exe");
    fs::copy(std::env::current_exe().unwrap(), &executable).unwrap();
    let outside = directory.path().join("private-do-not-create");
    let output = Command::new(executable)
        .args([
            "--exact",
            "from_environment_ignores_inherited_data_root_in_an_isolated_process",
            "--nocapture",
        ])
        .env(CHILD, "1")
        .env("SFX_DESK_DATA_ROOT", &outside)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}\n{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(!outside.exists());
}

#[cfg(windows)]
#[test]
fn rejects_unc_but_accepts_local_system_drive() {
    for executable in [
        r"\\server\share\desktop.exe",
        r"\\?\UNC\server\share\desktop.exe",
    ] {
        let error = resolve_layout(Path::new(executable), Some(Path::new(r"E:\data")))
            .unwrap_err()
            .to_string();
        assert!(error.contains("local") && error.contains("UNC"), "{error}");
    }
    for executable in [r"C:\portable\desktop.exe", r"\\?\C:\portable\desktop.exe"] {
        let layout = resolve_layout(Path::new(executable), Some(Path::new(r"E:\data"))).unwrap();
        assert_eq!(layout.data_root, Path::new(executable).parent().unwrap().join("data"));
    }
}

#[test]
fn original_inspection_never_reads_inherited_appdata() {
    const CHILD: &str = "SFX_PORTABLE_INSPECTION_TEST_CHILD";
    if std::env::var_os(CHILD).is_some() {
        let status = tauri::async_runtime::block_on(
            sfx_desk_personal_core::commands::inspect_soundseeker_index(),
        )
        .unwrap();
        assert!(!status.detected && !status.ready_for_import);
        assert!(status.index_root.is_none() && status.libraries.is_empty());
        assert_eq!(status.library_count, 0);
        assert_eq!(
            status.discovered_count + status.browsable_count + status.searchable_count,
            0
        );
        return;
    }
    let directory = tempfile::tempdir().unwrap();
    let appdata = directory.path().join("appdata");
    resource(&appdata, "cn.soundpic.soundseeker/index_location.json");
    for explicit in [false, true] {
        let mut command = Command::new(std::env::current_exe().unwrap());
        command
            .args([
                "--exact",
                "original_inspection_never_reads_inherited_appdata",
                "--nocapture",
            ])
            .env(CHILD, "1")
            .env("APPDATA", &appdata)
            .env_remove("SFX_DESK_SOUNDSEEKER_CONFIG");
        if explicit {
            command.env(
                "SFX_DESK_SOUNDSEEKER_CONFIG",
                appdata.join("cn.soundpic.soundseeker/index_location.json"),
            );
        }
        let output = command.output().unwrap();
        assert!(
            output.status.success(),
            "{}\n{}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        );
    }
}
