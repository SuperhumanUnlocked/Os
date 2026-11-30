//! The state contract against real files in a temporary directory, and against
//! real processes killed at each commit step.

use std::collections::BTreeSet;
use std::io::{BufRead as _, BufReader};
use std::os::windows::fs::OpenOptionsExt as _;
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::Duration;

use super::batch::{BatchRefusal, ObservedFacts, Outcome, SubjectDescriptor};
use super::freshness::FreshnessPolicy;
use super::model::*;
use super::*;

const POLICY: FreshnessPolicy = FreshnessPolicy::RULED;
const INSTANCE: &str = "lane-1";
const HOUR_MS: u64 = 3_600_000;
const CHILD_DIR_ENV: &str = "EPOPTIS_OBSERVER_TEST_CRASH_DIR";

/// guard, conformity, freshness, activity, last_success_at, historical
type Verdict<'a> = (
    &'a str,
    Conformity,
    Freshness,
    Activity,
    Option<Timestamp>,
    bool,
);

fn at(hours: u64) -> Timestamp {
    Timestamp::parse("2026-11-22T00:00:00.000Z")
        .expect("valid base")
        .plus(Duration::from_millis(hours * HOUR_MS))
}

fn key(guard: &str) -> SubjectKey {
    SubjectKey {
        guard: guard.into(),
        physical_id: "D:/lane-1".into(),
    }
}

fn select(guards: &[&str]) -> Vec<SubjectDescriptor> {
    guards
        .iter()
        .map(|guard| SubjectDescriptor {
            key: key(guard),
            host_id: "host-a".into(),
            environment_aliases: vec!["lane-1".into()],
            client_refs: None,
        })
        .collect()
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

fn observed(installed: &str, declared: &str, conformity: Conformity, as_of: Timestamp) -> Outcome {
    Outcome::Observed(ObservedFacts {
        installed: fact(SourceKind::LocalInspection, installed, as_of),
        declared: fact(SourceKind::Declaration, declared, as_of),
        latest: fact(SourceKind::UpstreamRegistry, "9.9", as_of),
        conformity,
        source_identity: None,
        rows: Vec::new(),
        world_checks: None,
        database_rows: Vec::new(),
    })
}

fn failed(now: Timestamp) -> Outcome {
    Outcome::Unobserved(ObserverError::new(
        ObserverErrorCode::CollectionFailed,
        "collector exited 1",
        now,
    ))
}

fn open(dir: &Path, now: Timestamp) -> (Store, OpenReport) {
    Store::open(dir, INSTANCE, POLICY, now).expect("store opens")
}

fn on_disk(dir: &Path) -> Current {
    serde_json::from_slice(&std::fs::read(dir.join(CURRENT_FILE)).expect("current.json"))
        .expect("current.json is a Current")
}

fn entries(dir: &Path) -> BTreeSet<String> {
    std::fs::read_dir(dir)
        .expect("state dir lists")
        .map(|entry| {
            entry
                .expect("entry")
                .file_name()
                .to_string_lossy()
                .into_owned()
        })
        .collect()
}

fn names(list: &[&str]) -> BTreeSet<String> {
    list.iter().map(|name| (*name).to_string()).collect()
}

fn subject<'a>(current: &'a Current, guard: &str) -> &'a Subject {
    current.subject(&key(guard)).expect("subject present")
}

fn current_of(store: &Store) -> Current {
    store.projection().current.clone().expect("loaded")
}

/// One commit holds facts, Observer-made UNKNOWN and STALE side by side; a
/// failure never invents a last success and never shows its kept facts FRESH;
/// unselected subjects keep their own clocks; the disk equals the projection.
#[test]
fn one_generation_mixes_every_verdict_without_inventing_success() {
    let dir = tempfile::tempdir().expect("temp dir");
    let (mut store, _) = open(dir.path(), at(0));
    store
        .begin(&select(&["a", "b", "c", "d"]), at(1))
        .expect("begin 1");
    let running = on_disk(dir.path());
    assert_eq!(
        running.last_attempt.as_ref().map(|a| a.outcome),
        Some(AttemptOutcome::Running)
    );
    assert!(
        running
            .subjects
            .iter()
            .all(|s| s.activity == Activity::Running)
    );
    store
        .complete(
            &[
                (
                    key("a"),
                    observed("1.0", "1.0", Conformity::Conforms, at(1)),
                ),
                (key("b"), observed("1.0", "2.0", Conformity::Drift, at(1))),
                (key("c"), failed(at(1))),
                (
                    key("d"),
                    observed("3.0", "3.0", Conformity::Conforms, at(1)),
                ),
            ],
            at(1),
        )
        .expect("complete 1");
    store.begin(&select(&["d"]), at(2)).expect("begin 2");
    store
        .complete(&[(key("d"), failed(at(2)))], at(2))
        .expect("complete 2");

    let current = current_of(&store);
    assert_eq!(
        current,
        on_disk(dir.path()),
        "projection equals the committed file"
    );
    assert_eq!(current.generation, 4);
    let verdicts: Vec<Verdict> = current
        .subjects
        .iter()
        .map(|s| {
            (
                s.guard.as_str(),
                s.conformity,
                s.freshness,
                s.activity,
                s.last_success_at,
                s.historical,
            )
        })
        .collect();
    assert_eq!(
        verdicts,
        [
            (
                "a",
                Conformity::Conforms,
                Freshness::Fresh,
                Activity::Idle,
                Some(at(1)),
                false
            ),
            (
                "b",
                Conformity::Drift,
                Freshness::Fresh,
                Activity::Idle,
                Some(at(1)),
                false
            ),
            (
                "c",
                Conformity::Unknown,
                Freshness::Unknown,
                Activity::Failed,
                None,
                false
            ),
            (
                "d",
                Conformity::Unknown,
                Freshness::Stale,
                Activity::Failed,
                Some(at(1)),
                true
            ),
        ]
    );
    assert_eq!(subject(&current, "c").coverage, Coverage::None);
    let d = subject(&current, "d");
    assert_eq!(
        d.installed.as_ref().map(|f| f.value.as_str()),
        Some("3.0"),
        "kept as history"
    );
    assert_eq!(
        d.error.as_ref().map(|e| (e.origin, e.code)),
        Some((ErrorOrigin::Observer, ObserverErrorCode::CollectionFailed))
    );
    let attempt = current.last_attempt.as_ref().expect("attempt");
    assert_eq!(
        (attempt.id.as_str(), attempt.outcome),
        ("attempt-3", AttemptOutcome::Failed)
    );
    assert_eq!(entries(dir.path()), names(&[CURRENT_FILE]));
}

/// A completion that does not account for exactly the selected subjects with
/// qualified outcomes commits nothing: file bytes and projection are unchanged
/// and the attempt stays RUNNING.
#[test]
fn an_incomplete_or_unqualified_completion_commits_nothing() {
    let now = at(5);
    let good = || observed("1.0", "1.0", Conformity::Conforms, now);
    let with = |change: &dyn Fn(&mut ObservedFacts)| {
        let Outcome::Observed(mut facts) = good() else {
            unreachable!()
        };
        change(&mut facts);
        Outcome::Observed(facts)
    };
    type Case = (
        &'static str,
        Vec<(SubjectKey, Outcome)>,
        fn(&BatchRefusal) -> bool,
    );
    let cases: Vec<Case> = vec![
        (
            "missing",
            vec![(key("a"), good())],
            |r| matches!(r, BatchRefusal::MissingOutcome(k) if k.guard == "b"),
        ),
        (
            "extra",
            vec![(key("a"), good()), (key("b"), good()), (key("z"), good())],
            |r| matches!(r, BatchRefusal::ExtraOutcome(k) if k.guard == "z"),
        ),
        (
            "duplicate",
            vec![(key("a"), good()), (key("a"), good()), (key("b"), good())],
            |r| matches!(r, BatchRefusal::DuplicateOutcome(_)),
        ),
        (
            "no fact at all",
            vec![
                (
                    key("a"),
                    with(&|f| {
                        f.installed = None;
                        f.declared = None;
                        f.latest = None;
                        f.conformity = Conformity::Unknown;
                    }),
                ),
                (key("b"), good()),
            ],
            |r| matches!(r, BatchRefusal::Unqualified { .. }),
        ),
        (
            "empty value",
            vec![
                (
                    key("a"),
                    with(&|f| f.installed.as_mut().unwrap().value = " ".into()),
                ),
                (key("b"), good()),
            ],
            |r| matches!(r, BatchRefusal::Unqualified { .. }),
        ),
        (
            "source kind of another slot",
            vec![
                (
                    key("a"),
                    with(&|f| {
                        f.declared.as_mut().unwrap().source.kind = SourceKind::UpstreamRegistry
                    }),
                ),
                (key("b"), good()),
            ],
            |r| matches!(r, BatchRefusal::Unqualified { .. }),
        ),
        (
            "as_of in the future",
            vec![
                (
                    key("a"),
                    with(&|f| f.latest.as_mut().unwrap().as_of = at(6)),
                ),
                (key("b"), good()),
            ],
            |r| matches!(r, BatchRefusal::Unqualified { .. }),
        ),
        (
            "CONFORMS without declared",
            vec![(key("a"), with(&|f| f.declared = None)), (key("b"), good())],
            |r| matches!(r, BatchRefusal::Unqualified { .. }),
        ),
    ];
    let dir = tempfile::tempdir().expect("temp dir");
    let (mut store, _) = open(dir.path(), at(0));
    store.begin(&select(&["a", "b"]), at(4)).expect("begin");
    let bytes = std::fs::read(dir.path().join(CURRENT_FILE)).expect("running file");
    let projection = store.projection();
    for (name, outcomes, expected) in cases {
        match store.complete(&outcomes, now) {
            Err(StoreError::Refused(refusal)) => assert!(expected(&refusal), "{name}: {refusal}"),
            other => panic!("{name}: not refused: {other:?}"),
        }
        assert_eq!(
            std::fs::read(dir.path().join(CURRENT_FILE)).unwrap(),
            bytes,
            "{name}"
        );
        assert_eq!(*store.projection(), *projection, "{name}");
    }
    assert_eq!(entries(dir.path()), names(&[CURRENT_FILE]));
}

/// A replace that the file system refuses (here: a reader holding
/// `current.json` without delete sharing) is a reported failure: nothing on
/// disk or in memory moves, no temporary file stays, and the same completion
/// succeeds once the reader is gone.
#[test]
fn a_failed_disk_commit_reports_failure_and_moves_nothing() {
    const FILE_SHARE_READ: u32 = 0x1;
    let dir = tempfile::tempdir().expect("temp dir");
    let (mut store, _) = open(dir.path(), at(0));
    store.begin(&select(&["a"]), at(1)).expect("begin");
    let path = dir.path().join(CURRENT_FILE);
    let bytes = std::fs::read(&path).unwrap();
    let projection = store.projection();
    let outcomes = [(
        key("a"),
        observed("1.0", "1.0", Conformity::Conforms, at(1)),
    )];
    let reader = std::fs::OpenOptions::new()
        .read(true)
        .share_mode(FILE_SHARE_READ)
        .open(&path)
        .expect("reader without delete sharing");
    match store.complete(&outcomes, at(1)) {
        Err(StoreError::Io {
            action: "replace", ..
        }) => {}
        other => panic!("not a replace failure: {other:?}"),
    }
    drop(reader);
    assert_eq!(std::fs::read(&path).unwrap(), bytes);
    assert_eq!(*store.projection(), *projection);
    assert_eq!(entries(dir.path()), names(&[CURRENT_FILE]));
    store
        .complete(&outcomes, at(1))
        .expect("complete after the reader left");
    assert_eq!(on_disk(dir.path()).generation, 2);
}

/// A state file that is not a valid document of this build and instance pauses
/// the store at start and stays byte for byte; writes are refused; only
/// rebuild-state clears the pause, and the next start is unpaused.
#[test]
fn unloadable_state_pauses_untouched_until_rebuild_state() {
    let valid = |instance: &str, schema: u32| {
        let mut current = batch::rebuilt(instance, Some(6), at(0));
        current.schema_version = schema;
        String::from_utf8(encode(&current)).unwrap()
    };
    let cases: Vec<(&str, &str, String, PauseReason)> = vec![
        ("not JSON", CURRENT_FILE, "{\"schema_version\":1,".into(), PauseReason::CorruptState),
        ("unknown schema", CURRENT_FILE, valid(INSTANCE, SCHEMA_VERSION + 1), PauseReason::UnknownSchema),
        ("schema older than the readable ones", CURRENT_FILE, valid(INSTANCE, 2), PauseReason::UnknownSchema),
        ("foreign instance", CURRENT_FILE, valid("lane-2", SCHEMA_VERSION), PauseReason::ForeignInstance),
        (
            "unknown field",
            CURRENT_FILE,
            valid(INSTANCE, SCHEMA_VERSION).replacen("\"generation\"", "\"shard\": 1,\n  \"generation\"", 1),
            PauseReason::CorruptState,
        ),
        (
            "pause without AUTO_PAUSED",
            CURRENT_FILE,
            valid(INSTANCE, SCHEMA_VERSION).replacen(
                "\"pause\": null",
                "\"pause\": {\"reason\": \"CORRUPT_STATE\", \"detail\": \"x\", \"since\": \"2026-11-22T00:00:00.000Z\"}",
                1,
            ),
            PauseReason::CorruptState,
        ),
        (
            "schedule unknown cadence",
            SCHEDULE_FILE,
            "{\"schema_version\":3,\"writer\":{\"name\":\"x\",\"version\":\"0\"},\"instance\":\"lane-1\",\
             \"entries\":[{\"guard_id\":\"g\",\"physical_environment_id\":\"p\",\"cadence\":\"Hourly\",\
             \"last_due\":null,\"last_run\":null,\"catchup\":false}]}"
                .into(),
            PauseReason::CorruptState,
        ),
    ];
    for (name, file, text, reason) in cases {
        let dir = tempfile::tempdir().expect("temp dir");
        std::fs::write(dir.path().join(file), &text).unwrap();
        {
            let (mut store, report) = open(dir.path(), at(1));
            assert_eq!(report, OpenReport::default(), "{name}");
            assert_eq!(
                store.projection().pause.as_ref().map(|p| p.reason),
                Some(reason),
                "{name}"
            );
            match store.begin(&select(&["a"]), at(1)) {
                Err(StoreError::Refused(BatchRefusal::Paused(r))) => {
                    assert_eq!(r, reason, "{name}")
                }
                other => panic!("{name}: begin not refused: {other:?}"),
            }
        }
        assert_eq!(
            std::fs::read_to_string(dir.path().join(file)).unwrap(),
            text,
            "{name}: untouched"
        );
        let rebuilt = rebuild_state(dir.path(), INSTANCE, at(2)).expect("rebuild-state");
        assert_eq!(rebuilt.cleared.map(|p| p.reason), Some(reason), "{name}");
        let (store, _) = open(dir.path(), at(3));
        let projection = store.projection();
        assert_eq!(projection.pause, None, "{name}");
        let current = projection.current.as_ref().expect("loaded");
        // No loadable previous generation in any case: the fresh one is 1.
        assert_eq!(
            (current.generation, current.subjects.len()),
            (1, 0),
            "{name}"
        );
    }
}

/// The previous schemas are no pause: a schema-3 (no `world_checks`) or
/// schema-4 `current.json` is read as it is and untouched, keeps its facts,
/// and the next commit writes the current schema; `rebuild-state` writes it
/// too; a schema-3 document that carries `world_checks` is not one, and pauses.
#[test]
fn a_previous_schema_state_is_read_and_upgraded_by_the_next_commit() {
    let source = tempfile::tempdir().unwrap();
    let (mut store, _) = open(source.path(), at(0));
    store.begin(&select(&["a"]), at(0)).unwrap();
    store
        .complete(
            &[(
                key("a"),
                observed("1.0", "1.0", Conformity::Conforms, at(0)),
            )],
            at(0),
        )
        .unwrap();
    drop(store);
    let previous = |version: u32, keep_checks: bool| {
        let mut doc: Value =
            serde_json::from_slice(&std::fs::read(source.path().join(CURRENT_FILE)).unwrap())
                .unwrap();
        doc["schema_version"] = version.into();
        for subject in doc["subjects"].as_array_mut().unwrap() {
            let subject = subject.as_object_mut().unwrap();
            if keep_checks {
                subject.insert("world_checks".into(), serde_json::json!({}));
            } else {
                subject.remove("world_checks");
            }
        }
        serde_json::to_string_pretty(&doc).unwrap() + "\n"
    };
    let schema_3 = |keep_checks: bool| previous(3, keep_checks);
    let schema_of = |dir: &Path| -> Value {
        let doc: Value =
            serde_json::from_slice(&std::fs::read(dir.join(CURRENT_FILE)).unwrap()).unwrap();
        doc["schema_version"].clone()
    };

    let dir = tempfile::tempdir().unwrap();
    let text = schema_3(false);
    std::fs::write(dir.path().join(CURRENT_FILE), &text).unwrap();
    {
        let (mut store, report) = open(dir.path(), at(1));
        assert_eq!(report, OpenReport::default());
        let current = current_of(&store);
        assert_eq!(store.projection().pause, None);
        assert_eq!(
            (
                current.schema_version,
                subject(&current, "a").world_checks.clone()
            ),
            (3, None)
        );
        assert_eq!(
            std::fs::read_to_string(dir.path().join(CURRENT_FILE)).unwrap(),
            text
        );
        store.begin(&select(&["a"]), at(1)).unwrap();
        assert_eq!(
            schema_of(dir.path()),
            SCHEMA_VERSION,
            "the next commit writes the current schema"
        );
        assert_eq!(on_disk(dir.path()).schema_version, SCHEMA_VERSION);
    }

    // Schema 4 (with world_checks): read as it is, every Dependency fact kept.
    let four = tempfile::tempdir().unwrap();
    let text = previous(4, false);
    std::fs::write(four.path().join(CURRENT_FILE), &text).unwrap();
    {
        let (mut store, report) = open(four.path(), at(1));
        assert_eq!(report, OpenReport::default());
        let before = current_of(&store);
        assert_eq!(before.schema_version, 4);
        assert_eq!(
            subject(&before, "a").installed,
            subject(&on_disk(source.path()), "a").installed
        );
        store.begin(&select(&["b"]), at(1)).unwrap();
        let after = on_disk(four.path());
        assert_eq!(after.schema_version, SCHEMA_VERSION);
        let (old, new) = (subject(&before, "a"), subject(&after, "a"));
        assert_eq!(
            (
                &old.installed,
                &old.declared,
                &old.latest,
                &old.conformity,
                &old.rows
            ),
            (
                &new.installed,
                &new.declared,
                &new.latest,
                &new.conformity,
                &new.rows
            )
        );
        assert!(new.database_rows.is_empty());
    }

    let with_checks = tempfile::tempdir().unwrap();
    std::fs::write(with_checks.path().join(CURRENT_FILE), schema_3(true)).unwrap();
    let (store, _) = open(with_checks.path(), at(1));
    assert_eq!(
        store.projection().pause.as_ref().map(|p| p.reason),
        Some(PauseReason::CorruptState)
    );
    drop(store);

    let rebuilt = tempfile::tempdir().unwrap();
    std::fs::write(rebuilt.path().join(CURRENT_FILE), schema_3(false)).unwrap();
    rebuild_state(rebuilt.path(), INSTANCE, at(2)).unwrap();
    assert_eq!(
        schema_of(rebuilt.path()),
        SCHEMA_VERSION,
        "rebuild-state writes the current schema"
    );
}

/// While one store lives, a second open and rebuild-state on the same
/// directory are refused; once it is gone, the directory opens again.
#[test]
fn a_second_writer_is_refused_while_the_first_lives() {
    let dir = tempfile::tempdir().expect("temp dir");
    let (first, _) = open(dir.path(), at(0));
    assert!(matches!(
        Store::open(dir.path(), INSTANCE, POLICY, at(0)),
        Err(StoreError::Locked { .. })
    ));
    assert!(matches!(
        rebuild_state(dir.path(), INSTANCE, at(0)),
        Err(StoreError::Locked { .. })
    ));
    drop(first);
    open(dir.path(), at(0));
}

/// The ruled freshness: installed and declared facts never expire by time, the
/// upstream `latest` after 8 days; an expired `latest` makes the subject STALE
/// but leaves CONFORMS as the collector said; a hint (dirty) makes it STALE.
#[test]
fn freshness_follows_each_source_ttl_and_never_touches_conformity() {
    let now = at(1_000);
    for (kind, age_hours, expected) in [
        (SourceKind::LocalInspection, 999, Freshness::Fresh),
        (SourceKind::Declaration, 999, Freshness::Fresh),
        (SourceKind::UpstreamRegistry, 192, Freshness::Fresh),
        (SourceKind::UpstreamRegistry, 193, Freshness::Stale),
    ] {
        let fact = fact(kind, "1.0", at(1_000 - age_hours)).unwrap();
        assert_eq!(POLICY.fact(&fact, now), expected, "{kind:?} {age_hours} h");
    }
    let dir = tempfile::tempdir().expect("temp dir");
    let (mut store, _) = open(dir.path(), at(0));
    store.begin(&select(&["a"]), now).expect("begin");
    let Outcome::Observed(mut facts) = observed("1.0", "1.0", Conformity::Conforms, now) else {
        unreachable!()
    };
    facts.latest = fact(SourceKind::UpstreamRegistry, "2.0", at(1_000 - 200));
    store
        .complete(&[(key("a"), Outcome::Observed(facts))], now)
        .expect("complete");
    let current = current_of(&store);
    let a = subject(&current, "a");
    assert_eq!(
        (a.conformity, a.freshness),
        (Conformity::Conforms, Freshness::Stale)
    );

    store.begin(&select(&["b"]), now).expect("begin b");
    store
        .complete(
            &[(key("b"), observed("1.0", "1.0", Conformity::Conforms, now))],
            now,
        )
        .expect("complete b");
    assert_eq!(
        subject(&current_of(&store), "b").freshness,
        Freshness::Fresh
    );
    let hint = StaleReason {
        code: StaleCode::ChangeHint,
        detail: "uv.lock".into(),
        at: now,
    };
    assert!(
        store
            .mark(&[(select(&["b"]).remove(0), hint.clone())], now)
            .unwrap()
    );
    assert!(
        !store
            .mark(&[(select(&["b"]).remove(0), hint)], now)
            .unwrap(),
        "persisted once"
    );
    let b = current_of(&store);
    let b = subject(&b, "b");
    assert_eq!(
        (b.freshness, b.conformity, b.dirty, b.activity),
        (
            Freshness::Stale,
            Conformity::Conforms,
            true,
            Activity::Queued
        )
    );
}

/// A pair without an entry is cadence `No`; a set entry survives a restart in
/// `schedule.json`, the only other file.
#[test]
fn schedule_entries_default_to_no_and_persist() {
    let dir = tempfile::tempdir().expect("temp dir");
    {
        let (mut store, _) = open(dir.path(), at(0));
        assert_eq!(store.schedule_entry("g", "p").cadence, Cadence::No);
        let mut entry = ScheduleEntry::default_for("g", "p");
        entry.cadence = Cadence::Weekly;
        entry.last_run = Some(at(1));
        entry.catchup = true;
        store.set_schedule_entry(entry).expect("schedule written");
    }
    let (store, _) = open(dir.path(), at(2));
    let entry = store.schedule_entry("g", "p");
    assert_eq!(
        (entry.cadence, entry.last_run, entry.catchup),
        (Cadence::Weekly, Some(at(1)), true)
    );
    assert_eq!(store.schedule_entry("g", "other").cadence, Cadence::No);
    assert_eq!(entries(dir.path()), names(&[SCHEDULE_FILE]));
}

/// A real process killed at each step of a batch commit leaves a directory
/// that the next start recovers to exactly one coherent generation:
///
/// | killed at | on disk | after start |
/// |---|---|---|
/// | before RUNNING is persisted | seed generation | loaded, unpaused |
/// | after RUNNING is persisted | RUNNING | INTERRUPTED, AUTO_PAUSED (durable) |
/// | between temp write and replace | RUNNING + temp file | temp removed, INTERRUPTED, AUTO_PAUSED |
/// | after replace, before the in-memory publish | completed | loaded, unpaused |
///
/// The killed process held the writer lock; the next start takes it.
#[test]
fn a_writer_killed_at_any_commit_step_recovers_to_one_coherent_generation() {
    for (point, temp_left, expect_interrupted, generation) in [
        ("begin:before_temp", false, false, 2),
        ("begin:after_publish", false, true, 4),
        ("complete:after_temp", true, true, 4),
        ("complete:after_replace", false, false, 4),
    ] {
        let dir = tempfile::tempdir().expect("temp dir");
        {
            let (mut seed, _) = open(dir.path(), at(0));
            seed.begin(&select(&["a"]), at(1)).expect("seed begin");
            seed.complete(
                &[(
                    key("a"),
                    observed("1.0", "1.0", Conformity::Conforms, at(1)),
                )],
                at(1),
            )
            .expect("seed complete");
        }
        kill_child_at(dir.path(), point);
        let left: Vec<String> = entries(dir.path())
            .into_iter()
            .filter(|n| n != CURRENT_FILE)
            .collect();
        assert_eq!(
            !left.is_empty(),
            temp_left,
            "{point}: files after the kill {left:?}"
        );

        let (store, report) = open(dir.path(), at(10));
        assert_eq!(report.removed_temporaries, left, "{point}");
        assert_eq!(
            report.interrupted_attempt.is_some(),
            expect_interrupted,
            "{point}"
        );
        let current = current_of(&store);
        assert_eq!(
            current,
            on_disk(dir.path()),
            "{point}: the recovery is on disk"
        );
        assert_eq!(current.generation, generation, "{point}");
        let a = subject(&current, "a");
        if expect_interrupted {
            assert_eq!(current.recovery.state, RecoveryState::AutoPaused, "{point}");
            assert_eq!(
                store.projection().pause.as_ref().map(|p| p.reason),
                Some(PauseReason::InterruptedAttempt),
                "{point}: the projection is paused as committed"
            );
            assert_eq!(
                current.last_attempt.as_ref().map(|t| t.outcome),
                Some(AttemptOutcome::Interrupted),
                "{point}"
            );
            assert_eq!(
                (a.freshness, a.last_success_at, a.historical),
                (Freshness::Stale, Some(at(1)), true)
            );
            assert_eq!(
                subject(&current, "b").last_success_at,
                None,
                "{point}: no invented success"
            );
        } else {
            assert_eq!(store.projection().pause, None, "{point}");
            assert_eq!(a.freshness, Freshness::Fresh, "{point}");
        }
        drop(store);
        let (again, report) = open(dir.path(), at(11));
        assert_eq!(
            report,
            OpenReport::default(),
            "{point}: second start changes nothing"
        );
        assert_eq!(current_of(&again), current, "{point}");
        assert_eq!(entries(dir.path()), names(&[CURRENT_FILE]), "{point}");
    }
}

/// Run [`crash_child`] in a new process that pauses at `point`, then kill it.
fn kill_child_at(dir: &Path, point: &str) {
    let name = format!(
        "{}::crash_child",
        module_path!().trim_start_matches("epoptis_observer::")
    );
    let mut child = Command::new(std::env::current_exe().expect("test binary"))
        .args([
            name.as_str(),
            "--exact",
            "--ignored",
            "--nocapture",
            "--test-threads=1",
        ])
        .env(CHILD_DIR_ENV, dir)
        .env(fault::PAUSE_ENV, point)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .expect("child starts");
    let stderr = child.stderr.take().expect("piped stderr");
    let (sender, receiver) = mpsc::channel();
    std::thread::spawn(move || {
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            if line.starts_with("PAUSED ") {
                let _ = sender.send(line);
                return;
            }
        }
    });
    let paused = receiver.recv_timeout(Duration::from_secs(120));
    child.kill().expect("child killed");
    child.wait().expect("child reaped");
    assert_eq!(
        paused.ok(),
        Some(format!("PAUSED {point}")),
        "child never reached {point}"
    );
}

/// The killed process of the crash matrix: a two-subject batch on the seeded
/// directory. Does nothing unless started by [`kill_child_at`].
#[test]
#[ignore = "the killed process of the crash matrix; started only by it"]
fn crash_child() {
    let Some(dir) = std::env::var_os(CHILD_DIR_ENV) else {
        return;
    };
    let (mut store, _) = open(Path::new(&dir), at(5));
    store
        .begin(&select(&["a", "b"]), at(5))
        .expect("child begin");
    store
        .complete(
            &[
                (
                    key("a"),
                    observed("1.1", "1.1", Conformity::Conforms, at(5)),
                ),
                (
                    key("b"),
                    observed("2.0", "2.0", Conformity::Conforms, at(5)),
                ),
            ],
            at(5),
        )
        .expect("child complete");
}

// --- The Database Guard's subject (state schema 5) --------------------------

fn db_key() -> SubjectKey {
    SubjectKey {
        guard: DATABASE_GUARD.into(),
        physical_id: "D:/lane-1".into(),
    }
}

fn db_select() -> Vec<SubjectDescriptor> {
    vec![SubjectDescriptor {
        key: db_key(),
        host_id: "host-a".into(),
        environment_aliases: vec!["lane-1".into()],
        client_refs: None,
    }]
}

/// A store row as the mapping produces it: read (`observed_at` set) with a
/// verdict, or failed (no observed facts, UNKNOWN, an error).
fn db_row(
    role: &str,
    conformity: Option<Conformity>,
    binding: &str,
    file_id: u64,
    at_: Timestamp,
) -> DatabaseRow {
    DatabaseRow {
        role: role.into(),
        path: format!("D:/lane-1/var/data/{role}/{role}.db"),
        presence: StorePresence::ExpectedPresent,
        identity: Some(StoreIdentity {
            volume: 7,
            file_id,
            size: 4096,
            modified_ns: 1,
        }),
        binding: binding.into(),
        observed_at: conformity.map(|_| at_),
        freshness: Freshness::Unknown,
        historical: false,
        conformity: conformity.unwrap_or(Conformity::Unknown),
        schema: None,
        reference: None,
        backup: None,
        health: None,
        extraction_truncated: false,
        error: conformity.is_none().then(|| DatabaseError {
            code: "acquisition_failed".into(),
            detail: "busy".into(),
        }),
    }
}

fn db_observed(rows: Vec<DatabaseRow>) -> Outcome {
    Outcome::Observed(ObservedFacts {
        installed: None,
        declared: None,
        latest: None,
        conformity: Conformity::Unknown,
        source_identity: None,
        rows: Vec::new(),
        world_checks: None,
        database_rows: rows,
    })
}

fn db_commit(store: &mut Store, outcome: Outcome, now: Timestamp) -> Current {
    store.begin(&db_select(), now).unwrap();
    store.complete(&[(db_key(), outcome)], now).unwrap();
    current_of(store)
}

fn db_rows(
    current: &Current,
) -> Vec<(String, Conformity, Freshness, bool, Option<Timestamp>, bool)> {
    current
        .subject(&db_key())
        .unwrap()
        .database_rows
        .iter()
        .map(|r| {
            (
                r.role.clone(),
                r.conformity,
                r.freshness,
                r.historical,
                r.observed_at,
                r.error.is_some(),
            )
        })
        .collect()
}

/// Per role: a read replaces its facts; a failed read keeps the last facts as
/// historical (STALE) with the error, or enters UNKNOWN without prior facts; a
/// rebind (another source binding or another store file) makes kept conformity
/// UNKNOWN; the subject's verdict and freshness follow its rows; the database
/// subject never carries Dependency facts and is written as schema 5.
#[test]
fn database_rows_merge_per_role_and_a_rebind_voids_kept_conformity() {
    let dir = tempfile::tempdir().unwrap();
    let (mut store, _) = open(dir.path(), at(0));
    let (b1, b2) = (
        "lane_1|sha256:a|state|active|-|-",
        "lane_1|sha256:b|state|active|-|-",
    );

    let first = db_commit(
        &mut store,
        db_observed(vec![
            db_row("access", Some(Conformity::Conforms), b1, 1, at(0)),
            db_row("governance", Some(Conformity::Drift), b1, 2, at(0)),
            db_row("registry", Some(Conformity::Conforms), b1, 3, at(0)),
        ]),
        at(0),
    );
    let subject = first.subject(&db_key()).unwrap();
    assert_eq!(
        (subject.conformity, subject.freshness),
        (Conformity::Drift, Freshness::Fresh)
    );
    assert!(
        subject.installed.is_none() && subject.rows.is_empty() && subject.world_checks.is_none()
    );
    assert_eq!(on_disk(dir.path()).schema_version, SCHEMA_VERSION);

    // access read again; governance failed (same binding, same file);
    // registry failed on another file; assessment failed with no prior facts.
    let second = db_commit(
        &mut store,
        db_observed(vec![
            db_row("access", Some(Conformity::Conforms), b1, 1, at(1)),
            db_row("assessment", None, b1, 4, at(1)),
            db_row("governance", None, b1, 2, at(1)),
            db_row("registry", None, b1, 99, at(1)),
        ]),
        at(1),
    );
    assert_eq!(
        db_rows(&second),
        vec![
            (
                "access".into(),
                Conformity::Conforms,
                Freshness::Fresh,
                false,
                Some(at(1)),
                false
            ),
            (
                "assessment".into(),
                Conformity::Unknown,
                Freshness::Unknown,
                false,
                None,
                true
            ),
            (
                "governance".into(),
                Conformity::Drift,
                Freshness::Stale,
                true,
                Some(at(0)),
                true
            ),
            (
                "registry".into(),
                Conformity::Unknown,
                Freshness::Stale,
                true,
                Some(at(0)),
                true
            ),
        ]
    );
    let subject = second.subject(&db_key()).unwrap();
    assert_eq!(
        (subject.conformity, subject.freshness),
        (Conformity::Drift, Freshness::Stale)
    );

    // Another source binding: kept facts lose their conformity.
    let third = db_commit(
        &mut store,
        db_observed(vec![
            db_row("access", Some(Conformity::Conforms), b2, 1, at(2)),
            db_row("governance", None, b2, 2, at(2)),
        ]),
        at(2),
    );
    let rows = db_rows(&third);
    assert_eq!(
        rows[2],
        (
            "governance".into(),
            Conformity::Unknown,
            Freshness::Stale,
            true,
            Some(at(0)),
            true
        )
    );
    assert_eq!(
        third.subject(&db_key()).unwrap().conformity,
        Conformity::Unknown
    );

    // A failed collection keeps every row's facts as historical.
    store.begin(&db_select(), at(3)).unwrap();
    store.complete(&[(db_key(), failed(at(3)))], at(3)).unwrap();
    let fourth = current_of(&store);
    assert!(
        fourth
            .subject(&db_key())
            .unwrap()
            .database_rows
            .iter()
            .all(|r| r.historical == r.observed_at.is_some() && r.freshness != Freshness::Fresh)
    );
}

/// Database rows are refused where they do not belong: on another guard's
/// outcome, in a schema-4 document, on a non-database subject on disk; and a
/// database outcome that states Dependency facts or repeats a role.
#[test]
fn database_rows_are_refused_where_they_do_not_belong() {
    let dir = tempfile::tempdir().unwrap();
    let (mut store, _) = open(dir.path(), at(0));
    store.begin(&select(&["a"]), at(0)).unwrap();
    let mut facts = db_observed(vec![db_row(
        "access",
        Some(Conformity::Conforms),
        "b",
        1,
        at(0),
    )]);
    if let Outcome::Observed(f) = &mut facts {
        f.installed = fact(SourceKind::LocalInspection, "1.0", at(0));
    }
    assert!(matches!(
        store.complete(&[(key("a"), facts)], at(0)),
        Err(StoreError::Refused(BatchRefusal::Unqualified { .. }))
    ));
    store
        .complete(
            &[(
                key("a"),
                observed("1.0", "1.0", Conformity::Conforms, at(0)),
            )],
            at(0),
        )
        .unwrap();

    store.begin(&db_select(), at(1)).unwrap();
    let repeated = db_observed(vec![
        db_row("access", Some(Conformity::Conforms), "b", 1, at(1)),
        db_row("access", Some(Conformity::Conforms), "b", 1, at(1)),
    ]);
    assert!(matches!(
        store.complete(&[(db_key(), repeated)], at(1)),
        Err(StoreError::Refused(BatchRefusal::Unqualified { .. }))
    ));
    let mut dependency = db_observed(vec![db_row(
        "access",
        Some(Conformity::Conforms),
        "b",
        1,
        at(1),
    )]);
    if let Outcome::Observed(f) = &mut dependency {
        f.installed = fact(SourceKind::LocalInspection, "1.0", at(1));
    }
    assert!(matches!(
        store.complete(&[(db_key(), dependency)], at(1)),
        Err(StoreError::Refused(BatchRefusal::Unqualified { .. }))
    ));
    store
        .complete(
            &[(
                db_key(),
                db_observed(vec![db_row(
                    "access",
                    Some(Conformity::Conforms),
                    "b",
                    1,
                    at(1),
                )]),
            )],
            at(1),
        )
        .unwrap();
    drop(store);

    for (what, edit) in [
        (
            "schema 4 with database_rows",
            Box::new(|doc: &mut Value| doc["schema_version"] = 4.into()) as Box<dyn Fn(&mut Value)>,
        ),
        (
            "database_rows on a dependency subject",
            Box::new(|doc: &mut Value| {
                let rows = doc["subjects"][1]["database_rows"].clone();
                doc["subjects"][0]["database_rows"] = rows;
            }),
        ),
    ] {
        let copy = tempfile::tempdir().unwrap();
        let mut doc: Value =
            serde_json::from_slice(&std::fs::read(dir.path().join(CURRENT_FILE)).unwrap()).unwrap();
        assert_eq!(doc["subjects"][1]["guard"], DATABASE_GUARD);
        edit(&mut doc);
        std::fs::write(
            copy.path().join(CURRENT_FILE),
            serde_json::to_vec(&doc).unwrap(),
        )
        .unwrap();
        let (store, _) = open(copy.path(), at(2));
        assert_eq!(
            store.projection().pause.as_ref().map(|p| p.reason),
            Some(PauseReason::CorruptState),
            "{what}"
        );
    }
}

// --- schedule_database.json (BL-194 B1-4-D) --------------------------------

fn database_entry(env: &str, cadence: Cadence) -> ScheduleEntry {
    ScheduleEntry {
        cadence,
        catchup: true,
        ..ScheduleEntry::default_for(DATABASE_GUARD, env)
    }
}

/// The database schedule is its own file with `schedule.json`'s shape: absent
/// is no schedule (no file is created by an open, a batch or a Dependency
/// schedule); the first set writes it atomically (no temporary left), sorted,
/// with this build as writer; it persists; `schedule.json` never receives a
/// database entry, and `schedule_database.json` never another guard.
#[test]
fn database_schedules_live_in_their_own_file() {
    let dir = tempfile::tempdir().expect("temp dir");
    {
        let (mut store, _) = open(dir.path(), at(0));
        assert_eq!(
            store.projection().database_schedule,
            DatabaseSchedule::Absent
        );
        store
            .set_schedule_entry(ScheduleEntry {
                cadence: Cadence::Daily,
                ..ScheduleEntry::default_for("uv-world-root", "lane_1")
            })
            .expect("dependency schedule");
        assert_eq!(entries(dir.path()), names(&[SCHEDULE_FILE]), "not created");
        store
            .set_database_schedule_entries(vec![
                database_entry("lane_2", Cadence::No),
                database_entry("lane_1", Cadence::Weekly),
            ])
            .expect("database schedule");
        assert_eq!(
            entries(dir.path()),
            names(&[SCHEDULE_FILE, DATABASE_SCHEDULE_FILE])
        );
    }
    let (store, _) = open(dir.path(), at(1));
    assert_eq!(
        store
            .database_schedule_entry(DATABASE_GUARD, "lane_1")
            .cadence,
        Cadence::Weekly
    );
    let file: serde_json::Value =
        serde_json::from_slice(&std::fs::read(dir.path().join(DATABASE_SCHEDULE_FILE)).unwrap())
            .unwrap();
    assert_eq!(
        (
            &file["schema_version"],
            &file["instance"],
            &file["writer"]["name"]
        ),
        (
            &serde_json::json!(SCHEDULE_SCHEMA_VERSION),
            &serde_json::json!(INSTANCE),
            &serde_json::json!("epoptis-observer")
        )
    );
    let envs: Vec<&str> = file["entries"]
        .as_array()
        .unwrap()
        .iter()
        .map(|e| e["physical_environment_id"].as_str().unwrap())
        .collect();
    assert_eq!(envs, ["lane_1", "lane_2"], "sorted");
    let dependency = std::fs::read_to_string(dir.path().join(SCHEDULE_FILE)).unwrap();
    assert!(!dependency.contains(DATABASE_GUARD), "{dependency}");
    assert!(
        std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let (mut store, _) = open(dir.path(), at(2));
            let _ = store.set_schedule_entry(database_entry("lane_1", Cadence::Daily));
        }))
        .is_err(),
        "a database entry is refused by schedule.json's writer"
    );
}

/// An unloadable `schedule_database.json` (not JSON, an unknown schema,
/// another instance, unsorted entries) never pauses the store: the state is
/// UNLOADABLE, a database set is refused and the file stays byte for byte;
/// a leftover temporary of it is removed at the next open.
#[test]
fn an_unloadable_database_schedule_is_reported_and_never_pauses() {
    let unsorted = serde_json::json!({
        "schema_version": SCHEDULE_SCHEMA_VERSION,
        "writer": {"name": "epoptis-observer", "version": "0.0.0"},
        "instance": INSTANCE,
        "entries": [
            {"guard_id": "database", "physical_environment_id": "lane_2", "cadence": "No",
             "last_due": null, "last_run": null, "catchup": true},
            {"guard_id": "database", "physical_environment_id": "lane_1", "cadence": "No",
             "last_due": null, "last_run": null, "catchup": true}
        ]
    })
    .to_string();
    let foreign = serde_json::json!({
        "schema_version": SCHEDULE_SCHEMA_VERSION,
        "writer": {"name": "epoptis-observer", "version": "0.0.0"},
        "instance": "lane-2",
        "entries": []
    })
    .to_string();
    for (case, bytes, reason) in [
        ("not JSON", "{".to_string(), PauseReason::CorruptState),
        (
            "unknown schema",
            r#"{"schema_version": 99, "instance": "lane-1"}"#.to_string(),
            PauseReason::UnknownSchema,
        ),
        ("foreign instance", foreign, PauseReason::ForeignInstance),
        ("unsorted", unsorted, PauseReason::CorruptState),
    ] {
        let dir = tempfile::tempdir().expect("temp dir");
        std::fs::write(dir.path().join(DATABASE_SCHEDULE_FILE), &bytes).unwrap();
        let leftover = format!(".{DATABASE_SCHEDULE_FILE}.1.2.tmp");
        std::fs::write(dir.path().join(&leftover), b"half").unwrap();
        let (mut store, report) = open(dir.path(), at(0));
        assert_eq!(
            report.removed_temporaries,
            std::slice::from_ref(&leftover),
            "{case}"
        );
        let projection = store.projection();
        assert!(projection.pause.is_none(), "{case}: no store pause");
        match &projection.database_schedule {
            DatabaseSchedule::Unloadable(pause) => assert_eq!(pause.reason, reason, "{case}"),
            other => panic!("{case}: {other:?}"),
        }
        assert!(matches!(
            store.set_database_schedule_entries(vec![database_entry("lane_1", Cadence::Daily)]),
            Err(StoreError::DatabaseScheduleUnloadable(_))
        ));
        store
            .set_schedule_entry(ScheduleEntry::default_for("uv-world-root", "lane_1"))
            .expect("Dependency schedules keep working");
        assert_eq!(
            std::fs::read(dir.path().join(DATABASE_SCHEDULE_FILE)).unwrap(),
            bytes.as_bytes(),
            "{case}: left byte for byte"
        );
    }
}

/// `rebuild-state` and the recovery request leave a loadable (or absent)
/// `schedule_database.json` byte for byte and replace an unloadable one by the
/// empty default, as `schedule.json`; `repair-database-schedule` replaces only
/// an unloadable one and touches nothing else.
#[test]
fn rebuild_recovery_and_repair_follow_the_schedule_rule() {
    // A loadable file survives rebuild-state and recovery unchanged.
    let dir = tempfile::tempdir().expect("temp dir");
    {
        let (mut store, _) = open(dir.path(), at(0));
        store
            .set_database_schedule_entries(vec![database_entry("lane_1", Cadence::Daily)])
            .unwrap();
    }
    let before = std::fs::read(dir.path().join(DATABASE_SCHEDULE_FILE)).unwrap();
    let report = rebuild_state(dir.path(), INSTANCE, at(1)).expect("rebuild");
    assert!(!report.database_schedule_reset);
    assert_eq!(
        std::fs::read(dir.path().join(DATABASE_SCHEDULE_FILE)).unwrap(),
        before
    );
    {
        let (mut store, _) = open(dir.path(), at(2));
        let report = store.rebuild(at(3)).expect("recovery");
        assert!(!report.database_schedule_reset);
        assert!(matches!(
            store.projection().database_schedule,
            DatabaseSchedule::Loaded(_)
        ));
    }
    assert_eq!(
        std::fs::read(dir.path().join(DATABASE_SCHEDULE_FILE)).unwrap(),
        before
    );

    // An absent one stays absent.
    let absent = tempfile::tempdir().expect("temp dir");
    rebuild_state(absent.path(), INSTANCE, at(1)).expect("rebuild");
    assert!(!absent.path().join(DATABASE_SCHEDULE_FILE).exists());

    // An unloadable one: the repair verb replaces it and nothing else.
    let damaged = tempfile::tempdir().expect("temp dir");
    {
        let (mut store, _) = open(damaged.path(), at(0));
        store
            .set_schedule_entry(ScheduleEntry::default_for("uv-world-root", "lane_1"))
            .unwrap();
        store.begin(&select(&["uv-world-root"]), at(0)).unwrap();
        store
            .complete(&[(key("uv-world-root"), failed(at(0)))], at(0))
            .unwrap();
    }
    std::fs::write(damaged.path().join(DATABASE_SCHEDULE_FILE), b"{").unwrap();
    let others = |dir: &Path| {
        [CURRENT_FILE, SCHEDULE_FILE].map(|name| std::fs::read(dir.join(name)).unwrap())
    };
    let kept = others(damaged.path());
    {
        let (_store, _) = open(damaged.path(), at(1));
        assert!(
            matches!(
                repair_database_schedule(damaged.path(), INSTANCE, at(1)),
                Err(StoreError::Locked { .. })
            ),
            "refused while an Observer holds the directory"
        );
    }
    match repair_database_schedule(damaged.path(), INSTANCE, at(2)).expect("repair") {
        (DatabaseScheduleRepair::Replaced { reason, bytes, .. }, _) => {
            assert_eq!((reason.reason, bytes), (PauseReason::CorruptState, 1));
        }
        other => panic!("{other:?}"),
    }
    assert_eq!(others(damaged.path()), kept, "nothing else touched");
    let (store, _) = open(damaged.path(), at(3));
    assert_eq!(store.projection().database_schedule.state(), "LOADED");
    drop(store);
    assert!(matches!(
        repair_database_schedule(damaged.path(), INSTANCE, at(4)).expect("repair"),
        (DatabaseScheduleRepair::Nothing { state: "LOADED" }, _)
    ));

    // rebuild-state replaces an unloadable one too.
    std::fs::write(damaged.path().join(DATABASE_SCHEDULE_FILE), b"{").unwrap();
    let report = rebuild_state(damaged.path(), INSTANCE, at(5)).expect("rebuild");
    assert!(report.database_schedule_reset);
    let (store, _) = open(damaged.path(), at(6));
    assert_eq!(store.projection().database_schedule.state(), "LOADED");
}
