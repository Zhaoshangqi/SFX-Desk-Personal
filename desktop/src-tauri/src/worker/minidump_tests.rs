use super::*;
use std::io::Write;

const EOF: &str = "AI worker response stream closed (EOF)";

fn write_sample(mut file: &fs::File) -> Result<(), String> {
    file.write_all(b"MDMP sample")
        .map_err(|error| error.to_string())
}

fn names(directory: &Path) -> Vec<String> {
    let mut names: Vec<_> = fs::read_dir(directory)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

#[test]
fn empty_legacy_dumps_do_not_exhaust_quota_or_get_deleted() {
    let directory = tempfile::tempdir().unwrap();
    for index in 0..3 {
        fs::write(
            directory.path().join(format!("worker-empty-{index}.dmp")),
            [],
        )
        .unwrap();
    }
    let result = capture_with_writer(directory.path(), EOF, 42, write_sample).unwrap();
    assert_eq!(result["state"], "captured");
    assert_eq!(names(directory.path()).len(), 4);
    for index in 0..3 {
        assert_eq!(
            fs::read(directory.path().join(format!("worker-empty-{index}.dmp"))).unwrap(),
            b""
        );
    }
}

#[test]
fn three_nonempty_dumps_stop_capture_without_deleting_evidence() {
    let directory = tempfile::tempdir().unwrap();
    for index in 0..3 {
        fs::write(
            directory
                .path()
                .join(format!("worker-evidence-{index}.dmp")),
            b"MDMP evidence",
        )
        .unwrap();
    }
    let before = names(directory.path());
    let result = capture_with_writer(directory.path(), EOF, 42, |_| {
        panic!("quota must stop writer")
    })
    .unwrap();
    assert_eq!(result["reason"], "local_dump_quota");
    assert_eq!(result["count"], 3);
    assert_eq!(names(directory.path()), before);
    for name in before {
        assert_eq!(
            fs::read(directory.path().join(name)).unwrap(),
            b"MDMP evidence"
        );
    }
}

#[test]
fn failed_writes_remove_only_their_own_empty_or_partial_file() {
    let directory = tempfile::tempdir().unwrap();
    fs::write(
        directory.path().join("worker-existing.dmp"),
        b"MDMP evidence",
    )
    .unwrap();
    fs::write(
        directory.path().join("worker-old.tmp"),
        b"old partial evidence",
    )
    .unwrap();
    let before = names(directory.path());
    for size in [0, 1024 * 1024] {
        let result = capture_with_writer(directory.path(), EOF, 42, |mut file| {
            file.write_all(&vec![1; size]).unwrap();
            Err("injected dump failure".into())
        });
        assert!(result.unwrap_err().contains("injected dump failure"));
        assert_eq!(names(directory.path()), before);
    }
    assert_eq!(
        fs::read(directory.path().join("worker-existing.dmp")).unwrap(),
        b"MDMP evidence"
    );
    assert_eq!(
        fs::read(directory.path().join("worker-old.tmp")).unwrap(),
        b"old partial evidence"
    );
}

#[test]
fn empty_success_is_not_published_as_a_dump() {
    let directory = tempfile::tempdir().unwrap();
    assert!(capture_with_writer(directory.path(), EOF, 42, |_| Ok(())).is_err());
    assert!(names(directory.path()).is_empty());
}

#[test]
fn dump_is_visible_only_after_writer_succeeds() {
    let directory = tempfile::tempdir().unwrap();
    let result = capture_with_writer(directory.path(), EOF, 42, |file| {
        let pending = names(directory.path());
        assert_eq!(pending.len(), 1);
        assert!(pending[0].ends_with(".tmp"));
        write_sample(file)
    })
    .unwrap();
    let path = Path::new(result["path"].as_str().unwrap());
    assert_eq!(path.extension().unwrap(), "dmp");
    assert_eq!(fs::read(path).unwrap(), b"MDMP sample");
    assert_eq!(result["bytes"], 11);
    assert_eq!(names(directory.path()).len(), 1);
}

#[test]
fn stale_large_temporary_dump_blocks_growth_without_deleting_evidence() {
    let directory = tempfile::tempdir().unwrap();
    let stale = directory.path().join("worker-stale.tmp");
    fs::File::create(&stale)
        .unwrap()
        .set_len(MAX_EXISTING_BYTES)
        .unwrap();
    let result = capture_with_writer(directory.path(), EOF, 42, |_| {
        panic!("byte quota must stop writer")
    })
    .unwrap();
    assert_eq!(result["reason"], "local_dump_quota");
    assert_eq!(result["count"], 0);
    assert_eq!(result["bytes"], MAX_EXISTING_BYTES);
    assert_eq!(fs::metadata(stale).unwrap().len(), MAX_EXISTING_BYTES);
}

#[test]
fn third_successful_dump_fills_quota_and_leaves_no_temporary_files() {
    let directory = tempfile::tempdir().unwrap();
    for _ in 0..MAX_DUMPS {
        let result = capture_with_writer(directory.path(), EOF, 42, write_sample).unwrap();
        assert_eq!(result["state"], "captured");
    }
    let result = capture_with_writer(directory.path(), EOF, 42, |_| {
        panic!("quota must stop writer")
    })
    .unwrap();
    assert_eq!(result["reason"], "local_dump_quota");
    assert_eq!(names(directory.path()).len(), MAX_DUMPS);
    assert!(
        names(directory.path())
            .iter()
            .all(|name| name.ends_with(".dmp"))
    );
}

#[test]
fn publication_failure_preserves_existing_target_and_cleans_own_temporary_file() {
    let directory = tempfile::tempdir().unwrap();
    let result = capture_with_writer(directory.path(), EOF, 42, |file| {
        let temporary = directory.path().join(&names(directory.path())[0]);
        fs::write(temporary.with_extension("dmp"), b"existing evidence").unwrap();
        write_sample(file)
    });
    assert!(result.is_err());
    let remaining = names(directory.path());
    assert_eq!(remaining.len(), 1);
    assert!(remaining[0].ends_with(".dmp"));
    assert_eq!(
        fs::read(directory.path().join(&remaining[0])).unwrap(),
        b"existing evidence"
    );
}
