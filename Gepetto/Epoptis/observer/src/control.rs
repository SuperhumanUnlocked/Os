//! The control intake: typed requests over a per-instance
//! local named pipe.
//!
//! A running instance creates `\\.\pipe\epoptis-observer-control-<hash>` right
//! after taking its state lock (`<hash>`: the lock's per-`state_dir` hash), as
//! the first instance of that name, with an explicit DACL: the current user
//! and SYSTEM, read and write; nobody else; remote clients rejected. The read
//! listener never carries control.
//!
//! **Framing.** One request per connection: one UTF-8 JSON object terminated
//! by `\n` (at most [`MAX_REQUEST`] bytes, read within [`READ_TIME`]), then one
//! answer object terminated by `\n`, then the connection is closed. Requests
//! are parsed and checked on the pipe thread and applied in the run loop
//! (`Runner::apply_control`), serialized with the coordinator.
//!
//! **Residual (PL ruling).** Any process of the same Windows user can open the
//! pipe; there is no secret and no caller identification. The governed Os path
//! (M² decision, S1 executor) is the intended caller.
//!
//! **Guard selector (BL-194 B1-D5).** `request_scan` takes an optional `guard`:
//! omitted or [`DEPENDENCY_SELECTOR`] is the Dependency behaviour of every
//! scope; [`DATABASE_GUARD`] is this instance's own environment only
//! ([`own_environment`], from its own configuration, never from the caller):
//! scope `all` maps to it, any other scope must name it, else `FOREIGN_SCOPE`.
//! `configure_schedule` takes [`DATABASE_GUARD`] beside a world, with the same
//! rule. Any other `guard` on `request_scan` is `UNKNOWN_GUARD`. Two switches
//! gate it, one per kind (both set in this build): while
//! [`DATABASE_SCANS_ENABLED`] is off a valid database scan is answered
//! `GUARD_NOT_ENABLED` and nothing is queued; while
//! [`DATABASE_SCHEDULES_ENABLED`] is off a valid database schedule is answered
//! `GUARD_NOT_ENABLED` and `schedule_database.json` is not written. A
//! `database` entry in `schedule.json` is never due.

use std::ffi::c_void;
use std::io::{self, BufRead as _, BufReader, Write as _};
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{Map, Value};
use tokio::io::{AsyncReadExt as _, AsyncWriteExt as _};
use tokio::net::windows::named_pipe::{NamedPipeServer, PipeMode, ServerOptions};
use tokio::sync::{Semaphore, mpsc, oneshot};
use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
use windows_sys::Win32::Security::{
    ACCESS_ALLOWED_ACE, ACL, ACL_REVISION, AddAccessAllowedAce, CreateWellKnownSid, GetLengthSid,
    GetTokenInformation, InitializeAcl, InitializeSecurityDescriptor, PSID, SECURITY_ATTRIBUTES,
    SECURITY_DESCRIPTOR, SetSecurityDescriptorDacl, TOKEN_QUERY, TOKEN_USER, TokenUser,
    WinLocalSystemSid,
};
use windows_sys::Win32::Storage::FileSystem::{FILE_GENERIC_READ, FILE_GENERIC_WRITE};
use windows_sys::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

use crate::change::{RootKey, RootSet};
use crate::state::lock;
use crate::state::model::Cadence;
use crate::timestamp::Timestamp;

/// Longest request line, the terminating `\n` included.
pub const MAX_REQUEST: usize = 4096;
/// A request must arrive whole within this time.
pub const READ_TIME: Duration = Duration::from_secs(2);
/// How long a connection waits for the run loop's answer.
pub const ANSWER_TIME: Duration = Duration::from_secs(10);
/// Connections handled at once; a further one is answered `REFUSED OVERLOADED`.
pub const MAX_CONNECTIONS: usize = 4;
/// Requests waiting for the run loop at most.
pub const QUEUE: usize = 4;
/// `action_id`: 1..=64 of `A-Z a-z 0-9 - _ . :`.
pub const ACTION_ID_MAX: usize = 64;
/// `start_id` and `guard`: at most this long.
pub const TEXT_MAX: usize = 64;
/// A repeated `action_id` within this window returns the first answer.
pub const REPEAT_WINDOW: Duration = Duration::from_secs(600);
/// Answers remembered for repeated ids at most (oldest dropped first).
pub const REPEAT_MAX: usize = 256;

/// The guard selector of the Database Guard (its subjects' `guard`).
pub const DATABASE_GUARD: &str = crate::state::model::DATABASE_GUARD;
/// The explicit `request_scan` selector of today's Dependency behaviour.
pub const DEPENDENCY_SELECTOR: &str = "dependency";
/// Switch of database **scans** (`request_scan` with guard `database`, normal
/// and recovery): while `false` a valid one is refused `GUARD_NOT_ENABLED` and
/// nothing is queued. Set in B1-4c together with the launch
/// (`collector::database`); it also enables the start collection.
pub const DATABASE_SCANS_ENABLED: bool = true;
/// Switch of database **schedules** (`configure_schedule` and `set-schedule`
/// with guard `database`, and whether the `(database, <own>)` entry of
/// `schedule_database.json` is ever due): while `false` a valid one is refused
/// `GUARD_NOT_ENABLED`, `schedule_database.json` is not written, and such an
/// entry is never queued or advanced. Kept separate from scans (PM1): an
/// Observer of v1.8.0 or older that meets a `database` entry in `schedule.json`
/// re-queues its environment's Dependency batches without end (FACT_SHEET,
/// Schedule); hence database schedules live in `schedule_database.json` (PL
/// ruling 2026-11-30) and a `database` entry in `schedule.json` is never due.
pub const DATABASE_SCHEDULES_ENABLED: bool = true;

/// This instance's own environment: the configured root that is its
/// `launcher_root` (the code it runs), compared case-insensitively with either
/// separator and without a trailing separator; `None` when no root is.
pub fn own_environment(roots: &RootSet, launcher_root: &Path) -> Option<RootKey> {
    fn normal(path: &Path) -> String {
        path.to_string_lossy()
            .replace('/', "\\")
            .trim_end_matches('\\')
            .to_lowercase()
    }
    let own = normal(launcher_root);
    roots
        .roots
        .iter()
        .find(|(_, root)| normal(root) == own)
        .map(|(key, _)| *key)
}

/// The pipe name of the existing state directory `state_dir`.
pub fn pipe_name(state_dir: &Path) -> io::Result<String> {
    let canonical = std::fs::canonicalize(state_dir)?;
    Ok(format!(
        r"\\.\pipe\epoptis-observer-control-{:016x}",
        lock::directory_hash(&canonical)
    ))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Action {
    Status,
    RequestScan,
    ConfigureSchedule,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Scope {
    Production,
    Lane1,
    Lane2,
    Development,
    All,
}

impl Scope {
    /// The wire spelling (`production`, `lane_1`, `lane_2`, `development`,
    /// `all`), as requests spell it.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Production => "production",
            Self::Lane1 => "lane_1",
            Self::Lane2 => "lane_2",
            Self::Development => "development",
            Self::All => "all",
        }
    }

    /// The concrete targets: Development is Lane 1 + Lane 2, never a fourth;
    /// All is every configured root (`configured`), never one that is not.
    pub fn targets(self, configured: &[RootKey]) -> Vec<RootKey> {
        match self {
            Self::Production => vec![RootKey::Production],
            Self::Lane1 => vec![RootKey::Lane1],
            Self::Lane2 => vec![RootKey::Lane2],
            Self::Development => vec![RootKey::Lane1, RootKey::Lane2],
            Self::All => configured.to_vec(),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    Normal,
    Recovery,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Outcome {
    Ok,
    Queued,
    Busy,
    Scheduled,
    Recovered,
    Refused,
}

/// Why a request was refused (or BUSY).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Reason {
    /// Not one JSON object line within the size and time limits, not UTF-8.
    Malformed,
    UnknownField,
    MissingField,
    /// A known field that this action does not take.
    UnexpectedField,
    InvalidValue,
    WrongInstance,
    /// A target of the scope is not a configured root.
    NotConfigured,
    /// The guard is not a world of every target of the scope (a schedule), or
    /// not `dependency` or `database` (a scan).
    UnknownGuard,
    /// A database request whose scope is not this instance's own environment.
    ForeignScope,
    /// A valid database request while the switch of its kind
    /// ([`DATABASE_SCANS_ENABLED`], [`DATABASE_SCHEDULES_ENABLED`]) is off.
    GuardNotEnabled,
    Paused,
    NotPaused,
    /// A batch is active, queued or waiting.
    BatchActive,
    StoreFailed,
    ShuttingDown,
    Overloaded,
    /// The run loop did not answer within [`ANSWER_TIME`].
    NoAnswer,
}

/// One validated request.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Request {
    pub action_id: String,
    pub start_id: Option<String>,
    pub action: Action,
    pub scope: Option<Scope>,
    pub mode: Option<Mode>,
    pub cadence: Option<Cadence>,
    pub guard: Option<String>,
}

/// One affected target; `next_due` for `SCHEDULED` (null: cadence `No`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Target {
    pub target: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub next_due: Option<Option<Timestamp>>,
}

/// The answer object.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Answer {
    pub action_id: Option<String>,
    pub start_id: String,
    pub instance: String,
    pub outcome: Outcome,
    pub reason: Option<Reason>,
    pub detail: Option<String>,
    pub targets: Vec<Target>,
}

/// Who answers: fixed for the process.
#[derive(Debug, Clone)]
pub struct Instance {
    pub instance: String,
    pub start_id: String,
}

impl Instance {
    pub fn answer(&self, action_id: Option<&str>, outcome: Outcome) -> Answer {
        Answer {
            action_id: action_id.map(str::to_string),
            start_id: self.start_id.clone(),
            instance: self.instance.clone(),
            outcome,
            reason: None,
            detail: None,
            targets: Vec::new(),
        }
    }

    pub fn refuse(&self, action_id: Option<&str>, reason: Reason, detail: &str) -> Answer {
        Answer {
            reason: Some(reason),
            detail: Some(detail.to_string()),
            ..self.answer(action_id, Outcome::Refused)
        }
    }
}

const FIELDS: [&str; 7] = [
    "action_id",
    "start_id",
    "action",
    "scope",
    "mode",
    "cadence",
    "guard",
];

/// Parse and check one request line. A refusal carries the `action_id` when
/// one could be read. `start_id` is compared here (the instance is fixed).
#[expect(
    clippy::result_large_err,
    reason = "the refusal is the answer itself, built and sent once per connection"
)]
pub fn parse(line: &[u8], me: &Instance) -> Result<Request, Answer> {
    let refuse = |id: Option<&str>, reason, detail: &str| me.refuse(id, reason, detail);
    let text = std::str::from_utf8(line)
        .map_err(|_| refuse(None, Reason::Malformed, "the request is not UTF-8"))?;
    let value: Value = serde_json::from_str(text.trim_end())
        .map_err(|e| refuse(None, Reason::Malformed, &format!("not JSON: {e}")))?;
    let Value::Object(fields) = value else {
        return Err(refuse(None, Reason::Malformed, "not a JSON object"));
    };
    let action_id = match fields.get("action_id") {
        Some(Value::String(id)) if valid_id(id) => Some(id.clone()),
        Some(_) => {
            return Err(refuse(
                None,
                Reason::InvalidValue,
                &format!("action_id must be 1..={ACTION_ID_MAX} of A-Z a-z 0-9 - _ . :"),
            ));
        }
        None => None,
    };
    let id = action_id.as_deref();
    if let Some(unknown) = fields.keys().find(|k| !FIELDS.contains(&k.as_str())) {
        return Err(refuse(
            id,
            Reason::UnknownField,
            &format!("unknown field {unknown:?}"),
        ));
    }
    let Some(action_id) = action_id.clone() else {
        return Err(refuse(None, Reason::MissingField, "action_id is required"));
    };
    let action = match text_field(&fields, "action", id, me)? {
        Some("status") => Action::Status,
        Some("request_scan") => Action::RequestScan,
        Some("configure_schedule") => Action::ConfigureSchedule,
        Some(other) => {
            return Err(refuse(
                id,
                Reason::InvalidValue,
                &format!("action {other:?} is not status, request_scan or configure_schedule"),
            ));
        }
        None => return Err(refuse(id, Reason::MissingField, "action is required")),
    };
    let (required, optional): (&[&str], &[&str]) = match action {
        Action::Status => (&["action_id", "action"], &["start_id"]),
        Action::RequestScan => (
            &["action_id", "start_id", "action", "scope", "mode"],
            &["guard"],
        ),
        Action::ConfigureSchedule => (
            &["action_id", "start_id", "action", "scope", "cadence"],
            &["guard"],
        ),
    };
    if let Some(missing) = required.iter().find(|k| !fields.contains_key(**k)) {
        return Err(refuse(
            id,
            Reason::MissingField,
            &format!("{missing} is required for {}", action_name(action)),
        ));
    }
    if let Some(extra) = fields
        .keys()
        .find(|k| !required.contains(&k.as_str()) && !optional.contains(&k.as_str()))
    {
        return Err(refuse(
            id,
            Reason::UnexpectedField,
            &format!("{extra} is not a field of {}", action_name(action)),
        ));
    }
    let start_id = text_field(&fields, "start_id", id, me)?.map(str::to_string);
    if let Some(given) = &start_id
        && *given != me.start_id
    {
        return Err(refuse(
            id,
            Reason::WrongInstance,
            &format!(
                "start_id {given:?} is not this Observer's ({})",
                me.start_id
            ),
        ));
    }
    let scope = match text_field(&fields, "scope", id, me)? {
        None => None,
        Some("production") => Some(Scope::Production),
        Some("lane_1") => Some(Scope::Lane1),
        Some("lane_2") => Some(Scope::Lane2),
        Some("development") => Some(Scope::Development),
        Some("all") => Some(Scope::All),
        Some(other) => {
            return Err(refuse(
                id,
                Reason::InvalidValue,
                &format!("scope {other:?} is not production, lane_1, lane_2, development or all"),
            ));
        }
    };
    let mode = match text_field(&fields, "mode", id, me)? {
        None => None,
        Some("normal") => Some(Mode::Normal),
        Some("recovery") => Some(Mode::Recovery),
        Some(other) => {
            return Err(refuse(
                id,
                Reason::InvalidValue,
                &format!("mode {other:?} is not normal or recovery"),
            ));
        }
    };
    let cadence = match text_field(&fields, "cadence", id, me)? {
        None => None,
        Some("No") => Some(Cadence::No),
        Some("Daily") => Some(Cadence::Daily),
        Some("Weekly") => Some(Cadence::Weekly),
        Some("Monthly") => Some(Cadence::Monthly),
        Some(other) => {
            return Err(refuse(
                id,
                Reason::InvalidValue,
                &format!("cadence {other:?} is not No, Daily, Weekly or Monthly"),
            ));
        }
    };
    let guard = text_field(&fields, "guard", id, me)?.map(str::to_string);
    if action == Action::RequestScan
        && let Some(other) = guard
            .as_deref()
            .filter(|g| ![DEPENDENCY_SELECTOR, DATABASE_GUARD].contains(g))
    {
        return Err(refuse(
            id,
            Reason::UnknownGuard,
            &format!("guard {other:?} of a scan is not {DEPENDENCY_SELECTOR} or {DATABASE_GUARD}"),
        ));
    }
    Ok(Request {
        action_id,
        start_id,
        action,
        scope,
        mode,
        cadence,
        guard,
    })
}

fn action_name(action: Action) -> &'static str {
    match action {
        Action::Status => "status",
        Action::RequestScan => "request_scan",
        Action::ConfigureSchedule => "configure_schedule",
    }
}

fn valid_id(id: &str) -> bool {
    (1..=ACTION_ID_MAX).contains(&id.len())
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.:".contains(&b))
}

/// A string field of at most [`TEXT_MAX`] printable ASCII characters.
#[expect(
    clippy::result_large_err,
    reason = "the refusal is the answer itself, built and sent once per connection"
)]
fn text_field<'a>(
    fields: &'a Map<String, Value>,
    name: &str,
    id: Option<&str>,
    me: &Instance,
) -> Result<Option<&'a str>, Answer> {
    match fields.get(name) {
        None => Ok(None),
        Some(Value::String(text))
            if (1..=TEXT_MAX).contains(&text.len())
                && text.bytes().all(|b| b.is_ascii_graphic()) =>
        {
            Ok(Some(text))
        }
        Some(_) => Err(me.refuse(
            id,
            Reason::InvalidValue,
            &format!("{name} must be a string of 1..={TEXT_MAX} printable ASCII characters"),
        )),
    }
}

/// Answers of applied requests, for repeated `action_id`s.
#[derive(Default)]
pub struct Repeats {
    entries: std::collections::VecDeque<(String, Instant, Answer)>,
}

impl Repeats {
    pub fn get(&mut self, action_id: &str, now: Instant) -> Option<Answer> {
        self.entries
            .retain(|(_, at, _)| now.duration_since(*at) < REPEAT_WINDOW);
        self.entries
            .iter()
            .find(|(id, _, _)| id == action_id)
            .map(|(_, _, answer)| answer.clone())
    }

    pub fn remember(&mut self, action_id: &str, now: Instant, answer: &Answer) {
        if self.entries.len() >= REPEAT_MAX {
            self.entries.pop_front();
        }
        self.entries
            .push_back((action_id.to_string(), now, answer.clone()));
    }
}

/// One request handed to the run loop with the way back.
pub struct Job {
    pub request: Request,
    pub reply: oneshot::Sender<Answer>,
}

/// The explicit pipe security: a DACL granting read and write to the current
/// user and to SYSTEM, nothing else. The buffers live as long as the server.
struct PipeSecurity {
    _token_user: Vec<u64>,
    _system_sid: Vec<u64>,
    _acl: Vec<u64>,
    _descriptor: Box<SECURITY_DESCRIPTOR>,
    attributes: Box<SECURITY_ATTRIBUTES>,
}

// SAFETY: the raw pointers point into buffers owned by the same value; the
// value is only used by the pipe thread after it was moved there.
unsafe impl Send for PipeSecurity {}

impl PipeSecurity {
    fn new() -> io::Result<Self> {
        // SAFETY: every call gets buffers of the sizes it asked for, owned by
        // this function and then by the returned value.
        unsafe {
            let mut token: HANDLE = std::ptr::null_mut();
            if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) == 0 {
                return Err(io::Error::last_os_error());
            }
            let mut needed = 0u32;
            GetTokenInformation(token, TokenUser, std::ptr::null_mut(), 0, &mut needed);
            let mut token_user = vec![0u64; (needed as usize).div_ceil(8)];
            let ok = GetTokenInformation(
                token,
                TokenUser,
                token_user.as_mut_ptr().cast(),
                needed,
                &mut needed,
            );
            CloseHandle(token);
            if ok == 0 {
                return Err(io::Error::last_os_error());
            }
            let user_sid: PSID = (*token_user.as_ptr().cast::<TOKEN_USER>()).User.Sid;
            let mut system_size = 68u32; // SECURITY_MAX_SID_SIZE
            let mut system_sid = vec![0u64; 9];
            if CreateWellKnownSid(
                WinLocalSystemSid,
                std::ptr::null_mut(),
                system_sid.as_mut_ptr().cast(),
                &mut system_size,
            ) == 0
            {
                return Err(io::Error::last_os_error());
            }
            let system: PSID = system_sid.as_mut_ptr().cast();
            let ace = size_of::<ACCESS_ALLOWED_ACE>() - size_of::<u32>();
            let acl_size = size_of::<ACL>()
                + ace
                + GetLengthSid(user_sid) as usize
                + ace
                + GetLengthSid(system) as usize;
            let mut acl = vec![0u64; acl_size.div_ceil(8)];
            let pacl: *mut ACL = acl.as_mut_ptr().cast();
            let rights = FILE_GENERIC_READ | FILE_GENERIC_WRITE;
            if InitializeAcl(pacl, (acl.len() * 8) as u32, ACL_REVISION) == 0
                || AddAccessAllowedAce(pacl, ACL_REVISION, rights, user_sid) == 0
                || AddAccessAllowedAce(pacl, ACL_REVISION, rights, system) == 0
            {
                return Err(io::Error::last_os_error());
            }
            let mut descriptor: Box<SECURITY_DESCRIPTOR> = Box::new(std::mem::zeroed());
            let pd: *mut c_void = (&raw mut *descriptor).cast();
            // SECURITY_DESCRIPTOR_REVISION is 1.
            if InitializeSecurityDescriptor(pd, 1) == 0
                || SetSecurityDescriptorDacl(pd, 1, pacl, 0) == 0
            {
                return Err(io::Error::last_os_error());
            }
            let attributes = Box::new(SECURITY_ATTRIBUTES {
                nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
                lpSecurityDescriptor: pd,
                bInheritHandle: 0,
            });
            Ok(Self {
                _token_user: token_user,
                _system_sid: system_sid,
                _acl: acl,
                _descriptor: descriptor,
                attributes,
            })
        }
    }

    /// One pipe instance; `first` for the instance that claims the name.
    fn create(&mut self, name: &str, first: bool) -> io::Result<NamedPipeServer> {
        let mut options = ServerOptions::new();
        options
            .first_pipe_instance(first)
            .reject_remote_clients(true)
            .pipe_mode(PipeMode::Byte)
            .in_buffer_size(MAX_REQUEST as u32)
            .out_buffer_size(MAX_REQUEST as u32);
        // SAFETY: `attributes` is a valid SECURITY_ATTRIBUTES whose descriptor
        // and DACL live in this value for the duration of the call and after.
        unsafe {
            options.create_with_security_attributes_raw(
                name,
                (&raw mut *self.attributes).cast::<c_void>(),
            )
        }
    }
}

/// The running pipe server on its own thread.
pub struct Server {
    stop: Option<oneshot::Sender<()>>,
    done: std::sync::mpsc::Receiver<()>,
    name: String,
}

impl Server {
    /// Create the first pipe instance now (a name already in use fails here)
    /// and serve on a new thread; jobs go to `jobs`.
    pub fn start(name: String, me: Instance, jobs: mpsc::Sender<Job>) -> io::Result<Self> {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()?;
        let (stop, stopped) = oneshot::channel::<()>();
        let (finished, done) = std::sync::mpsc::channel();
        let (ready, created) = std::sync::mpsc::channel::<io::Result<()>>();
        let pipe = name.clone();
        std::thread::Builder::new()
            .name("epoptis-control".into())
            .spawn(move || {
                runtime.block_on(serve(pipe, me, jobs, stopped, ready));
                // Dropping the runtime drops every connection task and with
                // them the last pipe instances; only then is the pipe gone.
                drop(runtime);
                let _ = finished.send(());
            })?;
        created
            .recv()
            .map_err(|_| io::Error::other("the control thread ended"))??;
        Ok(Self {
            stop: Some(stop),
            done,
            name,
        })
    }

    pub fn name(&self) -> &str {
        &self.name
    }

    /// Close the pipe; `false` when the thread did not end within `wait`.
    pub fn shutdown(mut self, wait: Duration) -> bool {
        if let Some(stop) = self.stop.take() {
            let _ = stop.send(());
        }
        self.done.recv_timeout(wait).is_ok()
    }
}

async fn serve(
    name: String,
    me: Instance,
    jobs: mpsc::Sender<Job>,
    mut stopped: oneshot::Receiver<()>,
    ready: std::sync::mpsc::Sender<io::Result<()>>,
) {
    let mut security = match PipeSecurity::new() {
        Ok(security) => security,
        Err(error) => {
            let _ = ready.send(Err(error));
            return;
        }
    };
    let mut server = match security.create(&name, true) {
        Ok(server) => server,
        Err(error) => {
            let _ = ready.send(Err(error));
            return;
        }
    };
    let _ = ready.send(Ok(()));
    let permits = Arc::new(Semaphore::new(MAX_CONNECTIONS));
    let me = Arc::new(me);
    loop {
        tokio::select! {
            _ = &mut stopped => return,
            connected = server.connect() => {
                let next = match security.create(&name, false) {
                    Ok(next) => next,
                    Err(_) => {
                        tokio::time::sleep(Duration::from_millis(100)).await;
                        continue;
                    }
                };
                let pipe = std::mem::replace(&mut server, next);
                if connected.is_err() {
                    continue;
                }
                let me = me.clone();
                let jobs = jobs.clone();
                match permits.clone().try_acquire_owned() {
                    Ok(permit) => {
                        tokio::spawn(async move {
                            handle(pipe, &me, &jobs).await;
                            drop(permit);
                        });
                    }
                    Err(_) => {
                        tokio::spawn(async move {
                            let answer = me.refuse(None, Reason::Overloaded, "too many control connections");
                            let _ = write_answer(pipe, &answer).await;
                        });
                    }
                }
            }
        }
    }
}

/// One connection: read one line, check it, hand it to the run loop, answer.
async fn handle(mut pipe: NamedPipeServer, me: &Instance, jobs: &mpsc::Sender<Job>) {
    let answer = match tokio::time::timeout(READ_TIME, read_line(&mut pipe)).await {
        Err(_) => me.refuse(None, Reason::Malformed, "no complete request within 2 s"),
        Ok(Err(detail)) => me.refuse(None, Reason::Malformed, &detail),
        Ok(Ok(line)) => match parse(&line, me) {
            Err(answer) => answer,
            Ok(request) => {
                let id = request.action_id.clone();
                let (reply, answered) = oneshot::channel();
                match jobs.try_send(Job { request, reply }) {
                    Err(mpsc::error::TrySendError::Closed(_)) => me.refuse(
                        Some(&id),
                        Reason::ShuttingDown,
                        "the Observer is shutting down",
                    ),
                    Err(mpsc::error::TrySendError::Full(_)) => {
                        me.refuse(Some(&id), Reason::Overloaded, "too many pending requests")
                    }
                    Ok(()) => match tokio::time::timeout(ANSWER_TIME, answered).await {
                        Ok(Ok(answer)) => answer,
                        Ok(Err(_)) => me.refuse(
                            Some(&id),
                            Reason::ShuttingDown,
                            "the Observer is shutting down",
                        ),
                        Err(_) => me.refuse(
                            Some(&id),
                            Reason::NoAnswer,
                            "the run loop did not answer within 10 s",
                        ),
                    },
                }
            }
        },
    };
    let _ = write_answer(pipe, &answer).await;
}

async fn read_line(pipe: &mut NamedPipeServer) -> Result<Vec<u8>, String> {
    let mut line = Vec::new();
    let mut buf = [0u8; 512];
    loop {
        let n = pipe
            .read(&mut buf)
            .await
            .map_err(|e| format!("read failed: {e}"))?;
        if n == 0 {
            return Err("the connection closed before a complete request".into());
        }
        line.extend_from_slice(&buf[..n]);
        if line.len() > MAX_REQUEST {
            return Err(format!("the request is longer than {MAX_REQUEST} bytes"));
        }
        if let Some(end) = line.iter().position(|b| *b == b'\n') {
            if end + 1 != line.len() {
                return Err("bytes after the request line".into());
            }
            return Ok(line);
        }
    }
}

async fn write_answer(mut pipe: NamedPipeServer, answer: &Answer) -> io::Result<()> {
    let mut bytes = serde_json::to_vec(answer).unwrap_or_default();
    bytes.push(b'\n');
    pipe.write_all(&bytes).await?;
    pipe.flush().await?;
    // Let the client read before the instance is torn down.
    let _ = tokio::time::timeout(Duration::from_secs(2), pipe.read(&mut [0u8; 1])).await;
    pipe.disconnect()
}

/// Why a client call did not get an answer.
#[derive(Debug)]
pub enum ClientError {
    /// No pipe of that name: no instance runs.
    NotRunning,
    Io(io::Error),
}

/// Send one request object and read the answer (blocking; for `control` and
/// tests). Waits up to `wait` while every pipe instance is busy.
pub fn send(pipe: &str, request: &Value, wait: Duration) -> Result<Value, ClientError> {
    let end = Instant::now() + wait;
    let file = loop {
        match std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(pipe)
        {
            Ok(file) => break file,
            Err(error) if error.raw_os_error() == Some(2) => return Err(ClientError::NotRunning),
            // ERROR_PIPE_BUSY: every instance is connected; retry.
            Err(error) if error.raw_os_error() == Some(231) && Instant::now() < end => {
                std::thread::sleep(Duration::from_millis(20));
            }
            Err(error) => return Err(ClientError::Io(error)),
        }
    };
    send_on(file, &serde_json::to_vec(request).unwrap_or_default())
}

/// Write `line` (a `\n` is added) on an open client handle, read one answer.
pub fn send_on(mut file: std::fs::File, line: &[u8]) -> Result<Value, ClientError> {
    let mut bytes = line.to_vec();
    bytes.push(b'\n');
    file.write_all(&bytes).map_err(ClientError::Io)?;
    let mut answer = String::new();
    BufReader::new(&file)
        .read_line(&mut answer)
        .map_err(ClientError::Io)?;
    serde_json::from_str(&answer)
        .map_err(|e| ClientError::Io(io::Error::new(io::ErrorKind::InvalidData, e)))
}

#[cfg(test)]
mod tests;
