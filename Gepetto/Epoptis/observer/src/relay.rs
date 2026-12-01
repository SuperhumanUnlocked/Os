//! Read-only exchange of database observations between Observers (BL-194 B1-D7).
//!
//! Acquisition stays instance-local: no Observer opens a database or a state
//! file of another instance. Each Observer instead asks every *other*
//! instance of the machine file, server side, for that instance's own
//! published database observation: one `GET /current?guard=database` on
//! `127.0.0.1:<peer port>` without an `Origin` header (the peer's read
//! listener admits that: it is no browser request). That route answers from
//! the peer's last published snapshot and triggers nothing in the peer: no
//! collection, no refresh, no further request.
//!
//! What a peer answers is admitted only when it is the Observer's own
//! `/current` document of exactly the configured peer: the answer's and the
//! document's `instance` equal the configured instance id, the database
//! subject's `physical_id` and every row's binding environment equal the
//! peer's environment, the document parses as this build's closed `Current`
//! type with a readable state schema, and its times are consistent (no
//! observation after its commit). Loopback is not identity: a listener on the
//! peer's port that answers otherwise is NOT_VERIFIABLE.
//!
//! The admitted observation is kept **in memory only** ([`Board`]): it is never
//! written to `current.json`, `schedule.json`, `schedule_database.json` or any
//! other file, and it is never part of `/current`, so what a peer fetches from
//! this Observer is only this Observer's own observation (no recursion). It is
//! served beside the own subject on `/databases` (`serve`).
//!
//! Each peer has its own thread: a slow, hanging, oversized or absent peer
//! delays nothing but its own next attempt; the run loop, the store, the
//! collector, the schedule, the control pipe and the read listener never wait
//! on it. A stop ends every thread within one [`STOP_SLICE`] (or a connect
//! attempt, bounded by [`PEER_CONNECT_TIMEOUT`]).

use std::io::{self, Read as _, Write as _};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{Map, Value, json};

use crate::change::{RootKey, RootSet};
use crate::port_contract::LOOPBACK;
use crate::state::Projection;
use crate::state::model::{
    Current, DATABASE_GUARD, READABLE_SCHEMA_VERSIONS, SCHEMA_VERSION, Subject,
};
use crate::timestamp::Timestamp;

/// The one request a peer is asked: its own published database observation.
pub const PEER_TARGET: &str = "/current?guard=database";
/// Longest wait for a whole answer (connect, request, response) from one
/// peer. The answer comes from the peer's published snapshot without any I/O
/// on its side, normally within milliseconds; 2 s tolerates a busy machine and
/// keeps a hanging peer's thread free again well within one interval.
pub const PEER_TIMEOUT: Duration = Duration::from_secs(2);
/// Longest wait for the connection itself (within [`PEER_TIMEOUT`]); a closed
/// loopback port is refused at once, so this only bounds an overloaded one.
pub const PEER_CONNECT_TIMEOUT: Duration = Duration::from_millis(500);
/// Largest answer read (status line, headers and body). The database result
/// document is bounded by its producer at 256 KiB (database_reporting
/// `MAX_RESULT_BYTES`, about 160 KiB worst case); the Observer's rows are a
/// projection of it, a real Lane 1 subject is about 5 KiB. 512 KiB admits the
/// worst case with its envelope; anything larger is refused unread.
pub const PEER_MAX_BYTES: usize = 512 * 1024;
/// Least time between two requests to one peer, from the start of one to the
/// start of the next. A database observation changes only with a collection
/// (start, schedule, manual), and the own page reads every 5 s; 15 s shows a
/// peer's new observation within three page reads at four requests a minute
/// per peer, each a few KiB.
pub const PEER_INTERVAL: Duration = Duration::from_secs(15);
/// How often a waiting or reading relay thread checks for a stop.
pub const STOP_SLICE: Duration = Duration::from_millis(100);

/// The bounds one relay runs with; [`Settings::DEFAULT`] in the binary.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Settings {
    pub timeout: Duration,
    pub connect_timeout: Duration,
    pub max_bytes: usize,
    pub interval: Duration,
}

impl Settings {
    pub const DEFAULT: Self = Self {
        timeout: PEER_TIMEOUT,
        connect_timeout: PEER_CONNECT_TIMEOUT,
        max_bytes: PEER_MAX_BYTES,
        interval: PEER_INTERVAL,
    };
}

/// Another instance of the machine file: its id, port and environment (the
/// configured root equal to its `launcher_root`, as `control::own_environment`
/// decides for this instance).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Peer {
    pub instance: String,
    pub port: u16,
    pub environment: RootKey,
}

/// A declared instance of the machine file that is not this one
/// (`config::Config::peers`), before its environment is known.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Declared {
    pub instance: String,
    pub port: u16,
    pub launcher_root: PathBuf,
}

/// The peers of this instance: every other declared instance whose
/// `launcher_root` is a configured root (no peer from any other source).
/// Returns the peers and the instances without an environment (not asked:
/// they observe no database).
pub fn peers(declared: &[Declared], roots: &RootSet) -> (Vec<Peer>, Vec<String>) {
    let mut out = Vec::new();
    let mut without = Vec::new();
    for d in declared {
        match crate::control::own_environment(roots, &d.launcher_root) {
            Some(environment) => out.push(Peer {
                instance: d.instance.clone(),
                port: d.port,
                environment,
            }),
            None => without.push(d.instance.clone()),
        }
    }
    (out, without)
}

/// The state of one environment on `/databases`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum EnvironmentState {
    /// A qualified observation, current as its source states it.
    Observed,
    /// The last admitted observation, kept; its source no longer answers.
    NotCurrent,
    /// The source has not answered since this Observer started.
    Unreachable,
    /// The source's store is paused: its last facts are frozen.
    Paused,
    /// A verified older Observer (state schema 3 or 4) without Database Guard.
    NotSupported,
    /// The source has no database observation yet.
    NotObservedYet,
    /// The source's database collection failed and it has no facts.
    ObservationFailed,
    /// An answer that is not the configured peer's own observation.
    NotVerifiable,
    /// No root, or no instance of the machine file observes this environment.
    NotConfigured,
}

/// What a peer's answer, once admitted, contributed.
#[derive(Debug, Clone, PartialEq)]
pub struct Admitted {
    pub state: EnvironmentState,
    pub reason: Option<String>,
    pub subject: Option<Subject>,
    pub schema_version: Option<u32>,
    pub generation: Option<u64>,
    pub committed_at: Option<Timestamp>,
}

/// Why a request got no admissible answer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Failure {
    /// No (complete) answer: refused, closed, timed out, stopped.
    Unreachable(String),
    /// An answer that is not admissible: status, redirect, size, framing.
    Rejected(String),
}

/// One relayed environment's record, as the relay thread leaves it.
#[derive(Debug, Clone, PartialEq)]
struct Record {
    state: EnvironmentState,
    reason: Option<String>,
    /// The last admitted answer with a subject or a schema (kept while this
    /// Observer runs; dropped on a NOT_VERIFIABLE answer).
    last: Option<Admitted>,
    received_at: Option<Timestamp>,
    checked_at: Option<Timestamp>,
}

impl Record {
    fn new() -> Self {
        Self {
            state: EnvironmentState::Unreachable,
            reason: Some("not asked yet".into()),
            last: None,
            received_at: None,
            checked_at: None,
        }
    }
}

/// The relayed observations, in memory only, shared by the relay threads
/// (writers) and the read listener (reader). Every lock is held for a copy or
/// an assignment only, never across I/O.
#[derive(Debug)]
pub struct Board {
    own: Option<RootKey>,
    configured: Vec<RootKey>,
    peers: Vec<Peer>,
    records: Mutex<Vec<Record>>,
    /// Requests sent, over all peers (a test and fact-sheet figure).
    requests: AtomicU64,
}

impl Board {
    /// `own`: this instance's environment; `configured`: the non-null roots;
    /// `peers`: from [`peers`] (one per environment is relayed: the first in
    /// key order).
    pub fn new(own: Option<RootKey>, configured: Vec<RootKey>, peers: Vec<Peer>) -> Self {
        let mut relayed: Vec<Peer> = Vec::new();
        for peer in peers {
            if Some(peer.environment) != own
                && configured.contains(&peer.environment)
                && !relayed.iter().any(|p| p.environment == peer.environment)
            {
                relayed.push(peer);
            }
        }
        let records = relayed.iter().map(|_| Record::new()).collect();
        Self {
            own,
            configured,
            peers: relayed,
            records: Mutex::new(records),
            requests: AtomicU64::new(0),
        }
    }

    /// The peers this board relays, in their order.
    pub fn peers(&self) -> &[Peer] {
        &self.peers
    }

    /// Requests sent so far.
    pub fn requests(&self) -> u64 {
        self.requests.load(Ordering::Relaxed)
    }

    fn records(&self) -> Vec<Record> {
        self.records
            .lock()
            .map(|r| r.clone())
            .unwrap_or_else(|poisoned| poisoned.into_inner().clone())
    }

    fn update(&self, index: usize, f: impl FnOnce(&mut Record)) {
        let mut guard = self
            .records
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some(record) = guard.get_mut(index) {
            f(record);
        }
    }

    /// Record the outcome of one request to peer `index`, finished at `at`.
    pub fn record(&self, index: usize, outcome: Result<Admitted, Failure>, at: Timestamp) {
        self.update(index, |record| {
            record.checked_at = Some(at);
            match outcome {
                Ok(admitted) => {
                    record.state = admitted.state;
                    record.reason = admitted.reason.clone();
                    record.received_at = Some(at);
                    record.last = Some(admitted);
                }
                Err(Failure::Unreachable(why)) => match &record.last {
                    Some(_) => {
                        record.state = EnvironmentState::NotCurrent;
                        record.reason = Some(format!(
                            "no answer since {}: {why}",
                            record
                                .received_at
                                .map(|t| t.to_string())
                                .unwrap_or_default()
                        ));
                    }
                    None => {
                        record.state = EnvironmentState::Unreachable;
                        record.reason = Some(why);
                    }
                },
                Err(Failure::Rejected(why)) => {
                    record.state = EnvironmentState::NotVerifiable;
                    record.reason = Some(why);
                    record.last = None;
                    record.received_at = None;
                }
            }
        });
    }

    /// `/databases`: one entry per environment (production, lane_1, lane_2):
    /// the own subject from `projection`, a relayed one from this board, or
    /// NOT_CONFIGURED. Only an OBSERVED entry carries a `conformity`; an
    /// unavailable or unqualified one carries no subject.
    pub fn view(&self, instance: &str, projection: &Projection, published_at: Timestamp) -> Value {
        let records = self.records();
        let environments: Vec<Value> = RootKey::ALL
            .into_iter()
            .map(|environment| {
                if !self.configured.contains(&environment) {
                    return not_configured(
                        environment,
                        "no root for this environment in the machine file",
                    );
                }
                if Some(environment) == self.own {
                    return own_entry(environment, instance, projection);
                }
                match self.peers.iter().position(|p| p.environment == environment) {
                    Some(index) => relayed_entry(&self.peers[index], records.get(index)),
                    None => not_configured(
                        environment,
                        "no instance of the machine file observes this environment",
                    ),
                }
            })
            .collect();
        json!({
            "instance": instance,
            "environments": environments,
            "published_at": published_at,
        })
    }
}

fn entry(
    environment: RootKey,
    source: Option<&str>,
    instance: Option<&str>,
    state: EnvironmentState,
    reason: Option<&str>,
) -> Map<String, Value> {
    let mut m = Map::new();
    m.insert("environment".into(), json!(environment.as_str()));
    m.insert("source".into(), json!(source));
    m.insert("instance".into(), json!(instance));
    m.insert("state".into(), json!(state));
    m.insert("reason".into(), json!(reason));
    for key in [
        "conformity",
        "schema_version",
        "generation",
        "committed_at",
        "received_at",
        "checked_at",
        "subject",
    ] {
        m.insert(key.into(), Value::Null);
    }
    m
}

fn not_configured(environment: RootKey, why: &str) -> Value {
    Value::Object(entry(
        environment,
        None,
        None,
        EnvironmentState::NotConfigured,
        Some(why),
    ))
}

fn own_entry(environment: RootKey, instance: &str, projection: &Projection) -> Value {
    let current = projection.current.as_ref();
    let subject = current.and_then(|c| {
        c.subjects
            .iter()
            .find(|s| s.guard == DATABASE_GUARD && s.physical_id == environment.as_str())
    });
    let (state, reason) = if let Some(pause) = &projection.pause {
        (
            EnvironmentState::Paused,
            Some(format!("{}: {}", pause.reason.as_str(), pause.detail)),
        )
    } else {
        classify(subject, current.is_some())
    };
    let mut m = entry(
        environment,
        Some("own"),
        Some(instance),
        state,
        reason.as_deref(),
    );
    if let Some(c) = current {
        m.insert("schema_version".into(), json!(c.schema_version));
        m.insert("generation".into(), json!(c.generation));
        m.insert("committed_at".into(), json!(c.committed_at));
    }
    attach(&mut m, state, subject);
    Value::Object(m)
}

fn relayed_entry(peer: &Peer, record: Option<&Record>) -> Value {
    let fallback = Record::new();
    let record = record.unwrap_or(&fallback);
    let mut m = entry(
        peer.environment,
        Some("peer"),
        Some(&peer.instance),
        record.state,
        record.reason.as_deref(),
    );
    m.insert("checked_at".into(), json!(record.checked_at));
    // What the last admitted answer stated about its source (kept while this
    // Observer runs; never after a NOT_VERIFIABLE answer, which drops it).
    if let Some(last) = &record.last {
        m.insert("schema_version".into(), json!(last.schema_version));
        m.insert("generation".into(), json!(last.generation));
        m.insert("committed_at".into(), json!(last.committed_at));
        m.insert("received_at".into(), json!(record.received_at));
        attach(&mut m, record.state, last.subject.as_ref());
    }
    Value::Object(m)
}

/// The subject (with its own times) for OBSERVED, NOT_CURRENT and PAUSED;
/// the conformity for OBSERVED only.
fn attach(m: &mut Map<String, Value>, state: EnvironmentState, subject: Option<&Subject>) {
    let Some(subject) = subject else { return };
    match state {
        EnvironmentState::Observed => {
            m.insert("conformity".into(), json!(subject.conformity));
            m.insert("subject".into(), json!(subject));
        }
        EnvironmentState::NotCurrent | EnvironmentState::Paused => {
            m.insert("subject".into(), json!(subject));
        }
        _ => {}
    }
}

/// The state of a source's database subject (not paused): none yet, failed
/// without facts, or observed.
fn classify(subject: Option<&Subject>, loaded: bool) -> (EnvironmentState, Option<String>) {
    match subject {
        None if !loaded => (
            EnvironmentState::NotObservedYet,
            Some("the state is not loaded".into()),
        ),
        None => (
            EnvironmentState::NotObservedYet,
            Some("no database subject yet".into()),
        ),
        Some(s) if s.last_success_at.is_none() => match &s.error {
            Some(error) => (
                EnvironmentState::ObservationFailed,
                Some(format!(
                    "{}: {}",
                    json!(error.code).as_str().unwrap_or("?"),
                    error.detail
                )),
            ),
            None => (
                EnvironmentState::NotObservedYet,
                Some("never collected".into()),
            ),
        },
        Some(_) => (EnvironmentState::Observed, None),
    }
}

// --- one request ---------------------------------------------------------------

/// One read-only GET of [`PEER_TARGET`] on `127.0.0.1:port`, within the bounds
/// of `settings`; redirects are never followed. `stop` ends it at the next
/// [`STOP_SLICE`].
pub fn fetch(port: u16, settings: &Settings, stop: &AtomicBool) -> Result<Vec<u8>, Failure> {
    let start = Instant::now();
    let deadline = start + settings.timeout;
    let unreachable = |what: &str, error: &dyn std::fmt::Display| {
        Failure::Unreachable(format!("{what}: {error}"))
    };
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream =
        TcpStream::connect_timeout(&address, settings.connect_timeout.min(settings.timeout))
            .map_err(|e| unreachable("no connection", &e))?;
    let left = |now: Instant| deadline.saturating_duration_since(now);
    stream
        .set_write_timeout(Some(left(Instant::now()).max(Duration::from_millis(1))))
        .map_err(|e| unreachable("socket", &e))?;
    stream
        .set_read_timeout(Some(STOP_SLICE))
        .map_err(|e| unreachable("socket", &e))?;
    let _ = stream.set_nodelay(true);
    let request = format!(
        "GET {PEER_TARGET} HTTP/1.1\r\nHost: {LOOPBACK}:{port}\r\nAccept: application/json\r\nUser-Agent: epoptis-observer-relay\r\nConnection: close\r\n\r\n"
    );
    stream
        .write_all(request.as_bytes())
        .map_err(|e| unreachable("request not sent", &e))?;
    let mut buffer: Vec<u8> = Vec::with_capacity(16 * 1024);
    let mut chunk = [0u8; 16 * 1024];
    loop {
        if stop.load(Ordering::Relaxed) {
            return Err(Failure::Unreachable("stopped".into()));
        }
        if Instant::now() >= deadline {
            return Err(Failure::Unreachable(format!(
                "no complete answer within {} ms",
                settings.timeout.as_millis()
            )));
        }
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buffer.extend_from_slice(&chunk[..n]);
                if buffer.len() > settings.max_bytes {
                    return Err(Failure::Rejected(format!(
                        "the answer is larger than {} bytes",
                        settings.max_bytes
                    )));
                }
                if let Some(done) = complete(&buffer) {
                    buffer.truncate(done);
                    break;
                }
            }
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
                ) => {}
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(unreachable("answer broken off", &e)),
        }
    }
    body(&buffer)
}

/// The length of a complete response (head and a `Content-Length` body), if
/// `buffer` holds one.
fn complete(buffer: &[u8]) -> Option<usize> {
    let end = find(buffer, b"\r\n\r\n")?;
    let head = std::str::from_utf8(&buffer[..end]).ok()?;
    let length = header(head, "content-length")?.parse::<usize>().ok()?;
    let total = end + 4 + length;
    (buffer.len() >= total).then_some(total)
}

fn find(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    haystack.windows(needle.len()).position(|w| w == needle)
}

/// The value of the single header `name` (lowercase), if present once.
fn header<'a>(head: &'a str, name: &str) -> Option<&'a str> {
    let mut found = head.lines().skip(1).filter_map(|line| {
        let (key, value) = line.split_once(':')?;
        key.trim()
            .eq_ignore_ascii_case(name)
            .then_some(value.trim())
    });
    let first = found.next()?;
    found.next().is_none().then_some(first)
}

/// The body of a complete `200` JSON answer with a `Content-Length`;
/// anything else is rejected (a redirect is never followed).
fn body(buffer: &[u8]) -> Result<Vec<u8>, Failure> {
    let reject = |why: String| Failure::Rejected(why);
    let Some(end) = find(buffer, b"\r\n\r\n") else {
        return Err(if buffer.is_empty() {
            Failure::Unreachable("the connection closed without an answer".into())
        } else {
            reject("no complete HTTP head".into())
        });
    };
    let head =
        std::str::from_utf8(&buffer[..end]).map_err(|_| reject("the head is not text".into()))?;
    let status_line = head.lines().next().unwrap_or("");
    let mut parts = status_line.splitn(3, ' ');
    let (version, status) = (parts.next().unwrap_or(""), parts.next().unwrap_or(""));
    if !version.starts_with("HTTP/1.") {
        return Err(reject(format!("not an HTTP/1.x answer: {status_line:?}")));
    }
    let status: u16 = status
        .parse()
        .map_err(|_| reject(format!("no status: {status_line:?}")))?;
    if (300..400).contains(&status) {
        return Err(reject(format!(
            "a redirect (status {status}) is not followed"
        )));
    }
    if status != 200 {
        return Err(reject(format!("status {status}")));
    }
    if head.lines().skip(1).any(|l| {
        l.split_once(':')
            .is_some_and(|(k, _)| k.trim().eq_ignore_ascii_case("transfer-encoding"))
    }) {
        return Err(reject(
            "a transfer encoding is not supported (Content-Length only)".into(),
        ));
    }
    let content_type = header(head, "content-type").unwrap_or("");
    if !content_type.starts_with("application/json") {
        return Err(reject(format!(
            "content type {content_type:?}, not application/json"
        )));
    }
    let length: usize = header(head, "content-length")
        .and_then(|v| v.parse().ok())
        .ok_or_else(|| reject("no single Content-Length".into()))?;
    let body = &buffer[end + 4..];
    if body.len() != length {
        return Err(reject(format!(
            "the body has {} of {length} declared bytes",
            body.len()
        )));
    }
    Ok(body.to_vec())
}

// --- admission -----------------------------------------------------------------

/// The keys of the Observer's `/current` answer.
const CURRENT_KEYS: [&str; 4] = ["current", "instance", "pause", "published_at"];

/// Admit `body` as `peer`'s own database observation, or say why not.
pub fn admit(peer: &Peer, body: &[u8]) -> Result<Admitted, String> {
    let value: Value =
        serde_json::from_slice(body).map_err(|e| format!("the answer is not JSON: {e}"))?;
    let Value::Object(answer) = value else {
        return Err("the answer is not a JSON object".into());
    };
    let mut keys: Vec<&str> = answer.keys().map(String::as_str).collect();
    keys.sort_unstable();
    if keys != CURRENT_KEYS {
        return Err(format!(
            "the answer is not the Observer's /current document (keys {keys:?})"
        ));
    }
    let named = answer["instance"].as_str().unwrap_or("");
    if named != peer.instance {
        return Err(format!(
            "the answer names instance {named:?}, not the configured {:?}",
            peer.instance
        ));
    }
    if answer["published_at"]
        .as_str()
        .and_then(Timestamp::parse)
        .is_none()
    {
        return Err("published_at is no timestamp".into());
    }
    let pause = match &answer["pause"] {
        Value::Null => None,
        Value::Object(p) => Some(format!(
            "{}: {}",
            p.get("reason").and_then(Value::as_str).unwrap_or("?"),
            p.get("detail").and_then(Value::as_str).unwrap_or("")
        )),
        _ => return Err("pause is neither null nor an object".into()),
    };
    let current = match &answer["current"] {
        Value::Null => None,
        document => Some(
            serde_json::from_value::<Current>(document.clone())
                .map_err(|e| format!("not an Observer state document of a known shape: {e}"))?,
        ),
    };
    let Some(current) = current else {
        let (state, reason) = match pause {
            Some(p) => (EnvironmentState::Paused, Some(p)),
            None => classify(None, false),
        };
        return Ok(Admitted {
            state,
            reason,
            subject: None,
            schema_version: None,
            generation: None,
            committed_at: None,
        });
    };
    if current.instance != peer.instance {
        return Err(format!(
            "the document belongs to instance {:?}, not the configured {:?}",
            current.instance, peer.instance
        ));
    }
    if !READABLE_SCHEMA_VERSIONS.contains(&current.schema_version) {
        return Err(format!(
            "state schema {} is not supported (readable: {READABLE_SCHEMA_VERSIONS:?})",
            current.schema_version
        ));
    }
    if let Some(other) = current.subjects.iter().find(|s| s.guard != DATABASE_GUARD) {
        return Err(format!(
            "the answer carries {}@{}, not only the database guard",
            other.guard, other.physical_id
        ));
    }
    if current.subjects.len() > 1 {
        return Err(format!(
            "the answer carries {} database subjects, at most one is the peer's own",
            current.subjects.len()
        ));
    }
    let subject = current.subjects.into_iter().next();
    let environment = peer.environment.as_str();
    if let Some(s) = &subject {
        if s.physical_id != environment {
            return Err(format!(
                "the database subject is of environment {:?}, not the configured {environment:?}",
                s.physical_id
            ));
        }
        provenance(s, environment, current.committed_at, current.generation)?;
    }
    let base = |state, reason| Admitted {
        state,
        reason,
        subject: None,
        schema_version: Some(current.schema_version),
        generation: Some(current.generation),
        committed_at: current.committed_at,
    };
    if current.schema_version < SCHEMA_VERSION {
        if subject
            .as_ref()
            .is_some_and(|s| !s.database_rows.is_empty())
        {
            return Err(format!(
                "a state schema {} document carries database rows",
                current.schema_version
            ));
        }
        return Ok(base(
            EnvironmentState::NotSupported,
            Some(format!(
                "the peer's Observer writes state schema {}: it has no Database Guard",
                current.schema_version
            )),
        ));
    }
    let (state, reason) = match &pause {
        Some(p) => (EnvironmentState::Paused, Some(p.clone())),
        None => classify(subject.as_ref(), true),
    };
    Ok(Admitted {
        subject,
        ..base(state, reason)
    })
}

/// The subject's times and binding are consistent with its document.
fn provenance(
    subject: &Subject,
    environment: &str,
    committed_at: Option<Timestamp>,
    generation: u64,
) -> Result<(), String> {
    let Some(committed) = committed_at else {
        return Err(format!(
            "generation {generation} has a database subject but no commit time"
        ));
    };
    if subject.last_success_at.is_some_and(|t| t > committed) {
        return Err("the subject's last success is after its commit".into());
    }
    for row in &subject.database_rows {
        if row.observed_at.is_some_and(|t| t > committed) {
            return Err(format!("row {} was observed after its commit", row.role));
        }
        let bound = row.binding.split('|').next().unwrap_or("");
        if bound != environment {
            return Err(format!(
                "row {} is bound to environment {bound:?}, not {environment:?}",
                row.role
            ));
        }
    }
    Ok(())
}

/// One full attempt against `peer`: fetch and admit.
pub fn attempt(peer: &Peer, settings: &Settings, stop: &AtomicBool) -> Result<Admitted, Failure> {
    let body = fetch(peer.port, settings, stop)?;
    admit(peer, &body).map_err(Failure::Rejected)
}

// --- the threads ---------------------------------------------------------------

/// The running relay: one thread per relayed peer.
pub struct Relay {
    stop: Arc<AtomicBool>,
    threads: Vec<(JoinHandle<()>, std::sync::mpsc::Receiver<()>)>,
}

impl Relay {
    /// Start one thread per peer of `board`; each asks its peer at once, then
    /// at most once per `settings.interval`.
    pub fn start(board: Arc<Board>, settings: Settings) -> io::Result<Self> {
        let stop = Arc::new(AtomicBool::new(false));
        let mut threads = Vec::new();
        for (index, peer) in board.peers().iter().cloned().enumerate() {
            let (board, stop) = (board.clone(), stop.clone());
            let (finished, done) = std::sync::mpsc::channel();
            let handle = std::thread::Builder::new()
                .name(format!("epoptis-relay-{}", peer.instance))
                .spawn(move || {
                    run_peer(&board, index, &peer, &settings, &stop);
                    let _ = finished.send(());
                })?;
            threads.push((handle, done));
        }
        Ok(Self { stop, threads })
    }

    /// Stop every thread and wait at most `wait` in all; `false` when one was
    /// still running (it ends with the process).
    pub fn shutdown(self, wait: Duration) -> bool {
        self.stop.store(true, Ordering::Relaxed);
        let deadline = Instant::now() + wait;
        let mut all = true;
        for (handle, done) in self.threads {
            let left = deadline.saturating_duration_since(Instant::now());
            if done.recv_timeout(left).is_ok() {
                let _ = handle.join();
            } else {
                all = false;
            }
        }
        all
    }
}

fn run_peer(board: &Board, index: usize, peer: &Peer, settings: &Settings, stop: &AtomicBool) {
    while !stop.load(Ordering::Relaxed) {
        let started = Instant::now();
        board.requests.fetch_add(1, Ordering::Relaxed);
        let outcome = attempt(peer, settings, stop);
        if stop.load(Ordering::Relaxed) {
            return;
        }
        board.record(index, outcome, Timestamp::now());
        let next = started + settings.interval;
        while !stop.load(Ordering::Relaxed) {
            let now = Instant::now();
            if now >= next {
                break;
            }
            std::thread::sleep(STOP_SLICE.min(next - now));
        }
    }
}

#[cfg(test)]
mod tests;
