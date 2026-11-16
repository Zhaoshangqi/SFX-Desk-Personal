#![cfg(windows)]

use std::{
    io::{BufRead, BufReader, Write},
    os::windows::{io::AsRawHandle, process::CommandExt},
    process::{Command, Stdio},
    sync::mpsc,
    time::Duration,
};

use sfx_desk_personal_core::worker_tree::WorkerTree;
use windows::Win32::{
    Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0},
    System::Threading::{
        OpenProcess, PROCESS_SYNCHRONIZE, PROCESS_TERMINATE, TerminateProcess, WaitForSingleObject,
    },
};

#[test]
fn dropping_worker_tree_terminates_child_and_descendant() {
    verify_tree_exit(true);
}

#[test]
fn crashed_worker_cannot_leave_a_descendant_running() {
    verify_tree_exit(false);
}

fn verify_tree_exit(drop_owner: bool) {
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args(["--ignored", "--exact", "tree_fixture", "--nocapture"])
        .env("SFX_WORKER_TREE_FIXTURE", "1")
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut tree = Some(WorkerTree::attach(&child).unwrap());
    let (sender, receiver) = mpsc::channel();
    let stdout = child.stdout.take().unwrap();
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Some(value) = line.strip_prefix("DESCENDANT:") {
                let _ = sender.send(value.parse::<u32>().unwrap());
                break;
            }
        }
    });
    writeln!(child.stdin.as_mut().unwrap(), "start").unwrap();
    let descendant_id = receiver.recv_timeout(Duration::from_secs(15)).unwrap();
    let descendant = unsafe {
        OpenProcess(
            PROCESS_SYNCHRONIZE | PROCESS_TERMINATE,
            false,
            descendant_id,
        )
        .unwrap()
    };
    if drop_owner {
        drop(tree.take());
    } else {
        child.kill().unwrap();
    }
    let descendant_exited = unsafe { WaitForSingleObject(descendant, 3000) == WAIT_OBJECT_0 };
    let parent_exited =
        unsafe { WaitForSingleObject(HANDLE(child.as_raw_handle()), 100) == WAIT_OBJECT_0 };
    unsafe {
        if !descendant_exited {
            let _ = TerminateProcess(descendant, 1);
            let _ = WaitForSingleObject(descendant, 3000);
        }
        let _ = CloseHandle(descendant);
    }
    let _ = child.kill();
    let _ = child.wait();
    assert!(descendant_exited, "descendant survived owner termination");
    assert!(parent_exited, "worker survived owner termination");
}

#[test]
#[ignore]
fn tree_fixture() {
    if std::env::var("SFX_WORKER_TREE_FIXTURE").as_deref() != Ok("1") {
        return;
    }
    let mut input = String::new();
    if std::io::stdin().read_line(&mut input).unwrap() == 0 {
        return;
    }
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args(["--ignored", "--exact", "leaf_fixture"])
        .creation_flags(0x08000000)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    println!("DESCENDANT:{}", child.id());
    std::io::stdout().flush().unwrap();
    std::thread::sleep(Duration::from_secs(60));
    let _ = child.kill();
    let _ = child.wait();
}

#[test]
#[ignore]
fn leaf_fixture() {
    if std::env::var("SFX_WORKER_TREE_FIXTURE").as_deref() == Ok("1") {
        std::thread::sleep(Duration::from_secs(60));
    }
}
