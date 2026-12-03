use std::sync::atomic::{AtomicBool, Ordering};

use tauri::{AppHandle, Emitter, Manager, WebviewWindow, WebviewWindowBuilder, WebviewUrl, WindowEvent};

use crate::{error::PublicError, state::AppState};

const MAIN: &str = "main";
const LABEL: &str = "quick-search";
const HIDDEN_EVENT: &str = "quick-search-hidden";

#[derive(Clone, serde::Serialize)]
pub(crate) struct ShortcutStatus {
    shortcut: Option<&'static str>,
    reason: Option<String>,
}

struct QuickSearch {
    alive: AtomicBool,
    open_lock: parking_lot::Mutex<()>,
    shortcut: ShortcutStatus,
}

pub(crate) fn attach(main: &WebviewWindow) {
    let app = main.app_handle().clone();
    #[cfg(windows)]
    let shortcut = win::register(main);
    #[cfg(not(windows))]
    let shortcut = ShortcutStatus {
        shortcut: None,
        reason: Some("Global quick search shortcut is available on Windows only".into()),
    };
    if let Some(reason) = &shortcut.reason {
        eprintln!("Quick search shortcut unavailable: {reason}");
    }
    app.manage(QuickSearch {
        alive: AtomicBool::new(true),
        open_lock: parking_lot::Mutex::new(()),
        shortcut,
    });
    main.on_window_event(move |event| {
        if matches!(event, WindowEvent::Destroyed) {
            app.state::<QuickSearch>().alive.store(false, Ordering::Release);
            if let Some(window) = app.get_webview_window(LABEL) {
                let _ = window.destroy();
            }
        }
    });
}

fn window_error(error: tauri::Error) -> PublicError {
    PublicError::operation(format!("Quick search window: {error}"))
}

fn hide(window: &WebviewWindow) -> tauri::Result<()> {
    window.hide()?;
    window.emit_to(LABEL, HIDDEN_EVENT, ())
}

// Only called on a blocking runtime thread, never from a WebView2 or Win32 callback.
fn show(app: &AppHandle) -> Result<(), PublicError> {
    let quick = app.state::<QuickSearch>();
    let _open = quick.open_lock.lock();
    if !quick.alive.load(Ordering::Acquire) {
        return Err(PublicError::operation("SFX Desk is closing"));
    }
    let window = match app.get_webview_window(LABEL) {
        Some(window) => window,
        None => {
            let data_dir = app.state::<AppState>().layout.webview_data_root.clone();
            let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("quick-search.html".into()))
                .title("SFX Desk Quick Search")
                .inner_size(620.0, 500.0)
                .min_inner_size(440.0, 330.0)
                .center()
                .visible(false)
                .focused(false)
                .always_on_top(true)
                .skip_taskbar(true)
                .minimizable(false)
                .maximizable(false)
                .disable_drag_drop_handler()
                .data_directory(data_dir)
                .build()
                .map_err(window_error)?;
            let app = app.clone();
            window.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    if let Some(window) = app.get_webview_window(LABEL) {
                        if let Err(error) = hide(&window) {
                            eprintln!("Could not hide quick search: {error}");
                        }
                    }
                }
            });
            window
        }
    };
    if !quick.alive.load(Ordering::Acquire) {
        let _ = window.destroy();
        return Err(PublicError::operation("SFX Desk is closing"));
    }
    window.show().map_err(window_error)?;
    window.set_focus().map_err(window_error)
}

#[tauri::command]
pub(crate) async fn open_quick_search(app: AppHandle, window: WebviewWindow) -> Result<(), PublicError> {
    if window.label() != MAIN {
        return Err(PublicError::operation("Open quick search from the main window"));
    }
    tauri::async_runtime::spawn_blocking(move || show(&app))
        .await
        .map_err(|error| PublicError::operation(error.to_string()))?
}

#[tauri::command]
pub(crate) fn quick_search_shortcut_status(app: AppHandle) -> ShortcutStatus {
    app.state::<QuickSearch>().shortcut.clone()
}

#[tauri::command]
pub(crate) fn hide_quick_search(window: WebviewWindow) -> Result<(), PublicError> {
    if window.label() != LABEL {
        return Err(PublicError::operation("Not the quick search window"));
    }
    hide(&window).map_err(window_error)
}

#[cfg(windows)]
mod win {
    use super::*;
    use windows::Win32::{
        Foundation::{HWND, LPARAM, LRESULT, WPARAM},
        UI::{
            Input::KeyboardAndMouse::{
                MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, RegisterHotKey, UnregisterHotKey, VK_F9,
                VK_F10,
            },
            Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
            WindowsAndMessaging::{WM_HOTKEY, WM_NCDESTROY},
        },
    };

    const ID: i32 = 0x5346;
    const CHORDS: [(&str, u32); 2] = [
        ("Ctrl+Alt+Shift+F9", VK_F9.0 as u32),
        ("Ctrl+Alt+Shift+F10", VK_F10.0 as u32),
    ];

    fn register_first<E>(mut attempt: impl FnMut(u32) -> Result<(), E>) -> Result<&'static str, E> {
        let (name, key) = CHORDS[0];
        if attempt(key).is_ok() {
            return Ok(name);
        }
        let (name, key) = CHORDS[1];
        attempt(key).map(|()| name)
    }

    pub(super) fn register(main: &WebviewWindow) -> ShortcutStatus {
        match register_inner(main) {
            Ok(shortcut) => ShortcutStatus { shortcut: Some(shortcut), reason: None },
            Err(reason) => ShortcutStatus { shortcut: None, reason: Some(reason) },
        }
    }

    fn register_inner(main: &WebviewWindow) -> Result<&'static str, String> {
        let hwnd = main.hwnd().map_err(|error| error.to_string())?;
        let modifiers = MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT;
        let name = register_first(|vk| unsafe { RegisterHotKey(Some(hwnd), ID, modifiers, vk) })
            .map_err(|error| format!("Neither global shortcut could be registered: {error}"))?;
        let handle = Box::into_raw(Box::new(main.app_handle().clone()));
        // Installed on the HWND's own thread; the callback owns the box until WM_NCDESTROY.
        if !unsafe { SetWindowSubclass(hwnd, Some(window_proc), ID as usize, handle as usize) }.as_bool() {
            unsafe {
                let _ = UnregisterHotKey(Some(hwnd), ID);
                drop(Box::from_raw(handle));
            }
            return Err("Could not attach the global shortcut to the main window".into());
        }
        Ok(name)
    }

    unsafe extern "system" fn window_proc(
        hwnd: HWND,
        message: u32,
        wparam: WPARAM,
        lparam: LPARAM,
        subclass_id: usize,
        data: usize,
    ) -> LRESULT {
        if message == WM_HOTKEY && wparam.0 == ID as usize {
            let app = unsafe { (&*(data as *const AppHandle)).clone() };
            tauri::async_runtime::spawn_blocking(move || {
                if let Err(error) = show(&app) {
                    eprintln!("Could not open quick search with the global shortcut: {}", error.message);
                }
            });
            return LRESULT(0);
        }
        if message == WM_NCDESTROY {
            unsafe {
                let _ = UnregisterHotKey(Some(hwnd), ID);
                let _ = RemoveWindowSubclass(hwnd, Some(window_proc), subclass_id);
                drop(Box::from_raw(data as *mut AppHandle));
            }
        }
        unsafe { DefSubclassProc(hwnd, message, wparam, lparam) }
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn registration_tries_the_second_chord_only_after_a_conflict() {
            let mut tried = Vec::new();
            assert_eq!(register_first(|key| {
                tried.push(key);
                if key == 0x78 { Err("occupied") } else { Ok(()) }
            }), Ok("Ctrl+Alt+Shift+F10"));
            assert_eq!(tried, [0x78, 0x79]);
            assert_eq!(register_first(|key| {
                assert_eq!(key, 0x78);
                Ok::<_, ()>(())
            }), Ok("Ctrl+Alt+Shift+F9"));
            assert_eq!(register_first(|_| Err("occupied")), Err("occupied"));
        }
    }
}
