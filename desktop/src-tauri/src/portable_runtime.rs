use std::{
    ffi::OsString,
    path::{Path, PathBuf},
};

use crate::portable::{LayoutError, PortableLayout, resolve_layout};

#[derive(Debug, thiserror::Error)]
pub enum PortableRuntimeError {
    #[error(transparent)]
    Layout(#[from] LayoutError),
    #[error(
        "portable distribution is missing bundled {component}: {path}; extract the complete package again; installed runtimes and development fallbacks are disabled"
    )]
    MissingResource {
        component: &'static str,
        path: PathBuf,
    },
    #[error(
        "cannot prepare WebView2 runtime permissions at {path}: {detail}; copy the complete package to a local writable NTFS folder and retry"
    )]
    Permissions { path: PathBuf, detail: String },
}

#[derive(Debug)]
pub struct PortableRuntime {
    pub layout: PortableLayout,
    pub browser_folder: PathBuf,
}

pub fn required_worker(layout: &PortableLayout) -> Result<PathBuf, PortableRuntimeError> {
    let path = layout.resource_root.join("worker/sfx-worker.exe");
    require_file(&path, "AI worker")?;
    Ok(path)
}

fn require_file(path: &Path, component: &'static str) -> Result<(), PortableRuntimeError> {
    if !path.is_file() {
        return Err(PortableRuntimeError::MissingResource {
            component,
            path: path.to_path_buf(),
        });
    }
    Ok(())
}

pub fn validate_resources(layout: &PortableLayout) -> Result<(), PortableRuntimeError> {
    required_worker(layout)?;
    require_file(
        &layout.resource_root.join("webview2/msedgewebview2.exe"),
        "WebView2 Fixed Runtime (including all sibling runtime files)",
    )
}

#[cfg(windows)]
fn permission_entry_is_safe(attributes: u32, is_symlink: bool) -> bool {
    !is_symlink && attributes & 0x400 == 0
}

#[cfg(windows)]
fn needs_runtime_permissions(major_version: u32, build_number: u32) -> bool {
    major_version == 10 && (10240..22000).contains(&build_number)
}

impl PortableRuntime {
    pub fn prepare_permissions(&self) -> Result<(), PortableRuntimeError> {
        #[cfg(windows)]
        {
            use std::os::windows::ffi::OsStringExt;
            use windows::{
                Wdk::System::SystemServices::RtlGetVersion,
                Win32::System::SystemInformation::{GetSystemDirectoryW, OSVERSIONINFOW},
            };
            let mut version = OSVERSIONINFOW {
                dwOSVersionInfoSize: std::mem::size_of::<OSVERSIONINFOW>() as u32,
                ..Default::default()
            };
            let status = unsafe { RtlGetVersion(&mut version) };
            if status.0 < 0 || version.dwMajorVersion == 0 {
                return Err(self.permission_error(format!("RtlGetVersion failed: {status:?}")));
            }
            if !needs_runtime_permissions(version.dwMajorVersion, version.dwBuildNumber) {
                return Ok(());
            }
            let mut buffer = vec![0u16; 32768];
            let length = unsafe { GetSystemDirectoryW(Some(&mut buffer)) } as usize;
            if length == 0 || length >= buffer.len() {
                return Err(self.permission_error("GetSystemDirectoryW failed"));
            }
            let system_directory = PathBuf::from(OsString::from_wide(&buffer[..length]));
            if let Some(mut command) = self.permission_command(
                version.dwMajorVersion,
                version.dwBuildNumber,
                &system_directory,
            )? {
                let output = command.output().map_err(|error| {
                    self.permission_error(format!("cannot run System32 icacls.exe: {error}"))
                })?;
                if !output.status.success() {
                    return Err(self.permission_error(format!(
                        "System32 icacls.exe failed: {}",
                        output.status
                    )));
                }
            }
        }
        Ok(())
    }

    #[cfg(windows)]
    fn permission_error(&self, detail: impl Into<String>) -> PortableRuntimeError {
        PortableRuntimeError::Permissions {
            path: self.browser_folder.clone(),
            detail: detail.into(),
        }
    }

    #[cfg(windows)]
    fn validate_permission_target(&self) -> Result<(), PortableRuntimeError> {
        use std::os::windows::fs::MetadataExt;
        if self.browser_folder != self.layout.executable_dir.join("resources/webview2")
            || !self.browser_folder.is_absolute()
            || self
                .browser_folder
                .components()
                .any(|component| matches!(component, std::path::Component::ParentDir))
        {
            return Err(self.permission_error(
                "permission target must be the package resources/webview2 directory",
            ));
        }
        let checked_metadata = |path: &Path| -> Result<std::fs::Metadata, PortableRuntimeError> {
            let metadata = std::fs::symlink_metadata(path).map_err(|error| {
                self.permission_error(format!("cannot inspect {}: {error}", path.display()))
            })?;
            if !permission_entry_is_safe(
                metadata.file_attributes(),
                metadata.file_type().is_symlink(),
            ) {
                return Err(self.permission_error(format!(
                    "symbolic links and reparse points are not permitted: {}",
                    path.display()
                )));
            }
            Ok(metadata)
        };
        let ancestors: Vec<_> = self.browser_folder.ancestors().collect();
        for ancestor in ancestors.into_iter().rev() {
            if !checked_metadata(ancestor)?.is_dir() {
                return Err(
                    self.permission_error(format!("not a directory: {}", ancestor.display()))
                );
            }
        }
        let mut directories = vec![self.browser_folder.clone()];
        while let Some(directory) = directories.pop() {
            let entries = std::fs::read_dir(&directory).map_err(|error| {
                self.permission_error(format!("cannot inspect {}: {error}", directory.display()))
            })?;
            for entry in entries {
                let path = entry
                    .map_err(|error| self.permission_error(error.to_string()))?
                    .path();
                if checked_metadata(&path)?.is_dir() {
                    directories.push(path);
                }
            }
        }
        Ok(())
    }

    #[cfg(windows)]
    fn permission_command(
        &self,
        major_version: u32,
        build_number: u32,
        system_directory: &Path,
    ) -> Result<Option<std::process::Command>, PortableRuntimeError> {
        use std::os::windows::process::CommandExt;
        if !needs_runtime_permissions(major_version, build_number) {
            return Ok(None);
        }
        if !system_directory.is_absolute()
            || !system_directory
                .file_name()
                .is_some_and(|name| name.to_string_lossy().eq_ignore_ascii_case("System32"))
        {
            return Err(
                self.permission_error("Windows System32 directory must be resolved by the OS API")
            );
        }
        self.validate_permission_target()?;
        let mut command = std::process::Command::new(system_directory.join("icacls.exe"));
        command
            .arg(&self.browser_folder)
            .args([
                "/grant",
                "*S-1-15-2-2:(OI)(CI)(RX)",
                "*S-1-15-2-1:(OI)(CI)(RX)",
                "/L",
            ])
            .current_dir(&self.browser_folder)
            .stdin(std::process::Stdio::null())
            .creation_flags(0x08000000);
        Ok(Some(command))
    }

    pub fn resolve(executable: &Path) -> Result<Self, PortableRuntimeError> {
        let layout = resolve_layout(executable, None)?;
        validate_resources(&layout)?;
        Ok(Self {
            browser_folder: layout.resource_root.join("webview2"),
            layout,
        })
    }

    pub fn environment_changes(
        &self,
        inherited: impl IntoIterator<Item = (OsString, OsString)>,
    ) -> Vec<(OsString, Option<OsString>)> {
        let mut changes = Vec::new();
        let mut browser_arguments = String::from(" ");
        for (name, value) in inherited {
            let normalized = name.to_string_lossy().to_ascii_uppercase();
            if normalized == "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS" {
                let text = value.to_string_lossy();
                let tokens: Vec<_> = text.split_ascii_whitespace().collect();
                let port = tokens.iter().enumerate().find_map(|(index, token)| {
                    let value = token.strip_prefix("--remote-debugging-port=").or_else(|| {
                        (*token == "--remote-debugging-port")
                            .then(|| tokens.get(index + 1).copied())
                            .flatten()
                    })?;
                    value.parse::<u16>().ok().filter(|port| *port > 0)
                });
                if let Some(port) = port {
                    browser_arguments = format!(
                        "--remote-debugging-port={port} --remote-debugging-address=127.0.0.1"
                    );
                    if tokens.contains(&"--remote-allow-origins=*") {
                        browser_arguments.push_str(" --remote-allow-origins=*");
                    }
                    if tokens.contains(&"--mute-audio") {
                        browser_arguments.push_str(" --mute-audio");
                    }
                }
            }
            if normalized.starts_with("WEBVIEW2_")
                || matches!(
                    normalized.as_str(),
                    "SFX_DESK_DATA_ROOT" | "SFX_DESK_SOUNDSEEKER_CONFIG"
                )
            {
                changes.push((name, None));
            }
        }
        changes.extend([
            (
                "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER".into(),
                Some(self.browser_folder.clone().into_os_string()),
            ),
            (
                "WEBVIEW2_USER_DATA_FOLDER".into(),
                Some(self.layout.webview_data_root.clone().into_os_string()),
            ),
            (
                "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS".into(),
                Some(browser_arguments.into()),
            ),
        ]);
        changes
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;

    fn runtime(directory: &Path) -> PortableRuntime {
        for relative in [
            "resources/worker/sfx-worker.exe",
            "resources/webview2/msedgewebview2.exe",
        ] {
            let path = directory.join(relative);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(path, b"marker only").unwrap();
        }
        PortableRuntime::resolve(&directory.join("desktop.exe")).unwrap()
    }

    #[cfg(windows)]
    #[test]
    fn portable_permissions_command_is_windows_10_only_and_runtime_scoped() {
        let directory = tempfile::tempdir().unwrap();
        let runtime = runtime(directory.path());
        let system = directory.path().join("Windows/System32");
        for build in [10240, 19045, 21999] {
            let command = runtime
                .permission_command(10, build, &system)
                .unwrap()
                .expect("Windows 10 requires runtime permissions");
            assert_eq!(command.get_program(), system.join("icacls.exe"));
            assert_eq!(
                command
                    .get_args()
                    .map(|argument| argument.to_os_string())
                    .collect::<Vec<_>>(),
                vec![
                    runtime.browser_folder.clone().into_os_string(),
                    "/grant".into(),
                    "*S-1-15-2-2:(OI)(CI)(RX)".into(),
                    "*S-1-15-2-1:(OI)(CI)(RX)".into(),
                    "/L".into(),
                ]
            );
        }
        for (major, build) in [(10, 22000), (10, 26100), (11, 19045), (6, 9600)] {
            assert!(
                runtime
                    .permission_command(major, build, Path::new("unused-on-windows11"))
                    .unwrap()
                    .is_none()
            );
        }
        assert!(!runtime.layout.data_root.exists());
    }

    #[cfg(windows)]
    #[test]
    fn portable_permissions_reject_external_target_and_untrusted_system_paths() {
        let directory = tempfile::tempdir().unwrap();
        let mut runtime = runtime(directory.path());
        for system in [Path::new("System32"), Path::new(r"E:\not-system32")] {
            assert!(runtime.permission_command(10, 19045, system).is_err());
        }
        runtime.browser_folder = directory.path().join("outside-runtime");
        assert!(
            runtime
                .permission_command(10, 19045, Path::new(r"C:\Windows\System32"))
                .is_err()
        );
    }

    #[cfg(windows)]
    #[test]
    fn portable_permissions_reject_reparse_and_symbolic_link_attributes() {
        assert!(permission_entry_is_safe(0x10, false));
        assert!(permission_entry_is_safe(0x20, false));
        for attributes in [0x400, 0x410, 0x420] {
            assert!(!permission_entry_is_safe(attributes, false));
        }
        assert!(!permission_entry_is_safe(0x10, true));
    }

    #[test]
    fn portable_permissions_run_before_tauri_after_environment_sanitization() {
        let source = include_str!("main.rs");
        let preflight = source
            .find(".prepare_permissions()")
            .expect("EXE must prepare permissions without a launcher");
        assert!(preflight > source.find("std::env::set_var").unwrap());
        assert!(preflight < source.find("sfx_desk_personal_core::run()").unwrap());
    }

    #[test]
    fn portable_environment_replaces_all_webview_and_profile_overrides() {
        let directory = tempfile::tempdir().unwrap();
        let runtime = runtime(directory.path());
        let mut environment: BTreeMap<OsString, OsString> = [
            ("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER", r"C:\system"),
            ("WEBVIEW2_USER_DATA_FOLDER", r"C:\private"),
            ("WEBVIEW2_PROFILE_NAME", "private"),
            ("WEBVIEW2_CHANNEL_SEARCH_KIND", "1"),
            ("WEBVIEW2_RELEASE_CHANNELS", "8"),
            (
                "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                "--user-data-dir=C:/private --profile-directory=private --disk-cache-dir=C:/cache",
            ),
            ("WEBVIEW2_WAIT_FOR_SCRIPT_DEBUGGER", "1"),
            ("WEBVIEW2_PIPE_FOR_SCRIPT_DEBUGGER", "private-pipe"),
            ("SFX_DESK_DATA_ROOT", r"C:\private"),
            ("SFX_DESK_SOUNDSEEKER_CONFIG", r"C:\original"),
            ("UNRELATED_SETTING", "keep"),
        ]
        .into_iter()
        .map(|(name, value)| (name.into(), value.into()))
        .collect();
        let changes = runtime.environment_changes(environment.clone());
        for (name, value) in changes {
            match value {
                Some(value) => {
                    environment.insert(name, value);
                }
                None => {
                    environment.remove(&name);
                }
            }
        }
        assert_eq!(
            environment.get(std::ffi::OsStr::new("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER")),
            Some(&runtime.browser_folder.into_os_string())
        );
        assert_eq!(
            environment.get(std::ffi::OsStr::new("WEBVIEW2_USER_DATA_FOLDER")),
            Some(&runtime.layout.webview_data_root.into_os_string())
        );
        assert_eq!(
            environment.get(std::ffi::OsStr::new(
                "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
            )),
            Some(&OsString::from(" "))
        );
        assert_eq!(
            environment.get(std::ffi::OsStr::new("UNRELATED_SETTING")),
            Some(&OsString::from("keep"))
        );
        assert_eq!(
            environment.len(),
            4,
            "unexpected inherited overrides: {environment:?}"
        );
        assert!(!directory.path().join("data").exists());
    }

    #[test]
    fn portable_environment_keeps_only_loopback_cdp_arguments() {
        let directory = tempfile::tempdir().unwrap();
        let runtime = runtime(directory.path());
        let changes = runtime.environment_changes([
            (OsString::from("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"), OsString::from("--remote-debugging-port=9222 --user-data-dir=\"C:\\private profile\" --remote-debugging-address=0.0.0.0 --profile-directory=outside --remote-allow-origins=*")),
        ]);
        let arguments = changes
            .into_iter()
            .rev()
            .find(|(name, _)| name == "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
            .unwrap()
            .1
            .unwrap();
        assert_eq!(
            arguments,
            "--remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 --remote-allow-origins=*"
        );
    }

    #[test]
    fn portable_environment_without_debug_request_does_not_enable_debugging() {
        let directory = tempfile::tempdir().unwrap();
        let runtime = runtime(directory.path());
        let changes = runtime.environment_changes([]);
        assert!(changes.iter().any(|(name, value)| name
            == "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
            && value.as_deref() == Some(std::ffi::OsStr::new(" "))));
    }

    #[test]
    fn portable_environment_keeps_requested_mute_only_alongside_valid_cdp() {
        let directory = tempfile::tempdir().unwrap();
        let runtime = runtime(directory.path());
        for (inherited, expected) in [
            (
                "--remote-debugging-port=9223 --mute-audio",
                "--remote-debugging-port=9223 --remote-debugging-address=127.0.0.1 --mute-audio",
            ),
            ("--mute-audio", " "),
            ("--remote-debugging-port=0 --mute-audio", " "),
            ("--remote-debugging-port=65536 --mute-audio", " "),
            ("--remote-debugging-port=-1 --mute-audio", " "),
        ] {
            let changes = runtime.environment_changes([(
                "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS".into(),
                inherited.into(),
            )]);
            let arguments = changes
                .into_iter()
                .rev()
                .find(|(name, _)| name == "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS")
                .unwrap()
                .1
                .unwrap();
            assert_eq!(arguments, expected);
        }
    }

    #[test]
    fn portable_environment_mutation_is_before_tauri_and_only_in_main() {
        let source = include_str!("main.rs");
        assert!(source.contains("PortableRuntime::resolve"));
        assert!(
            source.find("environment_changes").unwrap()
                < source.find("sfx_desk_personal_core::run()").unwrap()
        );
        assert!(
            source.find("std::env::set_var").unwrap()
                < source.find("sfx_desk_personal_core::run()").unwrap()
        );
        assert!(!include_str!("lib.rs").contains("std::env::set_var"));
        assert!(!include_str!("state.rs").contains("std::env::set_var"));
    }
}
