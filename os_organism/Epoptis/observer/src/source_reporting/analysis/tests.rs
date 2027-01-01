//! The analysis over temporary Git repositories and private machine
//! directories. Observations are injected where an adapter's claims enter the
//! Guard; no production path can.

use std::cell::{Cell, RefCell};
use std::io::{BufRead as _, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::Ordering;
use std::sync::mpsc;
use std::time::Duration;

use serde_json::{Value, json};

use super::contract::{Assurance, Change, ChangeKind, Confidence, Content, Evidence, SourceKind};
use super::store::{CURRENT_FILE, Current};
use super::*;
use crate::source_reporting::evidence::{blob_id, sha256};
use crate::source_reporting::tests::{Rig, git_exe};

const INIT: &str = "os_organism/__init__.py";
const CONSUMER: &str = "app/consumer.py";
const PROVIDER: &str = "app/provider.py";
const FILES: &[(&str, &str)] = &[
    ("README.md", "fixture\n"),
    (CONSUMER, "import provider as p\n\nprint(p.VALUE)\n"),
    (PROVIDER, "VALUE = 1\n"),
    (INIT, ""),
];

static NEVER: AtomicBool = AtomicBool::new(false);

// --- the injected adapter ---------------------------------------------------

/// A stand-in for a Python adapter: `import <name> [as <x>]` is a link to the
/// one `<name>.py` its context can find beside the importer or at a root (of a
/// launched one at the first root that has it), or an unresolved site.
struct Imports<'a> {
    starts: Cell<u32>,
    /// What the last run was asked for.
    asked: RefCell<Vec<String>>,
    depth: Depth,
    version: &'static str,
    /// Runs while the analysis is open.
    during: &'a dyn Fn(),
    /// Falsifies the claims.
    twist: fn(&mut BTreeMap<String, Facts>),
}

impl Default for Imports<'_> {
    fn default() -> Self {
        Self {
            starts: Cell::new(0),
            asked: RefCell::default(),
            depth: Depth::L2,
            version: "1",
            during: &|| {},
            twist: |_| {},
        }
    }
}

impl Adapter for Imports<'_> {
    fn tool(&self) -> Tool {
        Tool {
            id: "fixture-imports".into(),
            identity: sha256(b"fixture").unwrap(),
            language: Label::Python,
            version: self.version.into(),
        }
    }

    fn depth(&self) -> Depth {
        self.depth
    }

    fn relations(&self) -> Vec<Relation> {
        vec![Relation::Imports]
    }

    fn observe(&self, batch: &Batch) -> Observation {
        self.starts.set(self.starts.get() + 1);
        *self.asked.borrow_mut() = batch.targets.keys().map(|p| p.to_string()).collect();
        let mut claims = BTreeMap::new();
        for (path, context) in &batch.targets {
            let given = &batch.sources[path];
            let text = String::from_utf8(given.bytes.clone().unwrap()).unwrap();
            let beside = path.rsplit_once('/').map_or("", |(directory, _)| directory);
            let mut facts = Facts::default();
            for (at, line) in text.lines().enumerate() {
                let Some(rest) = line.strip_prefix("import ") else {
                    continue;
                };
                let name = rest.split_whitespace().next().unwrap();
                let mut from: Vec<&str> = context.roots.iter().map(String::as_str).collect();
                if context.rule == contexts::Rule::Project && !from.contains(&beside) {
                    from.push(beside);
                }
                let mut found: Vec<String> = (from.iter())
                    .map(|root| format!("{root}/{name}.py").trim_start_matches('/').into())
                    .filter(|path: &String| {
                        (batch.sources.get(path.as_str()))
                            .is_some_and(|known| known.namespace == Some(context.namespace()))
                    })
                    .collect();
                if context.rule == contexts::Rule::Launch {
                    found.truncate(1);
                }
                let span = Span {
                    start_line: at as u32 + 1,
                    start_column: 1,
                    end_line: at as u32 + 1,
                    end_column: line.len() as u32 + 1,
                };
                let [target] = &found[..] else {
                    let mut gap = Gap::new(GapCode::Unresolved, "no such module").at(path);
                    gap.candidates = found;
                    gap.expression = Some(line.into());
                    gap.relation = Some(Relation::Imports);
                    gap.span = Some(span);
                    facts.gaps.push(gap);
                    continue;
                };
                facts.edges.push(Edge {
                    source: node_key(path),
                    relation: Relation::Imports,
                    target: node_key(target),
                    target_path: target.clone(),
                    conditions: Vec::new(),
                    expression: line.into(),
                    evidence: vec![facts.evidence.len() as u32],
                });
                facts.evidence.push(Evidence {
                    span,
                    analyzer: "fixture-imports".into(),
                    analyzer_version: self.version.into(),
                    confidence: Confidence::Exact,
                    method: "line".into(),
                });
            }
            claims.insert(path.to_string(), facts);
        }
        (self.twist)(&mut claims);
        (self.during)();
        Observation {
            claims: Ok(claims),
            origins: None,
            defined: BTreeSet::new(),
            started: true,
            run: None,
        }
    }
}

// --- the installation -------------------------------------------------------

/// A repository whose main worktree is Lane 1, and a machine directory.
struct Lab {
    rig: Rig,
    lane_2: Option<PathBuf>,
}

impl Lab {
    fn new(files: &[(&str, &str)]) -> Self {
        Self {
            rig: Rig::new(files),
            lane_2: None,
        }
    }

    fn head(&self) -> String {
        self.rig.git(&["rev-parse", "HEAD"])
    }

    fn owner_file(&self) -> PathBuf {
        self.rig.base.path().join("owner.json")
    }

    fn context(&self, installation: &str, cancelled: &'static AtomicBool) -> AnalysisContext {
        let directory = self.rig.base.path().join("Local").join("machine-config");
        std::fs::create_dir_all(&directory).unwrap();
        let config = directory.join("observer.local.json");
        let document = json!({"roots": {"production": null, "lane_1": self.rig.main,
                                        "lane_2": self.lane_2}});
        std::fs::write(&config, document.to_string()).unwrap();
        AnalysisContext::new(
            Some((self.rig.main.as_os_str(), git_exe().as_os_str())),
            &config,
            installation,
            Some(self.owner_file()),
            cancelled,
        )
        .unwrap()
    }

    /// The answer of the installation the request names.
    fn ask(&self, request: &Value, adapter: &Imports) -> AnalysisResult {
        self.ask_until(request, adapter, &NEVER)
    }

    fn ask_until(
        &self,
        request: &Value,
        adapter: &Imports,
        cancelled: &'static AtomicBool,
    ) -> AnalysisResult {
        let context = self.context(request["environment"].as_str().unwrap(), cancelled);
        let request = AnalysisRequest::parse(request.to_string().as_bytes()).unwrap();
        answer(&context, &request, Some(&[adapter])).unwrap()
    }

    fn installation(&self, key: &str) -> Installation {
        let root = match key {
            "lane_1" => &self.rig.main,
            _ => self.lane_2.as_ref().unwrap(),
        };
        Installation {
            environment: key.into(),
            key: Installation::lane_key(&normalize(&root.to_string_lossy())).unwrap(),
            repository: Repository::Os,
        }
    }

    fn structure(&self, key: &str) -> PathBuf {
        let local = self.rig.base.path().join("Local").join("epoptis-observer");
        local.join(self.installation(key).key).join("structure")
    }

    fn stored(&self) -> Option<Vec<u8>> {
        std::fs::read(self.structure("lane_1").join(CURRENT_FILE)).ok()
    }

    fn current(&self, key: &str) -> Current {
        match store::read(&self.structure(key), &self.installation(key)).unwrap() {
            (Loaded::Valid(current), _) => *current,
            (other, _) => panic!("{other:?}"),
        }
    }

    /// Write the owner's evidence and return the source that names it.
    fn owned(&self, kind: &str, parts: Value) -> Value {
        let mut manifest = json!({
            "schema_version": 1, "kind": kind, "repository": "Os", "environment": "lane_1",
            "root": self.rig.main, "base": self.head(), "candidate": digest("owner"),
        });
        let mut source = json!({"kind": kind, "base": self.head(), "candidate": digest("owner")});
        if kind == "staged" {
            manifest["target"] = self.head().into();
            source["target"] = self.head().into();
        }
        merge(&mut manifest, parts);
        std::fs::write(self.owner_file(), manifest.to_string()).unwrap();
        source["manifest"] = digest(&manifest.to_string()).into();
        source
    }
}

fn merge(into: &mut Value, parts: Value) {
    let Value::Object(parts) = parts else {
        panic!("{parts}")
    };
    into.as_object_mut().unwrap().extend(parts);
}

fn digest(text: &str) -> String {
    sha256(text.as_bytes()).unwrap().as_str().into()
}

fn oid(text: &str) -> String {
    blob_id(text.as_bytes()).unwrap().as_str().into()
}

/// A working file as its owner lists it.
fn raw(path: &str, text: &str, area: &str) -> Value {
    json!({"path": path, "mode": "100644", "content": {"sha256": digest(text)},
           "size": text.len(), "area": area})
}

/// A resolved index entry.
fn staged(path: &str, text: &str) -> Value {
    json!({"path": path, "mode": "100644", "content": {"blob": oid(text)},
           "size": text.len(), "stage": 0})
}

fn changed(kind: &str, file: Value) -> Value {
    let mut change = file;
    change["kind"] = kind.into();
    change
}

fn analyze(source: Value, parts: Value) -> Value {
    let mut request = json!({
        "schema_version": 1, "request_id": "r-1", "repository": "Os", "environment": "lane_1",
        "source": source, "operation": "ANALYZE", "scope": {"kind": "all"}, "depth": "L2",
        "profiles": ["default"],
    });
    merge(&mut request, parts);
    request
}

fn commit(id: &str) -> Value {
    json!({"kind": "commit", "commit": id})
}

fn codes(result: &AnalysisResult) -> Vec<GapCode> {
    result.gaps.iter().map(|gap| gap.code).collect()
}

fn blocks(result: &AnalysisResult) -> &[Block] {
    result.blocks.as_deref().unwrap()
}

fn paths(blocks: &[Block]) -> Vec<&str> {
    blocks.iter().map(|block| block.path.as_str()).collect()
}

fn block<'r>(result: &'r AnalysisResult, path: &str) -> &'r Block {
    blocks(result)
        .iter()
        .find(|block| block.path == path)
        .unwrap()
}

/// `KIND path` of every change.
fn kinds(changes: &[Change]) -> Vec<(ChangeKind, Option<&str>)> {
    changes
        .iter()
        .map(|change| (change.kind, change.path.as_deref()))
        .collect()
}

// --- contract ---------------------------------------------------------------

/// Only the closed v1 object is a request, and every combination C2c excludes
/// is refused before a source is read.
#[test]
fn a_request_outside_the_analysis_contract_is_refused() {
    let id = "1".repeat(40);
    let valid = analyze(commit(&id), json!({}));
    let parsed = AnalysisRequest::parse(valid.to_string().as_bytes()).unwrap();
    assert!(parsed.publish);
    assert_eq!((parsed.delivery, parsed.base_id), (None, None));
    let quiet = analyze(commit(&id), json!({"publish": false, "delivery": "FULL"}));
    assert!(
        !AnalysisRequest::parse(quiet.to_string().as_bytes())
            .unwrap()
            .publish
    );
    let ranged = json!({"kind": "commit", "commit": id, "base": id, "target": "lane_1"});
    let quiet = analyze(ranged, json!({"publish": false}));
    assert!(
        AnalysisRequest::parse(quiet.to_string().as_bytes()).is_ok(),
        "a source base"
    );

    let base = digest("base");
    let sealed = json!({"kind": "release", "commit": id, "candidate": base, "manifest": base});
    let production = json!({"environment": "production", "source": sealed});
    assert!(
        AnalysisRequest::parse(
            analyze(sealed.clone(), production.clone())
                .to_string()
                .as_bytes()
        )
        .is_ok(),
        "a release source"
    );
    // A staged result is the caller's alone, and only a stated one.
    let in_index = json!({"kind": "staged", "base": id, "candidate": base, "manifest": base,
                          "target": id});
    for (parts, accepted) in [
        (json!({"publish": false}), true),
        (json!({"operation": "COMPARE"}), true),
        (json!({"publish": true}), false),
        (json!({"publish": null}), false),
        (json!({}), false),
    ] {
        let request = analyze(in_index.clone(), parts);
        let parsed = AnalysisRequest::parse(request.to_string().as_bytes());
        assert_eq!(parsed.is_ok(), accepted, "{request}");
    }
    let owned = json!({"kind": "worktree", "base": id, "candidate": base, "manifest": base});
    let without = |source: &Value, key: &str| {
        let mut source = source.clone();
        source.as_object_mut().unwrap().remove(key);
        json!({"source": source})
    };
    for (name, parts) in [
        ("version", json!({"schema_version": 2})),
        ("unknown field", json!({"store": "D:\\x"})),
        ("request id", json!({"request_id": "a b"})),
        ("unknown environment", json!({"environment": "lane_3"})),
        ("production", json!({"environment": "production"})),
        ("DevInfra", json!({"repository": "Os-DevInfra"})),
        ("depth", json!({"depth": "L5"})),
        ("no profile", json!({"profiles": []})),
        ("repeated profile", json!({"profiles": ["a", "a"]})),
        (
            "empty scope",
            json!({"scope": {"kind": "paths", "paths": []}}),
        ),
        (
            "all with paths",
            json!({"scope": {"kind": "all", "paths": ["a"]}}),
        ),
        (
            "escape",
            json!({"scope": {"kind": "paths", "paths": ["../a"]}}),
        ),
        (
            "absolute",
            json!({"scope": {"kind": "paths", "paths": ["C:/a"]}}),
        ),
        (
            "nested",
            json!({"scope": {"kind": "paths", "paths": ["a/", "a/b"]}}),
        ),
        (
            "COMPARE with FULL",
            json!({"operation": "COMPARE", "delivery": "FULL"}),
        ),
        (
            "COMPARE with DELTA",
            json!({"operation": "COMPARE", "delivery": "DELTA"}),
        ),
        (
            "COMPARE with publish",
            json!({"operation": "COMPARE", "publish": false}),
        ),
        (
            "quiet DELTA",
            json!({"publish": false, "delivery": "DELTA"}),
        ),
        ("quiet base_id", json!({"publish": false, "base_id": base})),
        ("a lane's release", json!({ "source": sealed })),
        (
            "a release with a base",
            json!({"environment": "production", "source": {"kind": "release", "commit": id,
                   "candidate": base, "manifest": base, "base": id}}),
        ),
        (
            "a release without evidence",
            json!({"environment": "production", "source": {"kind": "release", "commit": id,
                   "candidate": base}}),
        ),
        ("export", json!({"source": {"kind": "export"}})),
        ("a lone fingerprint", without(&owned, "manifest")),
        ("no candidate", without(&owned, "candidate")),
        ("no base", without(&owned, "base")),
        (
            "staged without target",
            json!({"source": {"kind": "staged", "base": id,
            "candidate": base, "manifest": base}}),
        ),
        (
            "commit with a candidate",
            json!({"source": {"kind": "commit", "commit": id,
            "candidate": base}}),
        ),
        ("symbolic commit", json!({"source": commit("HEAD")})),
    ] {
        let mut request = valid.clone();
        merge(&mut request, parts);
        assert!(
            AnalysisRequest::parse(request.to_string().as_bytes()).is_err(),
            "{name}: {request}"
        );
    }
    let text = valid.to_string();
    for (name, from, to) in [
        ("repeated", "{", r#"{"depth":"L2","#),
        ("escaped alias", "{", r#"{"\u0064epth":"L2","#),
        (
            "repeated inside",
            r#"{"commit""#,
            r#"{"kind":"commit","commit""#,
        ),
        ("trailing", "}", "}{}"),
    ] {
        let text = match name {
            "trailing" => format!("{text}{{}}"),
            _ => text.replacen(from, to, 1),
        };
        assert_ne!(text, valid.to_string(), "{name}");
        assert!(AnalysisRequest::parse(text.as_bytes()).is_err(), "{name}");
    }
    let padded = format!("{text}{}", " ".repeat(8 << 20));
    assert!(AnalysisRequest::read(padded.as_bytes()).is_err());

    // The request cannot choose another installation than the caller's.
    let lab = Lab::new(FILES);
    let request = AnalysisRequest::parse(text.as_bytes()).unwrap();
    let context = lab.context("lane_2", &NEVER);
    assert!(answer(&context, &request, None).is_err());
}

/// The store follows from the machine directory and the installation's root.
#[test]
fn the_trusted_binding_is_checked_before_any_request() {
    let lab = Lab::new(FILES);
    let git = git_exe();
    let repository = Some((lab.rig.main.as_os_str(), git.as_os_str()));
    let with = |repository, config: &Path, installation: &str| {
        AnalysisContext::new(repository, config, installation, None, &NEVER).is_ok()
    };
    let new = |config: &Path, installation: &str| with(repository, config, installation);
    lab.context("lane_1", &NEVER);
    let config = lab
        .rig
        .base
        .path()
        .join("Local/machine-config/observer.local.json");
    assert!(new(&config, "lane_1"));
    assert!(!new(&config, "lane-1"));
    // Production has no Git context, and a lane nothing else.
    assert!(with(None, &config, "production"));
    assert!(!new(&config, "production"));
    assert!(!with(None, &config, "lane_1"));
    assert!(!new(
        Path::new("machine-config/observer.local.json"),
        "lane_1"
    ));
    assert!(!new(
        &lab.rig.base.path().join("observer.local.json"),
        "lane_1"
    ));

    // A store that a junction leads elsewhere is refused.
    let elsewhere = lab.rig.base.path().join("elsewhere");
    std::fs::create_dir_all(&elsewhere).unwrap();
    let link = lab.rig.base.path().join("Local").join("epoptis-observer");
    let made = Command::new("cmd")
        .args(["/d", "/c", "mklink", "/J"])
        .args([&link, &elsewhere])
        .stdout(Stdio::null())
        .status()
        .unwrap();
    assert!(made.success());
    let result = lab.ask(
        &analyze(commit(&lab.head()), json!({})),
        &Imports::default(),
    );
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Failed, vec![GapCode::StoreFailed])
    );
    assert_eq!(std::fs::read_dir(&elsewhere).unwrap().count(), 0);
}

// --- Delta · 3a -------------------------------------------------------------

/// The import and its reverse, from the request to the reopened store; equal
/// inputs are equal bytes, whatever order an adapter answers in.
#[test]
fn an_import_and_its_reverse_are_published_and_read_back() {
    let lab = Lab::new(FILES);
    let request = analyze(commit(&lab.head()), json!({}));
    let result = lab.ask(&request, &Imports::default());
    assert_eq!(result.status, Status::Complete, "{result:?}");
    assert_eq!(
        result.delivery,
        Some(Delivery::Full),
        "nothing to be a delta of"
    );
    assert_eq!(result.base_id, None);
    assert!(result.metrics.published);
    assert_eq!(result.metrics.adapter_starts, 1);
    assert_eq!(paths(blocks(&result)), [CONSUMER, PROVIDER, INIT]);
    let edges = &block(&result, CONSUMER).facts.edges;
    assert_eq!(edges.len(), 1);
    assert_eq!(
        (edges[0].relation, edges[0].target_path.as_str()),
        (Relation::Imports, PROVIDER)
    );
    let coverage = &result.coverage.as_ref().unwrap().contexts[0];
    assert_eq!((coverage.files, coverage.analyzed), (3, 3));
    assert_eq!(coverage.relations, [Relation::Imports]);
    let candidate = &result.identity.binding.as_ref().unwrap().candidate;
    assert_eq!(
        (candidate.kind, candidate.assurance),
        (SourceKind::Commit, Assurance::Stable)
    );

    let current = lab.current("lane_1");
    assert_eq!(
        current.consumers("Python", PROVIDER).collect::<Vec<_>>(),
        [CONSUMER]
    );
    assert_eq!(current.consumers("Python", CONSUMER).count(), 0);
    assert!(current.providers("Python", CONSUMER).iter().eq([&PROVIDER]));
    assert!(current.providers("Python", PROVIDER).is_empty());

    // Rebuilt from nothing, by an adapter that repeats and reorders itself.
    let bytes = lab.stored().unwrap();
    std::fs::remove_dir_all(lab.structure("lane_1")).unwrap();
    let shuffled = Imports {
        twist: |claims| {
            let facts = claims.get_mut(CONSUMER).unwrap();
            facts.evidence.push(facts.evidence[0].clone());
            let mut again = facts.edges[0].clone();
            again.evidence = vec![1, 0];
            facts.edges.insert(0, again);
        },
        ..Imports::default()
    };
    let again = lab.ask(&request, &shuffled);
    assert_eq!(again.result_id, result.result_id);
    assert!(lab.stored().unwrap() == bytes, "another spelling");
}

/// The same request again starts and writes nothing. A commit that changes no
/// file rebinds the facts with an empty delta.
#[test]
fn a_repeat_writes_nothing_and_a_new_commit_only_rebinds() {
    let lab = Lab::new(FILES);
    let adapter = Imports::default();
    let first = lab.ask(&analyze(commit(&lab.head()), json!({})), &adapter);
    let bytes = lab.stored();
    let again = lab.ask(&analyze(commit(&lab.head()), json!({})), &adapter);
    assert_eq!(adapter.starts.get(), 1);
    assert_eq!(again.metrics.reused_blocks, 3);
    assert!(!again.metrics.published);
    assert!(lab.stored() == bytes);
    assert_eq!(again.delivery, Some(Delivery::Delta));
    assert_eq!(
        (&again.base_id, &again.result_id),
        (&first.result_id, &first.result_id)
    );
    assert!(blocks(&again).is_empty() && again.changes.is_empty());

    let commit_2 = lab.rig.commit(&[]);
    let rebound = lab.ask(&analyze(commit(&commit_2), json!({})), &adapter);
    assert_eq!(adapter.starts.get(), 1);
    assert_eq!(rebound.status, Status::Complete);
    assert!(rebound.metrics.published);
    assert_eq!(rebound.base_id, first.result_id);
    assert_ne!(rebound.result_id, first.result_id);
    assert!(blocks(&rebound).is_empty() && rebound.changes.is_empty());
    let payload = lab.current("lane_1").payload;
    assert_eq!(payload.bindings.len(), 1, "the old binding is no history");
    assert_eq!(payload.scopes[0].result_id, rebound.result_id);
}

/// A delta on its base is the independent analysis of the same input from an
/// empty store. Without the right base the answer is full.
#[test]
fn a_delta_applied_to_its_base_is_a_fresh_analysis() {
    let lab = Lab::new(FILES);
    let adapter = Imports::default();
    let first = lab.ask(&analyze(commit(&lab.head()), json!({})), &adapter);
    std::fs::remove_file(lab.rig.main.join(PROVIDER)).unwrap();
    let next = lab.rig.commit(&[
        (CONSUMER, "import nearer\nimport provider as p\n"),
        ("app/nearer.py", ""),
    ]);
    let delta = lab.ask(
        &analyze(commit(&next), json!({"base_id": first.result_id})),
        &adapter,
    );
    assert_eq!(delta.delivery, Some(Delivery::Delta));
    assert_eq!(delta.status, Status::Partial, "an import is unresolved now");
    assert_eq!(paths(blocks(&delta)), [CONSUMER, "app/nearer.py"]);
    assert_eq!(
        kinds(&delta.changes),
        [
            (ChangeKind::Context, None),
            (ChangeKind::Changed, Some(CONSUMER)),
            (ChangeKind::Added, Some("app/nearer.py")),
            (ChangeKind::Removed, Some(PROVIDER)),
        ]
    );
    let removed = &delta.changes[3];
    assert_eq!(removed.consumers, [CONSUMER], "the old reach of a removal");
    let held: Vec<&Block> = blocks(&first).iter().collect();
    let applied = compare::apply(&held, blocks(&delta), &delta.changes);

    // A mismatched base is no base; the facts are reused all the same.
    let full = lab.ask(
        &analyze(commit(&next), json!({"base_id": first.result_id})),
        &adapter,
    );
    assert_eq!(
        (full.delivery, &full.base_id),
        (Some(Delivery::Full), &None)
    );
    assert_eq!(adapter.starts.get(), 2);
    assert_eq!(blocks(&full), applied);
    let asked = lab.ask(
        &analyze(commit(&next), json!({"delivery": "FULL"})),
        &adapter,
    );
    assert_eq!(blocks(&asked), applied);

    std::fs::remove_dir_all(lab.structure("lane_1")).unwrap();
    let fresh = lab.ask(&analyze(commit(&next), json!({})), &adapter);
    assert_eq!(adapter.starts.get(), 3);
    assert_eq!(blocks(&fresh), applied);
    assert_eq!(fresh.result_id, delta.result_id);
}

/// COMPARE names what changed and who used it, starts nothing and writes
/// nothing; what it cannot refer to is a gap.
#[test]
fn a_comparison_reads_identities_and_never_writes() {
    let lab = Lab::new(FILES);
    let adapter = Imports::default();
    let compare = |id: &str, parts: Value| {
        let mut request = analyze(commit(id), json!({"operation": "COMPARE"}));
        merge(&mut request, parts);
        lab.ask(&request, &adapter)
    };
    let head = lab.head();
    let missing = compare(&head, json!({}));
    assert_eq!(missing.status, Status::Partial);
    assert_eq!(codes(&missing), [GapCode::ReferenceMissing]);
    assert!(!lab.structure("lane_1").exists());

    let first = lab.ask(&analyze(commit(&head), json!({})), &adapter);
    let bytes = lab.stored();
    let same = compare(&head, json!({"base_id": first.result_id}));
    assert_eq!((same.status, same.changes.len()), (Status::Complete, 0));
    assert_eq!((&same.base_id, &same.result_id), (&first.result_id, &None));
    assert!(
        same.blocks.is_none() && same.coverage.is_none(),
        "no claim of analysis"
    );

    lab.rig.git(&["mv", CONSUMER, "app/moved.py"]);
    let next = lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    let found = compare(&next, json!({}));
    assert_eq!(found.status, Status::Complete);
    assert_eq!(
        kinds(&found.changes),
        [
            (ChangeKind::Context, None),
            (ChangeKind::Removed, Some(CONSUMER)),
            (ChangeKind::Added, Some("app/moved.py")),
            (ChangeKind::Changed, Some(PROVIDER)),
        ]
    );
    let provider = &found.changes[3];
    assert_eq!(provider.consumers, [CONSUMER]);
    assert!(provider.consumers_complete);
    assert!(
        !found.changes[2].consumers_complete,
        "nobody knows a new path's users"
    );
    let wrong = compare(&next, json!({"base_id": digest("other")}));
    assert_eq!(codes(&wrong), [GapCode::ReferenceMismatch]);
    assert!(wrong.changes.is_empty());
    assert_eq!(adapter.starts.get(), 1);
    assert!(lab.stored() == bytes);
}

/// Every document that is not whole, current and this installation's own is
/// refused; a publisher rebuilds it from the source, except a foreign one
/// and a later build's (`a_newer_store_is_never_overwritten`).
#[test]
fn an_unusable_store_is_refused_and_rebuilt_from_the_source() {
    let lab = Lab::new(FILES);
    let adapter = Imports::default();
    let request = analyze(commit(&lab.head()), json!({}));
    let first = lab.ask(&request, &adapter);
    let good = String::from_utf8(lab.stored().unwrap()).unwrap();
    let file = lab.structure("lane_1").join(CURRENT_FILE);
    let resealed = |change: fn(&mut Payload)| {
        let mut payload = lab.current("lane_1").payload;
        change(&mut payload);
        String::from_utf8(store::encode(&payload)).unwrap()
    };
    let corrupted = good.replacen("import provider as p", "import provider as q", 1);
    assert_eq!(corrupted.len(), good.len());
    assert!(serde_json::from_str::<Value>(&corrupted).is_ok());
    assert_ne!(corrupted, good);
    let damaged = GapCode::ReferenceDamaged;
    for (name, text, code) in [
        ("truncated", good[..good.len() / 2].to_string(), damaged),
        ("empty", String::new(), damaged),
        ("stale checksum", corrupted, damaged),
        ("spelling", format!("{good}\n"), damaged),
        (
            "unknown field",
            good.replacen(r#"{"payload""#, r#"{"more":1,"payload""#, 1),
            damaged,
        ),
        (
            "link without evidence",
            resealed(|p| p.blocks[0].block.facts.evidence.clear()),
            damaged,
        ),
        (
            "facts of another result",
            resealed(|p| p.blocks[0].block.depth = Some(Depth::L1)),
            damaged,
        ),
        ("lost binding", resealed(|p| p.bindings.clear()), damaged),
        ("unsorted", resealed(|p| p.blocks.reverse()), damaged),
        (
            "a later version further in",
            r#"{"payload":{"schema_version":9},"schema_version":1}"#.to_string(),
            damaged,
        ),
        (
            "an older version",
            good.replacen(
                r#""schema_version":1,"sha256""#,
                r#""schema_version":0,"sha256""#,
                1,
            ),
            GapCode::ReferenceIncompatible,
        ),
        (
            "an older version of other fields",
            r#"{"facts":[],"schema_version":0}"#.to_string(),
            GapCode::ReferenceIncompatible,
        ),
    ] {
        assert_ne!(text, good, "{name}");
        std::fs::write(&file, &text).unwrap();
        let mut compare = request.clone();
        compare["operation"] = "COMPARE".into();
        let compared = lab.ask(&compare, &adapter);
        assert_eq!(codes(&compared), [code], "{name}");
        assert!(
            lab.stored().unwrap() == text.as_bytes(),
            "{name}: a reader repaired it"
        );
        let starts = adapter.starts.get();
        let rebuilt = lab.ask(&request, &adapter);
        assert_eq!(adapter.starts.get(), starts + 1, "{name}: reused");
        assert_eq!(rebuilt.delivery, Some(Delivery::Full), "{name}");
        assert_eq!(rebuilt.result_id, first.result_id, "{name}");
        assert!(lab.stored().unwrap() == good.as_bytes(), "{name}");
    }

    let foreign = resealed(|payload| payload.installation.key = "0123456789ab".into());
    std::fs::write(&file, &foreign).unwrap();
    let refused = lab.ask(&request, &adapter);
    assert_eq!(
        (refused.status, codes(&refused)),
        (Status::Failed, vec![GapCode::ReferenceForeign])
    );
    assert!(refused.blocks.is_none() && refused.result_id.is_none());
    assert!(lab.stored().unwrap() == foreign.as_bytes());
}

/// A store of a later schema version is a newer build's: whatever else it
/// holds, no request of this build changes it. Its version field alone says
/// so.
#[test]
fn a_newer_store_is_never_overwritten() {
    let lab = Lab::new(FILES);
    let adapter = Imports::default();
    let publish = analyze(commit(&lab.head()), json!({}));
    let quiet = analyze(commit(&lab.head()), json!({"publish": false}));
    let mut compare = publish.clone();
    compare["operation"] = "COMPARE".into();
    let first = lab.ask(&publish, &adapter);
    let good = String::from_utf8(lab.stored().unwrap()).unwrap();
    let incompatible = [GapCode::ReferenceIncompatible];
    for (name, text) in [
        (
            "the shape of v1",
            good.replacen(
                r#""schema_version":1,"sha256""#,
                r#""schema_version":2,"sha256""#,
                1,
            ),
        ),
        (
            "another shape",
            r#"{"facts":[{"a":1}],"schema_version":9}"#.to_string(),
        ),
        (
            "beyond 32 bits",
            r#"{"schema_version":4294967296}"#.to_string(),
        ),
        (
            "broken off",
            r#"{"schema_version":2,"parts":[{"#.to_string(),
        ),
        ("more after it", "{\"schema_version\":2}\n{}".to_string()),
    ] {
        assert_ne!(text, good, "{name}");
        std::fs::write(lab.structure("lane_1").join(CURRENT_FILE), &text).unwrap();
        let kept = |what: &str| {
            assert!(lab.stored().unwrap() == text.as_bytes(), "{name}: {what}");
            let files = std::fs::read_dir(lab.structure("lane_1")).unwrap();
            let staged = files.filter(|file| {
                let name = file.as_ref().unwrap().file_name();
                name.to_string_lossy().ends_with(".tmp")
            });
            assert_eq!(staged.count(), 0, "{name}: {what}");
        };
        let starts = adapter.starts.get();
        let refused = lab.ask(&publish, &adapter);
        assert_eq!(refused.status, Status::Failed, "{name}");
        assert_eq!(codes(&refused), incompatible, "{name}");
        let why = serde_json::to_string(&refused.gaps).unwrap();
        assert!(why.contains("is later than 1"), "{name}: {why}");
        assert!(refused.blocks.is_none() && refused.result_id.is_none());
        assert!(!refused.metrics.published);
        assert_eq!(adapter.starts.get(), starts, "{name}: analyzed for nothing");
        kept("publish");

        let compared = lab.ask(&compare, &adapter);
        assert_eq!(codes(&compared), incompatible, "{name}");
        assert_eq!(compared.metrics.reference, "INCOMPATIBLE", "{name}");
        kept("compare");

        let full = lab.ask(&quiet, &adapter);
        assert_eq!(full.status, Status::Complete, "{name}");
        assert_eq!(full.delivery, Some(Delivery::Full), "{name}");
        assert_eq!(full.result_id, first.result_id, "{name}");
        kept("publish false");
    }
}

/// A document too large to take in is damaged, unless its version, wherever
/// it stands, is a later one. A read that fails says neither.
#[test]
fn the_version_of_an_oversized_store_is_still_found() {
    struct Broken;
    impl std::io::Read for Broken {
        fn read(&mut self, _: &mut [u8]) -> std::io::Result<usize> {
            Err(std::io::Error::other("unreadable"))
        }
    }
    let lab = Lab::new(FILES);
    let own = lab.installation("lane_1");
    let found = |version: u32| {
        let text = format!(
            r#"{{"payload":"{}","schema_version":{version}}}"#,
            "x".repeat(64)
        );
        match store::load(text.as_bytes(), 16, &own).unwrap() {
            (Loaded::Rejected(why, _), bytes) => (why, bytes.len()),
            (other, _) => panic!("{other:?}"),
        }
    };
    assert_eq!(found(2), (Rejection::Newer, 17));
    assert_eq!(found(1), (Rejection::Damaged, 17));
    let cut = std::io::Read::chain(br#"{"payload":"xxxxxxxxxx"#.as_slice(), Broken);
    assert!(store::load(cut, 16, &own).is_err());
}

/// `publish: false` answers in full and leaves an absent store absent and a
/// present one as it was: on success, on failure and on cancellation.
#[test]
fn a_request_that_does_not_publish_leaves_the_store_as_it_was() {
    static CANCEL: AtomicBool = AtomicBool::new(false);
    let lab = Lab::new(FILES);
    let head = lab.head();
    let next = lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    let quiet = |id: &str| analyze(commit(id), json!({"publish": false}));
    for present in [false, true] {
        if present {
            lab.ask(&analyze(commit(&head), json!({})), &Imports::default());
        }
        let before = lab.stored();
        assert_eq!(before.is_some(), present);
        let same = |what: &str| {
            assert!(lab.stored() == before, "{what}, present {present}");
            assert_eq!(lab.structure("lane_1").exists(), present, "{what}");
        };

        let result = lab.ask(&quiet(&next), &Imports::default());
        assert_eq!(result.status, Status::Complete);
        assert_eq!(
            (result.delivery, &result.base_id),
            (Some(Delivery::Full), &None)
        );
        assert_eq!(blocks(&result).len(), 3);
        assert!(result.result_id.is_some() && !result.metrics.published);
        same("success");

        let result = lab.ask(&quiet(&"0".repeat(40)), &Imports::default());
        assert_eq!(result.status, Status::Failed);
        assert!(result.blocks.is_none() && result.result_id.is_none());
        same("failure");

        for publish in [false, true] {
            if publish && !present {
                continue;
            }
            CANCEL.store(false, Ordering::SeqCst);
            let cancelling = Imports {
                during: &|| CANCEL.store(true, Ordering::SeqCst),
                ..Imports::default()
            };
            let request = analyze(commit(&next), json!({"publish": publish}));
            let result = lab.ask_until(&request, &cancelling, &CANCEL);
            assert_eq!(
                (result.status, codes(&result)),
                (Status::Cancelled, vec![GapCode::Cancelled])
            );
            assert!(result.blocks.is_none() && result.identity.binding.is_none());
            same("cancellation");
        }
    }
}

/// An adapter's claim that does not fit the candidate or the contract is no
/// fact: the context is a gap, and the earlier facts are withdrawn.
#[test]
fn a_claim_that_does_not_hold_is_no_fact() {
    type Twist = fn(&mut BTreeMap<String, Facts>);
    fn consumer(claims: &mut BTreeMap<String, Facts>) -> &mut Facts {
        claims.get_mut(CONSUMER).unwrap()
    }
    let twists: [(&str, Twist); 11] = [
        ("no answer", |claims| drop(claims.remove(INIT))),
        ("unasked", |claims| {
            claims.insert("app/other.py".into(), Facts::default());
        }),
        ("undeclared relation", |claims| {
            consumer(claims).edges[0].relation = Relation::Calls;
        }),
        ("target outside", |claims| {
            consumer(claims).edges[0].target_path = "app/other.py".into();
        }),
        ("target elsewhere", |claims| {
            consumer(claims).edges[0].target = node_key(INIT);
        }),
        ("foreign source", |claims| {
            consumer(claims).edges[0].source = node_key(PROVIDER);
        }),
        ("no evidence", |claims| {
            consumer(claims).edges[0].evidence.clear()
        }),
        ("dangling evidence", |claims| {
            consumer(claims).edges[0].evidence = vec![7];
        }),
        ("another analyzer", |claims| {
            consumer(claims).evidence[0].analyzer_version = "2".into();
        }),
        ("beyond the end", |claims| {
            consumer(claims).evidence[0].span.end_line = 9;
        }),
        ("column zero", |claims| {
            let span = &mut consumer(claims).evidence[0].span;
            (span.start_line, span.end_line, span.start_column) = (2, 2, 0);
        }),
    ];
    let lab = Lab::new(FILES);
    lab.ask(
        &analyze(commit(&lab.head()), json!({})),
        &Imports::default(),
    );
    let next = lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    for (name, twist) in twists {
        let adapter = Imports {
            twist,
            ..Imports::default()
        };
        let request = analyze(commit(&next), json!({"publish": false}));
        let result = lab.ask(&request, &adapter);
        assert_eq!(
            (result.status, codes(&result)),
            (Status::Partial, vec![GapCode::AdapterFailed]),
            "{name}"
        );
        let coverage = &result.coverage.as_ref().unwrap().contexts[0];
        assert_eq!((coverage.achieved, coverage.analyzed), (None, 0), "{name}");
        assert!(
            blocks(&result)
                .iter()
                .all(|block| block.depth.is_none() && block.facts.edges.is_empty()),
            "{name}"
        );
    }
    let failing = Imports {
        twist: |claims| claims.clear(),
        ..Imports::default()
    };
    let result = lab.ask(&analyze(commit(&next), json!({})), &failing);
    assert!(kinds(&result.changes).contains(&(ChangeKind::Invalidated, Some(CONSUMER))));
    assert_eq!(
        lab.current("lane_1").consumers("Python", PROVIDER).count(),
        0
    );
}

/// Without an adapter there is no success: the files are bound, their links
/// are a stated gap.
#[test]
fn without_an_adapter_every_language_is_a_gap() {
    let lab = Lab::new(&[
        FILES[0],
        FILES[1],
        FILES[2],
        FILES[3],
        ("app/run.ps1", "exit 0\n"),
        ("app/query.sql", "SELECT 1;\n"),
    ]);
    let request = analyze(commit(&lab.head()), json!({}));
    let result = run(
        &lab.context("lane_1", &NEVER),
        request.to_string().as_bytes(),
    )
    .unwrap();
    assert_eq!(result.status, Status::Partial);
    let gaps: Vec<_> = result
        .gaps
        .iter()
        .map(|gap| (gap.code, gap.context.as_deref().unwrap()))
        .collect();
    assert_eq!(
        gaps,
        [
            (GapCode::AdapterMissing, "PowerShell"),
            (GapCode::AdapterMissing, "Python"),
            (GapCode::UnsupportedLanguage, "SQL"),
        ]
    );
    let coverage = result.coverage.as_ref().unwrap();
    assert!(
        coverage
            .contexts
            .iter()
            .all(|c| c.achieved.is_none() && c.analyzed == 0)
    );
    assert_eq!((coverage.excluded, coverage.unsupported), (1, 1));
    assert_eq!(blocks(&result).len(), 4);
    assert!(blocks(&result).iter().all(|block| block.depth.is_none()));
    assert!(
        result
            .identity
            .binding
            .as_ref()
            .unwrap()
            .settings
            .adapters
            .is_empty()
    );

    // Bare identities are never taken for facts once an adapter exists.
    let adapter = Imports::default();
    let result = lab.ask(&request, &adapter);
    assert_eq!(adapter.starts.get(), 1);
    assert_eq!(block(&result, CONSUMER).facts.edges.len(), 1);
}

/// AP-3 §6.4 *Published depth*: a store that an older build filled at two
/// depths loses no deep facts to a shallow request, and takes a deeper one
/// only for all of it. A deeper run that fails costs no facts either.
#[test]
fn a_store_of_two_depths_keeps_its_deep_facts() {
    let lab = Lab::new(FILES);
    let adapter = Imports {
        depth: Depth::L4,
        ..Imports::default()
    };
    let part = |path: &str| json!({"kind": "paths", "paths": [path]});
    let ask = |adapter: &Imports, depth: &str, scope: Value| {
        let parts = json!({"depth": depth, "scope": scope});
        lab.ask(&analyze(commit(&lab.head()), parts), adapter)
    };
    let refused = |adapter: &Imports, starts: u32, depth: &str, scope: Value| {
        let (before, known) = (lab.stored(), adapter.starts.get());
        let result = ask(adapter, depth, scope);
        assert_eq!(
            (result.status, codes(&result)),
            (Status::Failed, vec![GapCode::UnsupportedDepth])
        );
        assert_eq!(adapter.starts.get() - known, starts);
        assert!(lab.stored() == before && result.blocks.is_none());
        result.gaps[0].detail.clone()
    };
    let all = || json!({"kind": "all"});
    ask(&adapter, "L1", part("app/"));
    ask(&adapter, "L1", part("os_organism/"));

    // The deeper run answers for one file less: L1 stays.
    let broken = Imports {
        depth: Depth::L4,
        twist: |claims| {
            claims.pop_first();
        },
        ..Imports::default()
    };
    let why = refused(&broken, 1, "L4", all());
    assert!(why.contains("no answer for a requested file"), "{why}");

    let mut mixed = lab.current("lane_1").payload;
    assert_eq!(mixed.scopes.len(), 2);
    mixed.scopes[0].depth = Depth::L4;
    mixed.scopes[0].result_id = None;
    for stored in &mut mixed.blocks {
        if stored.block.path.starts_with("app/") {
            stored.block.depth = Some(Depth::L4);
        }
    }
    let file = lab.structure("lane_1").join(CURRENT_FILE);
    std::fs::write(file, store::encode(&mixed)).unwrap();
    assert_eq!(lab.current("lane_1").payload, mixed);
    refused(&adapter, 0, "L1", all());
    refused(&adapter, 0, "L1", part("app/"));
    refused(&adapter, 0, "L1", part("os_organism/"));
    refused(&adapter, 0, "L2", all());
    refused(&adapter, 0, "L4", part("os_organism/"));

    let result = ask(&adapter, "L4", all());
    assert!(result.metrics.published, "{:?}", result.gaps);
    let healed = lab.current("lane_1").payload;
    let [scope] = &healed.scopes[..] else {
        panic!("one scope for all")
    };
    assert_eq!(scope.depth, Depth::L4);
    assert!((healed.blocks.iter()).all(|stored| stored.block.depth == Some(Depth::L4)));
}

/// A scope bounds the answer; facts outside keep the binding they were
/// verified against, and a scope that lost its facts is no base any more.
#[test]
fn a_scope_bounds_the_answer_and_what_it_replaces() {
    let lab = Lab::new(FILES);
    let adapter = Imports::default();
    let head = lab.head();
    let whole = lab.ask(&analyze(commit(&head), json!({})), &adapter);
    let next = lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    let app = json!({"scope": {"kind": "paths", "paths": ["app/"]}});
    let result = lab.ask(&analyze(commit(&next), app.clone()), &adapter);
    assert_eq!(
        result.delivery,
        Some(Delivery::Full),
        "this scope has no base"
    );
    assert_eq!(paths(blocks(&result)), [CONSUMER, PROVIDER]);
    let payload = lab.current("lane_1").payload;
    assert_eq!((payload.scopes.len(), payload.bindings.len()), (2, 2));
    let old = digest_of(whole.identity.binding.as_ref().unwrap());
    let stored = |path: &str| {
        let mut found = payload.blocks.iter();
        found.find(|stored| stored.block.path == path).unwrap()
    };
    assert_eq!(stored(INIT).binding, old);
    assert_ne!(stored(PROVIDER).binding, old);
    assert_eq!(payload.scopes[0].result_id, None);
    let again = lab.ask(&analyze(commit(&next), json!({})), &adapter);
    assert_eq!(
        (again.delivery, &again.base_id),
        (Some(Delivery::Full), &None)
    );
    assert_eq!(lab.current("lane_1").payload.scopes.len(), 1);

    let mut compare = analyze(commit(&next), app);
    compare["operation"] = "COMPARE".into();
    assert_eq!(lab.ask(&compare, &adapter).status, Status::Complete);
    for (parts, expected) in [
        (json!({"depth": "L3"}), GapCode::UnsupportedDepth),
        (
            json!({"profiles": ["default", "gpu"]}),
            GapCode::UnsupportedProfile,
        ),
        (
            json!({"scope": {"kind": "paths", "paths": ["app/", "gone.py"]}}),
            GapCode::ScopeEmpty,
        ),
    ] {
        let mut request = analyze(commit(&next), json!({"publish": false}));
        merge(&mut request, parts);
        let result = lab.ask(&request, &adapter);
        assert_eq!(
            (result.status, codes(&result)),
            (Status::Partial, vec![expected])
        );
        assert!(
            !block(&result, CONSUMER).facts.edges.is_empty(),
            "independent facts stay"
        );
    }
}

// --- Source · 3a ------------------------------------------------------------

/// The complete view and the changes on its base are one candidate: with an
/// untracked provider, a rename and a deletion.
#[test]
fn complete_and_changed_views_are_one_candidate() {
    let lab = Lab::new(&[
        FILES[0],
        FILES[1],
        FILES[2],
        FILES[3],
        ("app/old.py", "OLD = 1\n"),
    ]);
    lab.ask(
        &analyze(commit(&lab.head()), json!({})),
        &Imports::default(),
    );
    let text = "import extra\nimport provider as p\n";
    lab.rig.git(&["mv", PROVIDER, "app/renamed.py"]);
    std::fs::remove_file(lab.rig.main.join("app/old.py")).unwrap();
    lab.rig
        .write(&[(CONSUMER, text), ("app/extra.py", "E = 1\n")]);

    let mut renamed = changed("RENAMED", raw("app/renamed.py", FILES[2].1, "INDEX"));
    renamed["old_path"] = PROVIDER.into();
    let changes = json!({"changes": [
        changed("ADDED", raw("app/extra.py", "E = 1\n", "UNTRACKED")),
        changed("MODIFIED", raw(CONSUMER, text, "WORKTREE")),
        json!({"kind": "DELETED", "area": "WORKTREE", "path": "app/old.py"}),
        renamed,
    ]});
    let base = |path: &str, text: &str| {
        json!({"path": path, "mode": "100644", "content": {"blob": oid(text)},
               "size": text.len(), "area": "BASE"})
    };
    let complete = json!({"files": [
        raw(CONSUMER, text, "WORKTREE"),
        raw("app/renamed.py", FILES[2].1, "INDEX"),
        raw("app/extra.py", "E = 1\n", "UNTRACKED"),
        base("README.md", FILES[0].1),
        base(INIT, ""),
    ]});
    let mut answers = Vec::new();
    for view in [changes, complete] {
        let source = lab.owned("worktree", view);
        answers.push(lab.ask(
            &analyze(source, json!({"publish": false})),
            &Imports::default(),
        ));
    }
    for result in &answers {
        let candidate = &result.identity.binding.as_ref().unwrap().candidate;
        assert_eq!(candidate.assurance, Assurance::Provisional);
        assert_eq!(candidate.limitation.as_deref(), Some(reader::RESTORED_EDIT));
        assert_eq!(candidate.layers.values().sum::<u64>(), 5);
        assert_eq!(
            block(result, CONSUMER).facts.edges[0].target_path,
            "app/extra.py"
        );
        let unresolved = &block(result, CONSUMER).facts.gaps;
        assert_eq!(
            unresolved[0].expression.as_deref(),
            Some("import provider as p")
        );
        assert_eq!(result.status, Status::Partial);
        let gone: Vec<_> = kinds(&result.changes)
            .into_iter()
            .filter(|(kind, _)| *kind == ChangeKind::Removed)
            .collect();
        assert_eq!(
            gone.len(),
            2,
            "both the deletion and the old side of the move"
        );
    }
    assert_eq!(answers[0].identity, answers[1].identity);
    assert_eq!(answers[0].blocks, answers[1].blocks);
    assert_eq!(answers[0].result_id, answers[1].result_id);
    let sides: Vec<_> = answers[0]
        .changes
        .iter()
        .filter_map(|change| change.moved.as_deref())
        .collect();
    assert_eq!(
        sides,
        ["app/renamed.py", PROVIDER],
        "the declared move, from both sides"
    );
}

/// Staged A under an unstaged B is A.
#[test]
fn a_staged_view_is_read_from_its_own_blobs() {
    let lab = Lab::new(FILES);
    let staged_text = "import provider as staged\n";
    lab.rig.write(&[(CONSUMER, staged_text)]);
    lab.rig.git(&["add", CONSUMER]);
    lab.rig.write(&[(CONSUMER, "import nothing\n")]);
    let view = |text: &str| {
        json!({"files": [staged("README.md", FILES[0].1), staged(CONSUMER, text),
                         staged(PROVIDER, FILES[2].1), staged(INIT, "")]})
    };
    let source = lab.owned("staged", view(staged_text));
    let result = lab.ask(
        &analyze(source, json!({"publish": false})),
        &Imports::default(),
    );
    assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
    let consumer = block(&result, CONSUMER);
    assert_eq!(
        consumer.facts.edges[0].expression,
        "import provider as staged"
    );
    assert_eq!(
        consumer.content,
        Content::Blob(blob_id(staged_text.as_bytes()).unwrap())
    );
    let candidate = &result.identity.binding.as_ref().unwrap().candidate;
    assert_eq!(
        (candidate.kind, candidate.assurance),
        (SourceKind::Staged, Assurance::Stable)
    );

    // An owner that names the unstaged text gets no answer from it.
    let source = lab.owned("staged", view("import nothing\n"));
    let result = lab.ask(
        &analyze(source, json!({"publish": false})),
        &Imports::default(),
    );
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Failed, vec![GapCode::Source])
    );
}

/// A blob is its whole bytes, or none: a wrong length, a missing object and
/// one beyond the limit are each their own refusal.
#[test]
fn a_blob_is_read_whole_or_not_at_all() {
    use crate::source_reporting::contract::{GapCode as Code, Oid};
    let lab = Lab::new(FILES);
    let context = lab.context("lane_1", &NEVER);
    let git = Git::new(&context.guard.context);
    let text = FILES[1].1;
    let id = blob_id(text.as_bytes()).unwrap();
    let size = text.len() as u64;
    assert_eq!(git.read_blob(&id, size), Ok(text.as_bytes().to_vec()));
    assert_eq!(git.read_blob(&id, size - 1), Err(Code::ReadFailed));
    assert_eq!(git.read_blob(&id, (8 << 20) + 1), Err(Code::Limit));
    let absent = Oid::parse(&"1".repeat(40)).unwrap();
    assert_eq!(git.read_blob(&absent, size), Err(Code::ReadFailed));
    let head = Oid::parse(&lab.head()).unwrap();
    assert_eq!(git.read_blob(&head, size), Err(Code::ReadFailed), "no blob");
}

/// AP-3b: many blobs come from one process, in the order asked for, and each
/// is checked as one read alone is. What does not fit into a stream together
/// is split; one that fits into none is its own refusal.
#[test]
fn blobs_are_read_together_and_checked_one_by_one() {
    use crate::source_reporting::contract::{GapCode as Code, Oid};
    let big: Vec<String> = ["a", "b", "c"].map(|c| c.repeat(3 << 20)).into();
    let mut files = FILES.to_vec();
    files.extend(
        ["big/a.txt", "big/b.txt", "big/c.txt"]
            .into_iter()
            .zip(big.iter().map(|b| &b[..])),
    );
    let lab = Lab::new(&files);
    let context = lab.context("lane_1", &NEVER);
    let git = Git::new(&context.guard.context);
    let blob = |text: &str| (blob_id(text.as_bytes()).unwrap(), text.len() as u64);
    let texts: Vec<&str> = FILES.iter().map(|(_, text)| *text).collect();
    let wanted: Vec<(Oid, u64)> = texts.iter().map(|text| blob(text)).collect();
    let bytes = |texts: &[&str]| {
        texts
            .iter()
            .map(|t| t.as_bytes().to_vec())
            .collect::<Vec<_>>()
    };
    assert_eq!(git.read_blobs(&wanted), Ok(bytes(&texts)));
    assert_eq!(git.calls.borrow().len(), 1);

    let absent = Oid::parse(&"1".repeat(40)).unwrap();
    let tree = Oid::parse(&lab.rig.git(&["rev-parse", "HEAD^{tree}"])).unwrap();
    for (name, wrong) in [
        ("missing", (absent, wanted[2].1)),
        ("shorter", (wanted[2].0.clone(), wanted[2].1 - 1)),
        ("no blob", (tree, wanted[2].1)),
    ] {
        let mut wanted = wanted.clone();
        wanted[2] = wrong;
        assert_eq!(
            git.read_blobs(&wanted),
            Err((2, Code::ReadFailed)),
            "{name}"
        );
    }

    let large: Vec<(Oid, u64)> = big.iter().map(|text| blob(text)).collect();
    let first = git.read_blobs(&large).unwrap();
    assert!(
        first == bytes(&[&big[0], &big[1]]),
        "two of 3 MiB fit into 8 MiB"
    );
    assert!(git.read_blobs(&large[2..]).unwrap() == bytes(&[&big[2]]));
    let beyond = [(large[0].0.clone(), (8 << 20) + 1)];
    assert_eq!(git.read_blobs(&beyond), Err((0, Code::Limit)));
}

/// Evidence that is missing, altered, of something else or contradictory
/// stops the analysis, and nothing is written.
#[test]
fn owner_evidence_that_does_not_fit_is_refused() {
    let lab = Lab::new(FILES);
    // Nothing is written whatever the request asks; a staged one cannot ask.
    let request = |source: Value| {
        let quiet = source["kind"] == "staged";
        analyze(
            source,
            if quiet {
                json!({"publish": false})
            } else {
                json!({})
            },
        )
    };
    let refused = |name: &str, source: Value, code: GapCode| {
        let result = lab.ask(&request(source), &Imports::default());
        assert_eq!(
            (result.status, codes(&result)),
            (Status::Failed, vec![code]),
            "{name}"
        );
        assert!(lab.stored().is_none(), "{name}");
    };
    let whole = || -> Vec<Value> {
        FILES
            .iter()
            .map(|(path, text)| raw(path, text, "BASE"))
            .collect()
    };
    let source = lab.owned("worktree", json!({"files": whole()}));
    std::fs::remove_file(lab.owner_file()).unwrap();
    refused("no manifest", source.clone(), GapCode::ManifestMissing);
    lab.owned(
        "worktree",
        json!({"files": whole(), "candidate": digest("another")}),
    );
    refused("another manifest", source, GapCode::ManifestMismatch);

    let other = lab.rig.base.path().join("other");
    for (name, parts) in [
        ("candidate", json!({"candidate": digest("another")})),
        ("base", json!({"base": "1".repeat(40)})),
        ("environment", json!({"environment": "lane_2"})),
        ("root", json!({"root": other})),
        ("kind", json!({"kind": "staged"})),
        ("repository", json!({"repository": "Os-DevInfra"})),
    ] {
        let mut parts = parts;
        merge(&mut parts, json!({"files": whole()}));
        refused(
            name,
            lab.owned("worktree", parts),
            GapCode::ManifestMismatch,
        );
    }
    let listing = |extra: Value| {
        let mut files = whole();
        files.push(extra);
        json!({ "files": files })
    };
    let change = |change: Value| json!({"changes": [change]});
    let unstaged = |stage: u8| {
        let mut files: Vec<Value> = FILES
            .iter()
            .map(|(path, text)| staged(path, text))
            .collect();
        files[0]["stage"] = stage.into();
        json!({ "files": files })
    };
    let mut odd_mode = raw("x.py", "", "WORKTREE");
    odd_mode["mode"] = "100600".into();
    for (name, kind, parts) in [
        (
            "escape",
            "worktree",
            listing(raw("../x.py", "", "WORKTREE")),
        ),
        (
            "absolute",
            "worktree",
            listing(raw("C:/x.py", "", "WORKTREE")),
        ),
        (
            "repeated",
            "worktree",
            listing(raw(PROVIDER, "", "WORKTREE")),
        ),
        (
            "one on Windows",
            "worktree",
            listing(raw("APP/provider.py", "", "WORKTREE")),
        ),
        ("mode", "worktree", listing(odd_mode)),
        (
            "two views",
            "worktree",
            json!({"files": whole(), "changes": []}),
        ),
        ("no view", "worktree", json!({})),
        (
            "unknown field",
            "worktree",
            json!({"files": whole(), "more": 1}),
        ),
        (
            "version",
            "worktree",
            json!({"files": whole(), "schema_version": 2}),
        ),
        ("unresolved stage", "staged", unstaged(2)),
        ("no stage", "staged", json!({"files": whole()})),
        ("changes of an index", "staged", json!({"changes": []})),
        (
            "modified nothing",
            "worktree",
            change(changed("MODIFIED", raw("x.py", "", "WORKTREE"))),
        ),
        (
            "added over a file",
            "worktree",
            change(changed("ADDED", raw(PROVIDER, "", "UNTRACKED"))),
        ),
        (
            "deleted nothing",
            "worktree",
            change(json!({"kind": "DELETED", "area": "INDEX", "path": "x.py"})),
        ),
        (
            "renamed from nowhere",
            "worktree",
            change(changed("RENAMED", raw("x.py", "", "INDEX"))),
        ),
        (
            "changed escape",
            "worktree",
            change(changed("ADDED", raw("../x.py", "", "UNTRACKED"))),
        ),
    ] {
        refused(name, lab.owned(kind, parts), GapCode::ManifestInvalid);
    }
    refused(
        "bytes of another state",
        lab.owned(
            "worktree",
            change(changed(
                "MODIFIED",
                raw(PROVIDER, "VALUE = 9\n", "WORKTREE"),
            )),
        ),
        GapCode::CandidateDrift,
    );
    let source = lab.owned("worktree", json!({"files": whole()}));
    lab.rig.commit(&[]);
    refused("HEAD moved on", source, GapCode::ManifestMismatch);
}

/// A checkout with converted line ends is the committed file; a file its
/// owner lists by its bytes is not converted.
#[test]
fn converted_line_ends_are_the_same_file() {
    let lab = Lab::new(FILES);
    let converted = FILES[1].1.replace('\n', "\r\n");
    lab.rig.write(&[(CONSUMER, &converted)]);
    let source = lab.owned("worktree", json!({"changes": []}));
    let quiet = json!({"publish": false});
    let result = lab.ask(&analyze(source, quiet.clone()), &Imports::default());
    assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
    let same = Content::Blob(blob_id(FILES[1].1.as_bytes()).unwrap());
    assert_eq!(block(&result, CONSUMER).content, same);

    let listed = changed("MODIFIED", raw(CONSUMER, FILES[1].1, "WORKTREE"));
    let source = lab.owned("worktree", json!({"changes": [listed]}));
    let result = lab.ask(&analyze(source, quiet.clone()), &Imports::default());
    assert_eq!(codes(&result), [GapCode::CandidateDrift]);
    let listed = changed("MODIFIED", raw(CONSUMER, &converted, "WORKTREE"));
    let source = lab.owned("worktree", json!({"changes": [listed]}));
    let result = lab.ask(&analyze(source, quiet), &Imports::default());
    assert_eq!(result.status, Status::Complete, "the exact bytes");
}

/// A provider beside listed sources that the owner did not list could change
/// what an import means.
#[test]
fn an_extra_provider_is_a_gap() {
    let lab = Lab::new(FILES);
    lab.rig
        .write(&[("app/extra.py", ""), ("app/notes.txt", "")]);
    let source = lab.owned("worktree", json!({"changes": []}));
    let result = lab.ask(
        &analyze(source, json!({"publish": false})),
        &Imports::default(),
    );
    assert_eq!(result.status, Status::Partial);
    let found: Vec<_> = result
        .gaps
        .iter()
        .map(|g| (g.code, g.path.as_deref()))
        .collect();
    assert_eq!(found, [(GapCode::UnlistedInput, Some("app/extra.py"))]);
}

/// C3d, source mutation: an edit that lasts is refused and nothing published.
/// One restored before the last check goes unseen, which the result states;
/// a view of committed blobs is not touched by either.
#[test]
fn an_edit_during_the_analysis_is_refused_or_a_stated_limit() {
    let lab = Lab::new(FILES);
    let write = |text: &str| std::fs::write(lab.rig.main.join(PROVIDER), text).unwrap();
    let edit = Imports {
        during: &|| write("VALUE = 3\n"),
        ..Imports::default()
    };
    let restored = Imports {
        during: &|| {
            write("VALUE = 3\n");
            write(FILES[2].1);
        },
        ..Imports::default()
    };
    let source = lab.owned("worktree", json!({"changes": []}));
    let request = analyze(source, json!({}));
    let result = lab.ask(&request, &edit);
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Failed, vec![GapCode::CandidateDrift])
    );
    assert!(lab.stored().is_none() && result.blocks.is_none());
    write(FILES[2].1);
    let added = Imports {
        during: &|| lab.rig.write(&[("app/late.py", "")]),
        ..Imports::default()
    };
    assert_eq!(codes(&lab.ask(&request, &added)), [GapCode::CandidateDrift]);
    std::fs::remove_file(lab.rig.main.join("app/late.py")).unwrap();

    let result = lab.ask(&request, &restored);
    assert_eq!(result.status, Status::Complete);
    let stored = lab.current("lane_1").payload;
    let candidate = &stored.bindings.values().next().unwrap().candidate;
    assert_eq!(candidate.assurance, Assurance::Provisional);
    assert_eq!(candidate.limitation.as_deref(), Some(reader::RESTORED_EDIT));

    // The provisional facts do not answer for the commit; its own do for both.
    let adapter = Imports {
        during: &|| write("VALUE = 3\n"),
        ..Imports::default()
    };
    let result = lab.ask(&analyze(commit(&lab.head()), json!({})), &adapter);
    assert_eq!((result.status, adapter.starts.get()), (Status::Complete, 1));
    write(FILES[2].1);
    lab.ask(&request, &adapter);
    assert_eq!(adapter.starts.get(), 1, "stable facts serve the worktree");
}

/// A target that moves while its commit is analyzed withdraws the answer.
#[test]
fn a_target_that_moves_is_drift() {
    let lab = Lab::new(FILES);
    let source = json!({"kind": "commit", "commit": lab.head(), "target": "lane_1"});
    let request = analyze(source, json!({}));
    let moving = Imports {
        during: &|| drop(lab.rig.commit(&[])),
        ..Imports::default()
    };
    assert_eq!(
        codes(&lab.ask(&request, &moving)),
        [GapCode::CandidateDrift]
    );
    let late = lab.ask(&request, &Imports::default());
    assert_eq!(codes(&late), [GapCode::CandidateMismatch]);
    assert!(lab.stored().is_none());
}

/// Evidence case C15: on one HEAD a staged file, an unstaged edit and an
/// untracked module are three candidates, each with its own bytes.
#[test]
fn one_head_with_three_states_is_three_candidates() {
    let lab = Lab::new(FILES);
    let head = lab.head();
    let ask = |source: Value| {
        let result = lab.ask(
            &analyze(source, json!({"publish": false})),
            &Imports::default(),
        );
        assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
        result
    };
    let index = "import provider as index\n";
    let working = "import provider as working\n";
    lab.rig.write(&[(CONSUMER, index)]);
    lab.rig.git(&["add", CONSUMER]);
    let mut entries: Vec<Value> = FILES
        .iter()
        .map(|(path, text)| staged(path, text))
        .collect();
    entries[1] = staged(CONSUMER, index);
    let in_index = ask(lab.owned("staged", json!({"files": entries})));
    lab.rig.write(&[(CONSUMER, working)]);
    let layers = |extra: Vec<Value>| {
        let mut changes = vec![
            changed("MODIFIED", raw(CONSUMER, index, "INDEX")),
            changed("MODIFIED", raw(CONSUMER, working, "WORKTREE")),
        ];
        changes.extend(extra);
        json!({ "changes": changes })
    };
    let edited = ask(lab.owned("worktree", layers(vec![])));
    lab.rig.write(&[("app/new.py", "N = 1\n")]);
    let new = changed("ADDED", raw("app/new.py", "N = 1\n", "UNTRACKED"));
    let untracked = ask(lab.owned("worktree", layers(vec![new])));
    assert_eq!(lab.head(), head);

    let expression =
        |result: &AnalysisResult| block(result, CONSUMER).facts.edges[0].expression.clone();
    assert_eq!(expression(&in_index), index.trim_end());
    assert_eq!(expression(&edited), working.trim_end());
    assert_eq!(expression(&untracked), working.trim_end());
    assert_eq!(blocks(&untracked).len(), blocks(&edited).len() + 1);
    let members: BTreeSet<String> = [&in_index, &edited, &untracked]
        .iter()
        .map(|result| &result.identity.binding.as_ref().unwrap().candidate)
        .map(|candidate| candidate.members.as_str().to_string())
        .collect();
    let results: BTreeSet<_> = [&in_index, &edited, &untracked]
        .iter()
        .map(|result| result.result_id.as_ref().unwrap().as_str().to_string())
        .collect();
    assert_eq!((members.len(), results.len()), (3, 3));
}

// --- C3d: writers -----------------------------------------------------------

const CHILD_ENV: &str = "EPOPTIS_OBSERVER_TEST_ANALYSIS_MACHINE";
const KILLED: &str = "a_killed_writer_leaves_the_last_result_and_blocked_nobody_else";

/// This test binary again, as the process `KILLED` pauses and kills.
fn paused_writer(machine: &Path, request: &Value) -> Child {
    let module = module_path!().trim_start_matches("epoptis_observer::");
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args([&format!("{module}::{KILLED}"), "--exact", "--nocapture"])
        .env(CHILD_ENV, machine)
        .env("EPOPTIS_OBSERVER_TEST_REQUEST", request.to_string())
        .env("EPOPTIS_OBSERVER_TEST_PAUSE_AT", "structure:after_temp")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let stderr = child.stderr.take().unwrap();
    let (sender, receiver) = mpsc::channel();
    std::thread::spawn(move || {
        let mut lines = BufReader::new(stderr).lines().map_while(Result::ok);
        let _ = sender.send(lines.any(|line| line == "PAUSED structure:after_temp"));
    });
    if receiver.recv_timeout(Duration::from_secs(60)) != Ok(true) {
        let _ = child.kill();
        let _ = child.wait();
        panic!("the writer never staged its document");
    }
    child
}

/// While one process holds a publishing analysis open, a second is `BUSY`
/// and readers keep the committed view. Killed before the replacement, the
/// writer leaves the prior result, and its orphan to the next writer.
#[test]
fn a_killed_writer_leaves_the_last_result_and_blocked_nobody_else() {
    if let Some(machine) = std::env::var_os(CHILD_ENV) {
        let machine = PathBuf::from(machine);
        let config: Value = serde_json::from_slice(&std::fs::read(&machine).unwrap()).unwrap();
        let root = config["roots"]["lane_1"].as_str().unwrap();
        let context = AnalysisContext::new(
            Some((root.as_ref(), git_exe().as_os_str())),
            &machine,
            "lane_1",
            None,
            &NEVER,
        );
        let request = std::env::var("EPOPTIS_OBSERVER_TEST_REQUEST").unwrap();
        let request = AnalysisRequest::parse(request.as_bytes()).unwrap();
        let _ = answer(&context.unwrap(), &request, Some(&[&Imports::default()]));
        return;
    }
    let lab = Lab::new(FILES);
    let first = lab.ask(
        &analyze(commit(&lab.head()), json!({})),
        &Imports::default(),
    );
    let bytes = lab.stored();
    let dir = lab.structure("lane_1");
    let unrelated = [".current.json.12.x.tmp", ".other.json.1.2.tmp", "notes.txt"];
    for name in unrelated {
        std::fs::write(dir.join(name), "mine").unwrap();
    }
    std::fs::create_dir(dir.join(".current.json.1.2.tmp")).unwrap();
    let names = || -> BTreeSet<String> {
        std::fs::read_dir(&dir)
            .unwrap()
            .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
            .collect()
    };
    let calm = names();
    let next = lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    let request = analyze(commit(&next), json!({}));
    let machine = lab
        .rig
        .base
        .path()
        .join("Local/machine-config/observer.local.json");
    let mut writer = paused_writer(&machine, &request);
    let open = names();

    let adapter = Imports::default();
    let busy = lab.ask(&request, &adapter);
    let compared = {
        let mut request = request.clone();
        request["operation"] = "COMPARE".into();
        lab.ask(&request, &adapter)
    };
    let starts = adapter.starts.get();
    let quiet = lab.ask(&analyze(commit(&next), json!({"publish": false})), &adapter);
    let still = (names(), lab.stored());
    writer.kill().unwrap();
    writer.wait().unwrap();

    assert_eq!(
        (busy.status, codes(&busy)),
        (Status::Failed, vec![GapCode::Busy])
    );
    assert!(busy.blocks.is_none() && busy.result_id.is_none());
    assert_eq!(starts, 0);
    assert_eq!(
        (compared.status, &compared.base_id),
        (Status::Complete, &first.result_id)
    );
    assert_eq!(quiet.status, Status::Complete);
    assert_eq!(open.difference(&calm).count(), 1, "the staged document");
    assert!(still == (open.clone(), bytes.clone()));

    // Killed: the prior result is whole, the orphan is nobody's answer.
    assert_eq!(names(), open);
    let reopened = lab.current("lane_1").payload;
    assert_eq!(reopened.scopes[0].result_id, first.result_id);
    let recovered = lab.ask(&request, &adapter);
    assert_eq!(recovered.status, Status::Complete);
    assert_eq!(recovered.base_id, first.result_id);
    let orphan: Vec<String> = open.difference(&calm).cloned().collect();
    assert_eq!(recovered.metrics.recovery.removed, orphan);
    assert_eq!(recovered.metrics.recovery.failure, None);
    assert_eq!(names(), calm);
}

/// Publishers of two lane roots overlap and share nothing.
#[test]
fn two_installations_publish_at_once() {
    let mut lab = Lab::new(FILES);
    lab.lane_2 = Some(lab.rig.add_worktree("lane two"));
    let first = lab.head();
    let second = lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    let mut other = analyze(commit(&second), json!({}));
    other["environment"] = "lane_2".into();
    let overlapped = Cell::new(false);
    let adapter = Imports {
        during: &|| {
            let result = lab.ask(&other, &Imports::default());
            assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
            overlapped.set(true);
        },
        ..Imports::default()
    };
    let result = lab.ask(&analyze(commit(&first), json!({})), &adapter);
    assert_eq!(result.status, Status::Complete);
    assert!(overlapped.get());
    let [one, two] = ["lane_1", "lane_2"].map(|key| lab.current(key).payload);
    assert_ne!(one.installation, two.installation);
    assert_ne!(one.scopes[0].result_id, two.scopes[0].result_id);
    for (payload, id) in [(&one, &first), (&two, &second)] {
        let candidate = &payload.bindings.values().next().unwrap().candidate;
        assert_eq!(candidate.commit.as_ref().unwrap().as_str(), id);
    }
    for key in ["lane_1", "lane_2"] {
        assert_eq!(std::fs::read_dir(lab.structure(key)).unwrap().count(), 1);
    }
    // One lane's document in the other's place is foreign.
    let [from, to] = ["lane_2", "lane_1"].map(|key| lab.structure(key).join(CURRENT_FILE));
    std::fs::copy(from, to).unwrap();
    let result = lab.ask(
        &analyze(commit(&first), json!({"publish": false})),
        &adapter,
    );
    assert_eq!(result.metrics.reference, "FOREIGN");
    assert_eq!(result.status, Status::Complete, "from the source alone");
}

mod contexts_3b;
mod environment;
mod external;
mod pinned;
mod scripts;
