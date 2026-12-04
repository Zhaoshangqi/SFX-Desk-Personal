use std::{
    fs,
    io::{BufRead, BufReader},
    path::{Path, PathBuf},
};

use serde::{Deserialize, Serialize};

const EXPECTED_EMBEDDING_SPACE_ID: &str = "clap-lora-v3";
const EXPECTED_ENCODER_VERSION: &str = "clap-audio-v2-b1fix";
const VECTOR_DIMENSION: u64 = 512;
const FLOAT32_BYTES: u64 = 4;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SoundSeekerImportState {
    WaitingForVectors,
    Ready,
    Incompatible,
    Invalid,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SoundSeekerLibraryStatus {
    pub library_id: String,
    pub display_name: String,
    pub source_path: String,
    pub discovered_count: u64,
    pub browsable_count: u64,
    pub searchable_count: u64,
    pub failures: u64,
    pub embedding_space_id: String,
    pub encoder_version: String,
    pub vectors_complete: bool,
    pub vector_artifacts_valid: bool,
    pub import_state: SoundSeekerImportState,
    pub status_message: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SoundSeekerIndexStatus {
    pub detected: bool,
    pub index_root: Option<String>,
    pub library_count: usize,
    pub discovered_count: u64,
    pub browsable_count: u64,
    pub searchable_count: u64,
    pub ready_for_import: bool,
    pub libraries: Vec<SoundSeekerLibraryStatus>,
}

impl SoundSeekerIndexStatus {
    pub(crate) fn not_detected() -> Self {
        Self {
            detected: false,
            index_root: None,
            library_count: 0,
            discovered_count: 0,
            browsable_count: 0,
            searchable_count: 0,
            ready_for_import: false,
            libraries: Vec::new(),
        }
    }
}

#[derive(Debug, thiserror::Error)]
pub enum SoundSeekerIndexError {
    #[error("failed to read SoundSeeker index configuration: {0}")]
    ReadConfig(#[source] std::io::Error),
    #[error("invalid SoundSeeker index configuration: {0}")]
    ParseConfig(#[source] serde_json::Error),
    #[error("SoundSeeker index path must be absolute: {0}")]
    RelativeIndexRoot(String),
    #[error("SoundSeeker index directory is unavailable: {0}")]
    MissingIndexRoot(String),
    #[error("failed to enumerate SoundSeeker libraries: {0}")]
    EnumerateLibraries(#[source] std::io::Error),
}

#[derive(Debug, Deserialize)]
struct IndexLocation {
    path: PathBuf,
}

#[derive(Debug, Deserialize)]
struct LibraryMeta {
    #[serde(default)]
    active_source_path: String,
    #[serde(default)]
    browsable_count: u64,
    #[serde(default)]
    count: u64,
    #[serde(default)]
    discovered_count: u64,
    #[serde(default)]
    display_name: String,
    #[serde(default)]
    embedding_space_id: String,
    #[serde(default)]
    encoder_version: String,
    #[serde(default)]
    failures: u64,
    #[serde(default)]
    lib_id: String,
    #[serde(default)]
    searchable_count: u64,
    #[serde(default)]
    source_path: String,
    #[serde(default)]
    vectors_complete: bool,
}

pub fn inspect_default_index() -> Result<SoundSeekerIndexStatus, SoundSeekerIndexError> {
    let Some(config_path) = default_config_path() else {
        return Ok(SoundSeekerIndexStatus::not_detected());
    };
    if !config_path.is_file() {
        return Ok(SoundSeekerIndexStatus::not_detected());
    }
    inspect_index_from_config(&config_path)
}

pub fn inspect_index_from_config(
    config_path: &Path,
) -> Result<SoundSeekerIndexStatus, SoundSeekerIndexError> {
    let config_bytes = fs::read(config_path).map_err(SoundSeekerIndexError::ReadConfig)?;
    let location: IndexLocation =
        serde_json::from_slice(&config_bytes).map_err(SoundSeekerIndexError::ParseConfig)?;
    if !location.path.is_absolute() {
        return Err(SoundSeekerIndexError::RelativeIndexRoot(
            location.path.to_string_lossy().into_owned(),
        ));
    }
    if !location.path.is_dir() {
        return Err(SoundSeekerIndexError::MissingIndexRoot(
            location.path.to_string_lossy().into_owned(),
        ));
    }
    inspect_index_root(&location.path)
}

fn default_config_path() -> Option<PathBuf> {
    if let Some(explicit) = std::env::var_os("SFX_DESK_SOUNDSEEKER_CONFIG") {
        return Some(PathBuf::from(explicit));
    }
    std::env::var_os("APPDATA").map(|app_data| {
        PathBuf::from(app_data)
            .join("cn.soundpic.soundseeker")
            .join("index_location.json")
    })
}

fn inspect_index_root(index_root: &Path) -> Result<SoundSeekerIndexStatus, SoundSeekerIndexError> {
    let libraries_root = index_root.join("libraries");
    if !libraries_root.is_dir() {
        return Ok(SoundSeekerIndexStatus {
            detected: true,
            index_root: Some(index_root.to_string_lossy().into_owned()),
            ..SoundSeekerIndexStatus::not_detected()
        });
    }

    let entries =
        fs::read_dir(&libraries_root).map_err(SoundSeekerIndexError::EnumerateLibraries)?;
    let mut library_paths = entries
        .filter_map(Result::ok)
        .filter_map(|entry| {
            entry
                .file_type()
                .ok()
                .filter(|file_type| file_type.is_dir())
                .map(|_| entry.path())
        })
        .collect::<Vec<_>>();
    library_paths.sort();

    let libraries = library_paths
        .into_iter()
        .filter_map(|library_root| inspect_library(&library_root))
        .collect::<Vec<_>>();
    let discovered_count = libraries
        .iter()
        .map(|library| library.discovered_count)
        .sum();
    let browsable_count = libraries
        .iter()
        .map(|library| library.browsable_count)
        .sum();
    let searchable_count = libraries
        .iter()
        .map(|library| library.searchable_count)
        .sum();
    let ready_for_import = libraries
        .iter()
        .any(|library| library.import_state == SoundSeekerImportState::Ready);

    Ok(SoundSeekerIndexStatus {
        detected: true,
        index_root: Some(index_root.to_string_lossy().into_owned()),
        library_count: libraries.len(),
        discovered_count,
        browsable_count,
        searchable_count,
        ready_for_import,
        libraries,
    })
}

fn inspect_library(library_root: &Path) -> Option<SoundSeekerLibraryStatus> {
    let metadata_bytes = fs::read(library_root.join("meta.json")).ok()?;
    let metadata: LibraryMeta = serde_json::from_slice(&metadata_bytes).ok()?;
    let directory_id = library_root
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_default();
    let library_id = non_empty_or(metadata.lib_id, directory_id);
    let display_name = non_empty_or(metadata.display_name, library_id.clone());
    let source_path = non_empty_or(metadata.source_path, metadata.active_source_path);
    let discovered_count = if metadata.discovered_count > 0 {
        metadata.discovered_count
    } else {
        metadata.count
    };
    let database_present = library_root.join("soundseeker.db").is_file();
    let compatible = metadata.embedding_space_id == EXPECTED_EMBEDDING_SPACE_ID
        && metadata.encoder_version == EXPECTED_ENCODER_VERSION;
    let vector_artifacts_valid = metadata.vectors_complete
        && compatible
        && database_present
        && validate_vector_artifacts(library_root, metadata.searchable_count);

    let (import_state, status_message) = if !compatible {
        (
            SoundSeekerImportState::Incompatible,
            "索引模型空间与个人版不一致，不能直接复用向量。".to_owned(),
        )
    } else if !database_present {
        (
            SoundSeekerImportState::Invalid,
            "缺少 SoundSeeker 元数据库，暂不能导入。".to_owned(),
        )
    } else if !metadata.vectors_complete {
        (
            SoundSeekerImportState::WaitingForVectors,
            "元数据已发现，等待 SoundSeeker 完成 CLAP 向量索引。".to_owned(),
        )
    } else if !vector_artifacts_valid {
        (
            SoundSeekerImportState::Invalid,
            "向量完成标记存在，但向量文件或 ID 对齐校验未通过。".to_owned(),
        )
    } else {
        (
            SoundSeekerImportState::Ready,
            "CLAP 向量与 ID 已完成基础校验，可进入只读导入。".to_owned(),
        )
    };

    Some(SoundSeekerLibraryStatus {
        library_id,
        display_name,
        source_path,
        discovered_count,
        browsable_count: metadata.browsable_count,
        searchable_count: metadata.searchable_count,
        failures: metadata.failures,
        embedding_space_id: metadata.embedding_space_id,
        encoder_version: metadata.encoder_version,
        vectors_complete: metadata.vectors_complete,
        vector_artifacts_valid,
        import_state,
        status_message,
    })
}

fn validate_vector_artifacts(library_root: &Path, row_count: u64) -> bool {
    if row_count == 0 {
        return false;
    }
    let Some(expected_bytes) = row_count
        .checked_mul(VECTOR_DIMENSION)
        .and_then(|value| value.checked_mul(FLOAT32_BYTES))
    else {
        return false;
    };
    let vectors_path = library_root.join("vectors.bin");
    let Ok(vector_metadata) = fs::metadata(vectors_path) else {
        return false;
    };
    if vector_metadata.len() != expected_bytes {
        return false;
    }

    let Ok(ids_file) = fs::File::open(library_root.join("ids.txt")) else {
        return false;
    };
    let mut seen_rows = 0_u64;
    for line in BufReader::new(ids_file).lines() {
        let Ok(id) = line else {
            return false;
        };
        if id.len() != 32 || !id.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return false;
        }
        seen_rows += 1;
        if seen_rows > row_count {
            return false;
        }
    }
    seen_rows == row_count
}

fn non_empty_or(value: String, fallback: String) -> String {
    if value.trim().is_empty() {
        fallback
    } else {
        value
    }
}
