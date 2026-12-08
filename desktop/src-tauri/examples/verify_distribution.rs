#[cfg(windows)]
fn main() -> anyhow::Result<()> {
    use anyhow::{Context, ensure};
    use sfx_desk_personal_core::distribution::{parse, windows::verify_signature};
    let mut args = std::env::args_os().skip(1);
    let key = args.next().context("public blob file path required")?;
    let catalog = args.next().context("catalog file path required")?;
    ensure!(args.next().is_none(), "unexpected arguments");
    let key = hex::decode(std::fs::read_to_string(key)?.trim())?;
    let data = std::fs::read(catalog)?;
    let verified = parse(&data, |body, signature| {
        verify_signature(&key, body, signature)
    })?;
    println!("{}", verified.version);
    Ok(())
}

#[cfg(not(windows))]
fn main() {}
