//! The Coordinator with a test-double collector, a real store and, where the
//! subject is mutation awareness, the real file-system probe on scratch roots.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use super::*;
use crate::change::{RootKey, RootSet, key_identity};
use crate::state::batch::ObservedFacts;
use crate::state::freshness::FreshnessPolicy;
use crate::state::model::{Activity, Conformity, Fact, FactSource, Freshness, SourceKind, Subject};

const INSTANCE: &str = "lane-1";

fn t(ms: u64) -> Timestamp {
    Timestamp::parse("2026-11-22T00:00:00.000Z")
        .unwrap()
        .plus(Duration::from_millis(ms))
}

fn key(world: &str, env: &str) -> SubjectKey {
    SubjectKey {
        guard: world.into(),
        physical_id: env.into(),
    }
}

fn open(dir: &std::path::Path) -> Store {
    Store::open(dir, INSTANCE, FreshnessPolicy::RULED, t(0))
        .unwrap()
        .0
}

fn facts(at: Timestamp) -> Outcome {
    let fact = |kind| {
        Some(Fact {
            value: "1.0".into(),
            source: FactSource {
                kind,
                reference: "double".into(),
            },
            as_of: at,
        })
    };
    Outcome::Observed(ObservedFacts {
        installed: fact(SourceKind::LocalInspection),
        declared: fact(SourceKind::Declaration),
        latest: None,
        conformity: Conformity::Conforms,
        source_identity: None,
        rows: Vec::new(),
        world_checks: None,
        database_rows: Vec::new(),
    })
}

/// The collector double: records the selection; answers with `facts` for
/// every selected subject once `release` is called.
#[derive(Clone, Default)]
struct Double {
    selected: Arc<Mutex<Vec<SubjectKey>>>,
    ready: Arc<Mutex<Option<Timestamp>>>,
}

impl Double {
    fn release(&self, at: Timestamp) {
        *self.ready.lock().unwrap() = Some(at);
    }
}

impl Collector for Double {
    fn start(&mut self, selection: &[SubjectDescriptor]) {
        *self.selected.lock().unwrap() = selection.iter().map(|d| d.key.clone()).collect();
    }
    fn poll(
        &mut self,
        _current: Option<&crate::state::model::Current>,
    ) -> Option<Vec<(SubjectKey, Outcome)>> {
        let at = self.ready.lock().unwrap().take()?;
        Some(
            self.selected
                .lock()
                .unwrap()
                .iter()
                .map(|key| (key.clone(), facts(at)))
                .collect(),
        )
    }
}

struct FixedProbe(Probe);

impl MutationProbe for FixedProbe {
    fn check(&mut self, _key: &SubjectKey) -> Probe {
        self.0.clone()
    }
}

const TIMING: CoordinatorTiming = CoordinatorTiming {
    quiet: Duration::from_secs(5),
    max_delay: Duration::from_secs(12),
    backoff_first: Duration::from_millis(200),
    backoff_max: Duration::from_millis(800),
    wait_limit: Duration::from_secs(3),
};

fn subject_of<'a>(current: &'a crate::state::model::Current, key: &SubjectKey) -> &'a Subject {
    current.subject(key).expect("subject")
}

/// Hints coalesce per physical subject (an alias resolves to its subject) and
/// are due after a quiet window, capped; one batch runs at a time; a manual
/// request meanwhile is BUSY; the completed facts carry the probe's identity.
#[test]
fn one_batch_at_a_time_with_coalesced_deduplicated_hints() {
    let dir = tempfile::tempdir().unwrap();
    let mut store = open(dir.path());
    let root = key("uv-world-root", "lane_1");
    store
        .begin(
            &[SubjectDescriptor {
                key: root.clone(),
                host_id: "host-a".into(),
                environment_aliases: vec!["lane_1".into(), "lane-1".into()],
                client_refs: None,
            }],
            t(0),
        )
        .unwrap();
    store
        .complete(&[(root.clone(), facts(t(0)))], t(0))
        .unwrap();

    let double = Double::default();
    let probe = FixedProbe(Probe::Stable {
        identity: Some("fnv1a64:1".into()),
    });
    let mut coordinator = Coordinator::new(
        "host-a",
        TIMING,
        Some(Box::new(double.clone())),
        Box::new(probe),
    );
    let cargo = key("cargo-world-observer", "lane_1");
    coordinator.hint(
        &mut store,
        &root,
        StaleCode::ChangeHint,
        "uv.lock",
        t(1_000),
    );
    coordinator.hint(
        &mut store,
        &key("uv-world-root", "lane-1"),
        StaleCode::ChangeHint,
        "alias",
        t(4_000),
    );
    coordinator.hint(
        &mut store,
        &cargo,
        StaleCode::CoverageLost,
        "overflow",
        t(4_000),
    );
    let queued: Vec<SubjectKey> = coordinator.queued().into_iter().map(|(k, _)| k).collect();
    assert_eq!(
        queued,
        [cargo.clone(), root.clone()],
        "the alias is the same subject"
    );
    let dirty = store.projection().current.clone().unwrap();
    assert!(subject_of(&dirty, &root).dirty);
    assert_eq!(subject_of(&dirty, &root).freshness, Freshness::Stale);

    assert!(
        coordinator.tick(&mut store, t(8_999)).is_empty(),
        "quiet window restarted at 4 s"
    );
    let started = coordinator.tick(&mut store, t(9_000));
    assert!(
        matches!(&started[..], [Notice::BatchStarted { keys }] if keys.len() == 2),
        "{started:?}"
    );
    assert_eq!(
        coordinator.request(&store, &root, t(9_100)),
        Notice::Busy { key: root.clone() }
    );
    coordinator.hint(&mut store, &root, StaleCode::ChangeHint, "again", t(9_200));
    assert!(
        coordinator.tick(&mut store, t(9_300)).is_empty(),
        "no second batch while one is active"
    );

    double.release(t(9_400));
    let done = coordinator.tick(&mut store, t(9_500));
    assert!(
        matches!(done.first(), Some(Notice::BatchCompleted { .. })),
        "{done:?}"
    );
    let current = store.projection().current.clone().unwrap();
    let observed = subject_of(&current, &cargo);
    assert_eq!(
        (
            observed.dirty,
            observed.freshness,
            observed.source_identity.as_deref()
        ),
        (false, Freshness::Fresh, Some("fnv1a64:1"))
    );

    // The hint that arrived during the batch runs next, alone.
    let next = coordinator.tick(&mut store, t(14_200));
    assert!(
        matches!(&next[..], [Notice::BatchStarted { keys }] if *keys == [root.clone()]),
        "{next:?}"
    );
    double.release(t(14_300));
    coordinator.tick(&mut store, t(14_300));

    // Hints every 3 s keep restarting the quiet window; the batch starts at
    // the cap, max_delay (12 s) after the first hint of the burst.
    let mut started_at = None;
    for ms in (20_000..=35_000).step_by(1_000) {
        if ms % 3_000 == 2_000 {
            coordinator.hint(&mut store, &cargo, StaleCode::ChangeHint, "burst", t(ms));
        }
        let started = coordinator
            .tick(&mut store, t(ms))
            .iter()
            .any(|n| matches!(n, Notice::BatchStarted { .. }));
        if started && started_at.is_none() {
            started_at = Some(ms);
        }
    }
    assert_eq!(started_at, Some(32_000));
}

/// The real probe on a scratch root: an installation writing into the venv's
/// site-packages makes that subject WAITING_FOR_MUTATION while the other scope
/// proceeds; once the writes are old it proceeds; a defining file changed
/// during the batch discards its facts and waits again.
#[test]
fn a_mutating_scope_waits_then_proceeds_while_others_continue() {
    let root = tempfile::tempdir().unwrap();
    for (path, text) in [
        ("uv.lock", "version = 1\n"),
        (".venv/pyvenv.cfg", "home = C:\\py\n"),
        (".venv/Lib/site-packages/a.txt", ""),
        ("Gepetto/Epoptis/observer/Cargo.lock", "version = 4\n"),
    ] {
        let path = root.path().join(path);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }
    let probe = FsMutationProbe {
        roots: RootSet::new(vec![(RootKey::Lane1, root.path().to_path_buf())], None),
        launcher_dirs: Vec::new(),
        settle: Duration::from_millis(20),
        recent: Duration::from_millis(1_500),
    };
    let dir = tempfile::tempdir().unwrap();
    let mut store = open(dir.path());
    let double = Double::default();
    let mut coordinator = Coordinator::new(
        "host-a",
        TIMING,
        Some(Box::new(double.clone())),
        Box::new(probe),
    );
    let (uv, cargo) = (
        key("uv-world-root", "lane_1"),
        key("cargo-world-observer", "lane_1"),
    );

    std::thread::sleep(Duration::from_millis(1_600));
    std::fs::write(
        root.path().join(".venv/Lib/site-packages/b.txt"),
        "installing",
    )
    .unwrap();
    coordinator.hint(&mut store, &uv, StaleCode::ChangeHint, "uv.lock", t(0));
    coordinator.hint(
        &mut store,
        &cargo,
        StaleCode::ChangeHint,
        "Cargo.lock",
        t(0),
    );
    let notices = coordinator.tick(&mut store, t(5_000));
    assert!(
        notices.iter().any(|n| matches!(n, Notice::Waiting { key, evidence, .. } if *key == uv && evidence.contains("site-packages"))),
        "{notices:?}"
    );
    assert!(
        notices
            .iter()
            .any(|n| matches!(n, Notice::BatchStarted { keys } if *keys == [cargo.clone()])),
        "the other scope continues: {notices:?}"
    );
    double.release(t(5_100));
    coordinator.tick(&mut store, t(5_100));
    assert_eq!(store.projection().pause, None);

    std::thread::sleep(Duration::from_millis(1_600));
    let notices = coordinator.tick(&mut store, t(5_400));
    assert!(
        notices
            .iter()
            .any(|n| matches!(n, Notice::BatchStarted { keys } if *keys == [uv.clone()])),
        "proceeds once settled: {notices:?}"
    );
    std::fs::write(root.path().join("uv.lock"), "version = 2\n").unwrap();
    double.release(t(5_500));
    let notices = coordinator.tick(&mut store, t(5_500));
    assert!(
        notices
            .iter()
            .any(|n| matches!(n, Notice::Waiting { key, .. } if *key == uv)),
        "{notices:?}"
    );
    let current = store.projection().current.clone().unwrap();
    let observed = subject_of(&current, &uv);
    assert_eq!(
        (observed.activity, observed.error.as_ref().map(|e| e.code)),
        (
            Activity::Failed,
            Some(ObserverErrorCode::MutationDuringCollection)
        )
    );
    assert_eq!(store.projection().pause, None);
}

/// A subject whose files never settle is retried with growing backoff and,
/// past the wait limit, recorded STALE (with earlier facts) or UNKNOWN
/// (without) with MUTATION_TIMEOUT; the instance never pauses.
#[test]
fn a_wait_that_never_settles_expires_to_stale_or_unknown_without_pause() {
    let dir = tempfile::tempdir().unwrap();
    let mut store = open(dir.path());
    let (known, fresh) = (
        key("uv-world-root", "lane_1"),
        key("uv-world-root", "lane_2"),
    );
    let descriptor = |key: &SubjectKey| SubjectDescriptor {
        key: key.clone(),
        host_id: "host-a".into(),
        environment_aliases: vec![key.physical_id.clone()],
        client_refs: None,
    };
    store.begin(&[descriptor(&known)], t(0)).unwrap();
    store
        .complete(&[(known.clone(), facts(t(0)))], t(0))
        .unwrap();
    let probe = FixedProbe(Probe::Mutating {
        evidence: "uv.lock keeps changing".into(),
    });
    let mut coordinator = Coordinator::new(
        "host-a",
        TIMING,
        Some(Box::new(Double::default())),
        Box::new(probe),
    );
    coordinator.request(&store, &known, t(0));
    coordinator.hint(&mut store, &fresh, StaleCode::ChangeHint, "uv.lock", t(0));
    let mut retries = Vec::new();
    let mut expired = Vec::new();
    for ms in (0..=6_000).step_by(100) {
        for notice in coordinator.tick(&mut store, t(5_000 + ms)) {
            match notice {
                Notice::Waiting { key, retry_in, .. } if key == known => retries.push(retry_in),
                Notice::WaitExpired { key } => expired.push(key),
                Notice::BatchStarted { .. } => panic!("no batch while mutating"),
                _ => {}
            }
        }
    }
    assert_eq!(
        retries[..4],
        [200, 400, 800, 800].map(Duration::from_millis),
        "bounded exponential backoff"
    );
    expired.sort();
    assert_eq!(expired, [known.clone(), fresh.clone()]);
    let projection = store.projection();
    assert_eq!(projection.pause, None);
    let current = projection.current.clone().unwrap();
    for (key, freshness) in [(&known, Freshness::Stale), (&fresh, Freshness::Unknown)] {
        let subject = subject_of(&current, key);
        assert_eq!(
            (
                subject.freshness,
                subject.stale_reason.as_ref().map(|r| r.code),
                subject.error.as_ref().map(|e| e.code)
            ),
            (
                freshness,
                Some(StaleCode::MutationTimeout),
                Some(ObserverErrorCode::MutationInProgress)
            ),
            "{key}"
        );
    }
}

/// At start only the scopes whose defining files changed since their facts
/// were collected become dirty; unchanged ones keep their facts FRESH and
/// nothing is written for them.
#[test]
fn start_recheck_marks_only_changed_sources() {
    let root = tempfile::tempdir().unwrap();
    for (path, text) in [
        ("uv.lock", "version = 1\n"),
        ("Gepetto/Epoptis/observer/Cargo.lock", "version = 4\n"),
    ] {
        let path = root.path().join(path);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }
    let roots = RootSet::new(vec![(RootKey::Lane1, root.path().to_path_buf())], None);
    let probe = FsMutationProbe {
        roots: roots.clone(),
        launcher_dirs: Vec::new(),
        settle: Duration::from_millis(10),
        recent: Duration::ZERO,
    };
    let dir = tempfile::tempdir().unwrap();
    let (uv, cargo) = (
        key("uv-world-root", "lane_1"),
        key("cargo-world-observer", "lane_1"),
    );
    {
        let mut store = open(dir.path());
        let double = Double::default();
        let mut coordinator = Coordinator::new(
            "host-a",
            TIMING,
            Some(Box::new(double.clone())),
            Box::new(probe),
        );
        coordinator.request(&store, &uv, t(0));
        coordinator.request(&store, &cargo, t(0));
        coordinator.tick(&mut store, t(0));
        double.release(t(1));
        coordinator.tick(&mut store, t(1));
        let current = store.projection().current.clone().unwrap();
        assert!(subject_of(&current, &uv).source_identity.is_some());
    }
    std::fs::write(root.path().join("uv.lock"), "version = 2\n").unwrap();

    let mut store = open(dir.path());
    let changed = store
        .recheck_sources(|k| key_identity(&roots, k), t(10))
        .unwrap();
    assert_eq!(changed, std::slice::from_ref(&uv));
    let current = store.projection().current.clone().unwrap();
    let (u, c) = (subject_of(&current, &uv), subject_of(&current, &cargo));
    assert_eq!(
        (
            u.dirty,
            u.freshness,
            u.stale_reason.as_ref().map(|r| r.code)
        ),
        (
            true,
            Freshness::Stale,
            Some(StaleCode::SourceChangedAtStart)
        )
    );
    assert_eq!((c.dirty, c.freshness), (false, Freshness::Fresh));
    let generation = current.generation;
    store
        .recheck_sources(|k| key_identity(&roots, k), t(20))
        .unwrap();
    assert_eq!(
        store.projection().current.as_ref().unwrap().generation,
        generation,
        "nothing new written"
    );
}
