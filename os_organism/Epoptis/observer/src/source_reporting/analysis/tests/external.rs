//! The real Python adapter in its real containment: staged by the lane
//! command, started by the Guard, made to misbehave by a hook in the staged
//! copy.

use super::*;
use crate::state::lock::InstanceLock;

#[path = "../../../../tests/support/lane.rs"]
pub(super) mod lane;

/// A lane whose staged adapter does what the file `mode` says before it
/// answers.
struct Staged {
    lab: Lab,
    machine: PathBuf,
    mode: PathBuf,
}

/// `twist` runs the rest of the mode on the answer. `stall` also starts a child that keeps `held` open. `edit` and `restore`
/// change a source while the analysis is open.
const HOOK: &str = r##"
        import os, subprocess
        base = BASE
        mode = open(os.path.join(base, "mode")).read()
        provider = os.path.join(base, "main tree", "app", "provider.py")
        if mode == "stall":
            hold = "import sys, time; held = open(sys.argv[1], 'w'); time.sleep(600)"
            subprocess.Popen([sys.executable, "-I", "-S", "-c", hold, os.path.join(base, "held")])
            while not os.path.exists(os.path.join(base, "held")):
                time.sleep(0.01)
            time.sleep(600)
        elif mode == "exit":
            sys.exit("a reason for people")
        elif mode == "no answer":
            print("[]")
            sys.exit(0)
        elif mode == "flood":
            sys.stderr.write("x" * (2 << 20))
        elif mode == "other job":
            answer_job = answer
            answer = lambda job: {**answer_job(job), "candidate": "sha256:" + "0" * 64}
        elif mode == "other bytes":
            answer_job = answer
            def answer(job):
                found = answer_job(job)
                found["results"][0]["sha256"] = "sha256:" + "0" * 64
                return found
        elif mode in ("edit", "restore"):
            known = open(provider).read()
            open(provider, "w").write("VALUE = 3\n")
            if mode == "restore":
                open(provider, "w", newline="").write(known)
        elif mode.startswith("twist\n"):
            answer_job = answer
            def answer(job):
                found = answer_job(job)
                exec(mode, {"found": found, "base": base, "twist": None, "json": json})
                return found
        elif mode == "no ty":
            def start(*asked):
                raise Broken("ty ended")
            Sessions.start = start
        elif mode == "one question":
            once, answered = Session.once, Session.answer
            def again(self, wanted):
                self.fail = True
                yield from once(self, wanted)
            def failed(self):
                message = answered(self)
                if isinstance(message.get("result"), list) and getattr(self, "fail", False):
                    self.fail = False
                    return {"id": message["id"], "error": {"code": -32603, "message": "a reason"}}
                return message
            Session.once, Session.answer = again, failed
        elif mode == "unfinished stub":
            import io
            once, whole, passes = Session.once, open, []
            def counted(self, wanted):
                passes.append("begun")
                yield from once(self, wanted)
                passes.append("done")
            def open(file, *how, **more):
                if len(passes) == 1 and "vendored" in str(file):
                    return io.StringIO("")
                return whole(file, *how, **more)
            Session.once = counted
        elif mode == "replace itself":
            open(__file__, "a").write("# changed\n")
"##;

impl Staged {
    fn new() -> Self {
        let lab = Lab::new(FILES);
        lab.context("lane_1", &NEVER);
        let base = lab.rig.base.path().to_path_buf();
        let hook = HOOK.trim().replace("BASE", &format!("{base:?}"));
        lane::furnish(&lab.rig.main, &hook);
        // As in a lane, where Git ignores them.
        std::fs::write(lab.rig.main.join(r".git\info\exclude"), ".venv/\n").unwrap();
        let config = base.join(r"Local\machine-config\observer.local.json");
        lane::stage(&lab.rig.main, &config);
        let machine = lab.structure("lane_1").parent().unwrap().to_path_buf();
        let staged = Self {
            lab,
            machine,
            mode: base.join("mode"),
        };
        staged.set("");
        staged
    }

    fn set(&self, mode: &str) {
        std::fs::write(&self.mode, mode).unwrap();
    }

    fn ask(&self, request: &Value) -> AnalysisResult {
        self.ask_within(request, Limits::RULED, &NEVER)
    }

    fn ask_within(
        &self,
        request: &Value,
        limits: Limits,
        cancelled: &'static AtomicBool,
    ) -> AnalysisResult {
        let mut context = self.lab.context("lane_1", cancelled);
        context.limits = limits;
        let result = run(&context, request.to_string().as_bytes()).unwrap();
        assert!(
            !self.machine.join(SCRATCH_DIR).exists(),
            "the scratch directory stays"
        );
        result
    }

    fn head(&self) -> Value {
        let depth = json!({"depth": "L1"});
        analyze(commit(&self.lab.head()), depth)
    }

    /// The child of a stalled adapter is gone: nobody holds its file.
    fn nothing_runs(&self) {
        let held = self.lab.rig.base.path().join("held");
        let patience = Instant::now() + Duration::from_secs(5);
        assert!(held.exists(), "no child was started");
        while std::fs::remove_file(&held).is_err() {
            assert!(Instant::now() < patience, "a child is alive");
            std::thread::sleep(Duration::from_millis(50));
        }
    }
}

fn seconds(adapter: u64, guard: u64) -> Limits {
    Limits {
        adapter: Duration::from_secs(adapter),
        guard: Duration::from_secs(guard),
    }
}

/// Another language's adapter, whose answers do not depend on Python's.
struct Scripts;

impl Adapter for Scripts {
    fn tool(&self) -> Tool {
        Tool {
            id: "fixture-scripts".into(),
            identity: sha256(b"scripts").unwrap(),
            language: Label::PowerShell,
            version: "1".into(),
        }
    }

    fn depth(&self) -> Depth {
        Depth::L1
    }

    fn relations(&self) -> Vec<Relation> {
        vec![Relation::Imports]
    }

    fn observe(&self, batch: &Batch) -> Observation {
        let answer = |path: &&str| (path.to_string(), Facts::default());
        Observation {
            claims: Ok(batch.targets.keys().map(answer).collect()),
            origins: None,
            defined: BTreeSet::new(),
            started: true,
            run: None,
        }
    }
}

/// Evidence case C14: an adapter that never answers, with a child of its own,
/// is ended with its whole tree at its deadline. It costs its language a gap,
/// not the other one its facts. The Guard's own deadline ends the operation.
#[test]
fn a_stalled_adapter_is_ended_and_costs_only_its_language() {
    let staged = Staged::new();
    staged.lab.rig.write(&[("app/run.ps1", "exit 0\n")]);
    staged.lab.rig.git(&["add", "app/run.ps1"]);
    staged.lab.rig.git(&["commit", "-q", "-m", "script"]);
    staged.set("stall");

    let mut context = staged.lab.context("lane_1", &NEVER);
    context.limits = seconds(3, 60);
    let bound = adapter::resolve(&Home {
        adapters: staged.machine.join(ADAPTERS_DIR),
        scratch: staged.machine.join(SCRATCH_DIR),
        root: &staged.lab.rig.main,
        release: None,
    });
    assert_eq!(bound.refused, BTreeMap::new());
    let request = AnalysisRequest::parse(staged.head().to_string().as_bytes()).unwrap();
    let both: [&dyn Adapter; 2] = [&bound.adapters[0], &Scripts];
    let result = answer(&context, &request, Some(&both)).unwrap();
    staged.nothing_runs();
    assert!(!staged.machine.join(SCRATCH_DIR).exists());
    assert_eq!(result.status, Status::Partial);
    let gap = &result.gaps[0];
    assert_eq!((result.gaps.len(), gap.code), (1, GapCode::AdapterFailed));
    assert_eq!(gap.detail, "no answer within 3 s");
    assert_eq!(
        (gap.context.as_deref(), gap.analyzer.as_deref()),
        (Some("Python"), Some("python"))
    );
    assert_eq!(block(&result, "app/run.ps1").depth, Some(Depth::L1));
    assert_eq!(block(&result, CONSUMER).depth, None);
    let run = &result.metrics.adapters[0];
    assert!((3000..20_000).contains(&run.wall_ms), "{run:?}");
    // The environment's launcher and the interpreter, twice.
    assert_eq!(run.processes, 4, "{run:?}");
    assert!(run.cpu_ms > 0 && run.peak_memory_bytes > 0, "{run:?}");

    let quiet = analyze(
        commit(&staged.lab.head()),
        json!({"publish": false, "depth": "L1"}),
    );
    let result = staged.ask_within(&quiet, seconds(60, 4), &NEVER);
    staged.nothing_runs();
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Failed, vec![GapCode::Limit])
    );
    assert_eq!(result.gaps[0].detail, "not done within 4 s");
    assert!(result.blocks.is_none());
}

/// Evidence case C13: a cancellation while the adapter runs ends its tree,
/// writes nothing and leaves the installation free for the next request.
#[test]
fn a_cancelled_adapter_run_leaves_nothing_behind() {
    static CANCEL: AtomicBool = AtomicBool::new(false);
    let staged = Staged::new();
    staged.set("stall");
    let held = staged.lab.rig.base.path().join("held");
    let request = staged.head();
    let result = std::thread::scope(|scope| {
        scope.spawn(|| {
            let patience = Instant::now() + Duration::from_secs(60);
            while !held.exists() && Instant::now() < patience {
                std::thread::sleep(Duration::from_millis(20));
            }
            CANCEL.store(true, Ordering::SeqCst);
        });
        staged.ask_within(&request, Limits::RULED, &CANCEL)
    });
    staged.nothing_runs();
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Cancelled, vec![GapCode::Cancelled])
    );
    assert!(result.blocks.is_none() && staged.lab.stored().is_none());
    staged.set("");
    let result = staged.ask(&request);
    assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
    assert!(result.metrics.published);
}

/// An adapter that fails, floods, answers another job or read other bytes
/// gives no fact, and the last published facts stay on file.
#[test]
fn an_answer_that_is_not_to_the_job_is_no_answer() {
    let staged = Staged::new();
    // What a killed run left; `ask` finds the scratch directory gone.
    let killed = staged.machine.join(SCRATCH_DIR).join("run-1-1");
    std::fs::create_dir_all(&killed).unwrap();
    std::fs::write(killed.join("job.json"), "{}").unwrap();
    staged.ask(&staged.head());
    let published = staged.lab.stored();
    staged.lab.rig.commit(&[(PROVIDER, "VALUE = 2\n")]);
    // The commit has the lane's own tools too: only the fixture's files count.
    let mut request = staged.head();
    merge(
        &mut request,
        json!({"publish": false, "scope": {"kind": "paths", "paths": ["app/"]}}),
    );
    for (mode, expected) in [
        ("exit", "it ended with exit code 1"),
        ("no answer", "its answer: "),
        ("flood", "its output is over the limit"),
        ("other job", "its answer is not to this job"),
        ("other bytes", ": it read other bytes"),
        ("replace itself", "the adapter changed while it ran"),
    ] {
        staged.set(mode);
        let result = staged.ask(&request);
        assert_eq!(
            (result.status, codes(&result)),
            (Status::Partial, vec![GapCode::AdapterFailed]),
            "{mode}"
        );
        assert!(
            result.gaps[0].detail.contains(expected),
            "{mode}: {result:?}"
        );
        assert!(blocks(&result).iter().all(|b| b.depth.is_none()), "{mode}");
        let said = &result.metrics.adapters[0].diagnostics;
        assert_eq!(said == "a reason for people", mode == "exit", "{said}");
    }
    assert!(staged.lab.stored() == published);
    // What replaced itself is not started again.
    let result = staged.ask(&request);
    assert_eq!(codes(&result), [GapCode::AdapterMissing]);
    assert_eq!(result.metrics.adapter_starts, 0);
}

/// The sequence of AP-3 §7.1 *identity at reuse, integrity at launch* for the
/// executable `file`, which another request changed the bytes of: facts on
/// file are answered without it, a changed source gets a gap each time and no
/// start, and its facts once the file is whole again. `change` commits another
/// text of `path`.
pub(super) fn checked_at_launch(
    file: &Path,
    path: &str,
    ask: impl Fn() -> AnalysisResult,
    change: impl Fn(),
) {
    let starts = |result: &AnalysisResult| result.metrics.adapter_starts;
    let whole = |result: &AnalysisResult, expected: u64| {
        assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
        assert_eq!(starts(result), expected);
    };
    whole(&ask(), 1);
    let bytes = std::fs::read(file).unwrap();
    std::fs::write(file, [&bytes[..], b"\n"].concat()).unwrap();
    whole(&ask(), 0);
    change();
    for _ in 0..2 {
        let result = ask();
        assert_eq!(codes(&result), [GapCode::AdapterFailed]);
        let name = file.file_name().unwrap().to_string_lossy();
        let expected = format!("it was not started: {name} is not the file of its receipt");
        assert_eq!(result.gaps[0].detail, expected);
        assert_eq!((starts(&result), result.metrics.adapters.len()), (0, 0));
        assert_eq!(block(&result, path).depth, None);
    }
    std::fs::write(file, bytes).unwrap();
    whole(&ask(), 1);
    assert!(block(&ask(), path).depth.is_some());
    whole(&ask(), 0);
}

/// The executable `file` changes while the adapter runs for the changed source
/// `path`: the answer is discarded, nothing of it is stored, and it is asked
/// for again. `calm` ends the changing.
pub(super) fn changed_while_it_ran(
    lab: &Lab,
    file: &Path,
    path: &str,
    ask: impl Fn() -> AnalysisResult,
    calm: impl Fn(),
) {
    let bytes = std::fs::read(file).unwrap();
    let name = file.file_name().unwrap().to_string_lossy();
    let changed = format!("{name} is not the file of its receipt");
    let without_facts = |why: &str, starts: u64| {
        let result = ask();
        assert_eq!(codes(&result), [GapCode::AdapterFailed]);
        assert_eq!(result.gaps[0].detail, format!("{why}: {changed}"));
        assert_eq!(result.metrics.adapter_starts, starts);
        let stored = lab.current("lane_1").payload.blocks;
        let stored = stored.iter().find(|known| known.block.path == path);
        for block in [block(&result, path), &stored.unwrap().block] {
            assert_eq!(block.depth, None);
            let facts = &block.facts;
            assert!(facts.edges.is_empty() && facts.evidence.is_empty() && facts.gaps.is_empty());
        }
    };
    without_facts("the adapter changed while it ran", 1);
    calm();
    without_facts("it was not started", 0);
    std::fs::write(file, bytes).unwrap();
    let result = ask();
    assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
    assert_eq!(result.metrics.adapter_starts, 1);
    assert!(block(&result, path).depth.is_some());
}

/// The analyzer a package names counts like its host: see
/// [`checked_at_launch`] and [`changed_while_it_ran`].
#[test]
fn the_tool_is_checked_around_a_start_and_not_for_a_reuse() {
    let staged = Staged::new();
    let tool = staged.lab.rig.main.join(r".venv\Scripts\ty.exe");
    let request = || {
        let mut request = staged.head();
        let scope = json!({"scope": {"kind": "paths", "paths": ["app/"]}, "delivery": "FULL"});
        merge(&mut request, scope);
        request
    };
    let change = |text: &str| staged.lab.rig.commit(&[(PROVIDER, text)]);
    checked_at_launch(
        &tool,
        PROVIDER,
        || staged.ask(&request()),
        || {
            change("VALUE = 2\n");
        },
    );
    // Its answer has a link, which goes with the rest.
    change("import consumer\n");
    staged.set(&format!("twist\nopen({tool:?}, 'ab').write(b'x')"));
    let ask = || staged.ask(&request());
    changed_while_it_ran(&staged.lab, &tool, PROVIDER, ask, || staged.set(""));
}

/// Work package C3d with the real adapter: a source it finds changed is
/// drift, an edit undone in time a stated limit; a held store starts none.
#[test]
fn a_source_changed_under_the_adapter_and_a_held_store() {
    let staged = Staged::new();
    let untracked = |path: &str| {
        let text = std::fs::read_to_string(staged.lab.rig.main.join(path)).unwrap();
        changed("ADDED", raw(path, &text, "UNTRACKED"))
    };
    // The lane's own tools lie in the tree and belong to its view.
    let tools = [
        untracked("os_organism/Epoptis/language_adapters/python/adapter.py"),
        untracked("os_organism/Epoptis/dependency_reporting/Invoke-Observer.ps1"),
    ];
    let source = staged.lab.owned("worktree", json!({ "changes": tools }));
    let scope = json!({"kind": "paths", "paths": ["app/"]});
    let request = analyze(source, json!({"depth": "L1", "scope": scope}));
    staged.set("edit");
    let result = staged.ask(&request);
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Failed, vec![GapCode::CandidateDrift])
    );
    assert!(staged.lab.stored().is_none() && result.blocks.is_none());
    staged.lab.rig.write(&[FILES[2]]);

    staged.set("restore");
    let result = staged.ask(&request);
    assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
    let candidate = &result.identity.binding.as_ref().unwrap().candidate;
    assert_eq!(candidate.assurance, Assurance::Provisional);
    assert_eq!(candidate.limitation.as_deref(), Some(reader::RESTORED_EDIT));

    // The other writer's files are as they were, and nothing was started.
    let before = staged.lab.stored();
    let other = InstanceLock::acquire(&staged.lab.structure("lane_1")).unwrap();
    std::fs::remove_file(&staged.mode).unwrap();
    let busy = staged.ask(&staged.head());
    drop(other);
    assert_eq!(
        (busy.status, codes(&busy)),
        (Status::Failed, vec![GapCode::Busy])
    );
    assert_eq!(busy.metrics.adapter_starts, 0);
    assert!(staged.lab.stored() == before);
}

/// Evidence cases C09, C23 and C24 with the real adapter: two coding cases
/// and the Product, each with a `solution`, answered by one run; then one
/// changed body, and a rival in the start directory of one case.
#[test]
fn the_real_adapter_keeps_contexts_apart_and_answers_for_what_is_open() {
    let staged = Staged::new();
    let mut files = contexts_3b::two_cases();
    files.insert("main.py".into(), "from solution import WRONG\n".into());
    let commit = |files: &contexts_3b::Tree| {
        let files: Vec<(&str, &str)> = files.iter().map(|(p, t)| (&p[..], &t[..])).collect();
        staged.lab.rig.commit(&files);
    };
    let links = |id: &str, name: &str, path: &str| -> Vec<String> {
        let context = match id {
            "" => "Python".to_string(),
            _ => contexts_3b::view(id, name),
        };
        let providers = staged.lab.current("lane_1");
        let providers = providers.providers(&context, path);
        providers.into_iter().map(str::to_string).collect()
    };
    commit(&files);
    let first = staged.ask(&staged.head());
    assert_eq!(first.metrics.adapter_starts, 1);
    // The lane's own tool lies in the tree too, in a language without one.
    let open: Vec<_> = first
        .gaps
        .iter()
        .map(|gap| gap.context.as_deref())
        .collect();
    assert_eq!(open, [Some("PowerShell")]);
    let path = contexts_3b::in_case;
    for id in ["add", "sum"] {
        let solution = path(id, "repository/solution.py");
        let checks = path(id, "repository/tests/checks.py");
        assert_eq!(links(id, "public", &checks), [&solution[..]]);
        assert_eq!(
            links(id, "hidden", &path(id, "hidden/program.py")),
            [&solution[..]]
        );
    }
    assert_eq!(links("", "", "main.py"), ["solution.py"]);

    files.insert(path("add", "repository/solution.py"), "NAME = 2\n".into());
    commit(&files);
    let edited = staged.ask(&staged.head());
    // The script counts each time: nobody has facts of it to keep.
    assert_eq!(edited.metrics.refreshed_blocks, 1 + 1);
    assert_eq!(
        edited.metrics.adapters[0].input_bytes, 9,
        "nobody else's bytes"
    );

    let rival = path("sum", "repository/tests/solution.py");
    let manifest = path("sum", "case.json");
    let listed = files[&manifest].replace(
        r#""tests/checks.py"]"#,
        r#""tests/checks.py","tests/solution.py"]"#,
    );
    files.insert(manifest, listed);
    files.insert(rival.clone(), String::new());
    commit(&files);
    let shadowed = staged.ask(&staged.head());
    assert_eq!(
        shadowed.metrics.refreshed_blocks,
        4 + 1,
        "both views of one case"
    );
    assert_eq!(
        links("sum", "public", &path("sum", "repository/tests/checks.py")),
        [rival]
    );
    let program = path("sum", "hidden/program.py");
    assert_eq!(
        links("sum", "hidden", &program),
        [path("sum", "repository/solution.py")]
    );

    // No lookup finds a program, and still it sees what it defines itself.
    files.insert(program.clone(), "def main(): ...\nmain()\n".into());
    commit(&files);
    let mut deep = staged.head();
    merge(&mut deep, json!({"depth": "L4", "publish": false}));
    let deep = staged.ask(&deep);
    assert_eq!(
        codes(&deep),
        [GapCode::AdapterMissing],
        "{:?}",
        deep.metrics
    );
    let edges = &block(&deep, &program).facts.edges;
    assert_eq!(
        edges.iter().map(|edge| edge.relation).collect::<Vec<_>>(),
        [Relation::Calls, Relation::Defines]
    );
}

/// Evidence cases C21, C22, C24 and C25 with the real adapter and the real
/// `ty`: the provider of an inferred type changes and its caller does not; the
/// delta is what an analysis without a store finds; a link that becomes partial
/// is a change, and its target has a conditional user; without an answer of
/// `ty` the facts of the source stay, and the next request asks again; no other
/// repeat starts anything.
#[test]
fn a_call_follows_the_type_its_provider_gives_and_outlives_a_failed_ty() {
    const CALLER: &str = "app/caller.py";
    const HELPER: &str = "app/helper.py";
    let staged = Staged::new();
    let helper = |made: &str| format!("import kinds\ndef made():\n    return kinds.{made}()\n");
    let kinds = "class One:\n    def go(self): ...\nclass Two(One):\n    def go(self): ...\n";
    let call = "from helper import made\ndef run():\n    made().go()\n";
    staged.lab.rig.commit(&[
        (CALLER, call),
        (HELPER, &helper("One")),
        ("app/kinds.py", kinds),
    ]);
    let request = |parts: Value| {
        let scope = json!({"kind": "paths", "paths": ["app/"]});
        let mut request = analyze(
            commit(&staged.lab.head()),
            json!({"depth": "L4", "scope": scope}),
        );
        merge(&mut request, parts);
        request
    };
    let calls = |result: &AnalysisResult| -> Vec<(String, String)> {
        let facts = &block(result, CALLER).facts;
        let calls = (facts.edges.iter()).filter(|edge| edge.relation == Relation::Calls);
        let mut calls: Vec<_> = calls
            .map(|edge| {
                let methods =
                    (edge.evidence.iter()).map(|at| &facts.evidence[*at as usize].method[..]);
                (edge.target.clone(), methods.collect::<Vec<_>>().join(", "))
            })
            .collect();
        calls.sort();
        calls
    };
    let target =
        |path: &str, name: &str, methods: &str| (format!("Os:{path}#{name}"), methods.to_string());
    let made = |methods: &str| target(HELPER, "made", methods);
    let both = "ast, ty definition";
    let repeat = |stored: &AnalysisResult| {
        let again = staged.ask(&request(json!({})));
        assert_eq!(again.metrics.adapter_starts, 0);
        assert_eq!(
            (&again.result_id, again.status),
            (&stored.result_id, stored.status)
        );
    };

    let first = staged.ask(&request(json!({})));
    assert_eq!(first.metrics.adapter_starts, 1, "{:?}", first.gaps);
    let one = target("app/kinds.py", "One.go", "ty definition");
    assert_eq!(calls(&first), [made(both), one]);
    repeat(&first);

    // The same target, now beside an unknown one: the caller, whose bytes are
    // the same, has a conditional link and a gap. What stands for Unknown is
    // read from a stub, and here `ty` is still writing it during the first pass.
    let open = "import kinds\ndef made(given=None):\n    return given or kinds.One()\n";
    staged.lab.rig.commit(&[(HELPER, open)]);
    staged.set("unfinished stub");
    let loose = staged.ask(&request(json!({})));
    staged.set("");
    assert_eq!(calls(&loose), calls(&first));
    assert_eq!(
        contexts_3b::change(&loose, "Python", CALLER).aspects,
        [contract::Aspect::Facts]
    );
    // From the target: who uses it, under which condition, and what is open.
    let current = staged.lab.current("lane_1");
    let users = |target: &str, path: &str| -> Vec<(String, Vec<String>, Vec<GapCode>)> {
        let mut found = Vec::new();
        for user in current.consumers("Python", path) {
            let mut stored = current.payload.blocks.iter().map(|stored| &stored.block);
            let facts = &stored.find(|block| block.path == user).unwrap().facts;
            let calls = facts.edges.iter().filter(|e| e.relation == Relation::Calls);
            for edge in calls.filter(|edge| edge.target == target) {
                let at = facts.evidence[edge.evidence[0] as usize].span;
                let open = facts.gaps.iter().filter(|gap| gap.span == Some(at));
                let open = open.map(|gap| gap.code).collect();
                found.push((user.to_string(), edge.conditions.clone(), open));
            }
        }
        found
    };
    assert_eq!(
        users("Os:app/kinds.py#One.go", "app/kinds.py"),
        [(
            CALLER.to_string(),
            vec!["one of several targets".to_string()],
            vec![GapCode::PartialTarget]
        )]
    );
    // A gap of the source alone is no reason to ask again.
    repeat(&loose);
    let edited = kinds.replace("...", "pass");
    staged.lab.rig.commit(&[("app/kinds.py", &edited)]);
    let compared = staged.ask(&request(json!({"operation": "COMPARE"})));
    let changed = contexts_3b::change(&compared, "Python", "app/kinds.py");
    assert_eq!(changed.consumers, [CALLER, HELPER, "app/kinds.py"]);
    staged.lab.rig.commit(&[("app/kinds.py", kinds)]);

    // Both were asked again, in one run, and the caller's bytes are the same.
    staged.lab.rig.commit(&[(HELPER, &helper("Two"))]);
    let moved = staged.ask(&request(json!({})));
    assert_eq!(
        (moved.metrics.adapter_starts, moved.metrics.reused_blocks),
        (1, 0)
    );
    let two = target("app/kinds.py", "Two.go", "ty definition");
    assert_eq!(calls(&moved), [made(both), two]);
    assert_eq!(
        contexts_3b::change(&moved, "Python", CALLER).aspects,
        [contract::Aspect::Facts]
    );
    let kept = staged.lab.structure("lane_1");
    let aside = kept.with_extension("aside");
    std::fs::rename(&kept, &aside).unwrap();
    let clean = staged.ask(&request(json!({"publish": false})));
    std::fs::rename(&aside, &kept).unwrap();
    assert_eq!(
        (clean.metrics.adapter_starts, &clean.result_id),
        (1, &moved.result_id)
    );
    let stored = staged.lab.current("lane_1").payload.blocks;
    let stored: Vec<&Block> = stored.iter().map(|stored| &stored.block).collect();
    assert_eq!(stored, blocks(&clean).iter().collect::<Vec<_>>());

    // One tool of two: what the source says stays, its gaps name the other,
    // and every file of the context is marked for another run.
    staged.lab.rig.commit(&[(HELPER, &helper("One"))]);
    staged.set("no ty");
    let partial = staged.ask(&request(json!({})));
    assert_eq!(partial.status, Status::Partial);
    assert!(partial.metrics.published);
    assert_eq!(calls(&partial), [made("ast")]);
    let gaps = &block(&partial, CALLER).facts.gaps;
    let lost = (gaps.iter())
        .filter(|gap| gap.detail == "ty ended")
        .map(|gap| gap.code);
    assert_eq!(
        lost.collect::<Vec<_>>(),
        [
            GapCode::AdapterFailed,
            GapCode::PartialTarget,
            GapCode::Unresolved
        ]
    );
    let marked = |result: &AnalysisResult, why: &str| {
        let mark = |gap: &Gap| gap.code == GapCode::AdapterFailed && gap.detail == why;
        let mut found = blocks(result).iter();
        found.all(|block| block.facts.gaps.iter().any(mark))
    };
    assert!(marked(&partial, "ty ended"));
    let coverage = &partial.coverage.as_ref().unwrap().contexts[0];
    assert_eq!((coverage.analyzed, coverage.files), (5, 5));

    // Unchanged inputs are asked about again as long as answers are missing:
    // here `ty` answers all questions but one.
    let again = |mode: &str| {
        staged.set(mode);
        let result = staged.ask(&request(json!({})));
        let metrics = &result.metrics;
        assert_eq!((metrics.adapter_starts, metrics.reused_blocks), (1, 0));
        result
    };
    let nearly = again("one question");
    assert!(nearly.metrics.published && marked(&nearly, "ty failed a question"));
    let recovered = again("");
    assert!(recovered.metrics.published);
    assert_eq!(calls(&recovered), calls(&first));
    assert_eq!(recovered.gaps, first.gaps);
    assert_eq!(recovered.coverage, first.coverage);
    let facts = |result: &AnalysisResult| -> Vec<Facts> {
        blocks(result).iter().map(|b| b.facts.clone()).collect()
    };
    assert_eq!(facts(&recovered), facts(&first));
    repeat(&recovered);
}

const DEVICE: &str = "os_organism/EC/device_agents";
const AGENT: &str = "os_organism/EC/device_agents/agent.py";
/// Imports the same package in the Root world.
const ROOT_USER: &str = "app/net.py";

/// Origins of the imports of `path` in the last kept answer: expression, origin
/// and proof.
fn origins(staged: &Staged, path: &str) -> Vec<(String, String, String)> {
    let kept = staged.lab.rig.base.path().join("answer.json");
    let answer: Value = serde_json::from_slice(&std::fs::read(&kept).unwrap()).unwrap();
    let results = answer["results"].as_array().unwrap().iter();
    let mut own = results.filter(|result| result["path"] == path);
    let references = own.next().unwrap()["reference_origins"].as_array().unwrap();
    let mut references: Vec<&Value> = references.iter().collect();
    references.sort_by_key(|known| known["span"]["start_line"].as_u64());
    (references.iter())
        .map(|reference| {
            let [known] = &reference["alternatives"].as_array().unwrap()[..] else {
                panic!("{reference}")
            };
            let word = |name: &str| known[name].as_str().unwrap().to_string();
            let (_, proof) = known["proof"].as_object().unwrap().iter().next().unwrap();
            let shown = proof.get("reason").or(proof.get("path")).unwrap_or(proof);
            let shown = shown.as_str().map_or(shown.to_string(), str::to_string);
            (word("expression"), word("origin"), shown)
        })
        .collect()
}

const KEEP: &str = "twist\njson.dump(found, open(base + '/answer.json', 'w'))\n";

/// A lane with an agent in the Device world, which is installed, and a Root
/// world that has the same package.
fn with_device() -> Staged {
    let staged = Staged::new();
    let main = &staged.lab.rig.main;
    let base = staged.lab.rig.base.path().join("python");
    environment::install(&main.join(DEVICE), &base);
    environment::put(main, &environment::INPUTS);
    environment::put(
        &environment::site(main),
        &[
            ("httpx2/__init__.py", ""),
            ("httpx2-1.0.dist-info/RECORD", ""),
        ],
    );
    staged.lab.rig.commit(&[
        (
            AGENT,
            "import httpx2\nimport sys\nimport os_organism.EC.device_agents.near\n",
        ),
        ("os_organism/EC/device_agents/near.py", ""),
        ("os_organism/EC/device_agents/__init__.py", ""),
        ("os_organism/EC/__init__.py", ""),
        (ROOT_USER, "import httpx2\n"),
    ]);
    staged.set(KEEP);
    staged
}

fn device_scope(staged: &Staged) -> Value {
    let mut request = staged.head();
    let scope = json!({"kind": "paths", "paths": [format!("{DEVICE}/")]});
    merge(&mut request, json!({"scope": scope}));
    request
}

fn httpx2(staged: &Staged) -> (String, String) {
    let (_, origin, shown) = origins(staged, AGENT).swap_remove(0);
    (origin, shown)
}

/// An installed package is external only as long as the candidate has no
/// module of its name, and only through the world its context runs in: a
/// world that is missing or does not fit is not replaced by the Root one.
#[test]
fn an_origin_is_external_only_in_the_world_of_its_context() {
    let staged = with_device();
    let result = staged.ask(&device_scope(&staged));
    assert_eq!(result.metrics.adapter_starts, 1, "{:?}", result.gaps);
    let near = format!("{DEVICE}/near.py");
    let known = origins(&staged, AGENT);
    let known: Vec<_> = (known.iter())
        .map(|(expression, origin, shown)| (&expression[..], &origin[..], &shown[..]))
        .collect();
    assert_eq!(
        known,
        [
            ("import httpx2", "EXTERNAL", "httpx2/__init__.py"),
            ("import sys", "EXTERNAL", r#"{"environment":"Device"}"#),
            (
                "import os_organism.EC.device_agents.near",
                "INTERNAL",
                &near[..]
            ),
        ]
    );
    // Memory only: neither the result nor the store names an origin.
    let stored = String::from_utf8(staged.lab.stored().unwrap()).unwrap();
    let public = serde_json::to_string(&result).unwrap();
    for text in [&stored, &public] {
        assert!(!text.contains("EXTERNAL") && !text.contains("reference_origins"));
    }
    let again = staged.ask(&device_scope(&staged));
    assert_eq!(again.metrics.adapter_starts, 0, "nothing changed");
    assert_eq!(again.result_id, result.result_id);

    // Beside the outermost package its lookup starts.
    let own = "httpx2.py";
    staged.lab.rig.commit(&[(own, "")]);
    staged.ask(&device_scope(&staged));
    assert_eq!(httpx2(&staged), ("INTERNAL".into(), own.into()));
    std::fs::remove_file(staged.lab.rig.main.join(own)).unwrap();
    staged.lab.rig.commit(&[]);
    staged.ask(&device_scope(&staged));
    assert_eq!(httpx2(&staged).0, "EXTERNAL");

    let lock = staged.lab.rig.main.join(DEVICE).join("uv.lock");
    let environment = lock.with_file_name(".venv");
    let text = std::fs::read_to_string(&lock).unwrap();
    // The bound commit has the lock as it was.
    std::fs::write(&lock, format!("{text}# other\n")).unwrap();
    let result = staged.ask(&device_scope(&staged));
    assert_eq!(result.metrics.adapter_starts, 1, "another context");
    let unknown = |why: &str| ("UNKNOWN".into(), format!("the Device environment: {why}"));
    let why = "its uv.lock is not the candidate's";
    assert_eq!(httpx2(&staged), unknown(why));
    std::fs::write(&lock, text).unwrap();
    std::fs::rename(&environment, environment.with_extension("aside")).unwrap();
    let mut both = device_scope(&staged);
    both["scope"]["paths"] = json!([ROOT_USER, format!("{DEVICE}/")]);
    both["publish"] = false.into();
    staged.ask(&both);
    assert_eq!(httpx2(&staged), unknown("it is not installed"));
    // Root has it, in the same answer, for its own files only.
    let (_, origin, shown) = origins(&staged, ROOT_USER).swap_remove(0);
    assert_eq!(
        (&origin[..], &shown[..]),
        ("EXTERNAL", "httpx2/__init__.py")
    );
}

/// A stub that changed under an unchanged lock and RECORD is another context;
/// one that changes while the adapter runs is no result at all.
#[test]
fn a_changed_environment_is_another_context_or_drift() {
    let staged = with_device();
    let request = device_scope(&staged);
    staged.ask(&request);
    let site = environment::site(&staged.lab.rig.main.join(DEVICE));
    environment::put(&site, &[("httpx2/__init__.pyi", "def get() -> str: ...\n")]);
    let mut compare = request.clone();
    compare["operation"] = "COMPARE".into();
    let context = format!("Python#{DEVICE}");
    for (request, starts) in [(&compare, 0), (&request, 1), (&request, 0)] {
        let result = staged.ask(request);
        assert_eq!(result.metrics.adapter_starts, starts);
        let moved: Vec<&str> = (result.changes.iter())
            .filter(|change| change.kind == ChangeKind::Context)
            .map(|change| &change.context[..])
            .collect();
        let changed = starts == 1 || request["operation"] == "COMPARE";
        assert_eq!(moved == [&context[..]], changed, "{moved:?}");
    }

    let published = staged.lab.stored();
    staged.lab.rig.commit(&[(AGENT, "import httpx2\n")]);
    let stub = site.join(r"httpx2\__init__.pyi");
    staged.set(&format!("twist\nopen({stub:?}, 'w').write('late')\n"));
    let result = staged.ask(&device_scope(&staged));
    assert_eq!(
        (result.status, codes(&result)),
        (Status::Failed, vec![GapCode::CandidateDrift])
    );
    let why = "the installed Device environment changed";
    assert_eq!(result.gaps[0].detail, why);
    assert!(result.blocks.is_none() && staged.lab.stored() == published);
}

/// What an adapter says about an origin counts only as far as the Guard's own
/// evidence has it.
#[test]
fn a_false_origin_costs_the_answer() {
    let staged = with_device();
    let mut request = device_scope(&staged);
    merge(&mut request, json!({"publish": false}));
    let found = "result = [r for r in found['results'] if r['path'].endswith('agent.py')][0]\n\
                 site = result['reference_origins']\n\
                 site.sort(key=lambda s: s['span']['start_line'])\n\
                 httpx2, system, near = [s['alternatives'][0] for s in site]\n\
                 file = httpx2['proof']['external']\n";
    for (twist, expected) in [
        ("site.pop()", "the origins are not those of its references"),
        ("site.append(site[0])", "two origins of one reference"),
        ("site[0]['discriminator'] = 1", "a reference is left out"),
        (
            "site[0]['relation'] = 'CALLS'",
            "an origin nobody asked for",
        ),
        (
            "file['environment'] = 'Root'",
            "another environment than its context's",
        ),
        (
            "file['path'] = 'gone.py'",
            "a file its environment does not have",
        ),
        (
            "httpx2['module'] = 'json'",
            "another entry of the environment comes first",
        ),
        (
            "near['target'] = 'Os:app/provider.py'",
            "its target is not in its file",
        ),
        (
            "near['module'] = 'far'",
            "the file does not lie where its name is looked up",
        ),
        (
            "near.update(origin='UNKNOWN', target=None, proof={'uncertain': {'reason': 'x'}})",
            "a link without its origin",
        ),
        (
            "near['proof'] = httpx2['proof']",
            "an origin without its proof",
        ),
        (
            "system['proof'] = {'uncertain': {'reason': ' '}}",
            "without its proof",
        ),
        (
            "result['facts']['edges'][0]['target'] += '#gone'; near['target'] += '#gone'",
            "a target nobody defines",
        ),
        ("found['tool']['version'] = '0'", "it used ty 0"),
    ] {
        staged.set(&format!("twist\n{found}{twist}\n"));
        let result = staged.ask(&request);
        let gap = (result.gaps.iter()).find(|gap| gap.code == GapCode::AdapterFailed);
        let gap = gap.unwrap_or_else(|| panic!("{twist}: {:?}", result.gaps));
        assert!(gap.detail.contains(expected), "{twist}: {}", gap.detail);
        assert!(blocks(&result).iter().all(|b| b.depth.is_none()), "{twist}");
    }
}
