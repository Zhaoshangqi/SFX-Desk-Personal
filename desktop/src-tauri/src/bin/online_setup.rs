#[cfg(windows)]
fn setup() -> anyhow::Result<()> {
    use anyhow::{Context, ensure};
    use sfx_desk_personal_core::distribution::windows as dist;
    use std::{
        fs,
        io::{self, Write},
    };

    #[cfg(all(debug_assertions, feature = "distribution-qa"))]
    let fixture_parent =
        std::env::var_os("SFX_DISTRIBUTION_QA_INSTALL_PARENT").map(std::path::PathBuf::from);
    #[cfg(not(all(debug_assertions, feature = "distribution-qa")))]
    let fixture_parent = None;
    let is_fixture = fixture_parent.is_some();
    let Some(parent) = fixture_parent.or_else(|| {
        rfd::FileDialog::new()
            .set_title("选择安装位置（本地非 C 盘）")
            .pick_folder()
    }) else {
        return Ok(());
    };
    dist::fixed_data_path(&parent)?;
    let destination = parent.join("SFX Desk Personal");
    dist::fixed_data_path(&destination)?;
    ensure!(
        !destination.exists()
            || (destination.is_dir() && fs::read_dir(&destination)?.next().is_none()),
        "此位置已安装过 SFX Desk。请通过软件内更新，或选择另一个安装位置。"
    );
    let latest = dist::read_feed()?;
    let latest_version = latest.version.clone();
    let feed = sfx_desk_personal_core::distribution::first_install_feed(latest, || {
        dist::parse_signed_feed(include_bytes!("base-0.1.47.signed.json"))
    })?;
    if feed.version != latest_version {
        println!("先安装基础版 {}，启动后可在软件内更新到 {}。", feed.version, latest_version);
    }
    let entry = feed
        .install
        .first()
        .context("当前发布尚未提供首次安装文件")?;
    let stage = dist::stage(&parent, "setup-downloads")?;
    let total: u64 = feed.install.iter().map(|asset| asset.bytes).sum();
    let mut completed = 0u64;
    println!("SFX Desk Personal {}", feed.version);
    for asset in &feed.install {
        let mut previous = u64::MAX;
        dist::download(&feed, asset, &stage, |bytes| {
            let percent = (completed + bytes) * 100 / total;
            if percent != previous {
                previous = percent;
                print!("\r下载安装文件：{percent:>3}%");
                let _ = io::stdout().flush();
            }
        })?;
        completed += asset.bytes;
    }
    println!("\n正在安装…");
    let pins = feed
        .install
        .iter()
        .map(|item| dist::pin_download(&stage.join(&item.name), item))
        .collect::<anyhow::Result<Vec<_>>>()?;
    let mut install = dist::installer(&stage.join(&entry.name), &stage, &destination)?;
    install.arg("/SILENT");
    if is_fixture {
        install.args(["/NOICONS", "/TASKS="]);
    } else {
        install.arg("/TASKS=desktopicon");
    }
    let status = install.status()?;
    ensure!(
        status.success(),
        "安装未完成。日志：{}",
        stage.join("setup.log").display()
    );
    drop(pins);
    for asset in &feed.install {
        let _ = fs::remove_file(stage.join(&asset.name));
    }
    dist::fixed_data_path(&destination)?;
    let exe = destination.join("SFX Desk Personal.exe");
    dist::fixed_data_path(&exe)?;
    std::process::Command::new(exe)
        .current_dir(&destination)
        .spawn()
        .context("安装完成，但没有启动 SFX Desk")?;
    Ok(())
}

fn main() {
    #[cfg(windows)]
    if let Err(error) = setup() {
        #[cfg(all(debug_assertions, feature = "distribution-qa"))]
        if std::env::var_os("SFX_DISTRIBUTION_QA_ASSETS").is_some() {
            eprintln!("{error:#}");
            std::process::exit(1);
        }
        rfd::MessageDialog::new()
            .set_title("SFX Desk 在线安装")
            .set_description(format!("{error:#}"))
            .set_level(rfd::MessageLevel::Error)
            .show();
        std::process::exit(1);
    }
}
