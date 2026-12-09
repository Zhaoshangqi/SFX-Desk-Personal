pub mod commands;
pub mod db;
#[cfg(windows)]
mod desktop_update;
pub mod diagnostics;
pub mod error;
pub mod file_transfer;
pub mod distribution;
pub mod library;
pub mod ownership;
pub mod portable;
#[cfg(feature = "portable-distribution")]
pub mod portable_runtime;
mod quick_search;
mod source_path;
pub mod soundseeker;
mod startup_assets;
mod startup_catalog;
pub mod state;
pub mod transfer_intent;
pub mod worker;
#[cfg(windows)]
mod window_placement;
#[cfg(windows)]
pub mod worker_tree;

use tauri::Manager;
use tauri_plugin_dialog::DialogExt;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProductMode {
    Standalone,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct ProductInfo {
    pub name: &'static str,
    pub mode: &'static str,
    pub requires_external_host: bool,
    pub supports_soundseeker_import: bool,
}

pub const fn product_mode() -> ProductMode {
    ProductMode::Standalone
}

pub const fn product_info() -> ProductInfo {
    ProductInfo {
        name: "SFX Desk Personal",
        mode: "standalone",
        requires_external_host: false,
        supports_soundseeker_import: !cfg!(feature = "portable-distribution"),
    }
}

#[tauri::command]
fn get_product_info() -> ProductInfo {
    product_info()
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            let state = match state::AppState::from_environment() {
                Ok(state) => state,
                Err(error @ state::StateError::Ownership(_)) => {
                    let handle = app.handle().clone();
                    app.dialog()
                        .message(error.to_string())
                        .title("SFX Desk Personal — 数据目录保护")
                        .kind(tauri_plugin_dialog::MessageDialogKind::Error)
                        .show(move |_| handle.exit(0));
                    return Ok(());
                }
                Err(error) => return Err(error.into()),
            };
            let worker = state.worker.clone();
            let worker_layout = state.layout.clone();
            tauri::async_runtime::spawn_blocking(move || {
                if let Err(error) = worker.prestart(&worker_layout) {
                    eprintln!("Worker prestart failed; the next request may retry: {error}");
                }
            });
            let webview_data_root = state.layout.webview_data_root.clone();
            let connection = db::open_existing_database(&state.layout.database_path)?;
            app.asset_protocol_scope()
                .allow_directory(&state.layout.preview_cache, true)?;
            let library_roots = library::list_libraries(&connection)?
                .into_iter()
                .map(|library| std::path::PathBuf::from(library.root_path))
                .collect();
            let source_scope = app.asset_protocol_scope();
            #[cfg(windows)]
            let window_data_root = state.layout.data_root.clone();
            #[cfg(windows)]
            let saved_placement = window_placement::load(&window_data_root);
            app.manage(state);
            #[cfg(windows)]
            app.manage(desktop_update::DesktopUpdate::default());
            let main_builder = tauri::WebviewWindowBuilder::new(app, "main", tauri::WebviewUrl::default())
                .disable_drag_drop_handler()
                .title("SFX Desk Personal")
                .inner_size(1440.0, 900.0)
                .min_inner_size(1024.0, 680.0)
                .resizable(true)
                .data_directory(webview_data_root);
            #[cfg(windows)]
            let main_builder = main_builder.visible(saved_placement.is_none());
            let main = main_builder.build()?;
            #[cfg(windows)]
            if let Some(placement) = saved_placement {
                window_placement::restore(&main, placement)?;
            }
            #[cfg(windows)]
            window_placement::save_on_close(&main, window_data_root);
            quick_search::attach(&main);
            startup_assets::restore_library_scopes(
                library_roots,
                std::path::Path::is_dir,
                move |root| {
                    source_scope
                        .allow_directory(root, true)
                        .map_err(|error| error.to_string())
                },
            );
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_product_info,
            #[cfg(windows)]
            desktop_update::check_desktop_update,
            #[cfg(windows)]
            desktop_update::desktop_update_version,
            #[cfg(windows)]
            desktop_update::download_desktop_update,
            #[cfg(windows)]
            desktop_update::install_desktop_update,
            quick_search::open_quick_search,
            quick_search::quick_search_shortcut_status,
            quick_search::hide_quick_search,
            commands::worker_diagnostics,
            commands::export_diagnostics,
            commands::list_libraries,
            commands::read_startup_catalog,
            commands::list_library_workspaces,
            commands::inspect_soundseeker_index,
            commands::scan_library,
            commands::search_audio,
            commands::worker_request,
            commands::reserve_worker_request,
            commands::cancel_worker_request,
            commands::reveal_file,
            commands::transfer_files,
            commands::transfer_clip,
            commands::create_transfer_intent,
            commands::cancel_transfer_intent
        ])
        .run(tauri::generate_context!())
        .expect("failed to run SFX Desk Personal");
}

#[cfg(test)]
mod drag_builder_tests {
    #[cfg(windows)]
    #[test]
    fn home_window_placement_is_restored_and_saved_on_both_exit_paths() {
        let source = include_str!("lib.rs");
        let setup = source.split(".setup(|app| {").nth(1).unwrap()
            .split(".invoke_handler").next().unwrap();
        let update = include_str!("desktop_update.rs");
        assert!(setup.contains("window_placement::restore"));
        assert!(setup.contains("window_placement::save_on_close"));
        assert!(update.find("window_placement::save_main").unwrap() < update.find("app.exit(0)").unwrap());
    }

    #[test]
    fn worker_prestart_overlaps_webview_initialization_without_blocking_setup() {
        let source = include_str!("lib.rs");
        let setup = source
            .split(".setup(|app| {")
            .nth(1)
            .unwrap()
            .split(".invoke_handler")
            .next()
            .unwrap();
        let prestart = setup
            .find("tauri::async_runtime::spawn_blocking(move ||")
            .unwrap();
        assert!(prestart < setup.find("tauri::WebviewWindowBuilder::new(app,").unwrap());
        let block = setup[prestart..]
            .split("let webview_data_root")
            .next()
            .unwrap();
        assert!(block.contains("worker.prestart(&worker_layout)"));
        assert!(!block.contains(".await") && !block.contains(".join()"));
    }

    #[test]
    fn main_webview_explicitly_allows_html_drag_events() {
        let source = include_str!("lib.rs");
        let builder = source
            .split("tauri::WebviewWindowBuilder::new(app,")
            .nth(1)
            .unwrap()
            .split(".build()?")
            .next()
            .unwrap();
        assert!(builder.contains(".disable_drag_drop_handler()"));
    }
}
