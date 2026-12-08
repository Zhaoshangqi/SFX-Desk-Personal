use crate::error::PublicError;
use std::{
    collections::BTreeMap,
    sync::{
        Arc,
        atomic::{AtomicU8, Ordering},
    },
};

pub(super) const MAX_GENERATION: u64 = 9_007_199_254_740_991;
const MAX_NATIVE_PENDING: usize = 64;
const MAX_OWNER_DOMAINS: usize = 1024;

#[derive(Debug, Default)]
pub(super) struct DeliveryOutcome(AtomicU8);

impl DeliveryOutcome {
    const UNKNOWN: u8 = 0;
    const REJECTED: u8 = 1;
    const ACCEPTED: u8 = 2;
    const SEALED: u8 = 3;

    pub(super) fn record_response(&self, response: &serde_json::Value) {
        let outcome = if response["error"]["code"] == "WorkerBusy" {
            Self::REJECTED
        } else {
            Self::ACCEPTED
        };
        let _ =
            self.0
                .compare_exchange(Self::UNKNOWN, outcome, Ordering::AcqRel, Ordering::Acquire);
    }

    pub(super) fn seal(&self) {
        let _ = self.0.compare_exchange(
            Self::UNKNOWN,
            Self::SEALED,
            Ordering::AcqRel,
            Ordering::Acquire,
        );
    }

    pub(super) fn is_rejected(&self) -> bool {
        self.0.load(Ordering::Acquire) == Self::REJECTED
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RequestScope {
    Search,
    Batch,
    Preview,
    ReferencePreview,
    Thumbnail,
}

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RequestScheduling {
    pub scope: RequestScope,
    pub generation: u64,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "deserialize_owner"
    )]
    pub owner: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CancellationStatus {
    Cancelled,
    Requested,
    Committed,
    NotFound,
}

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CancellationReceipt {
    pub scope: RequestScope,
    pub generation: u64,
    pub status: CancellationStatus,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "deserialize_owner"
    )]
    pub owner: Option<String>,
}

fn validate_owner(owner: Option<&str>) -> Result<(), PublicError> {
    if owner.is_some_and(|owner| {
        !(1..=64).contains(&owner.len())
            || !owner
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-'))
    }) {
        return Err(PublicError::operation("Invalid worker request owner"));
    }
    Ok(())
}

fn deserialize_owner<'de, Deserializer>(
    deserializer: Deserializer,
) -> Result<Option<String>, Deserializer::Error>
where
    Deserializer: serde::Deserializer<'de>,
{
    let owner = <String as serde::Deserialize>::deserialize(deserializer)?;
    validate_owner(Some(&owner)).map_err(|error| serde::de::Error::custom(error.message))?;
    Ok(Some(owner))
}

#[derive(Debug, Default)]
struct ReservationDomain {
    issued: u64,
    cancelled: u64,
    admitted: u64,
    pending: BTreeMap<u64, Arc<DeliveryOutcome>>,
}

#[derive(Debug, Default)]
pub(super) struct Reservations {
    legacy: [ReservationDomain; 5],
    owned: BTreeMap<(usize, String), ReservationDomain>,
}

impl Reservations {
    pub(super) fn reserve(
        &mut self,
        scope: RequestScope,
    ) -> Result<RequestScheduling, PublicError> {
        self.reserve_owned(scope, None)
    }

    pub(super) fn reserve_owned(
        &mut self,
        scope: RequestScope,
        owner: Option<String>,
    ) -> Result<RequestScheduling, PublicError> {
        validate_owner(owner.as_deref())?;
        let domain = if let Some(owner) = &owner {
            let key = (scope as usize, owner.clone());
            if !self.owned.contains_key(&key) && self.owned.len() >= MAX_OWNER_DOMAINS {
                return Err(PublicError::operation(
                    "Worker request owner capacity reached (1024 retained owner-scope domains)",
                ));
            }
            self.owned.entry(key).or_default()
        } else {
            &mut self.legacy[scope as usize]
        };
        if domain.issued >= MAX_GENERATION {
            return Err(PublicError::operation(
                "Worker request generation exhausted",
            ));
        }
        domain.issued += 1;
        Ok(RequestScheduling {
            scope,
            generation: domain.issued,
            owner,
        })
    }

    fn domain(&self, scheduling: &RequestScheduling) -> Option<&ReservationDomain> {
        match &scheduling.owner {
            Some(owner) => self.owned.get(&(scheduling.scope as usize, owner.clone())),
            None => Some(&self.legacy[scheduling.scope as usize]),
        }
    }

    fn domain_mut(&mut self, scheduling: &RequestScheduling) -> Option<&mut ReservationDomain> {
        match &scheduling.owner {
            Some(owner) => self
                .owned
                .get_mut(&(scheduling.scope as usize, owner.clone())),
            None => Some(&mut self.legacy[scheduling.scope as usize]),
        }
    }

    fn known(&self, scheduling: &RequestScheduling) -> Result<&ReservationDomain, PublicError> {
        validate_owner(scheduling.owner.as_deref())?;
        self.domain(scheduling)
            .filter(|domain| {
                (1..=MAX_GENERATION).contains(&scheduling.generation)
                    && scheduling.generation <= domain.issued
            })
            .ok_or_else(|| PublicError::operation("Unknown or invalid worker request reservation"))
    }

    pub(super) fn validate(&self, scheduling: &RequestScheduling) -> Result<(), PublicError> {
        let domain = self.known(scheduling)?;
        if scheduling.generation <= domain.cancelled
            || scheduling.generation <= domain.admitted
            || domain.pending.contains_key(&scheduling.generation)
        {
            return Err(PublicError::worker(
                "RequestCancelled",
                "Worker request was cancelled, superseded, or already submitted",
            ));
        }
        Ok(())
    }

    pub(super) fn cancel(&mut self, scheduling: &RequestScheduling) -> Result<(), PublicError> {
        self.known(scheduling)?;
        let domain = self.domain_mut(scheduling).unwrap();
        domain.cancelled = domain.cancelled.max(scheduling.generation);
        Ok(())
    }

    pub(super) fn admit(
        &mut self,
        scheduling: &RequestScheduling,
    ) -> Result<Arc<DeliveryOutcome>, PublicError> {
        self.validate(scheduling)?;
        if self
            .legacy
            .iter()
            .chain(self.owned.values())
            .map(|domain| domain.pending.len())
            .sum::<usize>()
            >= MAX_NATIVE_PENDING
        {
            return Err(PublicError::operation(
                "AI worker capacity reached (64 native outstanding requests)",
            ));
        }
        let outcome = Arc::new(DeliveryOutcome::default());
        self.domain_mut(scheduling)
            .unwrap()
            .pending
            .insert(scheduling.generation, outcome.clone());
        Ok(outcome)
    }

    pub(super) fn finish(&mut self, scheduling: &RequestScheduling) {
        let Some(domain) = self.domain_mut(scheduling) else {
            return;
        };
        if let Some(outcome) = domain.pending.remove(&scheduling.generation) {
            outcome.seal();
            if !outcome.is_rejected() {
                domain.admitted = domain.admitted.max(scheduling.generation);
            }
        }
    }

    pub(super) fn seal_pending(&mut self) {
        for domain in self.legacy.iter_mut().chain(self.owned.values_mut()) {
            for (generation, outcome) in &domain.pending {
                outcome.seal();
                if !outcome.is_rejected() {
                    domain.admitted = domain.admitted.max(*generation);
                }
            }
        }
    }
}

impl RequestScheduling {
    pub(super) fn validate_method(&self, method: &str) -> Result<(), PublicError> {
        validate_owner(self.owner.as_deref())?;
        if !(1..=MAX_GENERATION).contains(&self.generation)
            || !matches!(
                (method, self.scope),
                ("search", RequestScope::Search | RequestScope::Batch)
                    | ("preview", RequestScope::Preview)
                    | ("preview_external_reference", RequestScope::ReferencePreview)
                    | ("waveform_thumbnail" | "package_covers", RequestScope::Thumbnail)
            )
        {
            return Err(PublicError::operation(
                "Invalid worker request scheduling or method/scope combination",
            ));
        }
        Ok(())
    }
}

impl CancellationReceipt {
    pub(super) fn from_response(
        result: serde_json::Value,
        scheduling: &RequestScheduling,
    ) -> Result<Self, PublicError> {
        let receipt: Self = serde_json::from_value(result).map_err(|error| {
            PublicError::operation(format!("Invalid worker cancellation receipt: {error}"))
        })?;
        if receipt.scope != scheduling.scope
            || receipt.generation != scheduling.generation
            || receipt.owner != scheduling.owner
        {
            return Err(PublicError::operation(
                "Worker cancellation receipt does not match reservation",
            ));
        }
        Ok(receipt)
    }
}

#[cfg(test)]
#[path = "scheduling_owner_tests.rs"]
mod owner_tests;

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn finish(reservations: &mut Reservations, token: &RequestScheduling, rejected: bool) {
        let response = if rejected {
            json!({"error":{"code":"WorkerBusy"}})
        } else {
            json!({"result":null})
        };
        reservations.domain(token).unwrap().pending[&token.generation].record_response(&response);
        reservations.finish(&token);
    }

    #[test]
    fn thumbnail_wire_method_and_stale_owner_cancellation_are_isolated() {
        let wire = json!({"scope":"thumbnail","generation":1,"owner":"row-a"});
        let token: RequestScheduling = serde_json::from_value(wire.clone()).unwrap();
        assert_eq!(serde_json::to_value(&token).unwrap(), wire);
        token.validate_method("waveform_thumbnail").unwrap();
        assert!(token.validate_method("preview").is_err());
        assert!(token.validate_method("search").is_err());
        let mut reservations = Reservations::default();
        let older = reservations.reserve_owned(token.scope, token.owner.clone()).unwrap();
        let newer = reservations.reserve_owned(token.scope, token.owner.clone()).unwrap();
        let other = reservations.reserve_owned(token.scope, Some("row-b".into())).unwrap();
        let legacy = reservations.reserve(token.scope).unwrap();
        let preview = reservations.reserve_owned(RequestScope::Preview, token.owner.clone()).unwrap();
        let search = reservations.reserve_owned(RequestScope::Search, token.owner.clone()).unwrap();
        reservations.cancel(&older).unwrap();
        assert!(reservations.validate(&older).is_err());
        for survivor in [&newer, &other, &legacy, &preview, &search] {
            reservations.validate(survivor).unwrap();
        }
        reservations.admit(&newer).unwrap();
        finish(&mut reservations, &newer, false);
        reservations.cancel(&older).unwrap();
        assert!(reservations.validate(&newer).is_err());
        reservations.validate(&other).unwrap();
        reservations.validate(&preview).unwrap();
    }

    #[test]
    fn reservations_are_monotonic_per_scope_and_bounded_without_wall_time() {
        let mut reservations = Reservations::default();
        for scope in [
            RequestScope::Search,
            RequestScope::Batch,
            RequestScope::Preview,
            RequestScope::ReferencePreview,
            RequestScope::Thumbnail,
        ] {
            assert_eq!(reservations.reserve(scope).unwrap().generation, 1);
            assert_eq!(reservations.reserve(scope).unwrap().generation, 2);
        }
        reservations.legacy[0].issued = MAX_GENERATION - 1;
        assert_eq!(
            reservations
                .reserve(RequestScope::Search)
                .unwrap()
                .generation,
            MAX_GENERATION
        );
        assert!(reservations.reserve(RequestScope::Search).is_err());
        assert_eq!(reservations.legacy[0].issued, MAX_GENERATION);
    }

    #[test]
    fn unknown_future_invalid_cancel_does_not_poison_valid_reservations() {
        let mut reservations = Reservations::default();
        let valid = reservations.reserve(RequestScope::Search).unwrap();
        for generation in [0, 2, MAX_GENERATION + 1, u64::MAX] {
            let invalid = RequestScheduling {
                generation,
                ..valid.clone()
            };
            assert!(reservations.validate(&invalid).is_err());
            assert!(reservations.cancel(&invalid).is_err());
            reservations.validate(&valid).unwrap();
        }
        let unknown = RequestScheduling {
            scope: RequestScope::Batch,
            generation: 1,
            owner: None,
        };
        assert!(reservations.validate(&unknown).is_err());
        assert!(reservations.cancel(&unknown).is_err());
    }

    #[test]
    fn old_cancel_never_cancels_newer_or_other_scope_and_watermark_never_regresses() {
        let mut reservations = Reservations::default();
        let older = reservations.reserve(RequestScope::Search).unwrap();
        let newer = reservations.reserve(RequestScope::Search).unwrap();
        let preview = reservations.reserve(RequestScope::Preview).unwrap();
        reservations.validate(&older).unwrap();
        reservations.cancel(&older).unwrap();
        assert_eq!(
            reservations.validate(&older).unwrap_err().code,
            "request_cancelled"
        );
        reservations.validate(&newer).unwrap();
        reservations.validate(&preview).unwrap();
        reservations.cancel(&newer).unwrap();
        reservations.cancel(&older).unwrap();
        assert_eq!(
            reservations.validate(&newer).unwrap_err().code,
            "request_cancelled"
        );
        assert_eq!(reservations.legacy[0].cancelled, newer.generation);
    }

    #[test]
    fn supersession_only_happens_on_admission_and_replay_cannot_revive_work() {
        let mut reservations = Reservations::default();
        let older = reservations.reserve(RequestScope::Search).unwrap();
        let newer = reservations.reserve(RequestScope::Search).unwrap();
        reservations.validate(&older).unwrap();
        reservations.admit(&newer).unwrap();
        finish(&mut reservations, &newer, false);
        assert_eq!(
            reservations.validate(&older).unwrap_err().code,
            "request_cancelled"
        );
        assert_eq!(
            reservations.validate(&newer).unwrap_err().code,
            "request_cancelled"
        );
        assert_eq!(
            reservations.admit(&older).unwrap_err().code,
            "request_cancelled"
        );
        assert_eq!(reservations.legacy[0].admitted, newer.generation);
    }

    #[test]
    fn rejected_provisional_admissions_unwind_out_of_order_without_undoing_success() {
        let mut reservations = Reservations::default();
        let older = reservations.reserve(RequestScope::Search).unwrap();
        let middle = reservations.reserve(RequestScope::Search).unwrap();
        let newest = reservations.reserve(RequestScope::Search).unwrap();
        reservations.admit(&middle).unwrap();
        reservations.admit(&newest).unwrap();
        finish(&mut reservations, &middle, true);
        finish(&mut reservations, &newest, true);
        reservations.validate(&older).unwrap();
        reservations.admit(&middle).unwrap();
        reservations.admit(&newest).unwrap();
        finish(&mut reservations, &newest, false);
        finish(&mut reservations, &middle, true);
        assert_eq!(
            reservations.validate(&older).unwrap_err().code,
            "request_cancelled"
        );
        assert!(reservations.legacy[0].pending.is_empty());
    }

    #[test]
    fn a_pending_newer_request_must_not_reject_older_work_before_python_admission() {
        let mut reservations = Reservations::default();
        let older = reservations.reserve(RequestScope::Search).unwrap();
        let newer = reservations.reserve(RequestScope::Search).unwrap();
        reservations.admit(&newer).unwrap();
        reservations.admit(&older).unwrap();
        finish(&mut reservations, &newer, true);
        finish(&mut reservations, &older, false);
        assert_eq!(reservations.legacy[0].admitted, older.generation);
    }

    #[test]
    fn disconnected_pending_admissions_are_sealed_without_replay_or_late_rollback() {
        let mut reservations = Reservations::default();
        let older = reservations.reserve(RequestScope::Search).unwrap();
        let newer = reservations.reserve(RequestScope::Search).unwrap();
        reservations.admit(&newer).unwrap();
        reservations.seal_pending();
        finish(&mut reservations, &newer, true);
        assert_eq!(
            reservations.validate(&older).unwrap_err().code,
            "request_cancelled"
        );
        assert_eq!(
            reservations.validate(&newer).unwrap_err().code,
            "request_cancelled"
        );
        assert!(reservations.legacy[0].pending.is_empty());
    }

    #[test]
    fn reference_preview_has_independent_reservation_and_method() {
        let token: RequestScheduling = serde_json::from_value(json!({
            "scope": "reference_preview", "generation": 1
        }))
        .unwrap();
        token.validate_method("preview_external_reference").unwrap();
        assert!(token.validate_method("preview").is_err());
        assert!(token.validate_method("search").is_err());
        let mut reservations = Reservations::default();
        let ordinary = reservations.reserve(RequestScope::Preview).unwrap();
        let reference = reservations.reserve(token.scope).unwrap();
        assert_eq!(reference.generation, 1);
        reservations.cancel(&reference).unwrap();
        assert!(reservations.validate(&ordinary).is_ok());
        assert!(reservations.validate(&reference).is_err());
    }

    #[test]
    fn only_search_batch_and_preview_methods_can_be_scheduled() {
        for (scope, method) in [
            (RequestScope::Search, "search"),
            (RequestScope::Batch, "search"),
            (RequestScope::Preview, "preview"),
            (RequestScope::ReferencePreview, "preview_external_reference"),
            (RequestScope::Thumbnail, "waveform_thumbnail"),
            (RequestScope::Thumbnail, "package_covers"),
        ] {
            let scheduling = RequestScheduling {
                scope,
                generation: 1,
                owner: None,
            };
            scheduling.validate_method(method).unwrap();
            for disallowed in [
                "health",
                "prepare_clip",
                "export",
                "render",
                "cancel_request",
                "worker_capabilities",
            ] {
                assert!(scheduling.validate_method(disallowed).is_err());
            }
            let mismatch = if method == "search" {
                "preview"
            } else {
                "search"
            };
            assert!(scheduling.validate_method(mismatch).is_err());
        }
        for invalid in [
            json!({"scope":"other","generation":1}),
            json!({"scope":"search","generation":true}),
            json!({"scope":"search","generation":1.5}),
            json!({"scope":"search","generation":-1}),
            json!({"scope":"search","generation":"1"}),
            json!({"scope":"search","generation":1,"extra":0}),
        ] {
            assert!(serde_json::from_value::<RequestScheduling>(invalid).is_err());
        }
    }

    #[test]
    fn public_receipt_has_exact_shape_and_preserves_each_status() {
        let scheduling = RequestScheduling {
            scope: RequestScope::Batch,
            generation: 7,
            owner: None,
        };
        for status in ["cancelled", "requested", "committed", "not_found"] {
            let wire = json!({"scope":"batch","generation":7,"status":status});
            let receipt = CancellationReceipt::from_response(wire.clone(), &scheduling).unwrap();
            assert_eq!(serde_json::to_value(receipt).unwrap(), wire);
        }
        for invalid in [
            json!({"scope":"batch","generation":8,"status":"cancelled"}),
            json!({"scope":"search","generation":7,"status":"cancelled"}),
            json!({"scope":"batch","generation":7,"status":"done"}),
            json!({"scope":"batch","generation":7,"status":"cancelled","extra":true}),
        ] {
            assert!(CancellationReceipt::from_response(invalid, &scheduling).is_err());
        }
    }

    #[test]
    fn owner_tokens_round_trip_without_changing_legacy_wire_shape() {
        for owner in ["A", "a", "column_2-Search", &"Z".repeat(64)] {
            let wire = json!({"scope":"search","generation":1,"owner":owner});
            let token: RequestScheduling = serde_json::from_value(wire.clone()).unwrap();
            token.validate_method("search").unwrap();
            assert_eq!(serde_json::to_value(token).unwrap(), wire);
        }
        let legacy = Reservations::default()
            .reserve(RequestScope::Search)
            .unwrap();
        assert_eq!(
            serde_json::to_value(legacy).unwrap(),
            json!({"scope":"search","generation":1})
        );
    }

    #[test]
    fn owner_mismatch_cannot_reuse_a_legacy_reservation() {
        let mut reservations = Reservations::default();
        let legacy = reservations.reserve(RequestScope::Search).unwrap();
        let mismatched = RequestScheduling {
            owner: Some("unknown".into()),
            ..legacy.clone()
        };
        assert!(reservations.validate(&mismatched).is_err());
        assert!(reservations.cancel(&mismatched).is_err());
        assert!(reservations.admit(&mismatched).is_err());
        reservations.validate(&legacy).unwrap();
    }

    #[test]
    fn owner_tokens_reject_invalid_present_values_without_trimming() {
        for owner in [
            json!(null),
            json!(true),
            json!(1),
            json!([]),
            json!({}),
            json!(""),
            json!(" A"),
            json!("A "),
            json!("A\n"),
            json!("a.b"),
            json!("a/b"),
            json!("音"),
            json!("é"),
            json!("Z".repeat(65)),
        ] {
            let wire = json!({"scope":"search","generation":1,"owner":owner});
            assert!(
                serde_json::from_value::<RequestScheduling>(wire).is_err(),
                "accepted {owner}"
            );
        }
    }

    #[test]
    fn owner_cancellation_receipts_preserve_and_match_owner_exactly() {
        let token: RequestScheduling = serde_json::from_value(json!({
            "scope":"batch","generation":7,"owner":"Column-A"
        }))
        .unwrap();
        for status in ["cancelled", "requested", "committed", "not_found"] {
            let wire = json!({"scope":"batch","generation":7,"owner":"Column-A","status":status});
            let receipt = CancellationReceipt::from_response(wire.clone(), &token).unwrap();
            assert_eq!(serde_json::to_value(receipt).unwrap(), wire);
        }
        for owner in [
            json!(null),
            json!("column-A"),
            json!("Column-B"),
            json!(""),
            json!("bad owner"),
        ] {
            let wire = json!({"scope":"batch","generation":7,"owner":owner,"status":"cancelled"});
            assert!(CancellationReceipt::from_response(wire, &token).is_err());
        }
        assert!(
            CancellationReceipt::from_response(
                json!({
                    "scope":"batch","generation":7,"status":"cancelled"
                }),
                &token
            )
            .is_err()
        );
    }
}
