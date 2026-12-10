use super::{Asset, FEED_URL, Feed, MAX_FEED, copy_verified, parse};
use ::windows::{
    Win32::{
        Security::Cryptography::{
            BCRYPT_ALG_HANDLE, BCRYPT_KEY_HANDLE, BCRYPT_PAD_PKCS1, BCRYPT_PKCS1_PADDING_INFO,
            BCRYPT_RSA_ALGORITHM, BCRYPT_RSAPUBLIC_BLOB, BCRYPT_SHA256_ALGORITHM,
            BCryptCloseAlgorithmProvider, BCryptDestroyKey, BCryptImportKeyPair,
            BCryptOpenAlgorithmProvider, BCryptVerifySignature,
        },
        Storage::FileSystem::GetDriveTypeW,
        System::SystemInformation::GetSystemDirectoryW,
    },
    core::{HSTRING, PCWSTR},
};
use anyhow::{Context, Result, ensure};
use sha2::{Digest, Sha256};
use std::{
    ffi::OsString,
    fs::{self, File, OpenOptions},
    io::{self, Read},
    os::windows::{
        ffi::OsStringExt,
        fs::{MetadataExt, OpenOptionsExt},
        process::CommandExt,
    },
    path::{Component, Path, PathBuf, Prefix},
    process::{Child, ChildStdout, Command, Stdio},
};

const REPARSE_POINT: u32 = 0x400;
const DRIVE_FIXED: u32 = 3;
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub fn configured() -> bool {
    option_env!("SFX_DISTRIBUTION_PUBLIC_KEY").is_some_and(|key| !key.is_empty())
}

#[cfg(all(debug_assertions, feature = "distribution-qa"))]
fn fixture_asset(name: &str) -> Result<Option<File>> {
    let Some(directory) = std::env::var_os("SFX_DISTRIBUTION_QA_ASSETS") else {
        return Ok(None);
    };
    let path = PathBuf::from(directory).join(name);
    fixed_data_path(&path)?;
    Ok(Some(File::open(path)?))
}

pub fn verify_signature(key: &[u8], body: &[u8], signature: &[u8]) -> Result<()> {
    let mut provider = BCRYPT_ALG_HANDLE::default();
    let mut imported = BCRYPT_KEY_HANDLE::default();
    // CNG owns the imported public key until it and its provider are closed.
    unsafe {
        BCryptOpenAlgorithmProvider(
            &mut provider,
            BCRYPT_RSA_ALGORITHM,
            PCWSTR::null(),
            Default::default(),
        )
        .ok()
        .context("无法打开 Windows 签名验证")?;
        let result =
            BCryptImportKeyPair(provider, None, BCRYPT_RSAPUBLIC_BLOB, &mut imported, key, 0)
                .ok()
                .context("更新公钥不正确")
                .and_then(|_| {
                    let padding = BCRYPT_PKCS1_PADDING_INFO {
                        pszAlgId: BCRYPT_SHA256_ALGORITHM,
                    };
                    let hash = Sha256::digest(body);
                    let outcome = BCryptVerifySignature(
                        imported,
                        Some((&raw const padding).cast()),
                        &hash,
                        signature,
                        BCRYPT_PAD_PKCS1,
                    )
                    .ok()
                    .context("更新签名不正确");
                    let _ = BCryptDestroyKey(imported);
                    outcome
                });
        let _ = BCryptCloseAlgorithmProvider(provider, 0);
        result
    }
}

fn system_curl() -> Result<PathBuf> {
    let mut buffer = [0u16; 512];
    let len = unsafe { GetSystemDirectoryW(Some(&mut buffer)) } as usize;
    ensure!((1..buffer.len()).contains(&len), "找不到 Windows 系统目录");
    let path = PathBuf::from(OsString::from_wide(&buffer[..len])).join("curl.exe");
    ensure!(path.is_file(), "缺少 Windows 系统自带的 curl.exe");
    Ok(path)
}

struct Download {
    process: Child,
    stdout: ChildStdout,
}

impl Download {
    fn start(url: &str, max_seconds: &str) -> Result<Self> {
        let mut child = Command::new(system_curl()?)
            .args([
                "--disable",
                "--fail",
                "--silent",
                "--location",
                "--max-redirs",
                "5",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--connect-timeout",
                "15",
                "--speed-time",
                "60",
                "--speed-limit",
                "1024",
                "--max-time",
                max_seconds,
                "--",
                url,
            ])
            .creation_flags(CREATE_NO_WINDOW)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .context("无法启动下载")?;
        let stdout = child.stdout.take().context("无法打开下载流")?;
        Ok(Self {
            process: child,
            stdout,
        })
    }

    fn finish(&mut self) -> Result<()> {
        ensure!(
            self.process.wait()?.success(),
            "下载未完成，请检查网络后重试"
        );
        Ok(())
    }
}

impl Drop for Download {
    fn drop(&mut self) {
        if let Ok(None) = self.process.try_wait() {
            let _ = self.process.kill();
            let _ = self.process.wait();
        }
    }
}

pub fn parse_signed_feed(bytes: &[u8]) -> Result<Feed> {
    let key = option_env!("SFX_DISTRIBUTION_PUBLIC_KEY")
        .filter(|key| !key.is_empty())
        .context("此构建未配置更新签名公钥")?;
    let key = hex::decode(key).context("此构建的更新公钥无效")?;
    parse(bytes, |body, signature| verify_signature(&key, body, signature))
}

pub fn read_feed() -> Result<Feed> {
    #[cfg(all(debug_assertions, feature = "distribution-qa"))]
    if let Some(input) = fixture_asset("sfx-distribution-v1.json")? {
        let mut bytes = Vec::new();
        input.take(MAX_FEED + 1).read_to_end(&mut bytes)?;
        return parse_signed_feed(&bytes);
    }
    let mut request = Download::start(FEED_URL, "25")?;
    let mut bytes = Vec::new();
    (&mut request.stdout)
        .take(MAX_FEED + 1)
        .read_to_end(&mut bytes)?;
    ensure!(bytes.len() as u64 <= MAX_FEED, "更新清单超过大小上限");
    request.finish()?;
    parse_signed_feed(&bytes)
}

pub fn fixed_data_path(path: &Path) -> Result<()> {
    let mut components = path.components();
    let drive = match components.next() {
        Some(Component::Prefix(p)) => match p.kind() {
            Prefix::Disk(d) | Prefix::VerbatimDisk(d) => d,
            _ => anyhow::bail!("需要非 C 盘的本地固定磁盘"),
        },
        _ => anyhow::bail!("需要绝对路径"),
    };
    ensure!(
        drive.to_ascii_uppercase() != b'C'
            && components.next() == Some(Component::RootDir)
            && components.all(|part| matches!(part, Component::Normal(_))),
        "需要非 C 盘的本地固定磁盘"
    );
    let drive_root = HSTRING::from(format!("{}:\\", drive as char));
    ensure!(
        unsafe { GetDriveTypeW(&drive_root) } == DRIVE_FIXED,
        "不支持网络或移动磁盘"
    );
    for ancestor in path.ancestors() {
        match fs::symlink_metadata(ancestor) {
            Ok(info) => ensure!(
                info.file_attributes() & REPARSE_POINT == 0,
                "不使用重解析路径"
            ),
            Err(error) if error.kind() == io::ErrorKind::NotFound => (),
            Err(error) => return Err(error.into()),
        }
    }
    Ok(())
}

pub fn program_digest(path: &Path) -> Result<String> {
    fixed_data_path(path)?;
    let mut file = File::open(path)?;
    let mut hash = Sha256::new();
    io::copy(&mut file, &mut hash)?;
    Ok(hex::encode(hash.finalize()))
}

pub fn stage(directory: &Path, category: &str) -> Result<PathBuf> {
    fixed_data_path(directory)?;
    let path = directory.join(format!(".sfx-{category}"));
    fixed_data_path(&path)?;
    fs::create_dir_all(&path)?;
    fixed_data_path(&path)?;
    let path = path.join(uuid::Uuid::new_v4().to_string());
    fs::create_dir(&path)?;
    Ok(path)
}

pub fn download(
    feed: &Feed,
    asset: &Asset,
    directory: &Path,
    progress: impl FnMut(u64),
) -> Result<PathBuf> {
    fixed_data_path(directory)?;
    let target = directory.join(&asset.name);
    let temporary = target.with_extension("partial");
    let mut output = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temporary)?;
    let result = (|| -> Result<()> {
        #[cfg(all(debug_assertions, feature = "distribution-qa"))]
        if let Some(input) = fixture_asset(&asset.name)? {
            copy_verified(input, &mut output, asset, progress)?;
            output.sync_all()?;
            return Ok(());
        }
        let mut request = Download::start(&feed.url_for(asset), "3600")?;
        copy_verified(&mut request.stdout, &mut output, asset, progress)?;
        request.finish()?;
        output.sync_all()?;
        Ok(())
    })();
    drop(output);
    if let Err(error) = result {
        let _ = fs::remove_file(&temporary);
        return Err(error);
    }
    if let Err(error) = fs::rename(&temporary, &target) {
        let _ = fs::remove_file(&temporary);
        return Err(error.into());
    }
    Ok(target)
}

pub fn pin_download(path: &Path, asset: &Asset) -> Result<File> {
    fixed_data_path(path)?;
    let file = OpenOptions::new().read(true).share_mode(1).open(path)?;
    copy_verified(&file, io::sink(), asset, |_| {})?;
    Ok(file)
}

pub fn installer(executable: &Path, staging: &Path, destination: &Path) -> Result<Command> {
    fixed_data_path(executable)?;
    fixed_data_path(staging)?;
    fixed_data_path(destination)?;
    let mut command = Command::new(executable);
    command
        .current_dir(staging)
        .env("TEMP", staging)
        .env("TMP", staging)
        .env("TMPDIR", staging)
        .arg(format!("/DIR={}", destination.display()))
        .args(["/NORESTART", "/SUPPRESSMSGBOXES"])
        .arg(format!("/LOG={}", staging.join("setup.log").display()));
    Ok(command)
}
