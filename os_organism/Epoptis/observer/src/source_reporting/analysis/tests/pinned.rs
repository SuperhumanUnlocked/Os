//! An adapter on the real pinned PowerShell host: staged by the lane command
//! from the verified ZIP, started by the Guard, and refused when the host is
//! not the one its receipt has.

use super::external::lane;
use super::*;
use crate::collector::job::Job;

const SCRIPT: &str = "app/run.ps1";

/// A lane with the Python adapter and one for the pinned host, which comes
/// from `mirror` when it is not in `cached`.
pub(super) struct Hosted {
    pub lab: Lab,
    config: PathBuf,
    pub cached: PathBuf,
    mirror: PathBuf,
}

impl Hosted {
    pub fn new() -> Self {
        let lab = Lab::new(FILES);
        lab.context("lane_1", &NEVER);
        let base = lab.rig.base.path().to_path_buf();
        let hosted = Self {
            config: base.join(r"Local\machine-config\observer.local.json"),
            cached: base.join(r"Local\epoptis-observer\cache\host.zip"),
            mirror: base.join(r"mirror\host.zip"),
            lab,
        };
        std::fs::create_dir(base.join("mirror")).unwrap();
        lane::furnish(&hosted.lab.rig.main, "");
        // Once there is such a file, a run changes its own host.
        let hook = format!(
            "if ([System.IO.File]::Exists('{}')) {{ [System.IO.File]::AppendAllText(\"$PSHOME\\LICENSE.txt\", 'x') }}",
            base.join("trap").display()
        );
        lane::furnish_scripts(&hosted.lab.rig.main, &hosted.mirror, &hook);
        std::fs::write(
            hosted.lab.rig.main.join(r".git\info\exclude"),
            ".venv/\nos_organism/\n",
        )
        .unwrap();
        hosted.lab.rig.commit(&[(SCRIPT, "exit 0\n")]);
        hosted
    }

    fn adapters(&self) -> PathBuf {
        let structure = self.lab.structure("lane_1");
        structure.parent().unwrap().join(ADAPTERS_DIR)
    }

    /// The exit code of `stage-adapters` and what it said.
    pub fn stage(&self) -> (Option<i32>, String) {
        let config = self.config.to_str().unwrap();
        let arguments = ["stage-adapters", "-Config", config];
        let output = lane::lane_command(&self.lab.rig.main, &arguments, None);
        let said = String::from_utf8_lossy(&output.stdout).into_owned();
        (output.status.code(), said)
    }

    fn bound(&self) -> adapter::Bound {
        adapter::resolve(&Home {
            adapters: self.adapters(),
            scratch: self.lab.rig.base.path().join("unused"),
            root: &self.lab.rig.main,
            release: None,
        })
    }
}

/// The pinned host starts inside its Job, not put there afterwards, and with
/// the Guard's environment alone it writes nothing into the user's profile
/// and nothing beside itself. Any other file in its folder, a packaged host
/// and an older package are refused before a start; facts on file need no host.
#[test]
fn a_pinned_host_runs_contained_and_only_as_its_receipt_has_it() {
    let hosted = Hosted::new();
    lane::supply_host(&hosted.cached);
    // Nothing is at the mirror: what the cache has is enough.
    let (code, said) = hosted.stage();
    assert_eq!(code, Some(0), "{said}");

    let bound = hosted.bound();
    assert_eq!(bound.refused, BTreeMap::new());
    let of_scripts = |own: &&adapter::External| own.tool().language == Label::PowerShell;
    let adapter = bound.adapters.iter().find(of_scripts).unwrap();
    let base = hosted.lab.rig.base.path();
    let [private, profile] = ["private", "profile"].map(|name| base.join(name));
    for dir in [&private, &profile] {
        std::fs::create_dir(dir).unwrap();
    }
    let (line, mut environment) = adapter.start(&private, Path::new("--version"));
    // Where .NET finds the user's profile, here one that can be looked at.
    environment.push(("USERPROFILE".into(), profile.display().to_string()));
    let [out, err] = ["out", "err"].map(|name| std::fs::File::create(base.join(name)).unwrap());
    let job = Job::spawn(&line, &private, &environment, &out, &err).unwrap();
    assert!(job.placed_at_creation());
    assert_eq!(job.wait(Duration::from_secs(60)), Some(0));
    drop(job);
    let said = std::fs::read_to_string(base.join("out")).unwrap();
    assert!(said.contains(r#""id":"powershell""#), "{said}");
    // .NET makes the folder of the startup profile, which stays empty.
    let written = adapter::files_below(&profile).unwrap();
    assert!(written.is_empty(), "{written:?}");
    assert_eq!(hosted.bound().refused, BTreeMap::new());

    let request = analyze(
        commit(&hosted.lab.head()),
        json!({"depth": "L1", "publish": false, "scope": {"kind": "paths", "paths": [SCRIPT]}}),
    );
    let ask = || {
        let context = hosted.lab.context("lane_1", &NEVER);
        run(&context, request.to_string().as_bytes()).unwrap()
    };
    let answered = || {
        let result = ask();
        assert_eq!(result.status, Status::Complete, "{:?}", result.gaps);
        assert_eq!(block(&result, SCRIPT).depth, Some(Depth::L1));
        assert_eq!(result.metrics.adapters[0].id, "powershell");
    };
    answered();

    let refused_as = |code: GapCode, expected: &str| {
        let result = ask();
        assert_eq!(codes(&result), [code], "{expected}");
        let detail = &result.gaps[0].detail;
        assert!(detail.contains(expected), "{expected}: {detail}");
        assert_eq!(result.metrics.adapter_starts, 0, "{expected}");
    };
    let refused = |expected: &str| refused_as(GapCode::AdapterFailed, expected);
    let package = hosted.adapters().join("powershell");
    let host = package.join("host");
    let extra = host.join(r"Modules\extra.psm1");
    std::fs::write(&extra, "").unwrap();
    refused("Modules/extra.psm1 lies in the host folder and is not in its receipt");
    std::fs::remove_file(extra).unwrap();

    let linked = host.join("linked");
    let made = std::process::Command::new("cmd")
        .args(["/d", "/c", "mklink", "/J"])
        .args([&linked, &profile])
        .output()
        .unwrap();
    assert!(made.status.success(), "{made:?}");
    refused("linked of its host is a link or an alias");
    std::fs::remove_dir(linked).unwrap();

    let own = host.join("LICENSE.txt");
    let text = std::fs::read(&own).unwrap();
    std::fs::remove_file(&own).unwrap();
    refused("LICENSE.txt is not the file of its receipt");
    std::fs::write(&own, text).unwrap();

    let file = package.join("adapter.receipt.json");
    let receipt = std::fs::read(&file).unwrap();
    let store = r"C:\Program Files\WindowsApps\Microsoft.PowerShell_7.7.1.0_x64__8wekyb3d8bbwe";
    for (change, expected) in [
        (
            json!({"host": {"root": store}}),
            "its host is a packaged one, below WindowsApps",
        ),
        (
            json!({"host": {"root": hosted.mirror.parent()}}),
            "its host is not the package's own copy",
        ),
        (json!({"schema_version": 2}), "its schema is not 3 but 2"),
        (
            json!({"protocol_version": 3}),
            "its protocol is not 4 but 3",
        ),
    ] {
        let mut document: Value = serde_json::from_slice(&receipt).unwrap();
        for (key, value) in change.as_object().unwrap() {
            match value.get("root") {
                Some(root) => document[key]["root"] = root.clone(),
                None => document[key] = value.clone(),
            }
        }
        std::fs::write(&file, document.to_string()).unwrap();
        refused_as(GapCode::AdapterMissing, expected);
    }
    std::fs::write(&file, receipt).unwrap();

    let published = || {
        let scope = json!({"kind": "paths", "paths": [SCRIPT]});
        let request = analyze(
            commit(&hosted.lab.head()),
            json!({"depth": "L1", "delivery": "FULL", "scope": scope}),
        );
        let context = hosted.lab.context("lane_1", &NEVER);
        run(&context, request.to_string().as_bytes()).unwrap()
    };
    external::checked_at_launch(&own, SCRIPT, published, || {
        hosted.lab.rig.commit(&[(SCRIPT, "exit 1\n")]);
    });
    hosted.lab.rig.commit(&[(SCRIPT, "exit 2\n")]);
    let trap = base.join("trap");
    std::fs::write(&trap, "").unwrap();
    external::changed_while_it_ran(&hosted.lab, &own, SCRIPT, published, || {
        std::fs::remove_file(&trap).unwrap();
    });
    std::fs::rename(&host, package.join("aside")).unwrap();
    let result = published();
    assert_eq!(
        (result.status, result.metrics.adapter_starts),
        (Status::Complete, 0)
    );
}

/// What is not the pinned ZIP is neither used nor kept. A machine without it
/// stages everything else, says so and keeps the package it had.
#[test]
fn a_host_that_cannot_be_supplied_costs_only_its_package() {
    let hosted = Hosted::new();
    let [python, scripts] =
        ["python", "powershell"].map(|id| hosted.adapters().join(id).join("adapter.receipt.json"));
    let fails = |expected: &str| {
        let (code, said) = hosted.stage();
        assert_eq!(code, Some(1), "{said}");
        for text in [
            expected,
            "not staged: powershell; everything else is in place",
        ] {
            assert!(said.contains(text), "{text}: {said}");
        }
        assert!(python.exists(), "{said}");
        std::fs::remove_dir_all(python.parent().unwrap()).unwrap();
        let cache = hosted.cached.parent().unwrap();
        assert_eq!(std::fs::read_dir(cache).unwrap().count(), 0, "{said}");
    };
    std::fs::write(&hosted.mirror, "another ZIP").unwrap();
    fails("host.zip gave sha256");
    assert!(!scripts.exists());

    std::fs::remove_file(&hosted.mirror).unwrap();
    lane::supply_host(&hosted.mirror);
    let (code, said) = hosted.stage();
    assert_eq!(code, Some(0), "{said}");
    assert!(hosted.cached.exists() && python.exists());
    let before = std::fs::read(&scripts).unwrap();

    std::fs::remove_file(&hosted.mirror).unwrap();
    std::fs::remove_file(&hosted.cached).unwrap();
    std::fs::write(&hosted.cached, "another ZIP").unwrap();
    fails("discarding the cached");
    assert!(std::fs::read(&scripts).unwrap() == before);
    assert!(!hosted.bound().refused.contains_key(&Label::PowerShell));
}
