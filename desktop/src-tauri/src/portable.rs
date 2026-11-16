use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PortableLayout {
    pub executable_dir: PathBuf,
    pub resource_root: PathBuf,
    pub data_root: PathBuf,
    pub requires_existing_database: bool,
    pub database_path: PathBuf,
    pub index_root: PathBuf,
    pub preview_cache: PathBuf,
    pub webview_data_root: PathBuf,
    pub export_root: PathBuf,
    pub log_root: PathBuf,
}

#[derive(Debug, thiserror::Error)]
pub enum LayoutError {
    #[error("executable path must have a parent directory")]
    MissingExecutableParent,
    #[error("data root must be absolute: {0}")]
    RelativeDataRoot(PathBuf),
    #[error(
        "UNC/network portable paths are unsupported: {0}; copy the package to a local writable drive"
    )]
    NetworkExecutableDirectory(PathBuf),
    #[error("failed to read data-location.json at {path}: {source}")]
    ReadDataLocation {
        path: PathBuf,
        source: std::io::Error,
    },
    #[error("invalid data-location.json at {path}: {source}")]
    InvalidDataLocation {
        path: PathBuf,
        source: serde_json::Error,
    },
    #[error("data-location.json at {0} must be a JSON object")]
    DataLocationNotObject(PathBuf),
    #[error("unsupported data-location.json version {0}; expected version 1")]
    UnsupportedDataLocationVersion(u32),
    #[error(
        "configured profile requires an existing app.sqlite3 at {0}; refusing empty-profile fallback"
    )]
    MissingConfiguredDatabase(PathBuf),
    #[error("cannot resolve configured database {path}: {source}")]
    ResolveConfiguredDatabase {
        path: PathBuf,
        source: std::io::Error,
    },
    #[error("failed to create portable directory {path}: {source}")]
    CreateDirectory {
        path: PathBuf,
        source: std::io::Error,
    },
}

#[cfg(not(feature = "portable-distribution"))]
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct DataLocation {
    version: u32,
    data_root: PathBuf,
}

#[cfg(not(feature = "portable-distribution"))]
fn read_data_location(executable_dir: &Path) -> Result<Option<DataLocation>, LayoutError> {
    let path = executable_dir.join("data-location.json");
    match std::fs::symlink_metadata(&path) {
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(source) => return Err(LayoutError::ReadDataLocation { path, source }),
        Ok(_) => {}
    }
    let bytes = std::fs::read(&path).map_err(|source| LayoutError::ReadDataLocation {
        path: path.clone(),
        source,
    })?;
    if bytes
        .iter()
        .copied()
        .find(|byte| !byte.is_ascii_whitespace())
        != Some(b'{')
    {
        return Err(LayoutError::DataLocationNotObject(path));
    }
    let configuration: DataLocation = serde_json::from_slice(&bytes)
        .map_err(|source| LayoutError::InvalidDataLocation { path, source })?;
    if configuration.version != 1 {
        return Err(LayoutError::UnsupportedDataLocationVersion(
            configuration.version,
        ));
    }
    Ok(Some(configuration))
}

pub fn resolve_layout(
    executable_path: &Path,
    explicit_data_root: Option<&Path>,
) -> Result<PortableLayout, LayoutError> {
    let executable_dir = executable_path
        .parent()
        .ok_or(LayoutError::MissingExecutableParent)?
        .to_path_buf();
    #[cfg(feature = "portable-distribution")]
    let (data_root, requires_existing_database) = {
        let _ = explicit_data_root;
        #[cfg(windows)]
        if matches!(
            executable_dir.components().next(),
            Some(std::path::Component::Prefix(prefix))
                if matches!(prefix.kind(), std::path::Prefix::UNC(..) | std::path::Prefix::VerbatimUNC(..))
        ) {
            return Err(LayoutError::NetworkExecutableDirectory(executable_dir));
        }
        (executable_dir.join("data"), false)
    };
    #[cfg(not(feature = "portable-distribution"))]
    let (data_root, requires_existing_database) = {
        let configuration = match explicit_data_root {
            Some(_) => None,
            None => read_data_location(&executable_dir)?,
        };
        let requires_existing_database = configuration.is_some();
        let data_root = explicit_data_root
            .map(Path::to_path_buf)
            .or_else(|| configuration.map(|configuration| configuration.data_root))
            .unwrap_or_else(|| executable_dir.join("data"));
        (data_root, requires_existing_database)
    };
    if !data_root.is_absolute() {
        return Err(LayoutError::RelativeDataRoot(data_root));
    }
    let database_path = data_root.join("app.sqlite3");
    if requires_existing_database {
        if !database_path.is_file() {
            return Err(LayoutError::MissingConfiguredDatabase(database_path));
        }
        std::fs::canonicalize(&database_path).map_err(|source| {
            LayoutError::ResolveConfiguredDatabase {
                path: database_path.clone(),
                source,
            }
        })?;
    }

    Ok(PortableLayout {
        resource_root: executable_dir.join("resources"),
        database_path,
        index_root: data_root.join("libraries"),
        preview_cache: data_root.join("cache").join("previews"),
        webview_data_root: data_root.join("cache").join("webview"),
        export_root: data_root.join("exports"),
        log_root: data_root.join("logs"),
        executable_dir,
        data_root,
        requires_existing_database,
    })
}

pub fn initialize_layout(layout: &PortableLayout) -> Result<(), LayoutError> {
    for directory in [
        &layout.data_root,
        &layout.index_root,
        &layout.preview_cache,
        &layout.webview_data_root,
        &layout.export_root,
        &layout.log_root,
    ] {
        std::fs::create_dir_all(directory).map_err(|source| LayoutError::CreateDirectory {
            path: directory.clone(),
            source,
        })?;
    }
    Ok(())
}
