//! Starting with Windows. On by default in the installed app; the Settings switch turns it off.

use tauri::Manager;
use tauri_plugin_autostart::ManagerExt;

/// Given to the copy Windows starts at login, which stays in the tray.
pub const HIDDEN_FLAG: &str = "--hidden";

/// A debug build needs the Vite server, so it must never register itself.
const SUPPORTED: bool = !cfg!(debug_assertions);

/// Turns it on at the first launch only, so a later "off" is never overridden.
pub fn enable_by_default(app: &tauri::AppHandle) {
    if !SUPPORTED {
        return;
    }
    let Ok(folder) = app.path().app_config_dir() else {
        return;
    };
    let marker = folder.join("autostart-initialized");
    if marker.exists() || app.autolaunch().enable().is_err() {
        return;
    }
    let _ = std::fs::create_dir_all(&folder);
    let _ = std::fs::write(marker, b"");
}

/// `None` where this build cannot start with Windows.
#[tauri::command]
pub fn get_autostart(app: tauri::AppHandle) -> Result<Option<bool>, String> {
    if !SUPPORTED {
        return Ok(None);
    }
    app.autolaunch()
        .is_enabled()
        .map(Some)
        .map_err(|error| error.to_string())
}

#[tauri::command]
pub fn set_autostart(app: tauri::AppHandle, enabled: bool) -> Result<(), String> {
    if !SUPPORTED {
        return Err("Chỉ bật được ở bản cài đặt.".into());
    }
    let launcher = app.autolaunch();
    let result = if enabled {
        launcher.enable()
    } else {
        launcher.disable()
    };
    result.map_err(|error| error.to_string())
}
