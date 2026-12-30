// Only the native app can select a package and stop the service. The webview
// supplies the version the user saw, never a download URL, key or command.
use super::{ensure_service, http_get, service_listening, sidecar, SPAWNED};
use serde_json::{json, Value};
use std::sync::Mutex;
use std::time::Duration;
use tauri::AppHandle;
use tauri_plugin_updater::{Error, UpdaterExt};

struct Progress {
    phase: &'static str,
    bytes: u64,
    total: Option<u64>,
    busy: bool,
    cancel: bool,
}
static STATE: Mutex<Progress> = Mutex::new(Progress {
    phase: "idle",
    bytes: 0,
    total: None,
    busy: false,
    cancel: false,
});
fn state() -> std::sync::MutexGuard<'static, Progress> {
    STATE.lock().unwrap_or_else(|e| e.into_inner())
}
pub fn installing() -> bool {
    state().phase == "installing"
}

fn package(version: &str, suffix: &str) -> String {
    format!("https://github.com/baitongren166-hub/agentbus/releases/download/v{version}/agentbus_{version}_{suffix}")
}
fn suffix() -> Option<&'static str> {
    #[cfg(target_os = "linux")]
    {
        use tauri::utils::{config::BundleType, platform::bundle_type};
        match bundle_type() {
            Some(BundleType::Deb) => Some("amd64.deb"),
            Some(BundleType::AppImage) => Some("amd64.AppImage"),
            _ => None,
        }
    }
    #[cfg(windows)]
    {
        Some("x64-setup.exe")
    }
    #[cfg(target_os = "macos")]
    {
        Some(if cfg!(target_arch = "aarch64") {
            "aarch64.app.tar.gz"
        } else {
            "x64.app.tar.gz"
        })
    }
}

#[tauri::command]
pub fn upgrade_status() -> Value {
    let s = state();
    json!({"phase":s.phase, "busy":s.busy, "bytes":s.bytes, "total":s.total})
}

#[tauri::command]
pub fn upgrade_cancel() {
    let mut s = state();
    if s.busy && s.phase == "waiting" {
        s.cancel = true;
    }
}

fn begin() -> bool {
    let mut s = state();
    if s.busy {
        return false;
    }
    *s = Progress {
        phase: "checking",
        busy: true,
        bytes: 0,
        total: None,
        cancel: false,
    };
    true
}

#[tauri::command]
pub async fn upgrade_start(app: AppHandle, version: String) -> Result<(), String> {
    if !begin() {
        return Err("busy".into());
    }
    let result = run(&app, &version).await;
    let mut s = state();
    s.phase = result.err().unwrap_or("idle");
    s.busy = false;
    Ok(())
}

fn request_idle() -> Result<bool, &'static str> {
    let msg = http_get(concat!(
        "/api/upgrade/prepare?current=",
        env!("CARGO_PKG_VERSION")
    ))
    .ok_or("service")?;
    let reply: Value = serde_json::from_str(&msg).map_err(|_| "service")?;
    match reply["upgrade"].as_str() {
        Some("busy") => Ok(false),
        Some("ready") => Ok(true),
        _ => Err("service"),
    }
}

async fn run(app: &AppHandle, expected: &str) -> Result<(), &'static str> {
    if sidecar(app).is_none() || std::env::var_os("AGENTBUS_CORE").is_some() {
        return Err("manual");
    }
    let platform = suffix().ok_or("manual")?;
    let updater = app
        .updater_builder()
        .timeout(Duration::from_secs(35))
        .build()
        .map_err(|_| "manifest")?;
    let mut update = updater
        .check()
        .await
        .map_err(|_| "manifest")?
        .ok_or("stale")?;
    if update.version != expected || update.download_url.as_str() != package(expected, platform) {
        return Err("stale");
    }
    update.timeout = Some(Duration::from_secs(1800));
    state().phase = "downloading";
    let bytes = update
        .download(
            |n, total| {
                let mut s = state();
                s.bytes += n as u64;
                s.total = total;
            },
            || state().phase = "verifying",
        )
        .await
        .map_err(|e| match e {
            Error::Minisign(_)
            | Error::Base64(_)
            | Error::SignedVersionMismatch { .. }
            | Error::MissingSignedVersion
            | Error::SignatureUtf8(_) => "signature",
            _ => "network",
        })?;
    loop {
        {
            let mut s = state();
            if s.cancel {
                return Ok(());
            }
            s.phase = "preparing";
        }
        if tauri::async_runtime::spawn_blocking(request_idle)
            .await
            .map_err(|_| "service")??
        {
            break;
        }
        state().phase = "waiting";
        tokio::time::sleep(Duration::from_secs(4)).await;
    }
    state().phase = "installing";
    let result = tauri::async_runtime::spawn_blocking(move || {
        for _ in 0..100 {
            std::thread::sleep(Duration::from_millis(200));
            if service_listening() {
                continue;
            }
            let mut child = SPAWNED.lock().unwrap_or_else(|e| e.into_inner());
            if child
                .as_mut()
                .is_some_and(|c| !matches!(c.try_wait(), Ok(Some(_))))
            {
                continue;
            }
            drop(child);
            return update.install(&bytes).map_err(|_| "install");
        }
        Err("service")
    })
    .await
    .unwrap_or(Err("install"));
    if result.is_ok() {
        app.restart()
    }
    ensure_service(app);
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn one_download_at_a_time() {
        assert!(begin());
        assert!(!begin());
        upgrade_cancel();
        assert!(!state().cancel);
        state().phase = "waiting";
        upgrade_cancel();
        assert!(state().cancel);
        state().busy = false;
    }
    #[test]
    fn official_url() {
        assert_eq!(package("0.7.1","amd64.deb"),"https://github.com/baitongren166-hub/agentbus/releases/download/v0.7.1/agentbus_0.7.1_amd64.deb");
    }
}

#[cfg(all(test, target_os = "macos"))]
mod release_validation {
    use super::*;
    use std::{fs, path::PathBuf};
    use tauri::test::{mock_builder, mock_context, noop_assets};

    // The release operator supplies already downloaded artifacts. Never use the
    // installed app as a target and never execute the downloaded binaries.
    #[test]
    #[ignore = "requires signed local release artifacts"]
    fn signed_packages() {
        let dir = PathBuf::from(std::env::var_os("AGENTBUS_RELEASE_DIR").unwrap());
        let conf: Value = serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let mut ctx = mock_context(noop_assets());
        ctx.config_mut().plugins = serde_json::from_value(conf["plugins"].clone()).unwrap();
        let app = mock_builder()
            .plugin(tauri_plugin_updater::Builder::new().build())
            .build(ctx)
            .unwrap();
        let manifest: Value =
            serde_json::from_slice(&fs::read(dir.join("latest.json")).unwrap()).unwrap();
        let version = manifest["version"].as_str().unwrap();
        assert_eq!(version, env!("CARGO_PKG_VERSION"));
        let root = std::env::temp_dir().join(format!("ab-test-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let dest = root.join("agentbus.app");
        fs::create_dir(&dest).unwrap();
        fs::write(dest.join("old"), "original").unwrap();
        let exe = dest.join("Contents/MacOS/agentbus");
        for (target, suffix) in [
            ("windows-x86_64", "x64-setup.exe"),
            ("linux-x86_64-appimage", "amd64.AppImage"),
            ("linux-x86_64-deb", "amd64.deb"),
            ("darwin-x86_64", "x64.app.tar.gz"),
            ("darwin-aarch64", "aarch64.app.tar.gz"),
        ] {
            let updater = app
                .updater_builder()
                .target(target)
                .executable_path(exe.clone())
                .build()
                .unwrap();
            let update = updater.restore_update(manifest.clone()).unwrap().unwrap();
            assert_eq!(update.download_url.as_str(), package(version, suffix));
            let mut data = fs::read(dir.join(format!("agentbus_{version}_{suffix}"))).unwrap();
            update.verify(&data).unwrap();
            data[0] ^= 1;
            assert!(update.verify(&data).is_err());
            data[0] ^= 1;
            let mut forged = manifest.clone();
            forged["version"] = json!("99.99.99");
            let bad = updater.restore_update(forged).unwrap().unwrap();
            assert!(matches!(
                bad.verify(&data),
                Err(Error::SignedVersionMismatch { .. })
            ));
            if target == "darwin-aarch64" {
                assert!(bad.install(&data).is_err());
                assert!(dest.join("old").exists());
                update.install(&data).unwrap();
                assert!(
                    exe.is_file()
                        && dest
                            .join("Contents/Resources/core-bin/agentbus-core")
                            .is_file()
                );
                assert!(!dest.join("old").exists());
                assert!(std::process::Command::new("codesign")
                    .args(["--verify", "--deep", "--strict"])
                    .arg(&dest)
                    .status()
                    .unwrap()
                    .success());
            }
        }
        fs::remove_dir_all(root).unwrap();
    }
}
