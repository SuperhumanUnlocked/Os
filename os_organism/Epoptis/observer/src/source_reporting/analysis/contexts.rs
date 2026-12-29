//! Resolution contexts: which files look names up together, what they can see
//! and where a lookup starts (BL-207 AP-3 §5.1). Derived from metadata the
//! candidate has; the rules are in the Observer FACT_SHEET, *Contexts*.
//!
//! A context is named `<namespace>[#<view>]`. Two contexts can link to each
//! other's files only inside one namespace, and nothing is looked up outside
//! it. A directory alone gives no namespace of its own: a nested project gets
//! one when no package chain leads to it, a sandbox case when its instrument
//! binds it ([`cases`]).

mod cases;

use std::collections::{BTreeMap, BTreeSet};

use serde::Serialize;

use super::contract::{Content, Gap, Scope, Stop};
use super::reader::{File, SourceSnapshot, is_lookup};
use crate::source_reporting::classify::Label;

const MARKER: &str = "__init__.py";

/// How the lookup roots of a context are used.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub(super) enum Rule {
    /// The roots of a known command, in its order: the first hit counts.
    Launch,
    /// The roots, and the first directory above the file that is no package.
    /// Their order is not known: two hits are an ambiguity.
    Project,
}

#[derive(Debug)]
pub(super) struct Context {
    pub name: String,
    pub language: Label,
    pub rule: Rule,
    pub roots: Vec<String>,
    /// The files whose names are looked up here.
    pub members: BTreeSet<String>,
    /// Whether a lookup in the namespace can find them.
    pub found: bool,
    /// The metadata it was derived from, present or not.
    pub inputs: BTreeSet<String>,
    /// Why its bindings are not established: no fact is claimed in it.
    pub broken: Option<String>,
}

impl Context {
    pub fn namespace(&self) -> &str {
        namespace(&self.name)
    }
}

/// What a context named `context` shares its files with.
pub(super) fn namespace(context: &str) -> &str {
    context.split_once('#').map_or(context, |(own, _)| own)
}

/// The directory a namespace of its own ends at; none for one that spans the
/// repository.
pub(super) fn isolated(namespace: &str) -> Option<&str> {
    namespace.split_once(':').map(|(_, directory)| directory)
}

/// Whether contexts are derived from the content of `path`, beside the
/// sources and the files [`is_lookup`] names.
pub(super) fn steers(path: &str) -> bool {
    cases::steers(path)
}

/// Every context of one candidate.
pub(super) struct Contexts {
    /// By name.
    all: BTreeMap<String, Context>,
    /// Namespace → every file a lookup can see in it.
    visible: BTreeMap<String, BTreeSet<String>>,
    /// What the metadata leaves open, each with its context and a path.
    gaps: Vec<Gap>,
}

impl Contexts {
    pub fn derive(snapshot: &SourceSnapshot) -> Result<Self, Stop> {
        let bound = cases::derive(snapshot)?;
        let mut all: BTreeMap<String, Context> = BTreeMap::new();
        for (path, file) in &snapshot.files {
            let Some(language) = file.language() else {
                continue;
            };
            if language == Label::Python && cases::directory(path).is_some() {
                continue;
            }
            let project = Project::of(&snapshot.files, language, path);
            let context = all
                .entry(project.name.clone())
                .or_insert_with(|| project.context(&snapshot.files, language));
            context.members.insert(path.clone());
        }
        all.extend((bound.contexts.into_iter()).map(|context| (context.name.clone(), context)));
        let mut visible: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
        for context in all.values() {
            let seen = visible.entry(context.namespace().into()).or_default();
            if context.found {
                seen.extend(context.members.iter().cloned());
            }
        }
        Ok(Self {
            all,
            visible,
            gaps: bound.gaps,
        })
    }

    pub fn all(&self) -> impl Iterator<Item = &Context> {
        self.all.values()
    }

    /// Every file a lookup in `namespace` can find.
    pub fn visible(&self, namespace: &str) -> &BTreeSet<String> {
        &self.visible[namespace]
    }

    /// What is open about the contexts `scope` reaches into.
    pub fn gaps(&self, scope: &Scope) -> Vec<Gap> {
        let touched = |gap: &&Gap| {
            let context = gap.context.as_ref().and_then(|name| self.all.get(name));
            gap.path.as_ref().is_some_and(|path| scope.holds(path))
                || context.is_some_and(|known| known.members.iter().any(|path| scope.holds(path)))
        };
        self.gaps.iter().filter(touched).cloned().collect()
    }
}

/// Whether the bytes of the visible file `path` can change what a name in
/// another file means. A deeper answer than L1 can depend on any body, and of
/// a language without a rule here nothing less is known.
pub(super) fn decides(language: Label, deep: bool, path: &str) -> bool {
    deep || language != Label::Python || name_of(path) == MARKER
}

/// What a context's links can depend on, beside the bytes of the linking file
/// itself, which its block has.
pub(super) fn inputs<'a>(
    contexts: &'a Contexts,
    context: &'a Context,
    files: &'a BTreeMap<String, File>,
    deep: bool,
) -> impl Serialize + 'a {
    let content = |path: &String| files.get(path).map(|file| &file.content);
    let visible: Vec<(&String, Option<&Content>)> = contexts
        .visible(context.namespace())
        .iter()
        .map(|path| {
            let decides = decides(context.language, deep, path);
            (path, content(path).filter(|_| decides))
        })
        .collect();
    let metadata: Vec<(&String, Option<&Content>)> = (context.inputs.iter())
        .map(|path| (path, content(path)))
        .collect();
    (
        (context.rule, &context.roots, &context.broken),
        &context.members,
        visible,
        metadata,
    )
}

/// The project a source belongs to: the nearest directory with the metadata
/// file of its language.
struct Project {
    name: String,
    directory: String,
    /// Where its absolute names start.
    root: String,
}

fn manifest(language: Label) -> Option<&'static str> {
    match language {
        Label::JavaScript => Some("package.json"),
        Label::Python => Some("pyproject.toml"),
        Label::Rust => Some("Cargo.toml"),
        _ => None,
    }
}

fn name_of(path: &str) -> &str {
    path.rsplit('/').next().unwrap_or(path)
}

pub(super) fn parent(path: &str) -> &str {
    path.rsplit_once('/').map_or("", |(directory, _)| directory)
}

fn joined(directory: &str, name: &str) -> String {
    if directory.is_empty() {
        name.into()
    } else {
        format!("{directory}/{name}")
    }
}

/// The nearest directory above `path` with a project file; the repository
/// root when there is none.
fn nearest<'p>(files: &BTreeMap<String, File>, language: Label, path: &'p str) -> &'p str {
    let Some(manifest) = manifest(language) else {
        return "";
    };
    let mut directory = parent(path);
    while !directory.is_empty() && !files.contains_key(&joined(directory, manifest)) {
        directory = parent(directory);
    }
    directory
}

impl Project {
    fn of(files: &BTreeMap<String, File>, language: Label, path: &str) -> Self {
        let directory = nearest(files, language, path);
        let own = |namespace: String, root: &str| Self {
            name: if directory == root {
                namespace
            } else {
                format!("{namespace}#{directory}")
            },
            directory: directory.into(),
            root: root.into(),
        };
        if language != Label::Python {
            // Nothing here shows that such a project is on its own.
            return own(language.as_str().into(), "");
        }
        let mut root = directory;
        while !root.is_empty() && files.contains_key(&joined(root, MARKER)) {
            root = parent(root);
        }
        if root.is_empty() {
            own(language.as_str().into(), "")
        } else if root != directory && nearest(files, language, &joined(root, MARKER)) == root {
            // A package of another nested project shares that one's names.
            own(format!("{}:{root}", language.as_str()), root)
        } else {
            own(format!("{}:{directory}", language.as_str()), directory)
        }
    }

    fn context(&self, files: &BTreeMap<String, File>, language: Label) -> Context {
        let configures = |name: &str| match language {
            Label::JavaScript => matches!(name, "package.json" | "tsconfig.json"),
            Label::Python => matches!(name, "pyproject.toml" | "pytest.ini"),
            Label::Rust => name == "Cargo.toml",
            _ => false,
        };
        // Its own, and those of the projects around it up to its root.
        let around = |owner: &str| {
            let below = |inner: &str, outer: &str| {
                outer.is_empty()
                    || inner == outer
                    || inner
                        .strip_prefix(outer)
                        .is_some_and(|r| r.starts_with('/'))
            };
            below(&self.directory, owner) && below(owner, &self.root)
        };
        Context {
            name: self.name.clone(),
            language,
            rule: Rule::Project,
            roots: vec![self.root.clone()],
            members: BTreeSet::new(),
            found: true,
            inputs: (files.keys())
                .filter(|path| is_lookup(path) && configures(name_of(path)))
                .filter(|path| around(nearest(files, language, path)))
                .cloned()
                .collect(),
            broken: None,
        }
    }
}
