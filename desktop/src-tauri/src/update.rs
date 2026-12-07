//! Self-update of the installed app from the GitHub releases named in tauri.conf.json.

use crate::{graceful_shutdown, send_backend_request, start_backend, ApiRequest, BackendState};
use serde_json::{json, Value};
use std::sync::atomic::{AtomicBool, Ordering};
use tauri_plugin_updater::{Update, UpdaterExt};

static INSTALLING: AtomicBool = AtomicBool::new(false);

/// Installing closes the app, so it must not cut an upload in half.
async fn ensure_idle(state: &BackendState) -> Result<(), String> {
    // A backend that never came up has nothing running, and an update may be what repairs it.
    let Some(info) = state.info() else {
        return Ok(());
    };
    let request = ApiRequest {
        path: "/api/runtime/busy".into(),
        method: None,
        body: None,
        timeout_ms: Some(10_000),
    };
    let reply = send_backend_request(&request, &info, state)
        .await
        .map_err(|(error, _)| error)?;
    if reply.get("busy").and_then(Value::as_u64) == Some(0) {
        Ok(())
    } else {
        Err("Đang có video được xử lý. Hãy cập nhật sau khi chạy xong.".into())
    }
}

async fn find_update(app: &tauri::AppHandle, state: &BackendState) -> Result<Option<Update>, String> {
    let exit_app = app.clone();
    let exit_state = state.clone();
    app.updater_builder()
        // The installer ends this process without the normal exit events, and a backend that is
        // still running would keep its files locked.
        .on_before_exit(move || {
            graceful_shutdown(&exit_state);
            exit_app.cleanup_before_exit();
        })
        .build()
        .map_err(|error| error.to_string())?
        .check()
        .await
        .map_err(|error| error.to_string())
}

#[tauri::command]
pub async fn check_update(
    app: tauri::AppHandle,
    state: tauri::State<'_, BackendState>,
) -> Result<Option<Value>, String> {
    // A dev build runs from the source tree; installing over it makes no sense.
    if cfg!(debug_assertions) {
        return Ok(None);
    }
    let update = find_update(&app, &state).await?;
    Ok(update.map(|update| json!({ "version": update.version, "notes": update.body })))
}

#[tauri::command]
pub async fn install_update(
    app: tauri::AppHandle,
    state: tauri::State<'_, BackendState>,
) -> Result<(), String> {
    if cfg!(debug_assertions) {
        return Err("Bản dev không tự cập nhật".into());
    }
    if INSTALLING.swap(true, Ordering::SeqCst) {
        return Err("Đang cập nhật".into());
    }
    let result = download_and_install(app, state.inner().clone()).await;
    INSTALLING.store(false, Ordering::SeqCst);
    result
}

async fn download_and_install(app: tauri::AppHandle, state: BackendState) -> Result<(), String> {
    ensure_idle(&state).await?;
    let update = find_update(&app, &state)
        .await?
        .ok_or("Không còn bản cập nhật nào")?;
    let bytes = update
        .download(|_, _| {}, || {})
        .await
        .map_err(|error| error.to_string())?;
    // An upload may have started while the installer was downloading.
    ensure_idle(&state).await?;
    // Off the async runtime: shutting the backend down uses a blocking HTTP client.
    let installed = tauri::async_runtime::spawn_blocking(move || update.install(bytes))
        .await
        .map_err(|error| error.to_string())
        .and_then(|result| result.map_err(|error| error.to_string()));
    // A successful install never returns. After a failed one, bring the backend back.
    if installed.is_err() && state.quitting.swap(false, Ordering::SeqCst) {
        start_backend(app, state)?;
    }
    installed
}
