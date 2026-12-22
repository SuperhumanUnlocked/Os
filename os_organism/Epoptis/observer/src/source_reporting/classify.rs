//! Rules v1: one tree entry → one row. Pure; one table for both repositories.
//!
//! In this order: what is no regular file is unknown; an empty file other than
//! `__init__.py` is an excluded placeholder; an exact name; a suffix (of a
//! `*.template` the inner one, once); for a name without a suffix the shebang.
//! Whatever nothing matches stays visible as unknown. A change of any rule
//! needs a new `RULES_VERSION`.

use super::contract::{Oid, Row, wire_enum};
use super::git::Entry;

wire_enum! {
    Class {
        Excluded = "excluded",
        Format = "format",
        Language = "language",
        Unknown = "unknown",
    }
}

wire_enum! {
    Label {
        Batch = "Batch",
        JavaScript = "JavaScript",
        PowerShell = "PowerShell",
        Python = "Python",
        Rust = "Rust",
        Shell = "Shell",
        Sql = "SQL",
        Caddyfile = "Caddyfile",
        Css = "CSS",
        GitAttributes = "Git attributes",
        Html = "HTML",
        IgnoreRules = "Ignore rules",
        Ini = "INI",
        Json = "JSON",
        JsonLines = "JSON Lines",
        Markdown = "Markdown",
        PlainText = "PlainText",
        Toml = "TOML",
        VersionPin = "Version pin",
        Yaml = "YAML",
    }
}

wire_enum! {
    Domain {
        Mk = "MK",
        M2 = "M2",
        Ec = "EC",
        Epoptis = "Epoptis",
        E3 = "E3",
        Cordis = "CORDIS",
        Kalliope = "Kalliope",
        Shared = "Shared",
        Unassigned = "Unassigned",
        DevInfra = "DevInfra",
    }
}

impl Label {
    fn class(self) -> Class {
        match self {
            Self::Batch
            | Self::JavaScript
            | Self::PowerShell
            | Self::Python
            | Self::Rust
            | Self::Shell
            | Self::Sql => Class::Language,
            _ => Class::Format,
        }
    }
}

const PACKAGE_MARKER: &str = "__init__.py";
const TEMPLATE: &str = ".template";
/// How much of a file its shebang is looked for in.
pub(super) const HEADER_BYTES: usize = 128;

const NAMES: [(&str, Label); 10] = [
    (".gitattributes", Label::GitAttributes),
    (".gitignore", Label::IgnoreRules),
    (".ignore", Label::IgnoreRules),
    (".python-version", Label::VersionPin),
    ("Caddyfile", Label::Caddyfile),
    ("Cargo.lock", Label::Toml),
    ("LICENSE", Label::PlainText),
    ("NOTICE", Label::PlainText),
    ("caddy.lock", Label::Json),
    ("uv.lock", Label::Toml),
];

/// Compared in lower case.
const SUFFIXES: [(&str, Label); 21] = [
    (".bat", Label::Batch),
    (".cjs", Label::JavaScript),
    (".cmd", Label::Batch),
    (".css", Label::Css),
    (".html", Label::Html),
    (".ignore", Label::IgnoreRules),
    (".ini", Label::Ini),
    (".js", Label::JavaScript),
    (".json", Label::Json),
    (".jsonl", Label::JsonLines),
    (".md", Label::Markdown),
    (".mjs", Label::JavaScript),
    (".ps1", Label::PowerShell),
    (".py", Label::Python),
    (".rs", Label::Rust),
    (".sh", Label::Shell),
    (".sql", Label::Sql),
    (".toml", Label::Toml),
    (".txt", Label::PlainText),
    (".yaml", Label::Yaml),
    (".yml", Label::Yaml),
];

const BINARY_SUFFIXES: [&str; 22] = [
    ".bin",
    ".bmp",
    ".db",
    ".dll",
    ".exe",
    ".gguf",
    ".gif",
    ".gz",
    ".ico",
    ".jpeg",
    ".jpg",
    ".otf",
    ".pdf",
    ".png",
    ".safetensors",
    ".sqlite",
    ".ttf",
    ".webp",
    ".whl",
    ".woff",
    ".woff2",
    ".zip",
];

/// The interpreters of a shebang; a version may follow the name.
const INTERPRETERS: [(&str, Label); 7] = [
    ("python", Label::Python),
    ("bash", Label::Shell),
    ("dash", Label::Shell),
    ("sh", Label::Shell),
    ("zsh", Label::Shell),
    ("node", Label::JavaScript),
    ("pwsh", Label::PowerShell),
];

/// What decides a path's domain.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum Layout {
    /// A Product tree with its code in this package directory.
    Product(&'static str),
    /// The DevInfra repository: one domain.
    DevInfra,
}

/// The Product layout of a complete tree: exactly one of the two package
/// markers, as a regular file.
pub(super) fn layout(entries: &[Entry]) -> Option<Layout> {
    let has = |package: &str| {
        let marker = format!("{package}/{PACKAGE_MARKER}");
        entries.iter().any(|e| e.is_file() && e.path == marker)
    };
    match (has("Gepetto"), has("os_organism")) {
        (true, false) => Some(Layout::Product("Gepetto")),
        (false, true) => Some(Layout::Product("os_organism")),
        _ => None,
    }
}

/// The directories below the package that own a domain. The names are those of
/// `ROOTS` in `tools/check_import_boundaries.py`.
const DOMAINS: [(&str, Domain); 9] = [
    ("MK", Domain::Mk),
    ("M2", Domain::M2),
    ("EC", Domain::Ec),
    ("Epoptis", Domain::Epoptis),
    ("E3", Domain::E3),
    ("CORDIS", Domain::Cordis),
    ("Kalliope", Domain::Kalliope),
    ("persistence", Domain::Shared),
    ("config", Domain::Shared),
];

fn domain(path: &str, layout: Option<Layout>) -> (Domain, String) {
    let unassigned = |why: &str| (Domain::Unassigned, why.to_string());
    let package = match layout {
        Some(Layout::Product(package)) => package,
        Some(Layout::DevInfra) => return (Domain::DevInfra, "repository".into()),
        None => return unassigned("no-layout"),
    };
    let Some(inner) = path
        .strip_prefix(package)
        .and_then(|rest| rest.strip_prefix('/'))
    else {
        return unassigned("outside-package");
    };
    let Some((directory, _)) = inner.split_once('/') else {
        return unassigned("package-root");
    };
    match DOMAINS.iter().find(|(name, _)| *name == directory) {
        Some((name, domain)) => (*domain, format!("{package}/{name}")),
        None => unassigned("unmapped-directory"),
    }
}

/// The last component's suffix with its dot; none for `name` and `.name`.
fn suffix(name: &str) -> Option<&str> {
    name.rfind('.').filter(|at| *at > 0).map(|at| &name[at..])
}

/// What the name alone says: a verdict, or `None` when only the content can.
fn by_name(entry: &Entry) -> Option<(Class, Option<Label>, String)> {
    let name = entry.path.rsplit('/').next().unwrap_or(&entry.path);
    let unknown = |why: &str| Some((Class::Unknown, None, why.to_string()));
    if !entry.is_file() {
        return unknown(if entry.is_link() {
            "symlink"
        } else {
            "no-regular-file"
        });
    }
    if entry.size == 0 && name != PACKAGE_MARKER {
        return Some((Class::Excluded, None, "empty-placeholder".into()));
    }
    if let Some((rule, label)) = NAMES.iter().find(|(known, _)| *known == name) {
        return Some((label.class(), Some(*label), (*rule).into()));
    }
    let (stem, template) = match name.strip_suffix(TEMPLATE) {
        Some(stem) if !stem.is_empty() => (stem, TEMPLATE),
        _ => (name, ""),
    };
    let Some(found) = suffix(stem) else {
        return if template.is_empty() {
            None
        } else {
            unknown("no-rule")
        };
    };
    let found = found.to_lowercase();
    if let Some((rule, label)) = SUFFIXES.iter().find(|(known, _)| *known == found) {
        return Some((label.class(), Some(*label), format!("{rule}{template}")));
    }
    if BINARY_SUFFIXES.contains(&found.as_str()) {
        return Some((Class::Excluded, None, "binary-asset".into()));
    }
    unknown("no-rule")
}

/// Whether the first bytes of `entry` are needed to classify it.
pub(super) fn needs_header(entry: &Entry) -> bool {
    by_name(entry).is_none()
}

/// The interpreter a header names. A name the header's end may have cut off
/// is none.
fn shebang(header: &[u8]) -> Option<(&'static str, Label)> {
    let rest = header.strip_prefix(b"#!")?;
    let end = rest.iter().position(|byte| *byte == b'\n');
    let line = &rest[..end.unwrap_or(rest.len())];
    let whole = end.is_some() || header.len() < HEADER_BYTES;
    let text = String::from_utf8_lossy(line);
    let program = |token: &str| {
        let name = token.rsplit(['/', '\\']).next().unwrap_or(token);
        name.strip_suffix(".exe").unwrap_or(name).to_string()
    };
    let mut tokens = text.split_ascii_whitespace();
    let mut token = tokens.next()?;
    if program(token) == "env" {
        // `env [-S] [NAME=value ...] interpreter`
        token = tokens.find(|t| !t.starts_with('-') && !t.contains('='))?;
    }
    if !whole && text.ends_with(token) {
        return None;
    }
    let name = program(token);
    INTERPRETERS.into_iter().find(|(known, _)| {
        name.strip_prefix(known)
            .is_some_and(|version| version.bytes().all(|b| b.is_ascii_digit() || b == b'.'))
    })
}

/// The row of `entry` in a tree of `layout`.
pub(super) fn classify(entry: &Entry, layout: Option<Layout>) -> Row {
    let (class, label, evidence) =
        by_name(entry).unwrap_or_else(|| match entry.header.as_deref().and_then(shebang) {
            Some((name, label)) => (label.class(), Some(label), format!("shebang:{name}")),
            None => (Class::Unknown, None, "no-rule".into()),
        });
    let (domain, domain_evidence) = domain(&entry.path, layout);
    let blob: Option<Oid> = entry.blob.then(|| entry.oid.clone());
    Row {
        blob,
        class,
        domain,
        domain_evidence,
        evidence,
        label,
        mode: entry.mode.clone(),
        path: entry.path.clone(),
    }
}
