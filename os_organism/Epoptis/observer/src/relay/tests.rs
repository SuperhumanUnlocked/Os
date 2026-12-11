//! The relay: admission of a peer's answer, the HTTP bounds against stand-in
//! peers on loopback, the board's states and the threads' pace and stop.
//!
//! `fixtures/database-subject.json` is the subject `database@lane_1` as Lane 1's
//! Observer committed it (generation 128, 2026-12-01); peers' answers are
//! built around it (re-attributed to the peer's environment where needed).

use std::io::{BufRead as _, BufReader};
use std::net::TcpListener;
use std::sync::atomic::AtomicUsize;

use super::*;
use crate::state::model::{Conformity, Recovery, Writer};

const SUBJECT: &str = include_str!("fixtures/database-subject.json");

fn subject_for(environment: &str) -> Value {
    let mut subject: Value = serde_json::from_str(SUBJECT).unwrap();
    subject["physical_id"] = json!(environment);
    for row in subject["database_rows"].as_array_mut().unwrap() {
        let binding = row["binding"].as_str().unwrap().to_string();
        let rest = binding.split_once('|').unwrap().1;
        row["binding"] = json!(format!("{environment}|{rest}"));
    }
    subject
}

/// A `/current?guard=database` answer of `instance` with `subjects`.
fn answer(instance: &str, schema: u32, subjects: Vec<Value>) -> Value {
    json!({
        "instance": instance,
        "pause": null,
        "current": {
            "schema_version": schema,
            "writer": {"name": "epoptis-observer", "version": "0.0.0"},
            "instance": instance,
            "generation": 128,
            "committed_at": "2026-12-01T02:42:14.205Z",
            "recovery": {"state": "NORMAL", "pause": null},
            "last_attempt": null,
            "subjects": subjects,
        },
        "published_at": "2026-12-01T02:42:15.000Z",
    })
}

fn lane_2() -> Peer {
    Peer {
        instance: "lane-2".into(),
        port: 0,
        environment: RootKey::Lane2,
    }
}

fn good() -> Value {
    answer("lane-2", SCHEMA_VERSION, vec![subject_for("lane_2")])
}

fn admitted(value: &Value) -> Result<Admitted, String> {
    admit(&lane_2(), value.to_string().as_bytes())
}

// --- admission -------------------------------------------------------------------

#[test]
fn the_peers_own_observation_is_admitted_with_its_times() {
    let admitted = admitted(&good()).unwrap();
    assert_eq!(admitted.state, EnvironmentState::Observed);
    assert_eq!(admitted.schema_version, Some(5));
    assert_eq!(admitted.generation, Some(128));
    assert_eq!(
        admitted.committed_at,
        Timestamp::parse("2026-12-01T02:42:14.205Z")
    );
    let subject = admitted.subject.unwrap();
    assert_eq!(subject.physical_id, "lane_2");
    assert_eq!(subject.conformity, Conformity::Conforms);
    assert_eq!(subject.database_rows.len(), 4);
    assert_eq!(
        subject.database_rows[0].observed_at,
        Timestamp::parse("2026-12-01T02:42:13.389Z"),
        "each row keeps its own observation time"
    );
}

#[test]
fn an_answer_that_is_not_the_configured_peers_own_is_not_verifiable() {
    let mut cases: Vec<(&str, Value)> = Vec::new();
    let mut v = good();
    v["instance"] = json!("lane-1");
    cases.push(("the answer names another instance", v));
    let mut v = good();
    v["current"]["instance"] = json!("production");
    cases.push(("the document belongs to another instance", v));
    cases.push((
        "the subject is of another environment",
        answer("lane-2", 5, vec![subject_for("production")]),
    ));
    let mut v = good();
    v["current"]["subjects"][0]["physical_id"] = json!("lane_1");
    cases.push(("the subject is of another environment, its rows not", v));
    let mut v = good();
    v["current"]["subjects"][0]["database_rows"][1]["binding"] =
        json!("lane_1|sha256:x|d:\\a|d:\\a|-|-");
    cases.push(("a row is bound to another environment", v));
    let mut world = subject_for("lane_2");
    world["guard"] = json!("uv-world-root");
    world["database_rows"] = json!([]);
    cases.push((
        "the answer carries another guard",
        answer("lane-2", 5, vec![world]),
    ));
    cases.push((
        "two database subjects",
        answer(
            "lane-2",
            5,
            vec![subject_for("lane_2"), subject_for("lane_2")],
        ),
    ));
    let mut v = good();
    v["extra"] = json!(1);
    cases.push(("not the /current contract (extra key)", v));
    let mut v = good();
    v.as_object_mut().unwrap().remove("pause");
    cases.push(("not the /current contract (missing key)", v));
    cases.push((
        "an unknown state schema",
        answer("lane-2", 6, vec![subject_for("lane_2")]),
    ));
    let mut v = good();
    v["current"]["subjects"][0]["unknown_field"] = json!(true);
    cases.push(("a field the closed state types do not know", v));
    let mut v = good();
    v["current"]["subjects"][0]["database_rows"][0]["schema"]["conformity"] = json!("conforming");
    cases.push(("an inner value in another spelling", v));
    let mut v = good();
    v["current"]["subjects"][0]["database_rows"][0]["observed_at"] =
        json!("2026-12-01T03:00:00.000Z");
    cases.push(("a row observed after its commit", v));
    let mut v = good();
    v["current"]["committed_at"] = Value::Null;
    cases.push(("a subject without a commit time", v));
    cases.push((
        "a schema-4 document with database rows",
        answer("lane-2", 4, vec![subject_for("lane_2")]),
    ));
    for (case, value) in cases {
        let refused = admitted(&value);
        assert!(refused.is_err(), "{case}: admitted {refused:?}");
    }
    for body in [&b"not json"[..], b"[1,2]", b"{}"] {
        assert!(admit(&lane_2(), body).is_err());
    }
}

#[test]
fn a_verified_older_observer_is_not_supported_and_its_other_states_are_named() {
    // A v1.8.0 peer: state schema 4, no database subject.
    let older = admitted(&answer("lane-2", 4, vec![])).unwrap();
    assert_eq!(older.state, EnvironmentState::NotSupported);
    assert!(older.reason.unwrap().contains("state schema 4"));
    assert_eq!(older.subject, None);

    let mut paused = good();
    paused["pause"] = json!({"reason": "CORRUPT_STATE", "detail": "current.json: not JSON"});
    let paused = admitted(&paused).unwrap();
    assert_eq!(paused.state, EnvironmentState::Paused);
    assert!(paused.subject.is_some(), "its last facts, frozen");

    let mut unloaded = good();
    unloaded["current"] = Value::Null;
    unloaded["pause"] = json!({"reason": "UNKNOWN_SCHEMA", "detail": "x"});
    assert_eq!(admitted(&unloaded).unwrap().state, EnvironmentState::Paused);
    unloaded["pause"] = Value::Null;
    assert_eq!(
        admitted(&unloaded).unwrap().state,
        EnvironmentState::NotObservedYet
    );

    assert_eq!(
        admitted(&answer("lane-2", 5, vec![])).unwrap().state,
        EnvironmentState::NotObservedYet
    );
    let mut never = subject_for("lane_2");
    never["last_success_at"] = Value::Null;
    never["database_rows"] = json!([]);
    assert_eq!(
        admitted(&answer("lane-2", 5, vec![never.clone()]))
            .unwrap()
            .state,
        EnvironmentState::NotObservedYet
    );
    never["error"] = json!({"origin": "OBSERVER", "code": "COLLECTION_FAILED",
                             "detail": "collector failed: MACHINE_CONFIG: x", "at": "2026-12-01T02:00:00.000Z"});
    let failed = admitted(&answer("lane-2", 5, vec![never])).unwrap();
    assert_eq!(failed.state, EnvironmentState::ObservationFailed);
    assert!(failed.reason.unwrap().starts_with("COLLECTION_FAILED: "));
}

// --- HTTP against stand-in peers ------------------------------------------------------

/// A stand-in peer on a free loopback port: each connection's request head is
/// read, then `respond` writes to it (or holds it). Returns the port and the
/// request count.
fn stand_in(
    respond: impl Fn(&mut std::net::TcpStream) + Send + Sync + 'static,
) -> (u16, Arc<AtomicUsize>) {
    let listener = TcpListener::bind((LOOPBACK, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let count = Arc::new(AtomicUsize::new(0));
    let seen = count.clone();
    let respond = Arc::new(respond);
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            seen.fetch_add(1, Ordering::SeqCst);
            let respond = respond.clone();
            std::thread::spawn(move || {
                let mut stream = stream;
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let mut line = String::new();
                while reader.read_line(&mut line).is_ok_and(|n| n > 0) && line != "\r\n" {
                    line.clear();
                }
                respond(&mut stream);
            });
        }
    });
    (port, count)
}

fn raw(head: &str, body: &[u8]) -> Vec<u8> {
    let mut out = head.as_bytes().to_vec();
    out.extend_from_slice(body);
    out
}

fn json_answer(body: &[u8]) -> Vec<u8> {
    raw(
        &format!(
            "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\n\r\n",
            body.len()
        ),
        body,
    )
}

fn serving(bytes: Vec<u8>) -> (u16, Arc<AtomicUsize>) {
    stand_in(move |stream| {
        let _ = stream.write_all(&bytes);
    })
}

fn fast() -> Settings {
    Settings {
        timeout: Duration::from_millis(800),
        connect_timeout: Duration::from_millis(300),
        max_bytes: 64 * 1024,
        interval: Duration::from_millis(300),
    }
}

#[test]
fn the_http_bounds_reject_what_is_not_one_complete_json_answer() {
    let stop = AtomicBool::new(false);
    let body = good().to_string().into_bytes();
    let (port, _) = serving(json_answer(&body));
    assert_eq!(fetch(port, &fast(), &stop).unwrap(), body);
    let peer = Peer { port, ..lane_2() };
    assert_eq!(
        attempt(&peer, &fast(), &stop).unwrap().state,
        EnvironmentState::Observed
    );

    // (case, raw answer, rejected or unreachable)
    let big = vec![b' '; 70 * 1024];
    let cases: Vec<(&str, Vec<u8>, bool)> = vec![
        (
            "a redirect",
            raw(
                "HTTP/1.1 302 Found\r\nlocation: http://127.0.0.1:1/current\r\ncontent-length: 0\r\n\r\n",
                b"",
            ),
            true,
        ),
        (
            "another status",
            raw(
                "HTTP/1.1 404 Not Found\r\ncontent-type: application/json\r\ncontent-length: 2\r\n\r\n",
                b"{}",
            ),
            true,
        ),
        ("an oversized answer", json_answer(&big), true),
        (
            "a chunked answer",
            raw(
                "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ntransfer-encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n",
                b"",
            ),
            true,
        ),
        (
            "not JSON",
            raw(
                "HTTP/1.1 200 OK\r\ncontent-type: text/html\r\ncontent-length: 2\r\n\r\n",
                b"<p",
            ),
            true,
        ),
        (
            "a short body",
            raw(
                "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 99\r\n\r\n",
                b"{}",
            ),
            true,
        ),
        ("garbage", b"SSH-2.0-OpenSSH\r\n\r\n".to_vec(), true),
        ("closed without an answer", Vec::new(), false),
    ];
    for (case, bytes, rejected) in cases {
        let (port, _) = serving(bytes);
        match fetch(port, &fast(), &stop) {
            Err(Failure::Rejected(_)) if rejected => {}
            Err(Failure::Unreachable(_)) if !rejected => {}
            other => panic!("{case}: {other:?}"),
        }
    }
    // A malformed or wrong body is fetched but not admitted.
    let (port, _) = serving(json_answer(b"{\"instance\":\"lane-2\"}"));
    assert!(matches!(
        attempt(&Peer { port, ..lane_2() }, &fast(), &stop),
        Err(Failure::Rejected(_))
    ));
    // A closed port: no answer.
    let closed = TcpListener::bind((LOOPBACK, 0)).unwrap();
    let port = closed.local_addr().unwrap().port();
    drop(closed);
    assert!(matches!(
        fetch(port, &fast(), &stop),
        Err(Failure::Unreachable(_))
    ));
}

/// A peer that accepts and never answers.
fn hanging() -> (u16, Arc<AtomicUsize>) {
    stand_in(|_stream| std::thread::sleep(Duration::from_secs(120)))
}

#[test]
fn a_hanging_peer_costs_at_most_the_timeout_and_a_stop_ends_it_at_once() {
    let stop = AtomicBool::new(false);
    let (port, _) = hanging();
    let started = Instant::now();
    assert!(matches!(
        fetch(port, &fast(), &stop),
        Err(Failure::Unreachable(_))
    ));
    let took = started.elapsed();
    assert!(
        took >= Duration::from_millis(700) && took < Duration::from_millis(1500),
        "{took:?}"
    );
    let stop = Arc::new(AtomicBool::new(false));
    let setter = stop.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(200));
        setter.store(true, Ordering::Relaxed);
    });
    let started = Instant::now();
    let slow = Settings {
        timeout: Duration::from_secs(30),
        ..fast()
    };
    assert_eq!(
        fetch(port, &slow, &stop),
        Err(Failure::Unreachable("stopped".into()))
    );
    assert!(
        started.elapsed() < Duration::from_millis(600),
        "{:?}",
        started.elapsed()
    );
}

// --- the board --------------------------------------------------------------------------

fn at(text: &str) -> Timestamp {
    Timestamp::parse(text).unwrap()
}

fn projection(current: Option<Current>, pause: Option<crate::state::model::Pause>) -> Projection {
    Projection {
        current,
        schedule: None,
        pause,
        database_schedule: crate::state::DatabaseSchedule::Absent,
    }
}

fn own_current(subjects: Vec<Value>) -> Current {
    serde_json::from_value(json!({
        "schema_version": 5,
        "writer": Writer::this_build(),
        "instance": "lane-1",
        "generation": 7,
        "committed_at": "2026-12-01T02:42:14.205Z",
        "recovery": Recovery::normal(),
        "last_attempt": null,
        "subjects": subjects,
    }))
    .unwrap()
}

fn board_of(configured: Vec<RootKey>) -> Board {
    Board::new(
        Some(RootKey::Lane1),
        configured,
        vec![
            Peer {
                instance: "production".into(),
                port: 1,
                environment: RootKey::Production,
            },
            lane_2(),
        ],
    )
}

fn entry_of(view: &Value, environment: &str) -> Value {
    view["environments"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["environment"] == environment)
        .cloned()
        .unwrap()
}

#[test]
fn a_relayed_observation_keeps_its_times_and_turns_not_current_when_the_peer_stops_answering() {
    let board = board_of(vec![RootKey::Production, RootKey::Lane1, RootKey::Lane2]);
    let lane_2_index = board
        .peers()
        .iter()
        .position(|p| p.environment == RootKey::Lane2)
        .unwrap();
    let view = |b: &Board| {
        b.view(
            "lane-1",
            &projection(None, None),
            at("2026-12-01T03:00:00.000Z"),
        )
    };
    let before = entry_of(&view(&board), "lane_2");
    assert_eq!(
        (&before["state"], &before["reason"]),
        (&json!("UNREACHABLE"), &json!("not asked yet"))
    );

    board.record(
        lane_2_index,
        Ok(admitted(&good()).unwrap()),
        at("2026-12-01T02:43:00.000Z"),
    );
    let observed = entry_of(&view(&board), "lane_2");
    assert_eq!(observed["state"], "OBSERVED");
    assert_eq!(observed["source"], "peer");
    assert_eq!(observed["instance"], "lane-2");
    assert_eq!(observed["conformity"], "CONFORMS");
    assert_eq!(observed["committed_at"], "2026-12-01T02:42:14.205Z");
    assert_eq!(observed["received_at"], "2026-12-01T02:43:00.000Z");
    assert_eq!(
        observed["subject"]["database_rows"][0]["observed_at"],
        "2026-12-01T02:42:13.389Z"
    );

    board.record(
        lane_2_index,
        Err(Failure::Unreachable("no connection: refused".into())),
        at("2026-12-01T02:44:00.000Z"),
    );
    let gone = entry_of(&view(&board), "lane_2");
    assert_eq!(gone["state"], "NOT_CURRENT");
    assert_eq!(
        gone["conformity"],
        Value::Null,
        "no conformity once not current"
    );
    assert_eq!(
        gone["committed_at"], "2026-12-01T02:42:14.205Z",
        "still attributed to its time"
    );
    assert_eq!(gone["received_at"], "2026-12-01T02:43:00.000Z");
    assert_eq!(gone["checked_at"], "2026-12-01T02:44:00.000Z");
    assert_eq!(gone["subject"]["physical_id"], "lane_2");
    assert!(
        gone["reason"]
            .as_str()
            .unwrap()
            .starts_with("no answer since 2026-12-01T02:43:00.000Z")
    );

    board.record(
        lane_2_index,
        Err(Failure::Rejected("the answer names instance \"x\"".into())),
        at("2026-12-01T02:45:00.000Z"),
    );
    let wrong = entry_of(&view(&board), "lane_2");
    assert_eq!(wrong["state"], "NOT_VERIFIABLE");
    assert_eq!(
        (&wrong["subject"], &wrong["conformity"]),
        (&Value::Null, &Value::Null)
    );
    board.record(
        lane_2_index,
        Err(Failure::Unreachable("refused".into())),
        at("2026-12-01T02:46:00.000Z"),
    );
    assert_eq!(
        entry_of(&view(&board), "lane_2")["state"],
        "UNREACHABLE",
        "nothing unverified is kept to show later"
    );
}

#[test]
fn every_environment_has_one_state_and_only_an_observed_one_carries_conformity() {
    let own = own_current(vec![{
        let mut s = subject_for("lane_1");
        s["conformity"] = json!("DRIFT");
        s
    }]);
    let board = board_of(vec![RootKey::Lane1, RootKey::Lane2]);
    let view = board.view(
        "lane-1",
        &projection(Some(own.clone()), None),
        at("2026-12-01T03:00:00.000Z"),
    );
    let entries = view["environments"].as_array().unwrap();
    assert_eq!(
        entries
            .iter()
            .map(|e| e["environment"].as_str().unwrap())
            .collect::<Vec<_>>(),
        ["production", "lane_1", "lane_2"]
    );
    let production = entry_of(&view, "production");
    assert_eq!(production["state"], "NOT_CONFIGURED", "no root");
    assert_eq!(
        (&production["subject"], &production["conformity"]),
        (&Value::Null, &Value::Null)
    );
    let lane_1 = entry_of(&view, "lane_1");
    assert_eq!(
        (&lane_1["state"], &lane_1["source"], &lane_1["conformity"]),
        (&json!("OBSERVED"), &json!("own"), &json!("DRIFT"))
    );
    assert_eq!(lane_1["generation"], 7);

    let paused = board.view(
        "lane-1",
        &projection(
            Some(own),
            Some(crate::state::model::Pause {
                reason: crate::state::model::PauseReason::InterruptedAttempt,
                detail: "x".into(),
                since: at("2026-12-01T02:00:00.000Z"),
            }),
        ),
        at("2026-12-01T03:00:00.000Z"),
    );
    let lane_1 = entry_of(&paused, "lane_1");
    assert_eq!(
        (&lane_1["state"], &lane_1["conformity"]),
        (&json!("PAUSED"), &Value::Null)
    );
    assert!(
        lane_1["subject"].is_object(),
        "the frozen facts, attributed"
    );

    let nobody = Board::new(
        Some(RootKey::Lane1),
        vec![RootKey::Lane1, RootKey::Lane2],
        vec![],
    );
    let view = nobody.view(
        "lane-1",
        &projection(Some(own_current(vec![])), None),
        at("2026-12-01T03:00:00.000Z"),
    );
    assert_eq!(
        entry_of(&view, "lane_2")["state"],
        "NOT_CONFIGURED",
        "no instance observes it"
    );
    assert_eq!(entry_of(&view, "lane_1")["state"], "NOT_OBSERVED_YET");
    for state in [
        EnvironmentState::Unreachable,
        EnvironmentState::NotSupported,
        EnvironmentState::NotObservedYet,
        EnvironmentState::ObservationFailed,
        EnvironmentState::NotVerifiable,
    ] {
        let board = board_of(vec![RootKey::Lane1, RootKey::Lane2]);
        let index = board
            .peers()
            .iter()
            .position(|p| p.environment == RootKey::Lane2)
            .unwrap();
        board.record(
            index,
            Ok(Admitted {
                state,
                reason: Some("x".into()),
                subject: Some(serde_json::from_value(subject_for("lane_2")).unwrap()),
                schema_version: Some(5),
                generation: Some(1),
                committed_at: None,
            }),
            at("2026-12-01T02:00:00.000Z"),
        );
        let e = entry_of(
            &board.view(
                "lane-1",
                &projection(None, None),
                at("2026-12-01T03:00:00.000Z"),
            ),
            "lane_2",
        );
        assert_eq!(
            (&e["subject"], &e["conformity"]),
            (&Value::Null, &Value::Null),
            "{state:?}"
        );
    }
}

#[test]
fn peers_come_from_the_machine_file_and_the_own_environment_is_never_relayed() {
    let roots = RootSet::new(
        vec![
            (RootKey::Production, PathBuf::from(r"D:\Prod\current")),
            (RootKey::Lane1, PathBuf::from(r"D:\Os")),
            (RootKey::Lane2, PathBuf::from(r"D:\Os2")),
        ],
        None,
    );
    let declared = vec![
        Declared {
            instance: "lane-2".into(),
            port: 28900,
            launcher_root: PathBuf::from(r"d:\os2\"),
        },
        Declared {
            instance: "production".into(),
            port: 8900,
            launcher_root: PathBuf::from(r"D:\Prod\current"),
        },
        Declared {
            instance: "spare".into(),
            port: 38900,
            launcher_root: PathBuf::from(r"D:\Elsewhere"),
        },
    ];
    let (peers, unasked) = super::peers(&declared, &roots);
    assert_eq!(
        peers
            .iter()
            .map(|p| (p.instance.as_str(), p.port, p.environment))
            .collect::<Vec<_>>(),
        [
            ("lane-2", 28900, RootKey::Lane2),
            ("production", 8900, RootKey::Production)
        ]
    );
    assert_eq!(unasked, ["spare"]);
    let board = Board::new(
        Some(RootKey::Lane2),
        vec![RootKey::Production, RootKey::Lane1, RootKey::Lane2],
        peers,
    );
    assert_eq!(
        board
            .peers()
            .iter()
            .map(|p| p.instance.as_str())
            .collect::<Vec<_>>(),
        ["production"],
        "the own environment is the own subject, never a relayed one"
    );
}

// --- the threads ------------------------------------------------------------------------

#[test]
fn one_request_per_peer_and_interval_a_hanging_peer_delays_no_other_and_a_stop_is_prompt() {
    let body = good().to_string().into_bytes();
    let (good_port, good_count) = serving(json_answer(&body));
    let (hang_port, hang_count) = hanging();
    let board = Arc::new(Board::new(
        Some(RootKey::Lane1),
        vec![RootKey::Production, RootKey::Lane1, RootKey::Lane2],
        vec![
            Peer {
                instance: "production".into(),
                port: hang_port,
                environment: RootKey::Production,
            },
            Peer {
                port: good_port,
                ..lane_2()
            },
        ],
    ));
    let settings = Settings {
        timeout: Duration::from_millis(800),
        connect_timeout: Duration::from_millis(300),
        max_bytes: 64 * 1024,
        interval: Duration::from_millis(400),
    };
    let relay = Relay::start(board.clone(), settings).unwrap();
    std::thread::sleep(Duration::from_millis(150));
    let view = board.view("lane-1", &projection(None, None), Timestamp::now());
    assert_eq!(
        entry_of(&view, "lane_2")["state"],
        "OBSERVED",
        "the answering peer is relayed at once, while the other hangs"
    );
    std::thread::sleep(Duration::from_millis(1850));
    // 2 s at one request per 400 ms from t=0: 5, or 6 at the boundary, to the answering peer.
    let (good, hang) = (
        good_count.load(Ordering::SeqCst),
        hang_count.load(Ordering::SeqCst),
    );
    assert!((4..=6).contains(&good), "answering peer: {good}");
    assert!(
        (2..=3).contains(&hang),
        "hanging peer (800 ms each, then the interval): {hang}"
    );
    // The board counts a request before it connects, a stand-in when it
    // accepts: at most one request per peer is between the two.
    let sent = board.requests() as usize;
    assert!(
        (good + hang..=good + hang + 2).contains(&sent),
        "no other request: {sent} sent, {good} + {hang} accepted"
    );
    let view = board.view("lane-1", &projection(None, None), Timestamp::now());
    assert_eq!(entry_of(&view, "production")["state"], "UNREACHABLE");
    let started = Instant::now();
    assert!(relay.shutdown(Duration::from_secs(2)));
    assert!(
        started.elapsed() < Duration::from_millis(500),
        "{:?}",
        started.elapsed()
    );
}
