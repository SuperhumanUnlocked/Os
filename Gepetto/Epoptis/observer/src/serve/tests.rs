//! The read listener on a real loopback port, spoken to in raw HTTP/1.1.

use std::io::{Read as _, Write as _};
use std::net::TcpStream;
use std::time::{Duration, Instant};

use super::*;
use crate::state::batch::{ObservedFacts, Outcome, SubjectDescriptor};
use crate::state::freshness::FreshnessPolicy;
use crate::state::model::{Conformity, Current, Fact, FactSource, SourceKind};
use crate::state::{CURRENT_FILE, Store};

const INSTANCE: &str = "lane-1";

/// (case, method, path, request headers, status, allow-origin)
type CorsCase<'a> = (
    &'a str,
    &'a str,
    &'a str,
    Vec<(&'a str, &'a str)>,
    u16,
    Option<&'a str>,
);

/// A free loopback port whose paired Os port is valid.
fn free_port() -> u16 {
    loop {
        let port = std::net::TcpListener::bind((LOOPBACK, 0))
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        if port_contract::os_port(port).is_some() {
            return port;
        }
    }
}

/// status, headers (lowercase names), body
struct Reply {
    status: u16,
    headers: Vec<(String, String)>,
    body: String,
}

impl Reply {
    fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, v)| v.as_str())
    }

    fn json(&self) -> Value {
        serde_json::from_str(&self.body).unwrap_or(Value::Null)
    }
}

/// One request on a fresh connection; `Host: 127.0.0.1:<port>` unless the
/// headers name another `Host`.
fn send(port: u16, method: &str, target: &str, headers: &[(&str, &str)]) -> Reply {
    let mut stream = TcpStream::connect((LOOPBACK, port)).unwrap();
    stream
        .set_read_timeout(Some(Duration::from_secs(10)))
        .unwrap();
    let mut head = format!("{method} {target} HTTP/1.1\r\n");
    if !headers.iter().any(|(n, _)| n.eq_ignore_ascii_case("host")) {
        head.push_str(&format!("Host: {LOOPBACK}:{port}\r\n"));
    }
    for (name, value) in headers {
        head.push_str(&format!("{name}: {value}\r\n"));
    }
    head.push_str("Connection: close\r\n\r\n");
    stream.write_all(head.as_bytes()).unwrap();
    let mut raw = Vec::new();
    stream.read_to_end(&mut raw).unwrap();
    parse(&raw)
}

fn parse(raw: &[u8]) -> Reply {
    let text = String::from_utf8_lossy(raw);
    let (head, body) = text.split_once("\r\n\r\n").unwrap_or((&text, ""));
    let mut lines = head.split("\r\n");
    let status = lines
        .next()
        .and_then(|l| l.split(' ').nth(1))
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    let headers = lines
        .filter_map(|l| l.split_once(':'))
        .map(|(n, v)| (n.trim().to_ascii_lowercase(), v.trim().to_string()))
        .collect();
    Reply {
        status,
        headers,
        body: body.to_string(),
    }
}

fn fact(kind: SourceKind, value: &str, as_of: Timestamp) -> Option<Fact> {
    Some(Fact {
        value: value.into(),
        source: FactSource {
            kind,
            reference: "probe".into(),
        },
        as_of,
    })
}

/// A store with one committed batch over two subjects.
fn committed_store(dir: &std::path::Path) -> Store {
    let now = Timestamp::now();
    let (mut store, _) = Store::open(dir, INSTANCE, FreshnessPolicy::RULED, now).unwrap();
    let keys: Vec<SubjectKey> = ["uv-world-root", "uv-world-assessment"]
        .iter()
        .map(|guard| SubjectKey {
            guard: (*guard).into(),
            physical_id: "lane_1".into(),
        })
        .collect();
    let selection: Vec<SubjectDescriptor> = keys
        .iter()
        .map(|key| SubjectDescriptor {
            key: key.clone(),
            host_id: "host-a".into(),
            environment_aliases: vec!["lane_1".into()],
            client_refs: None,
        })
        .collect();
    store.begin(&selection, now).unwrap();
    let outcomes: Vec<(SubjectKey, Outcome)> = keys
        .iter()
        .map(|key| {
            (
                key.clone(),
                Outcome::Observed(ObservedFacts {
                    installed: fact(SourceKind::LocalInspection, "1.0", now),
                    declared: fact(SourceKind::Declaration, "1.0", now),
                    latest: fact(SourceKind::UpstreamRegistry, "1.1", now),
                    conformity: Conformity::Conforms,
                    source_identity: None,
                    rows: Vec::new(),
                    world_checks: None,
                    database_rows: Vec::new(),
                }),
            )
        })
        .collect();
    store.complete(&outcomes, now).unwrap();
    store
}

/// The published schedule of [`listen`]: one pair at its default, one set.
fn schedule_view(due: Timestamp) -> Vec<ScheduleView> {
    vec![
        ScheduleView {
            guard_id: "uv-world-root".into(),
            physical_environment_id: "lane_1".into(),
            cadence: Cadence::Daily,
            last_due: Some(due),
            last_run: None,
            catchup: true,
            next_due: Some(due.plus(Duration::from_secs(86_400))),
        },
        ScheduleView {
            guard_id: "uv-world-root".into(),
            physical_environment_id: "lane_2".into(),
            cadence: Cadence::No,
            last_due: None,
            last_run: None,
            catchup: false,
            next_due: None,
        },
    ]
}

/// A listener over `store` on a free port.
fn listen(store: &Store) -> (Server, Identity) {
    let mut identity = Identity::new(INSTANCE, free_port()).unwrap();
    identity.roots = vec!["lane_1", "lane_2"];
    let published: Published = Arc::new(ArcSwap::from_pointee(Snapshot {
        projection: store.projection(),
        active: true,
        queued: vec![(
            SubjectKey {
                guard: "uv-world-root".into(),
                physical_id: "lane_2".into(),
            },
            "CHANGE_HINT",
        )],
        waiting: Vec::new(),
        database_schedule: Default::default(),
        watch: WatchCounts {
            scopes: 7,
            roots: 1,
            watched: 9,
            absent: 1,
            lost: 0,
            uncovered: 0,
        },
        schedule: Some(schedule_view(
            Timestamp::parse("2026-11-23T04:00:00.000Z").unwrap(),
        )),
        published_at: Timestamp::now(),
    }));
    let server = Server::start(identity.clone(), published).unwrap();
    (server, identity)
}

/// CORS: only the paired origin gets allow headers, a preflight only for GET
/// with the three allowed request headers; never a wildcard or credentials.
#[test]
fn only_the_paired_origin_is_served_cross_origin() {
    let dir = tempfile::tempdir().unwrap();
    let store = committed_store(dir.path());
    let (server, id) = listen(&store);
    let port = id.port;
    let paired = id.origin.as_str();
    let os = port_contract::os_port(port).unwrap();
    let foreign = format!("http://127.0.0.1:{}", os + 1);
    let localhost = format!("http://localhost:{os}");
    let all = "content-type, x-client-id, x-epoptis-nonce";
    let table: Vec<CorsCase> = vec![
        (
            "preflight, paired origin, the page's headers",
            "OPTIONS",
            "/health",
            vec![
                ("Origin", paired),
                ("Access-Control-Request-Method", "GET"),
                (
                    "Access-Control-Request-Headers",
                    "Content-Type, X-Client-Id, X-Epoptis-Nonce",
                ),
            ],
            204,
            Some(paired),
        ),
        (
            "preflight, paired origin, no request headers",
            "OPTIONS",
            "/current",
            vec![("Origin", paired), ("Access-Control-Request-Method", "GET")],
            204,
            Some(paired),
        ),
        (
            "preflight, foreign origin",
            "OPTIONS",
            "/health",
            vec![
                ("Origin", &foreign),
                ("Access-Control-Request-Method", "GET"),
            ],
            403,
            None,
        ),
        (
            "preflight, localhost form of the paired origin",
            "OPTIONS",
            "/health",
            vec![
                ("Origin", &localhost),
                ("Access-Control-Request-Method", "GET"),
            ],
            403,
            None,
        ),
        (
            "preflight without Access-Control-Request-Method",
            "OPTIONS",
            "/health",
            vec![("Origin", paired)],
            403,
            None,
        ),
        (
            "preflight asking for an extra request header",
            "OPTIONS",
            "/health",
            vec![
                ("Origin", paired),
                ("Access-Control-Request-Method", "GET"),
                (
                    "Access-Control-Request-Headers",
                    "x-client-id, authorization",
                ),
            ],
            403,
            None,
        ),
        (
            "preflight for a method that is not allowed",
            "OPTIONS",
            "/batch",
            vec![
                ("Origin", paired),
                ("Access-Control-Request-Method", "POST"),
            ],
            403,
            None,
        ),
        (
            "GET, paired origin",
            "GET",
            "/health",
            vec![("Origin", paired), ("X-Client-Id", "internal_0")],
            200,
            Some(paired),
        ),
        (
            "GET, foreign origin",
            "GET",
            "/current",
            vec![("Origin", &foreign)],
            403,
            None,
        ),
        (
            "GET, localhost origin",
            "GET",
            "/current",
            vec![("Origin", &localhost)],
            403,
            None,
        ),
        (
            "GET /schedule, paired origin",
            "GET",
            "/schedule",
            vec![("Origin", paired)],
            200,
            Some(paired),
        ),
        (
            "GET without Origin (no browser)",
            "GET",
            "/batch",
            vec![],
            200,
            None,
        ),
        (
            "POST, paired origin",
            "POST",
            "/health",
            vec![("Origin", paired), ("Content-Length", "0")],
            405,
            Some(paired),
        ),
    ];
    for (case, method, path, headers, status, allow) in table {
        let reply = send(port, method, path, &headers);
        assert_eq!(reply.status, status, "{case}: {}", reply.body);
        assert_eq!(reply.header("access-control-allow-origin"), allow, "{case}");
        assert!(
            reply.header("vary").is_some_and(|v| v.contains("Origin")),
            "{case}"
        );
        assert_eq!(
            reply.header("access-control-allow-credentials"),
            None,
            "{case}"
        );
        if status == 204 {
            assert_eq!(
                (
                    reply.header("access-control-allow-methods"),
                    reply.header("access-control-allow-headers"),
                    reply.header("access-control-max-age"),
                ),
                (Some("GET, OPTIONS"), Some(all), Some("600")),
                "{case}"
            );
        } else {
            assert_eq!(reply.header("access-control-allow-headers"), None, "{case}");
        }
    }
    assert!(server.shutdown(SHUTDOWN_WAIT));
}

/// Host: exactly `127.0.0.1:<port>`, else 421 (DNS-rebinding defence).
#[test]
fn the_host_must_be_the_listener_itself() {
    let dir = tempfile::tempdir().unwrap();
    let store = committed_store(dir.path());
    let (server, id) = listen(&store);
    let port = id.port;
    let right = format!("127.0.0.1:{port}");
    let localhost = format!("localhost:{port}");
    let other_port = format!("127.0.0.1:{}", port.wrapping_add(1));
    let rebound = format!("observer.example:{port}");
    for (case, host, status) in [
        ("the listener itself", right.as_str(), 200),
        ("localhost form", localhost.as_str(), 421),
        ("another port", other_port.as_str(), 421),
        ("a rebound name", rebound.as_str(), 421),
        ("no port", "127.0.0.1", 421),
    ] {
        let reply = send(port, "GET", "/health", &[("Host", host)]);
        assert_eq!(reply.status, status, "{case}: {}", reply.body);
    }
    assert!(server.shutdown(SHUTDOWN_WAIT));
}

/// `/health`: a valid nonce is echoed, none is `null`, anything else is 400.
#[test]
fn health_echoes_a_valid_nonce_and_refuses_others() {
    let dir = tempfile::tempdir().unwrap();
    let store = committed_store(dir.path());
    let (server, id) = listen(&store);
    let longest = "n".repeat(NONCE_MAX);
    let too_long = "n".repeat(NONCE_MAX + 1);
    for (case, nonce, status, echo) in [
        ("none", None, 200, Value::Null),
        ("valid", Some("aB3-_x"), 200, json!("aB3-_x")),
        ("longest", Some(longest.as_str()), 200, json!(longest)),
        ("too long", Some(too_long.as_str()), 400, Value::Null),
        ("outside the charset", Some("a b"), 400, Value::Null),
        ("empty", Some(""), 400, Value::Null),
    ] {
        let headers: Vec<(&str, &str)> =
            nonce.map(|n| ("X-Epoptis-Nonce", n)).into_iter().collect();
        let reply = send(id.port, "GET", "/health", &headers);
        assert_eq!(reply.status, status, "{case}: {}", reply.body);
        if status == 200 {
            assert_eq!(reply.json()["nonce"], echo, "{case}");
        } else {
            assert_eq!(reply.json()["error"], "nonce", "{case}");
        }
    }
    assert!(server.shutdown(SHUTDOWN_WAIT));
}

/// Paths, methods, query parameters and bodies.
#[test]
fn routes_answer_get_only_and_bound_their_input() {
    let dir = tempfile::tempdir().unwrap();
    let store = committed_store(dir.path());
    let (server, id) = listen(&store);
    let big = (MAX_BODY + 1).to_string();
    let long_value = format!("/current?guard={}", "g".repeat(QUERY_VALUE_MAX + 1));
    for (case, method, target, headers, status) in [
        ("health", "GET", "/health", vec![], 200),
        ("current", "GET", "/current", vec![], 200),
        ("batch", "GET", "/batch", vec![], 200),
        ("schedule", "GET", "/schedule", vec![], 200),
        (
            "schedule filters",
            "GET",
            "/schedule?guard=uv-world-root&physical_id=lane_1&_=1",
            vec![],
            200,
        ),
        (
            "unknown schedule parameter",
            "GET",
            "/schedule?cadence=Daily",
            vec![],
            400,
        ),
        ("cache buster", "GET", "/health?_=123", vec![], 200),
        ("unknown path", "GET", "/state", vec![], 404),
        ("prefix of a route", "GET", "/health/x", vec![], 404),
        (
            "unknown path, other method",
            "POST",
            "/run",
            vec![("Content-Length", "0")],
            404,
        ),
        ("PUT", "PUT", "/current", vec![("Content-Length", "0")], 405),
        ("DELETE", "DELETE", "/batch", vec![], 405),
        ("HEAD", "HEAD", "/health", vec![], 405),
        (
            "unknown query parameter",
            "GET",
            "/current?scan=1",
            vec![],
            400,
        ),
        (
            "filter on another route",
            "GET",
            "/batch?guard=x",
            vec![],
            400,
        ),
        (
            "parameter twice",
            "GET",
            "/current?guard=a&guard=b",
            vec![],
            400,
        ),
        (
            "percent-encoded value",
            "GET",
            "/current?guard=a%20b",
            vec![],
            400,
        ),
        ("value too long", "GET", long_value.as_str(), vec![], 400),
        (
            "small body, ignored",
            "GET",
            "/health",
            vec![("Content-Length", "0")],
            200,
        ),
        (
            "body above the limit",
            "GET",
            "/health",
            vec![("Content-Length", big.as_str())],
            413,
        ),
    ] {
        let reply = send(id.port, method, target, &headers);
        assert_eq!(reply.status, status, "{case}: {}", reply.body);
        if status == 405 {
            assert_eq!(reply.header("allow"), Some("GET, OPTIONS"), "{case}");
        }
    }
    assert!(server.shutdown(SHUTDOWN_WAIT));
}

/// `/current` is the committed `current.json` (whole, or filtered by guard and
/// physical id); `/batch` and `/health` carry the published activity.
#[test]
fn reads_equal_the_committed_state() {
    let dir = tempfile::tempdir().unwrap();
    let store = committed_store(dir.path());
    let (server, id) = listen(&store);
    let on_disk: Value =
        serde_json::from_slice(&std::fs::read(dir.path().join(CURRENT_FILE)).unwrap()).unwrap();
    let current = send(id.port, "GET", "/current", &[]).json();
    assert_eq!(current["current"], on_disk);
    assert_eq!(current["pause"], Value::Null);

    let filtered = send(
        id.port,
        "GET",
        "/current?guard=uv-world-assessment&physical_id=lane_1",
        &[],
    )
    .json();
    let mut expected: Current = serde_json::from_value(on_disk.clone()).unwrap();
    expected
        .subjects
        .retain(|s| s.guard == "uv-world-assessment");
    assert_eq!(
        filtered["current"],
        serde_json::to_value(&expected).unwrap()
    );
    let none = send(id.port, "GET", "/current?physical_id=lane_2", &[]).json();
    assert_eq!(none["current"]["subjects"], json!([]));

    let batch = send(id.port, "GET", "/batch", &[]).json();
    assert_eq!(batch["last_attempt"], on_disk["last_attempt"]);
    assert_eq!(
        (&batch["active"], &batch["queued"], &batch["generation"]),
        (
            &json!(true),
            &json!([{"guard": "uv-world-root", "physical_id": "lane_2", "trigger": "CHANGE_HINT"}]),
            &on_disk["generation"]
        )
    );

    // `/schedule`: every published entry, defaults included, or the filtered
    // ones.
    let due = Timestamp::parse("2026-11-23T04:00:00.000Z").unwrap();
    let all = serde_json::to_value(schedule_view(due)).unwrap();
    for (case, target, entries) in [
        ("all", "/schedule", all.clone()),
        (
            "by environment",
            "/schedule?physical_id=lane_2",
            json!([all[1]]),
        ),
        ("by guard", "/schedule?guard=uv-world-root", all.clone()),
        ("no match", "/schedule?guard=caddy", json!([])),
    ] {
        let reply = send(id.port, "GET", target, &[]).json();
        assert_eq!(reply["entries"], entries, "{case}");
        assert_eq!(reply["instance"], INSTANCE, "{case}");
    }
    assert_eq!(
        all[0],
        json!({"guard_id": "uv-world-root", "physical_environment_id": "lane_1",
               "cadence": "Daily", "last_due": "2026-11-23T04:00:00.000Z", "last_run": null,
               "catchup": true, "next_due": "2026-11-24T04:00:00.000Z"}),
        "the wire shape"
    );

    let health = send(id.port, "GET", "/health", &[]).json();
    for (field, value) in [
        ("service", json!(SERVICE)),
        ("instance", json!(INSTANCE)),
        ("start_id", json!(id.start_id)),
        ("origin", json!(id.origin)),
        ("readiness", json!("READY")),
        ("recovery", json!("NORMAL")),
        ("generation", on_disk["generation"].clone()),
        ("schema_version", json!(SCHEMA_VERSION)),
        ("roots", json!(["lane_1", "lane_2"])),
        (
            "last_collection_at",
            on_disk["last_attempt"]["finished_at"].clone(),
        ),
        (
            "collector",
            json!({"active": true, "queued": 1, "waiting": 0}),
        ),
        (
            "watch",
            json!({"scopes": 7, "roots": 1, "watched": 9, "absent": 1, "lost": 0, "uncovered": 0}),
        ),
    ] {
        assert_eq!(health[field], value, "{field}");
    }
    assert!(server.shutdown(SHUTDOWN_WAIT));
}

/// At most MAX_CONNECTIONS connections are served at once; an idle one is
/// closed after IDLE, which frees its place.
#[test]
fn connections_are_bounded_and_idle_ones_are_closed() {
    let dir = tempfile::tempdir().unwrap();
    let store = committed_store(dir.path());
    let (server, id) = listen(&store);
    let idle: Vec<TcpStream> = (0..MAX_CONNECTIONS)
        .map(|_| TcpStream::connect((LOOPBACK, id.port)).unwrap())
        .collect();
    std::thread::sleep(Duration::from_millis(300));
    let mut waiting = TcpStream::connect((LOOPBACK, id.port)).unwrap();
    waiting
        .write_all(
            format!(
                "GET /health HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
                id.port
            )
            .as_bytes(),
        )
        .unwrap();
    waiting
        .set_read_timeout(Some(Duration::from_secs(2)))
        .unwrap();
    let mut first = [0u8; 1];
    assert!(
        waiting.read(&mut first).is_err(),
        "a connection beyond the bound waits"
    );
    let started = Instant::now();
    waiting
        .set_read_timeout(Some(IDLE + Duration::from_secs(5)))
        .unwrap();
    let mut raw = Vec::new();
    waiting.read_to_end(&mut raw).unwrap();
    assert_eq!(parse(&raw).status, 200);
    assert!(started.elapsed() < IDLE + Duration::from_secs(2));
    for mut stream in idle {
        stream
            .set_read_timeout(Some(Duration::from_secs(5)))
            .unwrap();
        let mut buf = [0u8; 16];
        assert_eq!(
            stream.read(&mut buf).unwrap_or(0),
            0,
            "idle connection closed"
        );
    }
    assert!(server.shutdown(SHUTDOWN_WAIT));
}
