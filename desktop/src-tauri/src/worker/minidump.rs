use serde_json::{Value, json};
use std::{fs, path::Path, process::Child, time::Instant};

static DUMP_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());
const MAX_DUMPS: usize = 3;
const MAX_EXISTING_BYTES: u64 = 64 * 1024 * 1024;

pub(super) fn eligible(reason: &str, exited: bool, count: usize, bytes: u64) -> bool {
    reason == "AI worker response stream closed (EOF)"
        && !exited
        && count < MAX_DUMPS
        && bytes < MAX_EXISTING_BYTES
}

pub(super) fn capture(child: &mut Child, directory: &Path, reason: &str) -> Value {
    if reason != "AI worker response stream closed (EOF)" {
        return json!({"state": "skipped", "reason": "expected_shutdown"});
    }
    match child.try_wait() {
        Ok(Some(status)) => {
            return json!({"state": "skipped", "reason": "already_exited", "code": status.code()});
        }
        Err(error) => return json!({"state": "failed", "error": error.to_string()}),
        Ok(None) => {}
    }
    let _guard = match DUMP_LOCK.lock() {
        Ok(guard) => guard,
        Err(_) => return json!({"state": "failed", "error": "Dump serialization lock is poisoned"}),
    };
    let result = capture_owned(child, directory, reason);
    match result {
        Ok(value) => value,
        Err(error) => json!({"state": "failed", "error": error}),
    }
}

fn capture_owned(child: &Child, directory: &Path, reason: &str) -> Result<Value, String> {
    capture_with_writer(directory, reason, child.id(), |file| {
        write_dump(child, file)
    })
}

fn capture_with_writer(
    directory: &Path,
    reason: &str,
    process_id: u32,
    writer: impl FnOnce(&fs::File) -> Result<(), String>,
) -> Result<Value, String> {
    fs::create_dir_all(directory).map_err(|error| error.to_string())?;
    if fs::symlink_metadata(directory)
        .map_err(|error| error.to_string())?
        .file_type()
        .is_symlink()
    {
        return Err("Dump directory cannot be a symbolic link".into());
    }
    let mut count = 0;
    let mut bytes = 0u64;
    for entry in fs::read_dir(directory).map_err(|error| error.to_string())? {
        let entry = entry.map_err(|error| error.to_string())?;
        let path = entry.path();
        let is_dump = path.extension().is_some_and(|extension| extension == "dmp");
        let is_temporary = path.extension().is_some_and(|extension| extension == "tmp");
        if entry.file_name().to_string_lossy().starts_with("worker-") && (is_dump || is_temporary) {
            let metadata = entry.metadata().map_err(|error| error.to_string())?;
            if metadata.is_file() {
                if is_dump && metadata.len() > 0 {
                    count += 1;
                }
                bytes = bytes.saturating_add(metadata.len());
            }
        }
    }
    if !eligible(reason, false, count, bytes) {
        return Ok(
            json!({"state": "skipped", "reason": "local_dump_quota", "count": count, "bytes": bytes}),
        );
    }
    let path = directory.join(format!(
        "worker-{}-{}.dmp",
        process_id,
        uuid::Uuid::new_v4()
    ));
    let temporary_path = path.with_extension("tmp");
    let file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temporary_path)
        .map_err(|error| error.to_string())?;
    let started = Instant::now();
    let result = (|| {
        writer(&file).map_err(|error| format!("{}: {error}", temporary_path.display()))?;
        file.sync_all().map_err(|error| error.to_string())?;
        let size = file.metadata().map_err(|error| error.to_string())?.len();
        if size == 0 {
            return Err("Dump writer produced an empty file".to_string());
        }
        Ok(size)
    })();
    drop(file);
    let result = result.and_then(|size| {
        fs::hard_link(&temporary_path, &path).map_err(|error| error.to_string())?;
        Ok(json!({"state": "captured", "path": path, "bytes": size,
                  "type": "MiniDumpNormal", "elapsedMs": started.elapsed().as_millis()}))
    });
    if let Err(error) = fs::remove_file(&temporary_path) {
        return Err(format!(
            "{}; failed to remove {}: {error}",
            result
                .as_ref()
                .err()
                .map(String::as_str)
                .unwrap_or("Dump captured"),
            temporary_path.display()
        ));
    }
    result
}

#[cfg(windows)]
fn write_dump(child: &Child, file: &fs::File) -> Result<(), String> {
    use std::{ffi::c_void, os::windows::io::AsRawHandle};
    #[link(name = "dbghelp")]
    unsafe extern "system" {
        fn MiniDumpWriteDump(
            process: *mut c_void,
            process_id: u32,
            output: *mut c_void,
            dump_type: u32,
            exception: *const c_void,
            streams: *const c_void,
            callback: *const c_void,
        ) -> i32;
    }
    let success = unsafe {
        MiniDumpWriteDump(
            child.as_raw_handle(),
            child.id(),
            file.as_raw_handle(),
            0,
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
        )
    };
    if success == 0 {
        return Err(std::io::Error::last_os_error().to_string());
    }
    Ok(())
}

#[cfg(not(windows))]
fn write_dump(_child: &Child, _file: &fs::File) -> Result<(), String> {
    Err("Worker minidumps require Windows".into())
}

#[cfg(test)]
#[path = "minidump_tests.rs"]
mod tests;
