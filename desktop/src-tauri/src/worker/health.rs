use std::{path::Path, process::Command};

use crate::{error::PublicError, portable::PortableLayout};

pub(super) fn failure(
    code: &'static str,
    message: impl Into<String>,
    retryable: bool,
) -> PublicError {
    PublicError {
        code,
        message: message.into(),
        retryable,
    }
}

fn require_executable(path: &Path) -> Result<(), PublicError> {
    let component = if path.file_name().is_some_and(|name| name == "python.exe") {
        ".venv/Scripts/python.exe"
    } else {
        "resources/worker/sfx-worker.exe"
    };
    match std::fs::metadata(path) {
        Ok(metadata) if metadata.is_file() => Ok(()),
        Ok(_) => Err(failure(
            "worker_runtime_missing",
            format!(
                "AI 后台运行文件缺失或不是文件：{}；请检查完整程序包后重试。",
                component
            ),
            false,
        )),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Err(failure(
            "worker_runtime_missing",
            format!(
                "AI 后台运行文件缺失：{}；请检查完整程序包后重试。",
                component
            ),
            false,
        )),
        Err(error) => Err(failure(
            "worker_runtime_unreadable",
            format!("无法检查 AI 后台运行文件：{component}；{error}"),
            false,
        )),
    }
}

pub(super) fn command(
    layout: &PortableLayout,
) -> Result<(Command, std::path::PathBuf), PublicError> {
    let packaged = layout.resource_root.join("worker/sfx-worker.exe");
    #[cfg(not(feature = "portable-distribution"))]
    if matches!(std::fs::metadata(&packaged), Err(error) if error.kind() == std::io::ErrorKind::NotFound)
    {
        if let Some(project) = super::development_root(&layout.executable_dir) {
            let python = project.join(".venv/Scripts/python.exe");
            require_executable(&python)?;
            let mut command = Command::new(python);
            command.args(["-u", "-m", "sfx_model_kit.desktop_worker"]);
            command.env("PYTHONPATH", project.join("src"));
            command.current_dir(&project);
            return Ok((command, project.join("models")));
        }
    }
    require_executable(&packaged)?;
    Ok((Command::new(packaged), layout.resource_root.join("models")))
}

impl super::WorkerHost {
    pub fn diagnostics(&self, layout: &PortableLayout) -> serde_json::Value {
        let runtime_failure = command(layout).err();
        let host = self.0.state.lock();
        let ready = host
            .worker
            .as_ref()
            .is_some_and(|worker| worker.connection.router.check_alive().is_ok());
        let disconnected = host.worker.is_some() && !ready;
        let active_failure = host.last_failure.as_ref().filter(|error| {
            !matches!(
                error.code,
                "worker_runtime_missing" | "worker_runtime_unreadable"
            ) || runtime_failure.is_some()
        });
        let recent_starts = host
            .starts
            .iter()
            .filter(|started| started.elapsed() < std::time::Duration::from_secs(60))
            .count();
        let state = if host.starting {
            "starting"
        } else if ready {
            "ready"
        } else if runtime_failure.is_some() {
            "unavailable"
        } else if disconnected {
            "disconnected"
        } else if active_failure.is_some() {
            "failed"
        } else {
            "idle"
        };
        let current = if ready || host.starting {
            None
        } else {
            runtime_failure
                .as_ref()
                .map(|error| error.code)
                .or_else(|| disconnected.then_some("worker_disconnected"))
                .or_else(|| active_failure.map(|error| error.code))
        };
        serde_json::json!({"state":state, "recentStarts":recent_starts,
            "restartLimited":!ready && recent_starts >= 3,
            "runtimeAvailable":runtime_failure.is_none(), "currentFailureCode":current,
            "lastFailureCode":host.last_failure.as_ref().map(|error| error.code)})
    }
}
