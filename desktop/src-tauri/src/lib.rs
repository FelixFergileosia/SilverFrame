//! Thin shell around the explainer-media daemon. The daemon does the work; this file only
//! reads its API token, starts it when it is down, installs desktop updates, and keeps the
//! window in the tray.

use std::fs::OpenOptions;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::Duration;

use tauri::ipc::Channel;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, WindowEvent};
use tauri_plugin_updater::UpdaterExt;

const EXE: &str = if cfg!(windows) { "explainer-media.exe" } else { "explainer-media" };
/// The UI talks to the same address (DAEMON in src/api.ts).
const DAEMON_PORT: u16 = 3196;
/// Desktop releases are tagged desktop-v<x.y.z> here (PROJECT in src/releases.ts).
const REPOSITORY: &str = "FelixFergileosia/SilverFrame";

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

fn daemon_listening() -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], DAEMON_PORT));
    TcpStream::connect_timeout(&addr, Duration::from_millis(400)).is_ok()
}

/// Starts `explainer-media serve` detached from this window, with its output in the data folder,
/// unless something already listens on the daemon port. Returns whether a new process was started.
/// Only an executable named explainer-media is accepted, so the UI cannot be used to run anything else.
/// Async so the port probe does not block the window's thread.
#[tauri::command]
async fn start_daemon(path: Option<String>) -> Result<bool, String> {
    if daemon_listening() {
        return Ok(false);
    }
    let exe = match path.map(|p| p.trim().to_string()).filter(|p| !p.is_empty()) {
        Some(given) => PathBuf::from(given),
        None => find_on_path().ok_or_else(|| format!("{EXE} is not on PATH; set its full path in the launcher's Settings"))?,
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
    command.spawn().map_err(|err| format!("could not start {}: {err}", exe.display()))?;
    Ok(true)
}

#[derive(Clone, serde::Serialize)]
struct Download {
    received: u64,
    total: Option<u64>,
}

/// Installs the desktop release `tag` from its latest.json. The repository also publishes daemon
/// releases, so the manifest URL is built from the desktop tag instead of `releases/latest`.
/// The plugin checks the installer against the public key in tauri.conf.json before running it.
/// On Windows the installer closes this app and starts the new version, so success never returns.
#[tauri::command]
async fn install_update(app: AppHandle, tag: String, progress: Channel<Download>) -> Result<(), String> {
    let version = tag
        .strip_prefix("desktop-v")
        .filter(|v| v.split('.').count() == 3 && v.split('.').all(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit())))
        .ok_or_else(|| format!("{tag} is not a desktop release tag"))?;
    let manifest = format!("https://github.com/{REPOSITORY}/releases/download/{tag}/latest.json");
    let updater = app
        .updater_builder()
        .endpoints(vec![manifest.parse().map_err(|err| format!("{manifest}: {err}"))?])
        .and_then(|builder| builder.build())
        .map_err(|err| err.to_string())?;
    let update = updater
        .check()
        .await
        .map_err(|err| err.to_string())?
        .ok_or_else(|| format!("{tag} is not newer than the installed version"))?;
    if update.version != version {
        return Err(format!("{tag} announces version {} in latest.json", update.version));
    }
    let mut received = 0;
    update
        .download_and_install(
            |chunk, total| {
                received += chunk as u64;
                let _ = progress.send(Download { received, total });
            },
            || {},
        )
        .await
        .map_err(|err| err.to_string())?;
    app.restart()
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
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![daemon_token, start_daemon, install_update])
        .setup(|app| {
            let open = MenuItem::with_id(app, "open", "Open SilverFrame", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &quit])?;
            let mut tray = TrayIconBuilder::with_id("main")
                .tooltip("SilverFrame")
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
            // Closing hides to the tray so job notifications keep arriving; "Quit" in the tray quits.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running the SilverFrame desktop app");
}
