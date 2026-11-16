use parking_lot::Mutex;
use serde_json::{Value, json};
use std::{
    fs::{File, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    process::{Child, ExitStatus},
};

#[derive(Debug)]
pub(super) struct LifecycleLog {
    file: Mutex<File>,
    session: String,
    dump_root: PathBuf,
}

impl LifecycleLog {
    pub(super) fn open(path: &Path, session: &str) -> Result<Self, String> {
        let file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(path)
            .map_err(|error| format!("Cannot open worker lifecycle log: {error}"))?;
        Ok(Self {
            file: Mutex::new(file),
            session: session.to_owned(),
            dump_root: path
                .parent()
                .ok_or("Lifecycle log directory is missing")?
                .join("worker-dumps"),
        })
    }

    pub(super) fn record(&self, worker_pid: u32, event: &str, details: Value) {
        let entry = json!({"time": chrono::Utc::now().to_rfc3339(), "session": self.session,
            "desktopPid": std::process::id(), "workerPid": worker_pid, "event": event, "details": details});
        let mut file = self.file.lock();
        if let Err(error) = writeln!(file, "{entry}").and_then(|_| file.flush()) {
            eprintln!("Worker lifecycle log write failed: {error}");
        }
    }

    pub(super) fn capture_dump(&self, child: &mut Child, reason: &str) {
        self.record(
            child.id(),
            "dump_capture_started",
            json!({"type": "MiniDumpNormal"}),
        );
        let result = super::minidump::capture(child, &self.dump_root, reason);
        self.record(child.id(), "dump_capture_finished", result);
    }
}

pub(super) fn exit_status(status: Option<ExitStatus>) -> Value {
    match status {
        Some(status) => json!({"exited": true, "code": status.code(),
            "hex": status.code().map(|code| format!("0x{:08X}", code as u32))}),
        None => json!({"exited": false}),
    }
}

#[cfg(test)]
mod dump_tests {
    use super::super::minidump;
    use std::process::{Command, Stdio};

    #[test]
    fn capture_is_only_enabled_for_unexpected_response_eof() {
        assert!(minidump::eligible(
            "AI worker response stream closed (EOF)",
            false,
            0,
            0
        ));
        assert!(!minidump::eligible(
            "AI worker owner dropped (shutdown or connection replacement)",
            false,
            0,
            0
        ));
        assert!(!minidump::eligible(
            "AI worker response stream closed (EOF)",
            true,
            0,
            0
        ));
        assert!(!minidump::eligible(
            "AI worker response stream closed (EOF)",
            false,
            3,
            0
        ));
        assert!(!minidump::eligible(
            "AI worker response stream closed (EOF)",
            false,
            0,
            64 * 1024 * 1024
        ));
    }

    #[cfg(windows)]
    #[test]
    fn dump_contains_threads_and_modules_without_killing_target() {
        use std::os::windows::process::CommandExt;
        let directory = tempfile::tempdir().unwrap();
        let mut child = Command::new("powershell.exe")
            .args(["-NoProfile", "-Command", "Start-Sleep -Seconds 30"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(0x08000000)
            .spawn()
            .unwrap();
        let result = minidump::capture(
            &mut child,
            directory.path(),
            "AI worker response stream closed (EOF)",
        );
        let still_alive = child.try_wait().unwrap().is_none();
        let _ = child.kill();
        let _ = child.wait();
        assert_eq!(result["state"], "captured", "{result}");
        assert!(still_alive);
        let bytes = std::fs::read(result["path"].as_str().unwrap()).unwrap();
        assert_eq!(&bytes[..4], b"MDMP");
        let count = u32::from_le_bytes(bytes[8..12].try_into().unwrap()) as usize;
        let start = u32::from_le_bytes(bytes[12..16].try_into().unwrap()) as usize;
        let streams: Vec<_> = (0..count)
            .map(|index| {
                let offset = start + index * 12;
                u32::from_le_bytes(bytes[offset..offset + 4].try_into().unwrap())
            })
            .collect();
        assert!(streams.contains(&3) && streams.contains(&4));
        assert!(!streams.contains(&9));
    }
}
