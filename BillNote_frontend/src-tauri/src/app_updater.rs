//! 应用内自动更新（tauri-plugin-updater）。
//!
//! 只有打包时在配置里写入了 `plugins.updater`（公钥 + 更新地址）才会注册插件；
//! 开发版和没有签名密钥的构建照常运行，前端只会看到“未启用应用内更新”，
//! 继续用原来的“前往发布页”下载。打包与密钥说明见 docs/studio/AUTO_UPDATE.md。

use serde::Serialize;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Mutex;
use tauri::{AppHandle, Emitter, State};
use tauri_plugin_updater::{Update, UpdaterExt};

pub const PROGRESS_EVENT: &str = "app-update-progress";
// 进度事件最小间隔字节数，避免每个网络分块都发一次事件。
const PROGRESS_STEP_BYTES: u64 = 512 * 1024;

pub struct AppUpdaterState {
    enabled: bool,
    pending: Mutex<Option<Update>>,
    check_seq: AtomicU64,
    installing: AtomicBool,
}

impl AppUpdaterState {
    pub fn new(enabled: bool) -> Self {
        Self {
            enabled,
            pending: Mutex::new(None),
            check_seq: AtomicU64::new(0),
            installing: AtomicBool::new(false),
        }
    }
}

/// 仅当 `plugins.updater` 含非空 `pubkey` 且至少配置一个 `https://` 端点时才启用应用内更新。
pub fn is_configured(config: &tauri::Config) -> bool {
    let Some(updater) = config.plugins.0.get("updater").and_then(|value| value.as_object()) else {
        return false;
    };
    let pubkey_ok = updater
        .get("pubkey")
        .and_then(|value| value.as_str())
        .map(|s| !s.trim().is_empty())
        .unwrap_or(false);
    let endpoints_ok = updater
        .get("endpoints")
        .and_then(|value| value.as_array())
        .map(|arr| {
            !arr.is_empty()
                && arr.iter().all(|item| {
                    item.as_str()
                        .map(|url| url.trim().starts_with("https://"))
                        .unwrap_or(false)
                })
        })
        .unwrap_or(false);
    pubkey_ok && endpoints_ok
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppUpdateInfo {
    available: bool,
    current_version: String,
    version: Option<String>,
    notes: Option<String>,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct AppUpdateProgress {
    phase: &'static str,
    downloaded: u64,
    total: Option<u64>,
}

#[tauri::command]
pub fn app_updater_configured(state: State<'_, AppUpdaterState>) -> bool {
    state.enabled
}

#[tauri::command]
pub async fn check_app_update(app: AppHandle, state: State<'_, AppUpdaterState>) -> Result<AppUpdateInfo, String> {
    if !state.enabled {
        return Err("这个版本没有启用应用内更新，请到发布页下载新版安装包。".into());
    }
    let seq = state.check_seq.fetch_add(1, Ordering::SeqCst) + 1;
    let handle = app.clone();
    // 安装程序运行前必须先停掉后端，否则它占着文件和端口，安装会失败。
    let updater = match app
        .updater_builder()
        .on_before_exit(move || {
            super::desktop::stop_quick_capture_hotkey();
            super::kill_backend_sidecar(&handle);
        })
        .build()
    {
        Ok(updater) => updater,
        Err(error) => {
            if state.check_seq.load(Ordering::SeqCst) == seq {
                if let Ok(mut guard) = state.pending.lock() {
                    *guard = None;
                }
            }
            return Err(format!("初始化更新组件失败：{error}"));
        }
    };
    let update = match updater.check().await {
        Ok(update) => update,
        Err(error) => {
            if state.check_seq.load(Ordering::SeqCst) == seq {
                if let Ok(mut guard) = state.pending.lock() {
                    *guard = None;
                }
            }
            return Err(format!("检查更新失败：{error}"));
        }
    };
    let current_version = app.package_info().version.to_string();
    let info = match &update {
        Some(update) => AppUpdateInfo {
            available: true,
            current_version,
            version: Some(update.version.clone()),
            notes: update.body.clone(),
        },
        None => AppUpdateInfo { available: false, current_version, version: None, notes: None },
    };
    if state.check_seq.load(Ordering::SeqCst) == seq {
        *state.pending.lock().map_err(|_| "更新状态不可用".to_string())? = update;
    }
    Ok(info)
}

#[tauri::command]
pub async fn install_app_update(app: AppHandle, state: State<'_, AppUpdaterState>, version: String) -> Result<(), String> {
    if !state.enabled {
        return Err("这个版本没有启用应用内更新。".into());
    }
    let update = {
        let guard = state.pending.lock().map_err(|_| "更新状态不可用".to_string())?;
        match guard.as_ref() {
            Some(update) if update.version == version => update.clone(),
            Some(_) => return Err("待安装的版本已变化，请重新检查更新。".into()),
            None => return Err("请先检查更新。".into()),
        }
    };
    if state.installing.swap(true, Ordering::SeqCst) {
        return Err("更新已在下载中。".into());
    }
    let result = download_and_install(&app, &update).await;
    // Windows 上安装成功会直接退出进程，走到这里说明失败了，或者是其他平台。
    state.installing.store(false, Ordering::SeqCst);
    result?;
    app.restart();
}

async fn download_and_install(app: &AppHandle, update: &Update) -> Result<(), String> {
    let mut downloaded: u64 = 0;
    let mut last_emitted: u64 = 0;
    let emitter = app.clone();
    let bytes = update
        .download(
            |chunk, total| {
                downloaded += chunk as u64;
                let finished = total.map(|total| downloaded >= total).unwrap_or(false);
                if downloaded - last_emitted >= PROGRESS_STEP_BYTES || finished {
                    last_emitted = downloaded;
                    let _ = emitter.emit(PROGRESS_EVENT, AppUpdateProgress { phase: "downloading", downloaded, total });
                }
            },
            || {},
        )
        .await
        .map_err(|error| format!("下载更新失败：{error}"))?;
    let size = bytes.len() as u64;
    let _ = app.emit(PROGRESS_EVENT, AppUpdateProgress { phase: "installing", downloaded: size, total: Some(size) });
    update.install(bytes).map_err(|error| format!("安装更新失败：{error}"))
}

#[cfg(test)]
mod tests {
    use super::is_configured;

    fn config(value: serde_json::Value) -> tauri::Config {
        serde_json::from_value(value).expect("valid tauri config")
    }

    #[test]
    fn updater_is_off_without_plugin_config() {
        assert!(!is_configured(&config(serde_json::json!({ "identifier": "com.example.app" }))));
        assert!(!is_configured(&config(serde_json::json!({
            "identifier": "com.example.app",
            "plugins": { "updater": { "pubkey": " ", "endpoints": ["https://example.com/latest.json"] } }
        }))));
        assert!(!is_configured(&config(serde_json::json!({
            "identifier": "com.example.app",
            "plugins": { "updater": { "pubkey": "abc", "endpoints": ["http://example.com/latest.json"] } }
        }))));
    }

    #[test]
    fn updater_is_on_with_plugin_config() {
        let value = serde_json::json!({
            "identifier": "com.example.app",
            "plugins": { "updater": { "pubkey": "abc", "endpoints": ["https://example.com/latest.json"] } }
        });
        assert!(is_configured(&config(value)));
    }

    #[test]
    fn plugin_config_written_by_build_script_parses() {
        let value = serde_json::json!({
            "pubkey": "abc",
            "endpoints": ["https://example.com/latest.json"],
            "windows": { "installMode": "passive" }
        });
        serde_json::from_value::<tauri_plugin_updater::Config>(value).expect("updater config parses");
    }
}
