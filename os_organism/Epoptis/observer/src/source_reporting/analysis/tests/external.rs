//! The real Python adapter in its real containment: staged by the lane
//! command, started by the Guard, made to misbehave by a hook in the staged
//! copy.

use super::*;
use crate::state::lock::InstanceLock;

#[path = "../../../../tests/support/lane.rs"]
mod lane;

/// A lane whose staged adapter does what the file `mode` says before it
/// answers.
struct Staged {
    lab: Lab,
    machine: PathBuf,
    mode: PathBuf,
}

/// `stall` also starts a child that keeps `held` open. `edit` and `restore`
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
}
