use sfx_desk_personal_core::file_transfer::resolve_clip;
use std::fs;

#[cfg(windows)]
#[test]
#[ignore = "Explicit interactive clipboard QA using generated files only"]
fn native_clipboard_accepts_canonical_paths() {
    let root = tempfile::tempdir().unwrap();
    let source = root.path().join("中文 clip.wav");
    fs::write(&source, b"audio").unwrap();
    let normal = sfx_desk_personal_core::file_transfer::transfer(vec![source.clone()], true);
    println!("normal path: {normal:?}");
    let canonical =
        sfx_desk_personal_core::file_transfer::transfer(vec![source.canonicalize().unwrap()], true);
    println!("canonical path: {canonical:?}");
    assert!(normal.is_ok() && canonical.is_ok());
}

#[test]
fn rejects_unpublished_and_escaping_clip_artifacts() {
    let root = tempfile::tempdir().unwrap();
    assert!(resolve_clip(root.path(), "../outside").is_err());
    let token = uuid::Uuid::new_v4().to_string();
    let directory = root.path().join("exports/clips").join(&token);
    fs::create_dir_all(&directory).unwrap();
    assert!(resolve_clip(root.path(), &token).is_err());
    fs::write(directory.join("clip.wav"), b"audio").unwrap();
    fs::write(
        directory.join("artifact.json"),
        serde_json::json!({"token": token, "fileName": "../clip.wav", "bytes": 5}).to_string(),
    )
    .unwrap();
    assert!(resolve_clip(root.path(), &token).is_err());
}

#[test]
fn accepts_only_complete_owned_file_with_matching_size() {
    let root = tempfile::tempdir().unwrap();
    let token = uuid::Uuid::new_v4().to_string();
    let directory = root.path().join("exports/clips").join(&token);
    fs::create_dir_all(&directory).unwrap();
    let output = directory.join("clip.wav");
    fs::write(&output, b"audio").unwrap();
    fs::write(
        directory.join("artifact.json"),
        serde_json::json!({"token": token, "fileName": "clip.wav", "bytes": 5}).to_string(),
    )
    .unwrap();
    assert_eq!(
        resolve_clip(root.path(), &token).unwrap(),
        output.canonicalize().unwrap()
    );
    fs::write(&output, b"changed").unwrap();
    assert!(resolve_clip(root.path(), &token).is_err());
}

#[cfg(windows)]
#[test]
fn rejects_artifact_directory_redirected_to_other_owned_data() {
    let root = tempfile::tempdir().unwrap();
    let token = uuid::Uuid::new_v4().to_string();
    let other = root.path().join("unrelated");
    let clips = root.path().join("exports").join("clips");
    fs::create_dir_all(&other).unwrap();
    fs::create_dir_all(&clips).unwrap();
    fs::write(other.join("clip.wav"), b"audio").unwrap();
    fs::write(
        other.join("artifact.json"),
        serde_json::json!({"token": token, "fileName": "clip.wav", "bytes": 5}).to_string(),
    )
    .unwrap();
    let link = clips.join(&token);
    let status = std::process::Command::new("cmd.exe")
        .args(["/C", "mklink", "/J"])
        .arg(&link)
        .arg(&other)
        .status()
        .unwrap();
    assert!(status.success());
    let result = resolve_clip(root.path(), &token);
    fs::remove_dir(link).unwrap();
    assert!(result.is_err());
}
