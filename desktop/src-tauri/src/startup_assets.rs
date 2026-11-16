use std::path::{Path, PathBuf};

pub(crate) fn restore_library_scopes(
    roots: Vec<PathBuf>,
    mut is_directory: impl FnMut(&Path) -> bool + Send + 'static,
    mut allow_directory: impl FnMut(&Path) -> Result<(), String> + Send + 'static,
) {
    tauri::async_runtime::spawn_blocking(move || {
        for root in roots {
            if is_directory(&root) {
                if let Err(error) = allow_directory(&root) {
                    eprintln!(
                        "Source preview authorization failed for {}: {error}",
                        root.display()
                    );
                }
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{sync::mpsc, thread, time::Duration};

    fn slow_source_operation_does_not_block_setup(block_probe: bool) {
        let (entered, entry) = mpsc::channel();
        let (release, released) = mpsc::channel();
        let (setup_complete, setup_completed) = mpsc::channel();
        let (granted, grant_completed) = mpsc::channel();
        let setup_thread = thread::spawn(move || {
            let mut gate = Some((entered, released));
            let mut probe_gate = if block_probe { gate.take() } else { None };
            let mut grant_gate = gate;
            restore_library_scopes(
                vec![PathBuf::from("E:/synthetic-library")],
                move |_| {
                    if let Some((entered, released)) = probe_gate.take() {
                        entered.send(()).unwrap();
                        released.recv_timeout(Duration::from_secs(5)).unwrap();
                    }
                    true
                },
                move |_| {
                    if let Some((entered, released)) = grant_gate.take() {
                        entered.send(()).unwrap();
                        released.recv_timeout(Duration::from_secs(5)).unwrap();
                    }
                    granted.send(()).unwrap();
                    Ok(())
                },
            );
            setup_complete.send(()).unwrap();
        });
        entry.recv_timeout(Duration::from_secs(5)).unwrap();
        let returned_while_blocked = setup_completed.recv_timeout(Duration::from_millis(200));
        let _ = release.send(());
        setup_thread.join().unwrap();
        grant_completed
            .recv_timeout(Duration::from_secs(5))
            .unwrap();
        assert!(
            returned_while_blocked.is_ok(),
            "window setup waited for source filesystem I/O"
        );
    }

    #[test]
    fn slow_directory_probe_does_not_block_window_setup() {
        slow_source_operation_does_not_block_setup(true);
    }

    #[test]
    fn slow_scope_authorization_does_not_block_window_setup() {
        slow_source_operation_does_not_block_setup(false);
    }

    #[test]
    fn only_existing_registered_roots_are_granted_and_one_error_does_not_abort_others() {
        let missing = PathBuf::from("E:/synthetic-missing");
        let failing = PathBuf::from("E:/synthetic-failing");
        let available = PathBuf::from("E:/synthetic-available");
        let roots = vec![missing.clone(), failing.clone(), available.clone()];
        let (granted, grants) = mpsc::channel();
        restore_library_scopes(
            roots,
            move |root| root != missing,
            move |root| {
                granted.send(root.to_owned()).unwrap();
                if root.ends_with("synthetic-failing") {
                    Err("synthetic denial".into())
                } else {
                    Ok(())
                }
            },
        );
        assert_eq!(
            grants.recv_timeout(Duration::from_secs(5)).unwrap(),
            failing
        );
        assert_eq!(
            grants.recv_timeout(Duration::from_secs(5)).unwrap(),
            available
        );
        assert!(grants.recv_timeout(Duration::from_secs(5)).is_err());
    }

    #[test]
    fn source_scope_work_is_dispatched_only_after_window_creation() {
        let source = include_str!("lib.rs");
        let setup = source
            .split(".setup(|app| {")
            .nth(1)
            .unwrap()
            .split(".invoke_handler")
            .next()
            .unwrap();
        assert!(
            setup.find(".build()?").unwrap()
                < setup
                    .find("startup_assets::restore_library_scopes(")
                    .unwrap()
        );
        assert!(setup.contains(".allow_directory(&state.layout.preview_cache, true)?"));
        assert!(setup.contains("library::list_libraries(&connection)?"));
        let compact: String = setup
            .chars()
            .filter(|character| !character.is_whitespace())
            .collect();
        assert!(compact.contains("source_scope.allow_directory(root,true)"));
        assert!(!setup.contains(".await") && !setup.contains(".join()"));
    }
}
