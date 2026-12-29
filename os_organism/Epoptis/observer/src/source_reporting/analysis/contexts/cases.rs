//! The coding cases of the E³ Assessment, bound as their owners bind them:
//! `coding/items.py` names a case by its pool entry, `sandbox/contract.py`
//! says which files it has, `sandbox/driver.py` how they are laid out and
//! started. All of it is read, nothing is imported or run.
//!
//! The owners are Python, so what this module knows of their rule is written
//! here, and [`OWNERS`] has the statements that must still be in them. Without
//! one the rule is unknown, and every case is a gap until this is adapted.

use std::collections::{BTreeMap, BTreeSet};

use serde::Deserialize;

use super::{Context, Rule, joined};
use crate::source_reporting::analysis::contract::{Gap, GapCode, Stop};
use crate::source_reporting::analysis::reader::SourceSnapshot;
use crate::source_reporting::classify::{Class, Label};
use crate::source_reporting::contract::Object;
use crate::source_reporting::evidence::contained;

const POOL: &str = "os_organism/E3/assessment/instruments/coding/pool.json";
const CASES: &str = "os_organism/E3/assessment/instruments/coding/cases/";
const PROFILE: &str = "os_organism/E3/assessment/instruments/sandbox/compose.yaml";
const MANIFEST: &str = "case.json";
const POOL_SCHEMA: &str = "coding-pool-v1";
const CASE_SCHEMA: &str = "gepetto.sandbox_case/1";
/// The views of a case: what the model sees and is tested with in public, and
/// the program that judges it. Only the first can be imported.
const PUBLIC: &str = "public";
const HIDDEN: &str = "hidden";

/// Each owner of the rule and what it must say.
const OWNERS: [(&str, &[&str]); 4] = [
    (
        "os_organism/E3/assessment/instruments/coding/items.py",
        &[
            r#"CASES_DIR = Path(__file__).with_name("cases")"#,
            r#"POOL_SCHEMA = "coding-pool-v1""#,
            "load_case(CASES_DIR / case_id)",
            "if case.case_id != case_id:",
            "STRICT_PRELUDE + case.hidden[program]",
        ],
    ),
    (
        "os_organism/E3/assessment/instruments/sandbox/contract.py",
        &[
            r#"MANIFEST_NAME = "case.json""#,
            r#"CASE_SCHEMA = "gepetto.sandbox_case/1""#,
        ],
    ),
    (
        "os_organism/E3/assessment/instruments/sandbox/driver.py",
        &[
            r#"WORKSPACE = "/workspace/""#,
            "sandbox.write_file(WORKSPACE + path, contents)",
            r#"list(manifest["public"]["command"])"#,
            r#"["python", "-I", "-B", "-c", hidden[spec["program"]]]"#,
        ],
    ),
    (PROFILE, &["working_dir: /workspace"]),
];

#[derive(Default)]
pub(super) struct Bound {
    pub contexts: Vec<Context>,
    pub gaps: Vec<Gap>,
}

/// The case directory `path` lies in.
pub(super) fn directory(path: &str) -> Option<&str> {
    let (id, _) = path.strip_prefix(CASES)?.split_once('/')?;
    Some(&path[..CASES.len() + id.len()])
}

pub(super) fn steers(path: &str) -> bool {
    let manifest = |case| path[..].strip_prefix(case) == Some("/case.json");
    path == POOL || path == PROFILE || directory(path).is_some_and(manifest)
}

#[derive(Deserialize)]
struct Pool {
    schema: String,
    cases: Vec<Object<PoolEntry>>,
}

#[derive(Deserialize)]
struct PoolEntry {
    case: String,
}

/// `case.json`, as far as it says which files there are and how they start.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema: String,
    id: String,
    image: String,
    fixture: Object<Fixture>,
    allowed_writes: Vec<String>,
    public: Object<Public>,
    hidden: Object<Hidden>,
    #[serde(rename = "limits")]
    _limits: serde_json::Map<String, serde_json::Value>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Fixture {
    root: String,
    files: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Public {
    command: Vec<String>,
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
enum Hidden {
    Program {
        root: String,
        program: String,
        input: String,
        expected: String,
    },
    Tests {
        root: String,
        files: Vec<String>,
        #[serde(rename = "command")]
        _command: Vec<String>,
    },
}

/// The two contexts of every case the pool names or a directory holds.
pub(super) fn derive(snapshot: &SourceSnapshot) -> Result<Bound, Stop> {
    let files = &snapshot.files;
    let mut sources: BTreeMap<&str, BTreeSet<&str>> = BTreeMap::new();
    for (path, file) in files {
        if let Some(case) = directory(path) {
            let known = sources.entry(case).or_default();
            if file.language() == Some(Label::Python) {
                known.insert(path);
            }
        }
    }
    if sources.is_empty() && !files.contains_key(POOL) {
        return Ok(Bound::default());
    }

    let manifests = sources.keys().map(|case| joined(case, MANIFEST));
    let owners = OWNERS.iter().map(|(path, _)| path.to_string());
    let wanted: Vec<String> = (manifests.chain(owners).chain([POOL.to_string()]))
        .filter(|path| {
            files
                .get(path)
                .is_some_and(|file| file.mode.starts_with("100"))
        })
        .collect();
    let read = snapshot.read_all(wanted.iter().map(String::as_str), &|| Ok(()))?;
    let text = |path: &str| {
        let bytes = read.get(path).ok_or(format!("{path} is missing"))?;
        std::str::from_utf8(bytes).map_err(|_| format!("{path} is not UTF-8"))
    };

    let rule = OWNERS.iter().try_for_each(|(path, statements)| {
        let text = text(path)?;
        match statements.iter().find(|known| !text.contains(**known)) {
            None => Ok(()),
            Some(gone) => Err(format!("unknown launch rule: {path} has no `{gone}`")),
        }
    });
    let pool = text(POOL).and_then(|text| {
        let Object(pool) = serde_json::from_str::<Object<Pool>>(text)
            .map_err(|error| format!("{POOL}: {error}"))?;
        if pool.schema == POOL_SCHEMA {
            Ok(pool.cases)
        } else {
            Err(format!("{POOL} has another schema"))
        }
    });
    let image = text(PROFILE).ok().and_then(|text| {
        let mut lines = text.lines();
        lines.find_map(|line| Some(line.trim().strip_prefix("image:")?.trim()))
    });

    let named: BTreeSet<String> = (pool.iter().flatten())
        .map(|Object(entry)| format!("{CASES}{}", entry.case))
        .collect();
    let mut bound = Bound::default();
    let every: BTreeSet<&str> = (named.iter().map(String::as_str))
        .chain(sources.keys().copied())
        .collect();
    let none = BTreeSet::new();
    let mut checked = Vec::new();
    for case in every {
        let own = sources.get(case).unwrap_or(&none);
        let manifest = rule
            .clone()
            .and_then(|()| match &pool {
                Ok(_) if !named.contains(case) => Err(format!("{POOL} does not name it")),
                Ok(_) => text(&joined(case, MANIFEST)),
                Err(why) => Err(why.clone()),
            })
            .and_then(|text| manifest(snapshot, case, text, image));
        match manifest {
            Ok(manifest) => checked.push((case, own, manifest)),
            // Which file belongs where is not known: each may in either view.
            Err(why) => {
                for view in [PUBLIC, HIDDEN] {
                    let members = own.iter().map(|path| path.to_string()).collect();
                    bound.add(case, view, members, Err(why.clone()));
                }
            }
        }
    }

    let programs: Vec<String> = (checked.iter())
        .filter_map(|(case, _, manifest)| match &manifest.hidden.0 {
            Hidden::Program { root, program, .. } => Some(format!("{case}/{root}/{program}")),
            Hidden::Tests { .. } => None,
        })
        .collect();
    let programs = snapshot.read_all(programs.iter().map(String::as_str), &|| Ok(()))?;
    for (case, own, manifest) in checked {
        let root = format!("{case}/{}", manifest.fixture.0.root);
        let listed: Vec<String> = (manifest.fixture.0.files.iter())
            .map(|name| format!("{root}/{name}"))
            .collect();
        let is_source = |path: &String| own.contains(path.as_str());
        let public: BTreeSet<String> = listed.iter().filter(|p| is_source(p)).cloned().collect();
        let (hidden, roots) = match &manifest.hidden.0 {
            Hidden::Program {
                root: dir, program, ..
            } => {
                let path = format!("{case}/{dir}/{program}");
                let roots = if is_source(&path) {
                    program_roots(&programs[&path], &root)
                } else {
                    Err(format!("{path} is no Python source"))
                };
                (BTreeSet::from([path]), roots)
            }
            Hidden::Tests {
                root: dir, files, ..
            } => (
                files
                    .iter()
                    .map(|name| format!("{case}/{dir}/{name}"))
                    .collect(),
                Err("hidden tests are not supported by this version".into()),
            ),
        };
        let hidden: BTreeSet<String> = hidden.into_iter().filter(is_source).collect();

        let context = format!("Python:{case}#{PUBLIC}");
        for path in own
            .iter()
            .filter(|p| !public.contains(**p) && !hidden.contains(**p))
        {
            let why = format!("{MANIFEST} does not list this source: it is in no context");
            let gap = Gap::new(GapCode::UnlistedInput, why);
            bound.gaps.push(gap.of(&context).at(path));
        }
        for path in listed.iter().filter(|path| !is_source(path)) {
            let file = &files[path];
            if file.class == Class::Language {
                let why = "what it can link to in this case is not analyzed";
                let gap = Gap::new(GapCode::UnsupportedLanguage, why);
                bound.gaps.push(gap.of(&context).at(path));
            }
        }
        let command = public_roots(&manifest.public.0.command, &root);
        bound.add(case, PUBLIC, public, command);
        bound.add(case, HIDDEN, hidden, roots);
    }
    Ok(bound)
}

impl Bound {
    fn add(
        &mut self,
        case: &str,
        view: &str,
        members: BTreeSet<String>,
        roots: Result<Vec<String>, String>,
    ) {
        let name = format!("Python:{case}#{view}");
        let manifest = joined(case, MANIFEST);
        let (roots, broken) = match roots {
            Ok(roots) => (roots, None),
            Err(why) => (Vec::new(), Some(why)),
        };
        if let Some(why) = &broken {
            let gap = Gap::new(GapCode::ManifestInvalid, format!("case not bound: {why}"));
            self.gaps.push(gap.of(&name).at(&manifest));
        }
        if members.is_empty() {
            return;
        }
        let mut inputs: BTreeSet<String> = OWNERS.iter().map(|(p, _)| p.to_string()).collect();
        inputs.insert(manifest);
        self.contexts.push(Context {
            name,
            language: Label::Python,
            rule: Rule::Launch,
            roots,
            members,
            found: view == PUBLIC,
            inputs,
            broken,
        });
    }
}

/// The manifest of `case` in `text`, once it is what `load_case` accepts as
/// far as files and their start go. `limits` and the content of `input` and
/// `expected` decide nothing here.
fn manifest(
    snapshot: &SourceSnapshot,
    case: &str,
    text: &str,
    image: Option<&str>,
) -> Result<Manifest, String> {
    let Object(manifest) = serde_json::from_str::<Object<Manifest>>(text)
        .map_err(|error| format!("{MANIFEST}: {error}"))?;
    let refuse = |why: &str| Err(why.to_string());
    if manifest.schema != CASE_SCHEMA {
        return refuse("another schema");
    }
    if format!("{CASES}{}", manifest.id) != case {
        return Err(format!("the directory holds case {}", manifest.id));
    }
    if Some(manifest.image.as_str()) != image {
        return refuse("its image is not the sandbox profile's");
    }
    let Object(fixture) = &manifest.fixture;
    let sorted = |paths: &[String]| {
        !paths.is_empty()
            && paths.windows(2).all(|pair| pair[0] < pair[1])
            && paths.iter().all(|path| plain(path))
    };
    if !plain(&fixture.root) || !sorted(&fixture.files) {
        return refuse("fixture is no sorted list of plain paths");
    }
    let writable = |path: &String| fixture.files.contains(path);
    if !sorted(&manifest.allowed_writes) || !manifest.allowed_writes.iter().all(writable) {
        return refuse("allowed_writes are not fixture files");
    }
    let (root, names) = match &manifest.hidden.0 {
        Hidden::Program {
            root,
            program,
            input,
            expected,
        } => {
            if program == input || program == expected || input == expected {
                return refuse("hidden program, input and expected are not three files");
            }
            (root, vec![program, input, expected])
        }
        Hidden::Tests { root, files, .. } => {
            if !sorted(files) || files.iter().any(writable) {
                return refuse("hidden files are no list beside the fixture's");
            }
            (root, files.iter().collect())
        }
    };
    let below = |inner: &str, outer: &str| format!("{inner}/").starts_with(&format!("{outer}/"));
    if !plain(root)
        || !names.iter().all(|name| plain(name))
        || below(root, &fixture.root)
        || below(&fixture.root, root)
    {
        return refuse("hidden material does not lie apart from the fixture");
    }
    let listed = (fixture.files.iter().map(|name| (&fixture.root, name)))
        .chain(names.into_iter().map(|name| (root, name)));
    for (root, name) in listed {
        let file = snapshot.files.get(&format!("{case}/{root}/{name}"));
        if !file.is_some_and(|file| file.mode.starts_with("100")) {
            return Err(format!("the listed file {root}/{name} is missing"));
        }
    }
    Ok(manifest)
}

fn plain(path: &str) -> bool {
    contained(path) && !path.split('/').any(|part| part == "__pycache__")
}

/// Where the public command looks names up: `unittest discover` puts its
/// start directory before the working directory, which `-m` put first.
fn public_roots(command: &[String], repository: &str) -> Result<Vec<String>, String> {
    let words: Vec<&str> = command.iter().map(String::as_str).collect();
    let words = words.strip_prefix(&["python"]).unwrap_or(&[]);
    let words = words.strip_prefix(&["-B"]).unwrap_or(words);
    match words {
        ["-m", "unittest", "discover", "-s", start, "-p", _] if *start == "." => {
            Ok(vec![repository.into()])
        }
        ["-m", "unittest", "discover", "-s", start, "-p", _] if plain(start) => {
            Ok(vec![format!("{repository}/{start}"), repository.into()])
        }
        _ => Err("unknown public command".into()),
    }
}

/// Where the hidden program looks names up: `-I -c` gives it the standard
/// library alone, and the workspace is what it adds itself.
fn program_roots(program: &[u8], repository: &str) -> Result<Vec<String>, String> {
    let text = std::str::from_utf8(program).map_err(|_| "the hidden program is not UTF-8")?;
    let mut roots = Vec::new();
    for line in text.lines().filter(|line| line.contains("sys.path")) {
        match line.trim_end() {
            r#"sys.path.append("/workspace")"# | r#"sys.path.insert(0, "/workspace")"# => {
                roots = vec![repository.to_string()];
            }
            _ => return Err("the hidden program changes sys.path in an unknown way".into()),
        }
    }
    Ok(roots)
}
