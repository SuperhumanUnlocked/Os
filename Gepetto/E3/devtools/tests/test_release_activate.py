"""`tools/release/activate.ps1` / `switch-back.ps1` -- journaled cut-over between releases.

BL-162 AP-3 WO-3-C1. Two rehearsal releases are materialized once per module
from the scratch repository of `release_fixtures.py` (two tags, two commits) and
copied into a fresh scratch ProdRoot for every case, beside a scratch instance
configuration whose five service ports are free ports of this host. The tools
run from this worktree's `tools/release`, so their Python probes -- the WO-2-C
manifest reader, the bootstrap's port and lifecycle-lock observation -- are the
real ones, pointed at the scratch instance. `current` / `previous` are real
junctions; the crash states are built with `mklink /J` exactly as an
interruption at that point leaves them on disk.

Nothing here writes the operator's `D:\\Gepetto_Prod` or runs a tool against it
(one case lists it read-only, `default_root_state`), and no case
starts a service: the tools never do, and the "services running" case opens a
bare listening socket of its own.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.E3.devtools.tests.release_fixtures import (  # noqa: F401 - autouse fixture
    DEFAULT_PROD_ROOT,
    EXIT_OK,
    EXIT_REFUSED,
    NO_WINDOW,
    PWSH,
    REPO_ROOT,
    SKIP_UNLESS_TOOLING,
    TAG,
    TOOLS,
    build_repo,
    commit,
    default_root_state,
    entry_files,
    git,
    materialize,
    run_script,
    unseal,
    unseal_scratch_releases,
    write,
)
from Gepetto.persistence import state_root as sr

pytestmark = SKIP_UNLESS_TOOLING

ACTIVATE = TOOLS / "activate.ps1"
SWITCH_BACK = TOOLS / "switch-back.ps1"
COMMON = TOOLS / "release-common.ps1"
SERVICES = ("access", "router", "m2", "workerbee", "caddy")
LOCK_NAME = "bootstrap-campaign.lock"


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def store(tmp_path_factory) -> Path:
    """Two rehearsal releases, r1 (v1.0.0) and r2 (v1.1.0), materialized once.

    Both carry the real wrappers and stub entry modules (`entry_files`), and
    the first materialization installs the forwarder beside `releases`.
    """
    base = tmp_path_factory.mktemp("activate-store")
    repo = build_repo(base, extra=entry_files())
    write(repo / "Gepetto" / "core.py", "VALUE = 2\n")
    commit(repo, "second release", tag="v1.1.0")
    prod, temp = base / "prod", base / "temp"
    for tag, rid in ((TAG, "r1"), ("v1.1.0", "r2")):
        result = materialize(repo, temp, "-Tag", tag, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", rid)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
    yield prod / "releases"
    for rid in ("r1", "r2"):
        unseal(prod / "releases" / rid)


def _free_ports(count: int) -> list[int]:
    sockets = []
    try:
        for _ in range(count):
            probe = socket.socket()
            probe.bind(("127.0.0.1", 0))
            sockets.append(probe)
        return [probe.getsockname()[1] for probe in sockets]
    finally:
        for probe in sockets:
            probe.close()


class Prod:
    """A scratch ProdRoot: releases r1/r2, an instance, nothing activated yet."""

    def __init__(self, base: Path, store: Path) -> None:
        self.root = base / "prod"
        self.temp = base / "temp"
        self.state = base / "state"
        for rid in ("r1", "r2"):
            shutil.copytree(store / rid, self.root / "releases" / rid)
        self.ports = dict(zip(SERVICES, _free_ports(len(SERVICES)), strict=True))
        write(self.root / "instance" / "runtime.local.json", json.dumps({
            "paths": {"data_dir": self.state.as_posix()},
            "services": {name: {"port": port} for name, port in self.ports.items()},
        }))

    @property
    def journal(self) -> Path:
        return self.root / "activation.json"

    @property
    def lock(self) -> Path:
        return self.state / "log" / LOCK_NAME

    def run(self, script: Path, *args: str) -> subprocess.CompletedProcess:
        return run_script(script, self.temp, *args, "-ProdRoot", str(self.root))

    def activate(self, rid: str) -> subprocess.CompletedProcess:
        return self.run(ACTIVATE, "-Tag", rid)

    def target(self, name: str) -> str | None:
        """The release id a junction points at, or None when it does not exist."""
        link = self.root / name
        if not os.path.lexists(link):
            return None
        assert os.path.isjunction(link), f"{link} is not a junction"
        return Path(os.readlink(link)).name

    def junctions(self) -> tuple[str | None, str | None]:
        return self.target("current"), self.target("previous")

    def journal_doc(self) -> dict:
        return json.loads(self.journal.read_text(encoding="utf-8"))

    def link(self, name: str, rid: str | None) -> None:
        """Put a junction on disk the way an interruption would leave it."""
        path = self.root / name
        if os.path.lexists(path):
            os.rmdir(path)  # removes the junction, never the release behind it
        if rid is not None:
            subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(self.root / "releases" / rid)],
                           check=True, capture_output=True, creationflags=NO_WINDOW)

    def write_journal(self, **fields) -> None:
        doc = {"op": "activate", "target": "r2", "old_current": "r1", "step": "intent",
               "started_at": "2026-10-13T00:00:00.000Z", "updated_at": "2026-10-13T00:00:00.000Z"}
        doc.update(fields)
        write(self.journal, json.dumps(doc))


@pytest.fixture
def prod(tmp_path, store) -> Prod:
    return Prod(tmp_path, store)


def _refused_untouched(prod: Prod, result: subprocess.CompletedProcess, before) -> None:
    assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
    assert prod.junctions() == before
    assert not prod.journal.exists()


def _release_identity_files() -> dict[str, bytes]:
    """The code `python -m Gepetto.persistence release-identity` runs, for a
    fixture release: this worktree's tracked `persistence` and `config`
    packages, tests left out."""
    tracked = git(REPO_ROOT, "ls-files", "--", "Gepetto/persistence", "Gepetto/config").splitlines()
    return {path: (REPO_ROOT / path).read_bytes() for path in tracked if "/tests/" not in path}


def _identity_line(prod: Prod, code_root: Path, cwd: Path) -> str:
    """`release-identity` in a real interpreter process, the code imported from
    `code_root` with the release wrapper's environment, pointed at the scratch
    instance. The interpreter is this suite's: the fixture's uv project is
    dependency-free and offline, and `config` needs PyYAML and pydantic --
    what runs is the release's code, never this worktree's."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GEPETTO_") and key not in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME")}
    env |= {"PYTHONPATH": str(code_root), "GEPETTO_ROOT": str(code_root / "Gepetto"),
            "GEPETTO_INSTANCE_DIR": str(prod.root / "instance"), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, "-m", "Gepetto.persistence", "release-identity"],
                            cwd=cwd, env=env, capture_output=True, text=True, timeout=120,
                            creationflags=NO_WINDOW)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 1 and lines[0].startswith("release | OK |"), result.stdout + result.stderr
    return lines[0]


# --------------------------------------------------------------------------- #
# The cut-over
# --------------------------------------------------------------------------- #


class TestActivationCycle:
    def test_activate_activate_switch_back_activate(self, prod):
        first = prod.activate("r1")
        assert first.returncode == EXIT_OK, first.stdout + first.stderr
        assert prod.junctions() == ("r1", None)  # first cut-over: previous stays absent
        assert prod.journal_doc() | {"started_at": "", "updated_at": ""} == {
            "op": "activate", "target": "r1", "old_current": None, "step": "done",
            "started_at": "", "updated_at": "",
        }
        assert "previous stays absent (first cut-over)" in first.stdout

        second = prod.activate("r2")
        assert second.returncode == EXIT_OK, second.stdout + second.stderr
        assert prod.junctions() == ("r2", "r1")
        assert prod.journal_doc()["old_current"] == "r1"

        back = prod.run(SWITCH_BACK)
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert prod.junctions() == ("r1", "r2")
        doc = prod.journal_doc()
        assert (doc["op"], doc["target"], doc["old_current"], doc["step"]) == ("switch-back", "r1", "r2", "done")

        again = prod.activate("r2")
        assert again.returncode == EXIT_OK, again.stdout + again.stderr
        assert prod.junctions() == ("r2", "r1")

    def test_activate_prints_the_start_command_and_starts_nothing(self, prod):
        result = prod.activate("r1")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        entry = prod.root / "current" / "Gepetto" / "bin" / "gepetto.cmd"
        assert f'next (services are NOT started by this tool): "{entry}" start' in result.stdout
        for port in prod.ports.values():
            with socket.socket() as probe:
                assert probe.connect_ex(("127.0.0.1", port)) != 0, f"something listens on {port}"
        assert not prod.lock.exists()

    def test_through_current_the_identity_is_the_real_release_path(self, prod):
        assert prod.activate("r1").returncode == EXIT_OK
        ident = sr.release_identity(root=prod.root / "current")
        assert ident.root == (prod.root / "releases" / "r1").resolve()
        assert ident.root != prod.root / "current"
        assert ident.rehearsal is True

    def test_only_the_active_release_is_production(self, prod, tmp_path):
        """BL-168 AC6 (D1), end to end in real processes: a sealed non-rehearsal
        release, its state outside it, asked through the `release-identity`
        entry the bootstrap reads, with the release's own code. Materialized but not what
        `current` names -> not production; `current` re-pointed at it -> it is.
        The scratch ProdRoot is the only one touched."""
        repo = build_repo(tmp_path / "productive", extra=_release_identity_files())
        made = materialize(repo, tmp_path / "productive" / "temp", "-Tag", TAG, "-ProdRoot", str(prod.root))
        assert made.returncode == EXIT_OK, made.stdout + made.stderr
        release = (prod.root / "releases" / TAG).resolve()
        assert sr.release_identity(root=release).rehearsal is False

        prod.link("current", "r1")
        assert _identity_line(prod, release, tmp_path).endswith(f"| root={release} | production=False")
        prod.link("current", TAG)
        assert _identity_line(prod, release, tmp_path).endswith(f"| root={release} | production=True")
        # The runtime spelling: code imported through the junction, as the wrapper does.
        through = _identity_line(prod, prod.root / "current", tmp_path)
        assert through.endswith(f"| root={release} | production=True")

    # -- the forwarder <ProdRoot>\gepetto.cmd (WO-3-C2, closes H1) --------------

    # BL-168 AC1: each command line is passed to cmd.exe as typed (not built by
    # list2cmdline), so a quoted verb, an empty argument and cmd's own
    # delimiters reach the forwarder exactly as an MCP client's config writes
    # them. The expected argv is stated here, never read from an installed
    # forwarder.
    @pytest.mark.parametrize("line,entry,argv,code", [
        ("start", "bootstrap", ["start"], 0),
        ("status --service router", "bootstrap", ["status", "--service", "router"], 3),
        ("start --service mcp", "bootstrap", ["start", "--service", "mcp"], 0),
        ('"mcp', "bootstrap", ["mcp"], 0),
        ('status "" --key=value "a b" a,b;c', "bootstrap",
         ["status", "", "--key=value", "a b", "a,b;c"], 6),
        ('status "a&b" "50%" "c^d" "e!f"', "bootstrap", ["status", "a&b", "50%", "c^d", "e!f"], 0),
        ("mcp", "mcp", [], 0),
        ('mcp --flag "a b" k=v', "mcp", ["--flag", "a b", "k=v"], 5),
        ('"mcp" --x', "mcp", ["--x"], 0),
        ('"MCP"', "mcp", [], 0),
        ('Mcp "" --key=value "a b" a,b;c xmcpx mcp', "mcp",
         ["", "--key=value", "a b", "a,b;c", "xmcpx", "mcp"], 4),
        ('mcp --a "" --b ""', "mcp", ["--a", "", "--b", ""], 0),
        ('"mcp" "a&b" "x|y" "50%" "c^d" "e!f" "(g)"', "mcp",
         ["a&b", "x|y", "50%", "c^d", "e!f", "(g)"], 0),
        (",mcp x", "mcp", ["x"], 0),
    ], ids=["start", "status", "lifecycle-arg-mcp", "unbalanced-quote-is-no-verb",
            "lifecycle-empty-eq-delims", "lifecycle-cmd-specials", "mcp-bare",
            "mcp-args", "mcp-quoted-verb", "mcp-quoted-upper", "mcp-empty-eq-delims",
            "mcp-empty-not-last", "mcp-cmd-specials", "mcp-leading-delimiter"])
    def test_the_forwarder_dispatches_into_the_current_release(
        self, prod, store, tmp_path, line, entry, argv, code
    ):
        assert prod.activate("r1").returncode == EXIT_OK
        shutil.copyfile(store.parent / "gepetto.cmd", prod.root / "gepetto.cmd")
        report = tmp_path / "report.json"
        env = {key: value for key, value in os.environ.items()
               if key not in ("PYTHONDONTWRITEBYTECODE", "GEPETTO_INSTANCE_DIR", "PYTHONPATH")}
        env |= {"GEPETTO_FIXTURE_REPORT": str(report), "GEPETTO_FIXTURE_EXIT": str(code)}
        # /s: cmd strips exactly the outer pair of quotes, whatever the line holds.
        result = subprocess.run(f'cmd.exe /d /s /c ""{prod.root / "gepetto.cmd"}" {line}"',
                                cwd=tmp_path, env=env, capture_output=True, text=True,
                                creationflags=NO_WINDOW)
        assert result.returncode == code, result.stderr
        assert result.stdout == "", "the forwarder and the wrapper print nothing of their own"
        seen = json.loads(report.read_text(encoding="utf-8"))
        assert (seen["entry"], seen["argv"]) == (entry, argv)
        assert seen["env"] == {
            "GEPETTO_INSTANCE_DIR": str(prod.root / "instance"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(prod.root / "current"),   # cmd keeps the junction spelling (H1)
            "GEPETTO_ROOT": str(prod.root / "current" / "Gepetto"),
            "GEPETTO_REPO": None,
            "GEPETTO_FORWARD_ARGS": None,
        }
        assert seen["dont_write_bytecode"] == 1
        real = (prod.root / "releases" / "r1").resolve()
        assert seen["code_root"] == str(real)            # Python resolves through it
        assert sr.release_identity(root=Path(seen["code_root"])).root == real

    def test_the_forwarder_passes_the_mcp_stream_through_untouched(self, prod, store, tmp_path):
        assert prod.activate("r1").returncode == EXIT_OK
        shutil.copyfile(store.parent / "gepetto.cmd", prod.root / "gepetto.cmd")
        payload = '{"jsonrpc": "2.0", "id": 1, "result": {}}\n'
        env = os.environ | {"GEPETTO_FIXTURE_REPORT": str(tmp_path / "r.json"),
                            "GEPETTO_FIXTURE_STDOUT": payload}
        result = subprocess.run(["cmd.exe", "/c", str(prod.root / "gepetto.cmd"), "mcp"],
                                cwd=tmp_path, env=env, capture_output=True, creationflags=NO_WINDOW)
        assert result.returncode == 0
        assert result.stdout == payload.encode("utf-8")

    def test_the_forwarder_carries_no_absolute_path_and_is_crlf(self):
        raw = (TOOLS / "gepetto.cmd").read_bytes()
        assert raw.count(b"\n") == raw.count(b"\r\n")
        text = raw.decode("ascii")
        assert ":\\" not in text and "%~dp0" in text
        assert 'set "GEPETTO_INSTANCE_DIR=%~dp0instance"' in text
        executable = [line for line in text.splitlines() if not line.lower().startswith("rem")]
        assert not [line for line in executable if line.strip().lower().startswith("echo")]
        # cmd expands percent signs before it sees `rem`: a comment with one
        # would rewrite itself from the caller's arguments.
        assert not [line for line in text.splitlines() if line.lower().startswith("rem") and "%" in line]

    def test_a_stale_lifecycle_lock_does_not_block(self, prod):
        gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                              capture_output=True, text=True, check=True).stdout.strip()
        write(prod.lock, json.dumps({"pid": int(gone), "run_id": "campaign:old", "started_at": "x",
                                     "start_marker": "x"}))
        result = prod.activate("r1")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "; lock STALE)" in result.stdout


# --------------------------------------------------------------------------- #
# Interruptions resume from the journal
# --------------------------------------------------------------------------- #

# (journal step, previous on disk, current on disk) for an interrupted
# `activate r2` over current r1. Each is what a kill at that point leaves.
_CRASH_STATES = [
    pytest.param("intent", None, "r1", id="after-intent"),
    pytest.param("intent", "r1", "r1", id="after-previous-repointed"),
    pytest.param("intent", "r2", "r1", id="after-intent-disk-misleading"),
    pytest.param("previous_done", "r1", "r1", id="after-previous_done"),
    pytest.param("previous_done", "r1", None, id="after-current-removed"),
    pytest.param("previous_done", "r1", "r2", id="after-current-repointed"),
    pytest.param("current_done", "r1", "r2", id="after-current_done"),
]


class TestInterruptedCutover:
    @pytest.mark.parametrize("step,previous,current", _CRASH_STATES)
    @pytest.mark.parametrize("tool", ["activate", "switch-back"])
    def test_any_tool_start_finishes_the_journal(self, prod, step, previous, current, tool):
        prod.link("previous", previous)
        prod.link("current", current)
        prod.write_journal(step=step)
        result = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"from step {step}" in result.stdout
        assert prod.junctions() == ("r2", "r1")
        assert prod.journal_doc()["step"] == "done"

    def test_resuming_a_finished_journal_changes_nothing(self, prod):
        prod.link("previous", "r1")
        prod.link("current", "r2")
        prod.write_journal(step="done")
        before = prod.journal.read_bytes()
        result = prod.run(ACTIVATE, "-Resume")
        assert result.returncode == EXIT_OK
        assert prod.junctions() == ("r2", "r1")
        assert prod.journal.read_bytes() == before

    def test_an_interrupted_first_cutover_leaves_previous_absent(self, prod):
        prod.write_journal(target="r1", old_current=None, step="intent")
        result = prod.activate("r2")  # recovery first, then the new activation
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "[resume] finishing the interrupted activate -> r1 from step intent" in result.stdout
        assert prod.junctions() == ("r2", "r1")


# --------------------------------------------------------------------------- #
# Refusals: exit 2, nothing re-pointed, no journal written
# --------------------------------------------------------------------------- #


class TestCutoverRefusals:
    @pytest.mark.parametrize("text", ["{broken", "[]", '{"op": "activate"}',
                                      json.dumps({"op": "activate", "target": "r2", "old_current": "r1",
                                                  "step": "halfway", "started_at": "", "updated_at": ""})])
    @pytest.mark.parametrize("args", [("activate", "-Tag", "r2"), ("switch-back",), ("activate", "-Resume")])
    def test_an_unparsable_journal_stops_every_tool(self, prod, text, args):
        prod.link("current", "r1")
        write(prod.journal, text)
        result = prod.run(ACTIVATE if args[0] == "activate" else SWITCH_BACK, *args[1:])
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"unparsable activation journal {prod.journal}" in result.stderr
        assert prod.junctions() == ("r1", None)
        assert prod.journal.read_text(encoding="utf-8") == text

    def test_a_rehearsal_is_never_activated_on_the_default_prod_root(self):
        """The rule itself, on the shared function: no test may run a release
        tool against the real default ProdRoot, so the refusal is tested here."""
        script = (f". '{COMMON}'; foreach ($case in @(@($true, '{DEFAULT_PROD_ROOT}'), "
                  "@($true, 'd:\\gepetto_prod\\'), @($false, 'D:\\Gepetto_Prod'), @($true, 'D:\\Elsewhere'))) "
                  "{ try { Assert-NotRehearsalOnDefault $case[0] $case[1]; 'allowed' } "
                  "catch { if (Test-Refused $_) { 'refused: ' + $_.Exception.Message } else { throw } } }")
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, creationflags=NO_WINDOW).stdout
        lines = out.strip().splitlines()
        assert lines[0].startswith("refused: a rehearsal release is never materialized or activated on the default ProdRoot")
        assert lines[1].startswith("refused:")
        assert lines[2:] == ["allowed", "allowed"]

    def test_the_default_prod_root_is_never_created(self, prod, tmp_path):
        """A missing ProdRoot -- the default on a test host -- is refused, not made.

        Never run against the real `D:\\Gepetto_Prod`: past its existence check
        (activate.ps1:64) the tool resumes the journal (:65), which writes. The
        absent default is stood in for by an absent scratch root, because the
        refusal is the same line for any path; the rehearsal-on-default rule is
        `test_a_rehearsal_is_never_activated_on_the_default_prod_root`. The real
        root, present or not, is listed before and after and must not move.
        """
        before = default_root_state()
        absent = tmp_path / "no-prod-root"
        result = run_script(ACTIVATE, prod.temp, "-Tag", "r1", "-ProdRoot", str(absent))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"no ProdRoot at {absent}" in result.stderr
        assert not os.path.lexists(absent)
        assert default_root_state() == before

    @pytest.mark.parametrize("tamper,named", [
        (lambda rel: (rel / "Gepetto" / "core.py").write_bytes(b"VALUE = 3\n"),
         "Gepetto/core.py: sha256 does not match release.files.sha256"),
        (lambda rel: (rel / "Gepetto" / "extra.py").write_bytes(b""),
         "Gepetto/extra.py: in the release tree but not listed"),
        (lambda rel: (rel / "docs" / "with space.txt").unlink(),
         "docs/with space.txt: listed but missing"),
        (lambda rel: (rel / "Gepetto" / "EC" / "caddy" / "runtime" / "caddy.exe").write_bytes(b"MZ other"),
         "Gepetto/EC/caddy/runtime/caddy.exe: does not match caddy.sha256"),
        (lambda rel: (rel / ".venv" / "Scripts" / "planted.exe").write_bytes(b"x"),
         ".venv: venv_digest does not recompute"),
    ], ids=["changed", "unlisted", "missing", "caddy", "venv"])
    def test_a_tampered_release_is_refused_naming_the_path(self, prod, tamper, named):
        prod.link("current", "r1")
        tamper(prod.root / "releases" / "r2")
        result = prod.activate("r2")
        _refused_untouched(prod, result, ("r1", None))
        assert f"release r2 failed verification: {named}" in result.stderr

    def test_switch_back_without_a_previous_release_is_refused(self, prod):
        prod.link("current", "r1")
        result = prod.run(SWITCH_BACK)
        _refused_untouched(prod, result, ("r1", None))
        assert "there is no previous release to switch back to" in result.stderr

    def test_the_current_release_is_not_activated_again(self, prod):
        prod.link("current", "r1")
        result = prod.activate("r1")
        _refused_untouched(prod, result, ("r1", None))
        assert "release r1 is already current" in result.stderr

    def test_a_missing_instance_configuration_is_refused(self, prod):
        (prod.root / "instance" / "runtime.local.json").unlink()
        result = prod.activate("r1")
        _refused_untouched(prod, result, (None, None))
        assert "no instance configuration" in result.stderr

    def test_a_listener_on_a_configured_port_is_refused(self, prod):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", prod.ports["router"]))
            listener.listen()
            result = prod.activate("r1")
        _refused_untouched(prod, result, (None, None))
        assert f"services are running: listener on port {prod.ports['router']} (pid {os.getpid()})" in result.stderr

    @pytest.mark.parametrize("holder,verdict", [
        (lambda: {"pid": os.getpid(), "run_id": "campaign:live", "started_at": "x"}, "UNKNOWN"),
        (lambda: "not a holder", "malformed"),
    ], ids=["unverifiable-live-holder", "malformed"])
    def test_a_held_lifecycle_lock_is_refused(self, prod, holder, verdict):
        write(prod.lock, json.dumps(holder()))
        result = prod.activate("r1")
        _refused_untouched(prod, result, (None, None))
        assert f"a lifecycle lock is held ({verdict}): {prod.lock}" in result.stderr

    def test_an_interpreter_that_is_not_uv_managed_is_refused(self, prod):
        cfg = prod.root / "releases" / "r1" / ".venv" / "pyvenv.cfg"
        text = cfg.read_text(encoding="utf-8").splitlines()
        cfg.write_text("\n".join("home = C:\\Windows" if line.startswith("home") else line for line in text) + "\n",
                       encoding="utf-8")
        result = prod.activate("r1")
        _refused_untouched(prod, result, (None, None))
        assert "release r1 interpreter check failed" in result.stderr and "is not uv-managed" in result.stderr

    def test_a_missing_release_is_refused(self, prod):
        result = prod.activate("r9")
        _refused_untouched(prod, result, (None, None))
        assert "no release r9 at" in result.stderr
