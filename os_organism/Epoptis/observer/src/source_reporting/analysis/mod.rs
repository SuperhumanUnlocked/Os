//! The source analysis: which source depends on which provider in one bound
//! candidate, and what is not known about it (BL-207 AP-3).
//!
//! [`run`] answers one request without an instance. The Guard here binds the
//! source ([`reader`]), decides what must be analyzed again, validates what an
//! adapter reports, and reconciles it with the installation's current facts
//! ([`store`], [`compare`]). Languages are external adapters' business. This
//! build binds none, so every language in scope is a stated gap: the result
//! then holds the files with their identities, never a claim about links.
//!
//! **Refresh.** A context is one language of the candidate. Its hash covers
//! every source of that language, the files that steer lookup, and the
//! versions of rules and adapter. While it, the assurance and the depth match,
//! facts are reused and nothing starts; otherwise the requested files of the
//! context are analyzed again as a whole.

pub mod contract;

mod compare;
mod reader;
pub mod store;

use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsStr;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Instant;

use self::compare::Reference;
use self::contract::{
    ANALYSIS_VERSION, AnalysisRequest, AnalysisResult, Assurance, Binding, Block, ContextCoverage,
    Coverage, DEFAULT_PROFILE, Delivery, Depth, Facts, Gap, GapCode, Node, NodeKind, Operation,
    Relation, Role, Settings, Span, Status, Stop, Tool, digest_of, within,
};
use self::reader::{Reader, SourceSnapshot, analyzable, is_lookup};
use self::store::{Analyzed, Current, Installation, Loaded, Payload, Rejection, Writer, node_key};
use super::classify::{Class, Label};
use super::contract::{Digest, RULES_VERSION, Repository, Request, RequestError, Target};
use super::git::Git;
use super::{ScanContext, SourceGuard, physical};
use crate::change::RootKey;
use crate::config::{inside, normalize};

/// The directory of the machine file, and the Observer's beside it: the
/// lane layout of `Invoke-Observer.ps1`.
const MACHINE_CONFIG_DIR: &str = "machine-config";
const OBSERVER_DIR: &str = "epoptis-observer";

/// What the caller vouches for. None of it comes from a request.
pub struct AnalysisContext {
    guard: SourceGuard,
    /// Where the installations keep their local state.
    machine_root: PathBuf,
    installation: RootKey,
    manifest: Option<PathBuf>,
    /// Set by the caller to end the operation without a result.
    cancelled: &'static AtomicBool,
}

impl AnalysisContext {
    /// `installation` is the one this process works for; `manifest` the
    /// owner's evidence for a worktree or staged source.
    pub fn new(
        repo_root: &OsStr,
        git_exe: &OsStr,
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
        Ok(Self {
            guard: SourceGuard::new(ScanContext::new(repo_root, git_exe, Some(machine_config))?),
            machine_root: machine_root.to_path_buf(),
            installation,
            manifest,
            cancelled,
        })
    }

    fn alive(&self) -> Result<(), Stop> {
        if self.cancelled.load(Ordering::SeqCst) {
            Err(Gap::new(GapCode::Cancelled, "cancelled by the caller").into())
        } else {
            Ok(())
        }
    }

    /// The store directory of the installation at `root`: fixed by the root,
    /// outside every configured one, and reached through no link.
    fn place(
        &self,
        root: &Path,
        roots: &[(RootKey, PathBuf)],
    ) -> Result<(PathBuf, Installation), Stop> {
        let refuse =
            |why: &str| Err(Gap::new(GapCode::StoreFailed, format!("store path: {why}")).into());
        let Some(key) = Installation::lane_key(&normalize(&root.to_string_lossy())) else {
            return refuse("no lane key");
        };
        let mut dir = self.machine_root.clone();
        let mut expected = physical(&self.machine_root);
        for part in [OBSERVER_DIR, &key, store::STRUCTURE_DIR] {
            dir.push(part);
            expected = format!("{expected}\\{part}");
            if dir.symlink_metadata().is_ok() && physical(&dir) != expected {
                return refuse("it leads elsewhere");
            }
        }
        if roots
            .iter()
            .any(|(_, root)| inside(&expected, &physical(root)))
        {
            return refuse("it lies inside a configured root");
        }
        Ok((
            dir,
            Installation {
                environment: self.installation.as_str().into(),
                key,
                repository: Repository::Os,
            },
        ))
    }
}

/// One external analyzer of one language, as this installation approved it.
/// Its answers are claims: the Guard validates each before it is a fact.
trait Adapter {
    fn tool(&self) -> Tool;
    /// The deepest level it can answer.
    fn depth(&self) -> Depth;
    /// Every relation it reports, sorted.
    fn relations(&self) -> Vec<Relation>;
    /// The facts of every target of `batch`, by path; or why there are none.
    fn observe(&self, batch: &Batch) -> Result<BTreeMap<String, Facts>, String>;
}

/// What one adapter run may see.
struct Batch<'a> {
    depth: Depth,
    /// Every source of the context with its bytes, targets and support alike.
    sources: BTreeMap<&'a str, Vec<u8>>,
    targets: BTreeSet<&'a str>,
}

/// Answer the one request on `input`. An error means nothing was read from
/// any source and nothing was written.
pub fn run(context: &AnalysisContext, input: impl Read) -> Result<AnalysisResult, RequestError> {
    answer(context, &AnalysisRequest::read(input)?, &[])
}

fn answer(
    context: &AnalysisContext,
    request: &AnalysisRequest,
    adapters: &[&dyn Adapter],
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
    let mut result = AnalysisResult::open(request);
    let operation = Operator {
        context,
        request,
        adapters,
        roots: &roots,
    };
    if let Err(stop) = operation.perform(&mut result) {
        // Nothing of an attempt that ended early is usable.
        let metrics = std::mem::take(&mut result.metrics);
        result = AnalysisResult::open(request);
        result.metrics = metrics;
        result.status = stop.status;
        result.gaps = stop.gaps;
    }
    result.metrics.elapsed_ms = started.elapsed().as_millis() as u64;
    Ok(result)
}

struct Operator<'a> {
    context: &'a AnalysisContext,
    request: &'a AnalysisRequest,
    adapters: &'a [&'a dyn Adapter],
    roots: &'a [(RootKey, PathBuf)],
}

/// The analyzed scope before it is compared with anything.
struct Outcome {
    binding: Binding,
    blocks: Vec<Block>,
    record: Analyzed,
}

impl Operator<'_> {
    fn perform(&self, result: &mut AnalysisResult) -> Result<(), Stop> {
        let context = self.context;
        context.alive()?;
        let root = self
            .roots
            .iter()
            .find(|(key, _)| *key == context.installation)
            .map(|(_, root)| root.as_path())
            .ok_or_else(|| Gap::new(GapCode::Source, "ROOT_INVALID"))?;
        let (dir, installation) = context.place(root, self.roots)?;
        // Taken before anything is read, and held until this returns.
        let writer = if self.request.publish {
            Some(Writer::open(&dir)?)
        } else {
            None
        };
        if let Some(writer) = &writer {
            result.metrics.recovery = writer.recovery.clone();
        }
        let (loaded, bytes) = store::read(&dir, &installation)
            .map_err(|error| Gap::new(GapCode::StoreFailed, format!("read: {error}")))?;
        result.metrics.reference = match &loaded {
            Loaded::Absent => "ABSENT",
            Loaded::Valid(_) => "VALID",
            Loaded::Rejected(Rejection::Damaged, _) => "DAMAGED",
            Loaded::Rejected(Rejection::Foreign, _) => "FOREIGN",
            Loaded::Rejected(Rejection::Incompatible, _) => "INCOMPATIBLE",
        };
        if let (Some(_), Loaded::Rejected(Rejection::Foreign, why)) = (&writer, &loaded) {
            // Another installation's facts are not this one's to replace.
            return Err(Gap::new(GapCode::ReferenceForeign, why).into());
        }

        let git = Git::new(&context.guard.context);
        let reader = Reader {
            guard: &context.guard,
            git: &git,
            installation: context.installation,
            root,
            manifest: context.manifest.as_deref(),
        };
        let reading = Instant::now();
        let snapshot = reader.snapshot(&self.request.source, &self.request.scope)?;
        result.metrics.snapshot_ms = reading.elapsed().as_millis() as u64;
        context.alive()?;

        let current = match &loaded {
            Loaded::Valid(current) => Some(current.as_ref()),
            _ => None,
        };
        match self.request.operation {
            Operation::Compare => {
                self.compare(result, &snapshot, &loaded)?;
                context.alive()?;
                snapshot.recheck()?;
            }
            Operation::Analyze => {
                let outcome = self.analyze(result, &snapshot, current)?;
                let ready = || {
                    context.alive()?;
                    snapshot.recheck()
                };
                self.deliver(result, &snapshot, current, &outcome)?;
                let next = writer.as_ref().map(|writer| {
                    let empty = Payload::empty(installation);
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
                        writer.publish(bytes.as_deref(), &next, ready)?;
                        result.metrics.published = true;
                    }
                    _ => ready()?,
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
        snapshot: &SourceSnapshot,
        loaded: &Loaded,
    ) -> Result<(), Stop> {
        let request = self.request;
        let binding = self.binding(snapshot);
        let blocks: Vec<Block> = self
            .sources(snapshot)
            .into_values()
            .flatten()
            .map(|path| bare(snapshot, path))
            .collect();
        let mut gaps = snapshot.gaps.clone();
        gaps.extend(self.unsupported(snapshot).1);
        match loaded {
            Loaded::Absent => gaps.push(Gap::new(GapCode::ReferenceMissing, "nothing analyzed")),
            Loaded::Rejected(rejection, why) => gaps.push(Gap::new(
                match rejection {
                    Rejection::Damaged => GapCode::ReferenceDamaged,
                    Rejection::Foreign => GapCode::ReferenceForeign,
                    Rejection::Incompatible => GapCode::ReferenceIncompatible,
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

    /// The facts of the requested scope, reused where nothing they depend on
    /// changed.
    fn analyze(
        &self,
        result: &mut AnalysisResult,
        snapshot: &SourceSnapshot,
        current: Option<&Current>,
    ) -> Result<Outcome, Stop> {
        let request = self.request;
        let binding = self.binding(snapshot);
        let mut gaps = snapshot.gaps.clone();
        let (unsupported, notes) = self.unsupported(snapshot);
        gaps.extend(notes);
        gaps.extend(self.empty_paths(snapshot, |_| false));
        let reference =
            current.map(|current| Reference::new(current, &request.scope, &request.profiles));

        let mut blocks = Vec::new();
        let mut contexts = Vec::new();
        for (language, paths) in self.sources(snapshot) {
            self.context.alive()?;
            let context = language.as_str();
            let bare: Vec<Block> = paths.iter().map(|path| bare(snapshot, path)).collect();
            let mut coverage = ContextCoverage {
                context: context.into(),
                profile: DEFAULT_PROFILE.into(),
                achieved: None,
                analyzed: 0,
                files: paths.len() as u64,
                relations: Vec::new(),
                requested: request.depth,
            };
            let Some(adapter) = self.adapter(language) else {
                gaps.push(Gap::new(GapCode::AdapterMissing, "no adapter is bound").of(context));
                blocks.extend(bare);
                contexts.push(coverage);
                continue;
            };
            let depth = request.depth.min(adapter.depth());
            if depth < request.depth {
                gaps.push(
                    Gap::new(
                        GapCode::UnsupportedDepth,
                        format!("the adapter answers up to {depth:?}"),
                    )
                    .of(context),
                );
            }
            let reused = reference
                .as_ref()
                .zip(current)
                .and_then(|(known, current)| reusable(known, current, &binding, &bare, depth));
            let found = match reused {
                Some(found) => {
                    result.metrics.reused_blocks += found.len() as u64;
                    Ok(found)
                }
                None => {
                    result.metrics.adapter_starts += 1;
                    let batch = batch(snapshot, language, depth, &paths)?;
                    let claims = adapter.observe(&batch);
                    self.context.alive()?;
                    claims.and_then(|claims| {
                        validated(snapshot, adapter, &batch, bare.clone(), claims)
                    })
                }
            };
            match found {
                Ok(found) => {
                    coverage.achieved = Some(depth);
                    coverage.analyzed = found.len() as u64;
                    coverage.relations = adapter.relations();
                    blocks.extend(found);
                }
                Err(why) => {
                    let mut gap = Gap::new(GapCode::AdapterFailed, why).of(context);
                    gap.analyzer = Some(adapter.tool().id);
                    gaps.push(gap);
                    blocks.extend(bare);
                }
            }
            contexts.push(coverage);
        }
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
                contexts,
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
        if let Some(current) = current {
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

    /// The stored analysis of exactly this scope.
    fn record<'c>(&self, current: &'c Current) -> Option<&'c Analyzed> {
        let request = self.request;
        current
            .payload
            .scopes
            .iter()
            .find(|known| known.answers(&request.scope, &request.profiles, request.depth))
    }

    fn adapter(&self, language: Label) -> Option<&dyn Adapter> {
        self.adapters
            .iter()
            .copied()
            .find(|adapter| adapter.tool().language == language)
    }

    /// The analyzable files of the scope by language, if the one profile this
    /// version has is asked for.
    fn sources<'s>(&self, snapshot: &'s SourceSnapshot) -> BTreeMap<Label, Vec<&'s str>> {
        let mut sources: BTreeMap<Label, Vec<&str>> = BTreeMap::new();
        if !self
            .request
            .profiles
            .iter()
            .any(|name| name == DEFAULT_PROFILE)
        {
            return sources;
        }
        for (path, file) in &snapshot.files {
            if let Some(language) = file.language()
                && self.request.scope.holds(path)
            {
                sources.entry(language).or_default().push(path);
            }
        }
        sources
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

    /// The candidate with the hash of every context it has sources for.
    fn binding(&self, snapshot: &SourceSnapshot) -> Binding {
        let mut tools: Vec<Tool> = self.adapters.iter().map(|adapter| adapter.tool()).collect();
        tools.sort_unstable();
        let languages: BTreeSet<Label> = snapshot
            .files
            .values()
            .filter_map(|file| file.language())
            .collect();
        let contexts = languages
            .into_iter()
            .map(|language| {
                let inputs: Vec<_> = snapshot
                    .files
                    .iter()
                    .filter(|(path, file)| file.language() == Some(language) || is_lookup(path))
                    .map(|(path, file)| (path, &file.mode, &file.content, file.domain))
                    .collect();
                let tool = tools.iter().find(|tool| tool.language == language);
                let hash: Digest = digest_of(&(
                    (ANALYSIS_VERSION, RULES_VERSION),
                    Repository::Os,
                    language,
                    DEFAULT_PROFILE,
                    tool,
                    inputs,
                ));
                (language.as_str().to_string(), hash)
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
fn bare(snapshot: &SourceSnapshot, path: &str) -> Block {
    let file = &snapshot.files[path];
    let language = file.label.expect("only sources of a language have blocks");
    Block {
        path: path.into(),
        context: language.as_str().into(),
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
        language,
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

/// The stored blocks for `wanted`, when every one still holds: same file, same
/// context, a depth asked for, and a source as good as the request's.
fn reusable(
    known: &Reference,
    current: &Current,
    binding: &Binding,
    wanted: &[Block],
    depth: Depth,
) -> Option<Vec<Block>> {
    wanted
        .iter()
        .map(|block| {
            let stored = known.block(&block.key())?;
            let old = &stored.block;
            let same = (&old.content, &old.mode, old.domain, old.role)
                == (&block.content, &block.mode, block.domain, block.role);
            let context = &block.context;
            let bound = current.binding(stored);
            let holds = same
                && old.depth == Some(depth)
                && bound.contexts.get(context) == binding.contexts.get(context)
                && (current.assurance(stored) == Assurance::Stable
                    || binding.candidate.assurance == Assurance::Provisional);
            holds.then(|| old.clone())
        })
        .collect()
}

fn batch<'s>(
    snapshot: &'s SourceSnapshot,
    language: Label,
    depth: Depth,
    targets: &[&'s str],
) -> Result<Batch<'s>, Stop> {
    let sources = snapshot
        .files
        .iter()
        .filter(|(_, file)| file.language() == Some(language))
        .map(|(path, _)| Ok((path.as_str(), snapshot.bytes(path)?)))
        .collect::<Result<_, Stop>>()?;
    Ok(Batch {
        depth,
        sources,
        targets: targets.iter().copied().collect(),
    })
}

/// The claims of `adapter` as facts of `blocks`, or why none of them counts.
fn validated(
    snapshot: &SourceSnapshot,
    adapter: &dyn Adapter,
    batch: &Batch,
    mut blocks: Vec<Block>,
    mut claims: BTreeMap<String, Facts>,
) -> Result<Vec<Block>, String> {
    let tool = adapter.tool();
    let relations = adapter.relations();
    let asked = |path: &&String| !batch.targets.contains(path.as_str());
    if let Some(path) = claims.keys().find(asked) {
        return Err(format!("{path}: an answer for a file not asked for"));
    }
    for block in &mut blocks {
        let path = block.path.clone();
        let refuse = |why: &str| Err(format!("{path}: {why}"));
        let Some(claimed) = claims.remove(&path) else {
            return refuse("no answer for a requested file");
        };
        for edge in &claimed.edges {
            if !relations.contains(&edge.relation) {
                return refuse("a relation the adapter does not declare");
            }
            if !snapshot.files.contains_key(&edge.target_path) {
                return refuse("a target outside the candidate");
            }
        }
        let own = |analyzer: &str, version: &str| analyzer == tool.id && version == tool.version;
        if !(claimed.evidence.iter()).all(|e| own(&e.analyzer, &e.analyzer_version)) {
            return refuse("evidence of another analyzer");
        }
        let lines = 1 + batch.sources[path.as_str()]
            .iter()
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

#[cfg(test)]
mod tests;
