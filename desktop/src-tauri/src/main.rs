#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    #[cfg(feature = "portable-distribution")]
    {
        use sfx_desk_personal_core::portable_runtime::PortableRuntime;

        let executable =
            std::env::current_exe().unwrap_or_else(|error| portable_startup_error(error));
        let runtime = PortableRuntime::resolve(&executable)
            .unwrap_or_else(|error| portable_startup_error(error));
        let changes = runtime.environment_changes(std::env::vars_os());
        unsafe {
            for (name, value) in changes {
                match value {
                    Some(value) => std::env::set_var(name, value),
                    None => std::env::remove_var(name),
                }
            }
        }
        runtime
            .prepare_permissions()
            .unwrap_or_else(|error| portable_startup_error(error));
    }
    sfx_desk_personal_core::run();
}

#[cfg(feature = "portable-distribution")]
fn portable_startup_error(error: impl std::fmt::Display) -> ! {
    let message = format!("Cannot start SFX Desk Personal portable distribution.\n\n{error}");
    eprintln!("{message}");
    #[cfg(windows)]
    unsafe {
        use windows::{
            Win32::UI::WindowsAndMessaging::{MB_ICONERROR, MB_OK, MessageBoxW},
            core::{HSTRING, w},
        };
        let _ = MessageBoxW(
            None,
            &HSTRING::from(message),
            w!("SFX Desk Personal - Portable startup error"),
            MB_OK | MB_ICONERROR,
        );
    }
    std::process::exit(1);
}
