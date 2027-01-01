//! The built program with the real Python adapter, staged by the real lane
//! command: one lane end to end, and two lanes beside one sealed release that
//! its owner's own tools verify; and a release with the adapter on the pinned
//! PowerShell host. Every tree, machine directory and state root
//! is private to its test, and the program runs with nothing on its `PATH`.

use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

use epoptis_observer::state::lock::InstanceLock;
use serde_json::{Value, json};
use support::lane;

mod support {
    pub mod lane;
}

const INIT: &str = "os_organism/__init__.py";
const FILES: [(&str, &str); 4] = [
    ("consumer.py", "import provider as p\n"),
    ("provider.py", "VALUE = 1\n"),
    (INIT, ""),
    ("os_organism/Epoptis/observer/Cargo.lock", "version = 4\n"),
];

fn git_exe() -> PathBuf {
    std::env::split_paths(&std::env::var_os("PATH").expect("PATH"))
        .map(|dir| dir.join("git.exe"))
        .find(|exe| exe.is_file())
        .expect("git.exe on PATH")
}

fn git(root: &Path, arguments: &[&str]) -> String {
    let mut command = Command::new(git_exe());
    command.current_dir(root).args(arguments);
    for role in ["AUTHOR", "COMMITTER"] {
        command
            .env(format!("GIT_{role}_NAME"), "Fixture")
            .env(format!("GIT_{role}_EMAIL"), "fixture@example.invalid");
    }
    command
        .env("GIT_CONFIG_GLOBAL", "NUL")
        .env("GIT_CONFIG_NOSYSTEM", "1");
    succeeded(command.output().unwrap())
}

fn succeeded(output: Output) -> String {
    assert!(output.status.success(), "{output:?}");
    String::from_utf8(output.stdout).unwrap().trim().into()
}

fn junction(link: &Path, target: &Path) {
    let made = Command::new("cmd")
        .args(["/d", "/c", "mklink", "/J"])
        .args([link, target])
        .stdout(Stdio::null())
        .status()
        .unwrap();
    assert!(made.success());
}

/// Every file below `dir` with its bytes.
fn files(dir: &Path) -> Vec<(PathBuf, Vec<u8>)> {
    let mut found = Vec::new();
    let mut pending = vec![dir.to_path_buf()];
    while let Some(dir) = pending.pop() {
        for entry in std::fs::read_dir(dir).into_iter().flatten().flatten() {
            if entry.file_type().unwrap().is_dir() {
                pending.push(entry.path());
            } else {
                found.push((entry.path(), std::fs::read(entry.path()).unwrap()));
            }
        }
    }
    found.sort();
    found
}

/// Two lanes of one repository and one production root.
struct Os {
    base: tempfile::TempDir,
    main: PathBuf,
    lane_2: PathBuf,
}

impl Os {
    /// One commit that has everything a release needs, staged in both lanes.
    /// `hook` runs before an adapter answers.
    fn new(hook: impl Fn(&Path) -> String) -> Self {
        let base = tempfile::tempdir().unwrap();
        let main = base.path().join("main tree");
        let hook = hook(base.path());
        for (path, text) in FILES {
            let path = main.join(path);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(path, text).unwrap();
        }
        lane::furnish(&main, &hook);
        std::fs::write(main.join(".gitignore"), "/.venv/\n").unwrap();
        git(&main, &["init", "-q"]);
        git(&main, &["add", "-A"]);
        git(&main, &["commit", "-q", "-m", "example"]);
        git(&main, &["checkout", "-q", "--detach"]);
        let lane_2 = base.path().join("lane two");
        let added = [
            "worktree",
            "add",
            "-q",
            "--detach",
            lane_2.to_str().unwrap(),
        ];
        git(&main, &added);
        lane::furnish(&lane_2, &hook);
        let os = Self { base, main, lane_2 };
        let roots = json!({"production": os.production().join("current"),
                           "lane_1": os.main, "lane_2": os.lane_2});
        std::fs::create_dir_all(os.config().parent().unwrap()).unwrap();
        std::fs::write(os.config(), json!({ "roots": roots }).to_string()).unwrap();
        lane::stage(&os.main, &os.config());
        lane::stage(&os.lane_2, &os.config());
        os
    }

    fn config(&self) -> PathBuf {
        let local = self.base.path().join("Local");
        local.join(r"machine-config\observer.local.json")
    }

    fn production(&self) -> PathBuf {
        self.base.path().join("prod")
    }

    fn commit(&self, changes: &[(&str, &str)]) -> String {
        for (path, text) in changes {
            std::fs::write(self.main.join(path), text).unwrap();
        }
        git(&self.main, &["add", "-A"]);
        git(&self.main, &["commit", "-q", "--allow-empty", "-m", "next"]);
        git(&self.main, &["rev-parse", "HEAD"])
    }

    fn head(&self) -> String {
        git(&self.main, &["rev-parse", "HEAD"])
    }

    /// The machine-local directory of the lane at `root`.
    fn local(&self, root: &Path) -> PathBuf {
        let known = std::fs::read_dir(self.base.path().join(r"Local\epoptis-observer"));
        let receipt = |dir: &Path| {
            let file = dir.join(r"adapters\python\adapter.receipt.json");
            serde_json::from_slice::<Value>(&std::fs::read(file).unwrap()).unwrap()
        };
        known
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .find(|dir| receipt(dir)["installation"]["root"] == json!(root))
            .unwrap()
    }

    /// Run the program for `environment`; its exit code and result.
    fn ask(&self, request: &Value) -> (Option<i32>, Value) {
        let environment = request["environment"].as_str().unwrap();
        let mut command = Command::new(env!("CARGO_BIN_EXE_epoptis-observer"));
        command
            .args(["source-analysis", "--installation", environment])
            .arg("--machine-config")
            .arg(self.config());
        if environment == "production" {
            command.arg("--manifest").arg(self.evidence_file());
        } else {
            command.arg("--repo-root").arg(&self.main);
            command.arg("--git-exe").arg(git_exe());
        }
        let input = self.base.path().join("request.json");
        std::fs::write(&input, request.to_string()).unwrap();
        let output = command
            .env("PATH", "")
            .stdin(std::fs::File::open(input).unwrap())
            .output()
            .unwrap();
        assert!(output.stderr.is_empty(), "{output:?}");
        let result = serde_json::from_slice(&output.stdout).unwrap();
        (output.status.code(), result)
    }

    fn evidence_file(&self) -> PathBuf {
        self.base.path().join("release-evidence.json")
    }

    /// The owner's answer about the active release, by the tools of this
    /// checkout, and the source that names it.
    fn evidence(&self) -> Result<Value, Output> {
        let arguments = [
            "release-evidence",
            "-Config",
            self.config().to_str().unwrap(),
        ]
        .map(String::from);
        let arguments: Vec<&str> = arguments.iter().map(String::as_str).collect();
        let output = lane::lane_command(&lane::own_root(), &arguments, None);
        if output.status.code() != Some(0) {
            return Err(output);
        }
        std::fs::write(self.evidence_file(), &output.stdout).unwrap();
        let read: Value = serde_json::from_slice(&output.stdout).unwrap();
        let digest = powershell(&format!(
            "'sha256:' + (Get-FileHash -LiteralPath '{}').Hash.ToLower()",
            self.evidence_file().display()
        ));
        Ok(
            json!({"kind": "release", "commit": read["commit"], "candidate": read["tree_digest"],
                  "manifest": digest}),
        )
    }

    /// Build, seal and activate the release `id` of the main lane's `HEAD`,
    /// as `materialize.ps1` does from step 6c: the release's own lane command
    /// (cargo stands in: it delivers this test's program), then the
    /// inventory and digests of the owner's functions.
    fn release(&self, id: &str) -> PathBuf {
        let root = self.tree(id);
        succeeded(self.build(&root, &[]));
        self.seal(id, &root);
        root
    }

    /// The extracted tree of the release `id`, with its environment.
    fn tree(&self, id: &str) -> PathBuf {
        let root = self.production().join("releases").join(id);
        let listed = git(&self.main, &["ls-files"]);
        for path in listed.lines().filter(|path| *path != ".gitignore") {
            std::fs::create_dir_all(root.join(path).parent().unwrap()).unwrap();
            std::fs::copy(self.main.join(path), root.join(path)).unwrap();
        }
        let venv = r".venv\Lib\site-packages";
        std::fs::create_dir_all(root.join(venv)).unwrap();
        std::fs::create_dir_all(root.join(r".venv\Scripts")).unwrap();
        for file in [
            r".venv\pyvenv.cfg",
            r".venv\Scripts\python.exe",
            r".venv\Scripts\ty.exe",
        ] {
            std::fs::copy(self.main.join(file), root.join(file)).unwrap();
        }
        let caddy = root.join(r"os_organism\EC\caddy\runtime\caddy.exe");
        std::fs::create_dir_all(caddy.parent().unwrap()).unwrap();
        std::fs::write(&caddy, "caddy\n").unwrap();
        root
    }

    fn build(&self, root: &Path, more: &[&str]) -> Output {
        let tools = self.base.path().join("tools");
        std::fs::create_dir_all(&tools).unwrap();
        let program = env!("CARGO_BIN_EXE_epoptis-observer");
        let out = r"%CARGO_TARGET_DIR%\x86_64-pc-windows-msvc\release";
        let cargo = format!(
            "@if \"%1\"==\"-V\" (echo cargo& exit /b 0)\r\n@mkdir \"{out}\"\r\n\
             @copy /y \"{program}\" \"{out}\\\" >nul\r\n"
        );
        std::fs::write(tools.join("cargo.cmd"), cargo).unwrap();
        std::fs::write(tools.join("rustc.cmd"), "@echo rustc\r\n").unwrap();
        let commit = self.head();
        let arguments = [&["build", "-ReleaseCommit", &commit], more].concat();
        lane::lane_command(root, &arguments, Some(&tools))
    }

    fn seal(&self, id: &str, root: &Path) {
        powershell(&format!(
            r#". '{common}'
            $root = '{root}'; $package = 'os_organism'
            Write-DurableFile (Join-Path $root $FILES_NAME) (Format-Listing $root (Get-TreeDomain $root $package))
            $text = {{ param($t) 'sha256:' + (Get-TextSha256Hex $t) }}
            $manifest = [ordered]@{{
                schema_version = 2; tag = '{id}'; commit = '{commit}'; package = $package
                source_digest = & $text 'source'; lock_digest = & $text 'lock'
                tree_digest = 'sha256:' + (Get-Sha256Hex (Join-Path $root $FILES_NAME))
                venv_digest = & $text (Get-VenvListing $root)
                python = '3.14.10'; uv_version = '0.13.13'; materializer_version = '1'
                caddy = @{{ version = '2.0.0'; sha256 = Get-Sha256Hex '{caddy}' }}
                rehearsal = $false; materialized_at = '2026-12-29T00:00:00Z'
            }}
            Write-DurableFile (Join-Path $root $MANIFEST_NAME) (($manifest | ConvertTo-Json -Depth 3) + "`n")"#,
            common = lane::own_root()
                .join(r"tools\release\release-common.ps1")
                .display(),
            commit = self.head(),
            root = root.display(),
            caddy = root
                .join(r"os_organism\EC\caddy\runtime\caddy.exe")
                .display(),
        ));
        let instance = self.production().join("instance");
        std::fs::create_dir_all(&instance).unwrap();
        std::fs::create_dir_all(self.state_root()).unwrap();
        let settings = json!({"paths": {"data_dir": self.state_root()}});
        std::fs::write(instance.join("runtime.local.json"), settings.to_string()).unwrap();
        self.activate(id);
    }

    fn state_root(&self) -> PathBuf {
        self.base.path().join("state")
    }

    fn activate(&self, id: &str) {
        let current = self.production().join("current");
        let _ = std::fs::remove_dir(&current);
        junction(&current, &self.production().join("releases").join(id));
    }
}

fn powershell(script: &str) -> String {
    let script = format!("$ErrorActionPreference = 'Stop'\n{script}");
    let output = Command::new("pwsh")
        .args(["-NoProfile", "-NonInteractive", "-Command", &script])
        .output()
        .unwrap();
    succeeded(output)
}

fn analyze(environment: &str, source: Value) -> Value {
    json!({
        "schema_version": 1, "request_id": "r-1", "repository": "Os",
        "environment": environment, "source": source, "operation": "ANALYZE",
        "scope": {"kind": "paths", "paths": ["consumer.py", "os_organism/__init__.py", "provider.py"]},
        "depth": "L1", "profiles": ["default"],
    })
}

fn commit(id: &str) -> Value {
    json!({"kind": "commit", "commit": id})
}

fn with(mut request: Value, key: &str, value: Value) -> Value {
    request[key] = value;
    request
}

/// Path and facts of every block: what must not depend on where it was found.
fn facts(result: &Value) -> Vec<(&Value, &Value)> {
    let blocks = result["blocks"].as_array().unwrap();
    blocks
        .iter()
        .map(|block| (&block["path"], &block["facts"]))
        .collect()
}

fn block<'r>(result: &'r Value, path: &str) -> &'r Value {
    let blocks = result["blocks"].as_array().unwrap();
    blocks.iter().find(|block| block["path"] == path).unwrap()
}

/// AP-3 §8.3 *Delta · 3a* and evidence cases C01, C11 and C12 through the
/// built program: the import of `provider` and its reverse, the replay that
/// starts nothing, and the link that goes only when an analysis said so.
#[test]
fn an_import_and_its_reverse_end_to_end() {
    let os = Os::new(|_| String::new());
    let first = os.head();
    let (code, published) = os.ask(&analyze("lane_1", commit(&first)));
    assert_eq!(code, Some(0), "{published}");
    assert_eq!(published["status"], "COMPLETE");
    let consumer = block(&published, "consumer.py");
    let link = &consumer["facts"]["edges"][0];
    assert_eq!(consumer["facts"]["edges"].as_array().unwrap().len(), 1);
    assert_eq!(
        (&link["source"], &link["relation"], &link["target"]),
        (
            &json!("Os:consumer.py"),
            &json!("IMPORTS"),
            &json!("Os:provider.py")
        )
    );
    assert_eq!(link["expression"], "import provider as p");
    let evidence = &consumer["facts"]["evidence"][0];
    let span = json!({"start_line": 1, "start_column": 8, "end_line": 1, "end_column": 21});
    assert_eq!(
        (&evidence["span"], &evidence["method"]),
        (&span, &json!("ast"))
    );
    assert_eq!(evidence["analyzer"], "python");
    let runs = published["metrics"]["adapters"].as_array().unwrap();
    assert_eq!(
        (runs.len(), &published["metrics"]["adapter_starts"]),
        (1, &json!(1))
    );
    assert!(runs[0]["peak_memory_bytes"].as_u64() > Some(0), "{runs:?}");

    // The replay: nothing starts, nothing is written.
    let store = os.local(&os.main).join("structure");
    let written = files(&store);
    assert_eq!(written.len(), 1);
    let again = with(
        analyze("lane_1", commit(&first)),
        "request_id",
        json!("r-2"),
    );
    let (code, replay) = os.ask(&again);
    assert_eq!((code, &replay["delivery"]), (Some(0), &json!("DELTA")));
    assert_eq!(
        (&replay["blocks"], &replay["changes"]),
        (&json!([]), &json!([]))
    );
    assert_eq!(replay["result_id"], published["result_id"]);
    assert_eq!(replay["metrics"]["adapter_starts"], 0);
    // A caller of its own, without a store to reuse: the same facts, its costs
    // its own.
    let fresh = with(analyze("lane_2", commit(&first)), "publish", json!(false));
    let (code, fresh) = os.ask(&with(fresh, "request_id", json!("test-caller")));
    assert_eq!(code, Some(0));
    assert_eq!(facts(&fresh), facts(&published));
    assert_eq!(fresh["result_id"], published["result_id"]);
    assert_eq!(fresh["metrics"]["adapter_starts"], 1);
    assert_eq!(fresh["request_id"], "test-caller");

    // A changed provider names its consumer, from the store alone. Three paths
    // were analyzed, so there may be others.
    let second = os.commit(&[("provider.py", "VALUE = 2\n")]);
    let compare = with(
        analyze("lane_1", commit(&second)),
        "operation",
        json!("COMPARE"),
    );
    let (code, compared) = os.ask(&compare);
    assert_eq!(
        (code, &compared["metrics"]["adapter_starts"]),
        (Some(0), &json!(0))
    );
    let changed = compared["changes"].as_array().unwrap();
    let provider = changed.iter().find(|c| c["path"] == "provider.py").unwrap();
    assert_eq!(
        (
            &provider["kind"],
            &provider["consumers"],
            &provider["consumers_complete"]
        ),
        (&json!("CHANGED"), &json!(["consumer.py"]), &json!(false))
    );
    // A candidate that is not where its target points is no candidate.
    let stale = json!({"kind": "commit", "commit": first, "target": "lane_1"});
    let (code, result) = os.ask(&analyze("lane_1", stale));
    assert_eq!(
        (code, &result["gaps"][0]["code"]),
        (Some(1), &json!("CANDIDATE_MISMATCH"))
    );

    // The import goes: its link stays until an analysis succeeded.
    let third = os.commit(&[("consumer.py", "VALUE = 3\n")]);
    let other = InstanceLock::acquire(&store).unwrap();
    let (code, busy) = os.ask(&analyze("lane_1", commit(&third)));
    drop(other);
    assert_eq!((code, &busy["gaps"][0]["code"]), (Some(1), &json!("BUSY")));
    assert_eq!(busy["metrics"]["adapter_starts"], 0);
    assert!(files(&store) == written);
    let (code, removed) = os.ask(&analyze("lane_1", commit(&third)));
    assert_eq!(
        (code, &removed["delivery"]),
        (Some(0), &json!("DELTA")),
        "{removed}"
    );
    assert_eq!(block(&removed, "consumer.py")["facts"]["edges"], json!([]));
    let next = os.commit(&[("provider.py", "VALUE = 4\n")]);
    let (_, compared) = os.ask(&with(compare, "source", commit(&next)));
    assert_eq!(
        compared["changes"].as_array().unwrap().len(),
        1,
        "{compared}"
    );
    for change in compared["changes"].as_array().unwrap() {
        assert_eq!(change["consumers"], json!([]), "{change}");
    }
}

/// AP-3 §8.3 *Parity · 3a* and *Adapters · 3a*, evidence case C16: one
/// revision in two lanes and one sealed release gives the same facts by the
/// same adapter; what one installation changes or loses is its own gap.
#[test]
fn two_lanes_and_a_sealed_release_agree_and_stay_apart() {
    // The release's adapter can move the production pointer while it runs.
    let os = Os::new(|base| {
        format!(
            "import _winapi, os; base = {base:?}; pointer = os.path.join(base, 'prod', 'current')\n        \
             if os.path.exists(os.path.join(base, 'switch')): os.rmdir(pointer); \
             _winapi.CreateJunction(os.path.join(base, 'prod', 'releases', 'r2'), pointer)"
        )
    });
    let head = os.head();
    let release = os.release("r1");
    let sealed = files(&release);
    let source = os.evidence().unwrap();
    let lanes = ["lane_1", "lane_2"].map(|lane| os.ask(&analyze(lane, commit(&head))).1);
    let (code, production) = os.ask(&analyze("production", source.clone()));
    assert_eq!(code, Some(0), "{production}");
    let tools = |result: &Value| result["identity"]["binding"]["settings"].clone();
    for lane in &lanes {
        assert_eq!(lane["status"], "COMPLETE", "{lane}");
        assert_eq!(facts(lane), facts(&production));
        assert_eq!(tools(lane), tools(&production));
    }
    assert_eq!(
        facts(&production)[0].1["edges"][0]["target"],
        "Os:provider.py"
    );
    let candidate = &production["identity"]["binding"]["candidate"];
    assert_eq!(
        (
            &candidate["kind"],
            &candidate["assurance"],
            &candidate["commit"]
        ),
        (&json!("RELEASE"), &json!("STABLE"), &json!(head))
    );
    // Each installation wrote its own store, and nothing else.
    let store = os.state_root().join(r"epoptis\structure\current.json");
    assert_eq!(
        files(&os.state_root())
            .iter()
            .map(|f| &f.0)
            .collect::<Vec<_>>(),
        [&store]
    );
    assert!(files(&release) == sealed, "the sealed release changed");
    let (_, again) = os.ask(&analyze("production", source.clone()));
    assert_eq!(
        (
            &again["metrics"]["adapter_starts"],
            &again["metrics"]["published"]
        ),
        (&json!(0), &json!(false))
    );

    // Lane 2 gets another version without a build: its facts are analyzed
    // again, and nobody else's.
    let [local_1, local_2] = [&os.main, &os.lane_2].map(|root| os.local(root));
    let peer = files(&local_1);
    let change = |from: &str, to: &str| {
        let old = [
            format!("\"version\": \"{from}\""),
            format!("VERSION = \"{from}\"\nPROTOCOL"),
        ];
        let new = [
            format!("\"version\": \"{to}\""),
            format!("VERSION = \"{to}\"\nPROTOCOL"),
        ];
        lane::revise(
            &os.lane_2,
            [
                ("adapter.json", &old[0], &new[0]),
                ("adapter.py", &old[1], &new[1]),
            ],
        );
    };
    change("6", "7");
    lane::stage(&os.lane_2, &os.config());
    let (code, second) = os.ask(&analyze("lane_2", commit(&head)));
    assert_eq!(
        (code, &second["metrics"]["adapter_starts"]),
        (Some(0), &json!(1))
    );
    assert_eq!(tools(&second)["adapters"][0]["version"], "7");
    assert_ne!(tools(&second), tools(&lanes[0]));
    let evidence = &block(&second, "consumer.py")["facts"]["evidence"][0];
    assert_eq!(evidence["analyzer_version"], "7");

    // An unapproved file, another lane's package, another protocol, a second
    // claimant and no package at all: a gap here, no fallback to a peer.
    let adapters = local_2.join("adapters");
    let package = adapters.join("python");
    let refused = |expected: &str| {
        let request = with(analyze("lane_2", commit(&head)), "publish", json!(false));
        let (code, result) = os.ask(&request);
        assert_eq!(code, Some(5), "{expected}: {result}");
        let gap = &result["gaps"][0];
        assert_eq!(
            (&gap["code"], &gap["context"]),
            (&json!("ADAPTER_MISSING"), &json!("Python"))
        );
        assert!(gap["detail"].as_str().unwrap().contains(expected), "{gap}");
        assert_eq!(result["metrics"]["adapter_starts"], 0, "{expected}");
        assert_eq!(block(&result, "consumer.py")["facts"]["edges"], json!([]));
    };
    let entry = std::fs::read(package.join("adapter.py")).unwrap();
    std::fs::write(package.join("adapter.py"), [&entry[..], b"\n"].concat()).unwrap();
    refused("adapter.py is not the file of its receipt");
    for file in ["adapter.json", "adapter.py", "adapter.receipt.json"] {
        std::fs::copy(
            local_1.join(r"adapters\python").join(file),
            package.join(file),
        )
        .unwrap();
    }
    refused("of another installation");
    let protocol = |from: u32, to: u32| {
        let old = [
            format!("\"protocol_version\": {from}"),
            format!("PROTOCOL_VERSION = {from}\n"),
        ];
        let new = [
            format!("\"protocol_version\": {to}"),
            format!("PROTOCOL_VERSION = {to}\n"),
        ];
        lane::revise(
            &os.lane_2,
            [
                ("adapter.json", &old[0], &new[0]),
                ("adapter.py", &old[1], &new[1]),
            ],
        );
        lane::stage(&os.lane_2, &os.config());
    };
    protocol(4, 3);
    refused("its protocol is not 4 but 3");
    protocol(3, 4);
    std::fs::create_dir(adapters.join("other")).unwrap();
    std::fs::copy(
        package.join("adapter.json"),
        adapters.join(r"other\adapter.json"),
    )
    .unwrap();
    refused("ambiguous");
    std::fs::remove_dir_all(adapters.join("other")).unwrap();
    std::fs::remove_dir_all(&package).unwrap();
    refused("no adapter is bound");
    // The peers never noticed.
    assert!(files(&local_1) == peer);
    let (_, result) = os.ask(&analyze("lane_1", commit(&head)));
    assert_eq!(result["result_id"], lanes[0]["result_id"]);
    assert_eq!(result["metrics"]["adapter_starts"], 0);
    // Lane 2 recovers by itself.
    lane::stage(&os.lane_2, &os.config());
    let (code, _) = os.ask(&analyze("lane_2", commit(&head)));
    assert_eq!(code, Some(0));

    // The next release: evidence of the last one is worthless, and what was
    // known of it is the reference the change is measured against.
    os.commit(&[("provider.py", "VALUE = 2\n")]);
    os.release("r2");
    let (code, stale) = os.ask(&analyze("production", source.clone()));
    assert_eq!(
        (code, &stale["gaps"][0]["code"]),
        (Some(1), &json!("CANDIDATE_DRIFT"))
    );
    os.activate("r1");
    std::fs::write(os.base.path().join("switch"), "").unwrap();
    let quiet = with(analyze("production", source), "publish", json!(false));
    std::fs::rename(&store, store.with_extension("kept")).unwrap();
    let (code, mixed) = os.ask(&quiet);
    std::fs::rename(store.with_extension("kept"), &store).unwrap();
    std::fs::remove_file(os.base.path().join("switch")).unwrap();
    assert_eq!(
        (code, &mixed["gaps"][0]["code"]),
        (Some(1), &json!("CANDIDATE_DRIFT"))
    );
    assert_eq!(mixed["metrics"]["adapter_starts"], 1);
    assert!(mixed.get("blocks").is_none(), "facts of two releases");
    let (code, switched) = os.ask(&analyze("production", os.evidence().unwrap()));
    assert_eq!(
        (code, &switched["base_id"]),
        (Some(0), &production["result_id"])
    );
    let changes = switched["changes"].as_array().unwrap();
    let provider = changes.iter().find(|c| c["path"] == "provider.py").unwrap();
    assert_eq!(provider["consumers"], json!(["consumer.py"]));

    // The owner's check decides: a release that is not intact has no evidence.
    std::fs::write(
        os.production().join(r"releases\r2\provider.py"),
        "VALUE = 9\n",
    )
    .unwrap();
    let output = os.evidence().unwrap_err();
    let said = String::from_utf8_lossy(&output.stdout).into_owned();
    assert_eq!(output.status.code(), Some(2), "{output:?}");
    assert!(
        said.contains("provider.py: sha256 does not match"),
        "{said}"
    );
    assert!(files(&release) == sealed, "the sealed release changed");
}

/// A release carries its own copy of the pinned host. Its build takes the ZIP
/// from the directory it is given, as it lies there: without the pinned one
/// the tree gets no Observer. The Guard starts the adapter from the release.
#[test]
fn a_release_brings_the_pinned_host_of_its_adapter() {
    let os = Os::new(|_| String::new());
    // Nothing is where the pin points to.
    let nowhere = os.base.path().join(r"mirror\host.zip");
    lane::furnish_scripts(&os.main, &nowhere, "");
    let head = os.commit(&[("run.ps1", "function Go { }\nGo\n")]);
    let root = os.tree("r1");
    let observer = root.join(r"os_organism\Epoptis\observer");
    let cache = os.base.path().join("cache");
    std::fs::create_dir(&cache).unwrap();
    let archive = cache.join("host.zip");
    let given = ["-HostCache", cache.to_str().unwrap()];
    let refused = |more: &[&str], expected: &str| {
        let output = os.build(&root, more);
        let said = String::from_utf8_lossy(&output.stdout).into_owned();
        assert_eq!(output.status.code(), Some(1), "{said}");
        assert!(said.contains(expected), "{expected}: {said}");
        assert!(!observer.join("bin").exists() && !observer.join(r"adapters\powershell").exists());
    };
    refused(&[], "no -HostCache names the directory with host.zip");
    refused(
        &given,
        "host.zip is missing, and a release build fetches nothing",
    );
    std::fs::write(&archive, "another ZIP").unwrap();
    refused(&given, "host.zip has sha256");
    assert_eq!(std::fs::read(&archive).unwrap(), b"another ZIP");

    std::fs::remove_file(&archive).unwrap();
    lane::supply_host(&archive);
    succeeded(os.build(&root, &given));
    let package = observer.join(r"adapters\powershell");
    let receipt = std::fs::read(package.join("adapter.receipt.json")).unwrap();
    let receipt: Value = serde_json::from_slice(&receipt).unwrap();
    assert_eq!(
        receipt["installation"],
        json!({"root": root, "commit": head})
    );
    assert_eq!(receipt["host"]["root"], json!(package.join("host")));
    os.seal("r1", &root);
    let listed = std::fs::read_to_string(root.join("release.files.sha256")).unwrap();
    assert!(listed.contains("/observer/adapters/powershell/host/pwsh.exe\n"));

    let request = with(
        analyze("production", os.evidence().unwrap()),
        "scope",
        json!({"kind": "paths", "paths": ["run.ps1"]}),
    );
    let (code, result) = os.ask(&with(request, "depth", json!("L4")));
    assert_eq!(code, Some(0), "{result}");
    assert_eq!(result["metrics"]["adapters"][0]["id"], "powershell");
    let edges = block(&result, "run.ps1")["facts"]["edges"]
        .as_array()
        .unwrap();
    assert!(
        edges
            .iter()
            .any(|edge| edge["relation"] == "CALLS" && edge["target"] == "Os:run.ps1#Go")
    );
}
