use std::{
    fs::{File, OpenOptions},
    io::{self, Write},
    path::{Path, PathBuf},
};

pub const DESKTOP_LEASE: &str = ".desktop-owner.lock";
pub const WORKER_LEASE: &str = ".worker-owner.lock";

#[derive(Debug, thiserror::Error)]
pub enum OwnershipError {
    #[error(
        "数据目录已被另一个 SFX Desk 实例或后台任务占用：{0}。请返回已打开的窗口；不要删除锁文件或重复启动扫描。"
    )]
    InUse(PathBuf),
    #[error("无法保护数据目录 {path}：{source}")]
    Io { path: PathBuf, source: io::Error },
}

#[derive(Debug)]
pub struct DesktopOwner {
    _file: File,
    pub session: String,
}

fn open_lease(path: &Path, reset: bool) -> io::Result<File> {
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(reset)
            .share_mode(1)
            .open(path)
    }
    #[cfg(not(windows))]
    {
        let _ = (path, reset);
        Err(io::Error::new(
            io::ErrorKind::Unsupported,
            "Desktop process ownership currently requires Windows",
        ))
    }
}

fn lease_error(root: &Path, source: io::Error) -> OwnershipError {
    if matches!(source.raw_os_error(), Some(32 | 33)) {
        OwnershipError::InUse(root.to_owned())
    } else {
        OwnershipError::Io {
            path: root.to_owned(),
            source,
        }
    }
}

impl DesktopOwner {
    pub fn acquire(root: &Path) -> Result<Self, OwnershipError> {
        std::fs::create_dir_all(root).map_err(|error| lease_error(root, error))?;
        let mut file = open_lease(&root.join(DESKTOP_LEASE), true)
            .map_err(|error| lease_error(root, error))?;
        let worker = open_lease(&root.join(WORKER_LEASE), false)
            .map_err(|error| lease_error(root, error))?;
        let session = uuid::Uuid::new_v4().to_string();
        let metadata =
            serde_json::json!({"version": 1, "session": session, "pid": std::process::id()});
        file.set_len(0).map_err(|error| lease_error(root, error))?;
        file.write_all(metadata.to_string().as_bytes())
            .map_err(|error| lease_error(root, error))?;
        file.sync_all().map_err(|error| lease_error(root, error))?;
        drop(worker);
        Ok(Self {
            _file: file,
            session,
        })
    }
}
