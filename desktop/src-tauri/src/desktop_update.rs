use crate::distribution::{Asset, Feed, Layout, windows as dist};
use anyhow::{Context, Result, ensure};
use parking_lot::Mutex;
use serde::Serialize;
use std::path::PathBuf;
use tauri::{AppHandle, State, ipc::Channel};

#[derive(Default)]
pub struct DesktopUpdate(Mutex<Phase>);

#[derive(Default)]
enum Phase {
    #[default]
    Idle,
    Working,
    Offered(Box<Offer>),
    Ready(Box<Ready>),
}

struct Offer {
    feed: Feed,
    asset: Asset,
    executable: PathBuf,
    expected: String,
}

struct Ready {
    offer: Box<Offer>,
    package: PathBuf,
    stage: PathBuf,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Status {
    current: String,
    state: &'static str,
    version: Option<String>,
    notes: Option<String>,
    bytes: Option<u64>,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Progress {
    bytes: u64,
    total: u64,
}

#[tauri::command]
pub fn desktop_update_version(app: AppHandle) -> String {
    app.package_info().version.to_string()
}

fn message(error: anyhow::Error) -> String {
    format!("{error:#}")
}

fn status(current: String, state: &'static str) -> Status {
    Status {
        current,
        state,
        version: None,
        notes: None,
        bytes: None,
    }
}

fn inspect(current: String) -> Result<(Status, Option<Offer>)> {
    if !dist::configured() {
        return Ok((status(current, "notConfigured"), None));
    }
    let executable = std::env::current_exe()?;
    dist::fixed_data_path(&executable)?;
    let install = executable.parent().context("程序未安装在本地目录")?;
    let binding = install.join("data-location.json");
    let layout = if binding.exists() {
        dist::fixed_data_path(&binding)?;
        Layout::Bound
    } else {
        Layout::Registered
    };
    let feed = dist::read_feed()?;
    if !feed.is_newer(&current)? {
        return Ok((status(current, "current"), None));
    }
    let Some(update) = feed.offer(&current, layout)? else {
        return Ok((
            Status {
                version: Some(feed.version),
                ..status(current, "manual")
            },
            None,
        ));
    };
    ensure!(
        dist::program_digest(&executable)? == update.program_sha256,
        "本机程序与此补丁不匹配"
    );
    let view = Status {
        current,
        state: "available",
        version: Some(feed.version.clone()),
        notes: Some(feed.notes.clone()),
        bytes: Some(update.asset.bytes),
    };
    let asset = update.asset.clone();
    let expected = update.program_sha256.clone();
    Ok((
        view,
        Some(Offer {
            feed,
            asset,
            executable,
            expected,
        }),
    ))
}

#[tauri::command]
pub async fn check_desktop_update(
    app: AppHandle,
    state: State<'_, DesktopUpdate>,
) -> std::result::Result<Status, String> {
    let previous = {
        let mut phase = state.0.lock();
        if matches!(*phase, Phase::Working | Phase::Ready(_)) {
            return Err("有更新任务尚未完成".into());
        }
        std::mem::replace(&mut *phase, Phase::Working)
    };
    let current = app.package_info().version.to_string();
    let result = tauri::async_runtime::spawn_blocking(move || inspect(current)).await;
    let mut phase = state.0.lock();
    // A transient failure must not invalidate an offer already visible in the workbench.
    *phase = previous;
    let (status, offer) = result
        .map_err(|error| error.to_string())?
        .map_err(message)?;
    *phase = offer.map_or(Phase::Idle, |offer| Phase::Offered(Box::new(offer)));
    Ok(status)
}

#[tauri::command]
pub async fn download_desktop_update(
    progress: Channel<Progress>,
    state: State<'_, DesktopUpdate>,
) -> std::result::Result<(), String> {
    let offer = {
        let mut phase = state.0.lock();
        match std::mem::replace(&mut *phase, Phase::Working) {
            Phase::Offered(offer) => offer,
            previous => {
                *phase = previous;
                return Err("请先检查可用更新".into());
            }
        }
    };
    let result = tauri::async_runtime::spawn_blocking(move || {
        let result = (|| -> Result<_> {
            let stage = dist::stage(
                offer.executable.parent().context("安装目录无效")?,
                "updates",
            )?;
            let total = offer.asset.bytes;
            let mut last = u64::MAX;
            let package = dist::download(&offer.feed, &offer.asset, &stage, |bytes| {
                let percent = bytes * 100 / total;
                if percent != last {
                    last = percent;
                    let _ = progress.send(Progress { bytes, total });
                }
            })?;
            Ok((package, stage))
        })();
        (offer, result)
    })
    .await;
    let mut phase = state.0.lock();
    *phase = Phase::Idle;
    let (offer, result) = result.map_err(|error| error.to_string())?;
    match result {
        Ok((package, stage)) => {
            *phase = Phase::Ready(Box::new(Ready {
                offer,
                package,
                stage,
            }));
            Ok(())
        }
        Err(error) => {
            *phase = Phase::Offered(offer);
            Err(message(error))
        }
    }
}

#[tauri::command]
pub async fn install_desktop_update(
    app: AppHandle,
    state: State<'_, DesktopUpdate>,
) -> std::result::Result<(), String> {
    let ready = {
        let mut phase = state.0.lock();
        match std::mem::replace(&mut *phase, Phase::Working) {
            Phase::Ready(ready) => ready,
            previous => {
                *phase = previous;
                return Err("更新文件尚未准备好".into());
            }
        }
    };
    let result = tauri::async_runtime::spawn_blocking(move || {
        let apply = (|| -> Result<()> {
            ensure!(
                dist::program_digest(&ready.offer.executable)? == ready.offer.expected,
                "本机程序已改变"
            );
            let _pin = dist::pin_download(&ready.package, &ready.offer.asset)?;
            dist::installer(
                &ready.package,
                &ready.stage,
                ready.offer.executable.parent().context("安装目录无效")?,
            )?
            .arg("/VERYSILENT")
            .arg(format!("/SFXWAITPID={}", std::process::id()))
            .arg("/SFXRESTART=1")
            .spawn()
            .context("未能启动更新安装程序")?;
            Ok(())
        })();
        (ready, apply)
    })
    .await;
    let mut phase = state.0.lock();
    *phase = Phase::Idle;
    let (ready, apply) = result.map_err(|error| error.to_string())?;
    if let Err(error) = apply {
        *phase = Phase::Ready(ready);
        return Err(message(error));
    }
    drop(phase);
    crate::window_placement::save_main(&app);
    app.exit(0);
    Ok(())
}
