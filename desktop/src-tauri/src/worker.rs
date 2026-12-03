use std::{
    collections::VecDeque,
    fs::OpenOptions,
    io::{BufRead, BufReader},
    process::{Child, ChildStdin, Command, Stdio},
    sync::Arc,
    time::{Duration, Instant},
};

#[cfg(any(test, not(feature = "portable-distribution")))]
use std::path::Path;
#[cfg(not(feature = "portable-distribution"))]
use std::path::PathBuf;

use parking_lot::{Condvar, Mutex};
use serde_json::{Value, json};

use crate::{error::PublicError, portable::PortableLayout};

mod health;
mod lifecycle;
mod minidump;
mod scheduling;
mod transport;

pub use scheduling::{CancellationReceipt, CancellationStatus, RequestScheduling, RequestScope};

#[derive(Debug, Clone)]
pub struct WorkerHost(Arc<SharedHost>);

#[derive(Debug, Default)]
struct SharedHost {
    state: Mutex<HostState>,
    changed: Condvar,
}

const MAX_REQUEST_BYTES: usize = 1_048_576;
const MAX_RESPONSE_BYTES: usize = 8_388_608;

#[derive(Debug, Default)]
struct HostState {
    reservations: scheduling::Reservations,
    worker: Option<Worker>,
    starting: bool,
    starts: VecDeque<Instant>,
    owner: Option<crate::ownership::DesktopOwner>,
    last_failure: Option<PublicError>,
}

impl HostState {
    fn reserve_start(&mut self, instant: Instant) -> Result<(), String> {
        while self
            .starts
            .front()
            .is_some_and(|started| instant.duration_since(*started) >= Duration::from_secs(60))
        {
            self.starts.pop_front();
        }
        if self.starts.len() >= 3 {
            return Err("AI 后台启动尝试已达上限；请稍后重试（每分钟最多 3 次启动）".into());
        }
        self.starts.push_back(instant);
        Ok(())
    }
}

#[derive(Debug)]
struct Worker {
    process: Arc<Mutex<WorkerProcess>>,
    connection: Arc<transport::Transport<ChildStdin>>,
}

#[derive(Debug)]
struct WorkerProcess {
    #[cfg(windows)]
    _tree: crate::worker_tree::WorkerTree,
    child: Child,
    lifecycle: Option<Arc<lifecycle::LifecycleLog>>,
    terminated: bool,
}

fn read_response(reader: &mut impl BufRead) -> Result<Option<String>, String> {
    let mut bytes = Vec::new();
    loop {
        let available = reader.fill_buf().map_err(|error| error.to_string())?;
        if available.is_empty() {
            return if bytes.is_empty() {
                Ok(None)
            } else {
                Err("AI worker response was truncated".into())
            };
        }
        let boundary = available.iter().position(|byte| *byte == b'\n');
        let count = boundary.map_or(available.len(), |position| position + 1);
        if bytes.len() + count > MAX_RESPONSE_BYTES {
            return Err("AI worker response exceeds 8 MiB limit".into());
        }
        bytes.extend_from_slice(&available[..count]);
        reader.consume(count);
        if boundary.is_some() {
            return String::from_utf8(bytes)
                .map(Some)
                .map_err(|error| error.to_string());
        }
    }
}

fn validate_response(line: &str) -> Result<Value, String> {
    let response: Value = serde_json::from_str(line).map_err(|error| {
        let prefix: String = line.chars().take(160).collect();
        format!("Invalid worker JSON: {error}; prefix={prefix:?}")
    })?;
    if !response["id"]
        .as_str()
        .is_some_and(|id| !id.is_empty() && id.len() <= 128)
        || response["version"] != 1
        || !response.is_object()
        || response.get("result").is_some() == response.get("error").is_some()
        || response
            .get("error")
            .is_some_and(|error| !error["message"].is_string() || !error["code"].is_string())
    {
        return Err("AI worker protocol mismatch".into());
    }
    Ok(response)
}

fn make_request(method: &str, params: Value) -> Result<(String, String), String> {
    make_scheduled_request(method, params, None).map_err(|error| error.message)
}

fn make_scheduled_request(
    method: &str,
    params: Value,
    scheduling: Option<RequestScheduling>,
) -> Result<(String, String), PublicError> {
    if method.is_empty() || method.len() > 80 || !params.is_object() {
        return Err(PublicError::operation(
            "Invalid worker method or parameters",
        ));
    }
    if method != "cancel_request"
        && ["scheduling", "scope", "generation", "owner"]
            .iter()
            .any(|field| params.get(field).is_some())
    {
        return Err(PublicError::operation(
            "Scheduling fields must not appear in worker parameters",
        ));
    }
    let id = uuid::Uuid::new_v4().to_string();
    let mut frame = json!({"version": 1, "id": id, "method": method, "params": params});
    if let Some(scheduling) = scheduling {
        scheduling.validate_method(method)?;
        frame["scheduling"] = json!(scheduling);
    }
    let serialized = frame.to_string();
    if serialized.len() + 1 > MAX_REQUEST_BYTES {
        return Err(PublicError::operation("Worker request exceeds 1 MiB limit"));
    }
    if matches!(method, "cancel_request" | "worker_capabilities") && serialized.len() + 1 > 4096 {
        return Err(PublicError::operation(
            "Worker control request exceeds 4096 byte limit",
        ));
    }
    Ok((id, serialized))
}

fn public_result(response: Value) -> Result<Value, PublicError> {
    if response.get("error").is_some() {
        return Err(PublicError::worker(
            response["error"]["code"].as_str().unwrap_or(""),
            response["error"]["message"]
                .as_str()
                .unwrap_or("Worker operation failed"),
        ));
    }
    Ok(response["result"].clone())
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.connection
            .router
            .fail("AI worker owner dropped (shutdown or connection replacement)".into());
        self.process.lock().terminate();
    }
}

impl WorkerProcess {
    fn terminate(&mut self) {
        if self.terminated {
            return;
        }
        self.terminated = true;
        let before = self.child.try_wait();
        let (status_before, inspect_error) = match before {
            Ok(status) => (status, None),
            Err(error) => (None, Some(error.to_string())),
        };
        let kill_error = if status_before.is_none() {
            self.child.kill().err().map(|error| error.to_string())
        } else {
            None
        };
        let after = self.child.wait();
        if let Some(log) = &self.lifecycle {
            let (status_after, wait_error) = match after {
                Ok(status) => (Some(status), None),
                Err(error) => (None, Some(error.to_string())),
            };
            log.record(self.child.id(), "terminated", json!({
                "statusBefore": lifecycle::exit_status(status_before), "inspectError": inspect_error,
                "killAttempted": status_before.is_none(), "killError": kill_error,
                "statusAfter": lifecycle::exit_status(status_after), "waitError": wait_error}));
        }
    }
}

impl Drop for WorkerProcess {
    fn drop(&mut self) {
        self.terminate();
    }
}

#[cfg(not(feature = "portable-distribution"))]
fn development_root(executable: &Path) -> Option<PathBuf> {
    executable
        .ancestors()
        .find(|root| root.join("src/sfx_model_kit/desktop_worker.py").is_file())
        .map(Path::to_path_buf)
}

impl Worker {
    fn start(layout: &PortableLayout, session: &str) -> Result<Self, String> {
        let (mut command, models) = health::command(layout).map_err(|error| error.message)?;
        let temporary = layout.data_root.join("cache/temp");
        std::fs::create_dir_all(&temporary).map_err(|error| error.to_string())?;
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(layout.log_root.join("worker.log"))
            .map_err(|error| error.to_string())?;
        command
            .arg("--data")
            .arg(&layout.data_root)
            .arg("--models")
            .arg(&models)
            .arg("--desktop-session")
            .arg(session)
            .env("SFX_MODEL_ROOT", &models)
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .env("TEMP", &temporary)
            .env("TMP", &temporary)
            .env("OMP_NUM_THREADS", "4")
            .env("OPENBLAS_NUM_THREADS", "4")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(log));
        let lifecycle = Arc::new(lifecycle::LifecycleLog::open(
            &layout.log_root.join("worker-lifecycle.jsonl"),
            session,
        )?);
        Self::spawn_logged(command, Some(lifecycle))
    }

    #[cfg(test)]
    fn spawn(command: Command) -> Result<Self, String> {
        Self::spawn_logged(command, None)
    }

    fn spawn_logged(
        mut command: Command,
        lifecycle: Option<Arc<lifecycle::LifecycleLog>>,
    ) -> Result<Self, String> {
        command.stdin(Stdio::piped()).stdout(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        let mut child = command.spawn().map_err(|error| error.to_string())?;
        if let Some(log) = &lifecycle {
            log.record(child.id(), "spawned", json!({}));
        }
        #[cfg(windows)]
        let tree = match crate::worker_tree::WorkerTree::attach(&child) {
            Ok(tree) => tree,
            Err(error) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!("Cannot isolate AI worker process tree: {error}"));
            }
        };
        let mut process = WorkerProcess {
            #[cfg(windows)]
            _tree: tree,
            child,
            lifecycle,
            terminated: false,
        };
        let input = process.child.stdin.take().ok_or("Worker stdin missing")?;
        let stdout = process.child.stdout.take().ok_or("Worker stdout missing")?;
        let process = Arc::new(Mutex::new(process));
        let failed_process = process.clone();
        let connection = Arc::new(transport::Transport::new_with_failure_reason(
            input,
            move |reason| {
                let mut process = failed_process.lock();
                if let Some(log) = process.lifecycle.clone() {
                    log.record(
                        process.child.id(),
                        "connection_failed",
                        json!({"reason": reason.chars().take(1024).collect::<String>()}),
                    );
                    if reason == "AI worker response stream closed (EOF)" {
                        log.capture_dump(&mut process.child, reason);
                    }
                }
                process.terminate();
            },
        ));
        let router = connection.router.clone();
        std::thread::Builder::new()
            .name("sfx-worker-response-reader".into())
            .spawn(move || transport::read_responses(&mut BufReader::new(stdout), &router))
            .map_err(|error| error.to_string())?;
        let worker = Self {
            process,
            connection,
        };
        worker.connection.handshake(Duration::from_secs(120))?;
        {
            let process = worker.process.lock();
            if let Some(log) = &process.lifecycle {
                log.record(process.child.id(), "ready", json!({}));
            }
        }
        Ok(worker)
    }
}

impl WorkerHost {
    pub fn reserve_worker_request(
        &self,
        scope: RequestScope,
    ) -> Result<RequestScheduling, PublicError> {
        self.0.state.lock().reservations.reserve(scope)
    }

    pub fn reserve_owned(
        &self,
        scope: RequestScope,
        owner: Option<String>,
    ) -> Result<RequestScheduling, PublicError> {
        self.0.state.lock().reservations.reserve_owned(scope, owner)
    }

    pub fn cancel_worker_request(
        &self,
        scheduling: RequestScheduling,
    ) -> Result<CancellationReceipt, PublicError> {
        let connection = {
            let mut host = self.0.state.lock();
            host.reservations.cancel(&scheduling)?;
            host.worker
                .as_ref()
                .filter(|worker| worker.connection.router.check_alive().is_ok())
                .map(|worker| worker.connection.clone())
        };
        let Some(connection) = connection else {
            return Ok(CancellationReceipt {
                scope: scheduling.scope,
                generation: scheduling.generation,
                status: CancellationStatus::NotFound,
                owner: scheduling.owner,
            });
        };
        let (id, request) =
            make_request("cancel_request", json!(scheduling)).map_err(PublicError::operation)?;
        let result = public_result(
            connection
                .request(&id, &request, Duration::from_secs(30))
                .map_err(PublicError::operation)?,
        )?;
        CancellationReceipt::from_response(result, &scheduling)
    }

    pub fn request_scheduled(
        &self,
        layout: &PortableLayout,
        method: &str,
        params: Value,
        scheduling: Option<RequestScheduling>,
    ) -> Result<Value, PublicError> {
        if method == "cancel_request" && scheduling.is_none() {
            let cancellation = serde_json::from_value(params).map_err(|error| {
                PublicError::operation(format!("Invalid worker cancellation: {error}"))
            })?;
            return serde_json::to_value(self.cancel_worker_request(cancellation)?)
                .map_err(|error| PublicError::operation(error.to_string()));
        }
        self.request_using(method, params, scheduling, || self.connection(layout))
    }

    fn request_using<Input: std::io::Write>(
        &self,
        method: &str,
        params: Value,
        scheduling: Option<RequestScheduling>,
        connect: impl FnOnce() -> Result<Arc<transport::Transport<Input>>, PublicError>,
    ) -> Result<Value, PublicError> {
        let (id, request) = make_scheduled_request(method, params, scheduling.clone())?;
        if let Some(scheduling) = &scheduling {
            self.0.state.lock().reservations.validate(scheduling)?;
        }
        let connection = connect()?;
        let seconds = if method == "import_index" { 900 } else { 240 };
        let mut admitted = false;
        let response =
            connection.request_checked(&id, &request, Duration::from_secs(seconds), || {
                if let Some(scheduling) = &scheduling {
                    let outcome = self.0.state.lock().reservations.admit(scheduling)?;
                    admitted = true;
                    return Ok(Some(outcome));
                }
                Ok(None)
            });
        if admitted {
            self.0
                .state
                .lock()
                .reservations
                .finish(scheduling.as_ref().unwrap());
        }
        let response = response.map_err(|error| {
            if error.code == "operation_failed" && connection.router.check_alive().is_err() {
                let failure = health::failure(
                    "worker_disconnected",
                    format!("AI 后台连接已中断：{}", error.message),
                    true,
                );
                self.0.state.lock().last_failure = Some(failure.clone());
                failure
            } else {
                error
            }
        })?;
        public_result(response)
    }

    pub fn new(owner: crate::ownership::DesktopOwner) -> Self {
        Self(Arc::new(SharedHost {
            state: Mutex::new(HostState {
                owner: Some(owner),
                ..HostState::default()
            }),
            changed: Condvar::new(),
        }))
    }

    pub fn prestart(&self, layout: &PortableLayout) -> Result<(), String> {
        self.connection(layout)
            .map(|_| ())
            .map_err(|error| error.message)
    }

    fn connection(
        &self,
        layout: &PortableLayout,
    ) -> Result<Arc<transport::Transport<ChildStdin>>, PublicError> {
        let (stale, session) = {
            let mut host = self.0.state.lock();
            loop {
                if host.starting {
                    self.0.changed.wait(&mut host);
                    continue;
                }
                if let Some(worker) = &host.worker {
                    match worker.connection.router.check_alive() {
                        Ok(()) => return Ok(worker.connection.clone()),
                        Err(reason) => {
                            host.last_failure = Some(health::failure(
                                "worker_disconnected",
                                format!("AI 后台连接已中断：{reason}"),
                                true,
                            ));
                        }
                    }
                    host.reservations.seal_pending();
                }
                if let Err(error) = health::command(layout) {
                    host.last_failure = Some(error.clone());
                    return Err(error);
                }
                if let Err(message) = host.reserve_start(Instant::now()) {
                    let cause = host
                        .last_failure
                        .as_ref()
                        .map(|failure| failure.message.as_str())
                        .unwrap_or("未记录失败原因");
                    return Err(health::failure(
                        "worker_restart_limited",
                        format!("{message}。最近原因：{cause}"),
                        true,
                    ));
                }
                let session = host
                    .owner
                    .as_ref()
                    .ok_or_else(|| PublicError::operation("Desktop ownership is missing"))?
                    .session
                    .clone();
                host.starting = true;
                break (host.worker.take(), session);
            }
        };
        drop(stale);
        let started = Worker::start(layout, &session);
        let mut host = self.0.state.lock();
        host.starting = false;
        let result = match started {
            Ok(worker) => {
                let connection = worker.connection.clone();
                host.worker = Some(worker);
                Ok(connection)
            }
            Err(error) => {
                let failure = health::command(layout).err().unwrap_or_else(|| {
                    health::failure(
                        "worker_start_failed",
                        format!("AI 后台未能启动或完成握手：{error}"),
                        true,
                    )
                });
                host.last_failure = Some(failure.clone());
                Err(failure)
            }
        };
        self.0.changed.notify_all();
        result
    }

    pub fn request(
        &self,
        layout: &PortableLayout,
        method: &str,
        params: Value,
    ) -> Result<Value, String> {
        self.request_scheduled(layout, method, params, None)
            .map_err(|error| error.message)
    }
}

#[cfg(test)]
mod multiplex_tests;

#[cfg(test)]
mod cancellation_tests;

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[cfg(feature = "portable-distribution")]
    #[test]
    fn portable_worker_never_falls_back_to_development_python() {
        let directory = tempfile::tempdir().unwrap();
        for relative in [
            "src/sfx_model_kit/desktop_worker.py",
            ".venv/Scripts/python.exe",
        ] {
            let path = directory.path().join(relative);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(path, b"never execute").unwrap();
        }
        let layout =
            crate::portable::resolve_layout(&directory.path().join("desktop.exe"), None).unwrap();
        let error = Worker::start(&layout, "test").unwrap_err();
        assert!(error.contains("sfx-worker.exe"), "{error}");
        assert!(!layout.data_root.exists());
    }

    #[test]
    fn response_reader_rejects_oversized_partial_and_invalid_utf8_frames() {
        assert!(read_response(&mut Cursor::new(vec![b'x'; MAX_RESPONSE_BYTES + 1])).is_err());
        assert!(read_response(&mut Cursor::new(b"{\"partial\":1}")).is_err());
        assert!(read_response(&mut Cursor::new([255, b'\n'])).is_err());
        let mut reader = Cursor::new(b"first\nsecond\n");
        assert_eq!(
            read_response(&mut reader).unwrap().as_deref(),
            Some("first\n")
        );
        assert_eq!(
            read_response(&mut reader).unwrap().as_deref(),
            Some("second\n")
        );
        assert!(read_response(&mut reader).unwrap().is_none());
    }

    #[test]
    fn response_envelope_requires_string_id_and_one_payload() {
        for invalid in [
            json!({"version":1,"id":null,"result":{}}),
            json!({"version":true,"id":"id","result":{}}),
            json!({"version":1,"id":"id"}),
            json!({"version":1,"id":"id","result":{},"error":{}}),
            json!({"version":1,"id":"id","error":"oops"}),
        ] {
            assert!(validate_response(&invalid.to_string()).is_err());
        }
        assert!(
            validate_response(&json!({"version":1,"id":"id","result":null}).to_string()).is_ok()
        );
        assert!(validate_response(&json!({"version":1,"id":"id","error":{"code":"ValueError","message":"invalid input"}}).to_string()).is_ok());
    }

    #[test]
    fn requests_are_bounded_before_start_or_write() {
        assert!(make_request("health", json!([])).is_err());
        assert!(make_request("", json!({})).is_err());
        assert!(
            make_request(
                "search",
                json!({"query":"中".repeat(MAX_REQUEST_BYTES / 2)})
            )
            .is_err()
        );
        let (id, payload) = make_request("search", json!({"query":"风声"})).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&payload).unwrap()["id"], id);
    }

    #[test]
    fn scheduling_fields_cannot_leak_into_business_parameters() {
        for params in [
            json!({"scope":"search"}),
            json!({"generation":1}),
            json!({"scheduling":{"scope":"search","generation":1}}),
        ] {
            assert!(make_request("search", params).is_err());
        }
    }

    #[test]
    fn restart_budget_expires_after_sixty_seconds() {
        let mut host = HostState::default();
        let start = Instant::now();
        for seconds in [0, 1, 2] {
            assert!(
                host.reserve_start(start + Duration::from_secs(seconds))
                    .is_ok()
            );
        }
        assert!(host.reserve_start(start + Duration::from_secs(59)).is_err());
        assert!(host.reserve_start(start + Duration::from_secs(60)).is_ok());
        assert!(host.reserve_start(start + Duration::from_secs(60)).is_err());
    }

    #[test]
    fn missing_runtime_retains_its_reason_without_charging_restart_budget() {
        let directory = tempfile::tempdir().unwrap();
        let layout =
            crate::portable::resolve_layout(&directory.path().join("desktop.exe"), None).unwrap();
        let host =
            WorkerHost::new(crate::ownership::DesktopOwner::acquire(&layout.data_root).unwrap());
        for _ in 0..4 {
            let error = host
                .request_scheduled(&layout, "health", json!({}), None)
                .unwrap_err();
            assert_eq!(error.code, "worker_runtime_missing", "{}", error.message);
            assert!(!error.message.contains(&directory.path().to_string_lossy().to_string()));
        }
        assert!(host.0.state.lock().starts.is_empty());
    }

    #[test]
    fn failed_starts_keep_the_original_cause_after_rate_limiting() {
        let directory = tempfile::tempdir().unwrap();
        let layout =
            crate::portable::resolve_layout(&directory.path().join("desktop.exe"), None).unwrap();
        std::fs::create_dir_all(layout.resource_root.join("worker")).unwrap();
        std::fs::write(
            layout.resource_root.join("worker/sfx-worker.exe"),
            b"invalid executable fixture",
        )
        .unwrap();
        crate::portable::initialize_layout(&layout).unwrap();
        let host =
            WorkerHost::new(crate::ownership::DesktopOwner::acquire(&layout.data_root).unwrap());
        for _ in 0..3 {
            assert_eq!(
                host.request_scheduled(&layout, "health", json!({}), None)
                    .unwrap_err()
                    .code,
                "worker_start_failed"
            );
        }
        let original = host.0.state.lock().last_failure.clone().unwrap();
        let limited = host
            .request_scheduled(&layout, "health", json!({}), None)
            .unwrap_err();
        assert_eq!(limited.code, "worker_restart_limited");
        assert!(limited.message.contains(&original.message));
        assert_eq!(
            host.0.state.lock().last_failure.as_ref().unwrap().code,
            "worker_start_failed"
        );
    }

    #[test]
    fn closed_transport_is_distinct_from_a_worker_application_error() {
        let host = WorkerHost(Arc::new(SharedHost::default()));
        let connection = Arc::new(transport::Transport::new(Vec::<u8>::new(), || {}));
        connection.router.fail("fixture EOF".into());
        let error = host
            .request_using("health", json!({}), None, || Ok(connection))
            .unwrap_err();
        assert_eq!(error.code, "worker_disconnected");
        assert_eq!(
            host.0.state.lock().last_failure.as_ref().unwrap().code,
            "worker_disconnected"
        );
    }

    #[cfg(not(feature = "portable-distribution"))]
    #[test]
    fn missing_development_python_is_checked_before_charging_a_start() {
        let directory = tempfile::tempdir().unwrap();
        let source = directory.path().join("src/sfx_model_kit");
        std::fs::create_dir_all(&source).unwrap();
        std::fs::write(source.join("desktop_worker.py"), b"# not executed").unwrap();
        let layout = crate::portable::resolve_layout(&directory.path().join("desktop.exe"), None).unwrap();
        let host = WorkerHost::new(crate::ownership::DesktopOwner::acquire(&layout.data_root).unwrap());
        let error = host.request_scheduled(&layout, "health", json!({}), None).unwrap_err();
        assert_eq!(error.code, "worker_runtime_missing");
        assert!(error.message.contains(".venv/Scripts/python.exe"));
        assert!(host.0.state.lock().starts.is_empty());
    }
}
