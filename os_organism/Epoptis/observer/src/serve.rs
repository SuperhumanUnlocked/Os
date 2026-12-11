//! The instance-bound read listener.
//!
//! `run` binds `127.0.0.1:<instance port>` and serves five GET routes from
//! the last published [`Snapshot`] (the store's committed projection plus the
//! coordinator's activity): `/health`, `/current`, `/batch` and `/schedule`,
//! and `/databases` (BL-194 B1-D7): the own database subject beside the ones
//! relayed from the other instances (`relay`, in memory only; never part of
//! `/current`, so what a peer reads here is only this Observer's own). A request never
//! reaches the store, the coordinator or an observed root: the listener runs on
//! its own thread and only loads the snapshot the run loop publishes after
//! every step. This listener carries no control (that is the named pipe of
//! `control`); reads are not authenticated, and
//! `Origin`, `Host` and `X-Client-Id` are not authentication.
//!
//! Rules, in the order they are applied to every request:
//! 1. `Host` must be exactly `127.0.0.1:<port>` (one header), else 421: a page
//!    that rebinds a foreign name to the loopback never gets an answer.
//! 2. `Origin`, when present, must be exactly the paired origin
//!    ([`crate::port_contract::paired_origin`]), else 403 without any
//!    `Access-Control-*` header. Requests without `Origin` (no browser) pass.
//! 3. A declared body longer than [`MAX_BODY`] is 413; bodies are never read.
//! 4. Unknown path 404; a route with a method other than GET or OPTIONS 405
//!    (`Allow: GET, OPTIONS`).
//! 5. OPTIONS from the paired origin is a CORS preflight: allowed only for
//!    `Access-Control-Request-Method: GET` and request headers within
//!    [`ALLOWED_HEADERS`]; 204 with the allow headers, otherwise 403 without
//!    them. OPTIONS without `Origin` is 204 with `Allow` only.
//! 6. GET: query parameters are checked (400), then the route answers 200.
//!
//! Every response carries `Vary: Origin` and `Cache-Control: no-store`; the
//! allow-origin header is the paired origin, only on answers to it; never a
//! wildcard, never credentials.

use std::future::Future;
use std::io;
use std::net::SocketAddr;
use std::pin::Pin;
use std::sync::Arc;
use std::task::{Context, Poll};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use arc_swap::ArcSwap;
use axum::body::Body;
use axum::extract::{Request, State};
use axum::http::{HeaderMap, HeaderName, HeaderValue, Method, StatusCode, Uri, header};
use axum::response::Response;
use serde_json::{Value, json};
use tokio::io::{AsyncRead, AsyncWrite, ReadBuf};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{OwnedSemaphorePermit, Semaphore};

use crate::port_contract::{self, LOOPBACK};
use crate::runner::WatchCounts;
use crate::state::Projection;
use crate::state::model::{Cadence, SCHEMA_VERSION, SubjectKey};
use crate::timestamp::Timestamp;

/// The fixed service name in `/health`.
pub const SERVICE: &str = "epoptis-observer";
/// Connections served at once; further ones wait in the listen backlog.
pub const MAX_CONNECTIONS: usize = 16;
/// A connection that neither reads nor writes for this long is closed.
pub const IDLE: Duration = Duration::from_secs(10);
/// Longest declared request body accepted (and ignored).
pub const MAX_BODY: u64 = 4096;
/// The nonce request header of `/health`.
pub const NONCE_HEADER: &str = "x-epoptis-nonce";
/// Nonce length limit; the charset is ASCII letters, digits, `-` and `_`.
pub const NONCE_MAX: usize = 64;
/// `Access-Control-Max-Age` of an accepted preflight, seconds.
pub const PREFLIGHT_MAX_AGE: u32 = 600;
/// Longest query value; the charset is ASCII letters, digits, `-`, `_`, `.`, `@`.
pub const QUERY_VALUE_MAX: usize = 128;
/// The request headers a preflight may ask for (lowercase).
pub const ALLOWED_HEADERS: [&str; 3] = ["content-type", "x-client-id", NONCE_HEADER];
const ALLOWED_METHODS: &str = "GET, OPTIONS";
const ROUTES: [&str; 5] = ["/health", "/current", "/batch", "/schedule", "/databases"];
/// How long a shutdown waits for open connections before giving up on them.
pub const SHUTDOWN_WAIT: Duration = Duration::from_secs(2);

/// Who this listener is: fixed for the life of the process.
#[derive(Debug, Clone)]
pub struct Identity {
    pub instance: String,
    pub port: u16,
    /// The one browser origin served.
    pub origin: String,
    /// Unique per process start: start time (ms since the epoch) and pid.
    pub start_id: String,
    pub started_at: Timestamp,
    /// The control pipe's name (`control`), once it exists.
    pub control: Option<String>,
    /// The configured environments (`production`, `lane_1`, `lane_2`), in
    /// that order.
    pub roots: Vec<&'static str>,
    /// The relayed database observations `/databases` serves (`None`: the
    /// route answers every environment from the own state only).
    pub relay: Option<Arc<crate::relay::Board>>,
}

impl Identity {
    /// `None` when `port` has no paired Os port (config refuses that first).
    pub fn new(instance: &str, port: u16) -> Option<Self> {
        let millis = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis();
        Some(Self {
            instance: instance.to_string(),
            port,
            origin: port_contract::paired_origin(port)?,
            start_id: format!("{millis}-{}", std::process::id()),
            started_at: Timestamp::now(),
            control: None,
            roots: Vec::new(),
            relay: None,
        })
    }

    /// The one accepted `Host` value.
    pub fn host(&self) -> String {
        format!("{LOOPBACK}:{}", self.port)
    }
}

/// What the routes answer from: published by the run loop after every step.
#[derive(Debug, Clone)]
pub struct Snapshot {
    pub projection: Arc<Projection>,
    pub active: bool,
    pub queued: Vec<(SubjectKey, &'static str)>,
    pub waiting: Vec<SubjectKey>,
    pub watch: WatchCounts,
    /// One entry per configured (world, environment), defaults included;
    /// `None` while `schedule.json` is not loaded.
    pub schedule: Option<Vec<ScheduleView>>,
    /// The state of `schedule_database.json` and what in either schedule file
    /// is never due (`/schedule`).
    pub database_schedule: DatabaseScheduleView,
    pub published_at: Timestamp,
}

/// `/schedule`'s `database_schedule`: `state` `ABSENT` | `LOADED` |
/// `UNLOADABLE`, and one sentence per finding (an unloadable file, an entry
/// that is never due).
#[derive(Debug, Clone, Default, PartialEq, Eq, serde::Serialize)]
pub struct DatabaseScheduleView {
    pub state: &'static str,
    pub findings: Vec<String>,
}

/// One schedule entry as `/schedule` serves it: the stored entry (or the
/// default of a pair without one) and its next due slot at publish time.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct ScheduleView {
    pub guard_id: String,
    pub physical_environment_id: String,
    pub cadence: Cadence,
    pub last_due: Option<Timestamp>,
    pub last_run: Option<Timestamp>,
    pub catchup: bool,
    /// `None` for cadence `No`.
    pub next_due: Option<Timestamp>,
}

pub type Published = Arc<ArcSwap<Snapshot>>;

/// A running listener on its own thread.
pub struct Server {
    stop: Option<tokio::sync::oneshot::Sender<()>>,
    done: std::sync::mpsc::Receiver<()>,
    addr: SocketAddr,
}

struct Shared {
    identity: Identity,
    published: Published,
}

impl Server {
    /// Bind `127.0.0.1:<identity.port>` now (a port in use fails here) and
    /// serve on a new thread.
    pub fn start(identity: Identity, published: Published) -> io::Result<Self> {
        let listener = std::net::TcpListener::bind((LOOPBACK, identity.port))?;
        listener.set_nonblocking(true)?;
        let addr = listener.local_addr()?;
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()?;
        let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
        let (finished, done) = std::sync::mpsc::channel();
        let shared = Arc::new(Shared {
            identity,
            published,
        });
        std::thread::Builder::new()
            .name("epoptis-serve".into())
            .spawn(move || {
                runtime.block_on(async move {
                    let Ok(listener) = TcpListener::from_std(listener) else {
                        return;
                    };
                    let app = axum::Router::new().fallback(handle).with_state(shared);
                    let limited = Limited {
                        inner: listener,
                        permits: Arc::new(Semaphore::new(MAX_CONNECTIONS)),
                    };
                    let _ = axum::serve(limited, app)
                        .with_graceful_shutdown(async move {
                            let _ = stopped.await;
                        })
                        .await;
                });
                let _ = finished.send(());
            })?;
        Ok(Self {
            stop: Some(stop),
            done,
            addr,
        })
    }

    pub fn local_addr(&self) -> SocketAddr {
        self.addr
    }

    /// Stop accepting, let open requests finish, and wait at most `wait`;
    /// `false` when connections were still open (they end with the process).
    pub fn shutdown(mut self, wait: Duration) -> bool {
        if let Some(stop) = self.stop.take() {
            let _ = stop.send(());
        }
        self.done.recv_timeout(wait).is_ok()
    }
}

async fn handle(State(shared): State<Arc<Shared>>, request: Request) -> Response {
    let snapshot = shared.published.load_full();
    let (parts, _body) = request.into_parts();
    answer(
        &shared.identity,
        &snapshot,
        &parts.method,
        &parts.uri,
        &parts.headers,
    )
}

/// The whole request rule set, as one function of the request head.
pub fn answer(
    identity: &Identity,
    snapshot: &Snapshot,
    method: &Method,
    uri: &Uri,
    headers: &HeaderMap,
) -> Response {
    let hosts: Vec<&HeaderValue> = headers.get_all(header::HOST).iter().collect();
    if hosts.len() != 1 || hosts[0].as_bytes() != identity.host().as_bytes() {
        return error(
            StatusCode::MISDIRECTED_REQUEST,
            None,
            "host",
            &format!("Host must be exactly {}", identity.host()),
        );
    }
    let origins: Vec<&HeaderValue> = headers.get_all(header::ORIGIN).iter().collect();
    let paired = match origins.as_slice() {
        [] => false,
        [one] if one.as_bytes() == identity.origin.as_bytes() => true,
        _ => {
            return error(
                StatusCode::FORBIDDEN,
                None,
                "origin",
                &format!("the only allowed Origin is {}", identity.origin),
            );
        }
    };
    let allow = paired.then_some(identity.origin.as_str());
    let declared = headers
        .get(header::CONTENT_LENGTH)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.trim().parse::<u64>().ok());
    if declared.is_some_and(|length| length > MAX_BODY) {
        return error(
            StatusCode::PAYLOAD_TOO_LARGE,
            allow,
            "body",
            &format!("request bodies are ignored and limited to {MAX_BODY} bytes"),
        );
    }
    let path = uri.path();
    if !ROUTES.contains(&path) {
        return error(
            StatusCode::NOT_FOUND,
            allow,
            "path",
            "routes: /health, /current, /batch, /schedule, /databases",
        );
    }
    if *method == Method::OPTIONS {
        return preflight(identity, paired, headers);
    }
    if *method != Method::GET {
        let mut response = error(
            StatusCode::METHOD_NOT_ALLOWED,
            allow,
            "method",
            "reads are GET only",
        );
        response
            .headers_mut()
            .insert(header::ALLOW, HeaderValue::from_static(ALLOWED_METHODS));
        return response;
    }
    let query = match parse_query(uri.query(), matches!(path, "/current" | "/schedule")) {
        Ok(query) => query,
        Err(detail) => return error(StatusCode::BAD_REQUEST, allow, "query", &detail),
    };
    let body = match path {
        "/health" => match nonce(headers) {
            Ok(nonce) => health(identity, snapshot, nonce),
            Err(detail) => return error(StatusCode::BAD_REQUEST, allow, "nonce", &detail),
        },
        "/current" => current(identity, snapshot, &query),
        "/schedule" => schedule(identity, snapshot, &query),
        "/databases" => databases(identity, snapshot),
        _ => batch(identity, snapshot),
    };
    json_response(StatusCode::OK, allow, &body)
}

/// OPTIONS on a route.
fn preflight(identity: &Identity, paired: bool, headers: &HeaderMap) -> Response {
    if !paired {
        let mut response = empty(StatusCode::NO_CONTENT);
        response
            .headers_mut()
            .insert(header::ALLOW, HeaderValue::from_static(ALLOWED_METHODS));
        return response;
    }
    let method = headers
        .get(header::ACCESS_CONTROL_REQUEST_METHOD)
        .map(HeaderValue::as_bytes);
    if method != Some(b"GET") {
        return error(
            StatusCode::FORBIDDEN,
            None,
            "preflight",
            "Access-Control-Request-Method must be GET",
        );
    }
    for value in headers.get_all(header::ACCESS_CONTROL_REQUEST_HEADERS) {
        let Ok(text) = value.to_str() else {
            return error(
                StatusCode::FORBIDDEN,
                None,
                "preflight",
                "unreadable request headers",
            );
        };
        for name in text.split(',').map(str::trim).filter(|n| !n.is_empty()) {
            if !ALLOWED_HEADERS.contains(&name.to_ascii_lowercase().as_str()) {
                return error(
                    StatusCode::FORBIDDEN,
                    None,
                    "preflight",
                    &format!(
                        "request header {name:?} is not allowed (allowed: {})",
                        ALLOWED_HEADERS.join(", ")
                    ),
                );
            }
        }
    }
    let mut response = empty(StatusCode::NO_CONTENT);
    let h = response.headers_mut();
    set(h, header::ACCESS_CONTROL_ALLOW_ORIGIN, &identity.origin);
    set(h, header::ACCESS_CONTROL_ALLOW_METHODS, ALLOWED_METHODS);
    set(
        h,
        header::ACCESS_CONTROL_ALLOW_HEADERS,
        &ALLOWED_HEADERS.join(", "),
    );
    set(
        h,
        header::ACCESS_CONTROL_MAX_AGE,
        &PREFLIGHT_MAX_AGE.to_string(),
    );
    set(
        h,
        header::VARY,
        "Origin, Access-Control-Request-Method, Access-Control-Request-Headers",
    );
    response
}

/// `/health`'s optional nonce: absent is `None`; present must be one header
/// of 1..=[`NONCE_MAX`] ASCII letters, digits, `-` or `_`.
fn nonce(headers: &HeaderMap) -> Result<Option<String>, String> {
    let values: Vec<&HeaderValue> = headers.get_all(NONCE_HEADER).iter().collect();
    match values.as_slice() {
        [] => Ok(None),
        [one] => {
            let bytes = one.as_bytes();
            if (1..=NONCE_MAX).contains(&bytes.len())
                && bytes
                    .iter()
                    .all(|b| b.is_ascii_alphanumeric() || *b == b'-' || *b == b'_')
            {
                Ok(Some(String::from_utf8_lossy(bytes).into_owned()))
            } else {
                Err(format!(
                    "{NONCE_HEADER} must be 1..={NONCE_MAX} of A-Z a-z 0-9 - _"
                ))
            }
        }
        _ => Err(format!("{NONCE_HEADER} must be sent once")),
    }
}

/// Query parameters: `_` (a cache buster, ignored) on every route; `guard`
/// and `physical_id` on `/current` and `/schedule`. Each at most once; values within
/// [`QUERY_VALUE_MAX`] and the charset; no percent-encoding.
fn parse_query(query: Option<&str>, filters: bool) -> Result<Vec<(String, String)>, String> {
    let mut out: Vec<(String, String)> = Vec::new();
    for pair in query.unwrap_or("").split('&').filter(|p| !p.is_empty()) {
        let (name, value) = pair.split_once('=').unwrap_or((pair, ""));
        let known = name == "_" || (filters && (name == "guard" || name == "physical_id"));
        if !known {
            return Err(format!("unknown query parameter {name:?}"));
        }
        if out.iter().any(|(seen, _)| seen == name) {
            return Err(format!("query parameter {name:?} given twice"));
        }
        if value.len() > QUERY_VALUE_MAX
            || !value
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.@".contains(&b))
        {
            return Err(format!(
                "query parameter {name:?} must be at most {QUERY_VALUE_MAX} of A-Z a-z 0-9 - _ . @"
            ));
        }
        out.push((name.to_string(), value.to_string()));
    }
    Ok(out)
}

fn health(identity: &Identity, snapshot: &Snapshot, nonce: Option<String>) -> Value {
    let projection = &snapshot.projection;
    let current = projection.current.as_ref();
    let readiness = if projection.pause.is_some() {
        "PAUSED"
    } else if current.is_none() {
        "NOT_LOADED"
    } else {
        "READY"
    };
    json!({
        "service": SERVICE,
        "version": env!("CARGO_PKG_VERSION"),
        "instance": identity.instance,
        "start_id": identity.start_id,
        "started_at": identity.started_at,
        "origin": identity.origin,
        "control": identity.control,
        "roots": identity.roots,
        "nonce": nonce,
        "readiness": readiness,
        "recovery": current.map(|c| c.recovery.state),
        "pause": projection.pause.as_ref().map(|p| json!({
            "reason": p.reason.as_str(),
            "detail": p.detail,
        })),
        "watch": snapshot.watch,
        "collector": {
            "active": snapshot.active,
            "queued": snapshot.queued.len(),
            "waiting": snapshot.waiting.len(),
        },
        "last_collection_at": current
            .and_then(|c| c.last_attempt.as_ref())
            .and_then(|a| a.finished_at),
        "generation": current.map(|c| c.generation),
        "schema_version": SCHEMA_VERSION,
        "published_at": snapshot.published_at,
    })
}

fn current(identity: &Identity, snapshot: &Snapshot, query: &[(String, String)]) -> Value {
    let wanted = |name: &str| {
        query
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, v)| v.as_str())
    };
    let (guard, physical) = (wanted("guard"), wanted("physical_id"));
    let projection = &snapshot.projection;
    let current = projection.current.as_ref().map(|current| {
        if guard.is_none() && physical.is_none() {
            return serde_json::to_value(current).unwrap_or(Value::Null);
        }
        let mut filtered = current.clone();
        filtered.subjects.retain(|s| {
            guard.is_none_or(|g| s.guard == g) && physical.is_none_or(|p| s.physical_id == p)
        });
        serde_json::to_value(&filtered).unwrap_or(Value::Null)
    });
    json!({
        "instance": identity.instance,
        "pause": projection.pause,
        "current": current,
        "published_at": snapshot.published_at,
    })
}

fn schedule(identity: &Identity, snapshot: &Snapshot, query: &[(String, String)]) -> Value {
    let wanted = |name: &str| {
        query
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, v)| v.as_str())
    };
    let (guard, physical) = (wanted("guard"), wanted("physical_id"));
    let entries = snapshot.schedule.as_ref().map(|entries| {
        entries
            .iter()
            .filter(|e| {
                guard.is_none_or(|g| e.guard_id == g)
                    && physical.is_none_or(|p| e.physical_environment_id == p)
            })
            .collect::<Vec<_>>()
    });
    json!({
        "instance": identity.instance,
        "entries": entries,
        "database_schedule": snapshot.database_schedule,
        "published_at": snapshot.published_at,
    })
}

/// `/databases`: one entry per environment, the own database subject and the
/// relayed ones (`relay::Board::view`). Without a board every other
/// environment reads as not configured for relay.
fn databases(identity: &Identity, snapshot: &Snapshot) -> Value {
    match &identity.relay {
        Some(board) => board.view(
            &identity.instance,
            &snapshot.projection,
            snapshot.published_at,
        ),
        None => crate::relay::Board::new(None, Vec::new(), Vec::new()).view(
            &identity.instance,
            &snapshot.projection,
            snapshot.published_at,
        ),
    }
}

fn batch(identity: &Identity, snapshot: &Snapshot) -> Value {
    let current = snapshot.projection.current.as_ref();
    json!({
        "instance": identity.instance,
        "generation": current.map(|c| c.generation),
        "active": snapshot.active,
        "queued": snapshot.queued.iter().map(|(key, trigger)| json!({
            "guard": key.guard,
            "physical_id": key.physical_id,
            "trigger": trigger,
        })).collect::<Vec<_>>(),
        "waiting": snapshot.waiting,
        "last_attempt": current.and_then(|c| c.last_attempt.as_ref()),
        "published_at": snapshot.published_at,
    })
}

fn set(headers: &mut HeaderMap, name: HeaderName, value: &str) {
    if let Ok(value) = HeaderValue::from_str(value) {
        headers.insert(name, value);
    }
}

fn empty(status: StatusCode) -> Response {
    let mut response = Response::new(Body::empty());
    *response.status_mut() = status;
    common(response.headers_mut());
    response
}

fn json_response(status: StatusCode, allow: Option<&str>, body: &Value) -> Response {
    let bytes = serde_json::to_vec(body).unwrap_or_default();
    let mut response = Response::new(Body::from(bytes));
    *response.status_mut() = status;
    let h = response.headers_mut();
    common(h);
    h.insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("application/json"),
    );
    if let Some(origin) = allow {
        set(h, header::ACCESS_CONTROL_ALLOW_ORIGIN, origin);
    }
    response
}

fn error(status: StatusCode, allow: Option<&str>, code: &str, detail: &str) -> Response {
    json_response(status, allow, &json!({ "error": code, "detail": detail }))
}

fn common(h: &mut HeaderMap) {
    h.insert(header::VARY, HeaderValue::from_static("Origin"));
    h.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-store"));
    h.insert(
        header::X_CONTENT_TYPE_OPTIONS,
        HeaderValue::from_static("nosniff"),
    );
}

/// The listener with a connection bound: at most [`MAX_CONNECTIONS`] at once.
struct Limited {
    inner: TcpListener,
    permits: Arc<Semaphore>,
}

impl axum::serve::Listener for Limited {
    type Io = Guarded;
    type Addr = SocketAddr;

    async fn accept(&mut self) -> (Self::Io, Self::Addr) {
        loop {
            let Ok(permit) = self.permits.clone().acquire_owned().await else {
                // The semaphore is never closed; wait instead of spinning.
                tokio::time::sleep(Duration::from_secs(1)).await;
                continue;
            };
            match self.inner.accept().await {
                Ok((stream, addr)) => {
                    let _ = stream.set_nodelay(true);
                    return (Guarded::new(stream, permit), addr);
                }
                Err(_) => tokio::time::sleep(Duration::from_millis(50)).await,
            }
        }
    }

    fn local_addr(&self) -> io::Result<Self::Addr> {
        self.inner.local_addr()
    }
}

/// One connection: its permit, and closed after [`IDLE`] without progress.
struct Guarded {
    stream: TcpStream,
    idle: Pin<Box<tokio::time::Sleep>>,
    _permit: OwnedSemaphorePermit,
}

impl Guarded {
    fn new(stream: TcpStream, permit: OwnedSemaphorePermit) -> Self {
        Self {
            stream,
            idle: Box::pin(tokio::time::sleep(IDLE)),
            _permit: permit,
        }
    }

    /// Progress resets the idle deadline; no progress past it is an error.
    fn guard<T>(&mut self, cx: &mut Context<'_>, poll: Poll<io::Result<T>>) -> Poll<io::Result<T>> {
        match poll {
            Poll::Ready(result) => {
                self.idle.as_mut().reset(tokio::time::Instant::now() + IDLE);
                Poll::Ready(result)
            }
            Poll::Pending => match self.idle.as_mut().poll(cx) {
                Poll::Ready(()) => Poll::Ready(Err(io::Error::new(
                    io::ErrorKind::TimedOut,
                    "connection idle",
                ))),
                Poll::Pending => Poll::Pending,
            },
        }
    }
}

impl AsyncRead for Guarded {
    fn poll_read(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &mut ReadBuf<'_>,
    ) -> Poll<io::Result<()>> {
        let this = self.get_mut();
        let poll = Pin::new(&mut this.stream).poll_read(cx, buf);
        this.guard(cx, poll)
    }
}

impl AsyncWrite for Guarded {
    fn poll_write(
        self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &[u8],
    ) -> Poll<io::Result<usize>> {
        let this = self.get_mut();
        let poll = Pin::new(&mut this.stream).poll_write(cx, buf);
        this.guard(cx, poll)
    }

    fn poll_flush(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        let this = self.get_mut();
        let poll = Pin::new(&mut this.stream).poll_flush(cx);
        this.guard(cx, poll)
    }

    fn poll_shutdown(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        Pin::new(&mut self.get_mut().stream).poll_shutdown(cx)
    }
}

#[cfg(test)]
mod tests;
