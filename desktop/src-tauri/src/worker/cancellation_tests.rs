use super::*;
use std::{
    io::{self, Write},
    sync::mpsc,
};

fn empty_host() -> WorkerHost {
    WorkerHost(Arc::new(SharedHost::default()))
}

#[derive(Debug)]
struct ReplyWriter {
    bytes: Vec<u8>,
    frames: Arc<Mutex<Vec<Value>>>,
    router: Arc<Mutex<Option<Arc<transport::Router>>>>,
    result: Value,
}

impl Write for ReplyWriter {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.bytes.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        let frame: Value = serde_json::from_slice(&std::mem::take(&mut self.bytes)).unwrap();
        let mut response = self.result.clone();
        response["version"] = json!(1);
        response["id"] = frame["id"].clone();
        self.frames.lock().push(frame);
        self.router
            .lock()
            .as_ref()
            .unwrap()
            .deliver(&response.to_string())
            .unwrap();
        Ok(())
    }
}

fn replying_transport(
    result: Value,
) -> (
    Arc<transport::Transport<ReplyWriter>>,
    Arc<Mutex<Vec<Value>>>,
) {
    let frames = Arc::new(Mutex::new(Vec::new()));
    let router = Arc::new(Mutex::new(None));
    let connection = Arc::new(transport::Transport::new(
        ReplyWriter {
            bytes: Vec::new(),
            frames: frames.clone(),
            router: router.clone(),
            result,
        },
        || {},
    ));
    *router.lock() = Some(connection.router.clone());
    (connection, frames)
}

#[derive(Debug)]
struct PausedReplyWriter {
    writer: ReplyWriter,
    delivered: mpsc::SyncSender<()>,
    resume: mpsc::Receiver<()>,
}

impl Write for PausedReplyWriter {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.writer.write(bytes)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.writer.flush()?;
        self.delivered.send(()).map_err(io::Error::other)?;
        self.resume
            .recv_timeout(Duration::from_secs(10))
            .map_err(io::Error::other)
    }
}

fn paused_response_transport(
    result: Value,
) -> (
    Arc<transport::Transport<PausedReplyWriter>>,
    mpsc::Receiver<()>,
    mpsc::SyncSender<()>,
) {
    let router = Arc::new(Mutex::new(None));
    let (delivered, delivery) = mpsc::sync_channel(1);
    let (resume, resumed) = mpsc::sync_channel(1);
    let connection = Arc::new(transport::Transport::new(
        PausedReplyWriter {
            writer: ReplyWriter {
                bytes: Vec::new(),
                frames: Arc::new(Mutex::new(Vec::new())),
                router: router.clone(),
                result,
            },
            delivered,
            resume: resumed,
        },
        || {},
    ));
    *router.lock() = Some(connection.router.clone());
    (connection, delivery, resume)
}

#[test]
fn delivered_busy_before_retirement_does_not_seal_older_token_while_caller_is_paused() {
    let host = empty_host();
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    let (connection, delivered, resume) =
        paused_response_transport(json!({"error":{"code":"WorkerBusy","message":"queue full"}}));
    let before_cleanup = std::thread::scope(|scope| {
        let connection = &connection;
        let host = &host;
        let caller = scope.spawn(move || {
            host.request_using("search", json!({}), Some(newer.clone()), || {
                Ok(connection.clone())
            })
        });
        delivered.recv_timeout(Duration::from_secs(3)).unwrap();
        connection
            .router
            .fail("owned EOF after Busy delivery".into());
        let validation = {
            let mut state = host.0.state.lock();
            state.reservations.seal_pending();
            state.reservations.validate(&older)
        };
        resume.send(()).unwrap();
        assert_eq!(caller.join().unwrap().unwrap_err().message, "queue full");
        validation
    });
    assert!(
        before_cleanup.is_ok(),
        "delivered WorkerBusy was sealed as unknown: {before_cleanup:?}"
    );
    let (replacement, _) = replying_transport(json!({"result":"older remains valid"}));
    assert_eq!(
        host.request_using("search", json!({}), Some(older.clone()), || Ok(replacement))
            .unwrap(),
        json!("older remains valid")
    );
}

#[test]
fn host_pending_capacity_survives_fresh_routers_and_retirement_with_paused_callers() {
    let host = empty_host();
    let (overflow, retry, frames) = std::thread::scope(|scope| {
        let mut callers = Vec::new();
        for ordinal in 0..64 {
            let request_scope = [
                RequestScope::Search,
                RequestScope::Batch,
                RequestScope::Preview,
                RequestScope::ReferencePreview,
                RequestScope::Thumbnail,
            ][ordinal % 5];
            let method = match request_scope {
                RequestScope::Preview => "preview",
                RequestScope::ReferencePreview => "preview_external_reference",
                RequestScope::Thumbnail => "waveform_thumbnail",
                _ => "search",
            };
            let token = host.reserve_worker_request(request_scope).unwrap();
            let (connection, delivered, resume) = paused_response_transport(
                json!({"error":{"code":"WorkerBusy","message":"queue full"}}),
            );
            let retiring = connection.clone();
            let host = &host;
            callers.push((
                scope.spawn(move || {
                    host.request_using(method, json!({}), Some(token.clone()), || Ok(connection))
                }),
                resume,
            ));
            delivered.recv_timeout(Duration::from_secs(3)).unwrap();
            retiring
                .router
                .fail("retired after response delivery".into());
            host.0.state.lock().reservations.seal_pending();
        }
        let token = host.reserve_worker_request(RequestScope::Search).unwrap();
        let (fresh, frames) = replying_transport(json!({"result":"replacement"}));
        let overflow = host.request_using("search", json!({}), Some(token.clone()), || {
            Ok(fresh.clone())
        });
        let cancellation = host.reserve_worker_request(RequestScope::Preview).unwrap();
        let cancellation_receipt = host.cancel_worker_request(cancellation);
        let (first, resume) = callers.remove(0);
        resume.send(()).unwrap();
        let first_result = first.join().unwrap();
        let retry = host.request_using("search", json!({}), Some(token.clone()), || Ok(fresh));
        for (_, resume) in &callers {
            resume.send(()).unwrap();
        }
        for (caller, _) in callers {
            assert_eq!(caller.join().unwrap().unwrap_err().message, "queue full");
        }
        assert_eq!(first_result.unwrap_err().message, "queue full");
        assert_eq!(
            cancellation_receipt.unwrap().status,
            CancellationStatus::NotFound
        );
        (overflow, retry, frames)
    });
    assert!(overflow.unwrap_err().message.contains("capacity"));
    assert_eq!(retry.unwrap(), json!("replacement"));
    assert_eq!(
        frames.lock().len(),
        1,
        "host overflow dispatched on a fresh router"
    );
}

#[test]
fn scheduled_envelope_is_top_level_and_legacy_omits_scheduling() {
    let scheduling = RequestScheduling {
        scope: RequestScope::Search,
        generation: 1,
        owner: None,
    };
    let (_, request) =
        make_scheduled_request("search", json!({"query":"door"}), Some(scheduling.clone()))
            .unwrap();
    let frame: Value = serde_json::from_str(&request).unwrap();
    assert_eq!(frame["version"], 1);
    assert_eq!(
        frame["scheduling"],
        json!({"scope":"search","generation":1})
    );
    assert_eq!(frame["params"], json!({"query":"door"}));
    let (_, request) = make_scheduled_request("search", json!({}), None).unwrap();
    assert!(
        serde_json::from_str::<Value>(&request)
            .unwrap()
            .get("scheduling")
            .is_none()
    );
}

#[test]
fn owner_scheduling_fields_cannot_leak_into_business_parameters() {
    assert!(make_request("search", json!({"owner":"column-A"})).is_err());
}

#[test]
fn owned_host_requests_and_both_local_cancellation_paths_preserve_owner() {
    let host = empty_host();
    let token = host
        .reserve_owned(RequestScope::Search, Some("Column-A".into()))
        .unwrap();
    let (connection, frames) = replying_transport(json!({"result":"owned"}));
    assert_eq!(
        host.request_using("search", json!({}), Some(token.clone()), || Ok(connection))
            .unwrap(),
        json!("owned")
    );
    assert_eq!(
        frames.lock()[0]["scheduling"],
        json!({"scope":"search","generation":1,"owner":"Column-A"})
    );
    let cancelled = host
        .reserve_owned(RequestScope::Search, Some("Column-B".into()))
        .unwrap();
    let receipt = host.cancel_worker_request(cancelled.clone()).unwrap();
    assert_eq!(
        serde_json::to_value(receipt).unwrap(),
        json!({"scope":"search","generation":1,"owner":"Column-B","status":"not_found"})
    );
    let generic = host
        .reserve_owned(RequestScope::Batch, Some("Column-C".into()))
        .unwrap();
    let layout = crate::portable::resolve_layout(
        &Path::new(env!("CARGO_MANIFEST_DIR")).join("fixture.exe"),
        None,
    )
    .unwrap();
    let receipt = host
        .request(&layout, "cancel_request", json!(generic))
        .unwrap();
    assert_eq!(
        receipt,
        json!({"scope":"batch","generation":1,"owner":"Column-C","status":"not_found"})
    );
    assert!(host.0.state.lock().starts.is_empty());
    let invalid = RequestScheduling {
        owner: Some("unknown".into()),
        ..token
    };
    assert!(host.cancel_worker_request(invalid.clone()).is_err());
    let result = host.request_using::<Vec<u8>>("search", json!({}), Some(invalid), || {
        Err(PublicError::operation("unexpected startup"))
    });
    assert_ne!(result.unwrap_err().message, "unexpected startup");
}

#[test]
fn other_owner_admission_and_cancellation_during_connection_leave_first_request_valid() {
    let host = empty_host();
    let first = host
        .reserve_owned(RequestScope::Search, Some("A".into()))
        .unwrap();
    let second = host
        .reserve_owned(RequestScope::Search, Some("B".into()))
        .unwrap();
    let (connection, frames) = replying_transport(json!({"result":"first"}));
    let (entered, entering) = mpsc::sync_channel(1);
    let (release, released) = mpsc::sync_channel(1);
    std::thread::scope(|scope| {
        let host = &host;
        let request = scope.spawn(move || {
            host.request_using("search", json!({}), Some(first), || {
                entered.send(()).unwrap();
                released.recv_timeout(Duration::from_secs(3)).unwrap();
                Ok(connection)
            })
        });
        entering.recv_timeout(Duration::from_secs(3)).unwrap();
        let (other, _) = replying_transport(json!({"result":"second"}));
        let result = host.request_using("search", json!({}), Some(second.clone()), || Ok(other));
        let receipt = host.cancel_worker_request(second);
        release.send(()).unwrap();
        assert_eq!(result.unwrap(), json!("second"));
        assert_eq!(receipt.unwrap().owner.as_deref(), Some("B"));
        assert_eq!(request.join().unwrap().unwrap(), json!("first"));
    });
    assert_eq!(frames.lock()[0]["scheduling"]["owner"], "A");
}

#[test]
fn scheduled_metadata_counts_toward_the_request_byte_limit() {
    let params = json!({"query":"x".repeat(MAX_REQUEST_BYTES - 140)});
    assert!(make_request("search", params.clone()).is_ok());
    let scheduling = RequestScheduling {
        scope: RequestScope::Search,
        generation: 1,
        owner: None,
    };
    assert!(make_scheduled_request("search", params, Some(scheduling.clone())).is_err());
}

#[test]
fn reserved_control_frames_use_the_smaller_protocol_byte_limit() {
    for method in ["worker_capabilities", "cancel_request"] {
        assert!(make_request(method, json!({"padding":"x".repeat(4096)})).is_err());
    }
    assert!(make_request("search", json!({"query":"x".repeat(4096)})).is_ok());
}

#[test]
fn capacity_rejection_does_not_supersede_an_older_reservation() {
    let host = empty_host();
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    let connection = Arc::new(transport::Transport::new(Vec::new(), || {}));
    for ordinal in 0..64 {
        assert!(
            connection
                .request(&format!("full-{ordinal}"), "{}", Duration::ZERO)
                .unwrap_err()
                .contains("timed out")
        );
    }
    let result = host.request_using("search", json!({}), Some(newer.clone()), || Ok(connection));
    assert!(result.unwrap_err().message.contains("capacity"));
    host.0.state.lock().reservations.validate(&older).unwrap();
    host.0.state.lock().reservations.validate(&newer).unwrap();
}

#[test]
fn python_admission_rejection_does_not_supersede_an_older_reservation() {
    let host = empty_host();
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    let (busy, _) =
        replying_transport(json!({"error":{"code":"WorkerBusy","message":"queue full"}}));
    assert_eq!(
        host.request_using("search", json!({}), Some(newer.clone()), || Ok(busy))
            .unwrap_err()
            .message,
        "queue full"
    );
    let (connection, _) = replying_transport(json!({"result":"older still valid"}));
    assert_eq!(
        host.request_using("search", json!({}), Some(older.clone()), || Ok(connection))
            .unwrap(),
        json!("older still valid")
    );
}

#[test]
fn cancellation_while_host_is_starting_returns_without_waiting_or_spawning() {
    let host = empty_host();
    host.0.state.lock().starting = true;
    let scheduling = host.reserve_worker_request(RequestScope::Preview).unwrap();
    assert_eq!(
        host.cancel_worker_request(scheduling.clone())
            .unwrap()
            .status,
        CancellationStatus::NotFound
    );
    assert_eq!(
        host.0
            .state
            .lock()
            .reservations
            .validate(&scheduling)
            .unwrap_err()
            .code,
        "request_cancelled"
    );
    assert!(host.0.state.lock().starts.is_empty());
}

#[test]
fn reserve_and_cancel_before_start_never_start_worker_or_revive_cancelled_work() {
    let host = empty_host();
    let scheduling = host.reserve_worker_request(RequestScope::Search).unwrap();
    let receipt = host.cancel_worker_request(scheduling.clone()).unwrap();
    assert_eq!(
        serde_json::to_value(receipt).unwrap(),
        json!({"scope":"search","generation":1,"status":"not_found"})
    );
    let result =
        host.request_using::<Vec<u8>>("search", json!({}), Some(scheduling.clone()), || {
            Err(PublicError::operation("unexpected startup"))
        });
    assert_eq!(result.unwrap_err().code, "request_cancelled");
    let state = host.0.state.lock();
    assert!(!state.starting && state.starts.is_empty() && state.worker.is_none());
}

#[test]
fn generic_cancel_requests_cannot_bypass_native_watermark_or_start_a_worker() {
    let host = empty_host();
    let scheduling = host.reserve_worker_request(RequestScope::Search).unwrap();
    let layout = crate::portable::resolve_layout(
        &Path::new(env!("CARGO_MANIFEST_DIR")).join("fixture.exe"),
        None,
    )
    .unwrap();
    assert_eq!(
        host.request(&layout, "cancel_request", json!(scheduling))
            .unwrap()["status"],
        "not_found"
    );
    assert_eq!(
        host.0
            .state
            .lock()
            .reservations
            .validate(&scheduling)
            .unwrap_err()
            .code,
        "request_cancelled"
    );
    assert!(host.0.state.lock().starts.is_empty());
}

#[test]
fn cancellation_during_connection_is_revalidated_after_startup_before_any_write() {
    let host = empty_host();
    let scheduling = host.reserve_worker_request(RequestScope::Search).unwrap();
    let (connection, frames) = replying_transport(json!({"result":"must not run"}));
    let (entered, entering) = mpsc::sync_channel(1);
    let (release, released) = mpsc::sync_channel(1);
    std::thread::scope(|scope| {
        let host = &host;
        let request_scheduling = scheduling.clone();
        let request = scope.spawn(move || {
            host.request_using("search", json!({}), Some(request_scheduling), || {
                entered.send(()).unwrap();
                released.recv_timeout(Duration::from_secs(3)).unwrap();
                Ok(connection)
            })
        });
        entering.recv_timeout(Duration::from_secs(3)).unwrap();
        host.cancel_worker_request(scheduling.clone()).unwrap();
        release.send(()).unwrap();
        assert_eq!(
            request.join().unwrap().unwrap_err().code,
            "request_cancelled"
        );
    });
    assert!(frames.lock().is_empty());
}

#[test]
fn superseded_and_used_tokens_stay_dead_across_connection_replacement() {
    let host = empty_host();
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    let (connection, frames) = replying_transport(json!({"result":"published"}));
    assert_eq!(
        host.request_using("search", json!({}), Some(newer.clone()), || Ok(connection))
            .unwrap(),
        json!("published")
    );
    assert_eq!(frames.lock().len(), 1);
    let (replacement, replacement_frames) = replying_transport(json!({"result":"resurrected"}));
    for token in [older, newer.clone()] {
        assert_eq!(
            host.request_using("search", json!({}), Some(token.clone()), || Ok(
                replacement.clone()
            ))
            .unwrap_err()
            .code,
            "request_cancelled"
        );
    }
    assert!(replacement_frames.lock().is_empty());
    let next = host.reserve_worker_request(RequestScope::Search).unwrap();
    assert!(next.generation > newer.generation);
    host.request_using("search", json!({}), Some(next.clone()), || Ok(replacement))
        .unwrap();
}

#[test]
fn invalid_future_or_wrong_method_scheduling_is_rejected_before_connection() {
    let host = empty_host();
    let scheduling = host.reserve_worker_request(RequestScope::Search).unwrap();
    for (method, token) in [
        ("preview", scheduling.clone()),
        ("prepare_clip", scheduling.clone()),
        (
            "search",
            RequestScheduling {
                generation: 2,
                ..scheduling.clone()
            },
        ),
        (
            "search",
            RequestScheduling {
                generation: 0,
                ..scheduling.clone()
            },
        ),
    ] {
        let result = host.request_using::<Vec<u8>>(method, json!({}), Some(token.clone()), || {
            Err(PublicError::operation("unexpected startup"))
        });
        assert_ne!(result.unwrap_err().message, "unexpected startup");
    }
    assert!(
        host.cancel_worker_request(RequestScheduling {
            generation: 2,
            ..scheduling.clone()
        })
        .is_err()
    );
}

#[test]
fn wire_cancellation_is_typed_but_message_matching_is_not_used() {
    let host = empty_host();
    for (code, expected) in [
        ("RequestCancelled", "request_cancelled"),
        ("ValueError", "operation_failed"),
    ] {
        let (connection, _) =
            replying_transport(json!({"error":{"code":code,"message":"RequestCancelled"}}));
        assert_eq!(
            host.request_using("health", json!({}), None, || Ok(connection))
                .unwrap_err()
                .code,
            expected
        );
    }
}

#[test]
fn worker_ipc_preserves_optional_scheduling_and_registers_native_control_commands() {
    let commands = include_str!("../commands.rs");
    let request = commands
        .split("pub async fn worker_request(")
        .nth(1)
        .unwrap()
        .split("#[tauri::command]")
        .next()
        .unwrap();
    assert!(request.contains("scheduling: Option<RequestScheduling>"));
    assert!(request.contains("request_scheduled"));
    let reservation = commands
        .split("pub fn reserve_worker_request(")
        .nth(1)
        .unwrap()
        .split("#[tauri::command]")
        .next()
        .unwrap();
    assert!(reservation.contains("owner: Option<String>"));
    assert!(reservation.contains("reserve_owned(scope, owner)"));
    assert!(reservation.contains("request: tauri::ipc::Request<'_>"));
    assert!(reservation.contains("payload.get(\"owner\").is_some_and(serde_json::Value::is_null)"));
    let registration = include_str!("../lib.rs");
    assert!(registration.contains("commands::reserve_worker_request"));
    assert!(registration.contains("commands::cancel_worker_request"));
}
