//! What must be analyzed again (BL-207 AP-3 §6.2). The Source Reader has
//! verified the candidate before, and [`super::compare`] says afterwards what
//! differs; this module only divides the requested files of one context.

use std::collections::BTreeSet;

use super::compare::Reference;
use super::contract::{Assurance, Binding, Block, Depth, GapCode};
use super::store::Current;

/// The requested files of one context.
pub(super) struct Plan {
    /// Their stored facts still hold.
    pub kept: Vec<Block>,
    /// Bare: to be analyzed.
    pub open: Vec<Block>,
}

/// Divide `wanted`, the bare blocks of one context. A stored block holds when
/// its file is the same, everything its links can depend on is the same (the
/// context's hash), its facts have the depth asked for and miss no answer of
/// the analyzer, and its source was as good as this one.
pub(super) fn plan(
    known: Option<(&Reference, &Current)>,
    binding: &Binding,
    wanted: Vec<Block>,
    depth: Depth,
) -> Plan {
    let mut plan = Plan {
        kept: Vec::new(),
        open: Vec::new(),
    };
    let changed = candidates(known.map(|(reference, _)| reference), &wanted);
    for block in wanted {
        let holds =
            known
                .filter(|_| !changed.contains(&block.path))
                .and_then(|(reference, current)| {
                    let stored = reference.block(&block.key())?;
                    let bound = &current.binding(stored).contexts;
                    (stored.block.depth == Some(depth)
                        && !unanswered(&stored.block)
                        && bound.get(&block.context) == binding.contexts.get(&block.context)
                        && (current.assurance(stored) == Assurance::Stable
                            || binding.candidate.assurance == Assurance::Provisional))
                        .then(|| stored.block.clone())
                });
        match holds {
            Some(stored) => plan.kept.push(stored),
            None => plan.open.push(block),
        }
    }
    plan
}

/// Whether the adapter marked the file: the tool it asks failed, so another
/// run can find more. What a complete run leaves open has other codes.
fn unanswered(block: &Block) -> bool {
    (block.facts.gaps.iter()).any(|gap| gap.code == GapCode::AdapterFailed)
}

/// The files to analyze whatever their context says: those whose identity is
/// not the stored one. Paths named by a hint would join this set, and only
/// this set: that can add work, and can neither keep a fact nor say that a
/// file is unchanged.
fn candidates(known: Option<&Reference>, wanted: &[Block]) -> BTreeSet<String> {
    let identity = |block: &Block| {
        let content = block.content.clone();
        (content, block.mode.clone(), block.domain, block.role)
    };
    let same = |block: &&Block| {
        let stored = known.and_then(|known| known.block(&block.key()));
        stored.is_some_and(|stored| identity(&stored.block) == identity(block))
    };
    wanted
        .iter()
        .filter(|block| !same(block))
        .map(|block| block.path.clone())
        .collect()
}
