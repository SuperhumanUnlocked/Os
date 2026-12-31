//! The installed Python worlds as evidence: what the environments of an
//! installation hold, so that a name the candidate does not have can be shown
//! to come from there (BL-207 AP-4 D11).
//!
//! Only the Guard reads them, and only as files: nothing is imported, started
//! or reached through a link. A world is the one its context's project owns;
//! another one never stands in for it. A world that cannot be shown to fit
//! the candidate's dependency inputs is [`World::missing`]: nothing is known
//! from it. One whose lookup its files do not decide alone (a hook, a link, a
//! library archive) is [`World::undecided`]: its files are known, and no
//! external origin follows from them.

use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::os::windows::fs::MetadataExt as _;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicUsize, Ordering};

use serde::Serialize;

use super::adapter::{Watch, read};
use super::contexts::{Context, Contexts, isolated};
use super::contract::{Gap, GapCode, Stop, digest_of};
use super::reader::SourceSnapshot;
use crate::collector::launcher::{INTERPRETER, VENV_DIR};
use crate::config::normalize;
use crate::source_reporting::classify::Label;
use crate::source_reporting::contract::Digest;
use crate::source_reporting::evidence::sha256;
use crate::source_reporting::physical;

/// Each world with the directory of its project, as
/// `tools/Invoke-EnvironmentProvision.ps1` lays them out.
const WORLDS: [(&str, &str); 3] = [
    ("Root", ""),
    ("Assessment", "os_organism/E3/assessment"),
    ("Device", "os_organism/EC/device_agents"),
];
/// What a world is made from. The first two must exist.
const INPUTS: [&str; 3] = ["pyproject.toml", "uv.lock", ".python-version"];
const SETTINGS: &str = "pyvenv.cfg";
const SITE: &str = "site-packages";
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
const READERS: usize = 8;

/// `sys.builtin_module_names` of CPython for Windows, by minor version. They
/// have no file, and only the running interpreter could list them.
const BUILTINS: [(&str, &[&str]); 1] = [(
    "3.14",
    &[
        "_abc",
        "_ast",
        "_bisect",
        "_blake2",
        "_codecs",
        "_codecs_cn",
        "_codecs_hk",
        "_codecs_iso2022",
        "_codecs_jp",
        "_codecs_kr",
        "_codecs_tw",
        "_collections",
        "_contextvars",
        "_csv",
        "_datetime",
        "_functools",
        "_heapq",
        "_hmac",
        "_imp",
        "_interpchannels",
        "_interpqueues",
        "_interpreters",
        "_io",
        "_json",
        "_locale",
        "_lsprof",
        "_md5",
        "_multibytecodec",
        "_opcode",
        "_operator",
        "_pickle",
        "_random",
        "_sha1",
        "_sha2",
        "_sha3",
        "_signal",
        "_sre",
        "_stat",
        "_statistics",
        "_string",
        "_struct",
        "_suggestions",
        "_symtable",
        "_sysconfig",
        "_thread",
        "_tokenize",
        "_tracemalloc",
        "_types",
        "_typing",
        "_warnings",
        "_weakref",
        "_winapi",
        "array",
        "atexit",
        "binascii",
        "builtins",
        "cmath",
        "errno",
        "faulthandler",
        "gc",
        "itertools",
        "marshal",
        "math",
        "mmap",
        "msvcrt",
        "nt",
        "sys",
        "time",
        "winreg",
        "xxsubtype",
        "zlib",
    ],
)];

/// One directory modules are looked up in.
#[derive(Debug, Serialize)]
pub(super) struct Root {
    pub name: String,
    /// On this machine; no part of the identity.
    pub place: PathBuf,
    /// Relative path → the digest of the bytes; none where only the name can
    /// matter.
    pub files: BTreeMap<String, Option<Digest>>,
}

/// One environment of the installation.
#[derive(Debug)]
pub(super) struct World {
    pub name: &'static str,
    /// Why nothing is known from it.
    pub missing: Option<String>,
    /// Why its files alone do not decide a lookup.
    pub undecided: Option<String>,
    pub prefix: PathBuf,
    /// The base interpreter's directory.
    pub base: PathBuf,
    pub python: String,
    pub builtins: &'static [&'static str],
    /// In lookup order.
    pub roots: Vec<Root>,
    /// Everything above but the places.
    pub identity: Digest,
}

/// Where a world provides a module.
#[derive(Debug, PartialEq, Eq)]
pub(super) enum Provider<'w> {
    Builtin,
    File { root: &'w str, path: String },
}

/// The world whose environment `context` runs in. A case and a project of its
/// own have none.
pub(super) fn world_of(context: &Context) -> Option<&'static str> {
    if context.language != Label::Python || isolated(context.namespace()).is_some() {
        return None;
    }
    let directory = (context.name.split_once('#')).map_or("", |(_, directory)| directory);
    let known = WORLDS.iter().find(|(_, own)| *own == directory);
    known.map(|(name, _)| *name)
}

/// The worlds one request needs, each read once.
#[derive(Debug, Default)]
pub(super) struct Environments {
    installation: PathBuf,
    /// World → the candidate's dependency inputs.
    wanted: BTreeMap<&'static str, Vec<Option<Vec<u8>>>>,
    worlds: BTreeMap<&'static str, World>,
}

impl Environments {
    /// The worlds of the installation at `root` that `contexts` run in.
    pub fn collect(
        root: &Path,
        snapshot: &SourceSnapshot,
        contexts: &Contexts,
        watch: &Watch,
    ) -> Result<Self, Stop> {
        let needed: BTreeSet<&str> = contexts.all().filter_map(world_of).collect();
        let own = |(name, _): &&(&str, &str)| needed.contains(name);
        let input = |directory: &str, file: &str| match directory {
            "" => file.to_string(),
            _ => format!("{directory}/{file}"),
        };
        let paths: Vec<String> = (WORLDS.iter().filter(own))
            .flat_map(|(_, directory)| INPUTS.map(|file| input(directory, file)))
            .collect();
        let plain = |path: &&str| {
            (snapshot.files.get(*path)).is_some_and(|file| file.mode.starts_with("100"))
        };
        let listed = paths.iter().map(String::as_str).filter(plain);
        let mut bytes = snapshot.read_all(listed, &|| watch.alive())?;
        let wanted = (WORLDS.iter().filter(own))
            .map(|(name, directory)| {
                let of = INPUTS.map(|file| bytes.remove(&input(directory, file)).map(unix));
                (*name, of.into())
            })
            .collect();
        let mut found = Self {
            installation: root.to_path_buf(),
            wanted,
            worlds: BTreeMap::new(),
        };
        found.worlds = found.read(watch)?;
        Ok(found)
    }

    fn read(&self, watch: &Watch) -> Result<BTreeMap<&'static str, World>, Stop> {
        let mut worlds = BTreeMap::new();
        for (name, directory) in WORLDS {
            if let Some(wanted) = self.wanted.get(name) {
                let project = self.installation.join(directory.replace('/', "\\"));
                worlds.insert(name, World::read(name, &project, wanted, watch)?);
            }
        }
        Ok(worlds)
    }

    pub fn of(&self, context: &Context) -> Option<&World> {
        self.worlds.get(world_of(context)?)
    }

    /// Every world is still what it was: no result rests on two states.
    pub fn recheck(&self, watch: &Watch) -> Result<(), Stop> {
        for (name, now) in self.read(watch)? {
            if now.identity != self.worlds[name].identity {
                let why = format!("the installed {name} environment changed");
                return Err(Gap::new(GapCode::CandidateDrift, why).into());
            }
        }
        Ok(())
    }
}

/// A text without its converted line ends.
fn unix(mut bytes: Vec<u8>) -> Vec<u8> {
    let mut last = 0;
    // A lone carriage return stays.
    for at in 0..bytes.len() {
        if bytes[at] != b'\r' || bytes.get(at + 1) != Some(&b'\n') {
            bytes[last] = bytes[at];
            last += 1;
        }
    }
    bytes.truncate(last);
    bytes
}

/// What ends the reading of one world.
enum Broken {
    /// It is not usable, and why.
    World(String),
    Operation(Stop),
}

impl From<String> for Broken {
    fn from(why: String) -> Self {
        Self::World(why)
    }
}

impl World {
    /// The environment of `project`, or why it is none for a candidate with
    /// the dependency inputs `wanted`.
    pub fn read(
        name: &'static str,
        project: &Path,
        wanted: &[Option<Vec<u8>>],
        watch: &Watch,
    ) -> Result<Self, Stop> {
        match Self::found(name, project, wanted, watch) {
            Ok(world) => Ok(world),
            Err(Broken::Operation(stop)) => Err(stop),
            Err(Broken::World(why)) => Ok(Self {
                name,
                identity: digest_of(&(name, &why)),
                missing: Some(why),
                undecided: None,
                prefix: PathBuf::new(),
                base: PathBuf::new(),
                python: String::new(),
                builtins: &[],
                roots: Vec::new(),
            }),
        }
    }

    fn found(
        name: &'static str,
        project: &Path,
        wanted: &[Option<Vec<u8>>],
        watch: &Watch,
    ) -> Result<Self, Broken> {
        for (file, wanted) in INPUTS.iter().zip(wanted) {
            let installed = read(&project.join(file)).map(unix);
            if installed != *wanted {
                return Err(format!("its {file} is not the candidate's").into());
            }
            if installed.is_none() && *file != ".python-version" {
                return Err(format!("it has no {file}").into());
            }
        }
        let prefix = project.join(VENV_DIR);
        if !prefix.is_dir() {
            return Err("it is not installed".to_string().into());
        }
        if physical(&prefix) != format!("{}\\{VENV_DIR}", physical(project)) {
            return Err("it is reached through a link".to_string().into());
        }
        let settings = read(&prefix.join(SETTINGS)).and_then(|text| String::from_utf8(text).ok());
        let settings = settings.ok_or_else(|| format!("its {SETTINGS} is unreadable"))?;
        let setting = |wanted: &str| {
            (settings.lines().filter_map(|line| line.split_once('=')))
                .find(|(key, _)| key.trim().eq_ignore_ascii_case(wanted))
                .map(|(_, value)| value.trim())
        };
        let python = (setting("version_info").or_else(|| setting("version"))).unwrap_or_default();
        let numbers: Vec<&str> = python.split('.').collect();
        let (Some(home), [major, minor, ..]) = (setting("home"), &numbers[..]) else {
            return Err(format!("its {SETTINGS} names no base interpreter and version").into());
        };
        let pin = wanted[2].as_deref().map(String::from_utf8_lossy);
        if let Some(pin) = pin.as_deref().map(str::trim)
            && python != pin
            && !python.starts_with(&format!("{pin}."))
        {
            return Err(format!("it has Python {python}, not {pin}").into());
        }
        // uv can name a base by its minor version, which is a link.
        let base = Path::new(home).canonicalize();
        let base = base.map_err(|_| "its base interpreter is missing".to_string())?;
        let mut interpreter = Vec::new();
        for (part, path) in [
            ("launcher", prefix.join(INTERPRETER)),
            ("python", base.join("python.exe")),
            ("library", base.join(format!("python{major}{minor}.dll"))),
        ] {
            let digest = read(&path).and_then(|bytes| sha256(&bytes));
            interpreter.push(digest.ok_or_else(|| format!("its {part} is unreadable"))?);
        }

        let mut open = Doubts::default();
        let version = format!("{major}.{minor}");
        let builtins = BUILTINS.iter().find(|(known, _)| *known == version);
        if builtins.is_none() {
            open.add(format!(
                "the built-in names of Python {version} are not known"
            ));
        }
        if setting("include-system-site-packages") != Some("false") {
            open.add("it can include the packages of its base interpreter".into());
        }
        for file in [
            format!("python{major}{minor}.zip"),
            format!("python{major}{minor}._pth"),
            "python._pth".into(),
        ] {
            if base.join(&file).symlink_metadata().is_ok() {
                open.add(format!("its base interpreter has {file}"));
            }
        }
        // As the interpreter orders them.
        let tag = format!(".cp{major}{minor}-win_amd64.pyd");
        let mut walked = Vec::new();
        for (name, place, deep) in [
            ("DLLs", base.join("DLLs"), false),
            ("Lib", base.join("Lib"), true),
            ("base", base.clone(), false),
            ("environment", prefix.clone(), false),
            (SITE, prefix.join("Lib").join(SITE), true),
        ] {
            // What lies in it is checked entry by entry; the way to it here.
            let top = if place.starts_with(&prefix) {
                &prefix
            } else {
                &base
            };
            let below = place.strip_prefix(top).expect("built from it");
            if physical(&place) != physical(top)
                && physical(&place) != normalize(&format!("{}\\{}", physical(top), below.display()))
            {
                return Err(format!("{name} is reached through a link").into());
            }
            let mut tree = Tree::default();
            tree.walk(&place, deep, &tag, watch)
                .map_err(|error| match error {
                    Broken::World(why) => Broken::World(format!("{name}: {why}")),
                    stop => stop,
                })?;
            if let Some(link) = tree.links.first() {
                open.add(format!("{name}/{link} is a link"));
            }
            walked.push((name, place, tree));
        }
        let (_, _, site) = walked.last().expect("it is the last one");
        let lock = String::from_utf8_lossy(wanted[1].as_deref().expect("checked"));
        if let Some(foreign) = site.distributions.iter().find(|own| !locked(&lock, own)) {
            return Err(format!("it has {foreign}, which its uv.lock does not").into());
        }
        let mut roots = digests(walked, watch)?;
        added(&mut roots, &mut open)?;
        for root in &roots {
            for hook in ["sitecustomize", "usercustomize"] {
                if entry(root, hook).is_some() {
                    open.add(format!("{}/{hook} runs before every program", root.name));
                }
            }
        }
        let files: Vec<_> = (roots.iter())
            .map(|root| (&root.name, &root.files))
            .collect();
        let undecided = open.first;
        Ok(Self {
            name,
            identity: digest_of(&(
                name,
                python,
                &interpreter,
                wanted_digests(wanted),
                &undecided,
                builtins,
                files,
            )),
            missing: None,
            undecided,
            prefix,
            base,
            python: python.into(),
            builtins: builtins.map_or(&[], |(_, names)| names),
            roots,
        })
    }

    /// What `module` is looked up to here, or why that is not established.
    /// Nothing of the candidate is considered: its roots come first.
    pub fn provider(&self, module: &str) -> Result<Provider<'_>, String> {
        if let Some(why) = self.missing.as_ref().or(self.undecided.as_ref()) {
            return Err(format!("the {} environment: {why}", self.name));
        }
        if self.builtins.contains(&module) {
            return Ok(Provider::Builtin);
        }
        let outermost = module.split('.').next().unwrap_or(module);
        // The first regular module of the name decides, wherever its parts
        // are; a directory without a marker counts only when there is none.
        for root in &self.roots {
            if entry(root, outermost).is_none() {
                continue;
            }
            let path = module.replace('.', "/");
            return match entry(root, &path) {
                Some(file) if regular(root, &path) => {
                    let root = root.name.as_str();
                    Ok(Provider::File { root, path: file })
                }
                Some(_) => Err("a part of its package has no marker".into()),
                None if stub(root, &path) => Err("only a stub, which proves no module".into()),
                None => Err("its package has no such file".into()),
            };
        }
        if self.roots.iter().any(|root| stub(root, outermost)) {
            return Err("only a stub, which proves no module".into());
        }
        Err("no module of the environment has this name".into())
    }

    pub fn holds(&self, root: &str, path: &str) -> bool {
        (self.roots.iter()).any(|known| known.name == root && known.files.contains_key(path))
    }
}

fn wanted_digests(wanted: &[Option<Vec<u8>>]) -> Vec<Option<Digest>> {
    (wanted.iter().map(|bytes| bytes.as_deref().and_then(sha256))).collect()
}

/// The first doubt: one is enough, and which one must not depend on chance.
#[derive(Default)]
struct Doubts {
    first: Option<String>,
}

impl Doubts {
    fn add(&mut self, why: String) {
        self.first.get_or_insert(why);
    }
}

/// The file that makes `path` a module of `root`, in the finder's order.
/// Extension modules are kept under their plain name.
fn entry(root: &Root, path: &str) -> Option<String> {
    let inside = [".pyd", ".py", ".pyw", ".pyc"].map(|suffix| format!("{path}/__init__{suffix}"));
    let plain = [".pyd", ".py", ".pyw", ".pyc"].map(|suffix| format!("{path}{suffix}"));
    (inside.into_iter().chain(plain)).find(|file| root.files.contains_key(file))
}

/// Whether every package around `path` has its marker.
fn regular(root: &Root, path: &str) -> bool {
    let around = path.match_indices('/').map(|(at, _)| &path[..at]);
    around.into_iter().all(|package| {
        entry(root, package).is_some_and(|file| file.starts_with(&format!("{package}/__init__")))
    })
}

fn stub(root: &Root, path: &str) -> bool {
    ["/__init__.pyi", ".pyi"]
        .iter()
        .any(|end| root.files.contains_key(&format!("{path}{end}")))
}

/// Whether `lock` has the distribution of the directory `<name>-<version>.dist-info`.
fn locked(lock: &str, directory: &str) -> bool {
    let plain = |name: &str| {
        let words = name.split(['-', '_', '.']).filter(|word| !word.is_empty());
        words.collect::<Vec<_>>().join("-").to_ascii_lowercase()
    };
    let Some((name, version)) =
        (directory.strip_suffix(".dist-info")).and_then(|own| own.rsplit_once('-'))
    else {
        return false;
    };
    let entry = format!(
        "[[package]]\nname = \"{}\"\nversion = \"{version}\"\n",
        plain(name)
    );
    lock.contains(&entry)
}

/// Add the directories the `.pth` files of the site directory name, in the
/// order `site` reads them. What such a file runs, or a directory outside, is
/// a doubt.
fn added(roots: &mut Vec<Root>, open: &mut Doubts) -> Result<(), Broken> {
    let site = roots.last().expect("it is the last one");
    let files = site.files.iter().filter(|(path, _)| {
        !path.contains('/') && path.ends_with(".pth") && !path.starts_with('.')
    });
    let mut found: Vec<Root> = Vec::new();
    for (file, digest) in files {
        let bytes = read(&site.place.join(file)).filter(|bytes| sha256(bytes) == *digest);
        let bytes = bytes.ok_or_else(|| format!("{file} is unreadable"))?;
        let Ok(text) = String::from_utf8(bytes) else {
            open.add(format!("{file} is no text"));
            continue;
        };
        for line in text.trim_start_matches('\u{feff}').lines() {
            if line.trim().is_empty() || line.starts_with('#') {
                continue;
            }
            if line.starts_with("import ") || line.starts_with("import\t") {
                open.add(format!("{file} runs code"));
                continue;
            }
            let path = line.trim_end().replace('\\', "/");
            let path = path.trim_end_matches('/');
            let plain = |part: &str| !matches!(part, "" | "." | "..") && !part.contains(':');
            if !path.split('/').all(plain) {
                open.add(format!("{file} names a directory outside"));
                continue;
            }
            let below = format!("{path}/");
            let inner: BTreeMap<String, Option<Digest>> = (site.files.iter())
                .filter_map(|(file, digest)| {
                    Some((file.strip_prefix(&below)?.into(), digest.clone()))
                })
                .collect();
            let place = site.place.join(path.replace('/', "\\"));
            let name = format!("{SITE}/{path}");
            if inner.is_empty() {
                // Nothing to find there, unless its spelling hides it.
                if place.exists() {
                    open.add(format!("{file} names a directory without a listed file"));
                }
            } else if found.iter().all(|known| known.name != name) {
                found.push(Root {
                    name,
                    place,
                    files: inner,
                });
            }
        }
    }
    roots.extend(found);
    Ok(())
}

/// The files below one directory that can decide a lookup or a type.
#[derive(Default)]
struct Tree {
    /// Relative path as looked up → where it is, and whether its bytes count.
    files: BTreeMap<String, (PathBuf, bool)>,
    links: Vec<String>,
    /// Its `*.dist-info` directories.
    distributions: Vec<String>,
}

impl Tree {
    /// Everything below `top`, or, not `deep`, its own modules and packages
    /// alone. `tag` ends the extension modules of this interpreter.
    fn walk(&mut self, top: &Path, deep: bool, tag: &str, watch: &Watch) -> Result<(), Broken> {
        let mut pending = vec![(top.to_path_buf(), String::new(), true)];
        while let Some((directory, base, outer)) = pending.pop() {
            watch.alive().map_err(Broken::Operation)?;
            let failed = |_: io::Error| format!("{base} is unreadable");
            for found in std::fs::read_dir(&directory).map_err(failed)? {
                let found = found.map_err(failed)?;
                let Ok(name) = found.file_name().into_string() else {
                    return Err(format!("{base} has a name that is no text").into());
                };
                // Of the directory entry itself: a link is seen, not followed.
                let about = found.metadata().map_err(failed)?;
                let path = format!("{base}{name}");
                if name == "__pycache__" {
                    continue;
                }
                let link = about.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0;
                if about.is_dir() || link {
                    // What a base interpreter has installed is no part of a world.
                    if !(deep || outer) || (outer && name == SITE) {
                        continue;
                    }
                    if link {
                        self.links.push(path);
                        continue;
                    }
                    pending.push((found.path(), format!("{path}/"), false));
                    if outer && name.ends_with(".dist-info") {
                        self.distributions.push(name);
                    }
                    continue;
                }
                let Some(counts) = matters(&name) else {
                    continue;
                };
                if !(deep || outer || name.starts_with("__init__.")) {
                    continue;
                }
                let path = match path.strip_suffix(tag) {
                    Some(module) => format!("{module}.pyd"),
                    None => path,
                };
                self.files.insert(path, (found.path(), counts));
            }
        }
        self.links.sort_unstable();
        self.distributions.sort_unstable();
        Ok(())
    }
}

/// Whether a file of this name can decide anything, and if so whether its
/// bytes do.
fn matters(name: &str) -> Option<bool> {
    if name == "py.typed" {
        return Some(true);
    }
    match name.rsplit_once('.')?.1 {
        "py" | "pyi" | "pyw" | "pth" => Some(true),
        "pyc" | "pyd" => Some(false),
        _ => None,
    }
}

/// The trees with the digest of every file whose bytes count.
fn digests(trees: Vec<(&str, PathBuf, Tree)>, watch: &Watch) -> Result<Vec<Root>, Broken> {
    let wanted: Vec<&PathBuf> = (trees.iter())
        .flat_map(|(_, _, tree)| tree.files.values())
        .filter_map(|(path, counts)| counts.then_some(path))
        .collect();
    let next = AtomicUsize::new(0);
    let known: Mutex<Vec<Option<Digest>>> = Mutex::new(vec![None; wanted.len()]);
    let stopped: Mutex<Option<Broken>> = Mutex::new(None);
    let work = || {
        let mut own = Vec::new();
        while let Some((at, path)) = {
            let at = next.fetch_add(1, Ordering::Relaxed);
            wanted.get(at).map(|path| (at, path))
        } {
            let failure = match (watch.alive(), read(path).and_then(|bytes| sha256(&bytes))) {
                (Err(stop), _) => Broken::Operation(stop),
                (Ok(()), None) => {
                    let name = path.file_name().unwrap_or_default().to_string_lossy();
                    Broken::World(format!("{name} is unreadable"))
                }
                (Ok(()), digest) => {
                    own.push((at, digest));
                    continue;
                }
            };
            next.store(wanted.len(), Ordering::Relaxed);
            stopped
                .lock()
                .expect("no reader panics")
                .get_or_insert(failure);
        }
        let mut known = known.lock().expect("no reader panics");
        for (at, digest) in own {
            known[at] = digest;
        }
    };
    let readers = std::thread::available_parallelism().map_or(1, |count| count.get().min(READERS));
    std::thread::scope(|scope| {
        for _ in 0..readers {
            scope.spawn(work);
        }
    });
    if let Some(broken) = stopped.into_inner().expect("no reader panics") {
        return Err(broken);
    }
    let mut known = known.into_inner().expect("no reader panics").into_iter();
    let mut roots = Vec::new();
    for (name, place, tree) in &trees {
        let mut files = BTreeMap::new();
        for (path, (_, counts)) in &tree.files {
            let digest = if *counts {
                known.next().flatten()
            } else {
                None
            };
            files.insert(path.clone(), digest);
        }
        roots.push(Root {
            name: name.to_string(),
            place: place.clone(),
            files,
        });
    }
    Ok(roots)
}
