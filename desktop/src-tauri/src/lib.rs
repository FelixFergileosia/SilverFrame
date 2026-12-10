//! Thin shell around the explainer-media daemon. The daemon does the work; this file only
//! reads its API token, starts it when it is down, and keeps the window in the tray.

use std::fs::OpenOptions;
use std::path::PathBuf;
use std::process::{Command, Stdio};

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, WindowEvent};

const EXE: &str = if cfg!(windows) { "explainer-media.exe" } else { "explainer-media" };

/// Same rule as the daemon: EXPLAINER_MEDIA_DATA, else %LOCALAPPDATA%\explainer-media.
fn data_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("EXPLAINER_MEDIA_DATA") {
        return PathBuf::from(dir);
    }
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    base.join("explainer-media")
}

#[tauri::command]
fn daemon_token() -> Result<String, String> {
    let path = data_dir().join("api-token");
    std::fs::read_to_string(&path)
        .map(|text| text.trim().to_string())
        .map_err(|err| format!("{} could not be read ({err}). Start the daemon once; it writes this file.", path.display()))
}

fn find_on_path() -> Option<PathBuf> {
    std::env::var_os("PATH").and_then(|paths| {
        std::env::split_paths(&paths)
            .map(|dir| dir.join(EXE))
            .find(|candidate| candidate.is_file())
    })
}

/// Starts `explainer-media serve` detached from this window, with its output in the data folder.
/// Only an executable named explainer-media is accepted, so the UI cannot be used to run anything else.
#[tauri::command]
fn start_daemon(path: Option<String>) -> Result<String, String> {
    let exe = match path.map(|p| p.trim().to_string()).filter(|p| !p.is_empty()) {
        Some(given) => PathBuf::from(given),
        None => find_on_path().ok_or_else(|| format!("{EXE} is not on PATH; set its full path in Settings"))?,
    };
    let name = exe.file_name().and_then(|n| n.to_str()).unwrap_or_default().to_ascii_lowercase();
    if name != EXE {
        return Err(format!("expected a file named {EXE}, got {name}"));
    }
    if !exe.is_file() {
        return Err(format!("{} does not exist", exe.display()));
    }
    let logs = data_dir();
    std::fs::create_dir_all(&logs).map_err(|err| err.to_string())?;
    let open = |file: &str| {
        OpenOptions::new()
            .create(true)
            .append(true)
            .open(logs.join(file))
            .map_err(|err| err.to_string())
    };
    let mut command = Command::new(&exe);
    command
        .arg("serve")
        .stdin(Stdio::null())
        .stdout(open("daemon.out.log")?)
        .stderr(open("daemon.err.log")?);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
        command.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
    }
    let child = command.spawn().map_err(|err| format!("could not start {}: {err}", exe.display()))?;
    Ok(format!("started {} (pid {})", exe.display(), child.id()))
}

fn show_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| show_main(app)))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .invoke_handler(tauri::generate_handler![daemon_token, start_daemon])
        .setup(|app| {
            let open = MenuItem::with_id(app, "open", "Buka Explainer Media", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Keluar", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &quit])?;
            let mut tray = TrayIconBuilder::with_id("main")
                .tooltip("Explainer Media")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show_main(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        show_main(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing hides to the tray so job notifications keep arriving; "Keluar" in the tray quits.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running the Explainer Media desktop app");
}
