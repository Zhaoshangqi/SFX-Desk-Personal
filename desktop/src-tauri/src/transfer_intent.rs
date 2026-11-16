use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use uuid::Uuid;

const MAX_START_DELAY: Duration = Duration::from_millis(2_000);
const MAX_INTENTS: usize = 64;

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct DragIntent {
    pub id: String,
}

#[derive(Debug, Default)]
pub struct IntentRegistry {
    state: Mutex<RegistryState>,
}

#[derive(Debug)]
pub struct IntentPermit {
    registry: Arc<IntentRegistry>,
    identifier: Uuid,
    identity: Arc<()>,
}

#[derive(Debug, Default)]
struct RegistryState {
    entries: HashMap<Uuid, Entry>,
}

#[derive(Debug)]
struct Entry {
    identity: Arc<()>,
    deadline: Instant,
    status: IntentStatus,
}

#[derive(Debug, PartialEq, Eq)]
enum IntentStatus {
    Issued,
    Pending,
    Started,
    Cancelled,
    Retired,
}

impl RegistryState {
    fn purge_expired(&mut self, now: Instant) {
        self.entries.retain(|_, entry| now < entry.deadline);
    }
}

impl DragIntent {
    fn identifier(&self) -> Option<Uuid> {
        if self.id.len() != 36 {
            return None;
        }
        let identifier = Uuid::parse_str(&self.id).ok()?;
        (identifier.to_string() == self.id).then_some(identifier)
    }
}

impl IntentRegistry {
    pub fn issue(&self) -> Result<DragIntent, String> {
        self.issue_with_sources(Instant::now, Uuid::new_v4)
    }

    pub fn register(self: &Arc<Self>, intent: DragIntent) -> Result<Option<IntentPermit>, String> {
        self.register_with_clock(intent, Instant::now)
    }

    pub fn cancel(&self, intent: DragIntent) -> Result<(), String> {
        self.cancel_with_clock(intent, Instant::now)
    }

    fn issue_with_sources(
        &self,
        clock: impl FnOnce() -> Instant,
        identifier: impl FnOnce() -> Uuid,
    ) -> Result<DragIntent, String> {
        let mut state = self.state.lock().map_err(|_| "拖放意图状态不可用")?;
        let now = clock();
        state.purge_expired(now);
        if state.entries.len() >= MAX_INTENTS {
            return Err("拖放意图容量已满，请稍后重试".into());
        }
        let deadline = now
            .checked_add(MAX_START_DELAY)
            .ok_or("拖放意图开始期限溢出")?;
        let identifier = identifier();
        if state.entries.contains_key(&identifier) {
            return Err("拖放意图标识冲突，请重试".into());
        }
        state.entries.insert(
            identifier,
            Entry {
                identity: Arc::new(()),
                deadline,
                status: IntentStatus::Issued,
            },
        );
        Ok(DragIntent {
            id: identifier.to_string(),
        })
    }

    fn register_with_clock(
        self: &Arc<Self>,
        intent: DragIntent,
        clock: impl FnOnce() -> Instant,
    ) -> Result<Option<IntentPermit>, String> {
        let mut state = self.state.lock().map_err(|_| "拖放意图状态不可用")?;
        state.purge_expired(clock());
        let Some(identifier) = intent.identifier() else {
            return Ok(None);
        };
        let Some(entry) = state.entries.get_mut(&identifier) else {
            return Ok(None);
        };
        if entry.status != IntentStatus::Issued {
            return Ok(None);
        }
        entry.status = IntentStatus::Pending;
        Ok(Some(IntentPermit {
            registry: Arc::clone(self),
            identifier,
            identity: Arc::clone(&entry.identity),
        }))
    }

    fn cancel_with_clock(
        &self,
        intent: DragIntent,
        clock: impl FnOnce() -> Instant,
    ) -> Result<(), String> {
        let mut state = self.state.lock().map_err(|_| "拖放意图状态不可用")?;
        state.purge_expired(clock());
        let Some(identifier) = intent.identifier() else {
            return Ok(());
        };
        let Some(entry) = state.entries.get_mut(&identifier) else {
            return Ok(());
        };
        if matches!(entry.status, IntentStatus::Issued | IntentStatus::Pending) {
            entry.status = IntentStatus::Cancelled;
        }
        Ok(())
    }
}

impl IntentPermit {
    pub fn is_pending(&self) -> bool {
        self.is_pending_with_clock(Instant::now)
    }

    pub fn try_start(&self) -> bool {
        self.try_start_with_clock(Instant::now)
    }

    fn is_pending_with_clock(&self, clock: impl FnOnce() -> Instant) -> bool {
        let Ok(state) = self.registry.state.lock() else {
            return false;
        };
        state.entries.get(&self.identifier).is_some_and(|entry| {
            Arc::ptr_eq(&entry.identity, &self.identity)
                && entry.status == IntentStatus::Pending
                && clock() < entry.deadline
        })
    }

    fn try_start_with_clock(&self, clock: impl FnOnce() -> Instant) -> bool {
        let Ok(mut state) = self.registry.state.lock() else {
            return false;
        };
        let Some(entry) = state.entries.get_mut(&self.identifier) else {
            return false;
        };
        if !Arc::ptr_eq(&entry.identity, &self.identity)
            || entry.status != IntentStatus::Pending
            || clock() >= entry.deadline
        {
            return false;
        }
        entry.status = IntentStatus::Started;
        true
    }
}

impl Drop for IntentPermit {
    fn drop(&mut self) {
        let Ok(mut state) = self.registry.state.lock() else {
            return;
        };
        let Some(entry) = state.entries.get_mut(&self.identifier) else {
            return;
        };
        if Arc::ptr_eq(&entry.identity, &self.identity) && entry.status == IntentStatus::Pending {
            entry.status = IntentStatus::Retired;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn token(identifier: u128) -> DragIntent {
        DragIntent {
            id: Uuid::from_u128(identifier).to_string(),
        }
    }

    fn issue(registry: &IntentRegistry, now: Instant) -> DragIntent {
        registry.issue_with_sources(|| now, Uuid::new_v4).unwrap()
    }

    fn register(
        registry: &Arc<IntentRegistry>,
        intent: DragIntent,
        now: Instant,
    ) -> Option<IntentPermit> {
        registry.register_with_clock(intent, || now).unwrap()
    }

    fn cancel(registry: &IntentRegistry, intent: DragIntent, now: Instant) {
        registry.cancel_with_clock(intent, || now).unwrap();
    }

    fn status(registry: &IntentRegistry, intent: &DragIntent) -> Option<IntentStatus> {
        let identifier = Uuid::parse_str(&intent.id).unwrap();
        registry
            .state
            .lock()
            .unwrap()
            .entries
            .get(&identifier)
            .map(|entry| match entry.status {
                IntentStatus::Issued => IntentStatus::Issued,
                IntentStatus::Pending => IntentStatus::Pending,
                IntentStatus::Started => IntentStatus::Started,
                IntentStatus::Cancelled => IntentStatus::Cancelled,
                IntentStatus::Retired => IntentStatus::Retired,
            })
    }

    #[test]
    fn native_issue_creates_a_unique_v4_uuid_in_issued_state() {
        let registry = IntentRegistry::default();
        let now = Instant::now();
        let first = issue(&registry, now);
        let second = issue(&registry, now);
        let identifier = Uuid::parse_str(&first.id).unwrap();
        assert_eq!(identifier.get_version_num(), 4);
        assert_eq!(identifier.to_string(), first.id);
        assert_ne!(first.id, second.id);
        assert_eq!(status(&registry, &first), Some(IntentStatus::Issued));
        assert_eq!(status(&registry, &second), Some(IntentStatus::Issued));
        assert_eq!(registry.state.lock().unwrap().entries.len(), 2);
    }

    #[test]
    fn issued_token_registers_as_pending_and_starts_only_once() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let permit = register(&registry, intent.clone(), now).expect("issued token must register");
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Pending));
        assert!(permit.is_pending_with_clock(|| now));
        assert!(permit.try_start_with_clock(|| now));
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Started));
        assert!(!permit.is_pending_with_clock(|| now));
        assert!(!permit.try_start_with_clock(|| now));
    }

    #[test]
    fn cancellation_after_issue_before_register_is_retained() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        cancel(&registry, intent.clone(), now);
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Cancelled));
        assert!(register(&registry, intent.clone(), now).is_none());
        cancel(&registry, intent.clone(), now);
        assert!(register(&registry, intent, now).is_none());
        assert_eq!(registry.state.lock().unwrap().entries.len(), 1);
    }

    #[test]
    fn pending_cancel_and_simulated_next_press_cannot_revive_old_token() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let original = issue(&registry, now);
        let permit = register(&registry, original.clone(), now).unwrap();
        cancel(&registry, original.clone(), now);
        assert!(!permit.is_pending_with_clock(|| now));
        assert!(!permit.try_start_with_clock(|| now));
        assert!(register(&registry, original, now).is_none());
        let next_press = issue(&registry, now);
        let fresh = register(&registry, next_press, now).unwrap();
        assert!(fresh.try_start_with_clock(|| now));
        assert!(!permit.try_start_with_clock(|| now));
    }

    #[test]
    fn unknown_ids_are_never_accepted_or_persisted() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        for identifier in 0..4_096 {
            let unknown = token(identifier);
            assert!(register(&registry, unknown.clone(), now).is_none());
            cancel(&registry, unknown.clone(), now);
            assert!(register(&registry, unknown, now + Duration::from_secs(86_400)).is_none());
        }
        assert!(registry.state.lock().unwrap().entries.is_empty());
        let later = now + Duration::from_secs(86_400);
        let legitimate = issue(&registry, later);
        assert!(register(&registry, legitimate, later).is_some());
    }

    #[test]
    fn malformed_and_noncanonical_ids_are_unknown_no_ops() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let issued = issue(&registry, now);
        for identifier in [
            String::new(),
            "not-a-uuid".into(),
            "x".repeat(65_536),
            "00000000000000000000000000000000".into(),
            format!("{{{}}}", issued.id),
            format!("urn:uuid:{}", issued.id),
        ] {
            let unknown = DragIntent { id: identifier };
            assert!(register(&registry, unknown.clone(), now).is_none());
            cancel(&registry, unknown, now);
        }
        assert_eq!(status(&registry, &issued), Some(IntentStatus::Issued));
        assert_eq!(registry.state.lock().unwrap().entries.len(), 1);
        assert!(register(&registry, issued, now).is_some());
    }

    #[test]
    fn tokens_cannot_be_registered_or_cancelled_in_another_registry() {
        let owner = Arc::new(IntentRegistry::default());
        let other = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&owner, now);
        cancel(&other, intent.clone(), now);
        assert!(register(&other, intent.clone(), now).is_none());
        assert!(other.state.lock().unwrap().entries.is_empty());
        assert!(register(&owner, intent, now).is_some());
    }

    #[test]
    fn unregistered_issued_token_expires_at_exact_deadline() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        assert!(register(&registry, intent.clone(), now + MAX_START_DELAY).is_none());
        assert!(registry.state.lock().unwrap().entries.is_empty());
        assert!(register(&registry, intent, now + Duration::from_secs(86_400)).is_none());
        let fresh = issue(&registry, now + Duration::from_secs(86_400));
        assert!(register(&registry, fresh, now + Duration::from_secs(86_400)).is_some());
    }

    #[test]
    fn registration_cannot_restart_or_extend_the_issued_deadline() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let queued_until = now + Duration::from_millis(1_999);
        let permit = register(&registry, intent, queued_until).unwrap();
        assert!(permit.is_pending_with_clock(|| queued_until));
        assert!(!permit.is_pending_with_clock(|| now + MAX_START_DELAY));
        assert!(!permit.try_start_with_clock(|| now + MAX_START_DELAY));
    }

    #[test]
    fn pending_deadline_has_submillisecond_precision() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let permit = register(&registry, intent, now).unwrap();
        assert!(permit.is_pending_with_clock(|| now + MAX_START_DELAY - Duration::from_nanos(1)));
        assert!(!permit.try_start_with_clock(|| now + MAX_START_DELAY));
    }

    #[test]
    fn started_state_is_not_reversed_by_cancel_or_start_deadline() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let permit = register(&registry, intent.clone(), now).unwrap();
        assert!(permit.try_start_with_clock(|| now));
        cancel(&registry, intent.clone(), now);
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Started));
        assert!(!permit.is_pending_with_clock(|| now + Duration::from_secs(60)));
        assert!(!permit.try_start_with_clock(|| now + Duration::from_secs(60)));
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Started));
        cancel(&registry, intent.clone(), now + Duration::from_secs(60));
        assert!(register(&registry, intent, now + Duration::from_secs(60)).is_none());
    }

    #[test]
    fn duplicate_registration_is_rejected_in_every_consumed_state() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let pending = issue(&registry, now);
        let pending_permit = register(&registry, pending.clone(), now).unwrap();
        assert!(register(&registry, pending.clone(), now).is_none());
        assert!(pending_permit.try_start_with_clock(|| now));
        assert!(register(&registry, pending.clone(), now).is_none());
        drop(pending_permit);
        assert!(register(&registry, pending, now).is_none());
        let retired = issue(&registry, now);
        drop(register(&registry, retired.clone(), now).unwrap());
        assert!(register(&registry, retired, now).is_none());
        let cancelled = issue(&registry, now);
        cancel(&registry, cancelled.clone(), now);
        assert!(register(&registry, cancelled, now).is_none());
    }

    #[test]
    fn dropped_permit_is_retired_until_original_expiry_then_unknown() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        drop(register(&registry, intent.clone(), now).unwrap());
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Retired));
        assert!(
            register(
                &registry,
                intent.clone(),
                now + Duration::from_millis(1_999)
            )
            .is_none()
        );
        assert_eq!(registry.state.lock().unwrap().entries.len(), 1);
        assert!(register(&registry, intent.clone(), now + MAX_START_DELAY).is_none());
        assert!(registry.state.lock().unwrap().entries.is_empty());
        assert!(register(&registry, intent, now + Duration::from_secs(86_400)).is_none());
    }

    #[test]
    fn dropped_queue_closure_and_unwind_both_retire_tokens() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let abandoned = issue(&registry, now);
        let permit = register(&registry, abandoned.clone(), now).unwrap();
        let queued = move || permit.try_start_with_clock(|| now);
        drop(queued);
        assert_eq!(status(&registry, &abandoned), Some(IntentStatus::Retired));
        assert!(register(&registry, abandoned, now).is_none());
        let failed = issue(&registry, now);
        let unwind = std::panic::catch_unwind(|| {
            let _permit = register(&registry, failed.clone(), now).unwrap();
            panic!("injected preparation failure");
        });
        assert!(unwind.is_err());
        assert_eq!(status(&registry, &failed), Some(IntentStatus::Retired));
        assert!(register(&registry, failed, now).is_none());
        assert!(!registry.state.is_poisoned());
    }

    #[test]
    fn all_record_states_count_toward_capacity_without_eviction() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let mut intents = Vec::new();
        let mut permits = Vec::new();
        for index in 0..MAX_INTENTS {
            let intent = issue(&registry, now);
            match index % 5 {
                0 => {}
                1 => permits.push(register(&registry, intent.clone(), now).unwrap()),
                2 => {
                    let permit = register(&registry, intent.clone(), now).unwrap();
                    assert!(permit.try_start_with_clock(|| now));
                    permits.push(permit);
                }
                3 => cancel(&registry, intent.clone(), now),
                _ => drop(register(&registry, intent.clone(), now).unwrap()),
            }
            intents.push(intent);
        }
        assert_eq!(registry.state.lock().unwrap().entries.len(), MAX_INTENTS);
        assert!(registry.issue_with_sources(|| now, Uuid::new_v4).is_err());
        for (index, intent) in intents.iter().enumerate() {
            assert!(status(&registry, intent).is_some());
            if index % 5 == 0 {
                assert!(register(&registry, intent.clone(), now).is_some());
            } else {
                assert!(register(&registry, intent.clone(), now).is_none());
            }
        }
        assert!(registry.issue_with_sources(|| now, Uuid::new_v4).is_err());
        drop(permits);
        assert!(registry.issue_with_sources(|| now, Uuid::new_v4).is_err());
        let fresh = issue(&registry, now + MAX_START_DELAY);
        assert_eq!(registry.state.lock().unwrap().entries.len(), 1);
        assert!(register(&registry, fresh, now + MAX_START_DELAY).is_some());
        for intent in intents {
            assert!(register(&registry, intent, now + MAX_START_DELAY).is_none());
        }
    }

    #[test]
    fn full_registry_still_cancels_issued_and_pending_tokens() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let first = issue(&registry, now);
        let second = issue(&registry, now);
        let permit = register(&registry, second.clone(), now).unwrap();
        for _ in 2..MAX_INTENTS {
            issue(&registry, now);
        }
        cancel(&registry, first.clone(), now);
        cancel(&registry, second, now);
        cancel(&registry, token(42), now);
        assert!(!permit.try_start_with_clock(|| now));
        assert!(register(&registry, first, now).is_none());
        assert_eq!(registry.state.lock().unwrap().entries.len(), MAX_INTENTS);
    }

    #[test]
    fn repeated_cancel_does_not_extend_the_native_deadline() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        cancel(&registry, intent.clone(), now);
        cancel(
            &registry,
            intent.clone(),
            now + Duration::from_millis(1_999),
        );
        assert_eq!(registry.state.lock().unwrap().entries.len(), 1);
        cancel(&registry, intent.clone(), now + MAX_START_DELAY);
        assert!(registry.state.lock().unwrap().entries.is_empty());
        assert!(register(&registry, intent, now + MAX_START_DELAY).is_none());
    }

    #[test]
    fn every_terminal_and_unconsumed_token_remains_rejected_after_purge() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let issued = issue(&registry, now);
        let cancelled = issue(&registry, now);
        cancel(&registry, cancelled.clone(), now);
        let retired = issue(&registry, now);
        drop(register(&registry, retired.clone(), now).unwrap());
        let started = issue(&registry, now);
        let started_permit = register(&registry, started.clone(), now).unwrap();
        assert!(started_permit.try_start_with_clock(|| now));
        let expired_pending = issue(&registry, now);
        let pending_permit = register(&registry, expired_pending.clone(), now).unwrap();
        for seconds in [2, 10, 86_400] {
            let later = now + Duration::from_secs(seconds);
            let fresh = issue(&registry, later);
            assert!(
                register(&registry, fresh, later)
                    .unwrap()
                    .try_start_with_clock(|| later)
            );
            for original in [&issued, &cancelled, &retired, &started, &expired_pending] {
                assert!(register(&registry, original.clone(), later).is_none());
                cancel(&registry, original.clone(), later);
                assert!(register(&registry, original.clone(), later).is_none());
            }
            assert!(!pending_permit.try_start_with_clock(|| later));
        }
    }

    #[test]
    fn live_uuid_collision_fails_closed_without_replacing_the_entry() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let identifier = Uuid::parse_str(&intent.id).unwrap();
        let identity = Arc::clone(&registry.state.lock().unwrap().entries[&identifier].identity);
        assert!(registry.issue_with_sources(|| now, || identifier).is_err());
        assert!(Arc::ptr_eq(
            &registry.state.lock().unwrap().entries[&identifier].identity,
            &identity
        ));
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Issued));
        assert!(register(&registry, intent, now).is_some());
    }

    #[test]
    fn stale_pointer_identity_cannot_start_or_retire_a_replacement_entry() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let stale = register(&registry, intent.clone(), now).unwrap();
        {
            let mut state = registry.state.lock().unwrap();
            let entry = state.entries.get_mut(&stale.identifier).unwrap();
            entry.identity = Arc::new(());
            entry.status = IntentStatus::Issued;
        }
        let fresh = register(&registry, intent, now).unwrap();
        assert!(!stale.is_pending_with_clock(|| now));
        assert!(!stale.try_start_with_clock(|| now));
        drop(stale);
        assert!(fresh.try_start_with_clock(|| now));
    }

    #[test]
    fn poisoned_registry_rejects_all_operations_and_drop_never_panics() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let permit = register(&registry, intent.clone(), now).unwrap();
        let poison = std::panic::catch_unwind(|| {
            let _state = registry.state.lock().unwrap();
            panic!("injected state poison");
        });
        assert!(poison.is_err());
        assert!(registry.issue().is_err());
        assert!(registry.register(intent.clone()).is_err());
        assert!(registry.cancel(intent).is_err());
        assert!(!permit.is_pending());
        assert!(!permit.try_start());
        drop(permit);
    }

    #[test]
    fn clock_sampling_and_uuid_generation_happen_under_the_state_lock() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = registry
            .issue_with_sources(
                || {
                    assert!(registry.state.try_lock().is_err());
                    now
                },
                || {
                    assert!(registry.state.try_lock().is_err());
                    Uuid::new_v4()
                },
            )
            .unwrap();
        let permit = registry
            .register_with_clock(intent.clone(), || {
                assert!(registry.state.try_lock().is_err());
                now
            })
            .unwrap()
            .unwrap();
        assert!(permit.is_pending_with_clock(|| {
            assert!(registry.state.try_lock().is_err());
            now
        }));
        assert!(permit.try_start_with_clock(|| {
            assert!(registry.state.try_lock().is_err());
            now
        }));
        registry
            .cancel_with_clock(intent, || {
                assert!(registry.state.try_lock().is_err());
                now
            })
            .unwrap();
    }

    #[test]
    fn concurrent_issue_never_exceeds_capacity_or_reuses_a_uuid() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let barrier = std::sync::Barrier::new(8);
        let intents = std::thread::scope(|scope| {
            let handles = (0..8)
                .map(|_| {
                    scope.spawn(|| {
                        barrier.wait();
                        (0..16)
                            .filter_map(|_| registry.issue_with_sources(|| now, Uuid::new_v4).ok())
                            .collect::<Vec<_>>()
                    })
                })
                .collect::<Vec<_>>();
            handles
                .into_iter()
                .flat_map(|handle| handle.join().unwrap())
                .collect::<Vec<_>>()
        });
        assert_eq!(intents.len(), MAX_INTENTS);
        let unique = intents
            .iter()
            .map(|intent| intent.id.as_str())
            .collect::<std::collections::HashSet<_>>();
        assert_eq!(unique.len(), MAX_INTENTS);
        assert_eq!(registry.state.lock().unwrap().entries.len(), MAX_INTENTS);
    }

    #[test]
    fn concurrent_registration_and_start_each_have_one_winner() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let barrier = std::sync::Barrier::new(8);
        let mut permits = std::thread::scope(|scope| {
            let handles = (0..8)
                .map(|_| {
                    scope.spawn(|| {
                        barrier.wait();
                        register(&registry, intent.clone(), now)
                    })
                })
                .collect::<Vec<_>>();
            handles
                .into_iter()
                .filter_map(|handle| handle.join().unwrap())
                .collect::<Vec<_>>()
        });
        assert_eq!(permits.len(), 1);
        let permit = permits.pop().unwrap();
        let winners = std::thread::scope(|scope| {
            let handles = (0..8)
                .map(|_| {
                    scope.spawn(|| {
                        barrier.wait();
                        permit.try_start_with_clock(|| now)
                    })
                })
                .collect::<Vec<_>>();
            handles
                .into_iter()
                .map(|handle| usize::from(handle.join().unwrap()))
                .sum::<usize>()
        });
        assert_eq!(winners, 1);
    }

    #[test]
    fn racing_cancel_and_register_leave_no_startable_token() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let barrier = std::sync::Barrier::new(2);
        let permit = std::thread::scope(|scope| {
            let registrar = scope.spawn(|| {
                barrier.wait();
                register(&registry, intent.clone(), now)
            });
            let canceller = scope.spawn(|| {
                barrier.wait();
                cancel(&registry, intent.clone(), now);
            });
            canceller.join().unwrap();
            registrar.join().unwrap()
        });
        assert_eq!(status(&registry, &intent), Some(IntentStatus::Cancelled));
        if let Some(permit) = permit {
            assert!(!permit.try_start_with_clock(|| now));
        }
        assert!(register(&registry, intent, now).is_none());
    }

    #[test]
    fn racing_cancel_and_start_preserve_the_winning_transition() {
        let registry = Arc::new(IntentRegistry::default());
        let now = Instant::now();
        let intent = issue(&registry, now);
        let permit = register(&registry, intent.clone(), now).unwrap();
        let barrier = std::sync::Barrier::new(2);
        let started = std::thread::scope(|scope| {
            let starter = scope.spawn(|| {
                barrier.wait();
                permit.try_start_with_clock(|| now)
            });
            let canceller = scope.spawn(|| {
                barrier.wait();
                cancel(&registry, intent.clone(), now);
            });
            canceller.join().unwrap();
            starter.join().unwrap()
        });
        assert_eq!(
            status(&registry, &intent),
            Some(if started {
                IntentStatus::Started
            } else {
                IntentStatus::Cancelled
            })
        );
        assert!(!permit.try_start_with_clock(|| now));
    }

    #[test]
    fn public_api_issues_without_arc_and_registry_permits_are_thread_safe() {
        fn assert_send_sync<Value: Send + Sync>() {}
        assert_send_sync::<IntentRegistry>();
        assert_send_sync::<IntentPermit>();
        let registry = IntentRegistry::default();
        let intent = registry.issue().unwrap();
        let registry = Arc::new(registry);
        let permit = registry.register(intent.clone()).unwrap().unwrap();
        assert!(permit.is_pending());
        registry.cancel(intent.clone()).unwrap();
        assert!(!permit.try_start());
        assert!(registry.register(intent).unwrap().is_none());
    }

    #[test]
    fn wire_contract_contains_only_id_and_rejects_additional_fields() {
        let intent = token(42);
        let value = serde_json::to_value(intent.clone()).unwrap();
        assert_eq!(value, serde_json::json!({"id": intent.id}));
        let decoded: DragIntent = serde_json::from_value(value.clone()).unwrap();
        assert_eq!(decoded.id, intent.id);
        let mut extra = value;
        extra["deadline"] = 2_000.into();
        assert!(serde_json::from_value::<DragIntent>(extra).is_err());
        for value in [
            serde_json::json!({}),
            serde_json::json!({"id": 42}),
            serde_json::json!({"id": intent.id, "extra": true}),
        ] {
            assert!(serde_json::from_value::<DragIntent>(value).is_err());
        }
    }
}
