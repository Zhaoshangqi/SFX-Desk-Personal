use serde::{Deserialize, Serialize};
use std::{
    fs::{self, OpenOptions},
    io::{self, Write},
    path::{Path, PathBuf},
};
use tauri::{AppHandle, Manager, WebviewWindow};
use windows::Win32::{
    Foundation::{HWND, POINT, RECT},
    Graphics::Gdi::{GetMonitorInfoW, MONITOR_DEFAULTTONEAREST, MONITORINFO, MonitorFromWindow},
    UI::WindowsAndMessaging::{
        GetWindowPlacement, GetWindowRect, SHOW_WINDOW_CMD, SW_HIDE, SW_SHOWMAXIMIZED,
        SW_SHOWNORMAL, SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOZORDER, SetWindowPlacement, SetWindowPos,
        WINDOWPLACEMENT,
    },
};

const FILE_NAME: &str = "main-window.json";
const SCHEMA: u32 = 1;
const MAX_STATE_BYTES: u64 = 4096;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
pub(crate) struct Placement {
    version: u32,
    normal: [i32; 4],
    maximized: bool,
}

impl Placement {
    fn is_valid(self) -> bool {
        let [left, top, right, bottom] = self.normal.map(i64::from);
        self.version == SCHEMA
            && [left, top, right, bottom]
                .into_iter()
                .all(|value| value.abs() <= 65_536)
            && (1..=32_768).contains(&(right - left))
            && (1..=32_768).contains(&(bottom - top))
    }
}

pub(crate) fn load(data_root: &Path) -> Option<Placement> {
    let path = data_root.join(FILE_NAME);
    let meta = fs::symlink_metadata(&path).ok()?;
    if !meta.is_file() || meta.len() > MAX_STATE_BYTES {
        return None;
    }
    let placement: Placement = serde_json::from_slice(&fs::read(path).ok()?).ok()?;
    placement.is_valid().then_some(placement)
}

fn store(data_root: &Path, placement: Placement) -> io::Result<()> {
    let temporary = data_root.join(format!(".main-window-{}.tmp", uuid::Uuid::new_v4()));
    let mut file = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&temporary)?;
    let written = (|| -> io::Result<()> {
        serde_json::to_writer(&mut file, &placement).map_err(io::Error::other)?;
        file.flush()?;
        file.sync_all()
    })();
    drop(file);
    let result = written.and_then(|()| fs::rename(&temporary, data_root.join(FILE_NAME)));
    if result.is_err() {
        let _ = fs::remove_file(&temporary);
    }
    result
}

fn snapshot(hwnd: HWND) -> windows::core::Result<Placement> {
    let mut native = WINDOWPLACEMENT {
        length: std::mem::size_of::<WINDOWPLACEMENT>() as u32,
        ..Default::default()
    };
    unsafe { GetWindowPlacement(hwnd, &mut native)? };
    let RECT {
        left,
        top,
        right,
        bottom,
    } = native.rcNormalPosition;
    Ok(Placement {
        version: SCHEMA,
        normal: [left, top, right, bottom],
        maximized: native.showCmd == SW_SHOWMAXIMIZED.0 as u32,
    })
}

fn set_native(hwnd: HWND, normal: [i32; 4], show: SHOW_WINDOW_CMD) -> windows::core::Result<()> {
    let [left, top, right, bottom] = normal;
    // Keep workspace coordinates in the native placement APIs. Windows adjusts off-screen
    // placements when the monitor layout changes.
    let native = WINDOWPLACEMENT {
        length: std::mem::size_of::<WINDOWPLACEMENT>() as u32,
        showCmd: show.0 as u32,
        ptMinPosition: POINT { x: -1, y: -1 },
        ptMaxPosition: POINT { x: -1, y: -1 },
        rcNormalPosition: RECT {
            left,
            top,
            right,
            bottom,
        },
        ..Default::default()
    };
    unsafe { SetWindowPlacement(hwnd, &native) }
}

fn work_area(hwnd: HWND) -> Option<RECT> {
    let monitor = unsafe { MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) };
    let mut info = MONITORINFO {
        cbSize: std::mem::size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    unsafe { GetMonitorInfoW(monitor, &mut info) }
        .as_bool()
        .then_some(info.rcWork)
}

fn reachable_position(rect: RECT, work: RECT) -> Option<(i32, i32)> {
    let visible_width = rect.right.min(work.right) - rect.left.max(work.left);
    if visible_width >= 80 && rect.top >= work.top - 12 && rect.top <= work.bottom - 32 {
        return None;
    }
    Some((
        rect.left.clamp(work.left, (work.right - 80).max(work.left)),
        rect.top.clamp(work.top, (work.bottom - 32).max(work.top)),
    ))
}

fn apply(hwnd: HWND, placement: Placement) -> windows::core::Result<()> {
    set_native(hwnd, placement.normal, SW_HIDE)?;
    let mut rect = RECT::default();
    // GetWindowRect and SetWindowPos both use screen coordinates.
    if unsafe { GetWindowRect(hwnd, &mut rect) }.is_ok() {
        if let Some((x, y)) = work_area(hwnd).and_then(|work| reachable_position(rect, work)) {
            unsafe {
                SetWindowPos(
                    hwnd,
                    None,
                    x,
                    y,
                    0,
                    0,
                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                )?
            };
        }
    }
    let normal = snapshot(hwnd)?.normal;
    let show = if placement.maximized {
        SW_SHOWMAXIMIZED
    } else {
        SW_SHOWNORMAL
    };
    set_native(hwnd, normal, show)
}

pub(crate) fn restore(window: &WebviewWindow, placement: Placement) -> tauri::Result<()> {
    let result = (|| -> anyhow::Result<()> {
        apply(window.hwnd()?, placement)?;
        Ok(())
    })();
    if let Err(error) = result {
        eprintln!("Could not restore main window placement: {error}");
        window.show()?;
    }
    Ok(())
}

pub(crate) fn save_main(app: &AppHandle) {
    let (Some(window), Some(state)) = (
        app.get_webview_window("main"),
        app.try_state::<crate::state::AppState>(),
    ) else {
        return;
    };
    match window.hwnd() {
        Ok(hwnd) => save(hwnd, &state.layout.data_root),
        Err(error) => eprintln!("Could not find main window for placement save: {error}"),
    }
}

pub(crate) fn save_on_close(window: &WebviewWindow, data_root: PathBuf) {
    let Ok(hwnd) = window.hwnd() else { return };
    // Resolve the HWND before the close event; the callback does not re-enter Tauri's dispatcher.
    let raw = hwnd.0 as isize;
    window.on_window_event(move |event| {
        if matches!(event, tauri::WindowEvent::CloseRequested { .. }) {
            save(HWND(raw as _), &data_root);
        }
    });
}

fn save(hwnd: HWND, data_root: &Path) {
    let result = (|| -> anyhow::Result<()> {
        let placement = snapshot(hwnd)?;
        if placement.is_valid() {
            store(data_root, placement)?;
        }
        Ok(())
    })();
    if let Err(error) = result {
        eprintln!("Could not save main window placement: {error}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use windows::{
        Win32::{
            Graphics::Gdi::{MONITOR_DEFAULTTONULL, MonitorFromWindow},
            UI::WindowsAndMessaging::{
                CreateWindowExW, DestroyWindow, SW_SHOWMINIMIZED, ShowWindow, WS_EX_NOACTIVATE,
                WS_OVERLAPPEDWINDOW,
            },
        },
        core::w,
    };

    struct TestWindow(HWND);

    impl TestWindow {
        fn new() -> Self {
            Self(
                unsafe {
                    CreateWindowExW(
                        WS_EX_NOACTIVATE,
                        w!("STATIC"),
                        w!("SFX position test"),
                        WS_OVERLAPPEDWINDOW,
                        40,
                        45,
                        520,
                        390,
                        None,
                        None,
                        None,
                        None,
                    )
                }
                .unwrap(),
            )
        }
    }

    impl Drop for TestWindow {
        fn drop(&mut self) {
            let _ = unsafe { DestroyWindow(self.0) };
        }
    }

    fn normal() -> Placement {
        Placement {
            version: SCHEMA,
            normal: [40, 45, 620, 470],
            maximized: false,
        }
    }

    #[test]
    fn profile_only_restores_valid_state_and_replaces_previous_setting_atomically() {
        let profile = tempfile::tempdir().unwrap();
        assert!(load(profile.path()).is_none());
        fs::write(profile.path().join(FILE_NAME), "{bad").unwrap();
        assert!(load(profile.path()).is_none());
        store(profile.path(), normal()).unwrap();
        assert_eq!(load(profile.path()), Some(normal()));
        let changed = Placement {
            normal: [-600, 100, -70, 490],
            maximized: true,
            ..normal()
        };
        store(profile.path(), changed).unwrap();
        assert_eq!(load(profile.path()), Some(changed));
        assert_eq!(fs::read_dir(profile.path()).unwrap().count(), 1);
        store(
            profile.path(),
            Placement {
                version: SCHEMA + 1,
                ..normal()
            },
        )
        .unwrap();
        assert!(load(profile.path()).is_none());
        store(
            profile.path(),
            Placement {
                normal: [100, 200, 90, 150],
                ..normal()
            },
        )
        .unwrap();
        assert!(load(profile.path()).is_none());
    }

    #[test]
    fn win32_restores_exact_normal_bounds_and_preserves_the_bounds_while_maximized() {
        let first = TestWindow::new();
        let reopened = TestWindow::new();
        apply(first.0, normal()).unwrap();
        let saved = snapshot(first.0).unwrap();
        assert_eq!(saved, normal());
        apply(reopened.0, saved).unwrap();
        assert_eq!(snapshot(reopened.0).unwrap(), saved);
        let maximized = Placement {
            maximized: true,
            ..saved
        };
        apply(reopened.0, maximized).unwrap();
        assert_eq!(snapshot(reopened.0).unwrap(), maximized);
        let _ = unsafe { ShowWindow(reopened.0, SW_SHOWMINIMIZED) };
        // A minimized main window reopens at its normal bounds, not minimized.
        assert_eq!(snapshot(reopened.0).unwrap(), saved);
    }

    #[test]
    fn win32_brings_a_window_from_a_disconnected_display_back_to_a_monitor() {
        let window = TestWindow::new();
        apply(
            window.0,
            Placement {
                normal: [41_000, 41_000, 41_600, 41_440],
                ..normal()
            },
        )
        .unwrap();
        assert!(!unsafe { MonitorFromWindow(window.0, MONITOR_DEFAULTTONULL) }.is_invalid());
        assert!(!snapshot(window.0).unwrap().maximized);
    }

    #[test]
    fn win32_repositions_a_partially_visible_window_with_an_inaccessible_title_bar() {
        let window = TestWindow::new();
        let work = work_area(window.0).unwrap();
        let clipped = RECT {
            left: work.left + 50,
            right: work.left + 630,
            top: work.top - 100,
            bottom: work.top + 300,
        };
        assert_eq!(
            reachable_position(clipped, work),
            Some((clipped.left, work.top))
        );
        unsafe {
            SetWindowPos(
                window.0,
                None,
                clipped.left,
                clipped.top,
                580,
                400,
                SWP_NOZORDER | SWP_NOACTIVATE,
            )
            .unwrap();
        }
        let saved = snapshot(window.0).unwrap();
        apply(window.0, saved).unwrap();
        let mut restored = RECT::default();
        unsafe { GetWindowRect(window.0, &mut restored).unwrap() };
        assert!(reachable_position(restored, work).is_none());
        assert_eq!(restored.bottom - restored.top, 400);
    }
}
