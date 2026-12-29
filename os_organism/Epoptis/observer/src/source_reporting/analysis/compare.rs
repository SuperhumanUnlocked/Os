//! Differences between a reference and a candidate, and the delta that turns
//! one result into the next (BL-207 AP-3 §§6.2, 6.3).

use std::collections::{BTreeMap, BTreeSet};

use super::contract::{Aspect, Binding, Block, Change, ChangeKind, Gap, GapCode, Key, Scope, Stop};
use super::reader::SourceSnapshot;
use super::store::{Current, Stored};

/// What the reference held about the requested scope.
pub(super) struct Reference<'a> {
    current: &'a Current,
    blocks: BTreeMap<Key, &'a Stored>,
    /// Some analysis covered the whole scope: a path without a block is new.
    pub covered: bool,
    /// Its links are all there are, so a missing consumer is none.
    complete: bool,
}

impl<'a> Reference<'a> {
    pub fn new(current: &'a Current, scope: &'a Scope, profiles: &'a [String]) -> Self {
        let payload = &current.payload;
        let everything = payload.scopes.iter().any(|record| {
            let coverage = &record.coverage;
            record.scope.paths().is_empty()
                && record.gaps.is_empty()
                && coverage.unsupported == 0
                && coverage.contexts.iter().all(|context| {
                    context.analyzed == context.files && context.achieved == Some(context.requested)
                })
        });
        Self {
            current,
            blocks: payload
                .within(scope, profiles)
                .map(|stored| (stored.block.key(), stored))
                .collect(),
            covered: payload.scopes.iter().any(|record| {
                record.scope.covers(scope)
                    && profiles
                        .iter()
                        .all(|profile| record.profiles.contains(profile))
            }),
            complete: everything
                && payload
                    .blocks
                    .iter()
                    .all(|stored| stored.block.facts.gaps.is_empty()),
        }
    }

    pub fn block(&self, key: &Key) -> Option<&'a Stored> {
        self.blocks.get(key).copied()
    }

    /// Whether the reference knows a file `path` or below it.
    pub fn knows(&self, entry: &str) -> bool {
        self.blocks
            .keys()
            .any(|(path, ..)| super::contract::within(entry, path))
    }

    /// Every difference between the reference and `blocks`. `facts`: the
    /// blocks were analyzed, so their facts count as well.
    pub fn changes(
        &self,
        snapshot: &SourceSnapshot,
        binding: &Binding,
        blocks: &[Block],
        facts: bool,
    ) -> Result<Vec<Change>, Stop> {
        let mut changes = Vec::new();
        let mut present = BTreeSet::new();
        let origins: BTreeMap<&str, &str> = snapshot
            .moves
            .iter()
            .map(|(old, new)| (new.as_str(), old.as_str()))
            .collect();
        for block in blocks {
            let key = block.key();
            let Some(stored) = self.block(&key) else {
                if self.covered {
                    let moved = origins.get(block.path.as_str()).copied();
                    changes.push(self.change(&key, ChangeKind::Added, Vec::new(), moved));
                }
                present.insert(key);
                continue;
            };
            let old = &stored.block;
            let mut aspects = Vec::new();
            if !snapshot.same_content(&block.path, &old.content)? {
                aspects.push(Aspect::Content);
            }
            for (differs, aspect) in [
                (old.domain != block.domain, Aspect::Domain),
                (
                    facts && (&old.facts, old.depth) != (&block.facts, block.depth),
                    Aspect::Facts,
                ),
                (old.mode != block.mode, Aspect::Mode),
                (old.role != block.role, Aspect::Role),
            ] {
                if differs {
                    aspects.push(aspect);
                }
            }
            if !aspects.is_empty() {
                let kind = if facts && old.depth.is_some() && block.depth.is_none() {
                    ChangeKind::Invalidated
                } else {
                    ChangeKind::Changed
                };
                changes.push(self.change(&key, kind, aspects, None));
            }
            present.insert(key);
        }
        for key in self.blocks.keys().filter(|key| !present.contains(*key)) {
            let moved = snapshot.moves.get(&key.0).map(String::as_str);
            changes.push(self.change(key, ChangeKind::Removed, Vec::new(), moved));
        }
        let mut contexts = BTreeSet::new();
        for ((_, context, profile), stored) in &self.blocks {
            let known = &self.current.binding(stored).contexts;
            if binding.contexts.contains_key(context)
                && known.get(context) != binding.contexts.get(context)
            {
                contexts.insert((context.clone(), profile.clone()));
            }
        }
        for (context, profile) in contexts {
            changes.push(Change {
                path: None,
                context,
                profile,
                kind: ChangeKind::Context,
                aspects: Vec::new(),
                consumers: Vec::new(),
                consumers_complete: false,
                moved: None,
            });
        }
        changes.sort_unstable();
        Ok(changes)
    }

    fn change(
        &self,
        (path, context, profile): &Key,
        kind: ChangeKind,
        aspects: Vec<Aspect>,
        moved: Option<&str>,
    ) -> Change {
        Change {
            path: Some(path.clone()),
            context: context.clone(),
            profile: profile.clone(),
            kind,
            aspects,
            consumers: self.current.consumers(path).map(str::to_string).collect(),
            // Who will use a new path is never known from the path.
            consumers_complete: self.complete && kind != ChangeKind::Added,
            moved: moved.map(str::to_string),
        }
    }
}

/// The blocks a receiver of `base` needs to hold `next`: new and changed ones.
pub(super) fn delta(base: &[&Block], next: &[Block]) -> Vec<Block> {
    let known: BTreeMap<Key, &Block> = base.iter().map(|block| (block.key(), *block)).collect();
    next.iter()
        .filter(|block| known.get(&block.key()) != Some(block))
        .cloned()
        .collect()
}

/// `base` with a delta applied: `blocks` replace, `changes` remove.
pub(super) fn apply(base: &[&Block], blocks: &[Block], changes: &[Change]) -> Vec<Block> {
    let mut held: BTreeMap<Key, Block> = base
        .iter()
        .map(|block| (block.key(), (*block).clone()))
        .collect();
    for change in changes {
        if let (ChangeKind::Removed, Some(path)) = (change.kind, &change.path) {
            held.remove(&(path.clone(), change.context.clone(), change.profile.clone()));
        }
    }
    held.extend(blocks.iter().map(|block| (block.key(), block.clone())));
    held.into_values().collect()
}

pub(super) fn inconsistent_delta() -> Stop {
    Gap::new(GapCode::StoreFailed, "the delta does not give the result").into()
}
