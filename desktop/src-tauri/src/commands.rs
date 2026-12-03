use std::path::{Path, PathBuf};

use tauri::Manager;

use crate::{
    db::open_existing_database,
    error::PublicError,
    file_transfer::{TransferOutcome, TransferReservation},
    library::{
        AudioFileRecord, LibraryRecord, ScanSummary, list_libraries as query_libraries,
        scan_library as scan_library_into_database, search_audio_files,
    },
    source_path::resolve_batch,
    soundseeker::SoundSeekerIndexStatus,
    state::AppState,
    transfer_intent::DragIntent,
    worker::{CancellationReceipt, RequestScheduling, RequestScope},
};

#[cfg(not(feature = "portable-distribution"))]
use crate::soundseeker::inspect_default_index;

#[tauri::command]
pub async fn worker_diagnostics(
    state: tauri::State<'_, AppState>,
) -> Result<serde_json::Value, PublicError> {
    let layout = state.layout.clone();
    let worker = state.worker.clone();
    tauri::async_runtime::spawn_blocking(move || crate::diagnostics::collect(&layout, &worker))
        .await
        .map_err(|error| PublicError::operation(error.to_string()))
}

#[tauri::command]
pub async fn export_diagnostics(
    state: tauri::State<'_, AppState>,
    directory: String,
) -> Result<serde_json::Value, PublicError> {
    let layout = state.layout.clone();
    let worker = state.worker.clone();
    tauri::async_runtime::spawn_blocking(move || {
        crate::diagnostics::export(&layout, &worker, Path::new(&directory))
    })
    .await
    .map_err(|error| PublicError::operation(error.to_string()))?
    .map_err(PublicError::operation)
}

#[tauri::command]
pub async fn inspect_soundseeker_index() -> Result<SoundSeekerIndexStatus, PublicError> {
    #[cfg(feature = "portable-distribution")]
    {
        Ok(SoundSeekerIndexStatus {
            detected: false,
            index_root: None,
            library_count: 0,
            discovered_count: 0,
            browsable_count: 0,
            searchable_count: 0,
            ready_for_import: false,
            libraries: Vec::new(),
        })
    }
    #[cfg(not(feature = "portable-distribution"))]
    {
        tauri::async_runtime::spawn_blocking(|| {
            inspect_default_index().map_err(|error| PublicError::operation(error.to_string()))
        })
        .await
        .map_err(|error| PublicError::operation(format!("index inspection task failed: {error}")))?
    }
}

#[tauri::command]
pub async fn list_libraries(
    state: tauri::State<'_, AppState>,
) -> Result<Vec<LibraryRecord>, PublicError> {
    let database_path = state.layout.database_path.clone();
    tauri::async_runtime::spawn_blocking(move || list_libraries_from_database(&database_path))
        .await
        .map_err(|error| PublicError::operation(format!("library list task failed: {error}")))?
}

fn list_libraries_from_database(database_path: &Path) -> Result<Vec<LibraryRecord>, PublicError> {
    let connection = open_existing_database(database_path).map_err(PublicError::database)?;
    query_libraries(&connection).map_err(Into::into)
}

#[tauri::command]
pub async fn read_startup_catalog(app: tauri::AppHandle) -> Option<serde_json::Value> {
    let database_path = app.state::<AppState>().layout.database_path.clone();
    tauri::async_runtime::spawn_blocking(move || {
        crate::startup_catalog::read_startup_catalog(&database_path)
    })
    .await
    .ok()
    .flatten()
}

#[tauri::command]
pub async fn list_library_workspaces(
    state: tauri::State<'_, AppState>,
) -> Result<serde_json::Value, PublicError> {
    let database_path = state.layout.database_path.clone();
    tauri::async_runtime::spawn_blocking(move || {
        crate::startup_catalog::list_library_workspaces(&database_path)
    })
    .await
    .map_err(|error| PublicError::operation(format!("workspace list task failed: {error}")))?
}

#[tauri::command]
pub async fn scan_library(
    app: tauri::AppHandle,
    state: tauri::State<'_, AppState>,
    root: String,
) -> Result<ScanSummary, PublicError> {
    let database_path = state.layout.database_path.clone();
    let root_path = PathBuf::from(root);
    let scan_root = root_path.clone();
    let summary = tauri::async_runtime::spawn_blocking(move || {
        let mut connection = open_existing_database(&database_path)?;
        scan_library_into_database(&mut connection, &scan_root)
            .map_err(|error| rusqlite::Error::ToSqlConversionFailure(Box::new(error)))
    })
    .await
    .map_err(|error| PublicError::operation(format!("scan task failed: {error}")))?
    .map_err(PublicError::database)?;

    app.asset_protocol_scope()
        .allow_directory(&root_path, true)
        .map_err(|error| PublicError::operation(format!("preview scope failed: {error}")))?;
    Ok(summary)
}

#[tauri::command]
pub async fn search_audio(
    state: tauri::State<'_, AppState>,
    query: String,
    limit: Option<usize>,
) -> Result<Vec<AudioFileRecord>, PublicError> {
    let database_path = state.layout.database_path.clone();
    tauri::async_runtime::spawn_blocking(move || {
        search_audio_from_database(&database_path, &query, limit)
    })
    .await
    .map_err(|error| PublicError::operation(format!("audio search task failed: {error}")))?
}

fn search_audio_from_database(
    database_path: &Path,
    query: &str,
    limit: Option<usize>,
) -> Result<Vec<AudioFileRecord>, PublicError> {
    let connection = open_existing_database(database_path).map_err(PublicError::database)?;
    search_audio_files(&connection, query, limit.unwrap_or(200)).map_err(Into::into)
}

#[tauri::command]
pub async fn worker_request(
    state: tauri::State<'_, AppState>,
    method: String,
    params: serde_json::Value,
    scheduling: Option<RequestScheduling>,
) -> Result<serde_json::Value, PublicError> {
    let layout = state.layout.clone();
    let worker = state.worker.clone();
    tauri::async_runtime::spawn_blocking(move || {
        worker.request_scheduled(&layout, &method, params, scheduling)
    })
    .await
    .map_err(|error| PublicError::operation(error.to_string()))?
}

#[tauri::command]
pub fn reserve_worker_request(
    state: tauri::State<'_, AppState>,
    scope: RequestScope,
    owner: Option<String>,
    request: tauri::ipc::Request<'_>,
) -> Result<RequestScheduling, PublicError> {
    if let tauri::ipc::InvokeBody::Json(payload) = request.body() {
        if payload.get("owner").is_some_and(serde_json::Value::is_null) {
            return Err(PublicError::operation("Invalid worker request owner"));
        }
    }
    state.worker.reserve_owned(scope, owner)
}

#[tauri::command]
pub async fn cancel_worker_request(
    state: tauri::State<'_, AppState>,
    scheduling: RequestScheduling,
) -> Result<CancellationReceipt, PublicError> {
    let worker = state.worker.clone();
    tauri::async_runtime::spawn_blocking(move || worker.cancel_worker_request(scheduling))
        .await
        .map_err(|error| PublicError::operation(error.to_string()))?
}

#[tauri::command]
pub async fn transfer_files(
    app: tauri::AppHandle,
    state: tauri::State<'_, AppState>,
    file_ids: Vec<i64>,
    clipboard: bool,
    drag_intent: Option<DragIntent>,
) -> Result<TransferOutcome, PublicError> {
    if file_ids.is_empty() || file_ids.len() > 500 {
        return Err(PublicError::operation("Select between 1 and 500 files"));
    }
    let Some(reservation) = TransferReservation::try_acquire() else {
        return Ok(TransferOutcome::not_started());
    };
    let permit = if clipboard {
        None
    } else {
        let Some(intent) = drag_intent else {
            return Ok(TransferOutcome::not_started());
        };
        let Some(permit) = state
            .transfer_intents
            .register(intent)
            .map_err(PublicError::operation)?
        else {
            return Ok(TransferOutcome::not_started());
        };
        Some(permit)
    };
    let database_path = state.layout.database_path.clone();
    let paths = tauri::async_runtime::spawn_blocking(move || resolve_batch(&database_path, &file_ids))
    .await
    .map_err(|error| PublicError::operation(error.to_string()))??;
    if permit.as_ref().is_some_and(|intent| !intent.is_pending()) {
        return Ok(TransferOutcome::not_started());
    }
    let (sender, receiver) = std::sync::mpsc::channel();
    app.run_on_main_thread(move || {
        let _ = sender.send(crate::file_transfer::transfer_reserved(
            paths,
            clipboard,
            reservation,
            permit,
        ));
    })
    .map_err(|error| PublicError::operation(error.to_string()))?;
    tauri::async_runtime::spawn_blocking(move || {
        receiver.recv().map_err(|error| error.to_string())?
    })
    .await
    .map_err(|error| PublicError::operation(error.to_string()))?
    .map_err(PublicError::operation)
}

#[tauri::command]
pub async fn transfer_clip(
    app: tauri::AppHandle,
    state: tauri::State<'_, AppState>,
    token: String,
    clipboard: bool,
    drag_intent: Option<DragIntent>,
) -> Result<TransferOutcome, PublicError> {
    let Some(reservation) = TransferReservation::try_acquire() else {
        return Ok(TransferOutcome::not_started());
    };
    let permit = if clipboard {
        None
    } else {
        let Some(intent) = drag_intent else {
            return Ok(TransferOutcome::not_started());
        };
        let Some(permit) = state
            .transfer_intents
            .register(intent)
            .map_err(PublicError::operation)?
        else {
            return Ok(TransferOutcome::not_started());
        };
        Some(permit)
    };
    let data_root = state.layout.data_root.clone();
    let path = tauri::async_runtime::spawn_blocking(move || {
        crate::file_transfer::resolve_clip(&data_root, &token)
    })
    .await
    .map_err(|error| PublicError::operation(error.to_string()))?
    .map_err(PublicError::operation)?;
    if permit.as_ref().is_some_and(|intent| !intent.is_pending()) {
        return Ok(TransferOutcome::not_started());
    }
    let (sender, receiver) = std::sync::mpsc::channel();
    app.run_on_main_thread(move || {
        let _ = sender.send(crate::file_transfer::transfer_reserved(
            vec![path],
            clipboard,
            reservation,
            permit,
        ));
    })
    .map_err(|error| PublicError::operation(error.to_string()))?;
    tauri::async_runtime::spawn_blocking(move || {
        receiver.recv().map_err(|error| error.to_string())?
    })
    .await
    .map_err(|error| PublicError::operation(error.to_string()))?
    .map_err(PublicError::operation)
}

#[tauri::command]
pub async fn create_transfer_intent(
    state: tauri::State<'_, AppState>,
) -> Result<DragIntent, PublicError> {
    state
        .transfer_intents
        .issue()
        .map_err(PublicError::operation)
}

#[tauri::command]
pub async fn cancel_transfer_intent(
    state: tauri::State<'_, AppState>,
    intent: DragIntent,
) -> Result<(), PublicError> {
    state
        .transfer_intents
        .cancel(intent)
        .map_err(PublicError::operation)
}

#[tauri::command]
pub async fn reveal_file(
    state: tauri::State<'_, AppState>,
    file_id: i64,
) -> Result<(), PublicError> {
    let database_path = state.layout.database_path.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let paths = resolve_batch(&database_path, &[file_id])?;
        let mut selection = std::ffi::OsString::from("/select,");
        selection.push(&paths[0]);
        std::process::Command::new("explorer.exe")
            .arg(selection)
            .spawn()
            .map_err(|error| PublicError::operation(error.to_string()))?;
        Ok(())
    })
    .await
    .map_err(|error| PublicError::operation(error.to_string()))?
}

#[cfg(test)]
mod database_hotpath_tests {
    use super::{list_libraries_from_database, search_audio_from_database};

    #[test]
    fn database_helpers_preserve_stored_counts_browse_limits_and_keyword_results() {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("app.sqlite3");
        let connection = crate::db::open_database(&database_path).unwrap();
        connection.execute_batch(
            "INSERT INTO libraries(id,name,root_path,file_count,failed_count,created_at,updated_at)
             VALUES('library','Library','E:/synthetic',157738,7,'before','before');
             WITH RECURSIVE numbers(number) AS (SELECT 1 UNION ALL SELECT number+1 FROM numbers WHERE number<502)
             INSERT INTO audio_files(library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,available,created_at)
             SELECT 'library','E:/synthetic/metal-' || number || '.wav','metal-' || number || '.wav','metal','wav','E:/synthetic',4,1,number<=501,'before' FROM numbers;",
        ).unwrap();
        drop(connection);
        let libraries = list_libraries_from_database(&database_path).unwrap();
        assert_eq!(libraries.len(), 1);
        assert_eq!(libraries[0].file_count, 157738);
        assert_eq!(libraries[0].failed_count, 7);
        assert_eq!(
            search_audio_from_database(&database_path, "", None)
                .unwrap()
                .len(),
            200
        );
        assert_eq!(
            search_audio_from_database(&database_path, "", Some(0))
                .unwrap()
                .len(),
            1
        );
        assert_eq!(
            search_audio_from_database(&database_path, "metal", Some(999))
                .unwrap()
                .len(),
            500
        );
        assert!(
            search_audio_from_database(&database_path, "wind", None)
                .unwrap()
                .is_empty()
        );
    }

    #[test]
    fn database_helpers_report_missing_and_future_schema_without_bootstrapping() {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("app.sqlite3");
        assert_eq!(
            list_libraries_from_database(&database_path)
                .unwrap_err()
                .code,
            "database_unavailable"
        );
        assert_eq!(
            search_audio_from_database(&database_path, "", None)
                .unwrap_err()
                .code,
            "database_unavailable"
        );
        assert!(!database_path.exists());
        let connection = crate::db::open_database(&database_path).unwrap();
        connection
            .execute("INSERT INTO schema_migrations SELECT MAX(version)+1,'future' FROM schema_migrations", [])
            .unwrap();
        drop(connection);
        assert!(
            list_libraries_from_database(&database_path)
                .unwrap_err()
                .message
                .contains("future")
        );
        assert!(
            search_audio_from_database(&database_path, "", None)
                .unwrap_err()
                .message
                .contains("future")
        );
    }

    #[test]
    fn database_helpers_read_during_an_unrelated_writer_transaction() {
        let temp = tempfile::tempdir().unwrap();
        let database_path = temp.path().join("app.sqlite3");
        let writer = crate::db::open_database(&database_path).unwrap();
        writer
            .execute_batch("BEGIN IMMEDIATE; INSERT INTO app_settings VALUES('held','{}','now');")
            .unwrap();
        let (sender, receiver) = std::sync::mpsc::channel();
        let reader = std::thread::spawn(move || {
            let libraries = list_libraries_from_database(&database_path);
            let audio = search_audio_from_database(&database_path, "", None);
            sender.send((libraries, audio)).unwrap();
        });
        let result = receiver.recv_timeout(std::time::Duration::from_secs(2));
        assert!(!writer.is_autocommit());
        writer.execute_batch("ROLLBACK").unwrap();
        reader.join().unwrap();
        let (libraries, audio) =
            result.expect("command database helpers blocked on unrelated writer");
        assert!(libraries.unwrap().is_empty());
        assert!(audio.unwrap().is_empty());
    }
}
