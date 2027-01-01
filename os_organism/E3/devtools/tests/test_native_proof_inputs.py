"""The comparison that decides whether a passed native proof still counts.

`tools/rust/Compare-NativeProofInputs.ps1` answers UNCHANGED, CHANGED or
UNKNOWN. A false UNCHANGED would carry a proof to a candidate it never ran on,
and no other gate builds the Rust projects, so each case here is a way to get
one: an input that is not looked at, a delta read from the wrong side, or an
answer given without a complete comparison.

Everything runs on a private repository with private Cargo and rustup homes.
Only the host's Git, PowerShell, MSVC and Windows SDK are the real ones; they
are read. One record is made and every case starts from a copy of that state.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the native proof target is Windows MSVC")

REPO_ROOT = Path(__file__).resolve().parents[4]
HELPER = "tools/rust/Compare-NativeProofInputs.ps1"
OBSERVER = "os_organism/Epoptis/observer"
FIXTURE = "os_organism/Epoptis/source_reporting/fixtures/domains.json"
UNRELATED = "docs/notes.md"
TOOLCHAIN = "homes/rustup/toolchains/1.2.3-x86_64-pc-windows-msvc"
EXIT = {"UNCHANGED": 0, "CHANGED": 3, "UNKNOWN": 2}

FILES = {
    ".gitignore": "/.venv/\n*.log\n",
    UNRELATED: "a note\n",
    f"{OBSERVER}/Cargo.toml": '[package]\nname = "observer"\n',
    f"{OBSERVER}/Cargo.lock": "version = 4\n",
    f"{OBSERVER}/rust-toolchain.toml": '[toolchain]\nchannel = "1.2.3"\ntargets = ["x86_64-pc-windows-msvc"]\n',
    f"{OBSERVER}/src/main.rs": "fn main() {}\n",
    FIXTURE: "{}\n",
    "os_organism/Epoptis/dependency_reporting/Invoke-DependencyReport.ps1": "exit 0\n",
    "os_organism/Epoptis/dependency_reporting/Invoke-Observer.ps1": "exit 0\n",
    "os_organism/Epoptis/language_adapters/powershell-host.json": "{}\n",
    "os_organism/Epoptis/language_adapters/powershell/adapter.json": "{}\n",
    "os_organism/Epoptis/language_adapters/powershell/adapter.ps1": "exit 0\n",
    "os_organism/Epoptis/language_adapters/python/adapter.json": "{}\n",
    "os_organism/Epoptis/language_adapters/python/adapter.py": "pass\n",
    "tools/release/release-common.ps1": "exit 0\n",
    "tools/Invoke-RustProvision.ps1": "exit 0\n",
    "tools/rust/tool-pins.toml": '[toolchain]\nversion = "1.2.3"\ntarget = "x86_64-pc-windows-msvc"\n',
}
OUTSIDE = {
    "proof.ps1": "cargo test\n",
    "python/python.exe": "base python",
    "python/python314.dll": "base library",
    "homes/cargo/bin/rustup.exe": "rustup",
    "homes/cargo/bin/cargo-nextest.exe": "nextest",
    "homes/cargo/bin/cargo-llvm-cov.exe": "llvm-cov",
    "homes/cargo/.crates2.json": json.dumps({"installs": {
        "cargo-nextest 0.9.1 (registry+x)": {"features": []},
        "cargo-llvm-cov 0.9.2 (registry+x)": {"features": []},
    }}),
    f"{TOOLCHAIN}/bin/rustc.exe": "rustc",
    f"{TOOLCHAIN}/lib/rustlib/x86_64-pc-windows-msvc/lib/std.rlib": "std",
    f"{TOOLCHAIN}/lib/rustlib/multirust-channel-manifest.toml": '[pkg.rustc]\nversion = "1.2.3 (abc 2026-01-01)"\n',
}


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


class Lab:
    """A repository, the homes beside it and the record of its first commit."""

    def __init__(self, base: Path):
        self.base = base
        self.repo = base / "repo"
        self.record = base / "proof.json"
        ambient = re.compile(r"^(GIT_|CARGO|RUST|PYTHON|CC|CL$|LINK$|LIB$|INCLUDE$)", re.IGNORECASE)
        self.env = {name: value for name, value in os.environ.items() if not ambient.match(name)}
        self.env |= {
            "CARGO_HOME": str(base / "homes/cargo"),
            "RUSTUP_HOME": str(base / "homes/rustup"),
            "GIT_CONFIG_GLOBAL": "NUL",
            "GIT_CONFIG_NOSYSTEM": "1",
        }

    def git(self, *arguments: str) -> str:
        identity = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        done = subprocess.run(["git", *identity, *arguments], cwd=self.repo, env=self.env,
                              capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "next")
        return self.git("rev-parse", "HEAD")

    def helper(self, *arguments: str) -> tuple[int, str]:
        done = subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(self.repo / HELPER), *arguments],
            cwd=self.base, env=self.env, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert not done.stderr, done.stderr
        return done.returncode, done.stdout

    def make_record(self, target: Path) -> tuple[int, str]:
        return self.helper("-Action", "Record", "-Project", "observer", "-Commit", self.git("rev-parse", "HEAD"),
                           "-Procedure", str(self.base / "proof.ps1"), "-RecordFile", str(target))

    def expect(self, result: str, *said: str, staged: bool = False, project: str = "observer") -> str:
        """Compare HEAD, or the index, with the record; `said` must be printed."""
        candidate = ["-Staged"] if staged else ["-Candidate", self.git("rev-parse", "HEAD")]
        code, output = self.helper("-Action", "Compare", "-Project", project,
                                   "-RecordFile", str(self.record), *candidate)
        assert f"PROJECT={project} RESULT={result}" in output, output
        assert code == EXIT[result], output
        for text in said:
            assert text in output, output
        return output


@pytest.fixture(scope="module")
def proven(tmp_path_factory) -> Path:
    base = tmp_path_factory.mktemp("proven")
    lab = Lab(base)
    _write(lab.repo, FILES)
    _write(base, OUTSIDE)
    (lab.repo / HELPER).write_bytes((REPO_ROOT / HELPER).read_bytes())
    _write(lab.repo, {".venv/pyvenv.cfg": f"home = {base / 'python'}\nversion_info = 3.14.0\n",
                      ".venv/Scripts/python.exe": "launcher", ".venv/Scripts/ty.exe": "ty"})
    lab.git("init", "-q")
    lab.git("config", "core.autocrlf", "false")
    lab.commit()
    code, output = lab.make_record(lab.record)
    assert code == 0, output
    return base


@pytest.fixture
def lab(proven, tmp_path) -> Lab:
    shutil.copytree(proven, tmp_path / "lab")
    return Lab(tmp_path / "lab")


def test_an_unrelated_edit_keeps_the_proof(lab):
    before = (lab.repo / ".git/index").read_bytes()
    lab.expect("UNCHANGED", "DELTA=0 ")
    assert (lab.repo / ".git/index").read_bytes() == before, "the comparison wrote the index"
    _write(lab.repo, {UNRELATED: "another note\n", f"{OBSERVER}-notes/x.rs": "a sibling, not the project\n"})
    lab.commit()
    lab.expect("UNCHANGED", "DELTA=2 INPUT_PATHS=0 ")


@pytest.mark.parametrize("path", [
    FIXTURE,
    "os_organism/Epoptis/language_adapters/python/adapter.py",
    "tools/release/release-common.ps1",
    "os_organism/.cargo/config.toml",
    "clippy.toml",
    "tools/.gitattributes",
])
def test_an_input_outside_the_project_changes_it(lab, path):
    _write(lab.repo, {path: "changed = 1\n"})
    lab.commit()
    lab.expect("CHANGED", "INPUT_PATHS=1 ", f"PATH={path}")


def test_a_move_a_deletion_and_a_mode_change_each_count(lab):
    source = f"{OBSERVER}/src/main.rs"
    lab.git("mv", source, "docs/main.rs")
    lab.commit()
    lab.expect("CHANGED", f"PATH={source}")
    lab.git("mv", "docs/main.rs", source)
    lab.git("mv", UNRELATED, f"{OBSERVER}/src/notes.md")
    lab.commit()
    lab.expect("CHANGED", "INPUT_PATHS=1 ", f"PATH={OBSERVER}/src/notes.md")
    lab.git("mv", f"{OBSERVER}/src/notes.md", UNRELATED)
    lab.git("rm", "-q", FIXTURE)
    lab.git("update-index", "--chmod=+x", source)
    lab.git("commit", "-q", "-m", "next")
    lab.expect("CHANGED", "INPUT_PATHS=2 ", f"PATH={FIXTURE}", f"PATH={source}")


@pytest.mark.parametrize(("path", "identity"), [
    ("homes/cargo/bin/cargo-nextest.exe", "tool.cargo-nextest"),
    (f"{TOOLCHAIN}/bin/rustc.exe", "toolchain.files"),
    ("repo/.venv/Scripts/python.exe", "python.launcher"),
    ("repo/.venv/Scripts/ty.exe", "python.ty"),
    ("homes/cargo/config.toml", "settings.config"),
])
def test_a_tool_only_change_changes_it_without_a_git_delta(lab, path, identity):
    _write(lab.base, {path: "changed"})
    lab.expect("CHANGED", "DELTA=0 ", "DIFFERENT=1", f"IDENTITY={identity} ")


def test_a_build_setting_changes_it_and_its_value_is_not_shown(lab):
    lab.env["RUSTFLAGS"] = "-Cprivate-value"
    output = lab.expect("CHANGED", "IDENTITY=settings.environment ", "RUSTFLAGS=")
    assert "private-value" not in output


def test_only_ambient_environment_is_bound(lab):
    # The settings the qualification procedure makes for its whole run.
    settings = {"CARGO_NET_OFFLINE": "true", "CARGO_HTTP_PROXY": "http://127.0.0.1:9",
                "RUSTUP_AUTO_INSTALL": "0", "CARGO_TARGET_DIR": str(lab.base / "target")}
    ambient = {"CARGO_PROFILE_DEV_DEBUG": "1"}
    plain = lab.env
    lab.env = plain | settings | ambient
    lab.record = lab.base / "qualified.json"
    code, output = lab.make_record(lab.record)
    assert code == 0, output
    lab.env = plain | ambient
    lab.expect("UNCHANGED", "DIFFERENT=0")
    # One that only its release step sets would reach the test builds as well.
    for name in ("CARGO_PROFILE_DEV_DEBUG", "CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS"):
        lab.env = plain | ambient | {name: "another"}
        lab.expect("CHANGED", "DIFFERENT=1", "IDENTITY=settings.environment ")


def test_only_the_staged_state_is_judged_with_staged(lab):
    lab.expect("UNCHANGED", "CANDIDATE=INDEX", staged=True)
    _write(lab.repo, {FIXTURE: '{"staged": 1}\n'})
    lab.expect("UNKNOWN", "not clean", FIXTURE, staged=True)
    lab.git("add", FIXTURE)
    lab.expect("CHANGED", f"PATH={FIXTURE}", staged=True)
    # HEAD still holds the proven state: it must not answer for the index.
    lab.expect("UNKNOWN", "not clean")


def test_an_unresolved_index_is_unknown(lab):
    branch = lab.git("branch", "--show-current")
    lab.git("checkout", "-q", "-b", "other")
    _write(lab.repo, {UNRELATED: "theirs\n"})
    lab.commit()
    lab.git("checkout", "-q", branch)
    _write(lab.repo, {UNRELATED: "ours\n"})
    lab.commit()
    with pytest.raises(subprocess.CalledProcessError):
        lab.git("merge", "other")
    lab.expect("UNKNOWN", "unresolved entries", staged=True)


def test_an_input_git_does_not_report_is_unknown(lab):
    _write(lab.repo, {f"{OBSERVER}/src/build.log": "ignored\n"})
    lab.expect("UNKNOWN", "an ignored file lies among the inputs")
    (lab.repo / OBSERVER / "src/build.log").unlink()
    lab.git("update-index", "--assume-unchanged", FIXTURE)
    _write(lab.repo, {FIXTURE: "edited\n"})
    lab.expect("UNKNOWN", "Git does not check this input")


def test_a_missing_input_is_never_a_result(lab):
    (lab.base / "homes/cargo/bin/cargo-llvm-cov.exe").unlink()
    lab.expect("UNKNOWN", "missing: ", "cargo-llvm-cov.exe")
    target = lab.base / "second.json"
    code, output = lab.make_record(target)
    assert (code, target.exists()) == (2, False), output
    lab.git("rm", "-q", "-r", str(Path(FIXTURE).parent))
    lab.commit()
    code, output = lab.make_record(target)
    assert (code, target.exists()) == (2, False), output
    assert "has no os_organism/Epoptis/source_reporting/fixtures/" in output


def _drop_identity(record: dict) -> None:
    del record["identities"]["git"]


@pytest.mark.parametrize(("damage", "reason"), [
    (None, "no record"),
    (lambda record: record.pop("lock_sha256"), "incomplete: no lock_sha256"),
    (_drop_identity, "its identities are not those of the table"),
    (lambda record: record.update(tree="0" * 40), "differ in tree"),
    (lambda record: record.update(commit="0" * 40), "git cat-file exit"),
    (lambda record: record.update(table_version=99), "table version 99"),
], ids=["absent", "field", "identity", "tree", "commit", "table"])
def test_a_record_that_does_not_hold_is_unknown(lab, damage, reason):
    if damage is None:
        lab.record.unlink()
    else:
        record = json.loads(lab.record.read_text(encoding="utf-8"))
        damage(record)
        lab.record.write_text(json.dumps(record), encoding="utf-8")
    lab.expect("UNKNOWN", reason)


def test_a_changed_helper_cannot_certify_a_record_it_did_not_make(lab):
    with (lab.repo / HELPER).open("ab") as helper:
        helper.write(b"# another rule\r\n")
    lab.commit()
    lab.expect("UNKNOWN", "made by another helper")


def test_a_project_that_has_not_landed_is_unknown(lab):
    lab.expect("UNKNOWN", "has not landed", project="rust-adapter")
    lab.expect("UNKNOWN", "has not landed", project="javascript-adapter")


def test_a_record_is_written_once_and_outside_the_repository(lab):
    before = lab.record.read_bytes()
    code, output = lab.make_record(lab.record)
    assert (code, "exists already" in output) == (2, True), output
    assert lab.record.read_bytes() == before
    code, output = lab.make_record(lab.repo / "proof.json")
    assert (code, "outside the repository" in output) == (2, True), output
    assert not lab.git("status", "--porcelain")
