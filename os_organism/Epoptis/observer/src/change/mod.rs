//! The ChangeSource: which files define a dependency world, the
//! watches on their directories, and what changes of them mean. It yields hints
//! and coverage, never facts.
//!
//! - **What is watched.** For every configured (non-null) root, the directory of
//!   every [`WATCH_TABLE`] row that applies to it, non-recursively (rows based on
//!   the tools root only for production, when its tools root is configured); for
//!   the production root also its parent, for the `current` pointer entry. Nothing else, so churn in the
//!   rest of a root (bytecode, `__pycache__`, test and tool caches) is never
//!   seen, and an event naming a file outside the table is dropped.
//! - **Hint.** An event naming a defining file starts (or extends) a quiet
//!   window for its scope; when the window has passed, the scope's identity
//!   (the bytes of its defining files) is recomputed and only a changed identity
//!   becomes a [`Change::Hint`]. A burst gives one hint per scope.
//! - **Coverage.** A watcher error, an overflow (lost events), the watched
//!   directory removed, moved or replaced (found by its file index), or the
//!   production pointer changing loses coverage of the affected scopes:
//!   [`Change::CoverageLost`], then the directory is rebound. There is no
//!   lossless claim: the gap itself is the change. When every directory of a
//!   scope is bound again (or confirmed absent) the scope's identity is re-read
//!   and [`Change::CoverageRestored`] follows. Unbound directories are retried
//!   every verify interval, so a directory that appears later is found then.
//! - **Database files** ([`ChangeSource::watch_database`], BL-194 B1-D6): the
//!   own instance's store files as its last database result named them. Their
//!   directories are watched, non-recursively; only an event naming a store
//!   file itself counts (never its `-wal` or `-shm`), and only a changed
//!   identity becomes a hint: each file's presence, volume and file index
//!   ([`identity::file_index_identity`]) plus the own root's directory identity
//!   (a generation switch). Create, delete, replace and rename change it; an
//!   ordinary write does not. No content is read, no database is opened.

pub mod identity;
pub mod layout;

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::{Duration, Instant};

use notify::event::{EventKind, RemoveKind};
use notify::{Event, RecommendedWatcher, RecursiveMode, WatchPathConfig, Watcher as _};

use self::identity::{dir_identity, row_dir};
use crate::state::model::SubjectKey;

/// The `world` of the database scope (its subject's `guard`).
pub const DATABASE_WORLD: &str = crate::state::model::DATABASE_GUARD;

/// One configured root of the machine file.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum RootKey {
    Production,
    Lane1,
    Lane2,
}

impl RootKey {
    pub const ALL: [Self; 3] = [Self::Production, Self::Lane1, Self::Lane2];

    /// The configuration key, also the subject's `physical_id`.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Production => "production",
            Self::Lane1 => "lane_1",
            Self::Lane2 => "lane_2",
        }
    }

    pub fn parse(text: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|key| key.as_str() == text)
    }
}

/// What a [`WatchRow`]'s directory is relative to.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Base {
    /// The observed root (`--repo-root`).
    Root,
    /// The production tools root (`production_context.tools_root`); such rows
    /// apply to production only.
    ToolsRoot,
    /// The package directory of the observed root, from its validated layout
    /// ([`layout::package_dir`]: `os_organism`, or `Gepetto` in a v1 release);
    /// such rows do not apply to a root whose layout does not validate.
    Package,
}

/// One directory of a world (or of a root-scoped tool) and the files in it
/// that define it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WatchRow {
    /// The world or tool (the Reporter manifest's row id); the subject's `guard`.
    pub world: &'static str,
    pub base: Base,
    /// Relative to the base, `/`-separated; `""` is the base itself.
    pub dir: &'static str,
    pub files: &'static [&'static str],
}

const UV_PROJECT: &[&str] = &["pyproject.toml", "uv.lock", ".python-version"];
const VENV: &[&str] = &["pyvenv.cfg"];
const CARGO: &[&str] = &["Cargo.toml", "Cargo.lock", "rust-toolchain.toml"];

/// The files that define a dependency world, per world directory. No package
/// knowledge: the Reporter's manifest stays the truth about packages; this is
/// only where its worlds' lock, project file, interpreter pin, venv
/// configuration and release manifest live.
pub const WATCH_TABLE: &[WatchRow] = &[
    WatchRow {
        base: Base::Root,
        world: "uv-world-root",
        dir: "",
        files: &[
            "pyproject.toml",
            "uv.lock",
            ".python-version",
            "release.json",
        ],
    },
    WatchRow {
        base: Base::Root,
        world: "uv-world-root",
        dir: ".venv",
        files: VENV,
    },
    WatchRow {
        base: Base::Package,
        world: "uv-world-device-agents",
        dir: "EC/device_agents",
        files: UV_PROJECT,
    },
    WatchRow {
        base: Base::Package,
        world: "uv-world-device-agents",
        dir: "EC/device_agents/.venv",
        files: VENV,
    },
    WatchRow {
        base: Base::Package,
        world: "uv-world-assessment",
        dir: "E3/assessment",
        files: UV_PROJECT,
    },
    WatchRow {
        base: Base::Package,
        world: "uv-world-assessment",
        dir: "E3/assessment/.venv",
        files: VENV,
    },
    WatchRow {
        base: Base::Package,
        world: "cargo-world-observer",
        dir: "Epoptis/observer",
        files: CARGO,
    },
    WatchRow {
        base: Base::Root,
        world: "cargo-world-seed",
        dir: "tools/rust/seed",
        files: CARGO,
    },
    // Root-scoped tools: a replaced binary is a change.
    WatchRow {
        base: Base::Package,
        world: "caddy",
        dir: "EC/caddy/runtime",
        files: &["caddy.exe"],
    },
    WatchRow {
        base: Base::ToolsRoot,
        world: "tunnel-client",
        dir: "OpenAITunnelclient",
        files: &["tunnel-client.exe"],
    },
];

/// The configured roots, and production's tools root.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct RootSet {
    pub roots: Vec<(RootKey, PathBuf)>,
    pub tools_root: Option<PathBuf>,
}

impl RootSet {
    pub fn new(roots: Vec<(RootKey, PathBuf)>, tools_root: Option<PathBuf>) -> Self {
        Self { roots, tools_root }
    }

    pub fn root(&self, env: RootKey) -> Option<&Path> {
        self.roots
            .iter()
            .find(|(key, _)| *key == env)
            .map(|(_, root)| root.as_path())
    }

    /// The directory a row's `dir` is relative to in `env`, if it applies.
    pub fn base_dir(&self, env: RootKey, base: Base) -> Option<PathBuf> {
        match base {
            Base::Root => self.root(env).map(Path::to_path_buf),
            Base::ToolsRoot if env == RootKey::Production => self.tools_root.clone(),
            Base::ToolsRoot => None,
            Base::Package => {
                let root = self.root(env)?;
                layout::package_dir(root).map(|package| root.join(package))
            }
        }
    }

    /// A row's directory relative to its base's root, `/`-separated: the
    /// package-relative rows carry the root's package (identity input).
    pub fn relative_dir(&self, env: RootKey, row: &WatchRow) -> Option<String> {
        match row.base {
            Base::Package => {
                let package = layout::package_dir(self.root(env)?)?;
                Some(if row.dir.is_empty() {
                    package.into()
                } else {
                    format!("{package}/{}", row.dir)
                })
            }
            _ => Some(row.dir.into()),
        }
    }

    /// The rows that apply to `env`, with their directories.
    pub fn rows(&self, env: RootKey) -> Vec<(usize, &'static WatchRow, PathBuf)> {
        WATCH_TABLE
            .iter()
            .enumerate()
            .filter_map(|(index, row)| {
                self.base_dir(env, row.base)
                    .map(|base| (index, row, row_dir(&base, row.dir)))
            })
            .collect()
    }

    /// The worlds and tools that apply to `env`, in table order, once.
    pub fn worlds(&self, env: RootKey) -> Vec<&'static str> {
        let mut seen = Vec::new();
        for (_, row, _) in self.rows(env) {
            if !seen.contains(&row.world) {
                seen.push(row.world);
            }
        }
        seen
    }
}

/// Every world of the table, in table order, once.
pub fn worlds() -> Vec<&'static str> {
    let mut seen = Vec::new();
    for row in WATCH_TABLE {
        if !seen.contains(&row.world) {
            seen.push(row.world);
        }
    }
    seen
}

/// One world in one root: the unit of hints and coverage, and one subject.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Scope {
    pub env: RootKey,
    pub world: &'static str,
}

impl Scope {
    pub fn subject_key(&self) -> SubjectKey {
        SubjectKey {
            guard: self.world.to_string(),
            physical_id: self.env.as_str().to_string(),
        }
    }

    /// The scope a subject key names, if it is one of the table's.
    pub fn of_key(key: &SubjectKey) -> Option<Self> {
        let env = RootKey::parse(&key.physical_id)?;
        let world = worlds().into_iter().find(|world| *world == key.guard)?;
        Some(Self { env, world })
    }
}

impl std::fmt::Display for Scope {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}@{}", self.world, self.env.as_str())
    }
}

/// What the ChangeSource reports. Never a fact.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Change {
    /// A defining file of the scope changed its bytes (or appeared/vanished).
    Hint { scope: Scope, files: Vec<String> },
    /// Events of the scope may have been lost.
    CoverageLost { scope: Scope, reason: String },
    /// Every directory of the scope is watched again.
    CoverageRestored { scope: Scope },
}

/// Debounce and rebind timing.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Timing {
    /// A scope's events must have been quiet this long before its identity is
    /// compared.
    pub quiet: Duration,
    /// A scope with continuous events is compared at the latest after this.
    pub max_delay: Duration,
    /// Bound directories are re-identified, unbound ones retried, this often.
    pub verify_every: Duration,
}

impl Timing {
    pub const DEFAULT: Self = Self {
        quiet: Duration::from_secs(2),
        max_delay: Duration::from_secs(30),
        verify_every: Duration::from_secs(30),
    };
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DirKind {
    /// A [`WATCH_TABLE`] row.
    Row(usize),
    /// The parent of the production root; `name` is the root's entry in it.
    Pointer,
    /// A directory holding store files of the own database subject.
    Database,
}

#[derive(Debug)]
struct WatchDir {
    env: RootKey,
    kind: DirKind,
    path: PathBuf,
    /// The directory identity while bound.
    bound: Option<(u32, u64)>,
    /// Not watched because it is lost (not merely absent).
    lost: bool,
    /// No longer part of the watch (a replaced database directory set);
    /// kept so the other entries' indexes (the watcher's user data) stay.
    retired: bool,
}

/// The own database subject's store files ([`ChangeSource::watch_database`]).
#[derive(Debug, Clone, PartialEq, Eq)]
struct DatabaseWatch {
    env: RootKey,
    files: Vec<PathBuf>,
}

/// Coverage of one scope, for the start facts and diagnostics.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ScopeCoverage {
    /// Every existing directory of the scope is watched.
    Watched { dirs: usize, absent: usize },
    /// Events may be lost until the rebind succeeds.
    Lost,
}

type EventResult = notify::Result<Event>;

pub struct ChangeSource {
    watcher: RecommendedWatcher,
    events: Receiver<EventResult>,
    #[cfg(test)]
    inject: Sender<EventResult>,
    roots: RootSet,
    pointer_name: Option<String>,
    dirs: Vec<WatchDir>,
    known: BTreeMap<Scope, String>,
    pending: BTreeMap<Scope, (Instant, Instant, BTreeSet<String>)>,
    lost: BTreeSet<Scope>,
    timing: Timing,
    next_verify: Instant,
    verify_now: bool,
    database: Option<DatabaseWatch>,
}

impl ChangeSource {
    /// Watch `roots` (the configured, non-null ones). Directories that do not
    /// exist are retried every verify interval.
    pub fn start(roots: &RootSet, timing: Timing) -> notify::Result<Self> {
        let (sender, events) = channel();
        Self::with_handler(roots, timing, sender.clone(), events, move |result| {
            let _ = sender.send(result);
        })
    }

    fn with_handler(
        roots: &RootSet,
        timing: Timing,
        #[cfg_attr(not(test), allow(unused_variables))] inject: Sender<EventResult>,
        events: Receiver<EventResult>,
        handler: impl Fn(EventResult) + Send + 'static,
    ) -> notify::Result<Self> {
        let watcher = notify::recommended_watcher(handler)?;
        let mut dirs = Vec::new();
        for (env, root) in &roots.roots {
            for (index, _, path) in roots.rows(*env) {
                dirs.push(WatchDir {
                    env: *env,
                    kind: DirKind::Row(index),
                    path,
                    bound: None,
                    lost: false,
                    retired: false,
                });
            }
            if *env == RootKey::Production
                && let Some(parent) = root.parent()
            {
                dirs.push(WatchDir {
                    env: *env,
                    kind: DirKind::Pointer,
                    path: parent.to_path_buf(),
                    bound: None,
                    lost: false,
                    retired: false,
                });
            }
        }
        let pointer_name = roots
            .root(RootKey::Production)
            .and_then(|root| root.file_name())
            .map(|name| name.to_string_lossy().into_owned());
        let now = Instant::now();
        let mut source = Self {
            watcher,
            events,
            #[cfg(test)]
            inject,
            roots: roots.clone(),
            pointer_name,
            dirs,
            known: BTreeMap::new(),
            pending: BTreeMap::new(),
            lost: BTreeSet::new(),
            timing,
            next_verify: now + timing.verify_every,
            verify_now: false,
            database: None,
        };
        for index in 0..source.dirs.len() {
            source.bind(index);
        }
        for scope in source.scopes() {
            let identity = source.identity(scope);
            source.known.insert(scope, identity);
        }
        Ok(source)
    }

    /// Every scope this source covers (the database scope once its files
    /// are known).
    pub fn scopes(&self) -> Vec<Scope> {
        let mut scopes = Vec::new();
        for (env, _) in &self.roots.roots {
            for world in self.roots.worlds(*env) {
                scopes.push(Scope { env: *env, world });
            }
        }
        if let Some(database) = &self.database {
            scopes.push(Scope {
                env: database.env,
                world: DATABASE_WORLD,
            });
        }
        scopes
    }

    /// The store files watched for the own database subject (tests, facts).
    pub fn database_files(&self) -> Vec<PathBuf> {
        self.database
            .as_ref()
            .map(|d| d.files.clone())
            .unwrap_or_default()
    }

    /// Watch the own database subject's store files (`env`: the own
    /// environment), as its last result named them. The same set changes
    /// nothing (no rebind, no re-read). A new set retires the previous
    /// directories, watches the new ones and takes their identity as known
    /// (the result already reflects it): nothing is queued by the switch
    /// itself. An empty set stops the database watch.
    pub fn watch_database(&mut self, env: RootKey, files: Vec<PathBuf>) {
        let mut files = files;
        files.sort();
        files.dedup();
        let next = (!files.is_empty()).then_some(DatabaseWatch { env, files });
        if next == self.database {
            return;
        }
        if let Some(previous) = self.database.take() {
            let scope = Scope {
                env: previous.env,
                world: DATABASE_WORLD,
            };
            self.pending.remove(&scope);
            self.lost.remove(&scope);
            self.known.remove(&scope);
            for index in 0..self.dirs.len() {
                if self.dirs[index].kind == DirKind::Database && !self.dirs[index].retired {
                    if self.dirs[index].bound.take().is_some() {
                        let _ = self.watcher.unwatch(&self.dirs[index].path);
                    }
                    self.dirs[index].lost = false;
                    self.dirs[index].retired = true;
                }
            }
        }
        let Some(watch) = next else {
            return;
        };
        let mut parents: Vec<PathBuf> = watch
            .files
            .iter()
            .filter_map(|file| file.parent().map(Path::to_path_buf))
            .collect();
        parents.sort();
        parents.dedup();
        for path in parents {
            self.dirs.push(WatchDir {
                env: watch.env,
                kind: DirKind::Database,
                path,
                bound: None,
                lost: false,
                retired: false,
            });
            let index = self.dirs.len() - 1;
            self.bind(index);
        }
        let scope = Scope {
            env: watch.env,
            world: DATABASE_WORLD,
        };
        self.database = Some(watch);
        let identity = self.identity(scope);
        self.known.insert(scope, identity);
    }

    pub fn roots(&self) -> &RootSet {
        &self.roots
    }

    /// The current identity of a scope's defining files (the database
    /// scope: [`identity::database_identity`]).
    pub fn identity(&self, scope: Scope) -> String {
        if scope.world == DATABASE_WORLD {
            let files = self
                .database
                .as_ref()
                .filter(|d| d.env == scope.env)
                .map(|d| d.files.as_slice())
                .unwrap_or_default();
            return identity::database_identity(self.roots.root(scope.env), files);
        }
        identity::scope_identity(&self.roots, scope.env, scope.world)
    }

    /// Distinct watched directories: (watched, absent, lost). The production
    /// pointer counts once.
    pub fn directory_counts(&self) -> (usize, usize, usize) {
        let (mut watched, mut absent, mut lost) = (0, 0, 0);
        for dir in self.dirs.iter().filter(|dir| !dir.retired) {
            if dir.bound.is_some() {
                watched += 1;
            } else if dir.lost {
                lost += 1;
            } else {
                absent += 1;
            }
        }
        (watched, absent, lost)
    }

    pub fn coverage(&self, scope: Scope) -> ScopeCoverage {
        if self.lost.contains(&scope) {
            return ScopeCoverage::Lost;
        }
        let rows = self
            .dirs
            .iter()
            .filter(|dir| !dir.retired && self.dir_scopes(dir).contains(&scope));
        let (mut dirs, mut absent) = (0, 0);
        for dir in rows {
            if dir.bound.is_some() {
                dirs += 1;
            } else {
                absent += 1;
            }
        }
        ScopeCoverage::Watched { dirs, absent }
    }

    /// Process what arrived since the last call; return the changes.
    pub fn poll(&mut self, now: Instant) -> Vec<Change> {
        let mut out = Vec::new();
        while let Ok(result) = self.events.try_recv() {
            self.handle(result, now, &mut out);
        }
        if self.verify_now || now >= self.next_verify {
            self.verify(&mut out);
            self.verify_now = false;
            self.next_verify = now + self.timing.verify_every;
        }
        let ready: Vec<Scope> = self
            .pending
            .iter()
            .filter(|(_, (first, last, _))| {
                now >= *last + self.timing.quiet || now >= *first + self.timing.max_delay
            })
            .map(|(scope, _)| *scope)
            .collect();
        for scope in ready {
            let (_, _, files) = self.pending.remove(&scope).expect("listed above");
            let identity = self.identity(scope);
            if self.known.get(&scope) != Some(&identity) {
                self.known.insert(scope, identity);
                out.push(Change::Hint {
                    scope,
                    files: files.into_iter().collect(),
                });
            }
        }
        out
    }

    /// Deliver a watcher result as if the watcher had sent it.
    #[cfg(test)]
    pub fn inject(&self, result: EventResult) {
        self.inject.send(result).expect("source alive");
    }

    fn handle(&mut self, result: EventResult, now: Instant, out: &mut Vec<Change>) {
        let event = match result {
            Ok(event) => event,
            Err(error) => {
                let reason = format!("watcher error: {error}");
                match error.user_data().map(|index| index as usize) {
                    Some(index) if index < self.dirs.len() => self.lose(index, &reason, out),
                    _ => (0..self.dirs.len()).for_each(|index| self.lose(index, &reason, out)),
                }
                return;
            }
        };
        let Some(index) = event.user_data().map(|index| index as usize) else {
            return;
        };
        if index >= self.dirs.len() || self.dirs[index].retired {
            return;
        }
        if event.need_rescan() {
            self.lose(index, "the watch overflowed: events were lost", out);
            return;
        }
        let dir_path = self.dirs[index].path.clone();
        if matches!(event.kind, EventKind::Remove(RemoveKind::Folder))
            && event.paths.contains(&dir_path)
        {
            self.lose(index, "the watched directory was removed", out);
            return;
        }
        for path in &event.paths {
            if path.parent() != Some(dir_path.as_path()) {
                continue;
            }
            let Some(name) = path.file_name().map(|n| n.to_string_lossy().into_owned()) else {
                continue;
            };
            match self.dirs[index].kind {
                DirKind::Pointer => {
                    if self
                        .pointer_name
                        .as_ref()
                        .is_some_and(|pointer| pointer.eq_ignore_ascii_case(&name))
                    {
                        let production: Vec<usize> = (0..self.dirs.len())
                            .filter(|i| {
                                self.dirs[*i].env == RootKey::Production
                                    && matches!(self.dirs[*i].kind, DirKind::Row(_))
                            })
                            .collect();
                        for i in production {
                            self.lose(i, "the production pointer changed", out);
                        }
                        // A release switch is a generation switch of the own
                        // production stores: compare the database scope.
                        if let Some(database) = self
                            .database
                            .as_ref()
                            .filter(|d| d.env == RootKey::Production)
                        {
                            let scope = Scope {
                                env: database.env,
                                world: DATABASE_WORLD,
                            };
                            let entry = self
                                .pending
                                .entry(scope)
                                .or_insert_with(|| (now, now, BTreeSet::new()));
                            entry.1 = now;
                            entry.2.insert(name.clone());
                        }
                    }
                }
                DirKind::Database => {
                    // Only a store file itself, never its -wal or -shm.
                    let store_file = self.database.as_ref().is_some_and(|d| {
                        d.files.iter().any(|file| {
                            file.parent() == Some(dir_path.as_path())
                                && file.file_name().is_some_and(|f| {
                                    f.to_string_lossy().eq_ignore_ascii_case(&name)
                                })
                        })
                    });
                    if let Some(database) = self.database.as_ref().filter(|_| store_file) {
                        let scope = Scope {
                            env: database.env,
                            world: DATABASE_WORLD,
                        };
                        let entry = self
                            .pending
                            .entry(scope)
                            .or_insert_with(|| (now, now, BTreeSet::new()));
                        entry.1 = now;
                        entry.2.insert(name);
                    }
                }
                DirKind::Row(row) => {
                    let defining = WATCH_TABLE[row]
                        .files
                        .iter()
                        .any(|file| file.eq_ignore_ascii_case(&name));
                    if defining {
                        let scope = Scope {
                            env: self.dirs[index].env,
                            world: WATCH_TABLE[row].world,
                        };
                        let entry = self
                            .pending
                            .entry(scope)
                            .or_insert_with(|| (now, now, BTreeSet::new()));
                        entry.1 = now;
                        entry.2.insert(name);
                    } else if self.is_watched_child(index, path) {
                        // A watched directory below this one was created,
                        // removed or renamed: re-identify it now.
                        self.verify_now = true;
                    }
                }
            }
        }
    }

    /// Whether `path` is (or leads to) another watched directory of the same root.
    fn is_watched_child(&self, index: usize, path: &Path) -> bool {
        let env = self.dirs[index].env;
        self.dirs.iter().any(|dir| {
            !dir.retired
                && matches!(dir.kind, DirKind::Row(_))
                && dir.env == env
                && dir.path != self.dirs[index].path
                && dir.path.starts_with(path)
        })
    }

    fn dir_scopes(&self, dir: &WatchDir) -> Vec<Scope> {
        match dir.kind {
            DirKind::Row(row) => vec![Scope {
                env: dir.env,
                world: WATCH_TABLE[row].world,
            }],
            DirKind::Pointer => self
                .roots
                .worlds(dir.env)
                .into_iter()
                .map(|world| Scope {
                    env: dir.env,
                    world,
                })
                .collect(),
            DirKind::Database => vec![Scope {
                env: dir.env,
                world: DATABASE_WORLD,
            }],
        }
    }

    /// Unwatch a directory and report its scopes' coverage as lost (once per gap).
    fn lose(&mut self, index: usize, reason: &str, out: &mut Vec<Change>) {
        if self.dirs[index].bound.take().is_some() {
            let _ = self.watcher.unwatch(&self.dirs[index].path);
        }
        self.dirs[index].lost = true;
        self.verify_now = true;
        let scopes = match self.dirs[index].kind {
            DirKind::Pointer => Vec::new(),
            DirKind::Row(_) | DirKind::Database => self.dir_scopes(&self.dirs[index]),
        };
        for scope in scopes {
            self.pending.remove(&scope);
            if self.lost.insert(scope) {
                out.push(Change::CoverageLost {
                    scope,
                    reason: reason.to_string(),
                });
            }
        }
    }

    /// Watch one directory if it exists; record its identity.
    fn bind(&mut self, index: usize) -> bool {
        let path = self.dirs[index].path.clone();
        let Some(identity) = dir_identity(&path) else {
            return false;
        };
        let config = WatchPathConfig::new(RecursiveMode::NonRecursive).with_user_data(index as u64);
        match self.watcher.watch_with(&path, config) {
            Ok(()) => {
                self.dirs[index].bound = Some(identity);
                self.dirs[index].lost = false;
                true
            }
            Err(_) => false,
        }
    }

    /// Re-identify bound directories (moved, replaced, deleted → lost) and
    /// retry unbound ones; restore scopes whose directories are all settled.
    fn verify(&mut self, out: &mut Vec<Change>) {
        for index in 0..self.dirs.len() {
            if self.dirs[index].retired {
                continue;
            }
            if let Some(bound) = self.dirs[index].bound
                && dir_identity(&self.dirs[index].path) != Some(bound)
            {
                self.lose(
                    index,
                    "the watched directory was moved, replaced or deleted",
                    out,
                );
            }
        }
        let mut appeared = BTreeSet::new();
        for index in 0..self.dirs.len() {
            if self.dirs[index].retired {
                continue;
            }
            let was_lost = self.dirs[index].lost;
            if self.dirs[index].bound.is_none() && self.bind(index) && !was_lost {
                // A directory absent so far now exists: compare its scope.
                for scope in self.dir_scopes(&self.dirs[index]) {
                    appeared.insert(scope);
                }
            }
        }
        for index in 0..self.dirs.len() {
            if self.dirs[index].lost && dir_identity(&self.dirs[index].path).is_none() {
                // Lost and still absent: settled as absent until it appears.
                self.dirs[index].lost = false;
            }
        }
        let settled: Vec<Scope> = self
            .lost
            .iter()
            .copied()
            .filter(|scope| {
                self.dirs
                    .iter()
                    .filter(|dir| !dir.retired && self.dir_scopes(dir).contains(scope))
                    .all(|dir| !dir.lost)
            })
            .collect();
        for scope in settled {
            self.lost.remove(&scope);
            let identity = self.identity(scope);
            self.known.insert(scope, identity);
            out.push(Change::CoverageRestored { scope });
        }
        let now = Instant::now();
        for scope in appeared {
            if self.lost.contains(&scope) {
                continue;
            }
            self.pending
                .entry(scope)
                .or_insert_with(|| (now, now, BTreeSet::new()));
        }
    }
}

/// The configured roots as (key, path) pairs.
pub fn configured_roots(roots: &crate::config::Roots) -> Vec<(RootKey, PathBuf)> {
    roots
        .entries()
        .into_iter()
        .filter_map(|(key, path)| Some((RootKey::parse(key)?, path?.to_path_buf())))
        .collect()
}

/// The scope identity of `key`, if it names a configured scope.
pub fn key_identity(roots: &RootSet, key: &SubjectKey) -> Option<String> {
    let scope = Scope::of_key(key)?;
    roots
        .worlds(scope.env)
        .contains(&scope.world)
        .then(|| identity::scope_identity(roots, scope.env, scope.world))
}

#[cfg(test)]
mod tests;

#[cfg(test)]
impl ChangeSource {
    /// A source whose watcher thread blocks in the handler until `gate` opens,
    /// so the kernel's change buffer for a directory can really overflow.
    pub fn start_gated(
        roots: &RootSet,
        timing: Timing,
        gate: std::sync::Arc<(std::sync::Mutex<bool>, std::sync::Condvar)>,
    ) -> notify::Result<Self> {
        let (sender, events) = channel();
        Self::with_handler(roots, timing, sender.clone(), events, move |result| {
            let (lock, open) = &*gate;
            let mut ready = lock.lock().expect("gate");
            while !*ready {
                ready = open.wait(ready).expect("gate");
            }
            let _ = sender.send(result);
        })
    }
}
