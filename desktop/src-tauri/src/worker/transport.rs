use super::scheduling::DeliveryOutcome;
use super::{make_request, read_response, validate_response};
use crate::error::PublicError;
use parking_lot::Mutex;
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    fmt,
    io::{BufRead, Write},
    sync::{Arc, mpsc},
    time::Duration,
};

const MAX_IN_FLIGHT: usize = 64;
const MAX_CONTROL_IN_FLIGHT: usize = 8;
type Response = Result<Value, String>;
type Waiter = mpsc::SyncSender<Response>;

#[derive(Debug, Default)]
struct Pending {
    requests: HashMap<String, Option<Waiter>>,
    reserved: HashSet<String>,
    outcomes: HashMap<String, Arc<DeliveryOutcome>>,
    terminal: Option<String>,
}

pub(super) struct Router {
    pending: Mutex<Pending>,
    on_failure: Box<dyn Fn(&str) + Send + Sync>,
}

impl fmt::Debug for Router {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("Router")
            .field("pending", &self.pending)
            .finish_non_exhaustive()
    }
}

impl Router {
    #[cfg(test)]
    fn register(&self, id: &str) -> Result<mpsc::Receiver<Response>, String> {
        self.register_class(id, false)
    }

    fn register_class(&self, id: &str, reserved: bool) -> Result<mpsc::Receiver<Response>, String> {
        let mut pending = self.pending.lock();
        if let Some(error) = &pending.terminal {
            return Err(error.clone());
        }
        if pending.requests.contains_key(id) {
            return Err("Duplicate AI worker request ID".into());
        }
        let (count, maximum) = if reserved {
            (pending.reserved.len(), MAX_CONTROL_IN_FLIGHT)
        } else {
            (
                pending.requests.len() - pending.reserved.len(),
                MAX_IN_FLIGHT,
            )
        };
        if count >= maximum {
            return Err(format!(
                "AI worker capacity reached ({maximum} outstanding {} requests)",
                if reserved { "reserved" } else { "business" }
            ));
        }
        let (sender, receiver) = mpsc::sync_channel(1);
        pending.requests.insert(id.to_owned(), Some(sender));
        if reserved {
            pending.reserved.insert(id.to_owned());
        }
        Ok(receiver)
    }

    pub(super) fn check_alive(&self) -> Result<(), String> {
        match &self.pending.lock().terminal {
            Some(error) => Err(error.clone()),
            None => Ok(()),
        }
    }

    pub(super) fn fail(&self, error: String) {
        let requests = {
            let mut pending = self.pending.lock();
            if pending.terminal.is_some() {
                return;
            }
            for outcome in pending.outcomes.values() {
                outcome.seal();
            }
            pending.outcomes.clear();
            pending.terminal = Some(error.clone());
            pending.reserved.clear();
            std::mem::take(&mut pending.requests)
        };
        for sender in requests.into_values().flatten() {
            let _ = sender.try_send(Err(error.clone()));
        }
        (self.on_failure)(&error);
    }

    pub(super) fn deliver(&self, line: &str) -> Result<(), String> {
        let result = (|| {
            let response = validate_response(line)?;
            let id = response["id"]
                .as_str()
                .ok_or("AI worker response ID is missing")?;
            let mut pending = self.pending.lock();
            if let Some(error) = &pending.terminal {
                return Err(error.clone());
            }
            if !pending.requests.contains_key(id) {
                return Err("Unknown or duplicate AI worker response ID".into());
            }
            if let Some(outcome) = pending.outcomes.remove(id) {
                outcome.record_response(&response);
            }
            let sender = pending
                .requests
                .remove(id)
                .ok_or("Unknown or duplicate AI worker response ID")?;
            pending.reserved.remove(id);
            if let Some(sender) = sender {
                let _ = sender.try_send(Ok(response));
            }
            Ok(())
        })();
        if let Err(error) = &result {
            self.fail(error.clone());
        }
        result
    }

    fn wait(&self, id: &str, receiver: mpsc::Receiver<Response>, timeout: Duration) -> Response {
        match receiver.recv_timeout(timeout) {
            Ok(response) => response,
            Err(mpsc::RecvTimeoutError::Timeout) => {
                {
                    let mut pending = self.pending.lock();
                    if let Some(outcome) = pending.outcomes.get(id) {
                        outcome.seal();
                    }
                    if let Some(sender) = pending.requests.get_mut(id) {
                        *sender = None;
                    }
                }
                receiver
                    .try_recv()
                    .unwrap_or_else(|_| Err("AI worker did not respond: timed out".into()))
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => Err(self
                .check_alive()
                .err()
                .unwrap_or_else(|| "AI worker response waiter disconnected".into())),
        }
    }
}

#[derive(Debug)]
pub(super) struct Transport<Input> {
    input: Mutex<Input>,
    pub(super) router: Arc<Router>,
}

impl<Input: Write> Transport<Input> {
    #[cfg(test)]
    pub(super) fn new(input: Input, on_failure: impl Fn() + Send + Sync + 'static) -> Self {
        Self::new_with_failure_reason(input, move |_| on_failure())
    }

    pub(super) fn new_with_failure_reason(
        input: Input,
        on_failure: impl Fn(&str) + Send + Sync + 'static,
    ) -> Self {
        Self {
            input: Mutex::new(input),
            router: Arc::new(Router {
                pending: Mutex::new(Pending::default()),
                on_failure: Box::new(on_failure),
            }),
        }
    }

    pub(super) fn request(&self, id: &str, request: &str, timeout: Duration) -> Response {
        self.request_checked(id, request, timeout, || Ok(None))
            .map_err(|error| error.message)
    }

    pub(super) fn request_checked(
        &self,
        id: &str,
        request: &str,
        timeout: Duration,
        admit: impl FnOnce() -> Result<Option<Arc<DeliveryOutcome>>, PublicError>,
    ) -> Result<Value, PublicError> {
        let reserved = serde_json::from_str::<Value>(request)
            .ok()
            .is_some_and(|frame| {
                matches!(
                    frame["method"].as_str(),
                    Some("worker_capabilities" | "cancel_request")
                )
            });
        let receiver = self
            .router
            .register_class(id, reserved)
            .map_err(PublicError::operation)?;
        let written = {
            let mut input = self.input.lock();
            self.router.check_alive().map_err(PublicError::operation)?;
            match admit() {
                Ok(Some(outcome)) => {
                    let mut pending = self.router.pending.lock();
                    if let Some(error) = &pending.terminal {
                        outcome.seal();
                        return Err(PublicError::operation(error.clone()));
                    }
                    pending.outcomes.insert(id.to_owned(), outcome);
                }
                Ok(None) => {}
                Err(error) => {
                    let mut pending = self.router.pending.lock();
                    pending.requests.remove(id);
                    pending.reserved.remove(id);
                    return Err(error);
                }
            }
            input
                .write_all(format!("{request}\n").as_bytes())
                .and_then(|()| input.flush())
                .map_err(|error| format!("AI worker request write failed: {error}"))
        };
        if let Err(error) = written {
            self.router.fail(error.clone());
            return Err(PublicError::operation(error));
        }
        self.router
            .wait(id, receiver, timeout)
            .map_err(PublicError::operation)
    }

    pub(super) fn handshake(&self, timeout: Duration) -> Result<(), String> {
        let (id, request) = make_request("worker_capabilities", json!({}))?;
        let response = self.request(&id, &request, timeout)?;
        let result = &response["result"];
        let required_lanes = [
            "query",
            "media",
            "maintenance",
            "status",
            "control",
            "thumbnail",
            "audition",
        ];
        if response.get("error").is_some()
            || result["multiplexVersion"] != 2
            || result["schedulingVersion"] != 1
            || result["schedulingOwnerVersion"] != 1
            || result["maxInFlight"] != MAX_IN_FLIGHT
            || result["maxControlInFlight"] != MAX_CONTROL_IN_FLIGHT
            || !result["lanes"].as_array().is_some_and(|lanes| {
                lanes.len() == required_lanes.len()
                    && required_lanes
                        .iter()
                        .all(|lane| lanes.iter().any(|value| value == lane))
            })
        {
            return Err("AI worker multiplex compatibility handshake failed; matching worker package required".into());
        }
        self.router.check_alive()
    }
}

pub(super) fn read_responses(reader: &mut impl BufRead, router: &Router) {
    loop {
        match read_response(reader) {
            Ok(Some(line)) => {
                if router.deliver(&line).is_err() {
                    return;
                }
            }
            Ok(None) => {
                router.fail("AI worker response stream closed (EOF)".into());
                return;
            }
            Err(error) => {
                router.fail(error);
                return;
            }
        }
    }
}

#[cfg(test)]
mod tests;
