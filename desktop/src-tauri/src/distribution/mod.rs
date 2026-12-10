use anyhow::{Context, Result, bail, ensure};
use semver::Version;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::io::{Read, Write};

#[cfg(test)]
mod tests;
#[cfg(windows)]
pub mod windows;

const REPOSITORY: &str = "https://github.com/Zhaoshangqi/SFX-Desk-Personal/releases";
pub const FEED_URL: &str = "https://github.com/Zhaoshangqi/SFX-Desk-Personal/releases/latest/download/sfx-distribution-v1.json";
pub const MAX_FEED: u64 = 128 * 1024;
const BASE_VERSION: &str = "0.1.47";
const BASE_REGISTERED_SHA: &str = "973110c6d67ffdd2286bbd877753d7e15769720bbdb5597816213c540c3639af";
const MAX_ARTIFACT: u64 = 2 * 1024 * 1024 * 1024 - 1;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Layout {
    Registered,
    Bound,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Asset {
    pub name: String,
    pub bytes: u64,
    pub sha256: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Update {
    pub from: String,
    pub layout: Layout,
    pub program_sha256: String,
    pub asset: Asset,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Feed {
    pub schema: u32,
    pub version: String,
    pub notes: String,
    pub update: Vec<Update>,
    pub install: Vec<Asset>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {
    body: String,
    signature: String,
}

pub fn parse(data: &[u8], verify: impl FnOnce(&[u8], &[u8]) -> Result<()>) -> Result<Feed> {
    ensure!(data.len() as u64 <= MAX_FEED, "更新清单超过大小上限");
    let envelope: Envelope = serde_json::from_slice(data).context("无效的更新清单")?;
    let signature = hex::decode(envelope.signature).context("更新签名格式不正确")?;
    verify(envelope.body.as_bytes(), &signature).context("更新签名校验未通过")?;
    let feed: Feed = serde_json::from_str(&envelope.body).context("签名清单内容无效")?;
    feed.validate()?;
    Ok(feed)
}

fn version(input: &str) -> Result<Version> {
    let value = Version::parse(input).context("无效的发布版本")?;
    ensure!(
        value.pre.is_empty() && value.build.is_empty() && input == value.to_string(),
        "不支持此版本标记"
    );
    Ok(value)
}

fn sha(value: &str) -> Result<()> {
    ensure!(
        value.len() == 64
            && value
                .bytes()
                .all(|ch| ch.is_ascii_hexdigit() && !ch.is_ascii_uppercase()),
        "无效的 SHA-256 校验值"
    );
    Ok(())
}

impl Asset {
    fn validate(&self, expected: &str) -> Result<()> {
        ensure!(self.name == expected, "分发文件名与版本不匹配");
        ensure!(
            (1..=MAX_ARTIFACT).contains(&self.bytes),
            "分发文件大小超出范围"
        );
        sha(&self.sha256)
    }
}

impl Feed {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.schema == 1
                && self.notes.len() <= 16 * 1024
                && self.update.len() <= 64
                && self.install.len() <= 8,
            "不支持的分发清单"
        );
        let target = version(&self.version)?;
        let mut seen = std::collections::HashSet::new();
        for patch in &self.update {
            ensure!(
                version(&patch.from)? < target && seen.insert((&patch.from, patch.layout)),
                "重复或无效的更新路径"
            );
            let suffix = if patch.layout == Layout::Bound {
                "-bound"
            } else {
                ""
            };
            patch.asset.validate(&format!(
                "SFX-Desk-Personal-{}-to-{}-Update{suffix}-win-x64.exe",
                patch.from, self.version
            ))?;
            sha(&patch.program_sha256)?;
        }
        let stem = format!("SFX-Desk-Personal-{}-win-x64-Setup", self.version);
        for (index, part) in self.install.iter().enumerate() {
            let expected = if index == 0 {
                format!("{stem}.exe")
            } else {
                format!("{stem}-{index}.bin")
            };
            part.validate(&expected)?;
        }
        Ok(())
    }

    pub fn offer(&self, current: &str, layout: Layout) -> Result<Option<&Update>> {
        if version(&self.version)? <= version(current)? {
            return Ok(None);
        }
        Ok(self
            .update
            .iter()
            .find(|entry| entry.from == current && entry.layout == layout))
    }

    pub fn is_newer(&self, current: &str) -> Result<bool> {
        Ok(version(&self.version)? > version(current)?)
    }

    pub fn url_for(&self, asset: &Asset) -> String {
        format!("{REPOSITORY}/download/v{}/{}", self.version, asset.name)
    }
}

pub fn first_install_feed(latest: Feed, load_signed_base: impl FnOnce() -> Result<Feed>) -> Result<Feed> {
    if !latest.install.is_empty() {
        return Ok(latest);
    }
    let route = latest.offer(BASE_VERSION, Layout::Registered)?;
    ensure!(
        route.is_some_and(|patch| patch.program_sha256 == BASE_REGISTERED_SHA),
        "当前更新不支持从基础安装版直达；请查看当前发布说明。"
    );
    let base = load_signed_base()?;
    ensure!(
        base.version == BASE_VERSION && !base.install.is_empty(),
        "基础安装清单的版本或文件不正确"
    );
    Ok(base)
}

pub fn copy_verified(
    mut source: impl Read,
    mut destination: impl Write,
    asset: &Asset,
    mut progress: impl FnMut(u64),
) -> Result<()> {
    let mut buffer = [0u8; 64 * 1024];
    let mut digest = Sha256::new();
    let mut size = 0u64;
    loop {
        let count = source.read(&mut buffer)?;
        if count == 0 {
            break;
        }
        size += count as u64;
        if size > asset.bytes {
            bail!("下载文件超出清单中的大小");
        }
        destination.write_all(&buffer[..count])?;
        digest.update(&buffer[..count]);
        progress(size);
    }
    ensure!(
        size == asset.bytes && hex::encode(digest.finalize()) == asset.sha256,
        "下载文件校验未通过"
    );
    destination.flush()?;
    Ok(())
}
