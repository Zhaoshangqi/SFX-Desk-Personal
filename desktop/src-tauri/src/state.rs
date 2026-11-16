use std::path::{Path, PathBuf};

use crate::{
    db::open_database,
    portable::{LayoutError, PortableLayout, initialize_layout, resolve_layout},
};

#[derive(Debug, Clone)]
pub struct AppState {
    pub layout: PortableLayout,
    pub worker: crate::worker::WorkerHost,
    pub transfer_intents: std::sync::Arc<crate::transfer_intent::IntentRegistry>,
}

#[derive(Debug, thiserror::Error)]
pub enum StateError {
    #[cfg(feature = "portable-distribution")]
    #[error(transparent)]
    Runtime(#[from] crate::portable_runtime::PortableRuntimeError),
    #[error(transparent)]
    Layout(#[from] LayoutError),
    #[error(transparent)]
    Ownership(#[from] crate::ownership::OwnershipError),
    #[error("failed to initialize database: {0}")]
    Database(#[from] rusqlite::Error),
    #[error(
        "configured profile app.sqlite3 must be an existing initialized database at {path}: {source}"
    )]
    ConfiguredDatabase {
        path: PathBuf,
        source: rusqlite::Error,
    },
    #[error("failed to resolve the running executable: {0}")]
    CurrentExecutable(#[source] std::io::Error),
}

impl AppState {
    pub fn initialize(
        executable_path: &Path,
        explicit_data_root: Option<&Path>,
    ) -> Result<Self, StateError> {
        let layout = resolve_layout(executable_path, explicit_data_root)?;
        #[cfg(feature = "portable-distribution")]
        crate::portable_runtime::validate_resources(&layout)?;
        let _configured_database = if layout.requires_existing_database {
            let connection = rusqlite::Connection::open_with_flags(
                &layout.database_path,
                rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY,
            )
            .map_err(|source| StateError::ConfiguredDatabase {
                path: layout.database_path.clone(),
                source,
            })?;
            connection
                .query_row(
                    "SELECT version FROM main.schema_migrations WHERE version=1",
                    [],
                    |row| row.get::<_, i64>(0),
                )
                .map_err(|source| StateError::ConfiguredDatabase {
                    path: layout.database_path.clone(),
                    source,
                })?;
            Some(connection)
        } else {
            None
        };
        let owner = crate::ownership::DesktopOwner::acquire(&layout.data_root)?;
        initialize_layout(&layout)?;
        open_database(&layout.database_path)?;
        Ok(Self {
            layout,
            worker: crate::worker::WorkerHost::new(owner),
            transfer_intents: std::sync::Arc::default(),
        })
    }

    pub fn from_environment() -> Result<Self, StateError> {
        let executable_path = std::env::current_exe().map_err(StateError::CurrentExecutable)?;
        #[cfg(not(feature = "portable-distribution"))]
        let explicit_data_root = std::env::var_os("SFX_DESK_DATA_ROOT").map(PathBuf::from);
        #[cfg(feature = "portable-distribution")]
        let explicit_data_root: Option<PathBuf> = None;
        Self::initialize(&executable_path, explicit_data_root.as_deref())
    }
}
