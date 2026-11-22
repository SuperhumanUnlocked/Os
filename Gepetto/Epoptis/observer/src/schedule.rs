//! The observation schedule (BL-192 AP-4): when each (guard, physical
//! environment) is due, from its `schedule.json` entry.
//!
//! - `Daily` is every day at 03:00, `Weekly` every Sunday at 03:00, `Monthly`
//!   day 1 of every month at 03:00, all in local time; `No` has no slots (it
//!   disables periodic work only; hints still queue).
//! - A scope is due when the latest slot at or before now is later than its
//!   `last_due`. Only that latest slot counts, so after the Observer was down
//!   over several slots at most ONE missed run is caught up, and only when the
//!   entry's `catchup` is set; without it a missed slot is recorded as passed
//!   and nothing runs. A slot seen within the grace period after it is a
//!   regular run, not a catch-up.
//! - Every scope due in the same check is returned together, so the
//!   Coordinator queues their subjects at once and they share one batch.
//! - `Development` is no scope: only `production`, `lane_1`, `lane_2`.
//! - The clock is injected ([`LocalClock`]); the binary uses the Windows time
//!   zone's current bias ([`SystemLocalClock`]).

use std::time::Duration;

use crate::state::model::{Cadence, ScheduleEntry, SubjectKey};
use crate::timestamp::{Timestamp, civil_from_days, days_from_civil};

const DAY_MS: i64 = 86_400_000;
const SLOT_MS: i64 = 3 * 3_600_000;

/// Local wall-clock offset from UTC.
pub trait LocalClock {
    /// Seconds to add to UTC for local time at `utc`.
    fn offset_seconds(&self, utc: Timestamp) -> i64;
}

/// A fixed offset (tests, or a zone without daylight saving).
#[derive(Debug, Clone, Copy)]
pub struct FixedOffset(pub i64);

impl LocalClock for FixedOffset {
    fn offset_seconds(&self, _utc: Timestamp) -> i64 {
        self.0
    }
}

/// The Windows time zone via `FileTimeToLocalFileTime`, which applies the bias
/// in force NOW (daylight saving included) to every instant: a slot on the
/// other side of a daylight-saving change is off by that hour until the change
/// has happened.
#[derive(Debug, Clone, Copy, Default)]
pub struct SystemLocalClock;

impl LocalClock for SystemLocalClock {
    fn offset_seconds(&self, utc: Timestamp) -> i64 {
        use windows_sys::Win32::Foundation::FILETIME;
        use windows_sys::Win32::Storage::FileSystem::FileTimeToLocalFileTime;
        // FILETIME counts 100 ns since 1601-01-01.
        const EPOCH_DIFF_MS: u64 = 11_644_473_600_000;
        let ticks = (utc.as_millis() + EPOCH_DIFF_MS) * 10_000;
        let file = FILETIME {
            dwLowDateTime: ticks as u32,
            dwHighDateTime: (ticks >> 32) as u32,
        };
        let mut local = FILETIME {
            dwLowDateTime: 0,
            dwHighDateTime: 0,
        };
        // SAFETY: both pointers are to valid FILETIME values for the call.
        if unsafe { FileTimeToLocalFileTime(&file, &mut local) } == 0 {
            return 0;
        }
        let local_ticks = (u64::from(local.dwHighDateTime) << 32) | u64::from(local.dwLowDateTime);
        (local_ticks as i64 - ticks as i64) / 10_000_000
    }
}

/// The latest slot of `cadence` at or before `now`.
pub fn last_slot(cadence: Cadence, now: Timestamp, clock: &dyn LocalClock) -> Option<Timestamp> {
    let offset_ms = clock.offset_seconds(now) * 1_000;
    let local_now = now.as_millis() as i64 + offset_ms;
    let today = local_now.div_euclid(DAY_MS);
    let slot_of = |day: i64| day * DAY_MS + SLOT_MS;
    let day = match cadence {
        Cadence::No => return None,
        Cadence::Daily => {
            if slot_of(today) <= local_now {
                today
            } else {
                today - 1
            }
        }
        Cadence::Weekly => {
            // 1970-01-01 was a Thursday; Sunday is (days + 4) % 7 == 0.
            let mut day = today - (today + 4).rem_euclid(7);
            if slot_of(day) > local_now {
                day -= 7;
            }
            day
        }
        Cadence::Monthly => {
            let (year, month, _) = civil_from_days(today);
            let first = days_from_civil(year, month, 1);
            if slot_of(first) <= local_now {
                first
            } else {
                let (year, month) = if month == 1 {
                    (year - 1, 12)
                } else {
                    (year, month - 1)
                };
                days_from_civil(year, month, 1)
            }
        }
    };
    u64::try_from(slot_of(day) - offset_ms)
        .ok()
        .map(Timestamp::from_millis)
}

/// The first slot of `cadence` after `now`. Slots are at least a day apart,
/// so the first whole-day step whose latest slot is after `now` names it.
pub fn next_slot(cadence: Cadence, now: Timestamp, clock: &dyn LocalClock) -> Option<Timestamp> {
    (1..=32).find_map(|days| {
        let ahead = now.plus(Duration::from_millis(days * DAY_MS as u64));
        last_slot(cadence, ahead, clock).filter(|slot| *slot > now)
    })
}

/// One scope found due by [`due`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DueScope {
    pub key: SubjectKey,
    pub slot: Timestamp,
    /// The entry with `last_due` advanced to `slot`; to be persisted.
    pub entry: ScheduleEntry,
    /// The slot passed while the Observer was not checking.
    pub missed: bool,
    /// Whether it runs: regular, or a missed slot with `catchup`.
    pub runs: bool,
}

/// Scopes whose latest slot is newer than their `last_due`. `grace` is how
/// late a slot may be noticed and still count as a regular run.
pub fn due(
    entries: &[ScheduleEntry],
    now: Timestamp,
    clock: &dyn LocalClock,
    grace: Duration,
) -> Vec<DueScope> {
    let mut out = Vec::new();
    for entry in entries {
        let Some(slot) = last_slot(entry.cadence, now, clock) else {
            continue;
        };
        if entry.last_due.is_some_and(|last| last >= slot) {
            continue;
        }
        let missed = now > slot.plus(grace);
        let mut next = entry.clone();
        next.last_due = Some(slot);
        out.push(DueScope {
            key: SubjectKey {
                guard: entry.guard_id.clone(),
                physical_id: entry.physical_environment_id.clone(),
            },
            slot,
            entry: next,
            missed,
            runs: !missed || entry.catchup,
        });
    }
    out
}

/// How late a slot may be noticed and still be a regular run.
pub const GRACE: Duration = Duration::from_secs(120);

#[cfg(test)]
mod tests;
