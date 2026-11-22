//! Rate-limited terminal lines (BL-192 AP-4).
//!
//! One line per (kind, subject) at most every `interval`; lines suppressed in
//! between are counted and the count is appended to the next line that passes.

use std::collections::BTreeMap;
use std::time::{Duration, Instant};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum LineKind {
    Hint,
    Coverage,
    Wait,
    Queue,
    Schedule,
}

impl LineKind {
    pub fn label(self) -> &'static str {
        match self {
            Self::Hint => "hint    ",
            Self::Coverage => "coverage",
            Self::Wait => "wait    ",
            Self::Queue => "queue   ",
            Self::Schedule => "schedule",
        }
    }
}

pub struct RateLimiter {
    interval: Duration,
    last: BTreeMap<(LineKind, String), (Instant, u32)>,
}

impl RateLimiter {
    pub const INTERVAL: Duration = Duration::from_secs(10);

    pub fn new(interval: Duration) -> Self {
        Self {
            interval,
            last: BTreeMap::new(),
        }
    }

    /// The line to print now, or `None` if this (kind, subject) printed within
    /// the interval (then it is counted).
    pub fn line(
        &mut self,
        kind: LineKind,
        subject: &str,
        text: &str,
        now: Instant,
    ) -> Option<String> {
        let slot = (kind, subject.to_string());
        match self.last.get_mut(&slot) {
            Some((at, suppressed)) if now < *at + self.interval => {
                *suppressed += 1;
                None
            }
            Some((at, suppressed)) => {
                let more = std::mem::take(suppressed);
                *at = now;
                Some(render(kind, text, more))
            }
            None => {
                self.last.insert(slot, (now, 0));
                Some(render(kind, text, 0))
            }
        }
    }
}

fn render(kind: LineKind, text: &str, suppressed: u32) -> String {
    if suppressed == 0 {
        format!("  {} {text}", kind.label())
    } else {
        format!(
            "  {} {text} (+{suppressed} similar suppressed)",
            kind.label()
        )
    }
}
