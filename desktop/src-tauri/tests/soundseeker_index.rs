use std::{fs, path::Path};

use sfx_desk_personal_core::soundseeker::{SoundSeekerImportState, inspect_index_from_config};

fn write_library_meta(
    index_root: &Path,
    library_id: &str,
    embedding_space_id: &str,
    encoder_version: &str,
    vectors_complete: bool,
) -> std::path::PathBuf {
    let library_root = index_root.join("libraries").join(library_id);
    fs::create_dir_all(&library_root).expect("library fixture directory");
    fs::write(library_root.join("soundseeker.db"), b"database-sentinel").expect("database fixture");
    fs::write(
        library_root.join("meta.json"),
        serde_json::json!({
            "active_source_path": "Z:\\Files\\Boom Library",
            "browsable_count": 2,
            "count": 2,
            "discovered_count": 2,
            "display_name": "Boom Library",
            "embedding_space_id": embedding_space_id,
            "encoder_version": encoder_version,
            "failures": 0,
            "lib_id": library_id,
            "searchable_count": if vectors_complete { 2 } else { 0 },
            "source_path": "\\\\audioshare\\Audio\\Boom Library",
            "unsearchable_count": if vectors_complete { 0 } else { 2 },
            "vectors_complete": vectors_complete
        })
        .to_string(),
    )
    .expect("meta fixture");
    library_root
}

fn write_config(config_path: &Path, index_root: &Path) {
    fs::write(
        config_path,
        serde_json::json!({ "path": index_root }).to_string(),
    )
    .expect("config fixture");
}

#[test]
fn completed_library_can_contain_files_without_vectors() {
    let temp = tempfile::tempdir().expect("temp");
    let root = write_library_meta(
        temp.path(),
        "partial-coverage",
        "clap-lora-v3",
        "clap-audio-v2-b1fix",
        true,
    );
    let meta_path = root.join("meta.json");
    let mut meta: serde_json::Value =
        serde_json::from_slice(&fs::read(&meta_path).unwrap()).unwrap();
    meta["count"] = 3.into();
    meta["discovered_count"] = 3.into();
    fs::write(meta_path, meta.to_string()).unwrap();
    fs::write(root.join("vectors.bin"), vec![0_u8; 2 * 512 * 4]).unwrap();
    fs::write(
        root.join("ids.txt"),
        "00000000000000000000000000000001\n00000000000000000000000000000002\n",
    )
    .unwrap();
    let config = temp.path().join("config.json");
    write_config(&config, temp.path());
    let status = inspect_index_from_config(&config).unwrap();
    assert!(status.ready_for_import);
    assert_eq!(status.discovered_count, 3);
    assert_eq!(status.searchable_count, 2);
}

#[test]
fn discovers_metadata_only_library_without_modifying_its_database() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "79af96f49f1c07e2",
        "clap-lora-v3",
        "clap-audio-v2-b1fix",
        false,
    );
    let database_path = library_root.join("soundseeker.db");
    let database_before = fs::read(&database_path).expect("database before inspection");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect index");

    assert!(status.detected);
    assert_eq!(status.library_count, 1);
    assert_eq!(status.discovered_count, 2);
    assert_eq!(status.browsable_count, 2);
    assert_eq!(status.searchable_count, 0);
    assert!(!status.ready_for_import);
    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::WaitingForVectors
    );
    assert_eq!(
        fs::read(database_path).expect("database after inspection"),
        database_before
    );
}

#[test]
fn does_not_validate_partial_vector_artifacts_while_soundseeker_is_still_scanning() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "active-library",
        "clap-lora-v3",
        "clap-audio-v2-b1fix",
        false,
    );
    fs::write(library_root.join("vectors.bin"), vec![0_u8; 2 * 512 * 4]).expect("vector fixture");
    fs::write(
        library_root.join("ids.txt"),
        "11111111111111111111111111111111\n22222222222222222222222222222222\n",
    )
    .expect("id fixture");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect active index");

    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::WaitingForVectors
    );
    assert!(!status.libraries[0].vector_artifacts_valid);
}

#[test]
fn marks_matching_complete_vector_artifacts_ready_for_read_only_import() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "complete-library",
        "clap-lora-v3",
        "clap-audio-v2-b1fix",
        true,
    );
    fs::write(library_root.join("vectors.bin"), vec![0_u8; 2 * 512 * 4]).expect("vector fixture");
    fs::write(
        library_root.join("ids.txt"),
        "11111111111111111111111111111111\n22222222222222222222222222222222\n",
    )
    .expect("id fixture");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect complete index");

    assert!(status.ready_for_import);
    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::Ready
    );
    assert!(status.libraries[0].vector_artifacts_valid);
}

#[test]
fn refuses_vectors_from_an_incompatible_embedding_space() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "foreign-library",
        "different-clap-space",
        "clap-audio-v2-b1fix",
        true,
    );
    fs::write(library_root.join("vectors.bin"), vec![0_u8; 2 * 512 * 4]).expect("vector fixture");
    fs::write(
        library_root.join("ids.txt"),
        "11111111111111111111111111111111\n22222222222222222222222222222222\n",
    )
    .expect("id fixture");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect incompatible index");

    assert!(!status.ready_for_import);
    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::Incompatible
    );
}

#[test]
fn refuses_vectors_from_an_incompatible_encoder_version() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "foreign-encoder-library",
        "clap-lora-v3",
        "different-audio-encoder",
        true,
    );
    fs::write(library_root.join("vectors.bin"), vec![0_u8; 2 * 512 * 4]).expect("vector fixture");
    fs::write(
        library_root.join("ids.txt"),
        "11111111111111111111111111111111\n22222222222222222222222222222222\n",
    )
    .expect("id fixture");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect incompatible index");

    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::Incompatible
    );
}

#[test]
fn rejects_complete_generation_with_wrong_vector_byte_length() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "short-vector-library",
        "clap-lora-v3",
        "clap-audio-v2-b1fix",
        true,
    );
    fs::write(library_root.join("vectors.bin"), vec![0_u8; 512 * 4]).expect("vector fixture");
    fs::write(
        library_root.join("ids.txt"),
        "11111111111111111111111111111111\n22222222222222222222222222222222\n",
    )
    .expect("id fixture");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect invalid index");

    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::Invalid
    );
    assert!(!status.libraries[0].vector_artifacts_valid);
}

#[test]
fn rejects_complete_generation_with_misaligned_id_rows() {
    let temp = tempfile::tempdir().expect("temp directory");
    let index_root = temp.path().join("seekersuoyin");
    let library_root = write_library_meta(
        &index_root,
        "missing-id-library",
        "clap-lora-v3",
        "clap-audio-v2-b1fix",
        true,
    );
    fs::write(library_root.join("vectors.bin"), vec![0_u8; 2 * 512 * 4]).expect("vector fixture");
    fs::write(
        library_root.join("ids.txt"),
        "11111111111111111111111111111111\n",
    )
    .expect("id fixture");
    let config_path = temp.path().join("index_location.json");
    write_config(&config_path, &index_root);

    let status = inspect_index_from_config(&config_path).expect("inspect invalid index");

    assert_eq!(
        status.libraries[0].import_state,
        SoundSeekerImportState::Invalid
    );
    assert!(!status.libraries[0].vector_artifacts_valid);
}
