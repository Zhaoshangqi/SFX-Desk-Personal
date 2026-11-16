use super::*;
use crate::worker::MAX_RESPONSE_BYTES;
use std::{
    collections::HashSet,
    io::{self, Cursor},
    sync::atomic::{AtomicUsize, Ordering},
};

#[derive(Debug)]
struct FrameWriter {
    partial: Vec<u8>,
    frames: mpsc::SyncSender<Vec<u8>>,
}

impl Write for FrameWriter {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let count = bytes.len().min(3);
        self.partial.extend_from_slice(&bytes[..count]);
        std::thread::yield_now();
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.frames
            .send(std::mem::take(&mut self.partial))
            .map_err(io::Error::other)
    }
}

fn frame_transport() -> (Transport<FrameWriter>, mpsc::Receiver<Vec<u8>>) {
    let (sender, receiver) = mpsc::sync_channel(MAX_IN_FLIGHT);
    (
        Transport::new(
            FrameWriter {
                partial: Vec::new(),
                frames: sender,
            },
            || {},
        ),
        receiver,
    )
}

fn response(id: &str, result: Value) -> String {
    json!({"version": 1, "id": id, "result": result}).to_string()
}

#[test]
fn concurrent_partial_writes_are_complete_frames_and_responses_route_in_reverse_order() {
    let (transport, frames) = frame_transport();
    std::thread::scope(|scope| {
        let mut callers = Vec::new();
        for ordinal in 0..32 {
            let transport = &transport;
            callers.push(scope.spawn(move || {
                let (id, request) =
                    make_request("search", json!({"ordinal": ordinal, "query": "风声"})).unwrap();
                let received = transport
                    .request(&id, &request, Duration::from_secs(5))
                    .unwrap();
                assert_eq!(received["id"], id);
                assert_eq!(received["result"], ordinal);
            }));
        }
        let mut requests = Vec::new();
        let mut ids = HashSet::new();
        for _ in 0..32 {
            let frame = frames.recv_timeout(Duration::from_secs(3)).unwrap();
            assert_eq!(frame.iter().filter(|byte| **byte == b'\n').count(), 1);
            assert_eq!(frame.last(), Some(&b'\n'));
            let request: Value = serde_json::from_slice(&frame).unwrap();
            assert_eq!(request["params"]["query"], "风声");
            assert!(ids.insert(request["id"].as_str().unwrap().to_owned()));
            requests.push(request);
        }
        for request in requests.into_iter().rev() {
            transport
                .router
                .deliver(&response(
                    request["id"].as_str().unwrap(),
                    request["params"]["ordinal"].clone(),
                ))
                .unwrap();
        }
        for caller in callers {
            caller.join().unwrap();
        }
    });
    assert!(transport.router.pending.lock().requests.is_empty());
    transport.router.check_alive().unwrap();
}

#[test]
fn timeout_keeps_tombstone_and_late_response_does_not_reset_another_waiter() {
    let transport = Transport::new(Vec::new(), || {});
    let receiver = transport.router.register("slow").unwrap();
    let other = transport.router.register("query").unwrap();
    assert!(
        transport
            .router
            .wait("slow", receiver, Duration::ZERO)
            .unwrap_err()
            .contains("timed out")
    );
    assert!(transport.router.pending.lock().requests["slow"].is_none());
    transport
        .router
        .deliver(&response("slow", json!("late")))
        .unwrap();
    assert!(other.try_recv().is_err());
    transport
        .router
        .deliver(&response("query", json!("correct")))
        .unwrap();
    assert_eq!(other.recv().unwrap().unwrap()["result"], "correct");
    assert!(transport.router.pending.lock().requests.is_empty());
    transport.router.check_alive().unwrap();
}

#[test]
fn all_sixty_four_tombstones_consume_capacity_until_responses_arrive() {
    let transport = Transport::new(Vec::new(), || {});
    for ordinal in 0..MAX_IN_FLIGHT {
        let id = format!("expired-{ordinal}");
        assert!(
            transport
                .request(&id, "{}", Duration::ZERO)
                .unwrap_err()
                .contains("timed out")
        );
    }
    assert_eq!(
        transport.router.pending.lock().requests.len(),
        MAX_IN_FLIGHT
    );
    let bytes_written = transport.input.lock().len();
    assert!(
        transport
            .request("overflow", "{}", Duration::ZERO)
            .unwrap_err()
            .contains("capacity")
    );
    assert_eq!(transport.input.lock().len(), bytes_written);
    transport.router.check_alive().unwrap();
    transport
        .router
        .deliver(&response("expired-0", Value::Null))
        .unwrap();
    assert!(
        transport
            .request("new", "{}", Duration::ZERO)
            .unwrap_err()
            .contains("timed out")
    );
    assert_eq!(
        transport.router.pending.lock().requests.len(),
        MAX_IN_FLIGHT
    );
}

#[test]
fn active_waiters_and_tombstones_share_one_capacity_budget() {
    let transport = Transport::new(Vec::new(), || {});
    let active = transport.router.register("active").unwrap();
    for ordinal in 1..MAX_IN_FLIGHT {
        let id = format!("expired-{ordinal}");
        let waiter = transport.router.register(&id).unwrap();
        assert!(transport.router.wait(&id, waiter, Duration::ZERO).is_err());
    }
    assert!(transport.router.register("overflow").is_err());
    transport
        .router
        .deliver(&response("active", json!("success")))
        .unwrap();
    assert_eq!(active.recv().unwrap().unwrap()["result"], "success");
    assert!(transport.router.register("replacement").is_ok());
}

#[test]
fn registering_a_duplicate_id_never_overwrites_its_waiter() {
    let transport = Transport::new(Vec::new(), || {});
    let original = transport.router.register("same").unwrap();
    assert!(
        transport
            .router
            .register("same")
            .unwrap_err()
            .contains("Duplicate")
    );
    transport
        .router
        .deliver(&response("same", json!(42)))
        .unwrap();
    assert_eq!(original.recv().unwrap().unwrap()["result"], 42);
}

#[test]
fn response_that_wins_timeout_race_is_delivered_once() {
    let transport = Transport::new(Vec::new(), || {});
    let receiver = transport.router.register("done").unwrap();
    transport
        .router
        .deliver(&response("done", json!("done")))
        .unwrap();
    assert_eq!(
        transport
            .router
            .wait("done", receiver, Duration::ZERO)
            .unwrap()["result"],
        "done"
    );
    assert!(transport.router.pending.lock().requests.is_empty());
}

#[test]
fn eof_and_bad_frames_fail_all_waiters_and_close_the_connection() {
    let invalid = vec![
        Vec::new(),
        b"{\"partial\":1}".to_vec(),
        vec![255, b'\n'],
        vec![b'x'; MAX_RESPONSE_BYTES + 1],
        b"not-json\n".to_vec(),
        b"[]\n".to_vec(),
        b"{\"version\":1,\"id\":\"first\",\"result\":NaN}\n".to_vec(),
        b"{\"version\":1,\"id\":\"first\",\"result\":1e999}\n".to_vec(),
        b"{\"version\":2,\"id\":\"first\",\"result\":0}\n".to_vec(),
        b"{\"version\":true,\"id\":\"first\",\"result\":0}\n".to_vec(),
        b"{\"version\":1,\"id\":3,\"result\":0}\n".to_vec(),
        b"{\"version\":1,\"id\":\"first\"}\n".to_vec(),
        b"{\"version\":1,\"id\":\"first\",\"result\":0,\"error\":{}}\n".to_vec(),
        b"{\"version\":1,\"id\":\"first\",\"error\":{\"code\":2,\"message\":\"bad\"}}\n".to_vec(),
        b"{\"version\":1,\"id\":\"unknown\",\"result\":0}\n".to_vec(),
    ];
    for frame in invalid {
        let failures = Arc::new(AtomicUsize::new(0));
        let recorded = failures.clone();
        let transport = Transport::new(Vec::new(), move || {
            recorded.fetch_add(1, Ordering::SeqCst);
        });
        let first = transport.router.register("first").unwrap();
        let second = transport.router.register("second").unwrap();
        read_responses(&mut Cursor::new(frame), &transport.router);
        let first_error = first.recv().unwrap().unwrap_err();
        assert_eq!(second.recv().unwrap().unwrap_err(), first_error);
        assert_eq!(transport.router.check_alive().unwrap_err(), first_error);
        assert!(transport.router.register("new").is_err());
        transport.router.fail("another failure".into());
        assert_eq!(failures.load(Ordering::SeqCst), 1);
        assert!(transport.router.pending.lock().requests.is_empty());
    }
}

#[test]
fn duplicate_completed_or_drained_response_is_terminal() {
    for expired in [false, true] {
        let transport = Transport::new(Vec::new(), || {});
        let first = transport.router.register("first").unwrap();
        let second = transport.router.register("second").unwrap();
        if expired {
            assert!(
                transport
                    .router
                    .wait("first", first, Duration::ZERO)
                    .is_err()
            );
        }
        transport
            .router
            .deliver(&response("first", json!(1)))
            .unwrap();
        assert!(
            transport
                .router
                .deliver(&response("first", json!(1)))
                .unwrap_err()
                .contains("duplicate")
        );
        assert!(second.recv().unwrap().is_err());
        assert!(transport.router.check_alive().is_err());
    }
}

#[test]
fn business_errors_are_not_terminal_transport_errors() {
    let transport = Transport::new(Vec::new(), || {});
    let receiver = transport.router.register("business").unwrap();
    transport
        .router
        .deliver(
            &json!({"version":1,"id":"business","error":{"code":"Invalid","message":"bad input"}})
                .to_string(),
        )
        .unwrap();
    assert_eq!(
        receiver.recv().unwrap().unwrap()["error"]["code"],
        "Invalid"
    );
    transport.router.check_alive().unwrap();
    assert!(transport.router.register("next").is_ok());
}

#[derive(Debug)]
struct FailingWriter {
    calls: Arc<AtomicUsize>,
    flush_failure: bool,
}

impl Write for FailingWriter {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let previous = self.calls.fetch_add(1, Ordering::SeqCst);
        if self.flush_failure {
            Ok(bytes.len())
        } else if previous == 0 {
            Ok(bytes.len().min(3))
        } else {
            Err(io::Error::new(
                io::ErrorKind::BrokenPipe,
                "test write failure",
            ))
        }
    }

    fn flush(&mut self) -> io::Result<()> {
        Err(io::Error::new(
            io::ErrorKind::BrokenPipe,
            "test flush failure",
        ))
    }
}

#[test]
fn partial_write_or_flush_failure_fails_every_waiter_without_replaying() {
    for flush_failure in [false, true] {
        let calls = Arc::new(AtomicUsize::new(0));
        let transport = Transport::new(
            FailingWriter {
                calls: calls.clone(),
                flush_failure,
            },
            || {},
        );
        let other = transport.router.register("other").unwrap();
        let error = transport
            .request("write", "request-body", Duration::from_secs(1))
            .unwrap_err();
        assert!(error.contains("write failed"));
        assert_eq!(other.recv().unwrap().unwrap_err(), error);
        let expected_calls = if flush_failure { 1 } else { 2 };
        assert_eq!(calls.load(Ordering::SeqCst), expected_calls);
        assert!(
            transport
                .request("new", "request-body", Duration::ZERO)
                .is_err()
        );
        assert_eq!(calls.load(Ordering::SeqCst), expected_calls);
    }
}

fn current_capabilities() -> Value {
    json!({
        "multiplexVersion": 2,
        "schedulingVersion": 1,
        "schedulingOwnerVersion": 1,
        "maxInFlight": 64,
        "maxControlInFlight": 8,
        "lanes": ["query", "media", "maintenance", "status", "control", "thumbnail", "audition"]
    })
}

fn verify_handshake(result: Value) -> Result<(), String> {
    let (transport, frames) = frame_transport();
    std::thread::scope(|scope| {
        let handshake = scope.spawn(|| transport.handshake(Duration::from_secs(3)));
        let frame = frames.recv_timeout(Duration::from_secs(1)).unwrap();
        let request: Value = serde_json::from_slice(&frame).unwrap();
        assert_eq!(request["version"], 1);
        assert_eq!(request["method"], "worker_capabilities");
        assert_eq!(request["params"], json!({}));
        assert!(uuid::Uuid::parse_str(request["id"].as_str().unwrap()).is_ok());
        transport
            .router
            .deliver(&response(request["id"].as_str().unwrap(), result))
            .unwrap();
        handshake.join().unwrap()
    })
}

#[test]
fn handshake_requires_exact_version_capacity_and_every_lane() {
    let valid = current_capabilities();
    verify_handshake(valid.clone()).unwrap();
    for (field, invalid) in [
        ("multiplexVersion", json!(1)),
        ("schedulingVersion", json!(0)),
        ("schedulingVersion", json!(true)),
        ("maxInFlight", json!(63)),
        ("maxInFlight", json!(65)),
        ("maxInFlight", json!("64")),
        ("maxControlInFlight", json!(7)),
        ("maxControlInFlight", json!(9)),
        ("maxControlInFlight", json!("8")),
    ] {
        let mut capabilities = valid.clone();
        capabilities[field] = invalid;
        assert!(verify_handshake(capabilities).is_err());
    }
    for invalid in [
        Value::Null,
        json!({}),
        json!({"multiplexVersion":1}),
        json!({"multiplexVersion":2,"maxInFlight":64,"lanes":valid["lanes"]}),
        json!({"multiplexVersion":true,"maxInFlight":64,"lanes":valid["lanes"]}),
        json!({"multiplexVersion":1,"maxInFlight":63,"lanes":valid["lanes"]}),
        json!({"multiplexVersion":1,"maxInFlight":65,"lanes":valid["lanes"]}),
        json!({"multiplexVersion":1,"maxInFlight":"64","lanes":valid["lanes"]}),
        json!({"multiplexVersion":1,"maxInFlight":64,"lanes":["query","media","status","control"]}),
        json!({"multiplexVersion":1,"maxInFlight":64,"lanes":["query","media","query","status","control"]}),
    ] {
        assert!(
            verify_handshake(invalid)
                .unwrap_err()
                .contains("compatibility")
        );
    }
}

#[test]
fn handshake_rejects_missing_or_incompatible_owner_version() {
    let valid = current_capabilities();
    verify_handshake(valid.clone()).unwrap();
    let mut missing = valid.clone();
    missing
        .as_object_mut()
        .unwrap()
        .remove("schedulingOwnerVersion");
    assert!(verify_handshake(missing).is_err());
    for invalid in [
        Value::Null,
        json!(false),
        json!(true),
        json!(0),
        json!(2),
        json!("1"),
    ] {
        let mut capabilities = valid.clone();
        capabilities["schedulingOwnerVersion"] = invalid;
        assert!(verify_handshake(capabilities).is_err());
    }
}

#[test]
fn handshake_accepts_exact_seven_lanes_in_any_order() {
    let mut capabilities = current_capabilities();
    verify_handshake(capabilities.clone()).unwrap();
    capabilities["lanes"].as_array_mut().unwrap().reverse();
    verify_handshake(capabilities).unwrap();
}

#[test]
fn handshake_rejects_missing_duplicate_unknown_extra_or_malformed_lanes() {
    let valid = current_capabilities();
    let lanes = valid["lanes"].as_array().unwrap();
    let mut invalid_lanes = vec![
        Value::Null,
        json!(false),
        json!(6),
        json!("thumbnail"),
        json!([]),
    ];
    for index in 0..lanes.len() {
        let mut missing = lanes.clone();
        missing.remove(index);
        invalid_lanes.push(json!(missing));
        let mut duplicate = lanes.clone();
        duplicate[index] = lanes[(index + 1) % lanes.len()].clone();
        invalid_lanes.push(json!(duplicate));
        for replacement in [json!("unknown"), Value::Null, json!(true), json!(6)] {
            let mut malformed = lanes.clone();
            malformed[index] = replacement;
            invalid_lanes.push(json!(malformed));
        }
    }
    for extra in [json!("unknown"), json!("thumbnail")] {
        let mut extended = lanes.clone();
        extended.push(extra);
        invalid_lanes.push(json!(extended));
    }
    let mut missing = valid.clone();
    missing.as_object_mut().unwrap().remove("lanes");
    assert!(
        verify_handshake(missing)
            .unwrap_err()
            .contains("compatibility")
    );
    for lanes in invalid_lanes {
        let mut capabilities = valid.clone();
        capabilities["lanes"] = lanes;
        assert!(
            verify_handshake(capabilities.clone()).is_err(),
            "accepted incompatible capabilities: {capabilities}"
        );
    }
}

#[test]
fn cancellation_and_capabilities_have_eight_reserved_slots_including_tombstones() {
    let transport = Transport::new(Vec::new(), || {});
    for ordinal in 0..64 {
        let (id, request) = make_request("search", json!({"ordinal": ordinal})).unwrap();
        assert!(
            transport
                .request(&id, &request, Duration::ZERO)
                .unwrap_err()
                .contains("timed out")
        );
    }
    let mut reserved_ids = Vec::new();
    for ordinal in 0..8 {
        let method = if ordinal % 2 == 0 {
            "cancel_request"
        } else {
            "worker_capabilities"
        };
        let (id, request) = make_request(method, json!({})).unwrap();
        assert!(
            transport
                .request(&id, &request, Duration::ZERO)
                .unwrap_err()
                .contains("timed out")
        );
        reserved_ids.push(id);
    }
    assert_eq!(transport.router.pending.lock().requests.len(), 72);
    let written = transport.input.lock().len();
    for method in [
        "search",
        "cancel_request",
        "worker_capabilities",
        "health",
        "set_setting",
    ] {
        let (id, request) = make_request(method, json!({})).unwrap();
        assert!(
            transport
                .request(&id, &request, Duration::ZERO)
                .unwrap_err()
                .contains("capacity")
        );
    }
    assert_eq!(transport.input.lock().len(), written);
    transport
        .router
        .deliver(&response(&reserved_ids[0], Value::Null))
        .unwrap();
    let (id, request) = make_request("search", json!({})).unwrap();
    assert!(
        transport
            .request(&id, &request, Duration::ZERO)
            .unwrap_err()
            .contains("capacity")
    );
    let (id, request) = make_request("cancel_request", json!({})).unwrap();
    assert!(
        transport
            .request(&id, &request, Duration::ZERO)
            .unwrap_err()
            .contains("timed out")
    );
    assert_eq!(transport.router.pending.lock().requests.len(), 72);
    transport.router.check_alive().unwrap();
}

#[test]
fn failed_native_admission_removes_only_its_unwritten_slot_not_late_tombstones() {
    let transport = Transport::new(Vec::new(), || {});
    for ordinal in 0..63 {
        assert!(
            transport
                .request(&format!("expired-{ordinal}"), "{}", Duration::ZERO)
                .is_err()
        );
    }
    let written = transport.input.lock().len();
    let result = transport.request_checked("cancelled-before-write", "{}", Duration::ZERO, || {
        Err(PublicError::worker("RequestCancelled", "cancelled"))
    });
    assert_eq!(result.unwrap_err().code, "request_cancelled");
    assert_eq!(transport.input.lock().len(), written);
    assert_eq!(transport.router.pending.lock().requests.len(), 63);
    assert!(
        transport
            .router
            .pending
            .lock()
            .requests
            .values()
            .all(Option::is_none)
    );
    transport
        .router
        .deliver(&response("expired-0", Value::Null))
        .unwrap();
    assert_eq!(transport.router.pending.lock().requests.len(), 62);
    transport.router.check_alive().unwrap();
}

#[test]
fn native_admission_runs_with_the_input_lock_already_held() {
    let transport = Transport::new(Vec::new(), || {});
    let result = transport.request_checked("admission", "{}", Duration::ZERO, || {
        assert!(
            transport.input.try_lock().is_none(),
            "native admission ran before acquiring the input lock"
        );
        Ok(None)
    });
    assert!(result.unwrap_err().message.contains("timed out"));
    assert_eq!(*transport.input.lock(), b"{}\n");
}

#[test]
fn native_token_cancelled_while_input_is_locked_never_writes_after_release() {
    use crate::worker::{CancellationStatus, RequestScope, SharedHost, WorkerHost};

    let host = WorkerHost(Arc::new(SharedHost::default()));
    let token = host.reserve_worker_request(RequestScope::Search).unwrap();
    let transport = Transport::new(Vec::new(), || {});
    assert!(transport.request("expired", "{}", Duration::ZERO).is_err());
    let input_guard = transport.input.lock();
    let written = input_guard.len();
    let (id, request) =
        crate::worker::make_scheduled_request("search", json!({}), Some(token.clone())).unwrap();

    std::thread::scope(|scope| {
        let pending = scope.spawn(|| {
            transport.request_checked(&id, &request, Duration::ZERO, || {
                host.0.state.lock().reservations.admit(&token).map(Some)
            })
        });
        let deadline = std::time::Instant::now() + Duration::from_secs(3);
        while !transport.router.pending.lock().requests.contains_key(&id) {
            assert!(
                std::time::Instant::now() < deadline,
                "request did not reach input barrier"
            );
            std::thread::yield_now();
        }
        assert_eq!(
            host.cancel_worker_request(token.clone()).unwrap().status,
            CancellationStatus::NotFound
        );
        drop(input_guard);
        let result = pending.join().unwrap();
        assert_eq!(
            transport.input.lock().len(),
            written,
            "cancelled queued frame was written"
        );
        assert_eq!(result.unwrap_err().code, "request_cancelled");
    });

    let pending = transport.router.pending.lock();
    assert_eq!(pending.requests.len(), 1);
    assert!(pending.requests["expired"].is_none());
    assert!(pending.reserved.is_empty());
    drop(pending);
    transport.router.check_alive().unwrap();
    transport
        .router
        .deliver(&response("expired", Value::Null))
        .unwrap();
    assert!(transport.router.pending.lock().requests.is_empty());
}

#[test]
fn late_busy_after_timeout_cannot_unseal_native_admission_or_remove_other_tombstones() {
    use crate::worker::{RequestScope, SharedHost, WorkerHost};

    let host = WorkerHost(Arc::new(SharedHost::default()));
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    let transport = Transport::new(Vec::new(), || {});
    assert!(transport.request("other", "{}", Duration::ZERO).is_err());
    let result = transport.request_checked("timed-out", "{}", Duration::ZERO, || {
        host.0.state.lock().reservations.admit(&newer).map(Some)
    });
    assert!(result.unwrap_err().message.contains("timed out"));
    assert!(transport.router.pending.lock().requests["timed-out"].is_none());
    transport.router.deliver(&json!({"version":1,"id":"timed-out","error":{"code":"WorkerBusy","message":"late rejection"}}).to_string()).unwrap();
    let mut state = host.0.state.lock();
    state.reservations.seal_pending();
    state.reservations.finish(&newer);
    assert_eq!(
        state.reservations.validate(&older).unwrap_err().code,
        "request_cancelled"
    );
    assert_eq!(
        state.reservations.validate(&newer).unwrap_err().code,
        "request_cancelled"
    );
    drop(state);
    let pending = transport.router.pending.lock();
    assert_eq!(pending.requests.len(), 1);
    assert!(pending.requests["other"].is_none());
    assert!(pending.outcomes.is_empty());
    drop(pending);
    transport.router.check_alive().unwrap();
}

#[test]
fn router_publishes_busy_without_taking_host_state_lock() {
    use crate::worker::{RequestScope, SharedHost, WorkerHost};

    let host = WorkerHost(Arc::new(SharedHost::default()));
    let older = host.reserve_worker_request(RequestScope::Search).unwrap();
    let newer = host.reserve_worker_request(RequestScope::Search).unwrap();
    let (transport, frames) = frame_transport();
    std::thread::scope(|scope| {
        let caller = scope.spawn(|| {
            transport.request_checked("busy", "{}", Duration::from_secs(3), || {
                host.0.state.lock().reservations.admit(&newer).map(Some)
            })
        });
        frames.recv_timeout(Duration::from_secs(3)).unwrap();
        let mut state = host.0.state.lock();
        let (delivered, delivery) = mpsc::sync_channel(1);
        let router = transport.router.clone();
        let reader = scope.spawn(move || {
            let result = router.deliver(
                &json!({"version":1,"id":"busy","error":{"code":"WorkerBusy","message":"full"}})
                    .to_string(),
            );
            delivered.send(result).unwrap();
        });
        let completed = delivery.recv_timeout(Duration::from_secs(1));
        if completed.is_ok() {
            state.reservations.seal_pending();
        }
        let validation = state.reservations.validate(&older);
        drop(state);
        reader.join().unwrap();
        assert_eq!(
            caller.join().unwrap().unwrap()["error"]["code"],
            "WorkerBusy"
        );
        assert!(completed.expect("delivery waited for HostState").is_ok());
        validation.unwrap();
    });
}

#[test]
fn missing_or_error_handshake_is_rejected() {
    let (transport, frames) = frame_transport();
    assert!(
        transport
            .handshake(Duration::ZERO)
            .unwrap_err()
            .contains("timed out")
    );
    let request: Value = serde_json::from_slice(&frames.recv().unwrap()).unwrap();
    transport.router.deliver(&json!({"version":1,"id":request["id"],"error":{"code":"UnknownMethod","message":"old worker"}}).to_string()).unwrap();
    std::thread::scope(|scope| {
        let handshake = scope.spawn(|| transport.handshake(Duration::from_secs(3)));
        let request: Value =
            serde_json::from_slice(&frames.recv_timeout(Duration::from_secs(1)).unwrap()).unwrap();
        transport.router.deliver(&json!({"version":1,"id":request["id"],"error":{"code":"UnknownMethod","message":"old worker"}}).to_string()).unwrap();
        assert!(
            handshake
                .join()
                .unwrap()
                .unwrap_err()
                .contains("compatibility")
        );
    });
}

#[test]
fn reader_accepts_exact_byte_limit_including_newline() {
    let mut bytes = vec![b'x'; MAX_RESPONSE_BYTES];
    *bytes.last_mut().unwrap() = b'\n';
    assert_eq!(
        read_response(&mut Cursor::new(bytes))
            .unwrap()
            .unwrap()
            .len(),
        MAX_RESPONSE_BYTES
    );
}
#[test]
fn failure_diagnostics_receive_the_original_reason_once() {
    let messages = std::sync::Arc::new(parking_lot::Mutex::new(Vec::new()));
    let recorded = messages.clone();
    let transport = super::Transport::new_with_failure_reason(Vec::new(), move |reason| {
        recorded.lock().push(reason.to_owned());
    });
    transport
        .router
        .fail("invalid response from fixture".into());
    transport.router.fail("secondary close".into());
    assert_eq!(*messages.lock(), vec!["invalid response from fixture"]);
}
