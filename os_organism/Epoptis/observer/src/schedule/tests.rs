//! The schedule with an injected clock (fixed offsets; 2026-11-22 is a Sunday).

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};

use super::*;
use crate::coordinator::{Collector, Coordinator, CoordinatorTiming, MutationProbe, Notice, Probe};
use crate::state::Store;
use crate::state::batch::{Outcome, SubjectDescriptor};
use crate::state::freshness::FreshnessPolicy;

const CST: FixedOffset = FixedOffset(-6 * 3_600);
const CET: FixedOffset = FixedOffset(3_600);

fn ts(text: &str) -> Timestamp {
    Timestamp::parse(text).expect(text)
}

/// cadence, clock, now, expected last slot, expected next slot
type SlotCase = (
    Cadence,
    FixedOffset,
    &'static str,
    Option<&'static str>,
    Option<&'static str>,
);

/// Slots are 03:00 local: every day, every Sunday, day 1 of every month.
#[test]
fn slots_are_three_in_the_morning_local_time() {
    let cases: &[SlotCase] = &[
        (
            Cadence::Daily,
            CST,
            "2026-11-22T09:00:00.000Z",
            Some("2026-11-22T09:00:00.000Z"),
            Some("2026-11-23T09:00:00.000Z"),
        ),
        (
            Cadence::Daily,
            CST,
            "2026-11-22T08:59:59.999Z",
            Some("2026-11-21T09:00:00.000Z"),
            Some("2026-11-22T09:00:00.000Z"),
        ),
        (
            Cadence::Daily,
            CET,
            "2026-11-22T01:30:00.000Z",
            Some("2026-11-21T02:00:00.000Z"),
            Some("2026-11-22T02:00:00.000Z"),
        ),
        (
            Cadence::Weekly,
            CST,
            "2026-11-25T12:00:00.000Z",
            Some("2026-11-22T09:00:00.000Z"),
            Some("2026-11-29T09:00:00.000Z"),
        ),
        (
            Cadence::Weekly,
            CST,
            "2026-11-22T08:00:00.000Z",
            Some("2026-11-15T09:00:00.000Z"),
            Some("2026-11-22T09:00:00.000Z"),
        ),
        (
            Cadence::Monthly,
            CST,
            "2026-11-22T12:00:00.000Z",
            Some("2026-11-01T09:00:00.000Z"),
            Some("2026-12-01T09:00:00.000Z"),
        ),
        (
            Cadence::Monthly,
            CST,
            "2026-12-01T08:00:00.000Z",
            Some("2026-11-01T09:00:00.000Z"),
            Some("2026-12-01T09:00:00.000Z"),
        ),
        (
            Cadence::Monthly,
            CST,
            "2027-01-01T05:00:00.000Z",
            Some("2026-12-01T09:00:00.000Z"),
            Some("2027-01-01T09:00:00.000Z"),
        ),
        (Cadence::No, CST, "2026-11-22T12:00:00.000Z", None, None),
    ];
    for (cadence, clock, now, last, next) in cases {
        let now = ts(now);
        assert_eq!(
            last_slot(*cadence, now, clock),
            last.map(ts),
            "last {cadence:?} {now}"
        );
        assert_eq!(
            next_slot(*cadence, now, clock),
            next.map(ts),
            "next {cadence:?} {now}"
        );
    }
}

fn entry(guard: &str, env: &str, cadence: Cadence, catchup: bool, now: Timestamp) -> ScheduleEntry {
    ScheduleEntry {
        guard_id: guard.into(),
        physical_environment_id: env.into(),
        cadence,
        last_due: last_slot(cadence, now, &CST),
        last_run: None,
        catchup,
    }
}

/// Eleven simulated days, hourly checks, the Observer down from Monday 00:00Z
/// to Thursday 15:00Z: lane_1 Daily and lane_2 Weekly run at every slot; after
/// the downtime lane_1 catches up exactly one missed slot, the entry without
/// catchup skips it; `No` never runs; scopes due together come back together.
#[test]
fn mixed_cadences_catch_up_at_most_once_and_coalesce() {
    let start = ts("2026-11-20T12:00:00.000Z");
    let mut entries = vec![
        entry("uv-world-root", "lane_1", Cadence::Daily, true, start),
        entry("uv-world-root", "lane_2", Cadence::Weekly, true, start),
        entry("cargo-world-observer", "lane_1", Cadence::No, true, start),
        entry("cargo-world-seed", "lane_1", Cadence::Daily, false, start),
    ];
    let (down_from, down_to) = (
        ts("2026-11-23T00:00:00.000Z"),
        ts("2026-11-26T15:00:00.000Z"),
    );
    let mut runs: BTreeMap<String, (u32, u32, u32)> = BTreeMap::new();
    let mut together = Vec::new();
    for hour in 0..=(11 * 24) {
        let now = start.plus(Duration::from_secs(hour * 3_600));
        if now >= down_from && now < down_to {
            continue;
        }
        let found = due(&entries, now, &CST, GRACE);
        if found.iter().filter(|d| d.runs).count() > 1 {
            together.push((
                now,
                found
                    .iter()
                    .filter(|d| d.runs)
                    .map(|d| d.key.to_string())
                    .collect::<Vec<_>>(),
            ));
        }
        for scope in found {
            let counts = runs.entry(scope.key.to_string()).or_default();
            match (scope.runs, scope.missed) {
                (true, false) => counts.0 += 1,
                (true, true) => counts.1 += 1,
                (false, _) => counts.2 += 1,
            }
            let slot = entries
                .iter_mut()
                .find(|e| {
                    e.guard_id == scope.entry.guard_id
                        && e.physical_environment_id == scope.entry.physical_environment_id
                })
                .unwrap();
            *slot = scope.entry;
        }
    }
    // (regular runs, caught-up runs, skipped missed slots); daily regular
    // slots: Nov 21, 22, 27, 28, 29, 30, Dec 1 (23..26 fall in the downtime).
    let expected: BTreeMap<String, (u32, u32, u32)> = [
        ("uv-world-root@lane_1", (7, 1, 0)),
        ("uv-world-root@lane_2", (2, 0, 0)),
        ("cargo-world-seed@lane_1", (7, 0, 1)),
    ]
    .into_iter()
    .map(|(k, v)| (k.to_string(), v))
    .collect();
    assert_eq!(runs, expected);
    let sunday = together
        .iter()
        .find(|(now, _)| *now == ts("2026-11-22T09:00:00.000Z"))
        .expect("Sunday 03:00 local: three scopes due together");
    assert_eq!(sunday.1.len(), 3, "{sunday:?}");
}

#[derive(Clone, Default)]
struct Recorder(Arc<Mutex<Vec<Vec<SubjectKey>>>>);

impl Collector for Recorder {
    fn start(&mut self, selection: &[SubjectDescriptor]) {
        self.0
            .lock()
            .unwrap()
            .push(selection.iter().map(|d| d.key.clone()).collect());
    }
    fn poll(
        &mut self,
        _current: Option<&crate::state::model::Current>,
    ) -> Option<Vec<(SubjectKey, Outcome)>> {
        None
    }
}

struct Settled;

impl MutationProbe for Settled {
    fn check(&mut self, _key: &SubjectKey) -> Probe {
        Probe::Stable { identity: None }
    }
}

/// Scopes due together are queued at once and share one batch.
#[test]
fn scopes_due_together_share_one_batch() {
    let now = ts("2026-11-22T09:00:00.000Z");
    let entries: Vec<ScheduleEntry> = [
        ("uv-world-root", "lane_1", Cadence::Daily),
        ("uv-world-root", "lane_2", Cadence::Weekly),
    ]
    .iter()
    .map(|(g, e, c)| entry(g, e, *c, true, ts("2026-11-21T12:00:00.000Z")))
    .collect();
    let keys: Vec<SubjectKey> = due(&entries, now, &CST, GRACE)
        .into_iter()
        .filter(|d| d.runs)
        .map(|d| d.key)
        .collect();
    assert_eq!(keys.len(), 2);
    let dir = tempfile::tempdir().unwrap();
    let mut store = Store::open(dir.path(), "lane-1", FreshnessPolicy::RULED, now)
        .unwrap()
        .0;
    let recorder = Recorder::default();
    let mut coordinator = Coordinator::new(
        "host-a",
        CoordinatorTiming::DEFAULT,
        Some(Box::new(recorder.clone())),
        Box::new(Settled),
    );
    coordinator.schedule(&store, &keys, now);
    let notices = coordinator.tick(&mut store, now);
    assert!(
        matches!(&notices[..], [Notice::BatchStarted { keys: started }] if started.len() == 2),
        "{notices:?}"
    );
    assert_eq!(recorder.0.lock().unwrap().len(), 1, "one batch");
}
