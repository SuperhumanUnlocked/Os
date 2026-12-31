//! Resolution contexts, selective refresh and completeness (BL-207 AP-3b).
//! The coding cases are small copies in the form their owners give them; the
//! statements of the owners are repeated here on purpose.

use super::*;

const CASES: &str = "os_organism/E3/assessment/instruments/coding/cases";
const POOL: &str = "os_organism/E3/assessment/instruments/coding/pool.json";
const ITEMS: &str = "os_organism/E3/assessment/instruments/coding/items.py";
const LOADER: &str = "os_organism/E3/assessment/instruments/sandbox/contract.py";
const DRIVER: &str = "os_organism/E3/assessment/instruments/sandbox/driver.py";
const COMPOSE: &str = "os_organism/E3/assessment/instruments/sandbox/compose.yaml";
const LAUNCH: &str = r#"["python", "-I", "-B", "-c", hidden[spec["program"]]]"#;

/// Files that change from step to step.
pub(super) type Tree = BTreeMap<String, String>;

fn image() -> String {
    format!("python@sha256:{}", "a".repeat(64))
}

/// What names, loads and starts a case, as far as the Guard knows it.
fn owners(cases: &[&str]) -> Tree {
    let pool: Vec<Value> = cases
        .iter()
        .map(|id| json!({"case": id, "weight": 1}))
        .collect();
    let items = [
        r#"CASES_DIR = Path(__file__).with_name("cases")"#,
        r#"POOL_SCHEMA = "coding-pool-v1""#,
        "load_case(CASES_DIR / case_id)",
        "if case.case_id != case_id:",
        "STRICT_PRELUDE + case.hidden[program]",
    ];
    let driver = [
        r#"WORKSPACE = "/workspace/""#,
        "sandbox.write_file(WORKSPACE + path, contents)",
        r#"list(manifest["public"]["command"])"#,
        LAUNCH,
    ];
    let loader = "MANIFEST_NAME = \"case.json\"\nCASE_SCHEMA = \"gepetto.sandbox_case/1\"\n";
    let compose = format!("    image: {}\n    working_dir: /workspace\n", image());
    [
        (
            POOL,
            json!({"schema": "coding-pool-v1", "cases": pool}).to_string(),
        ),
        (ITEMS, items.join("\n") + "\n"),
        (LOADER, loader.into()),
        (DRIVER, driver.join("\n") + "\n"),
        (COMPOSE, compose),
        (INIT, String::new()),
    ]
    .map(|(path, text)| (path.to_string(), text))
    .into()
}

fn manifest(id: &str) -> Value {
    json!({
        "schema": "gepetto.sandbox_case/1", "id": id, "image": image(),
        "fixture": {"root": "repository", "files": ["solution.py", "tests/checks.py"]},
        "allowed_writes": ["solution.py"],
        "public": {"command": ["python", "-B", "-m", "unittest", "discover",
                               "-s", "tests", "-p", "checks.py"]},
        "hidden": {"kind": "program", "root": "hidden", "program": "program.py",
                   "input": "input.json", "expected": "expected.json"},
        "limits": {"seconds": 5},
    })
}

fn case(id: &str) -> Tree {
    [
        ("case.json", manifest(id).to_string()),
        ("repository/solution.py", format!("NAME = '{id}'\n")),
        ("repository/tests/checks.py", "import solution\n".into()),
        (
            "hidden/program.py",
            "sys.path.append(\"/workspace\")\nimport solution\n".into(),
        ),
        ("hidden/input.json", "{}".into()),
        ("hidden/expected.json", "{}".into()),
    ]
    .map(|(path, text)| (in_case(id, path), text))
    .into()
}

pub(super) fn in_case(id: &str, path: &str) -> String {
    format!("{CASES}/{id}/{path}")
}

pub(super) fn view(id: &str, view: &str) -> String {
    format!("Python:{CASES}/{id}#{view}")
}

/// Two cases and a module of the Product with the name of theirs.
pub(super) fn two_cases() -> Tree {
    let mut tree = owners(&["add", "sum"]);
    tree.extend(case("add"));
    tree.extend(case("sum"));
    tree.insert("solution.py".into(), "WRONG = 1\n".into());
    tree
}

fn tree(files: &[(&str, &str)]) -> Tree {
    (files.iter())
        .map(|(path, text)| (path.to_string(), text.to_string()))
        .collect()
}

/// An installation that analyzes one tree after the other, and checks each
/// published delta (evidence case C25).
struct Steps {
    lab: Lab,
    adapter: Imports<'static>,
    held: Option<AnalysisResult>,
    known: Vec<Block>,
}

impl Steps {
    fn new(tree: &Tree) -> (Self, AnalysisResult) {
        let files: Vec<(&str, &str)> = tree.iter().map(|(p, t)| (&p[..], &t[..])).collect();
        let mut steps = Self {
            lab: Lab::new(&files),
            adapter: shallow(),
            held: None,
            known: Vec::new(),
        };
        let first = steps.analyze();
        (steps, first)
    }

    /// Make the main worktree and a new commit exactly `tree`.
    fn commit(&self, tree: &Tree) {
        let listed = self.lab.rig.git(&["ls-files"]);
        for path in listed.lines().filter(|path| !tree.contains_key(*path)) {
            std::fs::remove_file(self.lab.rig.main.join(path)).unwrap();
        }
        let files: Vec<(&str, &str)> = tree.iter().map(|(p, t)| (&p[..], &t[..])).collect();
        self.lab.rig.commit(&files);
    }

    fn step(&mut self, tree: &Tree) -> AnalysisResult {
        self.commit(tree);
        self.analyze()
    }

    fn request(&self, parts: Value) -> Value {
        let mut request = analyze(commit(&self.lab.head()), json!({"depth": "L1"}));
        merge(&mut request, parts);
        request
    }

    fn compare(&self) -> AnalysisResult {
        let starts = self.adapter.starts.get();
        let compare = self.request(json!({"operation": "COMPARE"}));
        let result = self.lab.ask(&compare, &self.adapter);
        assert_eq!(self.adapter.starts.get(), starts, "COMPARE starts nothing");
        result
    }

    /// The published result of `HEAD`: its delta on the last one is what the
    /// store then holds, and what an empty store would have given.
    fn analyze(&mut self) -> AnalysisResult {
        self.adapter.asked.borrow_mut().clear();
        let result = self.lab.ask(&self.request(json!({})), &self.adapter);
        let held: Vec<&Block> = self.known.iter().collect();
        let applied = match result.delivery {
            Some(Delivery::Delta) => compare::apply(&held, blocks(&result), &result.changes),
            _ => blocks(&result).to_vec(),
        };
        if let Some(last) = &self.held {
            assert_eq!(result.delivery, Some(Delivery::Delta));
            assert_eq!(result.base_id, last.result_id);
        }
        let reopened: Vec<Block> = (self.lab.current("lane_1").payload.blocks.into_iter())
            .map(|stored| stored.block)
            .collect();
        assert_eq!(applied, reopened);

        let structure = self.lab.structure("lane_1");
        let aside = structure.with_extension("aside");
        std::fs::rename(&structure, &aside).unwrap();
        let independent = shallow_of(self.adapter.version);
        let fresh = self
            .lab
            .ask(&self.request(json!({"publish": false})), &independent);
        std::fs::rename(&aside, &structure).unwrap();
        assert_eq!(fresh.metrics.reference, "ABSENT");
        assert_eq!(applied, blocks(&fresh));
        assert_eq!(result.result_id, fresh.result_id);
        self.known = applied;
        self.held = Some(result.clone());
        result
    }

    fn asked(&self) -> Vec<String> {
        self.adapter.asked.borrow().clone()
    }

    /// The links of `path` in `context`, as they are held now.
    fn links(&self, context: &str, path: &str) -> Vec<&str> {
        let mut own = self.known.iter();
        let block = own.find(|block| (&block.context[..], &block.path[..]) == (context, path));
        let edges = &block
            .unwrap_or_else(|| panic!("{context} {path}"))
            .facts
            .edges;
        edges.iter().map(|edge| &edge.target_path[..]).collect()
    }
}

fn shallow() -> Imports<'static> {
    shallow_of("1")
}

/// Answers imports only: another file's body cannot matter to it.
fn shallow_of(version: &'static str) -> Imports<'static> {
    Imports {
        depth: Depth::L1,
        version,
        ..Imports::default()
    }
}

pub(super) fn change<'r>(result: &'r AnalysisResult, context: &str, path: &str) -> &'r Change {
    let mut found = result.changes.iter();
    found
        .find(|change| change.context == context && change.path.as_deref() == Some(path))
        .unwrap_or_else(|| panic!("{context} {path}: {:?}", result.changes))
}

/// The contexts whose hash changed.
fn moved_contexts(result: &AnalysisResult) -> Vec<&str> {
    (result.changes.iter())
        .filter(|change| change.kind == ChangeKind::Context)
        .map(|change| &change.context[..])
        .collect()
}

/// (code, context, path) of every gap of the scope.
fn open_ends(result: &AnalysisResult) -> Vec<(GapCode, &str, &str)> {
    (result.gaps.iter())
        .map(|gap| {
            let context = gap.context.as_deref().unwrap_or("");
            (gap.code, context, gap.path.as_deref().unwrap_or(""))
        })
        .collect()
}

// --- contexts ---------------------------------------------------------------

/// Evidence case C09: `solution` of a case is that case's file, in public and
/// for the hidden program, in both directions; never another case's or the
/// Product's. One case asked for alone has the facts it has among all.
#[test]
fn a_coding_case_sees_its_own_files_only() {
    let mut files = two_cases();
    files.insert("main.py".into(), "import solution\n".into());
    // The working directory comes after the start directory of the tests.
    let mut nearer = manifest("sum");
    nearer["fixture"]["files"] = json!(["solution.py", "tests/checks.py", "tests/solution.py"]);
    files.insert(in_case("sum", "case.json"), nearer.to_string());
    files.insert(
        in_case("sum", "repository/tests/solution.py"),
        "T = 1\n".into(),
    );
    let (steps, first) = Steps::new(&files);
    assert_eq!(first.status, Status::Complete, "{first:?}");
    assert_eq!(first.metrics.adapter_starts, 1, "one run for all contexts");
    let [add, sum] = ["add", "sum"].map(|id| in_case(id, "repository/solution.py"));
    let beside = in_case("sum", "repository/tests/solution.py");
    let checks = |id| in_case(id, "repository/tests/checks.py");
    let program = |id| in_case(id, "hidden/program.py");
    assert_eq!(steps.links(&view("add", "public"), &checks("add")), [&add]);
    assert_eq!(steps.links(&view("add", "hidden"), &program("add")), [&add]);
    assert_eq!(
        steps.links(&view("sum", "public"), &checks("sum")),
        [&beside]
    );
    assert_eq!(steps.links(&view("sum", "hidden"), &program("sum")), [&sum]);
    assert_eq!(steps.links("Python", "main.py"), ["solution.py"]);

    let current = steps.lab.current("lane_1");
    let users = |context: &str, path: &str| -> Vec<String> {
        current
            .consumers(context, path)
            .map(str::to_string)
            .collect()
    };
    assert_eq!(
        users(&view("add", "public"), &add),
        [program("add"), checks("add")]
    );
    assert_eq!(users(&view("sum", "public"), &sum), [program("sum")]);
    assert_eq!(users("Python", "solution.py"), ["main.py"]);
    assert!(users("Python", &add).is_empty());

    let own: Vec<Block> = (steps.known.iter())
        .filter(|block| block.path.starts_with(&in_case("add", "")))
        .cloned()
        .collect();
    std::fs::remove_dir_all(steps.lab.structure("lane_1")).unwrap();
    let scope = json!({"scope": {"kind": "paths", "paths": [in_case("add", "")]}});
    let alone = steps.lab.ask(&steps.request(scope), &shallow());
    assert_eq!(blocks(&alone), own);
}

/// Evidence case C10: what no longer holds together is a gap of its case, its
/// facts are withdrawn with their old reach named, and the other case is not
/// even looked at again. Restored, everything is as before.
#[test]
fn a_case_that_does_not_hold_together_costs_itself_only() {
    let good = two_cases();
    let own = [view("add", "hidden"), view("add", "public")];
    let json_path = in_case("add", "case.json");
    let edited = |change: &dyn Fn(&mut Value)| {
        let mut document = manifest("add");
        change(&mut document);
        let mut files = good.clone();
        files.insert(json_path.clone(), document.to_string());
        files
    };
    let without = |path: &str| {
        let mut files = good.clone();
        files.remove(&in_case("add", path)).unwrap();
        files
    };
    let program = |text: &str| {
        let mut files = good.clone();
        files.insert(in_case("add", "hidden/program.py"), text.into());
        files
    };
    let both = &own[..];
    let public = &own[1..];
    let hidden = &own[..1];
    let (mut steps, first) = Steps::new(&good);
    for (name, files, broken) in [
        (
            "a listed provider is gone",
            without("repository/solution.py"),
            both,
        ),
        ("no manifest", without("case.json"), both),
        ("another id", edited(&|m| m["id"] = "sum".into()), both),
        (
            "another schema",
            edited(&|m| m["schema"] = "x/2".into()),
            both,
        ),
        ("another image", edited(&|m| m["image"] = "x".into()), both),
        ("an unknown field", edited(&|m| m["more"] = 1.into()), both),
        (
            "an escape",
            edited(&|m| m["fixture"]["root"] = "..".into()),
            both,
        ),
        (
            "unsorted",
            edited(&|m| {
                m["fixture"]["files"] = json!(["tests/checks.py", "solution.py"]);
            }),
            both,
        ),
        (
            "nested roots",
            edited(&|m| m["hidden"]["root"] = "repository/hidden".into()),
            both,
        ),
        (
            "another command",
            edited(&|m| m["public"]["command"][2] = "pytest".into()),
            public,
        ),
        (
            "hidden tests",
            edited(&|m| {
                m["hidden"] = json!({"kind": "tests", "root": "hidden", "files": ["program.py"],
                                 "command": ["python"]});
            }),
            hidden,
        ),
        (
            "another path",
            program("sys.path.append(\"/other\")\nimport solution\n"),
            hidden,
        ),
    ] {
        steps.commit(&files);
        let compared = steps.compare();
        let result = steps.analyze();
        let expected: Vec<_> = (broken.iter())
            .map(|context| (GapCode::ManifestInvalid, &context[..], &json_path[..]))
            .collect();
        assert_eq!(open_ends(&result), expected, "{name}");
        assert_eq!(open_ends(&compared), expected, "{name}");
        for block in steps
            .known
            .iter()
            .filter(|block| broken.contains(&block.context))
        {
            assert_eq!(block.depth, None, "{name}: {}", block.path);
            assert!(block.facts.edges.is_empty(), "{name}");
        }
        for changed in result
            .changes
            .iter()
            .filter(|change| change.kind != ChangeKind::Added)
        {
            assert!(own.contains(&changed.context), "{name}: {changed:?}");
        }
        assert!(
            moved_contexts(&result)
                .iter()
                .any(|c| broken.iter().any(|b| b == c)),
            "{name}"
        );
        assert!(
            steps.asked().iter().all(|path| path.contains("/add/")),
            "{name}"
        );
        if name == "a listed provider is gone" {
            let gone = change(&result, &own[1], &in_case("add", "repository/solution.py"));
            assert_eq!(gone.kind, ChangeKind::Removed);
            assert_eq!(gone.consumers.len(), 2, "its old reach");
        }
        let restored = steps.step(&good);
        assert_eq!(restored.status, Status::Complete, "{name}");
        let coverage = [&first, &restored].map(|r| r.coverage.clone());
        assert_eq!(coverage[0], coverage[1], "{name}");
    }

    // A search root that still is one: only this case is looked at again.
    let moved = edited(&|m| {
        m["public"]["command"][6] = ".".into();
    });
    let result = steps.step(&moved);
    assert_eq!(moved_contexts(&result), [&own[0], &own[1]]);
    assert_eq!(result.status, Status::Complete);
    steps.step(&good);

    // A source beside the listed ones is in no context, and said to be.
    let extra = in_case("add", "repository/extra.py");
    let mut files = good.clone();
    files.insert(extra.clone(), String::new());
    let result = steps.step(&files);
    assert_eq!(
        open_ends(&result),
        [(GapCode::UnlistedInput, &own[1][..], &extra[..])]
    );
    assert!(steps.known.iter().all(|block| block.path != extra));
}

/// The shared launch rule belongs to every case: a change of its owner has
/// all of them looked at again, and nobody else; one that takes a known
/// statement away leaves every case without a rule. A case the pool does not
/// name is not bound.
#[test]
fn the_shared_rule_is_checked_for_every_case() {
    let good = two_cases();
    let (mut steps, _) = Steps::new(&good);
    let views = ["add", "sum"].map(|id| [view(id, "hidden"), view(id, "public")]);
    let views = views.concat();
    let mut files = good.clone();
    for owner in [ITEMS, LOADER, DRIVER, COMPOSE] {
        files.get_mut(owner).unwrap().push_str("# more\n");
        let result = steps.step(&files);
        assert_eq!(moved_contexts(&result), views, "{owner}");
        assert_eq!(result.status, Status::Complete, "{owner}");
        let asked = steps.asked();
        assert_eq!(
            asked.iter().filter(|path| path.contains("/cases/")).count(),
            6,
            "{owner}"
        );
        assert!(
            asked
                .iter()
                .all(|path| path.contains("/cases/") || path == owner),
            "{asked:?}"
        );
    }
    let mut files = good.clone();
    let driver = files.get_mut(DRIVER).unwrap();
    *driver = driver.replace(LAUNCH, r#"["python", "-c", program]"#);
    let result = steps.step(&files);
    assert_eq!(codes(&result), [GapCode::ManifestInvalid; 4]);
    assert!(
        result.gaps[0].detail.contains("unknown launch rule"),
        "{:?}",
        result.gaps
    );

    let mut files = good.clone();
    files.insert(POOL.into(), owners(&["add"])[POOL].clone());
    let result = steps.step(&files);
    assert_eq!(
        (result.gaps.iter())
            .map(|gap| gap.context.as_deref().unwrap())
            .collect::<Vec<_>>(),
        [&views[2], &views[3]]
    );
}

/// The files a rule is read from are bound like sources: one that changes
/// while a worktree is analyzed is drift.
#[test]
fn a_manifest_edited_during_the_analysis_is_drift() {
    let (steps, _) = Steps::new(&two_cases());
    let source = steps.lab.owned("worktree", json!({"changes": []}));
    for path in [POOL, COMPOSE, &in_case("add", "case.json")] {
        let place = steps.lab.rig.main.join(path);
        let known = std::fs::read(&place).unwrap();
        let edit = Imports {
            during: &|| std::fs::write(&place, "{}").unwrap(),
            ..shallow_of("2")
        };
        let request = steps.request(json!({"source": source, "publish": false}));
        assert_eq!(
            codes(&steps.lab.ask(&request, &edit)),
            [GapCode::CandidateDrift],
            "{path}"
        );
        std::fs::write(&place, known).unwrap();
    }
}

/// A nested project outside the package chain sees itself alone, one inside
/// it the whole repository; a name that is nowhere stays a gap of its file.
#[test]
fn project_metadata_decides_what_a_nested_project_sees() {
    let files = tree(&[
        (INIT, ""),
        ("os_organism/tool/__init__.py", ""),
        ("os_organism/tool/pyproject.toml", "[project]\n"),
        ("os_organism/tool/run.py", "import shared\n"),
        ("fix/pyproject.toml", "[project]\n"),
        ("fix/app.py", "import near\nimport shared\n"),
        ("fix/near.py", ""),
        ("plain/app.py", "import shared\nimport near\n"),
        ("shared.py", ""),
    ]);
    let (mut steps, first) = Steps::new(&files);
    let contexts: Vec<&str> = (first.coverage.as_ref().unwrap().contexts.iter())
        .map(|known| &known.context[..])
        .collect();
    assert_eq!(
        contexts,
        ["Python", "Python#os_organism/tool", "Python:fix"]
    );
    assert_eq!(
        steps.links(contexts[1], "os_organism/tool/run.py"),
        ["shared.py"]
    );
    assert_eq!(steps.links(contexts[2], "fix/app.py"), ["fix/near.py"]);
    assert_eq!(
        steps.links("Python", "plain/app.py"),
        ["shared.py"],
        "a directory alone hides nothing"
    );
    // A provider that two contexts share names the users of both.
    let current = steps.lab.current("lane_1");
    let users: Vec<&str> = current.consumers("Python", "shared.py").collect();
    assert_eq!(users, ["os_organism/tool/run.py", "plain/app.py"]);

    // Its own metadata concerns it, and the project around it not.
    let mut next = files.clone();
    next.insert(
        "os_organism/tool/pyproject.toml".into(),
        "[project]\n# more\n".into(),
    );
    assert_eq!(
        moved_contexts(&steps.step(&next)),
        ["Python#os_organism/tool"]
    );
    // Without its metadata the directory is one like any other.
    next.remove("fix/pyproject.toml");
    let result = steps.step(&next);
    assert_eq!(
        steps.links("Python", "fix/app.py"),
        ["fix/near.py", "shared.py"]
    );
    assert_eq!(
        change(&result, "Python:fix", "fix/near.py").kind,
        ChangeKind::Removed
    );
}

// --- refresh ----------------------------------------------------------------

/// Evidence case C23, AP-3 §6.2: nothing starts for the same input; a changed
/// file is analyzed alone where only its own text can matter; what decides
/// lookups has its whole context analyzed once, and no other.
#[test]
fn only_what_a_change_can_reach_is_analyzed_again() {
    let mut files = tree(&[
        (INIT, ""),
        ("app/consumer.py", "import provider\n"),
        ("app/other.py", "import provider\n"),
        ("app/provider.py", "VALUE = 1\n"),
        ("fix/pyproject.toml", ""),
        ("fix/app.py", "import near\n"),
        ("fix/near.py", ""),
    ]);
    let (mut steps, _) = Steps::new(&files);
    let mut expect = |name: &str, files: &Tree, asked: &[&str], contexts: &[&str]| {
        let starts = steps.adapter.starts.get();
        let result = steps.step(files);
        assert_eq!(
            steps.adapter.starts.get() - starts,
            u32::from(!asked.is_empty()),
            "{name}"
        );
        if !asked.is_empty() {
            assert_eq!(steps.asked(), asked, "{name}");
        }
        assert_eq!(
            result.metrics.refreshed_blocks,
            asked.len() as u64,
            "{name}"
        );
        assert_eq!(moved_contexts(&result), contexts, "{name}");
    };
    let python = ["app/consumer.py", "app/other.py", "app/provider.py", INIT];
    expect("the same", &files, &[], &[]);
    files.insert("README.md".into(), "text\n".into());
    expect("no input", &files, &[], &[]);
    files.insert("app/provider.py".into(), "VALUE = 2\n".into());
    expect("a body", &files, &["app/provider.py"], &[]);
    files.insert("fix/near.py".into(), "N = 1\n".into());
    expect("an isolated body", &files, &["fix/near.py"], &[]);
    files.insert(INIT.into(), "import app\n".into());
    expect("a package marker", &files, &python, &["Python"]);
    files.insert("pytest.ini".into(), "[pytest]\n".into());
    expect("a setting", &files, &python, &["Python"]);
    files.insert("fix/new.py".into(), "".into());
    expect(
        "an isolated member",
        &files,
        &["fix/app.py", "fix/near.py", "fix/new.py"],
        &["Python:fix"],
    );

    // Another version of the analyzer: everything, from identical sources.
    steps.adapter.version = "2";
    let result = steps.analyze();
    assert_eq!(result.metrics.reused_blocks, 0);
    assert_eq!(moved_contexts(&result), ["Python", "Python:fix"]);

    // The depth of the request decides, not what the adapter could: at L1
    // another file's body matters to nobody.
    let deep = Imports {
        depth: Depth::L2,
        ..Imports::default()
    };
    steps.lab.ask(&steps.request(json!({})), &deep);
    files.insert("app/provider.py".into(), "VALUE = 3\n".into());
    steps.commit(&files);
    let result = steps.lab.ask(&steps.request(json!({})), &deep);
    assert_eq!(*deep.asked.borrow(), ["app/provider.py"]);
    assert_eq!(moved_contexts(&result), [""; 0]);
    let published = steps.lab.stored();

    // What was published at L1 is no reference for L2, and L2 facts of a part
    // of it do not go beside it.
    let refuse = |steps: &Steps, changes: Value| {
        let (starts, before) = (deep.starts.get(), steps.lab.stored());
        let refused = steps.lab.ask(&steps.request(changes), &deep);
        assert_eq!(
            (refused.status, codes(&refused)),
            (Status::Failed, vec![GapCode::UnsupportedDepth])
        );
        assert!(refused.gaps[0].detail.contains("publish false"));
        assert_eq!(deep.starts.get(), starts);
        assert!(steps.lab.stored() == before);
    };
    let starts = deep.starts.get();
    let part = json!({"kind": "paths", "paths": ["app/"]});
    refuse(&steps, json!({"depth": "L2", "scope": part.clone()}));
    let mut compare = steps.request(json!({"operation": "COMPARE", "depth": "L2"}));
    let compared = steps.lab.ask(&compare, &deep);
    assert_eq!(codes(&compared), [GapCode::ReferenceMismatch]);
    compare["depth"] = "L1".into();
    let compared = steps.lab.ask(&compare, &deep);
    assert_eq!(compared.status, Status::Complete, "{:?}", compared.gaps);
    assert_eq!(deep.starts.get(), starts, "neither starts anything");
    let quiet = steps.request(json!({"depth": "L2", "publish": false}));
    let result = steps.lab.ask(&quiet, &deep);
    assert_eq!(result.delivery, Some(Delivery::Full));
    assert_eq!((result.metrics.reused_blocks, result.changes.len()), (0, 0));
    assert!(blocks(&result).iter().all(|b| b.depth == Some(Depth::L2)));
    assert!(steps.lab.stored() == published);

    // For all that is stored it takes the place of the L1 facts, and L1 does
    // not come back, neither for a part nor for all.
    let result = steps.lab.ask(&steps.request(json!({"depth": "L2"})), &deep);
    assert!(result.metrics.published, "{:?}", result.gaps);
    assert_eq!(result.delivery, Some(Delivery::Full));
    assert_eq!((result.metrics.reused_blocks, result.changes.len()), (0, 0));
    let stored = steps.lab.current("lane_1").payload;
    assert!(stored.scopes.iter().all(|known| known.depth == Depth::L2));
    assert!((stored.blocks.iter()).all(|stored| stored.block.depth == Some(Depth::L2)));
    refuse(&steps, json!({"depth": "L1"}));
    refuse(&steps, json!({"depth": "L1", "scope": part}));

    // Published at L2, a body has its whole context analyzed again.
    files.insert("app/provider.py".into(), "VALUE = 4\n".into());
    steps.commit(&files);
    steps.lab.ask(&steps.request(json!({"depth": "L2"})), &deep);
    assert_eq!(*deep.asked.borrow(), python);
}

/// AP-3 §8.3 *Invalidation · 3b*, evidence case C24: the provider goes, comes
/// back and gets a rival, and the consumer is never edited. Its link follows,
/// and the change always names whom the provider had.
#[test]
fn a_provider_goes_returns_and_is_shadowed_under_an_unchanged_consumer() {
    let good = tree(FILES);
    let (mut steps, _) = Steps::new(&good);
    let mut files = good.clone();
    files.remove(PROVIDER);
    steps.commit(&files);
    let compared = steps.compare();
    let gone = change(&compared, "Python", PROVIDER);
    assert_eq!(
        (gone.kind, &gone.consumers[..]),
        (ChangeKind::Removed, &[CONSUMER.to_string()][..])
    );
    assert!(gone.consumers_complete);
    let current = steps.lab.current("lane_1");
    assert_eq!(
        current.consumers("Python", PROVIDER).count(),
        1,
        "until reconciled"
    );

    // An answer that still has the old target is refused.
    let stale = Imports {
        twist: |claims| {
            let facts = claims.get_mut(CONSUMER).unwrap();
            let span = facts.gaps.remove(0).span.unwrap();
            facts.edges.push(Edge {
                source: node_key(CONSUMER),
                relation: Relation::Imports,
                target: node_key(PROVIDER),
                target_path: PROVIDER.into(),
                conditions: Vec::new(),
                expression: "import provider as p".into(),
                evidence: vec![0],
            });
            facts.evidence.push(Evidence {
                span,
                analyzer: "fixture-imports".into(),
                analyzer_version: "1".into(),
                confidence: Confidence::Exact,
                method: "line".into(),
            });
        },
        ..shallow()
    };
    let refused = steps
        .lab
        .ask(&steps.request(json!({"publish": false})), &stale);
    assert_eq!(codes(&refused), [GapCode::AdapterFailed]);
    assert!(
        refused.gaps[0].detail.contains("cannot see"),
        "{:?}",
        refused.gaps
    );

    let removed = steps.analyze();
    assert_eq!(change(&removed, "Python", PROVIDER).consumers, [CONSUMER]);
    assert_eq!(
        change(&removed, "Python", CONSUMER).aspects,
        [contract::Aspect::Facts]
    );
    let consumer = block(&removed, CONSUMER);
    assert!(consumer.facts.edges.is_empty());
    assert_eq!(consumer.facts.gaps[0].code, GapCode::Unresolved);

    let restored = steps.step(&good);
    assert_eq!(steps.links("Python", CONSUMER), [PROVIDER]);
    assert_eq!(restored.status, Status::Complete);

    files = good.clone();
    files.insert("provider.py".into(), "VALUE = 2\n".into());
    let shadowed = steps.step(&files);
    let consumer = block(&shadowed, CONSUMER);
    assert!(consumer.facts.edges.is_empty());
    assert_eq!(consumer.facts.gaps[0].candidates, ["provider.py", PROVIDER]);

    // A move is a removal and an addition; the old side keeps its reach.
    steps.step(&good);
    files = good.clone();
    let text = files.remove(PROVIDER).unwrap();
    files.insert("app/renamed.py".into(), text);
    let moved = steps.step(&files);
    assert_eq!(change(&moved, "Python", PROVIDER).consumers, [CONSUMER]);
    let new = change(&moved, "Python", "app/renamed.py");
    assert_eq!(
        (new.kind, new.consumers_complete),
        (ChangeKind::Added, false)
    );
}

/// Evidence case C18: another text with the same import, an import that is
/// proven gone, and an answer that is missing are three different things.
#[test]
fn a_removed_link_is_not_a_missing_observation() {
    let mut files = tree(FILES);
    let (mut steps, first) = Steps::new(&files);
    let link = block(&first, CONSUMER).facts.edges[0].clone();
    files.insert(
        CONSUMER.into(),
        "import provider as p\n\nprint(p.VALUE + 1)\n".into(),
    );
    let edited = steps.step(&files);
    let consumer = change(&edited, "Python", CONSUMER);
    assert_eq!(
        (consumer.kind, &consumer.aspects[..]),
        (ChangeKind::Changed, &[contract::Aspect::Content][..])
    );
    assert_eq!(
        block(&edited, CONSUMER).facts.edges,
        std::slice::from_ref(&link)
    );
    assert_eq!(
        (&link.source[..], &link.target_path[..]),
        (&node_key(CONSUMER)[..], PROVIDER)
    );

    // Nobody answers for the changed file: no claim that the link is gone.
    files.insert(CONSUMER.into(), "print(1)\n".into());
    steps.commit(&files);
    let silent = Imports {
        twist: |claims| claims.clear(),
        ..shallow()
    };
    let missing = steps
        .lab
        .ask(&steps.request(json!({"publish": false})), &silent);
    let consumer = change(&missing, "Python", CONSUMER);
    assert_eq!(consumer.kind, ChangeKind::Invalidated);
    assert_eq!(codes(&missing), [GapCode::AdapterFailed]);
    assert_eq!(block(&missing, CONSUMER).depth, None);
    let coverage = &missing.coverage.as_ref().unwrap().contexts[0];
    assert_eq!(
        (coverage.analyzed, coverage.files),
        (2, 3),
        "the others still hold"
    );

    let proven = steps.analyze();
    let consumer = change(&proven, "Python", CONSUMER);
    assert_eq!(consumer.kind, ChangeKind::Changed);
    assert_eq!(
        consumer.aspects,
        [contract::Aspect::Content, contract::Aspect::Facts]
    );
    assert_eq!(block(&proven, CONSUMER).depth, Some(Depth::L1));
    assert!(proven.gaps.is_empty() && block(&proven, CONSUMER).facts.edges.is_empty());
}

// --- completeness -----------------------------------------------------------

/// AP-3 §6.3: consumers are complete per namespace. An open end takes the
/// claim from those that share the files, not from a context apart; neither a
/// part of the repository nor facts of another state give it.
#[test]
fn an_open_end_takes_completeness_from_its_own_namespace_only() {
    let good = tree(&[
        (INIT, ""),
        ("os_organism/tool/__init__.py", ""),
        ("os_organism/tool/pyproject.toml", ""),
        ("os_organism/tool/run.py", "import shared\n"),
        ("fix/pyproject.toml", ""),
        ("fix/app.py", "import near\n"),
        ("fix/near.py", ""),
        ("shared.py", ""),
    ]);
    // Whether the users of the two providers are known to be all.
    let claims = |files: &Tree| {
        let (steps, _) = Steps::new(files);
        let mut next = files.clone();
        for path in ["shared.py", "fix/near.py"] {
            next.insert(path.into(), "V = 2\n".into());
        }
        steps.commit(&next);
        let compared = steps.compare();
        assert_eq!(compared.changes.len(), 2, "{:?}", compared.changes);
        let near = change(&compared, "Python:fix", "fix/near.py");
        assert_eq!(near.consumers, ["fix/app.py"]);
        let shared = change(&compared, "Python", "shared.py");
        assert_eq!(shared.consumers, ["os_organism/tool/run.py"]);
        (shared.consumers_complete, near.consumers_complete)
    };
    let with = |path: &str, text: &str| {
        let mut files = good.clone();
        files.insert(path.into(), text.into());
        files
    };
    assert_eq!(claims(&good), (true, true));
    // Open in another context of the same namespace.
    assert_eq!(
        claims(&with("os_organism/tool/late.py", "import gone\n")),
        (false, true)
    );
    assert_eq!(claims(&with("fix/late.py", "import gone\n")), (true, false));
    // A language nobody answers for, inside and outside of the project.
    assert_eq!(claims(&with("run.ps1", "exit 0\n")), (false, true));
    assert_eq!(claims(&with("fix/run.ps1", "exit 0\n")), (false, false));
    // Where an unsupported file lies is not recorded: no claim at all.
    assert_eq!(claims(&with("query.sql", "SELECT 1;\n")), (false, false));

    // One project alone answers for itself.
    let (steps, _) = Steps::new(&good);
    std::fs::remove_dir_all(steps.lab.structure("lane_1")).unwrap();
    let only = json!({"scope": {"kind": "paths", "paths": ["fix/", "shared.py"]}});
    steps.lab.ask(&steps.request(only.clone()), &steps.adapter);
    let mut next = good.clone();
    next.insert("fix/near.py".into(), "V = 2\n".into());
    next.insert("shared.py".into(), "V = 2\n".into());
    steps.commit(&next);
    let mut parts = only;
    merge(&mut parts, json!({"operation": "COMPARE"}));
    let compared = steps.lab.ask(&steps.request(parts), &steps.adapter);
    assert!(change(&compared, "Python:fix", "fix/near.py").consumers_complete);
    assert!(!change(&compared, "Python", "shared.py").consumers_complete);

    // A later analysis of a part, in which names resolve differently.
    let (steps, _) = Steps::new(&good);
    let mut next = with("late.py", "");
    steps.commit(&next);
    let part = json!({"scope": {"kind": "paths", "paths": ["shared.py"]}});
    steps.lab.ask(&steps.request(part), &steps.adapter);
    next.insert("shared.py".into(), "V = 2\n".into());
    steps.commit(&next);
    let compared = steps.compare();
    assert!(!change(&compared, "Python", "shared.py").consumers_complete);
}
