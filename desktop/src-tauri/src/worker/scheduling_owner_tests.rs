use super::*;
use serde_json::json;

fn reserve(reservations: &mut Reservations, scope: RequestScope, owner: &str) -> RequestScheduling {
    reservations
        .reserve_owned(scope, Some(owner.into()))
        .unwrap()
}

fn deliver(outcome: &DeliveryOutcome, rejected: bool) {
    outcome.record_response(&if rejected {
        json!({"error":{"code":"WorkerBusy"}})
    } else {
        json!({"result":null})
    });
}

#[test]
fn two_owners_interleave_without_cross_owner_admission_or_cancellation() {
    for scope in [RequestScope::Search, RequestScope::Batch, RequestScope::Thumbnail] {
        let mut reservations = Reservations::default();
        let first = reserve(&mut reservations, scope, "A");
        let second = reserve(&mut reservations, scope, "B");
        assert_eq!(first.generation, 1);
        assert_eq!(second.generation, 1);
        assert_eq!(first.owner.as_deref(), Some("A"));
        let second_outcome = reservations.admit(&second).unwrap();
        reservations.validate(&first).unwrap();
        deliver(&second_outcome, false);
        reservations.finish(&second);
        reservations.cancel(&second).unwrap();
        reservations.validate(&first).unwrap();
        reservations.admit(&first).unwrap();
        let second_next = reserve(&mut reservations, scope, "B");
        reservations.cancel(&second_next).unwrap();
        reservations.finish(&first);
        assert!(reservations.validate(&first).is_err());
        assert!(reservations.validate(&second_next).is_err());
    }
}

#[test]
fn same_owner_supersedes_only_after_acceptance_and_never_regresses() {
    let mut reservations = Reservations::default();
    let older = reserve(&mut reservations, RequestScope::Search, "A");
    let middle = reserve(&mut reservations, RequestScope::Search, "A");
    let newer = reserve(&mut reservations, RequestScope::Search, "A");
    let other = reserve(&mut reservations, RequestScope::Search, "a");
    let other_scope = reserve(&mut reservations, RequestScope::Batch, "A");
    let middle_outcome = reservations.admit(&middle).unwrap();
    let newer_outcome = reservations.admit(&newer).unwrap();
    reservations.validate(&older).unwrap();
    assert!(reservations.admit(&newer).is_err());
    deliver(&newer_outcome, false);
    reservations.finish(&newer);
    deliver(&middle_outcome, true);
    reservations.finish(&middle);
    reservations.cancel(&newer).unwrap();
    reservations.cancel(&older).unwrap();
    for token in [&older, &middle, &newer] {
        assert_eq!(
            reservations.validate(token).unwrap_err().code,
            "request_cancelled"
        );
    }
    reservations.validate(&other).unwrap();
    reservations.validate(&other_scope).unwrap();
    let next = reserve(&mut reservations, RequestScope::Search, "A");
    assert_eq!(next.generation, 4);
    reservations.validate(&next).unwrap();
}

#[test]
fn out_of_order_busy_receipts_unwind_only_their_owner_pending_work() {
    let mut reservations = Reservations::default();
    let older = reserve(&mut reservations, RequestScope::Search, "A");
    let middle = reserve(&mut reservations, RequestScope::Search, "A");
    let newer = reserve(&mut reservations, RequestScope::Search, "A");
    let other = reserve(&mut reservations, RequestScope::Search, "B");
    let middle_outcome = reservations.admit(&middle).unwrap();
    let newer_outcome = reservations.admit(&newer).unwrap();
    let other_outcome = reservations.admit(&other).unwrap();
    deliver(&newer_outcome, true);
    reservations.finish(&newer);
    deliver(&other_outcome, false);
    reservations.finish(&other);
    deliver(&middle_outcome, true);
    reservations.finish(&middle);
    for token in [&older, &middle, &newer] {
        reservations.validate(token).unwrap();
    }
    assert!(reservations.validate(&other).is_err());
    reservations.admit(&middle).unwrap();
    reservations.admit(&newer).unwrap();
}

#[test]
fn restart_sealing_retains_owner_watermarks_and_delivered_busy_outcomes() {
    let mut reservations = Reservations::default();
    let older = reserve(&mut reservations, RequestScope::Search, "A");
    let newer = reserve(&mut reservations, RequestScope::Search, "A");
    let other_older = reserve(&mut reservations, RequestScope::Search, "B");
    let other_newer = reserve(&mut reservations, RequestScope::Search, "B");
    let cancelled = reserve(&mut reservations, RequestScope::Batch, "C");
    reservations.cancel(&cancelled).unwrap();
    let unknown_outcome = reservations.admit(&newer).unwrap();
    let busy_outcome = reservations.admit(&other_newer).unwrap();
    deliver(&busy_outcome, true);
    reservations.seal_pending();
    reservations.seal_pending();
    deliver(&unknown_outcome, true);
    reservations.finish(&other_newer);
    reservations.finish(&newer);
    for token in [&older, &newer, &cancelled] {
        assert_eq!(
            reservations.validate(token).unwrap_err().code,
            "request_cancelled"
        );
    }
    reservations.validate(&other_older).unwrap();
    reservations.validate(&other_newer).unwrap();
    assert_eq!(
        reserve(&mut reservations, RequestScope::Search, "A").generation,
        3
    );
}

#[test]
fn pending_capacity_is_64_total_across_legacy_and_owned_domains_even_after_restart() {
    let mut reservations = Reservations::default();
    let legacy = reservations.reserve(RequestScope::Preview).unwrap();
    let legacy_outcome = reservations.admit(&legacy).unwrap();
    for ordinal in 0..63 {
        let token = reserve(
            &mut reservations,
            RequestScope::Search,
            &format!("owner-{ordinal}"),
        );
        reservations.admit(&token).unwrap();
    }
    let older = reserve(&mut reservations, RequestScope::Batch, "overflow");
    let overflow = reserve(&mut reservations, RequestScope::Batch, "overflow");
    let error = reservations.admit(&overflow).unwrap_err();
    assert!(error.message.contains("64 native outstanding requests"));
    reservations.validate(&older).unwrap();
    reservations.validate(&overflow).unwrap();
    deliver(&legacy_outcome, true);
    reservations.seal_pending();
    assert!(reservations.admit(&overflow).is_err());
    reservations.finish(&legacy);
    reservations.admit(&overflow).unwrap();
    reservations.cancel(&overflow).unwrap();
    assert!(reservations.validate(&overflow).is_err());
}

#[test]
fn mismatched_scope_owner_and_generation_never_consume_other_domain_pending_state() {
    let mut reservations = Reservations::default();
    let valid = reserve(&mut reservations, RequestScope::Search, "A");
    let newer = reserve(&mut reservations, RequestScope::Search, "A");
    let other = reserve(&mut reservations, RequestScope::Search, "B");
    let legacy = reservations.reserve(RequestScope::Search).unwrap();
    reservations.admit(&newer).unwrap();
    for invalid in [
        RequestScheduling {
            owner: Some("unknown".into()),
            ..newer.clone()
        },
        RequestScheduling {
            owner: Some("B".into()),
            ..newer.clone()
        },
        RequestScheduling {
            owner: None,
            ..newer.clone()
        },
        RequestScheduling {
            scope: RequestScope::Batch,
            ..newer.clone()
        },
        RequestScheduling {
            generation: 0,
            ..newer.clone()
        },
        RequestScheduling {
            generation: MAX_GENERATION + 1,
            ..newer.clone()
        },
    ] {
        assert_eq!(
            reservations.validate(&invalid).unwrap_err().code,
            "operation_failed"
        );
        assert!(reservations.cancel(&invalid).is_err());
        assert!(reservations.admit(&invalid).is_err());
        reservations.finish(&invalid);
        assert_eq!(
            reservations.validate(&newer).unwrap_err().code,
            "request_cancelled"
        );
        reservations.validate(&valid).unwrap();
        reservations.validate(&other).unwrap();
        reservations.validate(&legacy).unwrap();
    }
    reservations.finish(&newer);
    assert!(reservations.validate(&valid).is_err());
}

#[test]
fn invalid_owners_fail_before_issuance_admission_cancellation_or_capacity_consumption() {
    let mut reservations = Reservations::default();
    let valid = reserve(&mut reservations, RequestScope::Search, "A");
    for owner in [
        "",
        " A",
        "A ",
        "A\n",
        "a.b",
        "a/b",
        "音",
        "é",
        &"A".repeat(65),
    ] {
        assert!(
            reservations
                .reserve_owned(RequestScope::Search, Some(owner.into()))
                .is_err()
        );
        let token = RequestScheduling {
            owner: Some(owner.into()),
            ..valid.clone()
        };
        assert!(token.validate_method("search").is_err());
        assert!(reservations.validate(&token).is_err());
        assert!(reservations.admit(&token).is_err());
        assert!(reservations.cancel(&token).is_err());
        reservations.finish(&token);
    }
    assert_eq!(reservations.owned.len(), 1);
    reservations.validate(&valid).unwrap();
    assert_eq!(
        reserve(&mut reservations, RequestScope::Search, "A").generation,
        2
    );
}

#[test]
fn owner_domain_cap_retains_cancelled_and_admitted_watermarks_without_eviction() {
    let mut reservations = Reservations::default();
    let scopes = [
        RequestScope::Search,
        RequestScope::Batch,
        RequestScope::Preview,
        RequestScope::ReferencePreview,
    ];
    let mut first = None;
    for ordinal in 0..256 {
        for scope in scopes {
            let token = reserve(&mut reservations, scope, &format!("owner-{ordinal}"));
            if first.is_none() {
                first = Some(token.clone());
            }
            if ordinal % 2 == 0 {
                reservations.cancel(&token).unwrap();
            } else {
                reservations.admit(&token).unwrap();
                reservations.finish(&token);
            }
        }
    }
    assert_eq!(reservations.owned.len(), 1024);
    for scope in scopes {
        let error = reservations
            .reserve_owned(scope, Some("overflow".into()))
            .unwrap_err();
        assert!(error.message.contains("1024"));
        let legacy = reservations.reserve_owned(scope, None).unwrap();
        assert_eq!(legacy.generation, 1);
        assert_eq!(legacy.owner, None);
        reservations.validate(&legacy).unwrap();
        let next = reserve(&mut reservations, scope, "owner-0");
        assert_eq!(next.generation, 2);
        reservations.validate(&next).unwrap();
    }
    reservations.seal_pending();
    assert_eq!(
        reservations
            .validate(first.as_ref().unwrap())
            .unwrap_err()
            .code,
        "request_cancelled"
    );
    let admitted: RequestScheduling =
        serde_json::from_value(json!({"scope":"search","generation":1,"owner":"owner-1"})).unwrap();
    assert_eq!(
        reservations.validate(&admitted).unwrap_err().code,
        "request_cancelled"
    );
    assert!(
        reservations
            .reserve_owned(RequestScope::Search, Some("overflow".into()))
            .is_err()
    );
    assert_eq!(reservations.owned.len(), 1024);
}

#[test]
fn max53_generation_exhaustion_is_per_owner_scope_and_never_wraps() {
    let mut reservations = Reservations::default();
    reserve(&mut reservations, RequestScope::Search, "A");
    reservations
        .owned
        .get_mut(&(RequestScope::Search as usize, "A".into()))
        .unwrap()
        .issued = MAX_GENERATION - 1;
    let last = reserve(&mut reservations, RequestScope::Search, "A");
    assert_eq!(last.generation, MAX_GENERATION);
    assert!(
        reservations
            .reserve_owned(RequestScope::Search, Some("A".into()))
            .is_err()
    );
    reservations.validate(&last).unwrap();
    reservations.cancel(&last).unwrap();
    assert!(reservations.validate(&last).is_err());
    assert_eq!(
        reserve(&mut reservations, RequestScope::Search, "B").generation,
        1
    );
    assert_eq!(
        reserve(&mut reservations, RequestScope::Batch, "A").generation,
        1
    );
    assert_eq!(
        reservations
            .reserve(RequestScope::Search)
            .unwrap()
            .generation,
        1
    );
}
