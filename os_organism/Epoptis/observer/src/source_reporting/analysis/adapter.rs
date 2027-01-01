//! External language adapters: which one this installation approved, and one
//! contained run of it (BL-207 AP-3 §7).
//!
//! Three inputs stay apart. The package's `adapter.json` declares what it can
//! do; the receipt beside it, written by `Invoke-Observer.ps1`, binds these
//! files and the program that runs them, its host, to this installation; the
//! job file limits one run to the bytes the Guard bound. An adapter is taken from the
//! installation's own adapters directory only: one in the analyzed sources has
//! no authority, and nothing here installs, builds or repairs one.
//!
//! A run gets its job in a private scratch directory that is gone when it
//! ended, however it ended, and answers with one JSON document on stdout.

use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::os::windows::fs::MetadataExt as _;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_REPARSE_POINT;

use super::contexts::{Context, Rule};
use super::contract::{
    AdapterRun, Content, DEFAULT_PROFILE, Depth, Facts, Gap, GapCode, Node, Relation, Stop, Tool,
    digest_of,
};
use super::environment::{Root, World};
use super::origin::{self, Origin, Origins, Reference};
use super::store::node_key;
use super::{Adapter, Batch, Observation, reported};
use crate::collector::launcher;
use crate::config::normalize;
use crate::source_reporting::classify::Label;
use crate::source_reporting::contract::{Digest, Object, Oid};
use crate::source_reporting::evidence::{contained, sha256};
use crate::source_reporting::physical;
use crate::source_reporting::process::{self, Bounds, Broken};
use crate::state::lock::InstanceLock;

/// The one package approved for a language, and what it runs on.
struct Approved {
    language: Label,
    id: &'static str,
    host: HostKind,
    host_id: &'static str,
}

const APPROVED: [Approved; 2] = [
    Approved {
        language: Label::Python,
        id: "python",
        host: HostKind::RootInterpreter,
        host_id: "python",
    },
    Approved {
        language: Label::PowerShell,
        id: "powershell",
        host: HostKind::Pinned,
        host_id: "powershell",
    },
];
const PROTOCOL_VERSION: u32 = 4;
/// Of `adapter.json` and of its receipt.
const SCHEMA_VERSION: u32 = 3;
const PACKAGE_FILE: &str = "adapter.json";
const RECEIPT_FILE: &str = "adapter.receipt.json";
/// Where in the interpreter's environment its home is written: machine-local
/// text, so no part of the tool's identity.
const ENVIRONMENT_FILE: &str = "pyvenv.cfg";
/// The largest file of a package, its host or its receipt.
const MAX_FILE: u64 = 64 << 20;
/// A pinned host's own copy inside the package's directory, and its program.
const HOST_DIR: &str = "host";
const PINNED_PROGRAM: &str = "pwsh.exe";
const FOREIGN_HOST: &str = "its host is not the package's own copy";
/// Where Windows keeps packaged programs and the aliases that start them. A
/// Job neither starts nor contains one.
const PACKAGED_DIR: &str = "WindowsApps";
/// Without these a start of the pinned host writes its startup profile and
/// its module cache into the user's profile, opens a diagnostic pipe and can
/// ask for updates.
const PINNED_ENVIRONMENT: [(&str, &str); 6] = [
    ("DOTNET_EnableDiagnostics", "0"),
    ("DOTNET_MultiCoreJitNoProfileGather", "1"),
    ("POWERSHELL_DIAGNOSTICS_OPTOUT", "1"),
    ("POWERSHELL_TELEMETRY_OPTOUT", "1"),
    ("POWERSHELL_UPDATECHECK", "Off"),
    ("PSModuleAnalysisCachePath", "NUL"),
];

/// What a run may take.
#[derive(Debug, Clone, Copy)]
pub(super) struct Limits {
    /// One adapter run. The imports of a whole lane take about 4 s; all
    /// relations, with the types of its three worlds, about 65 s.
    pub adapter: Duration,
    /// The whole operation.
    pub guard: Duration,
}

impl Limits {
    pub const RULED: Self = Self {
        adapter: Duration::from_secs(300),
        guard: Duration::from_secs(900),
    };
    /// As much as the store can hold.
    const STDOUT: u64 = 256 << 20;
    const STDERR: u64 = 1 << 20;
}

/// The end of one operation: the caller's cancellation or its deadline.
pub(super) struct Watch {
    pub cancelled: &'static AtomicBool,
    pub end: Instant,
    pub limits: Limits,
}

impl Watch {
    pub fn alive(&self) -> Result<(), Stop> {
        if self.cancelled.load(Ordering::SeqCst) {
            Err(Gap::new(GapCode::Cancelled, "cancelled by the caller").into())
        } else if Instant::now() >= self.end {
            let limit = self.limits.guard.as_secs();
            Err(Gap::new(GapCode::Limit, format!("not done within {limit} s")).into())
        } else {
            Ok(())
        }
    }
}

/// Where an installation keeps its adapters, and what they must be bound to.
pub(super) struct Home<'a> {
    pub adapters: PathBuf,
    pub scratch: PathBuf,
    /// The installation's root: its `.venv` is the interpreter.
    pub root: &'a Path,
    /// The commit of a sealed release; none for a lane.
    pub release: Option<&'a Oid>,
}

/// `adapter.json`.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Package {
    #[serde(rename = "schema_version")]
    _schema_version: u32,
    id: String,
    version: String,
    languages: Vec<Label>,
    analysis_levels: Vec<Depth>,
    relations: Vec<Relation>,
    executable: String,
    #[serde(rename = "protocol_version")]
    _protocol_version: u32,
    host: Object<Host>,
    /// Of the root environment, so only for an adapter that runs in it.
    tool: Option<Object<Analyzer>>,
}

/// What kind of program runs an adapter's executable.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum HostKind {
    /// The interpreter of the installation's root environment.
    RootInterpreter,
    /// A distribution the product pins, as the package's own copy.
    Pinned,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Host {
    kind: HostKind,
    id: String,
}

/// The program of the installation's root environment an adapter works with.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Analyzer {
    id: String,
    /// Below the environment, with `/`.
    path: String,
    settings: BTreeMap<String, String>,
}

/// `adapter.receipt.json`.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Receipt {
    #[serde(rename = "schema_version")]
    _schema_version: u32,
    id: String,
    version: String,
    #[serde(rename = "protocol_version")]
    _protocol_version: u32,
    installation: Object<Installed>,
    /// Every file of the package, relative to it.
    files: Vec<Object<Sealed>>,
    host: Object<Hosted>,
    tool: Option<Object<Bundled>>,
    #[serde(rename = "source")]
    _source: Object<StagedFrom>,
    #[serde(rename = "staged_at")]
    _staged_at: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Installed {
    root: String,
    /// Of a release.
    commit: Option<Oid>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Sealed {
    path: String,
    sha256: Digest,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Hosted {
    kind: HostKind,
    id: String,
    version: String,
    /// The folder of a pinned host; none for the root interpreter.
    root: Option<String>,
    /// Of the root interpreter: the environment's launcher and settings, and
    /// the base interpreter. Of a pinned host: every file, relative to `root`.
    files: Vec<Object<Sealed>>,
}

/// The analyzer as it was found when the package was staged.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Bundled {
    path: String,
    sha256: Digest,
    version: String,
    settings: BTreeMap<String, String>,
}

/// What the package was staged from; for people, no part of the check.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StagedFrom {
    #[serde(rename = "commit")]
    _commit: Oid,
    #[serde(rename = "dirty")]
    _dirty: bool,
}

/// The approved adapters of one installation.
#[derive(Default)]
pub(super) struct Bound {
    pub adapters: Vec<External>,
    /// Why a language that has a package has no usable one.
    pub refused: BTreeMap<Label, String>,
}

/// One adapter whose files and receipt agreed.
pub(super) struct External {
    package: Package,
    language: Label,
    dir: PathBuf,
    root: PathBuf,
    release: Option<Oid>,
    scratch: PathBuf,
    verified: Verified,
}

/// What a receipt that holds says. Of host and tool it is only their
/// identity: what their files hold is [`External::intact`].
struct Verified {
    /// Of the receipt file.
    receipt: Digest,
    /// What decides its answers, without a path of this machine.
    identity: Digest,
    /// The program that runs the adapter.
    program: PathBuf,
    host: Hosted,
    tool: Option<Analyzing>,
}

/// The bound analyzer: its file, digest and version.
struct Analyzing {
    path: PathBuf,
    sha256: Digest,
    version: String,
}

/// The one approved adapter per capability at `home`.
pub(super) fn resolve(home: &Home) -> Bound {
    let mut bound = Bound::default();
    for approved in &APPROVED {
        let dir = home.adapters.join(approved.id);
        if dir.symlink_metadata().is_err() {
            continue;
        }
        match bind(home, dir, approved) {
            Ok(adapter) => bound.adapters.push(adapter),
            Err(why) => {
                bound.refused.insert(approved.language, why);
            }
        }
    }
    bound
}

fn bind(home: &Home, dir: PathBuf, approved: &Approved) -> Result<External, String> {
    let Approved { language, id, .. } = *approved;
    // A second package that claims the language leaves open which one is meant.
    let others = std::fs::read_dir(&home.adapters).map_err(|_| "its directory is unreadable")?;
    for other in others.flatten() {
        // Of whatever protocol it is.
        #[derive(Deserialize)]
        struct Claims {
            languages: Vec<Label>,
        }
        let claims = read(&other.path().join(PACKAGE_FILE))
            .and_then(|bytes| serde_json::from_slice::<Claims>(&bytes).ok());
        if other.file_name() != id
            && claims.is_some_and(|package| package.languages.contains(&language))
        {
            return Err("ambiguous: another package claims the language".into());
        }
    }
    if physical(&dir) != format!("{}\\{id}", physical(&home.adapters)) {
        return Err("it is reached through a link".into());
    }
    let (package, verified) = verified(&dir, home.root, home.release)?;
    if package.id != id || package.languages != [language] {
        return Err("adapter.json names another id or language".into());
    }
    let Object(host) = &package.host;
    if (host.kind, &host.id[..]) != (approved.host, approved.host_id) {
        return Err("adapter.json names another host than the approved one".into());
    }
    Ok(External {
        package,
        language,
        dir,
        root: home.root.to_path_buf(),
        release: home.release.cloned(),
        scratch: home.scratch.clone(),
        verified,
    })
}

/// The bytes of a file of bounded size.
pub(super) fn read(path: &Path) -> Option<Vec<u8>> {
    use io::Read as _;
    let mut bytes = Vec::new();
    let file = std::fs::File::open(path).ok()?;
    file.take(MAX_FILE + 1).read_to_end(&mut bytes).ok()?;
    (bytes.len() as u64 <= MAX_FILE).then_some(bytes)
}

/// The package at `dir`, once its receipt was written for the installation at
/// `root` and every file of the package still has its digest. No file of its
/// host or tool is read: facts on file need their identity, not them.
fn verified(dir: &Path, root: &Path, release: Option<&Oid>) -> Result<(Package, Verified), String> {
    let (Some(package), Some(receipt)) =
        (read(&dir.join(PACKAGE_FILE)), read(&dir.join(RECEIPT_FILE)))
    else {
        return Err("adapter.json or its receipt is missing".into());
    };
    let bound = sha256(&receipt).ok_or("its receipt cannot be hashed")?;
    // Another version has other fields: ask for the numbers alone, first.
    #[derive(Deserialize)]
    struct Spoken {
        schema_version: u32,
        protocol_version: u32,
    }
    for document in [&package, &receipt] {
        let Ok(spoken) = serde_json::from_slice::<Spoken>(document) else {
            continue;
        };
        for (what, known, found) in [
            ("schema", SCHEMA_VERSION, spoken.schema_version),
            ("protocol", PROTOCOL_VERSION, spoken.protocol_version),
        ] {
            if found != known {
                return Err(format!(
                    "its {what} is not {known} but {found}: stage it again"
                ));
            }
        }
    }
    let Object(package) = serde_json::from_slice::<Object<Package>>(&package)
        .map_err(|error| format!("adapter.json: {error}"))?;
    let Object(receipt) = serde_json::from_slice::<Object<Receipt>>(&receipt)
        .map_err(|error| format!("its receipt: {error}"))?;
    let (Object(host), Object(hosted)) = (&package.host, receipt.host);
    let declared = package.tool.as_ref().map(|Object(tool)| tool);
    let bundled = receipt.tool.map(|Object(tool)| tool);
    if (&receipt.id, &receipt.version) != (&package.id, &package.version)
        || package.analysis_levels.is_empty()
        || (hosted.kind, &hosted.id) != (host.kind, &host.id)
        || (bundled.as_ref()).map(|tool| (&tool.path, &tool.settings))
            != declared.map(|tool| (&tool.path, &tool.settings))
        || (declared.is_some() && host.kind != HostKind::RootInterpreter)
    {
        return Err("adapter.json and its receipt do not fit".into());
    }
    let Object(installed) = receipt.installation;
    if physical(Path::new(&installed.root)) != physical(root)
        || installed.commit.as_ref() != release
    {
        return Err("its receipt is of another installation".into());
    }

    let mut parts = vec![format!("{} {}", hosted.id, hosted.version)];
    let mut named = Vec::new();
    for Object(file) in &receipt.files {
        if !contained(&file.path) {
            return Err("its receipt names a file outside the package".into());
        }
        parts.push(unchanged(
            &dir.join(file.path.replace('/', "\\")),
            &file.sha256,
        )?);
        named.push(file.path.as_str());
    }
    if !named.contains(&PACKAGE_FILE) || !named.contains(&package.executable.as_str()) {
        return Err("its receipt does not name its executable".into());
    }
    let program = match hosted.kind {
        HostKind::RootInterpreter => root_interpreter(root, &hosted, &mut parts)?,
        HostKind::Pinned => pinned(dir, &hosted, &mut parts)?,
    };
    let tool = match declared.zip(bundled) {
        Some((declared, bundled)) => {
            if !contained(&declared.path) {
                return Err(outside(&declared.id));
            }
            let environment = root.join(launcher::VENV_DIR);
            let path = environment.join(declared.path.replace('/', "\\"));
            parts.push(part(&path, &bundled.sha256));
            parts.push(format!("{} {}", declared.id, bundled.version));
            Some(Analyzing {
                path,
                sha256: bundled.sha256,
                version: bundled.version,
            })
        }
        None => None,
    };
    parts.sort_unstable();
    let verified = Verified {
        receipt: bound,
        identity: digest_of(&parts),
        program,
        host: hosted,
        tool,
    };
    Ok((package, verified))
}

fn outside(tool: &str) -> String {
    format!("its {tool} lies outside the environment")
}

/// What an identity has of the file at `path`: its name and digest.
fn part(path: &Path, known: &Digest) -> String {
    let name = path.file_name().unwrap_or_default().to_string_lossy();
    format!("{name} {}", known.as_str())
}

/// The [`part`] of the file at `path`, which is still the `known` one.
fn unchanged(path: &Path, known: &Digest) -> Result<String, String> {
    if read(path).and_then(|bytes| sha256(&bytes)).as_ref() != Some(known) {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        return Err(format!("{name} is not the file of its receipt"));
    }
    Ok(part(path, known))
}

/// The launcher of the environment at `root`, once the receipt names it.
fn root_interpreter(
    root: &Path,
    hosted: &Hosted,
    parts: &mut Vec<String>,
) -> Result<PathBuf, String> {
    let mut runs = Vec::new();
    for Object(file) in &hosted.files {
        let path = Path::new(&file.path);
        if path.file_name() != Some(ENVIRONMENT_FILE.as_ref()) {
            parts.push(part(path, &file.sha256));
        }
        runs.push(physical(path));
    }
    let launcher = launcher::interpreter(root);
    let settings = root.join(launcher::VENV_DIR).join(ENVIRONMENT_FILE);
    let named = [&launcher, &settings]
        .into_iter()
        .all(|own| runs.contains(&physical(own)));
    if hosted.root.is_some() || !named {
        return Err("its receipt does not name the installation's interpreter".into());
    }
    Ok(launcher)
}

/// The program of the pinned host in the package at `dir`, once the receipt
/// names the package's own copy and its program.
fn pinned(dir: &Path, hosted: &Hosted, parts: &mut Vec<String>) -> Result<PathBuf, String> {
    let root = Path::new(hosted.root.as_deref().unwrap_or_default());
    let packaged = |path: &str| {
        path.split(['\\', '/'])
            .any(|part| part.eq_ignore_ascii_case(PACKAGED_DIR))
    };
    if packaged(&root.to_string_lossy()) || packaged(&physical(root)) {
        return Err(format!("its host is a packaged one, below {PACKAGED_DIR}"));
    }
    // Whether or not it is there: a missing one is refused when it is started.
    let named = (root.file_name()).is_some_and(|name| name.eq_ignore_ascii_case(HOST_DIR));
    if !named || root.parent().map(physical) != Some(physical(dir)) {
        return Err(FOREIGN_HOST.into());
    }
    for Object(file) in &hosted.files {
        if !contained(&file.path) {
            return Err("its receipt names a file outside the host folder".into());
        }
        parts.push(format!("{HOST_DIR}/{} {}", file.path, file.sha256.as_str()));
    }
    if !(hosted.files.iter()).any(|Object(file)| file.path == PINNED_PROGRAM) {
        return Err(format!("its receipt does not name {PINNED_PROGRAM}"));
    }
    Ok(dir.join(HOST_DIR).join(PINNED_PROGRAM))
}

/// Check that the pinned host in the package at `dir` has exactly the `files`
/// of the receipt. It loads what lies beside it by name, so an unlisted file
/// counts like a changed one.
fn whole(dir: &Path, files: &[Object<Sealed>]) -> Result<(), String> {
    let own = dir.join(HOST_DIR);
    if physical(&own) != normalize(&format!("{}\\{HOST_DIR}", physical(dir))) {
        return Err(FOREIGN_HOST.into());
    }
    let mut found = files_below(&own)?;
    for Object(file) in files {
        unchanged(&own.join(file.path.replace('/', "\\")), &file.sha256)?;
        if !found.remove(&file.path) {
            return Err(format!(
                "{} is listed twice or spelled otherwise",
                file.path
            ));
        }
    }
    match found.first() {
        Some(extra) => Err(format!(
            "{extra} lies in the host folder and is not in its receipt"
        )),
        None => Ok(()),
    }
}

/// Every file below `root`, relative to it and with `/`. A link, which an App
/// Execution Alias is too, ends it: what it leads to is not in the folder.
pub(super) fn files_below(root: &Path) -> Result<BTreeSet<String>, String> {
    let mut found = BTreeSet::new();
    let mut pending = vec![String::new()];
    while let Some(directory) = pending.pop() {
        let unreadable = |_| "its host folder is unreadable".to_string();
        for entry in std::fs::read_dir(root.join(&directory)).map_err(unreadable)? {
            let entry = entry.map_err(unreadable)?;
            let data = entry.metadata().map_err(unreadable)?;
            let name = entry.file_name().into_string();
            let path = format!("{directory}{}", name.map_err(|_| "its host has no name")?);
            if data.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
                return Err(format!("{path} of its host is a link or an alias"));
            }
            if data.is_dir() {
                pending.push(format!("{path}/"));
            } else {
                found.insert(path);
            }
        }
    }
    Ok(found)
}

/// One batch, as `job.json` gives it to the adapter.
#[derive(Serialize)]
struct Job<'a> {
    protocol_version: u32,
    request_id: &'a str,
    /// Opaque to the adapter; its answer repeats it.
    candidate: &'a Digest,
    contexts: Vec<Lookup<'a>>,
    /// Those the contexts run in.
    environments: Vec<Surroundings<'a>>,
    host: Running<'a>,
    /// None for an adapter that has none.
    tool: Option<Tooling<'a>>,
    reference_origins: Asked,
    profile: &'static str,
    depth: Depth,
    /// The only directory the adapter may read.
    roots: [&'a Path; 1],
    /// The bytes of all entries, one after the other.
    sources: &'a Path,
    entries: Vec<Entry<'a>>,
}

/// Where the names of a context's files are looked up: among the entries of
/// its namespace, from its roots, by its rule.
#[derive(Serialize)]
struct Lookup<'a> {
    name: &'a str,
    namespace: &'a str,
    roots: &'a [String],
    rule: Rule,
    /// The environment its programs run in, if it has one.
    environment: Option<&'a str>,
}

/// One environment as the Guard read it. The adapter looks names up in this
/// list, never on disk.
#[derive(Serialize)]
struct Surroundings<'a> {
    name: &'a str,
    identity: &'a Digest,
    /// Why no external origin follows from it.
    open: Option<&'a str>,
    /// None when nothing is known from it.
    installed: Option<Interpreted<'a>>,
}

#[derive(Serialize)]
struct Interpreted<'a> {
    prefix: &'a Path,
    base: &'a Path,
    python: &'a str,
    builtins: &'a [&'a str],
    /// In lookup order.
    roots: Vec<Listed<'a>>,
}

#[derive(Serialize)]
struct Listed<'a> {
    name: &'a str,
    place: &'a Path,
    /// Extension modules under their plain name.
    files: Vec<&'a str>,
}

/// The program this run is started with.
#[derive(Serialize)]
struct Running<'a> {
    kind: HostKind,
    id: &'a str,
    version: &'a str,
}

/// The analyzer this run may start, verified before the run.
#[derive(Serialize)]
struct Tooling<'a> {
    id: &'a str,
    path: &'a Path,
    sha256: &'a Digest,
    version: &'a str,
    settings: &'a BTreeMap<String, String>,
}

/// Every site of these relations needs its origin, as one of these.
#[derive(Serialize)]
struct Asked {
    relations: Vec<Relation>,
    origins: [Origin; 3],
}

#[derive(Serialize)]
struct Entry<'a> {
    path: &'a str,
    mode: &'a str,
    content: &'a Content,
    /// The namespace a lookup can find it in, if any.
    namespace: Option<&'a str>,
    /// Asked about, in this context; every other file is only there to be
    /// found.
    context: Option<&'a str>,
    /// Where its bytes are; none when its name is all that can matter.
    at: Option<(usize, usize)>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Answer {
    protocol_version: u32,
    id: String,
    version: String,
    request_id: String,
    candidate: Digest,
    results: Vec<Object<Observed>>,
    /// The nodes a link means in files nobody asked about.
    definitions: Vec<Object<Defined>>,
    host: Object<Ran>,
    tool: Option<Object<Used>>,
    measured: Object<Measured>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Observed {
    path: String,
    /// Of the bytes the adapter read.
    sha256: Digest,
    facts: Object<Facts>,
    reference_origins: Vec<Object<Reference>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Defined {
    path: String,
    /// Of the bytes the adapter read.
    sha256: Digest,
    nodes: Vec<Node>,
}

/// The host as the adapter found itself in it.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Ran {
    id: String,
    version: String,
}

/// The analyzer as the adapter used it.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Used {
    id: String,
    version: String,
    /// How often it was started.
    #[serde(rename = "sessions")]
    _sessions: u32,
}

/// The adapter's own clock.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Measured {
    read_ms: u64,
    analysis_ms: u64,
}

impl Adapter for External {
    fn tool(&self) -> Tool {
        Tool {
            id: self.package.id.clone(),
            identity: self.verified.identity.clone(),
            language: self.language,
            version: self.package.version.clone(),
        }
    }

    fn depth(&self) -> Depth {
        *self.package.analysis_levels.iter().max().expect("checked")
    }

    fn relations(&self) -> Vec<Relation> {
        let mut relations = self.package.relations.clone();
        relations.sort_unstable();
        relations
    }

    fn observe(&self, batch: &Batch) -> Observation {
        let mut run = None;
        let (claims, origins, defined) = match self.run(batch, &mut run) {
            Ok(Claims {
                facts,
                origins,
                defined,
            }) => (Ok(facts), Some(origins), defined),
            Err(why) => (Err(why), None, BTreeSet::new()),
        };
        Observation {
            claims,
            origins,
            defined,
            started: run.is_some(),
            run,
        }
    }
}

/// What a valid answer holds.
struct Claims {
    facts: BTreeMap<String, Facts>,
    origins: Origins,
    /// Keys of nodes in files that were not asked about.
    defined: BTreeSet<String>,
}

impl External {
    /// The command line and the whole environment of a run in `scratch`.
    /// Nothing of the caller's environment reaches it.
    pub(super) fn start(&self, scratch: &Path, job: &Path) -> (String, Vec<(String, String)>) {
        let Object(host) = &self.package.host;
        // -I and -S keep Python's own search away from everything but its
        // library.
        let (options, own): (&str, &[(&str, &str)]) = match host.kind {
            HostKind::RootInterpreter => ("-I -S -B -X utf8 -W ignore", &[]),
            HostKind::Pinned => (
                "-NoLogo -NoProfile -NonInteractive -File",
                &PINNED_ENVIRONMENT,
            ),
        };
        let line = format!(
            "\"{}\" {options} \"{}\" \"{}\"",
            self.verified.program.display(),
            self.dir.join(&self.package.executable).display(),
            job.display()
        );
        let temporary = scratch.display().to_string();
        let mut environment = vec![
            ("TEMP".into(), temporary.clone()),
            ("TMP".into(), temporary),
        ];
        if let Ok(system) = std::env::var("SystemRoot") {
            environment.push(("SystemRoot".into(), system));
        }
        environment.extend((own.iter()).map(|(name, value)| ((*name).into(), (*value).into())));
        (line, environment)
    }

    /// Check that what runs now is what its receipt has: the package once
    /// more, and every file of its host and its tool.
    fn intact(&self) -> Result<(), String> {
        let (_, now) = verified(&self.dir, &self.root, self.release.as_ref())?;
        if now.receipt != self.verified.receipt {
            return Err("its receipt is another one".into());
        }
        let hosted = &self.verified.host;
        match hosted.kind {
            HostKind::RootInterpreter => {
                for Object(file) in &hosted.files {
                    unchanged(Path::new(&file.path), &file.sha256)?;
                }
            }
            HostKind::Pinned => whole(&self.dir, &hosted.files)?,
        }
        if let Some((Object(declared), tool)) =
            (self.package.tool.as_ref()).zip(self.verified.tool.as_ref())
        {
            let environment = physical(&self.root.join(launcher::VENV_DIR));
            let expected = normalize(&format!("{environment}\\{}", declared.path));
            if physical(&tool.path) != expected {
                return Err(outside(&declared.id));
            }
            unchanged(&tool.path, &tool.sha256)?;
        }
        Ok(())
    }

    /// `started` gets what the run took, once there is one.
    fn run(&self, batch: &Batch, started: &mut Option<AdapterRun>) -> Result<Claims, String> {
        let preparing = Instant::now();
        let scratch = Scratch::new(&self.scratch).map_err(|_| "no private scratch directory")?;
        let (job, bytes) = self
            .prepare(&scratch.dir, batch)
            .map_err(|_| "its job was not written")?;
        self.intact()
            .map_err(|why| format!("it was not started: {why}"))?;
        let measured = started.insert(AdapterRun {
            id: self.package.id.clone(),
            input_bytes: bytes,
            prepare_ms: millis(preparing),
            version: self.package.version.clone(),
            ..AdapterRun::default()
        });

        let (line, environment) = self.start(&scratch.dir, &job);
        let watch = batch.watch;
        let left = watch.end.saturating_duration_since(Instant::now());
        let bounds = Bounds {
            deadline: watch.limits.adapter.min(left),
            stdout: Limits::STDOUT,
            stderr: Limits::STDERR,
        };
        let ran = process::run(
            &line,
            &scratch.dir,
            &environment,
            &[],
            bounds,
            Some(watch.cancelled),
        );
        measured.wall_ms = ran.wall.as_millis() as u64;
        measured.cpu_ms = ran.usage.cpu.as_millis() as u64;
        measured.peak_memory_bytes = ran.usage.peak_memory;
        measured.processes = ran.usage.processes;
        let done = ran.outcome.map_err(|broken| match broken {
            Broken::Cancelled => "cancelled".to_string(),
            Broken::Deadline => {
                format!("no answer within {} s", watch.limits.adapter.as_secs_f32())
            }
            Broken::Overflow => "its output is over the limit".into(),
            Broken::Failed => "it could not be started or read".into(),
        })?;
        measured.output_bytes = done.stdout.len() as u64;
        measured.diagnostics = String::from_utf8_lossy(&done.stderr)
            .trim()
            .chars()
            .rev()
            .take(500)
            .collect::<Vec<_>>()
            .into_iter()
            .rev()
            .collect();
        if done.code != 0 {
            return Err(format!("it ended with exit code {}", done.code));
        }

        let reading = Instant::now();
        let claims = self.claims(batch, &done.stdout, measured)?;
        // The files that answered are still the approved ones.
        self.intact()
            .map_err(|why| format!("the adapter changed while it ran: {why}"))?;
        measured.result_ms = millis(reading);
        Ok(claims)
    }

    fn claims(
        &self,
        batch: &Batch,
        stdout: &[u8],
        measured: &mut AdapterRun,
    ) -> Result<Claims, String> {
        let Object(answer) = serde_json::from_slice::<Object<Answer>>(stdout)
            .map_err(|error| format!("its answer: {error}"))?;
        if answer.protocol_version != PROTOCOL_VERSION
            || (&answer.id, &answer.version) != (&self.package.id, &self.package.version)
            || answer.request_id != batch.request_id
            || answer.candidate != batch.candidate
        {
            return Err("its answer is not to this job".into());
        }
        let (Object(host), Object(ran)) = (&self.package.host, answer.host);
        if (&ran.id, &ran.version) != (&host.id, &self.verified.host.version) {
            return Err(format!("it ran on {} {}", ran.id, ran.version));
        }
        let used = answer.tool.map(|Object(used)| (used.id, used.version));
        let asked = (self.package.tool.as_ref()).zip(self.verified.tool.as_ref());
        if used != asked.map(|(Object(tool), bound)| (tool.id.clone(), bound.version.clone())) {
            let (id, version) = used.unwrap_or_else(|| ("no".into(), "tool".into()));
            return Err(format!("it used {id} {version}"));
        }
        let Object(clock) = answer.measured;
        measured.read_ms = clock.read_ms;
        measured.analysis_ms = clock.analysis_ms;
        let given = |path: &str, read: Digest| {
            let given = batch.sources.get(path);
            if given.and_then(|given| sha256(given.bytes.as_ref()?)) == Some(read) {
                Ok(())
            } else {
                Err(format!("{path}: it read other bytes"))
            }
        };
        let relations = reported(self, batch.depth);
        let mut claims = Claims {
            facts: BTreeMap::new(),
            origins: Origins::new(),
            defined: BTreeSet::new(),
        };
        for Object(Observed {
            path,
            sha256: read,
            facts: Object(facts),
            reference_origins,
        }) in answer.results
        {
            given(&path, read)?;
            if !batch.targets.contains_key(path.as_str()) {
                return Err(format!("{path}: an answer for a file not asked for"));
            }
            let references: Vec<Reference> =
                (reference_origins.into_iter().map(|Object(known)| known)).collect();
            if !(references.iter()).all(|known| relations.contains(&known.relation)) {
                return Err(format!("{path}: an origin nobody asked for"));
            }
            let references = origin::checked(batch, &path, &facts, references)?;
            claims.origins.insert(path.clone(), references);
            if claims.facts.insert(path.clone(), facts).is_some() {
                return Err(format!("{path}: answered twice"));
            }
        }
        for Object(Defined {
            path,
            sha256: read,
            nodes,
        }) in answer.definitions
        {
            given(&path, read)?;
            let inside = format!("{}#", node_key(&path));
            if !nodes.iter().all(|node| node.key.starts_with(&inside)) {
                return Err(format!("{path}: a definition of another file"));
            }
            claims
                .defined
                .extend(nodes.into_iter().map(|node| node.key));
        }
        Ok(claims)
    }

    /// Write the job into `dir`: its file, and how many source bytes it has.
    fn prepare(&self, dir: &Path, batch: &Batch) -> io::Result<(PathBuf, u64)> {
        let sources = dir.join("sources.bin");
        let job = dir.join("job.json");
        let mut content = Vec::new();
        let mut entries = Vec::with_capacity(batch.sources.len());
        let mut contexts: BTreeMap<&str, &Context> = BTreeMap::new();
        for (path, given) in &batch.sources {
            let file = &batch.files[*path];
            let context = batch.targets.get(path).copied();
            contexts.extend(context.map(|context| (context.name.as_str(), context)));
            entries.push(Entry {
                path,
                mode: &file.mode,
                content: &file.content,
                namespace: given.namespace,
                context: context.map(|context| context.name.as_str()),
                at: (given.bytes.as_ref()).map(|bytes| (content.len(), bytes.len())),
            });
            content.extend_from_slice(given.bytes.as_deref().unwrap_or_default());
        }
        std::fs::write(&sources, &content)?;
        let worlds: BTreeMap<&str, &World> = (contexts.values())
            .filter_map(|context| batch.environments.of(context))
            .map(|world| (world.name, world))
            .collect();
        let Object(host) = &self.package.host;
        let tool = (self.package.tool.as_ref()).zip(self.verified.tool.as_ref());
        let document = Job {
            protocol_version: PROTOCOL_VERSION,
            request_id: batch.request_id,
            candidate: &batch.candidate,
            contexts: (contexts.values())
                .map(|context| Lookup {
                    name: &context.name,
                    namespace: context.namespace(),
                    roots: &context.roots,
                    rule: context.rule,
                    environment: batch.environments.of(context).map(|world| world.name),
                })
                .collect(),
            environments: worlds.values().map(|world| surroundings(world)).collect(),
            host: Running {
                kind: host.kind,
                id: &host.id,
                version: &self.verified.host.version,
            },
            tool: tool.map(|(Object(tool), bound)| Tooling {
                id: &tool.id,
                path: &bound.path,
                sha256: &bound.sha256,
                version: &bound.version,
                settings: &tool.settings,
            }),
            reference_origins: Asked {
                relations: reported(self, batch.depth),
                origins: [Origin::Internal, Origin::External, Origin::Unknown],
            },
            profile: DEFAULT_PROFILE,
            depth: batch.depth,
            roots: [dir],
            sources: &sources,
            entries,
        };
        std::fs::write(&job, serde_json::to_vec(&document)?)?;
        Ok((job, content.len() as u64))
    }
}

pub(super) fn millis(since: Instant) -> u64 {
    since.elapsed().as_millis() as u64
}

fn surroundings(world: &World) -> Surroundings<'_> {
    fn listed(root: &Root) -> Listed<'_> {
        Listed {
            name: &root.name,
            place: &root.place,
            files: root.files.keys().map(String::as_str).collect(),
        }
    }
    Surroundings {
        name: world.name,
        identity: &world.identity,
        open: (world.missing.as_deref()).or(world.undecided.as_deref()),
        installed: world.missing.is_none().then(|| Interpreted {
            prefix: &world.prefix,
            base: &world.base,
            python: &world.python,
            builtins: world.builtins,
            roots: world.roots.iter().map(listed).collect(),
        }),
    }
}

/// One run's own directory below `scratch`. Its lock tells it from the
/// leftover of a killed run, which the next one removes.
struct Scratch {
    dir: PathBuf,
    parent: PathBuf,
    _lock: InstanceLock,
}

impl Scratch {
    fn new(parent: &Path) -> io::Result<Self> {
        for leftover in std::fs::read_dir(parent).into_iter().flatten().flatten() {
            let own = leftover.file_name().to_string_lossy().starts_with("run-")
                && leftover.file_type().is_ok_and(|kind| kind.is_dir());
            if own && let Ok(_dead) = InstanceLock::acquire(&leftover.path()) {
                let _ = std::fs::remove_dir_all(leftover.path());
            }
        }
        // A run that cleans up can take an unlocked directory away: once more.
        let mut attempts = 0;
        loop {
            attempts += 1;
            let nanos = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos();
            let dir = parent.join(format!("run-{}-{nanos}", std::process::id()));
            let made = std::fs::create_dir_all(parent)
                .and_then(|()| std::fs::create_dir(&dir))
                .and_then(|()| {
                    InstanceLock::acquire(&dir).map_err(|_| io::Error::other("not its own"))
                });
            match made {
                Ok(_lock) => {
                    return Ok(Self {
                        dir,
                        parent: parent.to_path_buf(),
                        _lock,
                    });
                }
                Err(error) if attempts == 3 => return Err(error),
                Err(_) => {}
            }
        }
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        // An ended process can hold its files for a moment longer.
        for _ in 0..40 {
            match std::fs::remove_dir_all(&self.dir) {
                Err(error) if error.kind() != io::ErrorKind::NotFound => {
                    std::thread::sleep(Duration::from_millis(50));
                }
                _ => break,
            }
        }
        // Only while no other run is in it.
        let _ = std::fs::remove_dir(&self.parent);
    }
}
