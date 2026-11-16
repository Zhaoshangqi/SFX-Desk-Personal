use std::path::{Path, PathBuf};

use sfx_desk_personal_core::portable::resolve_layout;

#[test]
fn defaults_data_and_resources_next_to_the_executable() {
    let layout = resolve_layout(Path::new(r"E:\SFXDeskPersonal\SFXDeskPersonal.exe"), None)
        .expect("layout should resolve");

    assert_eq!(layout.executable_dir, PathBuf::from(r"E:\SFXDeskPersonal"));
    assert_eq!(layout.data_root, PathBuf::from(r"E:\SFXDeskPersonal\data"));
    assert_eq!(
        layout.database_path,
        PathBuf::from(r"E:\SFXDeskPersonal\data\app.sqlite3")
    );
    assert_eq!(
        layout.resource_root,
        PathBuf::from(r"E:\SFXDeskPersonal\resources")
    );
    assert_eq!(
        layout.webview_data_root,
        PathBuf::from(r"E:\SFXDeskPersonal\data\cache\webview")
    );
}

#[test]
#[cfg(not(feature = "portable-distribution"))]
fn accepts_an_explicit_absolute_data_root() {
    let layout = resolve_layout(
        Path::new(r"E:\SFXDeskPersonal\SFXDeskPersonal.exe"),
        Some(Path::new(r"E:\SFXDeskData")),
    )
    .expect("layout should resolve");

    assert_eq!(layout.data_root, PathBuf::from(r"E:\SFXDeskData"));
    assert_eq!(
        layout.preview_cache,
        PathBuf::from(r"E:\SFXDeskData\cache\previews")
    );
    assert_eq!(
        layout.webview_data_root,
        PathBuf::from(r"E:\SFXDeskData\cache\webview")
    );
}

#[test]
#[cfg(not(feature = "portable-distribution"))]
fn rejects_relative_data_roots() {
    let error = resolve_layout(
        Path::new(r"E:\SFXDeskPersonal\SFXDeskPersonal.exe"),
        Some(Path::new("relative-data")),
    )
    .expect_err("relative roots must be rejected");

    assert!(error.to_string().contains("absolute"));
}

#[test]
fn accepts_default_data_root_on_the_c_drive() {
    let layout = resolve_layout(Path::new(r"C:\SFXDeskPersonal\SFXDeskPersonal.exe"), None).unwrap();
    assert_eq!(layout.data_root, Path::new(r"C:\SFXDeskPersonal\data"));
}

#[test]
#[cfg(not(feature = "portable-distribution"))]
fn accepts_explicit_data_root_on_the_c_drive() {
    let layout = resolve_layout(
        Path::new(r"E:\SFXDeskPersonal\SFXDeskPersonal.exe"),
        Some(Path::new(r"C:\SFXDeskData")),
    )
    .unwrap();
    assert_eq!(layout.data_root, Path::new(r"C:\SFXDeskData"));
}
