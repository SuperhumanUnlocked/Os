//! Freshness (PM/PL ruling).
//!
//! `installed` and `declared` facts have no time expiry: they stay valid while
//! the watch of their scope is unbroken, and the subject turns STALE on a change
//! hint, a coverage gap or a changed source at start (all set `dirty`). Only the
//! upstream `latest` expires, after its TTL. A subject is UNKNOWN without facts
//! (its own, or its rows' when it has none of its own, as the host subject);
//! STALE when it is dirty, its facts are historical, or its `latest` expired;
//! FRESH otherwise. Freshness never touches conformity: an expired `latest`
//! makes the subject STALE, never DRIFT.
//!
//! The Database Guard's subject is judged by its rows, each evaluated in
//! `batch::advance` (no time expiry, as local facts): UNKNOWN when no row has
//! facts, FRESH when every row is FRESH and the subject is neither dirty nor
//! historical, else STALE.

use std::time::Duration;

use super::model::{DATABASE_GUARD, Fact, Freshness, SourceKind, Subject};
use crate::timestamp::Timestamp;

const DAY: u64 = 86_400;

/// The time-to-live of each source kind; `None` = no time expiry.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FreshnessPolicy {
    pub local_inspection: Option<Duration>,
    pub declaration: Option<Duration>,
    pub upstream_registry: Option<Duration>,
}

impl FreshnessPolicy {
    /// The ruled values: local facts never expire by time, upstream after 8 days.
    pub const RULED: Self = Self {
        local_inspection: None,
        declaration: None,
        upstream_registry: Some(Duration::from_secs(8 * DAY)),
    };

    pub fn ttl(&self, kind: SourceKind) -> Option<Duration> {
        match kind {
            SourceKind::LocalInspection => self.local_inspection,
            SourceKind::Declaration => self.declaration,
            SourceKind::UpstreamRegistry => self.upstream_registry,
        }
    }

    pub fn fact(&self, fact: &Fact, now: Timestamp) -> Freshness {
        match self.ttl(fact.source.kind) {
            Some(ttl) if now > fact.as_of.plus(ttl) => Freshness::Stale,
            _ => Freshness::Fresh,
        }
    }

    /// A subject without facts of its own (the host subject) is judged by the
    /// facts of its dependency rows.
    pub fn subject(&self, subject: &Subject, now: Timestamp) -> Freshness {
        if subject.guard == DATABASE_GUARD {
            return database_subject(subject);
        }
        let mut facts: Vec<&Fact> = [&subject.installed, &subject.declared, &subject.latest]
            .into_iter()
            .flatten()
            .collect();
        if facts.is_empty() {
            facts = subject
                .rows
                .iter()
                .flat_map(|row| [&row.installed, &row.declared, &row.latest])
                .flatten()
                .collect();
        }
        if facts.is_empty() {
            Freshness::Unknown
        } else if subject.dirty
            || subject.historical
            || facts
                .iter()
                .any(|fact| self.fact(fact, now) == Freshness::Stale)
        {
            Freshness::Stale
        } else {
            Freshness::Fresh
        }
    }
}

fn database_subject(subject: &Subject) -> Freshness {
    let rows = &subject.database_rows;
    if rows.iter().all(|row| row.observed_at.is_none()) {
        Freshness::Unknown
    } else if subject.dirty
        || subject.historical
        || rows.iter().any(|row| row.freshness != Freshness::Fresh)
    {
        Freshness::Stale
    } else {
        Freshness::Fresh
    }
}
