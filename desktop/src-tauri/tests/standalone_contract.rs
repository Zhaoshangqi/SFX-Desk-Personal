use sfx_desk_personal_core::{ProductMode, product_info, product_mode};

#[test]
fn import_capability_matches_distribution_build() {
    assert_eq!(product_info().supports_soundseeker_import, !cfg!(feature = "portable-distribution"));
}

#[test]
fn product_mode_is_standalone() {
    assert_eq!(product_mode(), ProductMode::Standalone);
}

#[test]
fn product_info_exposes_no_external_host_dependency() {
    let info = product_info();

    assert_eq!(info.name, "SFX Desk Personal");
    assert_eq!(info.mode, "standalone");
    assert!(!info.requires_external_host);
}
