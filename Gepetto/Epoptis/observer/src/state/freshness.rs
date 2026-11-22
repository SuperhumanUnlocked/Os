//! Freshness: a typed time-to-live per source kind.
//!
//! A fact is FRESH while `as_of + ttl(source kind)` has not passed, else STALE.
//! A subject is STALE when any present fact is, or when its facts are historical
//! (kept from the last success after a failed attempt); UNKNOWN when it has no
//! facts; FRESH otherwise. Freshness never touches conformity: an expired
//! upstream `latest` makes the subject STALE, never DRIFT, and leaves the
//! collector's CONFORMS/DRIFT/UNKNOWN as it was.

use std::time::Duration;

use super::model::{Fact, Freshness, SourceKind, Subject};
use crate::timestamp::Timestamp;

const HOUR: u64 = 3_600;

/// The TTL of each source kind.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FreshnessPolicy {
    pub local_inspection: Duration,
    pub declaration: Duration,
    pub upstream_registry: Duration,
}

impl FreshnessPolicy {
    /// The values this build runs with (proposed in BL-192 AP-3, pending PM
    /// ruling): a daily local check plus two hours of slack, a weekly upstream
    /// check plus one day.
    pub const PROPOSED: Self = Self {
        local_inspection: Duration::from_secs(26 * HOUR),
        declaration: Duration::from_secs(26 * HOUR),
        upstream_registry: Duration::from_secs(8 * 24 * HOUR),
    };

    pub fn ttl(&self, kind: SourceKind) -> Duration {
        match kind {
            SourceKind::LocalInspection => self.local_inspection,
            SourceKind::Declaration => self.declaration,
            SourceKind::UpstreamRegistry => self.upstream_registry,
        }
    }

    pub fn fact(&self, fact: &Fact, now: Timestamp) -> Freshness {
        if now <= fact.as_of.plus(self.ttl(fact.source.kind)) {
            Freshness::Fresh
        } else {
            Freshness::Stale
        }
    }

    pub fn subject(&self, subject: &Subject, now: Timestamp) -> Freshness {
        let facts: Vec<&Fact> = [&subject.installed, &subject.declared, &subject.latest]
            .into_iter()
            .flatten()
            .collect();
        if facts.is_empty() {
            Freshness::Unknown
        } else if subject.historical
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
