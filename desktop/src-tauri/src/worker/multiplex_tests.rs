use super::*;
use std::sync::mpsc;

const PROCESS_FIXTURE: &str = r#"
import json, os, pathlib, sys, threading, time
root = pathlib.Path(sys.argv[1])
output_lock = threading.Lock()
def respond(request, result):
    with output_lock:
        print(json.dumps({'version': 1, 'id': request['id'], 'result': result}), flush=True)
def media(request):
    (root / 'entered').touch()
    deadline = time.monotonic() + 5
    while not (root / 'release').exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    respond(request, 'media')
    (root / 'media-replied').touch()
for line in sys.stdin:
    request = json.loads(line)
    if request['method'] != 'worker_capabilities':
        (root / 'business-request').touch()
    if request['method'] == 'worker_capabilities':
        (root / 'handshake-entered').touch()
        deadline = time.monotonic() + 5
        while (root / 'hold-handshake').exists() and time.monotonic() < deadline:
            time.sleep(0.005)
        capabilities = root / 'capabilities.json'
        result = json.loads(capabilities.read_text()) if capabilities.exists() else {'multiplexVersion': 2, 'schedulingVersion': 1, 'schedulingOwnerVersion': 1, 'maxInFlight': 64, 'maxControlInFlight': 8, 'lanes': ['query', 'media', 'maintenance', 'status', 'control', 'thumbnail', 'audition']}
        respond(request, result)
    elif (root / 'close-response-pipe').exists():
        if os.name == 'nt':
            import ctypes
            kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel32.GetStdHandle.restype = ctypes.c_void_p
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle(kernel32.GetStdHandle(-11))
        try:
            os.close(1)
        except OSError:
            pass
        time.sleep(30)
    elif (root / 'malformed-response').exists():
        print('fixture diagnostic accidentally sent to stdout', flush=True)
    elif request['method'] == 'preview':
        threading.Thread(target=media, args=(request,)).start()
    else:
        respond(request, 'query')
"#;

fn fixture_command(directory: &Path) -> Command {
    let project = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    fixture_command_executable(directory, &project.join(".venv/Scripts/python.exe"))
}

fn fixture_command_executable(directory: &Path, executable: &Path) -> Command {
    let mut command = Command::new(executable);
    command
        .args(["-B", "-u", "-c", PROCESS_FIXTURE])
        .arg(directory)
        .env("TEMP", directory)
        .env("TMP", directory)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    command
}

fn test_directory() -> tempfile::TempDir {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../.cache/temp");
    std::fs::create_dir_all(&root).unwrap();
    tempfile::tempdir_in(root).unwrap()
}

#[test]
fn malformed_child_response_records_reason_before_termination() {
    let directory = test_directory();
    let path = directory.path().join("lifecycle.jsonl");
    let log = Arc::new(lifecycle::LifecycleLog::open(&path, "fixture-session").unwrap());
    let worker = Worker::spawn_logged(fixture_command(directory.path()), Some(log)).unwrap();
    std::fs::write(directory.path().join("malformed-response"), "").unwrap();
    let (id, frame) = make_request("search", json!({})).unwrap();
    assert!(
        worker
            .connection
            .request(&id, &frame, Duration::from_secs(5))
            .is_err()
    );
    drop(worker);
    let records: Vec<Value> = std::fs::read_to_string(path)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    let failure = records
        .iter()
        .position(|record| record["event"] == "connection_failed")
        .unwrap();
    let termination = records
        .iter()
        .position(|record| record["event"] == "terminated")
        .unwrap();
    assert!(failure < termination);
    assert!(
        records[failure]["details"]["reason"]
            .as_str()
            .unwrap()
            .contains("expected")
    );
    assert!(
        records[failure]["details"]["reason"]
            .as_str()
            .unwrap()
            .contains("fixture diagnostic")
    );
    assert_eq!(records[failure]["session"], "fixture-session");
    assert!(records[failure]["workerPid"].as_u64().unwrap() > 0);
    assert!(
        records[termination]["details"]
            .get("statusBefore")
            .is_some()
    );
}

fn host_with_worker(worker: Worker) -> WorkerHost {
    WorkerHost(Arc::new(SharedHost {
        state: Mutex::new(HostState {
            worker: Some(worker),
            ..HostState::default()
        }),
        changed: Condvar::new(),
    }))
}

fn await_file(path: &Path) {
    let deadline = Instant::now() + Duration::from_secs(30);
    while !path.exists() {
        assert!(Instant::now() < deadline, "fixture did not reach barrier");
        std::thread::sleep(Duration::from_millis(5));
    }
}

#[test]
fn prestart_reuses_the_connected_worker_without_business_requests() {
    let directory = test_directory();
    let host = host_with_worker(Worker::spawn(fixture_command(directory.path())).unwrap());
    let layout =
        crate::portable::resolve_layout(&directory.path().join("fixture.exe"), None).unwrap();
    let connection = host.connection(&layout).unwrap();
    host.prestart(&layout).unwrap();
    host.prestart(&layout).unwrap();
    assert!(Arc::ptr_eq(&connection, &host.connection(&layout).unwrap()));
    assert!(!directory.path().join("business-request").exists());
    assert!(host.0.state.lock().starts.is_empty());
    assert_eq!(
        host.request(&layout, "search", json!({})).unwrap(),
        json!("query")
    );
}

#[cfg(windows)]
#[test]
fn unexpected_eof_captures_dump_before_terminating_worker() {
    let directory = test_directory();
    let log_path = directory.path().join("worker-lifecycle.jsonl");
    let log = Arc::new(lifecycle::LifecycleLog::open(&log_path, "dump-fixture").unwrap());
    let project = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let executable = Command::new(project.join(".venv/Scripts/python.exe"))
        .args(["-c", "import sys; print(sys._base_executable)"])
        .output()
        .unwrap();
    assert!(executable.status.success());
    let executable = String::from_utf8(executable.stdout).unwrap();
    let worker = Worker::spawn_logged(
        fixture_command_executable(directory.path(), Path::new(executable.trim())),
        Some(log),
    )
    .unwrap();
    std::fs::write(directory.path().join("close-response-pipe"), b"test").unwrap();
    let (identifier, request) = make_request("health", json!({})).unwrap();
    let result = worker
        .connection
        .request(&identifier, &request, Duration::from_secs(10));
    let error = result.unwrap_err();
    assert!(error.contains("EOF"), "{error}");
    let deadline = Instant::now() + Duration::from_secs(15);
    let contents = loop {
        let contents = std::fs::read_to_string(&log_path).unwrap();
        if contents.contains("\"event\":\"terminated\"") {
            break contents;
        }
        assert!(
            Instant::now() < deadline,
            "dump/termination did not finish: {contents}"
        );
        std::thread::sleep(Duration::from_millis(5));
    };
    let events: Vec<Value> = contents
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    let dump_position = events
        .iter()
        .position(|event| event["event"] == "dump_capture_finished")
        .unwrap();
    let termination_position = events
        .iter()
        .position(|event| event["event"] == "terminated")
        .unwrap();
    assert!(dump_position < termination_position);
    assert_eq!(
        events[dump_position]["details"]["state"], "captured",
        "{contents}"
    );
    let bytes = std::fs::read(events[dump_position]["details"]["path"].as_str().unwrap()).unwrap();
    assert_eq!(&bytes[..4], b"MDMP");
}

#[test]
fn hidden_process_query_finishes_while_media_is_blocked() {
    let directory = test_directory();
    let host = host_with_worker(Worker::spawn(fixture_command(directory.path())).unwrap());
    let layout =
        crate::portable::resolve_layout(&directory.path().join("fixture.exe"), None).unwrap();
    std::thread::scope(|scope| {
        let media = scope.spawn(|| host.request(&layout, "preview", json!({})));
        await_file(&directory.path().join("entered"));
        assert!(
            host.0.state.try_lock().is_some(),
            "response wait held lifecycle lock"
        );
        let (sender, receiver) = mpsc::sync_channel(1);
        let host = &host;
        let layout = &layout;
        let query = scope.spawn(move || {
            sender
                .send(host.request(&layout, "search", json!({})))
                .unwrap();
        });
        let result = receiver.recv_timeout(Duration::from_secs(1));
        std::fs::write(directory.path().join("release"), b"release").unwrap();
        query.join().unwrap();
        assert_eq!(media.join().unwrap().unwrap(), json!("media"));
        assert_eq!(
            result.expect("query blocked behind media").unwrap(),
            json!("query")
        );
    });
}

#[test]
fn hidden_process_spawn_does_not_publish_before_handshake() {
    let directory = test_directory();
    let marker = directory.path().join("hold-handshake");
    std::fs::write(&marker, b"hold").unwrap();
    let (sender, receiver) = mpsc::sync_channel(1);
    std::thread::scope(|scope| {
        let command = fixture_command(directory.path());
        let starter = scope.spawn(move || sender.send(Worker::spawn(command)).unwrap());
        await_file(&directory.path().join("handshake-entered"));
        let unpublished = receiver.try_recv();
        std::fs::remove_file(marker).unwrap();
        assert!(matches!(unpublished, Err(mpsc::TryRecvError::Empty)));
        let worker = receiver
            .recv_timeout(Duration::from_secs(3))
            .unwrap()
            .unwrap();
        worker.connection.router.check_alive().unwrap();
        starter.join().unwrap();
    });
}

#[test]
fn hidden_process_old_capabilities_never_return_a_worker() {
    let directory = test_directory();
    std::fs::write(directory.path().join("capabilities.json"), b"{}").unwrap();
    let error = Worker::spawn(fixture_command(directory.path())).unwrap_err();
    assert!(error.contains("compatibility"));
}

#[test]
fn handshake_accepts_current_python_worker_hello_without_profile_or_business_work() {
    let directory = test_directory();
    let project = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let mut command = Command::new(project.join(".venv/Scripts/python.exe"));
    command
        .args([
            "-B",
            "-u",
            "-c",
            r#"
import sys
from types import SimpleNamespace
from sfx_model_kit.desktop_worker import serve
def forbid_dispatch(method, params):
    raise AssertionError("Handshake must not dispatch business work")
serve(sys.stdin.buffer, sys.stdout, SimpleNamespace(dispatch=forbid_dispatch))
"#,
        ])
        .current_dir(directory.path())
        .env("PYTHONPATH", project.join("src"))
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("TEMP", directory.path())
        .env("TMP", directory.path())
        .stderr(Stdio::inherit());
    let worker = Worker::spawn(command).unwrap();
    let (id, request) = make_request("worker_capabilities", json!({})).unwrap();
    let response = worker
        .connection
        .request(&id, &request, Duration::from_secs(5))
        .unwrap();
    assert_eq!(
        response["result"],
        json!({
            "multiplexVersion": 2,
            "schedulingVersion": 1,
            "schedulingOwnerVersion": 1,
            "maxInFlight": 64,
            "maxControlInFlight": 8,
            "lanes": ["query", "media", "maintenance", "status", "control", "thumbnail", "audition"]
        })
    );
    drop(worker);
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 0);
}

#[test]
fn handshake_rejects_six_lane_worker_with_other_capabilities_current() {
    let directory = test_directory();
    let capabilities = json!({
        "multiplexVersion": 2,
        "schedulingVersion": 1,
        "schedulingOwnerVersion": 1,
        "maxInFlight": 64,
        "maxControlInFlight": 8,
        "lanes": ["query", "media", "maintenance", "status", "control", "thumbnail"]
    });
    std::fs::write(
        directory.path().join("capabilities.json"),
        capabilities.to_string(),
    )
    .unwrap();
    let error = Worker::spawn(fixture_command(directory.path())).unwrap_err();
    assert!(error.contains("compatibility"));
}

#[test]
fn hidden_process_timeout_leaves_same_child_alive_for_late_response_and_query() {
    let directory = test_directory();
    let worker = Worker::spawn(fixture_command(directory.path())).unwrap();
    let process_id = worker.process.lock().child.id();
    let (id, request) = make_request("preview", json!({})).unwrap();
    assert!(
        worker
            .connection
            .request(&id, &request, Duration::ZERO)
            .unwrap_err()
            .contains("timed out")
    );
    await_file(&directory.path().join("entered"));
    let (id, request) = make_request("search", json!({})).unwrap();
    let result = worker
        .connection
        .request(&id, &request, Duration::from_secs(3))
        .unwrap();
    assert_eq!(result["result"], "query");
    assert_eq!(worker.process.lock().child.id(), process_id);
    assert!(worker.process.lock().child.try_wait().unwrap().is_none());
    std::fs::write(directory.path().join("release"), b"release").unwrap();
    await_file(&directory.path().join("media-replied"));
    let (id, request) = make_request("search", json!({})).unwrap();
    assert_eq!(
        worker
            .connection
            .request(&id, &request, Duration::from_secs(3))
            .unwrap()["result"],
        "query"
    );
    worker.connection.router.check_alive().unwrap();
}

#[test]
fn dropping_worker_fails_waiters_and_reaps_only_its_owned_child() {
    let directory = test_directory();
    let worker = Worker::spawn(fixture_command(directory.path())).unwrap();
    let connection = worker.connection.clone();
    let process = worker.process.clone();
    std::thread::scope(|scope| {
        let waiter = scope.spawn(|| {
            let (id, request) = make_request("preview", json!({})).unwrap();
            connection.request(&id, &request, Duration::from_secs(5))
        });
        await_file(&directory.path().join("entered"));
        drop(worker);
        assert!(waiter.join().unwrap().is_err());
    });
    assert!(process.lock().child.try_wait().unwrap().is_some());
    assert!(connection.router.check_alive().is_err());
}

fn paired_service(directory: &tempfile::TempDir) -> (WorkerHost, PortableLayout) {
    let data = directory.path().join("data");
    let project = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let mut command = Command::new(project.join(".venv/Scripts/python.exe"));
    let log = std::fs::File::create(directory.path().join("worker-stderr.log")).unwrap();
    command
        .args(["-B", "-u"])
        .arg(project.join("tests/fixtures/worker_multiplex_service.py"))
        .arg("--data")
        .arg(&data)
        .arg("--models")
        .arg(project.join("models"))
        .env("PYTHONPATH", project.join("src"))
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("TEMP", directory.path())
        .env("TMP", directory.path())
        .stderr(Stdio::from(log));
    let worker = Worker::spawn(command).unwrap_or_else(|error| {
        let log = std::fs::read_to_string(directory.path().join("worker-stderr.log")).unwrap();
        panic!("paired worker failed: {error}\n{log}");
    });
    let host = host_with_worker(worker);
    let layout =
        crate::portable::resolve_layout(&directory.path().join("fixture.exe"), Some(&data))
            .unwrap();
    (host, layout)
}

#[test]
fn paired_python_service_search_finishes_before_blocked_preview() {
    let directory = test_directory();
    let (host, layout) = paired_service(&directory);
    std::thread::scope(|scope| {
        let preview = scope.spawn(|| host.request(&layout, "preview", json!({"file_id": 1})));
        await_file(&directory.path().join("entered"));
        let (sender, receiver) = mpsc::sync_channel(1);
        let host = &host;
        let layout = &layout;
        let search = scope.spawn(move || {
            sender
                .send(host.request(layout, "search", json!({})))
                .unwrap()
        });
        let result = receiver.recv_timeout(Duration::from_secs(10));
        assert!(!directory.path().join("release").exists());
        std::fs::write(directory.path().join("release"), b"release").unwrap();
        search.join().unwrap();
        assert_eq!(
            preview.join().unwrap().unwrap(),
            json!({"fileId":1,"released":true})
        );
        assert_eq!(
            result.expect("real search blocked behind preview").unwrap()["total"],
            0
        );
    });
}

#[test]
fn paired_python_cancellation_reports_running_cancelled_and_committed_truthfully() {
    let directory = test_directory();
    let (host, layout) = paired_service(&directory);
    let preview = host.reserve_worker_request(RequestScope::Preview).unwrap();
    std::thread::scope(|scope| {
        let request = scope.spawn(|| {
            host.request_scheduled(
                &layout,
                "preview",
                json!({"file_id":1}),
                Some(preview.clone()),
            )
        });
        await_file(&directory.path().join("entered"));
        let receipt = host.cancel_worker_request(preview.clone());
        std::fs::write(directory.path().join("release"), b"release").unwrap();
        assert_eq!(
            receipt.unwrap(),
            CancellationReceipt {
                scope: preview.scope,
                generation: preview.generation,
                status: CancellationStatus::Requested,
                owner: None,
            }
        );
        assert_eq!(
            request.join().unwrap().unwrap_err().code,
            "request_cancelled"
        );
    });
    assert_eq!(
        host.cancel_worker_request(preview.clone()).unwrap().status,
        CancellationStatus::Cancelled
    );
    let search = host.reserve_worker_request(RequestScope::Search).unwrap();
    assert_eq!(
        host.request_scheduled(&layout, "search", json!({}), Some(search.clone()))
            .unwrap()["total"],
        0
    );
    assert_eq!(
        host.cancel_worker_request(search.clone()).unwrap().status,
        CancellationStatus::Committed
    );
    assert_eq!(
        host.request_scheduled(
            &layout,
            "preview",
            json!({"file_id":1}),
            Some(preview.clone())
        )
        .unwrap_err()
        .code,
        "request_cancelled"
    );
    assert_eq!(
        host.request(&layout, "search", json!({})).unwrap()["total"],
        0
    );
}

#[test]
fn paired_python_cancel_before_wire_admission_cannot_revive_on_same_worker() {
    let directory = test_directory();
    let (host, layout) = paired_service(&directory);
    let scheduling = host.reserve_worker_request(RequestScope::Search).unwrap();
    assert_eq!(
        host.cancel_worker_request(scheduling.clone())
            .unwrap()
            .status,
        CancellationStatus::NotFound
    );
    let connection = host.connection(&layout).unwrap();
    let (id, request) =
        make_scheduled_request("search", json!({}), Some(scheduling.clone())).unwrap();
    let response = connection
        .request(&id, &request, Duration::from_secs(5))
        .unwrap();
    assert_eq!(response["error"]["code"], "RequestCancelled");
    let next = host.reserve_worker_request(RequestScope::Search).unwrap();
    assert_eq!(
        host.request_scheduled(&layout, "search", json!({}), Some(next.clone()))
            .unwrap()["total"],
        0
    );
}

#[test]
fn paired_python_owned_search_and_batch_admission_and_receipts_are_isolated() {
    let directory = test_directory();
    let (host, layout) = paired_service(&directory);
    let capabilities = host
        .request(&layout, "worker_capabilities", json!({}))
        .unwrap();
    assert_eq!(capabilities["schedulingVersion"], 1);
    assert_eq!(capabilities["schedulingOwnerVersion"], 1);
    for request_scope in [RequestScope::Search, RequestScope::Batch] {
        let first = host.reserve_owned(request_scope, Some("A".into())).unwrap();
        let second = host.reserve_owned(request_scope, Some("B".into())).unwrap();
        assert_eq!(first.generation, second.generation);
        assert_eq!(
            host.request_scheduled(&layout, "search", json!({}), Some(second.clone()))
                .unwrap()["total"],
            0
        );
        let receipt = host.cancel_worker_request(second.clone()).unwrap();
        assert_eq!(receipt.owner, second.owner);
        assert_eq!(receipt.scope, second.scope);
        assert_eq!(receipt.generation, second.generation);
        assert_eq!(receipt.status, CancellationStatus::Committed);
        assert_eq!(
            host.request_scheduled(&layout, "search", json!({}), Some(first.clone()))
                .unwrap()["total"],
            0
        );
        let next = host.reserve_owned(request_scope, Some("A".into())).unwrap();
        let receipt = host
            .request(&layout, "cancel_request", json!(next))
            .unwrap();
        assert_eq!(receipt["owner"], "A");
        assert_eq!(receipt["status"], "not_found");
        let connection = host.connection(&layout).unwrap();
        let (request_id, payload) =
            make_scheduled_request("search", json!({}), Some(next)).unwrap();
        let response = connection
            .request(&request_id, &payload, Duration::from_secs(5))
            .unwrap();
        assert_eq!(response["error"]["code"], "RequestCancelled");
        let next_other = host.reserve_owned(request_scope, Some("B".into())).unwrap();
        assert_eq!(
            host.request_scheduled(&layout, "search", json!({}), Some(next_other))
                .unwrap()["total"],
            0
        );
    }
}

#[test]
fn hidden_process_failed_cancel_forwarding_keeps_watermark_after_worker_replacement() {
    let directory = test_directory();
    let host = host_with_worker(Worker::spawn(fixture_command(directory.path())).unwrap());
    let layout =
        crate::portable::resolve_layout(&directory.path().join("fixture.exe"), None).unwrap();
    let scheduling = host.reserve_worker_request(RequestScope::Search).unwrap();
    assert!(host.cancel_worker_request(scheduling.clone()).is_err());
    let stale = host.0.state.lock().worker.take();
    drop(stale);
    host.0.state.lock().worker = Some(Worker::spawn(fixture_command(directory.path())).unwrap());
    assert_eq!(
        host.request_scheduled(&layout, "search", json!({}), Some(scheduling.clone()))
            .unwrap_err()
            .code,
        "request_cancelled"
    );
    let next = host.reserve_worker_request(RequestScope::Search).unwrap();
    assert!(next.generation > scheduling.generation);
    assert_eq!(
        host.request_scheduled(&layout, "search", json!({}), Some(next.clone()))
            .unwrap(),
        json!("query")
    );
}

#[test]
fn hidden_process_cancel_to_closed_connection_never_restarts_worker() {
    let directory = test_directory();
    let host = host_with_worker(Worker::spawn(fixture_command(directory.path())).unwrap());
    let scheduling = host.reserve_worker_request(RequestScope::Preview).unwrap();
    let connection = host
        .0
        .state
        .lock()
        .worker
        .as_ref()
        .unwrap()
        .connection
        .clone();
    connection
        .router
        .fail("owned test connection closed".into());
    assert_eq!(
        host.cancel_worker_request(scheduling.clone())
            .unwrap()
            .status,
        CancellationStatus::NotFound
    );
    let state = host.0.state.lock();
    assert!(state.starts.is_empty() && !state.starting);
    assert_eq!(
        state.reservations.validate(&scheduling).unwrap_err().code,
        "request_cancelled"
    );
}

#[test]
fn hidden_process_dead_connection_seals_pending_tokens_before_any_restart() {
    let directory = test_directory();
    let host = host_with_worker(Worker::spawn(fixture_command(directory.path())).unwrap());
    let layout =
        crate::portable::resolve_layout(&directory.path().join("fixture.exe"), None).unwrap();
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    host.0.state.lock().reservations.admit(&newer).unwrap();
    let connection = host
        .0
        .state
        .lock()
        .worker
        .as_ref()
        .unwrap()
        .connection
        .clone();
    connection
        .router
        .fail("owned test connection closed".into());
    assert!(host.connection(&layout).is_err());
    let mut state = host.0.state.lock();
    state.reservations.finish(&newer);
    assert_eq!(
        state.reservations.validate(&older).unwrap_err().code,
        "request_cancelled"
    );
    assert_eq!(
        state.reservations.validate(&newer).unwrap_err().code,
        "request_cancelled"
    );
}

#[cfg(windows)]
#[test]
fn worker_host_keeps_desktop_owner_until_last_clone_is_dropped() {
    let directory = test_directory();
    let owner = crate::ownership::DesktopOwner::acquire(directory.path()).unwrap();
    let host = WorkerHost::new(owner);
    let clone = host.clone();
    drop(host);
    assert!(crate::ownership::DesktopOwner::acquire(directory.path()).is_err());
    drop(clone);
    assert!(crate::ownership::DesktopOwner::acquire(directory.path()).is_ok());
}
