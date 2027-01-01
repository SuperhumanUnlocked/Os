//! The source analysis: which source depends on which provider in one bound
//! candidate, and what is not known about it (BL-207 AP-3).
//!
//! [`run`] answers one request without an instance. The Guard here binds the
//! source ([`reader`]), decides what must be analyzed again, validates what an
//! adapter reports, and reconciles it with the installation's current facts
//! ([`store`], [`compare`]). Languages are external adapters' business
//! ([`adapter`]). A language without a usable one is a stated gap: the result
//! then holds its files with their identities, never a claim about links.
//!
//! **Refresh.** [`contexts`] derives which files look names up together, and
//! what their links can depend on: the hash of a context. [`refresh`] keeps
//! the facts of a file that is the same in a context that is the same, and
//! one adapter run per language answers for all others.
//!
//! **Surroundings.** What a name means can depend on what is installed:
//! [`environment`] reads the Python worlds of the installation, as evidence of
//! the context hash and of an adapter's [`origin`] claims.

pub mod contract;

mod adapter;
mod compare;
mod contexts;
mod environment;
mod origin;
mod reader;
mod refresh;
mod release;
pub mod store;

use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsStr;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::time::Instant;

use self::adapter::{Home, Limits, Watch, millis};
use self::compare::Reference;
use self::contexts::{Context, Contexts, decides};
use self::contract::{
    ANALYSIS_VERSION, AdapterRun, AnalysisRequest, AnalysisResult, Binding, Block, ContextCoverage,
    Coverage, DEFAULT_PROFILE, Delivery, Depth, Edge, Facts, Gap, GapCode, Node, NodeKind,
    Operation, Relation, Role, Settings, Source, Span, Status, Stop, Tool, digest_of, within,
};
use self::environment::Environments;
use self::origin::{Origin, Origins};
use self::reader::{File, Reader, SourceSnapshot, analyzable};
use self::release::Release;
use self::store::{Analyzed, Current, Installation, Loaded, Payload, Rejection, Writer, node_key};
use super::classify::{Class, Label};
use super::contract::{Digest, RULES_VERSION, Repository, Request, RequestError, Target};
use super::evidence::sha256;
use super::git::Git;
use super::{ScanContext, SourceGuard, physical};
use crate::change::RootKey;
use crate::config::{inside, normalize};

/// The directory of the machine file, and the Observer's beside it: the
/// lane layout of `Invoke-Observer.ps1`.
const MACHINE_CONFIG_DIR: &str = "machine-config";
const OBSERVER_DIR: &str = "epoptis-observer";
/// Production's directory in its state root.
const STATE_DIR: &str = "epoptis";
const ADAPTERS_DIR: &str = "adapters";
/// Where the release build puts them in the tree.
const RELEASE_ADAPTERS: &str = r"os_organism\Epoptis\observer\adapters";
const SCRATCH_DIR: &str = "scratch";

/// What the caller vouches for. None of it comes from a request.
pub struct AnalysisContext {
    guard: SourceGuard,
    /// Where the installations keep their local state.
    machine_root: PathBuf,
    installation: RootKey,
    manifest: Option<PathBuf>,
    /// Set by the caller to end the operation without a result.
    cancelled: &'static AtomicBool,
    limits: Limits,
}

/// Where an installation keeps its facts, checked to be its own.
struct Place {
    /// The directory of everything local to it.
    home: PathBuf,
    structure: PathBuf,
    installation: Installation,
}

impl AnalysisContext {
    /// `installation` is the one this process works for; `manifest` the
    /// owner's evidence for a worktree, staged or release source. A lane reads
    /// `repository`, the main worktree through the given Git; Production has
    /// no Git context.
    pub fn new(
        repository: Option<(&OsStr, &OsStr)>,
        machine_config: &Path,
        installation: &str,
        manifest: Option<PathBuf>,
        cancelled: &'static AtomicBool,
    ) -> Result<Self, RequestError> {
        let refuse = |why: &str| Err(RequestError::new(why));
        let Some(installation) = RootKey::parse(installation) else {
            return refuse("--installation is lane_1, lane_2 or production");
        };
        let directory = machine_config.parent().filter(|directory| {
            machine_config.is_absolute()
                && (directory.file_name())
                    .is_some_and(|name| name.eq_ignore_ascii_case(MACHINE_CONFIG_DIR))
        });
        let Some(machine_root) = directory.and_then(Path::parent) else {
            return refuse(
                "--machine-config must be an absolute path in a machine-config directory",
            );
        };
        let scan = match (repository, installation) {
            (None, RootKey::Production) => ScanContext::without_git(machine_config),
            (Some((repo_root, git_exe)), RootKey::Lane1 | RootKey::Lane2) => {
                ScanContext::new(repo_root, git_exe, Some(machine_config))?
            }
            _ => return refuse("a lane has --repo-root and --git-exe, production has neither"),
        };
        Ok(Self {
            guard: SourceGuard::new(scan),
            machine_root: machine_root.to_path_buf(),
            installation,
            manifest,
            cancelled,
            limits: Limits::RULED,
        })
    }

    /// The place of the installation configured at `root`: fixed by the root
    /// (a lane) or by the release owner's state root, outside every configured
    /// root, and reached through no link.
    fn place(
        &self,
        root: &Path,
        roots: &[(RootKey, PathBuf)],
        release: Option<&Release>,
    ) -> Result<Place, Stop> {
        let refuse =
            |why: &str| Err(Gap::new(GapCode::StoreFailed, format!("store path: {why}")).into());
        let Some(key) = Installation::lane_key(&normalize(&root.to_string_lossy())) else {
            return refuse("no lane key");
        };
        let (base, parts) = match release {
            Some(release) => (&release.state_root, vec![STATE_DIR]),
            None => (&self.machine_root, vec![OBSERVER_DIR, &key]),
        };
        let mut home = base.clone();
        let mut expected = physical(base);
        let own = |dir: &Path, expected: &str| {
            dir.symlink_metadata().is_err() || physical(dir) == expected
        };
        for part in parts {
            home.push(part);
            expected = format!("{expected}\\{part}");
            if !own(&home, &expected) {
                return refuse("it leads elsewhere");
            }
        }
        for part in [store::STRUCTURE_DIR, SCRATCH_DIR, ADAPTERS_DIR] {
            if !own(&home.join(part), &format!("{expected}\\{part}")) {
                return refuse("it leads elsewhere");
            }
        }
        if roots
            .iter()
            .any(|(_, root)| inside(&expected, &physical(root)))
        {
            return refuse("it lies inside a configured root");
        }
        Ok(Place {
            structure: home.join(store::STRUCTURE_DIR),
            home,
            installation: Installation {
                environment: self.installation.as_str().into(),
                key,
                repository: Repository::Os,
            },
        })
    }
}

/// One external analyzer of one language, as this installation approved it.
/// Its answers are claims: the Guard validates each before it is a fact.
trait Adapter {
    fn tool(&self) -> Tool;
    /// The deepest level it can answer. A relation above the level of a run is
    /// none of its answer.
    fn depth(&self) -> Depth;
    /// Every relation it reports, sorted.
    fn relations(&self) -> Vec<Relation>;
    fn observe(&self, batch: &Batch) -> Observation;
}

/// What one adapter run gave.
struct Observation {
    /// The facts of every target by path; or why there are none.
    claims: Result<BTreeMap<String, Facts>, String>,
    /// Where the reference targets of every answered file come from; none of
    /// an adapter that states no origins.
    origins: Option<Origins>,
    /// Keys of nodes in files that were not asked about.
    defined: BTreeSet<String>,
    /// False when its launch was refused.
    started: bool,
    /// What it took, for an external one that was started.
    run: Option<AdapterRun>,
}

/// A file as one adapter run gets it.
struct Given<'a> {
    /// None when nothing but its name can matter.
    bytes: Option<Vec<u8>>,
    /// Where a lookup can find it.
    namespace: Option<&'a str>,
}

/// What one adapter run may see: files of one language.
struct Batch<'a> {
    request_id: &'a str,
    /// The candidate, opaque to an adapter.
    candidate: Digest,
    depth: Depth,
    files: &'a BTreeMap<String, File>,
    /// Every target, and every file one of them can find.
    sources: BTreeMap<&'a str, Given<'a>>,
    /// Each with the one context its names are looked up in.
    targets: BTreeMap<&'a str, &'a Context>,
    environments: &'a Environments,
    watch: &'a Watch,
}

/// The relations `adapter` reports of files analyzed at `depth`, sorted.
fn reported(adapter: &dyn Adapter, depth: Depth) -> Vec<Relation> {
    let mut relations = adapter.relations();
    relations.retain(|relation| relation.level() <= depth);
    relations
}

/// Answer the one request on `input`. An error means nothing was read from
/// any source and nothing was written.
pub fn run(context: &AnalysisContext, input: impl Read) -> Result<AnalysisResult, RequestError> {
    answer(context, &AnalysisRequest::read(input)?, None)
}

/// `injected` stands in for the installation's own adapters.
fn answer(
    context: &AnalysisContext,
    request: &AnalysisRequest,
    injected: Option<&[&dyn Adapter]>,
) -> Result<AnalysisResult, RequestError> {
    if request.environment != context.installation {
        return Err(RequestError::new(format!(
            "environment {} is not this installation, {}",
            request.environment.as_str(),
            context.installation.as_str()
        )));
    }
    let own = Target::Environment(context.installation);
    let roots = context.guard.environments(&Request::committed(own))?;
    let started = Instant::now();
    let watch = Watch {
        cancelled: context.cancelled,
        end: started + context.limits.guard,
        limits: context.limits,
    };
    let mut result = AnalysisResult::open(request);
    if let Err(stop) = perform(context, request, injected, &roots, &watch, &mut result) {
        // Nothing of an attempt that ended early is usable.
        let metrics = std::mem::take(&mut result.metrics);
        result = AnalysisResult::open(request);
        result.metrics = metrics;
        result.status = stop.status;
        result.gaps = stop.gaps;
    }
    result.metrics.elapsed_ms = millis(started);
    Ok(result)
}

/// Bind the installation, its store and its adapters, then do the operation.
fn perform(
    context: &AnalysisContext,
    request: &AnalysisRequest,
    injected: Option<&[&dyn Adapter]>,
    roots: &[(RootKey, PathBuf)],
    watch: &Watch,
    result: &mut AnalysisResult,
) -> Result<(), Stop> {
    watch.alive()?;
    let configured = roots
        .iter()
        .find(|(key, _)| *key == context.installation)
        .map(|(_, root)| root.as_path())
        .ok_or_else(|| Gap::new(GapCode::Source, "ROOT_INVALID"))?;
    let git = Git::new(&context.guard.context);
    let mut reader = Reader {
        guard: &context.guard,
        git: &git,
        installation: context.installation,
        root: configured,
        manifest: context.manifest.as_deref(),
        release: None,
    };
    let release = match &request.source {
        Source::Release(sealed) => {
            let evidence = reader.manifest_bytes()?;
            if sha256(&evidence).as_ref() != Some(&sealed.manifest) {
                let why = "the evidence's digest differs from the request";
                return Err(Gap::new(GapCode::ManifestMismatch, why).into());
            }
            Some(release::bind(&evidence, sealed, configured)?)
        }
        _ => None,
    };
    if let Some(release) = &release {
        // Under the pinned directory, not under the pointer.
        reader.root = &release.root;
        reader.release = Some(release);
    }
    let place = context.place(configured, roots, release.as_ref())?;
    // Taken before anything is read, and held until this returns.
    let writer = if request.publish {
        Some(Writer::open(&place.structure)?)
    } else {
        None
    };
    if let Some(writer) = &writer {
        result.metrics.recovery = writer.recovery.clone();
    }
    let mut bound = adapter::Bound::default();
    if injected.is_none() {
        bound = adapter::resolve(&Home {
            adapters: match &release {
                Some(release) => release.root.join(RELEASE_ADAPTERS),
                None => place.home.join(ADAPTERS_DIR),
            },
            scratch: place.home.join(SCRATCH_DIR),
            root: reader.root,
            release: release.as_ref().map(|release| &release.commit),
        });
    }
    let own: Vec<&dyn Adapter> = (bound.adapters.iter().map(|own| own as &dyn Adapter)).collect();
    let operation = Operator {
        request,
        adapters: injected.unwrap_or(&own),
        refused: &bound.refused,
        watch,
    };
    operation.perform(&reader, &place, writer.as_ref(), result)
}

struct Operator<'a> {
    request: &'a AnalysisRequest,
    adapters: &'a [&'a dyn Adapter],
    /// Why a language has no usable adapter although one is installed.
    refused: &'a BTreeMap<Label, String>,
    watch: &'a Watch,
}

/// What one operation reads, the same for its whole length.
struct View<'a> {
    snapshot: &'a SourceSnapshot<'a>,
    contexts: &'a Contexts,
    environments: &'a Environments,
}

/// The analyzed scope before it is compared with anything.
struct Outcome {
    binding: Binding,
    blocks: Vec<Block>,
    record: Analyzed,
}

impl Operator<'_> {
    fn perform(
        &self,
        reader: &Reader,
        place: &Place,
        writer: Option<&Writer>,
        result: &mut AnalysisResult,
    ) -> Result<(), Stop> {
        let (loaded, bytes) = store::read(&place.structure, &place.installation)
            .map_err(|error| Gap::new(GapCode::StoreFailed, format!("read: {error}")))?;
        result.metrics.reference = match &loaded {
            Loaded::Absent => "ABSENT",
            Loaded::Valid(_) => "VALID",
            Loaded::Rejected(Rejection::Damaged, _) => "DAMAGED",
            Loaded::Rejected(Rejection::Foreign, _) => "FOREIGN",
            Loaded::Rejected(Rejection::Incompatible | Rejection::Newer, _) => "INCOMPATIBLE",
        };
        // Facts of another installation or of a later build are not this
        // one's to replace.
        let kept = match &loaded {
            Loaded::Rejected(Rejection::Foreign, why) => Some((GapCode::ReferenceForeign, why)),
            Loaded::Rejected(Rejection::Newer, why) => Some((GapCode::ReferenceIncompatible, why)),
            _ => None,
        };
        if let (Some(_), Some((code, why))) = (writer, kept) {
            return Err(Gap::new(code, why).into());
        }

        // Facts of two depths are no reference for each other: a deeper
        // analysis replaces all there is, and nothing else changes the depth.
        let request = self.request;
        if let (Some(_), Loaded::Valid(current)) = (writer, &loaded)
            && !(current.payload).settles(&request.scope, &request.profiles, request.depth)
            && let Some(why) = current.payload.other_depth(request.depth)
        {
            let why = format!("the installation's facts are {why}: this needs publish false");
            return Err(Gap::new(GapCode::UnsupportedDepth, why).into());
        }

        let reading = Instant::now();
        let snapshot = reader.snapshot(&self.request.source, &self.request.scope)?;
        self.watch.alive()?;
        let contexts = Contexts::derive(&snapshot)?;
        // They matter to an adapter's answers only.
        let environments = if self.adapter(Label::Python).is_some() {
            Environments::collect(reader.root, &snapshot, &contexts, self.watch)?
        } else {
            Environments::default()
        };
        result.metrics.snapshot_ms = millis(reading);
        // The sources last: their check ends with the pointer of a release.
        let recheck = || {
            environments.recheck(self.watch)?;
            self.watch.alive()?;
            snapshot.recheck()
        };
        let view = View {
            snapshot: &snapshot,
            contexts: &contexts,
            environments: &environments,
        };

        let current = match &loaded {
            Loaded::Valid(current) => Some(current.as_ref()),
            _ => None,
        };
        match self.request.operation {
            Operation::Compare => {
                self.compare(result, &view, &loaded)?;
                recheck()?;
            }
            Operation::Analyze => {
                let outcome = self.analyze(result, &view, current)?;
                if let (Some(_), Some(current)) = (writer, current) {
                    self.complete(&current.payload, &outcome)?;
                }
                self.deliver(result, &snapshot, current, &outcome)?;
                let next = writer.map(|writer| {
                    let empty = Payload::empty(place.installation.clone());
                    let known = current.map_or(&empty, |current| &current.payload);
                    (
                        writer,
                        known.advanced(
                            outcome.record.clone(),
                            outcome.binding.clone(),
                            &outcome.blocks,
                        ),
                    )
                });
                match next {
                    Some((writer, next))
                        if current.is_none_or(|current| current.payload != next) =>
                    {
                        writer.publish(bytes.as_deref(), &next, recheck)?;
                        result.metrics.published = true;
                    }
                    _ => recheck()?,
                }
            }
        }
        result.metrics.input_bytes = snapshot.read.get();
        let open = !result.gaps.is_empty()
            || (result.blocks.iter().flatten()).any(|block| !block.facts.gaps.is_empty())
            || result.status == Status::Partial;
        result.status = if open {
            Status::Partial
        } else {
            Status::Complete
        };
        Ok(())
    }

    /// The last analyzed state against the candidate, by identities alone.
    fn compare(
        &self,
        result: &mut AnalysisResult,
        view: &View,
        loaded: &Loaded,
    ) -> Result<(), Stop> {
        let request = self.request;
        let (snapshot, contexts) = (view.snapshot, view.contexts);
        let binding = self.binding(view, request.depth);
        let mut blocks: Vec<Block> = (self.requested(snapshot, contexts).into_iter())
            .flat_map(|(_, bare)| bare)
            .collect();
        blocks.sort_by_cached_key(Block::key);
        let mut gaps = snapshot.gaps.clone();
        gaps.extend(contexts.gaps(&request.scope));
        gaps.extend(self.unsupported(snapshot).1);
        match loaded {
            Loaded::Absent => gaps.push(Gap::new(GapCode::ReferenceMissing, "nothing analyzed")),
            Loaded::Rejected(rejection, why) => gaps.push(Gap::new(
                match rejection {
                    Rejection::Damaged => GapCode::ReferenceDamaged,
                    Rejection::Foreign => GapCode::ReferenceForeign,
                    Rejection::Incompatible | Rejection::Newer => GapCode::ReferenceIncompatible,
                },
                why,
            )),
            Loaded::Valid(current) => {
                let known = self
                    .record(current)
                    .and_then(|known| known.result_id.clone());
                if request.base_id.is_some() && request.base_id != known {
                    gaps.push(Gap::new(
                        GapCode::ReferenceMismatch,
                        "base_id is not the scope's last result",
                    ));
                } else if let Some(why) = current.payload.other_depth(request.depth) {
                    gaps.push(Gap::new(GapCode::ReferenceMismatch, why));
                } else {
                    let reference = Reference::new(current, &request.scope, &request.profiles);
                    if !reference.covered {
                        gaps.push(Gap::new(
                            GapCode::ScopeNotAnalyzed,
                            "no analysis covered the whole scope: additions are not known",
                        ));
                    }
                    gaps.extend(self.empty_paths(snapshot, |path| reference.knows(path)));
                    result.changes = reference.changes(snapshot, &binding, &blocks, false)?;
                    result.base_id = known;
                }
            }
        }
        result.gaps = sorted(gaps);
        result.identity.binding = Some(binding);
        Ok(())
    }

    /// The facts of the requested scope, kept where nothing they depend on
    /// changed.
    fn analyze(
        &self,
        result: &mut AnalysisResult,
        view: &View,
        current: Option<&Current>,
    ) -> Result<Outcome, Stop> {
        let request = self.request;
        let (snapshot, contexts) = (view.snapshot, view.contexts);
        let binding = self.binding(view, request.depth);
        let mut gaps = snapshot.gaps.clone();
        gaps.extend(contexts.gaps(&request.scope));
        let (unsupported, notes) = self.unsupported(snapshot);
        gaps.extend(notes);
        gaps.extend(self.empty_paths(snapshot, |_| false));
        let reference =
            current.map(|current| Reference::new(current, &request.scope, &request.profiles));

        let mut requested: BTreeMap<Label, Vec<(&Context, Vec<Block>)>> = BTreeMap::new();
        for (context, bare) in self.requested(snapshot, contexts) {
            let same = requested.entry(context.language).or_default();
            same.push((context, bare));
        }
        let mut blocks = Vec::new();
        let mut covered = Vec::new();
        for (language, requested) in requested {
            self.watch.alive()?;
            let of = language.as_str();
            let adapter = self.adapter(language);
            let depth = adapter.map(|adapter| request.depth.min(adapter.depth()));
            match depth {
                None => {
                    let why = match self.refused.get(&language) {
                        Some(why) => format!("the adapter is not usable: {why}"),
                        None => "no adapter is bound".into(),
                    };
                    gaps.push(Gap::new(GapCode::AdapterMissing, why).of(of));
                }
                Some(depth) if depth < request.depth => {
                    let why = format!("the adapter answers up to {depth:?}");
                    gaps.push(Gap::new(GapCode::UnsupportedDepth, why).of(of));
                }
                Some(_) => {}
            }

            // What still holds, and what one run answers for all contexts.
            let mut kept: BTreeMap<&str, Vec<Block>> = BTreeMap::new();
            let mut open: Vec<(&Context, Vec<Block>)> = Vec::new();
            for (context, bare) in requested {
                covered.push(ContextCoverage {
                    context: context.name.clone(),
                    profile: DEFAULT_PROFILE.into(),
                    achieved: None,
                    analyzed: 0,
                    files: bare.len() as u64,
                    relations: Vec::new(),
                    requested: request.depth,
                });
                let Some(depth) = depth.filter(|_| context.broken.is_none()) else {
                    blocks.extend(bare);
                    continue;
                };
                let plan = refresh::plan(reference.as_ref().zip(current), &binding, bare, depth);
                result.metrics.reused_blocks += plan.kept.len() as u64;
                kept.insert(&context.name, plan.kept);
                if !plan.open.is_empty() {
                    open.push((context, plan.open));
                }
            }
            if let Some((adapter, depth)) = adapter.zip(depth)
                && !open.is_empty()
            {
                let reading = Instant::now();
                let batch = self.batch(view, &binding, depth, &open)?;
                result.metrics.batch_ms += millis(reading);
                let seen = adapter.observe(&batch);
                result.metrics.adapter_starts += u64::from(seen.started);
                result.metrics.adapters.extend(seen.run);
                self.watch.alive()?;
                let failed = |why: String, context: &str| {
                    let mut gap = Gap::new(GapCode::AdapterFailed, why).of(context);
                    gap.analyzer = Some(adapter.tool().id);
                    gap
                };
                let claims = seen.claims.and_then(|claims| {
                    let mut paths = claims.keys();
                    match paths.find(|path| !batch.targets.contains_key(path.as_str())) {
                        Some(path) => Err(format!("{path}: an answer for a file not asked for")),
                        None => Ok(claims),
                    }
                });
                match claims {
                    Ok(mut claims) => {
                        // Everything a link can end at.
                        let mut nodes = seen.defined;
                        let held = kept.values().flatten().map(|block| &block.facts);
                        for facts in claims.values().chain(held) {
                            nodes.extend(facts.nodes.iter().map(|node| node.key.clone()));
                        }
                        let origins = seen.origins.as_ref();
                        // A claim that does not hold costs its own context.
                        for (context, bare) in open {
                            let visible = contexts.visible(context.namespace());
                            let known = Known {
                                visible,
                                nodes: &nodes,
                                origins,
                            };
                            let own = bare.clone();
                            match validated(&known, adapter, &batch, own, &mut claims) {
                                Ok(found) => {
                                    kept.entry(&context.name).or_default().extend(found);
                                }
                                Err(why) => {
                                    gaps.push(failed(why, &context.name));
                                    blocks.extend(bare);
                                }
                            }
                        }
                    }
                    Err(why) => {
                        gaps.push(failed(why, of));
                        blocks.extend(open.into_iter().flat_map(|(_, bare)| bare));
                    }
                }
            }
            for coverage in &mut covered {
                if let Some(found) = kept.remove(coverage.context.as_str())
                    && !found.is_empty()
                {
                    coverage.achieved = depth;
                    coverage.analyzed = found.len() as u64;
                    coverage.relations = (adapter.zip(depth))
                        .map(|(adapter, depth)| reported(adapter, depth))
                        .unwrap_or_default();
                    blocks.extend(found);
                }
            }
        }
        covered.sort_by(|a, b| a.context.cmp(&b.context));
        blocks.sort_by_cached_key(Block::key);
        result.metrics.refreshed_blocks = blocks.len() as u64 - result.metrics.reused_blocks;

        let excluded = snapshot
            .files
            .iter()
            .filter(|(path, file)| {
                request.scope.holds(path)
                    && file.mode.starts_with("100")
                    && file.class != Class::Language
            })
            .count() as u64;
        let mut record = Analyzed {
            scope: request.scope.clone(),
            profiles: request.profiles.clone(),
            depth: request.depth,
            binding: digest_of(&binding),
            coverage: Coverage {
                contexts: covered,
                excluded,
                unsupported,
            },
            gaps: sorted(gaps),
            result_id: None,
        };
        record.result_id = Some(store::result_id(&record, blocks.iter()));
        Ok(Outcome {
            binding,
            blocks,
            record,
        })
    }

    /// Refuse a change of the published depth that has no facts of files the
    /// store has some of: a failed run must not cost them.
    fn complete(&self, known: &Payload, outcome: &Outcome) -> Result<(), Stop> {
        let depth = self.request.depth;
        if known.other_depth(depth).is_none() {
            return Ok(());
        }
        match known.lost(&outcome.blocks) {
            0 => Ok(()),
            files => {
                let failed = [GapCode::AdapterFailed, GapCode::AdapterMissing];
                let mut gaps = outcome.record.gaps.iter();
                let why = gaps.find(|gap| failed.contains(&gap.code));
                let why = why.map_or("their context is not usable", |gap| &gap.detail);
                let why = format!(
                    "the installation's facts stay: {files} of their files have none at \
                     {depth:?}: {why}"
                );
                Err(Gap::new(GapCode::UnsupportedDepth, why).into())
            }
        }
    }

    /// Put `outcome` into the result: as a delta on the scope's own last
    /// result when the caller may apply one, else whole.
    fn deliver(
        &self,
        result: &mut AnalysisResult,
        snapshot: &SourceSnapshot,
        current: Option<&Current>,
        outcome: &Outcome,
    ) -> Result<(), Stop> {
        let request = self.request;
        let base = current
            .and_then(|current| Some((current, self.record(current)?.result_id.as_ref()?)))
            .filter(|(_, known)| request.base_id.as_ref().is_none_or(|asked| asked == *known));
        // Facts of another depth differ without a change of the source.
        let comparable = |known: &&Current| known.payload.other_depth(request.depth).is_none();
        if let Some(current) = current.filter(comparable) {
            let reference = Reference::new(current, &request.scope, &request.profiles);
            if reference.covered {
                result.changes =
                    reference.changes(snapshot, &outcome.binding, &outcome.blocks, true)?;
            }
        }
        result.delivery = Some(Delivery::Full);
        result.blocks = Some(outcome.blocks.clone());
        if let Some((current, known)) = base
            && request.publish
            && request.delivery != Some(Delivery::Full)
        {
            let held: Vec<&Block> = current
                .payload
                .within(&request.scope, &request.profiles)
                .map(|stored| &stored.block)
                .collect();
            let blocks = compare::delta(&held, &outcome.blocks);
            if compare::apply(&held, &blocks, &result.changes) != outcome.blocks {
                return Err(compare::inconsistent_delta());
            }
            result.delivery = Some(Delivery::Delta);
            result.blocks = Some(blocks);
            result.base_id = Some(known.clone());
        }
        // A delta must not hide the open ends of what it leaves out.
        if (outcome.blocks.iter()).any(|block| !block.facts.gaps.is_empty()) {
            result.status = Status::Partial;
        }
        result.gaps = outcome.record.gaps.clone();
        result.coverage = Some(outcome.record.coverage.clone());
        result.result_id = outcome.record.result_id.clone();
        result.identity.binding = Some(outcome.binding.clone());
        Ok(())
    }

    /// The stored analysis of exactly this scope and depth.
    fn record<'c>(&self, current: &'c Current) -> Option<&'c Analyzed> {
        let request = self.request;
        current
            .payload
            .scopes
            .iter()
            .find(|known| known.answers(&request.scope, &request.profiles, request.depth))
    }

    /// The files of `open` and what they can find, for one run at `depth`.
    fn batch<'s>(
        &'s self,
        view: &View<'s>,
        binding: &Binding,
        depth: Depth,
        open: &[(&'s Context, Vec<Block>)],
    ) -> Result<Batch<'s>, Stop> {
        let (snapshot, contexts) = (view.snapshot, view.contexts);
        // Above L1 an answer can depend on any body.
        let deep = depth > Depth::L1;
        let mut sources: BTreeMap<&str, Given> = BTreeMap::new();
        let mut targets: BTreeMap<&str, &Context> = BTreeMap::new();
        let mut wanted: BTreeSet<&str> = BTreeSet::new();
        for (context, blocks) in open {
            for path in contexts.visible(context.namespace()) {
                let namespace = Some(context.namespace());
                let bytes = None;
                sources.insert(path, Given { bytes, namespace });
                if decides(context.language, deep, path) {
                    wanted.insert(path);
                }
            }
            for block in blocks {
                let path = context.members.get(&block.path).expect("one of its files");
                targets.insert(path, context);
                wanted.insert(path);
            }
        }
        for (path, bytes) in snapshot.read_all(wanted, &|| self.watch.alive())? {
            let (path, _) = snapshot.files.get_key_value(&path).expect("just read");
            let given = sources.entry(path).or_insert(Given {
                bytes: None,
                namespace: None,
            });
            given.bytes = Some(bytes);
        }
        Ok(Batch {
            request_id: &self.request.request_id,
            candidate: digest_of(&binding.candidate),
            depth,
            files: &snapshot.files,
            sources,
            targets,
            environments: view.environments,
            watch: self.watch,
        })
    }

    fn adapter(&self, language: Label) -> Option<&dyn Adapter> {
        self.adapters
            .iter()
            .copied()
            .find(|adapter| adapter.tool().language == language)
    }

    /// The bare blocks of the scope by context, if the one profile this
    /// version has is asked for.
    fn requested<'s>(
        &self,
        snapshot: &SourceSnapshot,
        contexts: &'s Contexts,
    ) -> Vec<(&'s Context, Vec<Block>)> {
        let profiles = &self.request.profiles;
        if !profiles.iter().any(|name| name == DEFAULT_PROFILE) {
            return Vec::new();
        }
        let bare = |context: &'s Context| {
            let members = context.members.iter();
            let wanted = members.filter(|path| self.request.scope.holds(path));
            let blocks: Vec<Block> = wanted.map(|path| bare(snapshot, context, path)).collect();
            (context, blocks)
        };
        (contexts.all().map(bare))
            .filter(|(_, blocks)| !blocks.is_empty())
            .collect()
    }

    /// How many files of the scope no version analyzes, and the gaps for them
    /// and for profiles that do not exist.
    fn unsupported(&self, snapshot: &SourceSnapshot) -> (u64, Vec<Gap>) {
        let mut languages: BTreeMap<Label, u64> = BTreeMap::new();
        let mut count = 0;
        for (path, file) in &snapshot.files {
            if !self.request.scope.holds(path) {
                continue;
            }
            if !file.mode.starts_with("100") {
                count += 1;
            } else if let Some(label) = file.label
                && file.class == Class::Language
                && !analyzable(label)
            {
                count += 1;
                *languages.entry(label).or_default() += 1;
            }
        }
        let languages = languages.into_iter().map(|(label, files)| {
            Gap::new(GapCode::UnsupportedLanguage, format!("{files} file(s)")).of(label.as_str())
        });
        let profiles = (self.request.profiles.iter())
            .filter(|name| *name != DEFAULT_PROFILE)
            .map(|name| Gap::new(GapCode::UnsupportedProfile, name));
        (count, languages.chain(profiles).collect())
    }

    /// Requested paths the candidate does not have.
    fn empty_paths(&self, snapshot: &SourceSnapshot, known: impl Fn(&str) -> bool) -> Vec<Gap> {
        (self.request.scope.paths().iter())
            .filter(|entry| !snapshot.files.keys().any(|path| within(entry, path)) && !known(entry))
            .map(|entry| Gap::new(GapCode::ScopeEmpty, "no file of the candidate").at(entry))
            .collect()
    }

    /// The candidate with the hash of every context it has sources for, as an
    /// analysis at `depth` depends on it.
    fn binding(&self, view: &View, depth: Depth) -> Binding {
        let (snapshot, contexts) = (view.snapshot, view.contexts);
        let mut tools: Vec<Tool> = self.adapters.iter().map(|adapter| adapter.tool()).collect();
        tools.sort_unstable();
        let contexts = contexts
            .all()
            .map(|context| {
                let language = context.language;
                let tool = tools.iter().find(|tool| tool.language == language);
                let deep = (self.adapter(language))
                    .is_none_or(|known| known.depth().min(depth) > Depth::L1);
                let hash: Digest = digest_of(&(
                    (ANALYSIS_VERSION, RULES_VERSION),
                    Repository::Os,
                    language,
                    DEFAULT_PROFILE,
                    &context.name,
                    tool,
                    contexts::inputs(contexts, context, &snapshot.files, deep),
                    view.environments.of(context).map(|world| &world.identity),
                ));
                (context.name.clone(), hash)
            })
            .collect();
        Binding {
            candidate: snapshot.candidate.clone(),
            contexts,
            settings: Settings {
                adapters: tools,
                analysis_version: ANALYSIS_VERSION,
                rules_version: RULES_VERSION,
            },
        }
    }
}

fn sorted(mut gaps: Vec<Gap>) -> Vec<Gap> {
    gaps.sort_unstable();
    gaps.dedup();
    gaps
}

/// The block of a file nothing but its identity is known of.
fn bare(snapshot: &SourceSnapshot, context: &Context, path: &str) -> Block {
    let file = &snapshot.files[path];
    Block {
        path: path.into(),
        context: context.name.clone(),
        profile: DEFAULT_PROFILE.into(),
        content: file.content.clone(),
        depth: None,
        domain: file.domain,
        facts: Facts {
            nodes: vec![Node {
                key: node_key(path),
                kind: NodeKind::File,
                name: path.rsplit('/').next().unwrap_or(path).into(),
                native_kind: "file".into(),
            }],
            ..Facts::default()
        },
        language: context.language,
        mode: file.mode.clone(),
        role: role(path),
    }
}

/// What a source is for, by the naming the repository's tests follow.
fn role(path: &str) -> Role {
    let (directory, name) = path.rsplit_once('/').unwrap_or(("", path));
    let stem = name.split('.').next().unwrap_or(name);
    let beside_tests = directory
        .split('/')
        .any(|part| matches!(part, "tests" | "fixtures"));
    if stem.starts_with("test_") || stem.ends_with("_test") || name == "tests.rs" {
        Role::Test
    } else if beside_tests || name == "conftest.py" {
        Role::Support
    } else {
        Role::Source
    }
}

/// What the claims of one context are held against.
struct Known<'a> {
    /// The files a lookup in it can find.
    visible: &'a BTreeSet<String>,
    /// Every node but those of files alone.
    nodes: &'a BTreeSet<String>,
    origins: Option<&'a Origins>,
}

/// The claims of `adapter` as facts of `blocks`, the open ones of one context,
/// or why none of them counts.
fn validated(
    known: &Known,
    adapter: &dyn Adapter,
    batch: &Batch,
    mut blocks: Vec<Block>,
    claims: &mut BTreeMap<String, Facts>,
) -> Result<Vec<Block>, String> {
    let tool = adapter.tool();
    let relations = reported(adapter, batch.depth);
    for block in &mut blocks {
        let path = block.path.clone();
        let refuse = |why: &str| Err(format!("{path}: {why}"));
        let Some(claimed) = claims.remove(&path) else {
            return refuse("no answer for a requested file");
        };
        for edge in &claimed.edges {
            if !relations.contains(&edge.relation) {
                return refuse("a relation it does not declare at this depth");
            }
            if edge.target_path != path && !known.visible.contains(&edge.target_path) {
                return refuse("a target its context cannot see");
            }
            if edge.target != node_key(&edge.target_path) && !known.nodes.contains(&edge.target) {
                return refuse("a target nobody defines");
            }
            if let Some(origins) = known.origins
                && !shown(origins.get(&path).into_iter().flatten(), edge, &claimed)
            {
                return refuse("a link without its origin");
            }
        }
        let open = claimed.gaps.iter().filter_map(|gap| gap.relation);
        if !open
            .into_iter()
            .all(|relation| relations.contains(&relation))
        {
            return refuse("an open relation it does not declare at this depth");
        }
        let own = |analyzer: &str, version: &str| analyzer == tool.id && version == tool.version;
        if !(claimed.evidence.iter()).all(|e| own(&e.analyzer, &e.analyzer_version)) {
            return refuse("evidence of another analyzer");
        }
        let bytes = batch.sources[path.as_str()].bytes.as_deref();
        let lines = 1
            + (bytes.unwrap_or_default().iter())
                .filter(|byte| **byte == b'\n')
                .count();
        let placed = |span: &Span| {
            let (start, end) = (
                (span.start_line, span.start_column),
                (span.end_line, span.end_column),
            );
            start.0.min(start.1).min(end.1) >= 1 && start <= end && end.0 as usize <= lines
        };
        let spans = (claimed.evidence.iter().map(|evidence| &evidence.span))
            .chain(claimed.gaps.iter().filter_map(|gap| gap.span.as_ref()));
        if !spans.into_iter().all(placed) {
            return refuse("a site outside the file");
        }
        block.depth = Some(batch.depth);
        block.facts.nodes.extend(claimed.nodes);
        block.facts.nodes.sort_unstable();
        block.facts.gaps = sorted(claimed.gaps);
        // One order for equal answers: evidence first, then what points at it.
        let mut evidence = claimed.evidence.clone();
        evidence.sort_unstable();
        evidence.dedup();
        block.facts.edges = claimed.edges;
        for edge in &mut block.facts.edges {
            for at in &mut edge.evidence {
                let Some(item) = claimed.evidence.get(*at as usize) else {
                    return refuse("a link without its evidence");
                };
                *at = evidence.binary_search(item).expect("sorted from the same") as u32;
            }
            edge.evidence.sort_unstable();
            edge.evidence.dedup();
        }
        block.facts.edges.sort_unstable();
        block.facts.edges.dedup();
        block.facts.evidence = evidence;
        if let Err(why) = store::check_facts(block) {
            return refuse(why);
        }
    }
    Ok(blocks)
}

/// Whether one of `references` has the target of `edge`, at a place of its
/// evidence, as the candidate's own.
fn shown<'r>(
    mut references: impl Iterator<Item = &'r origin::Reference>,
    edge: &Edge,
    claimed: &Facts,
) -> bool {
    let at = |span: &Span| {
        let evidence = |at: &u32| claimed.evidence.get(*at as usize);
        (edge.evidence.iter().filter_map(evidence)).any(|known| known.span == *span)
    };
    references.any(|reference| {
        (&reference.source, reference.relation) == (&edge.source, edge.relation)
            && at(&reference.span)
            && (reference.alternatives.iter()).any(|known| {
                known.origin == Origin::Internal && known.target.as_ref() == Some(&edge.target)
            })
    })
}

#[cfg(test)]
mod tests;
