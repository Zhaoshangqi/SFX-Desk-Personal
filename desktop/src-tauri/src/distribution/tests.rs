use super::*;
use std::io::Cursor;

fn asset(name: &str, bytes: &[u8]) -> Asset {
    Asset {
        name: name.into(),
        bytes: bytes.len() as u64,
        sha256: hex::encode(Sha256::digest(bytes)),
    }
}

fn feed() -> Feed {
    Feed {
        schema: 1,
        version: "0.1.42".into(),
        notes: "Release notes".into(),
        update: vec![Update {
            from: "0.1.41".into(),
            layout: Layout::Registered,
            program_sha256: "a".repeat(64),
            asset: asset(
                "SFX-Desk-Personal-0.1.41-to-0.1.42-Update-win-x64.exe",
                b"test",
            ),
        }],
        install: vec![
            asset("SFX-Desk-Personal-0.1.42-win-x64-Setup.exe", b"setup"),
            asset("SFX-Desk-Personal-0.1.42-win-x64-Setup-1.bin", b"part"),
        ],
    }
}

#[test]
fn signed_body_is_checked_before_the_manifest_is_used() {
    let body = serde_json::to_string(&feed()).unwrap();
    let bytes = serde_json::to_vec(&serde_json::json!({"body": body, "signature": "ab"})).unwrap();
    assert!(parse(&bytes, |_body, _signature| anyhow::bail!("wrong key")).is_err());
    let result = parse(&bytes, |signed, signature| {
        assert_eq!(signed, body.as_bytes());
        assert_eq!(signature, [0xab]);
        Ok(())
    })
    .unwrap();
    assert_eq!(result.version, "0.1.42");
}

#[test]
fn patch_only_installs_a_pinned_updatable_base_not_a_latest_named_asset() {
    let mut latest = feed();
    latest.version = "0.1.48".into();
    latest.install.clear();
    let route = &mut latest.update[0];
    route.from = BASE_VERSION.into();
    route.program_sha256 = BASE_REGISTERED_SHA.into();
    route.asset.name = "SFX-Desk-Personal-0.1.47-to-0.1.48-Update-win-x64.exe".into();
    latest.validate().unwrap();
    let pinned = || parse(include_bytes!("../bin/base-0.1.47.signed.json"), |_, _| Ok(()));
    let base = first_install_feed(latest.clone(), pinned).unwrap();
    assert_eq!(base.install.len(), 3);
    assert!(base.url_for(&base.install[1]).contains("/v0.1.47/"));
    assert!(first_install_feed(latest.clone(), || Ok(feed())).is_err());
    latest.update[0].program_sha256 = "0".repeat(64);
    assert!(first_install_feed(latest.clone(), || panic!("must reject route first")).is_err());
    latest.update[0].program_sha256 = BASE_REGISTERED_SHA.into();
    latest.update[0].layout = Layout::Bound;
    assert!(first_install_feed(latest, || panic!("bound is not a clean install")).is_err());
    assert_eq!(first_install_feed(feed(), || panic!("unneeded base")).unwrap().version, "0.1.42");
}

#[test]
fn only_an_exact_layout_and_version_can_select_a_newer_patch() {
    let catalog = feed();
    assert!(
        catalog
            .offer("0.1.41", Layout::Registered)
            .unwrap()
            .is_some()
    );
    assert!(catalog.offer("0.1.41", Layout::Bound).unwrap().is_none());
    assert!(
        catalog
            .offer("0.1.40", Layout::Registered)
            .unwrap()
            .is_none()
    );
    assert!(
        catalog
            .offer("0.1.42", Layout::Registered)
            .unwrap()
            .is_none()
    );
    assert!(
        catalog
            .offer("0.1.43", Layout::Registered)
            .unwrap()
            .is_none()
    );
}

#[test]
fn invalid_paths_and_missing_installer_parts_fail_closed() {
    let mut catalog = feed();
    catalog.update[0].asset.name = "../wrong.exe".into();
    assert!(catalog.validate().is_err());
    catalog = feed();
    catalog.install[1].name = "SFX-Desk-Personal-0.1.42-win-x64-Setup-2.bin".into();
    assert!(catalog.validate().is_err());
    catalog = feed();
    let duplicate = catalog.update[0].clone();
    catalog.update.push(duplicate);
    assert!(catalog.validate().is_err());
}

#[test]
fn bounded_copy_rejects_short_long_and_tampered_artifacts() {
    let artifact = asset("test.exe", b"model");
    for input in [b"m".as_slice(), b"modelx", b"modem"] {
        assert!(copy_verified(Cursor::new(input), Vec::new(), &artifact, |_| {}).is_err());
    }
    let mut output = Vec::new();
    let mut progress = Vec::new();
    copy_verified(Cursor::new(b"model"), &mut output, &artifact, |done| {
        progress.push(done)
    })
    .unwrap();
    assert_eq!(output, b"model");
    assert_eq!(progress.last(), Some(&5));
}
