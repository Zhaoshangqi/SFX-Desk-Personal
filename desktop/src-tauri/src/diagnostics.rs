use crate::{portable::PortableLayout, worker::WorkerHost};
use serde_json::{Value, json};
use std::{
    collections::VecDeque,
    fs::{File, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    path::Path,
};

const MAX_LOG_BYTES: u64 = 256 * 1024;
const MAX_REPORT_BYTES: usize = 256 * 1024;
const MAX_EVENTS: usize = 100;

fn lifecycle(path: &Path) -> Value {
    let read = || -> std::io::Result<Value> {
        let metadata = std::fs::symlink_metadata(path)?;
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if metadata.file_attributes() & 0x400 != 0 {
                return Err(std::io::Error::other("linked log omitted"));
            }
        }
        if !metadata.is_file() || metadata.file_type().is_symlink() {
            return Err(std::io::Error::other("not a regular log"));
        }
        let mut file = File::open(path)?;
        let length = file.metadata()?.len();
        let start = length.saturating_sub(MAX_LOG_BYTES);
        file.seek(SeekFrom::Start(start))?;
        let mut bytes = Vec::new();
        file.take(MAX_LOG_BYTES).read_to_end(&mut bytes)?;
        let mut lines = bytes.split(|byte| *byte == b'\n');
        if start > 0 {
            lines.next();
        }
        let mut events = VecDeque::new();
        let mut truncated = start > 0;
        for line in lines {
            let Ok(value) = serde_json::from_slice::<Value>(line) else {
                continue;
            };
            let Some(event) = value["event"].as_str() else {
                continue;
            };
            if !matches!(
                event,
                "spawned"
                    | "ready"
                    | "connection_failed"
                    | "terminated"
                    | "dump_capture_started"
                    | "dump_capture_finished"
            ) {
                continue;
            }
            let Some(time) = value["time"]
                .as_str()
                .filter(|time| time.len() <= 40)
                .and_then(|time| chrono::DateTime::parse_from_rfc3339(time).ok())
            else {
                continue;
            };
            let mut safe =
                json!({"event":event, "time":time.with_timezone(&chrono::Utc).to_rfc3339()});
            if event == "terminated" {
                if let Some(code) = value["details"]["statusAfter"]["code"]
                    .as_i64()
                    .filter(|code| i32::try_from(*code).is_ok())
                {
                    safe["exitCode"] = json!(code);
                }
            }
            events.push_back(safe);
            if events.len() > MAX_EVENTS {
                events.pop_front();
                truncated = true;
            }
        }
        Ok(json!({"state":"available", "truncated":truncated, "events":events}))
    };
    match read() {
        Ok(value) => value,
        Err(error) => {
            json!({"state":if error.kind() == std::io::ErrorKind::NotFound { "missing" } else { "unreadable" }, "truncated":false, "events":[]})
        }
    }
}

pub fn collect(layout: &PortableLayout, worker: &WorkerHost) -> Value {
    json!({"schemaVersion":1, "createdAtUtc":chrono::Utc::now().to_rfc3339(),
        "appVersion":env!("CARGO_PKG_VERSION"), "platform":std::env::consts::OS,
        "architecture":std::env::consts::ARCH, "portableDistribution":cfg!(feature = "portable-distribution"),
        "worker":worker.diagnostics(layout),
        "lifecycle":lifecycle(&layout.log_root.join("worker-lifecycle.jsonl"))})
}

fn local_non_c(path: &Path) -> bool {
    #[cfg(windows)]
    {
        use std::path::{Component, Prefix};
        path.is_absolute()
            && matches!(path.components().next(), Some(Component::Prefix(prefix))
            if matches!(prefix.kind(), Prefix::Disk(drive) | Prefix::VerbatimDisk(drive) if drive.to_ascii_uppercase() != b'C'))
    }
    #[cfg(not(windows))]
    {
        path.is_absolute()
    }
}

pub fn export(
    layout: &PortableLayout,
    worker: &WorkerHost,
    directory: &Path,
) -> Result<Value, String> {
    if !local_non_c(directory) {
        return Err("请选择本地非 C 盘目录，诊断文件不会写入系统盘或网络位置。".into());
    }
    let directory =
        std::fs::canonicalize(directory).map_err(|_| "无法访问导出目录，请选择已有的可写目录。")?;
    if !local_non_c(&directory) || !directory.is_dir() {
        return Err("导出目录的实际位置必须是本地非 C 盘目录。".into());
    }
    let bytes =
        serde_json::to_vec_pretty(&collect(layout, worker)).map_err(|_| "无法生成诊断报告。")?;
    if bytes.len() > MAX_REPORT_BYTES {
        return Err("诊断报告超过大小限制。".into());
    }
    let path = directory.join(format!("sfx-diagnostics-{}.json", uuid::Uuid::new_v4()));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&path)
        .map_err(|_| "无法创建诊断文件，请检查目录权限和可用空间。")?;
    if let Err(error) = file.write_all(&bytes).and_then(|_| file.sync_all()) {
        drop(file);
        let _ = std::fs::remove_file(&path);
        return Err(format!("诊断文件写入失败：{error}"));
    }
    Ok(json!({"path":path, "bytes":bytes.len()}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn fixture() -> (tempfile::TempDir, PortableLayout, WorkerHost) {
        let directory = tempfile::tempdir().unwrap();
        let layout =
            crate::portable::resolve_layout(&directory.path().join("desktop.exe"), None).unwrap();
        crate::portable::initialize_layout(&layout).unwrap();
        let host =
            WorkerHost::new(crate::ownership::DesktopOwner::acquire(&layout.data_root).unwrap());
        (directory, layout, host)
    }

    #[test]
    fn report_is_available_without_starting_worker_and_omits_private_fields() {
        let (_directory, layout, host) = fixture();
        let log = json!({"time":"2026-12-03T00:00:00Z", "event":"terminated", "session":"private-session", "details":{"statusAfter":{"code":7}, "path":"E:/Private/secret.wav", "reason":"token=private"}});
        std::fs::write(
            layout.log_root.join("worker-lifecycle.jsonl"),
            format!("{log}\nnot-json\n"),
        )
        .unwrap();
        let report = collect(&layout, &host);
        assert_eq!(report["schemaVersion"], 1);
        assert_eq!(report["worker"]["recentStarts"], 0);
        assert_eq!(report["worker"]["state"], "unavailable");
        assert_eq!(
            report["worker"]["currentFailureCode"],
            "worker_runtime_missing"
        );
        assert_eq!(report["lifecycle"]["events"][0]["exitCode"], 7);
        let text = report.to_string();
        for secret in [
            "Private",
            "secret.wav",
            "token",
            "private-session",
            "details",
            "reason",
        ] {
            assert!(!text.contains(secret), "{text}");
        }
        assert!(!layout.log_root.join("worker.log").exists());
    }

    #[test]
    fn log_tail_is_bounded_and_unknown_events_are_not_exported() {
        let (_directory, layout, host) = fixture();
        let mut log = "x".repeat(300_000);
        log.push('\n');
        for _ in 0..105 {
            log.push_str("{\"time\":\"2026-12-03T00:00:00Z\",\"event\":\"ready\"}\n");
        }
        log.push_str("{\"time\":\"private-time\",\"event\":\"private-event\"}\n");
        std::fs::write(layout.log_root.join("worker-lifecycle.jsonl"), log).unwrap();
        let report = collect(&layout, &host);
        assert_eq!(report["lifecycle"]["truncated"], true);
        assert_eq!(report["lifecycle"]["events"].as_array().unwrap().len(), 100);
        assert!(!report.to_string().contains("private"));
        assert!(report.to_string().len() < 256 * 1024);
    }

    #[test]
    fn export_uses_unique_files_without_worker_or_database_access() {
        let (directory, layout, host) = fixture();
        let first = export(&layout, &host, directory.path()).unwrap();
        let second = export(&layout, &host, directory.path()).unwrap();
        assert_ne!(first["path"], second["path"]);
        let bytes = std::fs::read(first["path"].as_str().unwrap()).unwrap();
        assert_eq!(bytes.len() as u64, first["bytes"].as_u64().unwrap());
        assert_eq!(
            serde_json::from_slice::<Value>(&bytes).unwrap()["schemaVersion"],
            1
        );
        assert!(!layout.database_path.exists());
        assert!(!layout.log_root.join("worker.log").exists());
    }

    #[test]
    fn restoring_runtime_clears_the_current_missing_state_without_claiming_readiness() {
        let (_directory, layout, host) = fixture();
        let _ = host.request_scheduled(&layout, "health", json!({}), None);
        std::fs::create_dir_all(layout.resource_root.join("worker")).unwrap();
        std::fs::write(
            layout.resource_root.join("worker/sfx-worker.exe"),
            b"presence fixture only",
        )
        .unwrap();
        let report = collect(&layout, &host);
        assert_eq!(report["worker"]["state"], "idle");
        assert_eq!(report["worker"]["currentFailureCode"], Value::Null);
        assert_eq!(
            report["worker"]["lastFailureCode"],
            "worker_runtime_missing"
        );
        assert_eq!(report["worker"]["recentStarts"], 0);
    }

    #[cfg(windows)]
    #[test]
    fn c_drive_and_network_destinations_are_rejected_before_writing() {
        let (_directory, layout, host) = fixture();
        for path in [
            r"C:\Windows",
            r"\\?\C:\Windows",
            r"\\server\share",
            r"\\.\C:\Windows",
            "relative",
        ] {
            assert!(export(&layout, &host, Path::new(path)).is_err());
        }
    }

    #[cfg(windows)]
    #[test]
    fn junction_to_c_is_rejected_using_its_actual_destination() {
        use std::os::windows::process::CommandExt;
        let (directory, layout, host) = fixture();
        let alias = directory.path().join("c-alias");
        let status = std::process::Command::new("powershell.exe")
            .args(["-NoProfile", "-NonInteractive", "-Command", "New-Item -ItemType Junction -Path $env:SFX_DIAGNOSTIC_LINK -Target 'C:\\Windows' -ErrorAction Stop | Out-Null"])
            .env("SFX_DIAGNOSTIC_LINK", &alias)
            .env("PSModuleAnalysisCachePath", directory.path().join("ps-modules"))
            .creation_flags(0x08000000)
            .status().unwrap();
        assert!(status.success());
        let result = export(&layout, &host, &alias);
        std::fs::remove_dir(&alias).unwrap();
        assert!(result.unwrap_err().contains("实际位置"));
    }
}
