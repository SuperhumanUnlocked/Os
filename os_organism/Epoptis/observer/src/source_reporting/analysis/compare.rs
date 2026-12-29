//! Differences between a reference and a candidate, and the delta that turns
//! one result into the next (BL-207 AP-3 §§6.2, 6.3).

use std::collections::{BTreeMap, BTreeSet};

use super::contexts::{isolated, namespace};
use super::contract::{Aspect, Binding, Block, Change, ChangeKind, Gap, GapCode, Key, Scope, Stop};
use super::reader::SourceSnapshot;
use super::store::{Current, Stored};

/// What the reference held about the requested scope.
pub(super) struct Reference<'a> {
    current: &'a Current,
    blocks: BTreeMap<Key, &'a Stored>,
    /// Some analysis covered the whole scope: a path without a block is new.
    pub covered: bool,
    /// The (namespace, profile) pairs whose links are all there are: there a
    /// missing consumer is none.
    complete: BTreeSet<(&'a str, &'a str)>,
}

impl<'a> Reference<'a> {
    pub fn new(current: &'a Current, scope: &'a Scope, profiles: &'a [String]) -> Self {
        let payload = &current.payload;
        let shared: BTreeSet<(&str, &str)> = (payload.blocks.iter())
            .map(|Stored { block, .. }| (namespace(&block.context), block.profile.as_str()))
            .collect();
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
            complete: (shared.into_iter())
                .filter(|(namespace, profile)| knows_every_link(current, namespace, profile))
                .collect(),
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
            consumers: (self.current.consumers(context, path))
                .map(str::to_string)
                .collect(),
            // Who will use a new path is never known from the path.
            consumers_complete: kind != ChangeKind::Added
                && self.complete.contains(&(namespace(context), profile)),
            moved: moved.map(str::to_string),
        }
    }
}

/// Whether one analysis covered every context that can link to a file of
/// `space`, left nothing open there, and what is stored now still rests on the
/// same members and lookups. A namespace of its own answers for its directory
/// alone; in the others every language can have a consumer.
fn knows_every_link(current: &Current, space: &str, profile: &str) -> bool {
    let payload = &current.payload;
    let alone = isolated(space);
    let below = |path: &str| {
        let inside = |dir| path.strip_prefix(dir).is_some_and(|r| r.starts_with('/'));
        alone.is_some_and(inside)
    };
    let concerns = |context: &str| {
        let other = namespace(context);
        other == space || (alone.is_none() && isolated(other).is_none())
    };
    let stored = || {
        payload.blocks.iter().filter(|Stored { block, .. }| {
            block.profile == profile && (concerns(&block.context) || below(&block.path))
        })
    };
    payload.scopes.iter().any(|record| {
        let whole = match alone {
            None => record.scope.paths().is_empty(),
            Some(directory) => record.scope.holds(&format!("{directory}/")),
        };
        let elsewhere = |gap: &Gap| match (&gap.context, &gap.path) {
            (Some(context), path) => {
                !concerns(context) && !path.as_ref().is_some_and(|path| below(path))
            }
            (None, Some(path)) => alone.is_some() && !below(path),
            (None, None) => false,
        };
        let coverage = &record.coverage;
        let bound = &payload.bindings[record.binding.as_str()].contexts;
        whole
            && record.profiles.iter().any(|known| known == profile)
            && record.gaps.iter().all(elsewhere)
            // Where they lie is not recorded.
            && coverage.unsupported == 0
            && (coverage.contexts.iter())
                .filter(|known| concerns(&known.context))
                .all(|known| {
                    known.analyzed == known.files && known.achieved == Some(known.requested)
                })
            && stored().all(|known| {
                let block = &known.block;
                let now = current.binding(known).contexts.get(&block.context);
                block.depth == Some(record.depth)
                    && block.facts.gaps.is_empty()
                    && now == bound.get(&block.context)
            })
    })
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
