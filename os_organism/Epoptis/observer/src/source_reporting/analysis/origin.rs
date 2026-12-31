//! Where the target of each reference comes from: the candidate, an installed
//! environment, or not established (BL-207 AP-4 D11).
//!
//! An adapter states an origin per alternative with its proof. The Guard
//! holds each against what it bound itself: a statement that contradicts it
//! costs the answer, one it cannot confirm becomes `UNKNOWN`. Origins live as
//! long as the request; no result and no store has them.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};

use super::Batch;
use super::contexts::{Context, Rule, parent};
use super::contract::{Facts, Relation, Span};
use super::environment::{Provider, World};
use super::store::node_key;

const MARKER: &str = "__init__.py";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub(super) enum Origin {
    /// A file of the candidate.
    Internal,
    /// An installed file, or a module of the interpreter itself.
    External,
    Unknown,
}

/// One place in a source that refers to something, and all it can mean.
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Reference {
    /// The node the reference is in.
    pub source: String,
    pub relation: Relation,
    pub span: Span,
    /// Counts the references of one relation at one place, from 0.
    pub discriminator: u32,
    pub alternatives: Vec<Alternative>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Alternative {
    /// What must hold for it, beyond the conditions of the link.
    pub condition: Option<String>,
    pub expression: String,
    /// The absolute module name it was looked up by, if it was.
    pub module: Option<String>,
    /// The node of the candidate it means.
    pub target: Option<String>,
    pub origin: Origin,
    /// The adapter's name for how it got there.
    pub rule: String,
    pub proof: Proof,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
pub(super) enum Proof {
    /// The file of the candidate.
    Candidate {
        path: String,
    },
    /// The file of an environment that the lookup ends at.
    External {
        environment: String,
        root: String,
        path: String,
    },
    Builtin {
        environment: String,
    },
    /// Why nothing is established.
    Uncertain {
        reason: String,
    },
}

/// Path of a source → its references.
pub(super) type Origins = BTreeMap<String, Vec<Reference>>;

/// The references of the file `path`, which is asked about in `context`, once
/// every relation site of its `facts` has its origin and no origin is false.
pub(super) fn checked(
    batch: &Batch,
    path: &str,
    facts: &Facts,
    mut references: Vec<Reference>,
) -> Result<Vec<Reference>, String> {
    let refuse = |why: &str| Err(format!("{path}: {why}"));
    let context = batch.targets[path];
    let mut sites: BTreeSet<(Relation, Span)> = BTreeSet::new();
    for edge in &facts.edges {
        for at in &edge.evidence {
            let evidence = facts.evidence.get(*at as usize);
            let evidence =
                evidence.ok_or_else(|| format!("{path}: a link without its evidence"))?;
            sites.insert((edge.relation, evidence.span));
        }
    }
    for gap in &facts.gaps {
        match (gap.relation, gap.span) {
            (Some(relation), Some(span)) => {
                sites.insert((relation, span));
            }
            (Some(_), None) => return refuse("an open reference without its place"),
            _ => {}
        }
    }
    let mut stated: BTreeMap<(Relation, Span), BTreeSet<u32>> = BTreeMap::new();
    let own = node_key(path);
    for reference in &mut references {
        let known = stated
            .entry((reference.relation, reference.span))
            .or_default();
        if !known.insert(reference.discriminator) {
            return refuse("two origins of one reference");
        }
        if !of(&reference.source, &own) || reference.alternatives.is_empty() {
            return refuse("an origin without its reference");
        }
        for alternative in &mut reference.alternatives {
            judge(batch, context, path, alternative).map_err(|why| {
                format!("{path}: the origin of `{}`: {why}", alternative.expression)
            })?;
        }
    }
    if !stated.keys().eq(sites.iter()) {
        return refuse("the origins are not those of its references");
    }
    let counted = |known: &BTreeSet<u32>| known.iter().copied().eq(0..known.len() as u32);
    if !stated.values().all(counted) {
        return refuse("a reference is left out");
    }
    Ok(references)
}

/// `key` is the node `file` or one in it.
fn of(key: &str, file: &str) -> bool {
    key.strip_prefix(file)
        .is_some_and(|rest| rest.is_empty() || rest.starts_with('#'))
}

/// Refuse a false `stated`; make one that does not follow `UNKNOWN`.
fn judge(
    batch: &Batch,
    context: &Context,
    path: &str,
    stated: &mut Alternative,
) -> Result<(), &'static str> {
    let blank = |text: &str| text.trim().is_empty();
    let module = stated.module.as_deref();
    if blank(&stated.expression)
        || blank(&stated.rule)
        || stated.condition.as_deref().is_some_and(blank)
        || module.is_some_and(|name| name.split('.').any(blank))
    {
        return Err("it is not stated completely");
    }
    match (stated.origin, &stated.proof) {
        (Origin::Unknown, Proof::Uncertain { reason }) if !blank(reason) => Ok(()),
        (Origin::Internal, Proof::Candidate { path: file }) => {
            // A program nobody imports still sees itself.
            if file != path && !in_context(batch, context, file) {
                return Err("a file its context cannot see");
            }
            let target = stated.target.as_deref();
            if !target.is_some_and(|key| of(key, &node_key(file))) {
                return Err("its target is not in its file");
            }
            let found = |name: &str| {
                let name = name.replace('.', "/");
                (starts(batch, context, path).iter()).any(|root| provides(root, &name, file))
            };
            if !module.is_none_or(found) {
                return Err("the file does not lie where its name is looked up");
            }
            Ok(())
        }
        (Origin::External, proof) => {
            let (Some(module), None) = (module, &stated.target) else {
                return Err("an external one has a module and no target");
            };
            let (Proof::External { environment, .. } | Proof::Builtin { environment }) = proof
            else {
                return Err("an external one without its proof");
            };
            let Some(world) = batch.environments.of(context) else {
                return Err("its context has no environment");
            };
            if world.name != environment {
                return Err("another environment than its context's");
            }
            match external(batch, context, path, module, world, proof)? {
                None => Ok(()),
                Some(reason) => {
                    stated.origin = Origin::Unknown;
                    stated.proof = Proof::Uncertain { reason };
                    Ok(())
                }
            }
        }
        _ => Err("an origin without its proof"),
    }
}

/// Whether `proof` shows that `module` comes from `world`: an error when it
/// is false, a reason when it is not established.
fn external(
    batch: &Batch,
    context: &Context,
    path: &str,
    module: &str,
    world: &World,
    proof: &Proof,
) -> Result<Option<String>, &'static str> {
    if let Proof::External { root, path, .. } = proof
        && !world.holds(root, path)
    {
        return Err("a file its environment does not have");
    }
    let found = match world.provider(module) {
        Ok(found) => found,
        Err(why) => return Ok(Some(why)),
    };
    let same = match (&found, proof) {
        (Provider::Builtin, Proof::Builtin { .. }) => true,
        (
            Provider::File { root, path },
            Proof::External {
                root: named,
                path: file,
                ..
            },
        ) => root == named && path == file,
        _ => false,
    };
    if !same {
        return Err("another entry of the environment comes first");
    }
    // Only a built-in module comes before the candidate's.
    let outermost = module.split('.').next().unwrap_or(module);
    let shadowed = |root: &String| {
        let base = joined(root, outermost);
        [format!("{base}/{MARKER}"), format!("{base}.py")]
            .iter()
            .any(|file| in_context(batch, context, file))
    };
    if found != Provider::Builtin && starts(batch, context, path).iter().any(shadowed) {
        return Err("a module of the candidate comes first");
    }
    Ok(None)
}

fn in_context(batch: &Batch, context: &Context, path: &str) -> bool {
    let given = batch.sources.get(path);
    given.is_some_and(|given| given.namespace == Some(context.namespace()))
}

fn joined(root: &str, name: &str) -> String {
    if root.is_empty() {
        name.into()
    } else {
        format!("{root}/{name}")
    }
}

/// `file` is the module `name` (its parts divided by `/`) below `root`.
fn provides(root: &str, name: &str, file: &str) -> bool {
    let base = joined(root, name);
    file == format!("{base}/{MARKER}") || file == format!("{base}.py")
}

/// Where a lookup in `path` starts among the candidate's directories.
fn starts(batch: &Batch, context: &Context, path: &str) -> Vec<String> {
    let mut roots = context.roots.clone();
    if context.rule == Rule::Project {
        let mut directory = parent(path);
        while !directory.is_empty() && in_context(batch, context, &joined(directory, MARKER)) {
            directory = parent(directory);
        }
        roots.push(directory.into());
    }
    roots
}
