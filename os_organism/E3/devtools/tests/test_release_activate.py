"""The release tools end to end: forwarder, entry, prepare, the candidate's
flow and the journaled cut-over of `activate.ps1` / `switch-back.ps1`.

Two rehearsal releases (r1, r2) and one candidate (v2.0.0) are materialized
once per module from scratch repositories (`release_fixtures.py`) and copied
into a fresh scratch ProdRoot for every case, beside a scratch instance whose
six service ports (five configured, the Observer's derived as Caddy + 820) are
free ports of this host and the four stores at their expected versions. The
fence's probes and the snapshots run on the outgoing release's copy of this
worktree's code, pointed at the scratch instance.
`current` / `previous` are real junctions; the crash states are built with
`mklink /J` exactly as an interruption at that point leaves them on disk.

The release tools have no default root (BL-203): every run names a scratch
ProdRoot, and nothing here names a production root of the host. The
rehearsal guard is proven on isolated production-like roots
(`rehearsal_target_root`), unchanged after each refusal (`tree_state`). No
service starts: the
MainHost entry modules are stubs (`entry_files`), and the "services running"
cases open a bare listening socket of their own.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import random
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest

from os_organism.config.env_registry import DIRECT_ENV_REGISTRY, EnvReason
from os_organism.E3.devtools.tests.release_fixtures import (  # noqa: F401 - autouse fixtures
    ASSESSMENT,
    CAPABILITY_FILE,
    EXIT_FAILED,
    EXIT_OK,
    EXIT_REFUSED,
    GIT,
    INSTANCE_ROOT_VARIABLES,
    NO_WINDOW,
    OBSERVER_LANE_COMMAND,
    OBSERVER_PROBE_ANSWER,
    OBSERVER_PROBE_CALLS,
    PRODUCTION_TARGET_CASES,
    PWSH,
    REHEARSAL_TARGET_CASES,
    REPO_ROOT,
    SKIP_UNLESS_TOOLING,
    TAG,
    TOOLS,
    UV,
    as_v1_release,
    build_repo,
    child_env,
    commit,
    digest_text,
    entry_files,
    expected_tree_listing,
    expected_venv_listing,
    git,
    isolated_instance_roots,
    materialize,
    operator_sid,
    production_target_root,
    rehearsal_target_root,
    run_script,
    sha,
    tree_state,
    unseal,
    unseal_scratch_releases,
    v1_wrapper_files,
    venv_home,
    without_instance_roots,
    write,
)
from os_organism.persistence import state_root as sr
from os_organism.persistence.db_registry import db_file_name
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.migration_admission import LOCK_KEYS
from os_organism.persistence.migration_rehearsal import record_digest
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.tests.test_lane_reference import _placement
from os_organism.persistence.tests.test_migration_admission import FLOW_RECEIPT_KEYS
from os_organism.persistence.tests.test_reference_intake import (
    _GOV_BASELINE,
    _I2_ENTRY,
    _REG_BASELINE,
    _client,
    _clients,
    _edit_json,
    _profiles,
    _write_machine,
)
from os_organism.persistence.tests.test_state_root import mark_state_root

pytestmark = SKIP_UNLESS_TOOLING

ACTIVATE = TOOLS / "activate.ps1"
SWITCH_BACK = TOOLS / "switch-back.ps1"
COMMON = TOOLS / "release-common.ps1"
# The five configured service ports; the Epoptis Observer is the
# sixth service, its port derived as Caddy + 820 and never configured.
CONFIGURED = ("access", "router", "m2", "workerbee", "caddy")
SERVICES = (*CONFIGURED, "epoptis")
OBSERVER_OFFSET = 820
_NOT_CADDY = tuple(name for name in CONFIGURED if name != "caddy")
LOCK_NAME = "bootstrap-campaign.lock"


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="module")
def store(tmp_path_factory) -> Path:
    """Two rehearsal releases, r1 (v1.0.0) and r2 (v1.1.0), materialized once.

    Both carry the real wrappers and stub entry modules (`entry_files`) and
    the v1-layout pass-throughs of a release that predates the rename
    (`v1_wrapper_files`, BL-205 O-1), and
    the first materialization installs the forwarder os.cmd beside `releases`. Each
    is the outgoing release of some case, whose code answers the fence's
    probes: its venv borrows this suite's site-packages (pydantic, yaml,
    psutil -- the fixture project declares no dependency), and venv_digest is
    recomputed so the release still verifies.
    """
    base = tmp_path_factory.mktemp("activate-store")
    repo = build_repo(base, extra=_outgoing_files() | entry_files() | v1_wrapper_files())
    write(repo / "os_organism" / "core.py", "VALUE = 2\n")
    commit(repo, "second release", tag="v1.1.0")
    prod, temp = base / "prod", base / "temp"
    site = Path(sys.executable).resolve().parents[1] / "Lib" / "site-packages"
    for tag, rid in ((TAG, "r1"), ("v1.1.0", "r2")):
        result = materialize(repo, temp, "-Tag", tag, "-ProdRoot", str(prod),
                             "-Rehearsal", "-ReleaseId", rid)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        release = prod / "releases" / rid
        unseal(release)
        write(release / ".venv" / "Lib" / "site-packages" / "zz_suite_deps.pth", f"{site}\n")
        _rewrite_manifest(release, venv_digest=digest_text(expected_venv_listing(release)))
    # The checkout activate and switch-back run from (`Prod.run`): r2's tree,
    # outside every ProdRoot -- this worktree's tools/release, real code and a
    # venv for a first cut-over's probes, and the stand-in Observer lane
    # command the fence probes with. This worktree's own lane
    # command would read the real machine file, which has no fixture port.
    shutil.copytree(prod / "releases" / "r2", base / TOOL_CHECKOUT)
    _make_capable(base / TOOL_CHECKOUT)   # a release tool runs only from a capable tree
    yield prod / "releases"
    for rid in ("r1", "r2"):
        unseal(prod / "releases" / rid)


@pytest.fixture(scope="module")
def source(tmp_path_factory) -> Path:
    """The source worktree of `release <tag> --source`.

    Tags: v1.0.0 (build_repo), v2.0.0 approved, v2.0.1 approved but pinning a
    Caddy archive that does not exist (its materialization fails at step 6),
    v2.1.0 on a side branch outside origin/master. origin/master is a local
    ref at v2.0.1 -- nothing is ever fetched. The candidate carries the real
    code its flow and its way back run (`_CANDIDATE_ROOTS`) and locks what it
    imports (PyYAML, pydantic, psutil), so its own venv lets its state_root resolve
    the state root and answer production, and runs its release-preview and
    release-rehearse. It carries the capability file (`capable=True`): every
    candidate is capable of store generations, while r1 and r2 stay
    pre-generation (the tool checkout is made capable: `store`). The worktree
    is left dirty: neither change may reach a release.
    """
    base = tmp_path_factory.mktemp("prepare-source")
    # The real code first, then the stub entry modules over it (the start must
    # stay a stub), then the owner declarations.
    repo = build_repo(base, extra=_tracked(*_CANDIDATE_ROOTS) | entry_files() | _CANDIDATE_DECLARATIONS,
                      dependencies=("pydantic", "pyyaml", "psutil"), capable=True)
    write(repo / "os_organism" / "core.py", "VALUE = 3\n")
    commit(repo, "approved", tag="v2.0.0")
    lock_path = repo / "tools" / "release" / "caddy.lock"
    lock = json.loads(lock_path.read_text(encoding="utf-8")) | {"zip_sha256": "0" * 64}
    write(lock_path, json.dumps(lock, indent=2) + "\n")
    commit(repo, "a Caddy pin no archive matches", tag="v2.0.1")
    git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    git(repo, "switch", "-q", "-c", "side")
    write(repo / "os_organism" / "core.py", "VALUE = 4\n")
    commit(repo, "not approved", tag="v2.1.0")
    git(repo, "switch", "-q", "master")
    write(repo / "os_organism" / "core.py", "VALUE = 'dirty'\n")
    write(repo / "untracked.txt", "never released\n")
    return repo


@pytest.fixture(scope="module")
def prepared(source, tmp_path_factory) -> Path:
    """The candidate v2.0.0, materialized once and copied into each case --
    from a clone at the tag, as prepare builds it (the source's HEAD carries
    v2.0.1's broken Caddy pin, and the materializer reads its own lock).
    Its venv is the one the materializer synced: nothing borrowed."""
    base = tmp_path_factory.mktemp("prepared")
    clone = base / "clone"
    git(base, "clone", "-q", "--local", "--no-hardlinks", str(source), str(clone))
    git(clone, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", "v2.0.0")
    result = materialize(clone, base / "temp", "-Tag", "v2.0.0", "-ProdRoot", str(base / "prod"))
    assert result.returncode == EXIT_OK, result.stdout + result.stderr
    release = base / "prod" / "releases" / "v2.0.0"
    unseal(release)
    yield release
    unseal(release)


@pytest.fixture(scope="module")
def built(store, quiet_state, tmp_path_factory) -> Path:
    """r1 and r2 capable of store generations, each generation built by the
    product: a scratch production on r0 (a copy of the pre-generation r1)
    runs the real flow r0 -> r1, then r1 -> r2, each with its release-build.
    What the flows leave -- both release trees, the state root with both
    generations under its productive marker, the freeze records -- is what
    `prod` copies into a `capable_releases` case, with the freeze records of
    either state: after the flows (current r2, r1 frozen) or after the real
    standalone switch-back that follows (current r1, r2 frozen). Receipts,
    journal and pointers stay behind: each case sets its own. No generation is placed by hand. Each tree's
    manifest names its id as tag, as the flow requires, and is no rehearsal."""
    base = tmp_path_factory.mktemp("built")
    world = Prod(base, store, quiet_state)
    releases = world.root / "releases"
    _copy_release(store / "r1", releases / "r0")
    _rewrite_manifest(releases / "r0", rehearsal=False)

    def capable(rid: str) -> None:
        if not (releases / rid).exists():
            _copy_release(store / rid, releases / rid)
        _make_capable(releases / rid)
        _rewrite_manifest(releases / rid, tag=rid, rehearsal=False)
        _reseal_inventory(releases / rid)

    capable("r1")
    shutil.rmtree(releases / "r2")   # placed after the first flow: its retirement keeps current and previous
    world.link("current", "r0")
    _install_forwarder(world, store)
    _conformant_governance(world, releases / "r1", base)
    mark_state_root(world.state)
    for outgoing, rid in (("r0", "r1"), ("r1", "r2")):
        if rid == "r2":
            capable(rid)
        commit_id = json.loads((releases / rid / "release.json").read_text(encoding="utf-8"))["commit"]
        result = _run_next_flow(world, releases / rid, commit_id, outgoing, base / f"flow-{rid}")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
    for rid in ("r1", "r2"):
        assert _generation_record(world, rid)["state"] == "COMPLETE"
    frozen = world.root / "release-ops" / "generation-frozen"
    shutil.copytree(frozen, base / "frozen" / "r2")
    back = world.run(SWITCH_BACK)   # the standalone return r2 -> r1: freezes r2, thaws r1
    assert back.returncode == EXIT_OK, back.stdout + back.stderr
    shutil.copytree(frozen, base / "frozen" / "r1")
    shutil.copytree(releases / "r2", base / TOOL_CHECKOUT)
    return base


@pytest.fixture(scope="module")
def quiet_state(store, tmp_path_factory) -> Path:
    """Four healthy DbSpec stores at their expected versions, migrated by the
    outgoing release's own persistence code (r1) and identity-stamped as
    productive stores are (the final rehearsal refuses an unstamped copy),
    copied into each case."""
    base = tmp_path_factory.mktemp("quiet-state")
    state = base / "state"
    write(base / "instance" / "runtime.local.json", json.dumps({"paths": {"data_dir": state.as_posix()}}))
    env = without_instance_roots(os.environ)
    env["OS_ORGANISM_INSTANCE_DIR"] = str(base / "instance")
    for name in _DB_NAMES:
        subprocess.run([sys.executable, "-I", "-B", "-c", _PERSISTENCE_CLI, str(store / "r1"), "migrate", "up", "--db", name],
                       cwd=base, env=env, capture_output=True, text=True, check=True, timeout=300,
                       creationflags=NO_WINDOW)
        stamp_identity(state / name / db_file_name(name), db_role=name, schema_owner=_DB_OWNERS[name])
    return state


def _reserved_service_ports() -> dict[str, int]:
    """Free ports for the five configured services and the derived Observer
    port (Caddy + 820): every port the fence probes read is one nothing on
    this host listens on.

    Caddy and the Observer are an explicit pair drawn at random below the
    dynamic range: consecutive ephemeral ports plus Windows' excluded port
    ranges made a "+820 of an ephemeral port" search fail outright. The other
    four are ephemeral ports taken while the pair is held.
    """
    rng = random.Random()
    for _ in range(200):
        caddy = rng.randrange(20000, 44000)
        held = []
        try:
            for port in (caddy, caddy + OBSERVER_OFFSET):
                probe = socket.socket()
                held.append(probe)
                probe.bind(("127.0.0.1", port))
            others = []
            for _name in _NOT_CADDY:
                probe = socket.socket()
                held.append(probe)
                probe.bind(("127.0.0.1", 0))
                others.append(probe.getsockname()[1])
        except OSError:
            continue
        finally:
            for probe in held:
                probe.close()
        return {**dict(zip(_NOT_CADDY, others, strict=True)),
                "caddy": caddy, "epoptis": caddy + OBSERVER_OFFSET}
    raise RuntimeError("no free Caddy port whose Observer port (+820) is free as well")


def _rewrite_manifest(release: Path, **fields: str) -> None:
    path = release / "release.json"
    doc = json.loads(path.read_text(encoding="utf-8")) | fields
    path.write_bytes((json.dumps(doc, indent=2) + "\n").encode("utf-8"))


def _copy_release(source: Path, release: Path) -> None:
    """A copy whose release.json is byte-unique (materialized_at is in no
    digest): the writer check matches roots by manifest content, so a process
    naming one case's ProdRoot must not count as a writer of a concurrent one."""
    shutil.copytree(source, release)
    _rewrite_manifest(release, materialized_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))


TOOL_CHECKOUT = "tool-checkout"


class Prod:
    """A scratch ProdRoot: releases r1/r2, an instance, the four stores at
    their expected versions, nothing activated yet."""

    def __init__(self, base: Path, store: Path, state: Path) -> None:
        self.tools = store.parent.parent / TOOL_CHECKOUT
        self.root = base / "prod"
        self.temp = base / "temp"
        self.state = base / "state"
        for rid in ("r1", "r2"):
            _copy_release(store / rid, self.root / "releases" / rid)
        shutil.copytree(state, self.state)
        self.ports = _reserved_service_ports()
        # F203-02: an instance names its Observer machine file, or no cut-over
        # can prove the Observer absent. A scratch machine-local root beside
        # the scratch ProdRoot; the stand-in probe never reads the file.
        self.machine_config_dir = base / "machine-local" / "machine-config"
        write(self.root / "instance" / "runtime.local.json", json.dumps({
            "paths": {"data_dir": self.state.as_posix(), "machine_config_dir": str(self.machine_config_dir)},
            "services": {name: {"port": self.ports[name]} for name in CONFIGURED},
        }))

    @property
    def machine_file(self) -> Path:
        """The Observer machine file the fence's probe must be given."""
        return self.machine_config_dir / "observer.local.json"

    @property
    def journal(self) -> Path:
        return self.root / "activation.json"

    @property
    def lock(self) -> Path:
        return self.state / "log" / LOCK_NAME

    @property
    def release_lock(self) -> Path:
        return self.root / "release.lock"

    def run(self, script: Path, *args: str) -> subprocess.CompletedProcess:
        if script in (ACTIVATE, SWITCH_BACK):
            script = self.tools / "tools" / "release" / script.name
        return run_script(script, self.temp, *args, "-ProdRoot", str(self.root))

    def observer(self, answer: str | None) -> None:
        """What the stand-in lane command's `probe` answers in this case's
        TEMP: running, not-running, cannot-tell or refused (None: the
        default, not-running)."""
        self.temp.mkdir(parents=True, exist_ok=True)
        (self.temp / OBSERVER_PROBE_CALLS).unlink(missing_ok=True)
        file = self.temp / OBSERVER_PROBE_ANSWER
        if answer is None:
            file.unlink(missing_ok=True)
        else:
            file.write_text(answer, encoding="utf-8")

    def probe_calls(self, temp: Path | None = None) -> list[str]:
        calls = (temp or self.temp) / OBSERVER_PROBE_CALLS
        return calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []

    @property
    def observer_port(self) -> int:
        return self.ports["caddy"] + OBSERVER_OFFSET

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


def _on_capable_releases(test=None, *, current: str = "r1"):
    """Run the test on releases r1 and r2 capable of store generations, each
    generation built by the product (`built`), instead of the pre-generation
    r1 and r2 of `store`. `current`: which state the product left the world
    in -- "r2" after the flows (r1 was left: its freeze record), "r1" after
    the switch-back that followed (r2's). The case sets its own pointers."""
    def apply(function):
        function.capable_releases = current
        return function
    return apply if test is None else apply(test)


@pytest.fixture
def prod(request, tmp_path, store, quiet_state) -> Prod:
    current = getattr(request.function, "capable_releases", None)
    if current:
        built = request.getfixturevalue("built")
        capable = Prod(tmp_path, built / "prod" / "releases", built / "state")
        # The freeze records the product left in that state (the generation
        # that was active and left); receipts, journal and pointers stay behind.
        shutil.copytree(built / "frozen" / current, capable.root / "release-ops" / "generation-frozen")
        return capable
    return Prod(tmp_path, store, quiet_state)


def _refused_untouched(prod: Prod, result: subprocess.CompletedProcess, before) -> None:
    assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
    assert prod.junctions() == before
    assert not prod.journal.exists()


def _blocked_untouched(prod: Prod, result: subprocess.CompletedProcess, pointers, journal: bytes | None) -> None:
    """A fence refusal: exit 2, the pointers and the journal byte for byte as
    they were, the tool's own release lock gone again."""
    assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
    assert prod.junctions() == pointers
    assert (prod.journal.read_bytes() if prod.journal.exists() else None) == journal
    assert not prod.release_lock.exists()


@contextmanager
def _bound_writer(prod: Prod):
    """A live process with an MCP adapter command line naming this ProdRoot
    -- a writer of it, and of no concurrent case's -- ended by its handle."""
    writer = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", "-m",
                               "file_service.adapters.mcp_adapter", str(prod.root / "current")],
                              creationflags=NO_WINDOW)
    try:
        yield writer
    finally:
        writer.kill()
        writer.wait(timeout=30)


def _held(path: Path):
    """An idle SQLite connection: the open handle an unmanaged adapter keeps."""
    connection = sqlite3.connect(path)
    connection.execute("SELECT 1").fetchone()
    return closing(connection)


def _flow_lock(prod: Prod, token: str = "f" * 32, pid: int | None = None) -> bytes:
    """release.lock as the release flow holds it for the activate it starts:
    this test process stands in for the flow (activate's parent)."""
    doc = {"pid": os.getpid() if pid is None else pid, "op": "release", "tag": "r2", "host": "here",
           "started_at": "2026-10-18T00:00:00.000Z", "token": token,
           "attempt_id": "20261018T000000Z-r2-0a1b2c3d"}
    write(prod.release_lock, json.dumps(doc) + "\n")
    return prod.release_lock.read_bytes()


_BROKEN_PROBES = "\nraise RuntimeError('this release cannot run its probes')\n"

# A release whose own manifest reader cannot answer: `release_identity` asked
# for an explicit root (the reader's call) raises; the default-root calls the
# rest of this code makes (`is_production_root`) are passed through.
_BROKEN_MANIFEST_READER = """

_release_identity_unbroken = release_identity


def release_identity(*args, **kwargs):
    if kwargs.get("root") is not None:
        raise RuntimeError("this release cannot read a manifest")
    return _release_identity_unbroken(*args, **kwargs)
"""


def _break_manifest_reader(release: Path) -> None:
    state_root = release / "os_organism" / "persistence" / "state_root.py"
    write(state_root, state_root.read_text(encoding="utf-8") + _BROKEN_MANIFEST_READER)


def _failed_attempt(prod: Prod, *, phase: str = "MIGRATED", terminal: str = "FAILED_AFTER_STOP",
                    bound: str | None = "r2", receipt: bool = True) -> Path:
    """On disk, the state a release attempt of r2 leaves when it failed after
    its cut-over: current -> r2, previous -> r1, the journal `activate r1 ->
    r2` done, and r2's receipt (as the flow writes it, the fields this proof
    reads) binding r2's probes as the flow read them before its stop. r2's
    own bootstrap probes cannot be imported. Returns the receipt path."""
    prod.link("current", "r2")
    prod.link("previous", "r1")
    prod.write_journal(op="activate", target="r2", old_current="r1", step="done")
    r2 = prod.root / "releases" / "r2"
    probes = r2 / "os_organism" / "EC" / "bootstrap" / "probes.py"
    write(probes, probes.read_text(encoding="utf-8") + _BROKEN_PROBES)
    manifest = json.loads((r2 / "release.json").read_text(encoding="utf-8"))
    attempt = f"20261118T000000Z-{manifest['tag']}-0a1b2c3d"
    binding = {"release_id": bound, "read_at": "2026-11-18T00:00:00.000Z",
               "services": dict(sorted(prod.ports.items())), "lifecycle_lock": str(prod.lock),
               "stores": {name: {"db": str(_store_root(prod, "r2") / name / f"{name}.db"),
                                 "sidecars": [str(_store_root(prod, "r2") / name / f"{name}.db{s}")
                                              for s in ("-wal", "-shm", "-journal")]}
                          for name in _DB_NAMES},
               "sidecar_rule": "as the fence", "port_observation": "probe"}
    doc = {"attempt_id": attempt, "tag": manifest["tag"], "commit": manifest["commit"], "prod_root": str(prod.root),
           "candidate": str(r2), "outgoing": str(prod.root / "releases" / "r1"), "phase": phase,
           "terminal": terminal, "receipt_version": 1, "outgoing_release_id": "r1",
           "observations": [{"what": "candidate probes before the stop", "value": binding, "source": "fence probes",
                             "at": "2026-11-18T00:00:00.000Z"}] if bound else []}
    path = prod.root / "release-ops" / f"{attempt}.json"
    if receipt:
        write(path, json.dumps(doc))
    return path


def _store_root(prod: Prod, rid: str) -> Path:
    """Where release `rid` keeps its stores: its own generation when its tree
    is capable, else the base layout."""
    capable = (prod.root / "releases" / rid / _CAPABILITY).is_file()
    return prod.state / "generations" / rid if capable else prod.state


def _attempt_receipt(prod: Prod, rid: str, phase: str, terminal: str | None, stamp: str = "20261118T000000Z") -> Path:
    """A release flow receipt of an attempt of `rid` (the fields the guard
    reads: candidate, tag and commit of rid's manifest, phase, terminal)."""
    manifest = json.loads((prod.root / "releases" / rid / "release.json").read_text(encoding="utf-8"))
    attempt = f"{stamp}-{manifest['tag']}-0a1b2c3d"
    doc = {"attempt_id": attempt, "tag": manifest["tag"], "commit": manifest["commit"], "prod_root": str(prod.root),
           "candidate": str(prod.root / "releases" / rid), "phase": phase, "terminal": terminal,
           "receipt_version": 1, "outgoing_release_id": "r1", "observations": []}
    path = prod.root / "release-ops" / f"{attempt}.json"
    write(path, json.dumps(doc))
    return path


def _unreadable_receipt(prod: Prod) -> Path:
    path = prod.root / "release-ops" / "20261117T000000Z-v0.9.9-00000000.json"
    write(path, "{ cut off")
    return path


def _switch_back_from(prod: Prod, rid: str = "r2", seam: str = "") -> subprocess.CompletedProcess:
    """switch-back as the printed way back runs it: the failed release's own
    copy of the tool. `seam`: function definitions made before it runs."""
    script = prod.root / "releases" / rid / "tools" / "release" / "switch-back.ps1"
    if not seam:
        return prod.run(script)
    prod.temp.mkdir(exist_ok=True)
    command = f"{seam}; & '{script}' -ProdRoot '{prod.root}'; exit $LASTEXITCODE"
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
                          capture_output=True,
                          text=True, timeout=600, creationflags=NO_WINDOW, env=child_env(prod.temp))


def _release_identity_files() -> dict[str, bytes]:
    """The code `python -m os_organism.persistence release-identity` runs, for a
    fixture release: this worktree's tracked `persistence` and `config`
    packages, tests left out."""
    return _tracked("os_organism/persistence", "os_organism/config")


def _tracked(*roots: str) -> dict[str, bytes]:
    """This worktree's tracked files under `roots`, tests left out."""
    tracked = git(REPO_ROOT, "ls-files", "--", *roots).splitlines()
    return {path: (REPO_ROOT / path).read_bytes() for path in tracked if "/tests/" not in path}


# What the commands the flow runs on the candidate before SWITCH
# (release-preview, release-rehearse, release-build) import and read:
# persistence and config, MK governance and EC registry (their tooling,
# reference artifacts, classification and authz manifests), the profile
# contracts EC registry imports, and the migration trees of all four stores --
# plus the bootstrap probes and lifecycle guard switch-back's fence runs on it
# after a failed attempt. Its imports outside the standard library are PyYAML, pydantic and
# psutil, which the candidate locks.
_REFERENCE_ROOTS = ("os_organism/MK/governance", "os_organism/EC/registry")
# The real migration trees carry no owner declarations yet; the candidate
# declares Access 006 (nullable Move columns added to pending_writes, no
# backfill) so a production still at v5 has a declared pending migration to
# rehearse and build into its generation.
_ACCESS_006 = '''
from os_organism.persistence.store_compare import DeclaredChange

DECLARATIONS = {6: DeclaredChange(frozenset({"pending_writes"}), lambda before, after: [],
                                  "006_pending_move: nullable Move columns, no backfill")}
'''
# Assessment 007 (two new tables and one named index, no data): declared beside
# Access, so both candidate migration trees carry declarations.
_ASSESSMENT_007 = '''
from os_organism.persistence.store_compare import DeclaredChange

DECLARATIONS = {7: DeclaredChange(frozenset({"benchmark_rulings", "benchmark_handoffs",
                                             "benchmark_handoffs_by_profile"}),
                                  lambda before, after: [], "007_benchmark_rulings: new tables, no data")}
'''
_CANDIDATE_DECLARATIONS = {"os_organism/EC/file_service/migrations/rehearsal_declarations.py": _ACCESS_006,
                           "os_organism/E3/assessment/migrations/rehearsal_declarations.py": _ASSESSMENT_007}
_CANDIDATE_ROOTS = ("os_organism/persistence", "os_organism/config", *_REFERENCE_ROOTS, "os_organism/EC/profiles",
                    "os_organism/EC/file_service/migrations", "os_organism/E3/assessment/migrations",
                    "os_organism/MK/policies/resilience_policy.yaml",
                    # The bootstrap's port/lock probes and the lifecycle guard
                    # (psutil): switch-back's fence runs them on the release
                    # that is current, which after a failed attempt is this one.
                    "os_organism/EC/bootstrap", "os_organism/EC/mainhost_lifecycle")


def _identity_line(prod: Prod, code_root: Path, cwd: Path) -> str:
    """`release-identity` in a real interpreter process, the code imported from
    `code_root` with the release wrapper's environment, pointed at the scratch
    instance. The interpreter is this suite's: the fixture's uv project is
    dependency-free and offline, and `config` needs PyYAML and pydantic --
    what runs is the release's code, never this worktree's."""
    env = {key: value for key, value in without_instance_roots(os.environ).items()
           if not key.startswith("OS_ORGANISM_") and key not in ("PYTHONPATH", "VIRTUAL_ENV", "PYTHONHOME")}
    env |= {"PYTHONPATH": str(code_root), "OS_ORGANISM_ROOT": str(code_root / "os_organism"),
            "OS_ORGANISM_INSTANCE_DIR": str(prod.root / "instance"), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, "-m", "os_organism.persistence", "release-identity"],
                            cwd=cwd, env=env, capture_output=True, text=True, timeout=120,
                            creationflags=NO_WINDOW)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 1 and lines[0].startswith("release | OK |"), result.stdout + result.stderr
    return lines[0]


# Appended to a case's copy of an older probe (no `unobserved` signal): its
# netstat cannot run, which that probe reads as "no listener" -- the witness
# read of the fence snippet must still see the listener.
_OLD_NETSTAT_FAULT = """
_real_run = subprocess.run


def _netstat_missing(argv, *args, **kwargs):
    if list(argv)[:1] == ["netstat"]:
        raise FileNotFoundError(2, "netstat")
    return _real_run(argv, *args, **kwargs)


subprocess.run = _netstat_missing
"""

# The same seat: the witness read itself cannot read the TCP table.
_OLD_WITNESS_FAULT = """
import psutil


def _denied(*args, **kwargs):
    raise psutil.AccessDenied()


psutil.net_connections = _denied
"""


def _store_hashes(prod: Prod) -> dict[str, str]:
    return {path.relative_to(prod.state).as_posix(): sha(path) for path in sorted(prod.state.glob("*/*.db"))}


# Stands in for the stage the release entry hands over to. It
# reports how it was called and exits as told; it prints nothing. It
# observes the forwarder's own variables: the instance directory under both
# layouts' names (os.cmd sets both) and the argument scratch variable
# OS_FORWARD_ARGS, which os.cmd clears before the launch.
_STAGE_STUB = """\
param([string]$Tag, [string]$Source, [string]$ProdRoot)
$report = [ordered]@{
    entry = 'release-prepare'; tag = $Tag; source = $Source; prod_root = $ProdRoot
    rest = @($args); here = $PSScriptRoot
    instance_dir = $env:OS_ORGANISM_INSTANCE_DIR; legacy_instance_dir = $env:GEPETTO_INSTANCE_DIR
    forward_args = $env:OS_FORWARD_ARGS
}
[System.IO.File]::WriteAllText($env:OS_ORGANISM_FIXTURE_REPORT, ($report | ConvertTo-Json -Compress))
exit [int]$env:OS_ORGANISM_FIXTURE_EXIT
"""


def _install_stage_stub(prod: Prod, rid: str = "r1") -> Path:
    stub = prod.root / "releases" / rid / "tools" / "release" / "release-prepare.ps1"
    write(stub, _STAGE_STUB)
    return stub


def _source_worktree(path: Path, *, git_dir: bool = True, materializer: bool = True) -> Path:
    """What the entry accepts as a source: a `.git` and the materializer."""
    path.mkdir(parents=True)
    if git_dir:
        (path / ".git").mkdir()
    if materializer:
        write(path / "tools" / "release" / "materialize.ps1", "# stand-in\n")
    return path


def _forward(prod: Prod, line: str, cwd: Path, *, timeout: int = 120, answers: str = "",
             forwarder: str = "os.cmd", **env: str) -> subprocess.CompletedProcess:
    """`<ProdRoot>\\<forwarder> <line>` exactly as typed (see the dispatch cases);
    `answers` is the operator's typed input, end of input after it."""
    # The forwarder's own variables are not inherited: what the child sees of
    # them is what the forwarder set (or failed to clear).
    child = {key: value for key, value in without_instance_roots(os.environ).items()
             if key not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPATH", "OS_FORWARD_ARGS")}
    return subprocess.run(f'cmd.exe /d /s /c ""{prod.root / forwarder}" {line}"',
                          cwd=cwd, env=child | env, input=answers, capture_output=True, text=True,
                          creationflags=NO_WINDOW, timeout=timeout)


_DB_NAMES = ("registry", "governance", "access", "assessment")
_DB_OWNERS = {"registry": "EC", "governance": "MK", "access": "EC", "assessment": "E3"}  # db_registry's DbSpecs
# `python -m <persistence> ...` with the code root first on sys.path under -I,
# exactly as release-flow.ps1 runs the outgoing release's CLI.
_PERSISTENCE_CLI = (
    "import runpy, sys; sys.path.insert(0, sys.argv[1]); sys.argv = ['persistence'] + sys.argv[2:]; "
    "runpy.run_module('os_organism.persistence', run_name='__main__', alter_sys=True)"
)


def _outgoing_files() -> dict[str, bytes]:
    """The real code an outgoing release runs against productive data in leg 2:
    persistence (snapshot CLI, holder check, DbSpecs), config, the bootstrap's
    port/lock probes and the lifecycle guard, the four migration trees and the
    resilience policy -- and the reference artifacts the candidate's preview
    and rehearsal read from the outgoing tree (MK governance, EC registry),
    with the profile contracts EC registry imports (the outgoing preflight
    of an executed way back reaches them).
    The fixture wrappers and stub entry modules still win."""
    return _tracked("os_organism/persistence", "os_organism/config", "os_organism/EC/bootstrap", "os_organism/EC/mainhost_lifecycle",
                    *_REFERENCE_ROOTS, "os_organism/EC/profiles",
                    "os_organism/EC/file_service/migrations", "os_organism/E3/assessment/migrations",
                    "os_organism/MK/policies/resilience_policy.yaml")


def _candidate(prod: Prod, store: Path, prepared: Path) -> Path:
    """Bridged production (the four stores are `Prod`'s) with the prepared
    candidate copied in beside r1, inactive."""
    _bridged(prod, store)
    candidate = prod.root / "releases" / "v2.0.0"
    _copy_release(prepared, candidate)
    return candidate


def _run_flow(prod: Prod, candidate: Path, commit_id: str, temp: Path, answers: str, stop_exit: int = 0,
              env: dict[str, str] | None = None, **overrides: str) -> subprocess.CompletedProcess:
    """The candidate's flow by its absolute path, as prepare starts it -- from
    this worktree as cwd on purpose: `python -m` puts the cwd first on
    sys.path, and the stop must still run the outgoing release's code."""
    args = {"-Tag": "v2.0.0", "-Commit": commit_id, "-ProdRoot": str(prod.root),
            "-Candidate": str(candidate), "-Outgoing": str(prod.root / "releases" / "r1")} | overrides
    temp.mkdir(exist_ok=True)
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
         str(candidate / "tools" / "release" / "release-flow.ps1"), *[item for pair in args.items() for item in pair]],
        cwd=REPO_ROOT, input=answers, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW,
        env=child_env(temp, OS_ORGANISM_FIXTURE_REPORT=str(temp / "stop.json"), OS_ORGANISM_FIXTURE_EXIT=str(stop_exit),
                      **(env or {})))


# r1's lifecycle stub for one case: `stop` succeeds but leaves a detached
# process with an adapter command line behind (no inherited handles, so the
# flow's own output pipes close normally). It records that pid.
_LATE_WRITER_STOP = """\
import json
import os
import subprocess
import sys
from pathlib import Path

late = None
if sys.argv[1:2] == ["stop"]:
    base = getattr(sys, "_base_executable", sys.executable)
    late = subprocess.Popen(
        [base, "-c", "import time; time.sleep(120)", "-m", "late.adapters.mcp_adapter", os.environ["OS_ORGANISM_LATE_MARKER"]],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
        creationflags=0x00000008,  # DETACHED_PROCESS
    ).pid
Path(os.environ["OS_ORGANISM_FIXTURE_REPORT"]).write_text(json.dumps({"argv": sys.argv[1:], "late_pid": late}))
"""


# r1's lifecycle stub for the leg-4 cases: it records the stop apart, so
# OS_ORGANISM_FIXTURE_EXIT / _STDOUT model only the candidate's `start --release`
# (the candidate's own stub, which cut-over integrity forbids changing).
_OUTGOING_STOP = """\
import json
import os
import sys
from pathlib import Path

Path(os.environ["OS_ORGANISM_STOP_REPORT"]).write_text(json.dumps({"argv": sys.argv[1:]}), encoding="utf-8")
"""

_RECOVER = " ".join(("python -m", ".".join(("os_organism", "persistence")), "recover --db registry"))
# A refused restore as the start reports it: the persistence report's tail
# joined into the campaign's PREFLIGHT_FAILED detail.
_REFUSED_START = ("  FAILED  database preflight failed (exit 1); nothing was spawned | registry | REFUSED | "
                  "action=restore_snapshot | a release start never restores unattended |   reason: restore "
                  f"precedence: newest valid snapshot |   recovery: {_RECOVER}\n")


def _run_leg4(prod: Prod, store: Path, prepared: Path, commit_id: str, temp: Path, *,
              start_exit: int = 0, stdout: str = "", answers: str = "v2.0.0\n", build: bool = True,
              stores=None) -> tuple[subprocess.CompletedProcess, Path]:
    """Legs 1-4, confirmed (`answers`: the typed lines, the confirmation
    first); the candidate's start exits `start_exit` and prints `stdout`.
    With `build`, a production its store generation can be built on
    (`_build_case`: a conformant governance, then `stores(prod)`, then the
    productive marker); without, the quiet production as it is."""
    temp.mkdir(parents=True, exist_ok=True)
    if build:
        candidate = _build_case(prod, store, prepared, temp, stores=stores)
    else:
        candidate = _capable_candidate(prod, store, prepared)
    result = _run_flow(prod, candidate, commit_id, temp, answers, stop_exit=start_exit,
                       env={"OS_ORGANISM_STOP_REPORT": str(temp / "stop-r1.json"), "OS_ORGANISM_FIXTURE_STDOUT": stdout})
    return result, candidate


# A difference between the outgoing release and the candidate is made on the
# outgoing side only: the candidate is the sealed release prepare built and
# its cut-over re-verifies every byte; r1's copy is this case's own.
def _edit_outgoing_governance(prod: Prod, edit) -> None:
    _edit_json(prod.root / "releases" / "r1", _GOV_BASELINE, edit)


def _place_store(prod: Prod, role: str, built: Path) -> None:
    """A store built unmarked elsewhere replaces the case's `role` store (no
    migration ever provisions a marked store)."""
    target = prod.state / role / db_file_name(role)
    assert target.is_file() and not list(built.parent.glob("*-wal"))
    shutil.copyfile(built, target)


def _conflict_on_external_2(prod: Prod) -> None:
    """The live Governance store holds external_2 as the outgoing release's
    reference has it ("ChatGPT Old"); the candidate's reference names it
    "ChatGPT": a CONFLICT whose stored row MK proves valid."""
    with closing(sqlite3.connect(prod.state / "governance" / db_file_name("governance"))) as conn:
        conn.execute("UPDATE clients SET display_name = 'ChatGPT Old', description = NULL, visible_in_ui = 1 "
                     "WHERE client_id = 'external_2'")
        conn.commit()
    _edit_outgoing_governance(prod, lambda d: _client(d, "external_2").update(display_name="ChatGPT Old"))


def _access_behind(prod: Prod, tmp_path: Path) -> int:
    """Production one Access migration behind the candidate: the store at
    v<n-1>, and the outgoing r1 copy's code without migration <n> (an
    outgoing release snapshots only a store at its own version). Returns n."""
    relative = "os_organism/EC/file_service/migrations"
    migrations = REPO_ROOT / relative
    newest = max(int(path.name[:3]) for path in migrations.glob("[0-9][0-9][0-9]_*.sql"))
    build = tmp_path / "access-build" / db_file_name("access")
    build.parent.mkdir()
    MigrationRunner(build, migrations).migrate_up(target=newest - 1)
    stamp_identity(build, db_role="access", schema_owner="EC")
    _place_store(prod, "access", build)
    for path in (prod.root / "releases" / "r1" / relative).glob(f"{newest:03d}_*.sql"):
        path.unlink()
    return newest


def _productive(prod: Prod) -> None:
    """Production as the release admission requires it: the outgoing r1
    copy is a production release (`rehearsal` is a manifest field outside
    tree_digest), so it is the active production until the cut-over and the
    candidate after it; r2 beside it is one too (`_production_releases`);
    the scratch state root carries the productive marker, placed last, after
    every store was built and copied in."""
    _production_releases(prod)
    mark_state_root(prod.state)


def _live(prod: Prod, role: str, sql: str, generation: str | None = None) -> list[tuple]:
    """Rows of a live store (the base layout, or `generation`'s), read from a
    byte copy (a read open of the store itself could fold its WAL)."""
    root = prod.state if generation is None else prod.state / "generations" / generation
    copy = prod.temp / f"read-{role}-{generation or 'base'}"
    copy.mkdir(parents=True, exist_ok=True)
    for path in (root / role).glob(f"{db_file_name(role)}*"):
        shutil.copyfile(path, copy / path.name)
    with closing(sqlite3.connect(copy / db_file_name(role))) as conn:
        return conn.execute(sql).fetchall()


def _way_back(out: str) -> list[tuple[str, str]]:
    """The numbered steps of the last way-back block the end block printed,
    each as (kind, command): stop, switch-back, status, preflight, start (any
    other line: its command)."""
    lines = out.splitlines()
    first = max(i for i, line in enumerate(lines) if line.startswith("    way back   "))
    steps = []
    for line in lines[first + 1:]:
        found = re.match(r"^    (\d+)\s+(.+?)   \((.+)\)$", line)
        if not found:
            break
        command = found.group(2)
        kind = ("switch-back" if "switch-back.ps1" in command
                else "preflight" if "preflight --dry-run" in command else "status" if command.endswith(" status")
                else "start" if command.endswith("start --release") else "stop" if command.endswith(" stop") else command)
        steps.append((kind, command))
    return steps


def _reseal_inventory(release: Path) -> None:
    """A case's own copy of r1 after the case edited files in it: its
    inventory and tree_digest recomputed, so switch-back (which re-verifies
    its target in full) verifies it as a release again."""
    listing = release / "release.files.sha256"
    listing.write_bytes(expected_tree_listing(release).encode("utf-8"))
    _rewrite_manifest(release, tree_digest="sha256:" + sha(listing))


def _run_way_back(prod: Prod, out: str, temp: Path, steps: list[tuple[str, str]] | None = None,
                  ) -> list[tuple[str, str, subprocess.CompletedProcess]]:
    """Run the way back the end block printed, line by line in its printed
    order and exactly as printed, in the production operator shell the
    lines name (pwsh, `$GP` from the header line, the shell's environment,
    a neutral cwd). The only additions are the fixture stubs' report paths.
    Stops at the first line that does not exit 0."""
    header = next(line for line in reversed(out.splitlines()) if line.startswith("    way back   "))
    gp = re.search(r'\$GP = "([^"]+)"', header).group(1)
    temp.mkdir(exist_ok=True)
    env = child_env(temp, OS_ORGANISM_INSTANCE_DIR=str(prod.root / "instance"), PYTHONPATH=str(prod.root / "current"),
                    OS_ORGANISM_ROOT=str(prod.root / "current" / "os_organism"), PYTHONDONTWRITEBYTECODE="1",
                    OS_ORGANISM_FIXTURE_REPORT=str(temp / "way-back-stub.json"), OS_ORGANISM_FIXTURE_EXIT="0",
                    OS_ORGANISM_STOP_REPORT=str(temp / "way-back-outgoing.json"))
    ran = []
    for kind, command in (steps if steps is not None else _way_back(out)):
        script = f"$GP = '{gp}'; Set-Location $env:TEMP; {command}; exit $LASTEXITCODE"
        result = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                                text=True, env=env, timeout=600, creationflags=NO_WINDOW)
        ran.append((kind, command, result))
        assert result.returncode == 0, (kind, command, result.stdout + result.stderr)
    return ran


def _outgoing_identity(prod: Prod, temp: Path) -> str:
    """The active release's own `release-identity` line, asked the way the
    operator shell asks it."""
    gp = prod.root / "current" / ".venv" / "Scripts" / "python.exe"
    [(_, _, result)] = _run_way_back(prod, f'    way back   x ($GP = "{gp}")\n', temp,
                                     steps=[("identity", "& $GP -m os_organism.persistence release-identity")])
    return result.stdout.strip().splitlines()[-1]


def _assert_outgoing_started(prod: Prod, temp: Path) -> None:
    """After an executed way back: `current` names r1 (previous the failed
    candidate), r1's lifecycle entry was called as `start --release`, r1
    answers its own identity with production=True, and no release.lock
    remains."""
    assert prod.junctions() == ("r1", "v2.0.0")
    started = json.loads((temp / "way-back" / "way-back-outgoing.json").read_text(encoding="utf-8"))
    assert started["argv"] == ["start", "--release"]
    r1 = prod.root / "releases" / "r1"
    manifest = json.loads((r1 / "release.json").read_text(encoding="utf-8"))
    identity = _outgoing_identity(prod, temp / "identity")
    assert identity.startswith(f"release | OK | tag={manifest['tag']} | commit={manifest['commit']} |"), identity
    assert identity.endswith(" | production=True"), identity
    assert not prod.release_lock.exists()


def _assert_way_back_notes(out: str) -> None:
    assert ("    note       after the way back, previous names the failed release releases\\v2.0.0: it is not a "
            "safe fallback; the next attempt takes a new tag") in out
    assert "restore point" not in out.split("    way back   ", 1)[1], "the way back restores nothing"


def _flow_answering(prod: Prod, candidate: Path, commit_id: str, temp: Path,
                    steps: list[tuple[str, object, str]], start_exit: str = "0") -> subprocess.CompletedProcess:
    """The candidate's flow as `_run_leg4` runs it, answered step by step:
    for each (prompt, action, answer) it waits until stdout shows `prompt`,
    runs `action` (None: nothing), then types `answer` (None: nothing, the
    flow goes on by itself). Real processes; the action is what the
    operator's world does while the flow waits or works. The candidate's
    start stub exits `start_exit`."""
    args = ["-Tag", "v2.0.0", "-Commit", commit_id, "-ProdRoot", str(prod.root), "-Candidate", str(candidate),
            "-Outgoing", str(prod.root / "releases" / "r1")]
    temp.mkdir(exist_ok=True)
    command = [PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(candidate / "tools" / "release" / "release-flow.ps1"), *args]
    process = subprocess.Popen(
        command, cwd=REPO_ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=NO_WINDOW,
        env=child_env(temp, OS_ORGANISM_FIXTURE_REPORT=str(temp / "stop.json"), OS_ORGANISM_FIXTURE_EXIT=start_exit,
                      OS_ORGANISM_STOP_REPORT=str(temp / "stop-r1.json")))
    out, err = bytearray(), bytearray()

    def pump(stream, sink: bytearray) -> None:
        while chunk := stream.read1(65536):
            sink.extend(chunk)

    readers = [threading.Thread(target=pump, args=(process.stdout, out)),
               threading.Thread(target=pump, args=(process.stderr, err))]
    for reader in readers:
        reader.start()
    try:
        deadline = time.monotonic() + 600
        for prompt, action, answer in steps:
            while prompt.encode() not in out and process.poll() is None:
                assert time.monotonic() < deadline, f"no prompt {prompt!r}: {out.decode(errors='replace')}"
                time.sleep(0.05)
            if process.poll() is not None:
                break
            if action is not None:
                action()
            if answer is not None:
                process.stdin.write((answer + "\n").encode())
                process.stdin.flush()
        process.stdin.close()
        process.wait(timeout=600)
    finally:
        if process.poll() is None:
            process.kill()
        for reader in readers:
            reader.join(timeout=60)
    text = (bytes(out).decode(errors="replace").replace("\r\n", "\n"),
            bytes(err).decode(errors="replace").replace("\r\n", "\n"))
    return subprocess.CompletedProcess(command, process.returncode, *text)


def _receipt(prod: Prod) -> dict:
    receipts = list((prod.root / "release-ops").glob("*.json"))
    assert len(receipts) == 1, receipts
    doc = json.loads(receipts[0].read_text(encoding="utf-8"))
    assert receipts[0].name == f"{doc['attempt_id']}.json"
    return doc


def _ps_table(*processes: dict) -> str:
    """A process table as PowerShell records (the Win32_Process fields the
    flow reads); a missing CommandLine is $null, as CIM reports it."""
    def value(item) -> str:
        if item is None:
            return "$null"
        if isinstance(item, int):
            return str(item)
        return "'" + str(item).replace("'", "''") + "'"
    records = []
    for index, process in enumerate(processes):
        fields = {"ParentProcessId": 4, "ExecutablePath": None, "CommandLine": None} | process
        body = "; ".join(f"{key} = {value(item)}" for key, item in fields.items())
        records.append(f"[pscustomobject]@{{ {body}; CreationDate = [datetime]'2026-10-18T10:00:{index:02d}' }}")
    return f"@({', '.join(records)})"


_IDLE_TABLE = _ps_table({"ProcessId": 4100, "Name": "notepad.exe", "CommandLine": "notepad.exe"})


def _run_seamed_flow(prod: Prod, candidate: Path, commit_id: str, temp: Path, answers: str,
                     table: str, seams: str = "") -> subprocess.CompletedProcess:
    """Seam: the flow dot-sourced (it then only defines its functions), the
    process table replaced by `table` and every listed process declared
    alive, `seams` (further function definitions) applied, then the real
    flow run end to end."""
    flow = candidate / "tools" / "release" / "release-flow.ps1"
    command = (f". '{flow}' -Tag v2.0.0 -Commit {commit_id} -ProdRoot '{prod.root}' -Candidate '{candidate}' "
               f"-Outgoing '{prod.root / 'releases' / 'r1'}'; function Get-CimInstance {{ {table} }}; "
               f"function Test-ProcessGone {{ $false }}; {seams} Invoke-ReleaseFlow")
    temp.mkdir(exist_ok=True)
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", command], cwd=REPO_ROOT,
                          input=answers, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW,
                          env=child_env(temp, OS_ORGANISM_FIXTURE_REPORT=str(temp / "stop.json"), OS_ORGANISM_FIXTURE_EXIT="0"))


def _end_own_process(pid: int, marker: str) -> None:
    """End a process this test caused, by pid, only after its command line
    proves it is ours (never by image name)."""
    script = (f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; "
              f"if ($p -and ([string]$p.CommandLine).Contains('{marker}')) {{ Stop-Process -Id {pid} -Force }}")
    subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                   timeout=60, creationflags=NO_WINDOW)


def _snapshots(prod: Prod) -> list[Path]:
    """The stop-state snapshots the attempts took: the receipts' snapshot
    entries that exist. They stay in the manual pool where the producer
    wrote them; the frozen generation holds them."""
    ops = prod.root / "release-ops"
    paths: set[Path] = set()
    for receipt in (ops.glob("*.json") if ops.is_dir() else ()):
        doc = json.loads(receipt.read_text(encoding="utf-8"))
        paths |= {Path(item["path"]) for item in doc.get("snapshots") or [] if Path(item["path"]).is_file()}
    return sorted(paths)


def _assert_unchanged_start_named(out: str, candidate: Path) -> None:
    """An end before the cut-over on the unchanged release: the full start
    (Write-StartHint), never a bare `start`, and what a rerun needs."""
    assert "next (services are NOT started by this tool)" in out and "    restart    " not in out
    assert f"    rerun      a rerun of v2.0.0 needs the candidate tree {candidate} removed first" in out


def _deny_read(path: Path, *, remove: bool = False) -> None:
    """Add (or remove) a Deny ReadData ACE for this account: the file still
    exists and lists, but no handle with read access can be opened on it."""
    method = "RemoveAccessRule" if remove else "AddAccessRule"
    script = (f"$f = [IO.FileInfo]::new('{path}'); $a = [IO.FileSystemAclExtensions]::GetAccessControl($f); "
              "$r = [Security.AccessControl.FileSystemAccessRule]::new("
              "[Security.Principal.WindowsIdentity]::GetCurrent().User, 'ReadData', 'Deny'); "
              f"[void]$a.{method}($r); [IO.FileSystemAclExtensions]::SetAccessControl($f, $a)")
    subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], check=True,
                   capture_output=True, text=True, creationflags=NO_WINDOW)


# materialize.ps1 step 8's seal: one inheritable Deny ACE for this account.
_SEAL = ("$d = [IO.DirectoryInfo]::new('{path}'); $a = [IO.FileSystemAclExtensions]::GetAccessControl($d); "
         "$r = [Security.AccessControl.FileSystemAccessRule]::new("
         "[Security.Principal.WindowsIdentity]::GetCurrent().User, "
         "'WriteData, AppendData, WriteExtendedAttributes, WriteAttributes, Delete, DeleteSubdirectoriesAndFiles', "
         "'ContainerInherit, ObjectInherit', 'None', 'Deny'); "
         "$a.AddAccessRule($r); [IO.FileSystemAclExtensions]::SetAccessControl($d, $a)")


def _bridged(prod: Prod, store: Path) -> str:
    """The state after the one-time bridge: `current` -> r1 (which ships the
    entry and the prepare stage), the forwarder installed and pinned."""
    prod.link("current", "r1")
    return _install_forwarder(prod, store)


def _production_releases(prod: Prod) -> None:
    """The case's r1 and r2 as production releases: their manifests say
    rehearsal: false (release.json is in no digest). A production release is
    never materialized or activated beside a rehearsal (BL-203), so every
    case that reaches prepare's materialize or a production cut-over has
    them so."""
    for rid in ("r1", "r2"):
        if (prod.root / "releases" / rid).is_dir():
            _rewrite_manifest(prod.root / "releases" / rid, rehearsal=False)


def _install_forwarder(prod: Prod, store: Path) -> str:
    """The forwarder os.cmd copied from beside `store` into `prod`'s root and
    pinned in its instance (BL-205: every installed forwarder has its own
    pin; the retired gepetto.cmd is not installed); returns its digest."""
    shutil.copyfile(store.parent / "os.cmd", prod.root / "os.cmd")
    write(prod.root / "instance" / "os.cmd.sha256", f"{sha(prod.root / 'os.cmd')}  os.cmd\n")
    return sha(prod.root / "os.cmd")



def _release(prod: Prod, tag: str, source: Path, tmp_path: Path, answers: str = "",
             ) -> tuple[subprocess.CompletedProcess, Path]:
    """`release <tag> --source <source>` through the forwarder, offline, with
    a TEMP of its own so the prepare work dirs can be counted. r1 and r2
    are production releases (`_production_releases`)."""
    _production_releases(prod)
    temp = tmp_path / "release-temp"
    temp.mkdir(exist_ok=True)
    result = _forward(prod, f'release {tag} --source "{source}"', tmp_path, timeout=600, answers=answers,
                      UV_OFFLINE="1", TEMP=str(temp), TMP=str(temp),
                      OS_ORGANISM_FIXTURE_REPORT=str(temp / "stop.json"), OS_ORGANISM_FIXTURE_EXIT="0")
    return result, temp


def _assert_guarded_start_hint(out: str, entry: Path) -> None:
    """The hint after a cut-over names `start --release` through the entry,
    and no line advises a bare `start`: only `start --release` refuses a
    planned restore instead of running it unattended."""
    lines = out.splitlines()
    first = lines.index("next (services are NOT started by this tool), from a directory outside every worktree:")
    hint = lines[first:first + 3]
    assert hint[1] == f'  "{entry}" start --release'
    assert hint[2].startswith("  way back: switch-back.ps1 of the newest release on disk with -ProdRoot ")
    assert "tools\\release\\README.md, activate, switch-back, resume" in hint[2]
    bare = [line for line in lines if line.rstrip().endswith(f'"{entry}" start')]
    assert bare == [], bare


_WORLD_PROBE = ("import json, platform, sys, yaml; print(json.dumps("
                "{'prefix': sys.prefix, 'version': platform.python_version(), 'yaml': yaml.__file__}))")


def _assert_runs_its_assessment_world(prod: Prod, store: Path, rid: str) -> None:
    """The Assessment venv reached through `current` is the active release's
    own: its prefix, interpreter, locked package and lock bytes, not only the
    pointer. `store` sits beside the scratch repository that tagged it."""
    release = (prod.root / "releases" / rid).resolve()
    assert (prod.root / "current").resolve() == release
    python = prod.root / "current" / ASSESSMENT / ".venv" / "Scripts" / "python.exe"
    ran = subprocess.run([str(python), "-I", "-B", "-c", _WORLD_PROBE],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    assert ran.returncode == 0, ran.stderr
    seen = json.loads(ran.stdout)
    prefix = Path(seen["prefix"]).resolve()
    assert prefix == release / ASSESSMENT / ".venv"
    assert seen["version"] == (release / ASSESSMENT / ".python-version").read_text(encoding="utf-8").strip()
    assert Path(seen["yaml"]).resolve().is_relative_to(prefix)
    # The cut-over re-checks only the root interpreter; one shared, tree-listed
    # home is what lets that check stand for the Assessment venv too.
    managed = Path(subprocess.run([UV, "python", "dir"], capture_output=True, text=True, check=True,
                                  creationflags=NO_WINDOW).stdout.strip())
    homes = [venv_home(release / ASSESSMENT / ".venv"), venv_home(release / ".venv")]
    assert homes[0] == homes[1] and homes[0].is_relative_to(managed)
    commit_id = json.loads((release / "release.json").read_text(encoding="utf-8"))["commit"]
    tagged = subprocess.run([GIT, "-C", str(store.parents[1] / "repo"), "cat-file", "blob", f"{commit_id}:{ASSESSMENT}/uv.lock"],
                            capture_output=True, check=True, creationflags=NO_WINDOW).stdout
    assert sha(release / ASSESSMENT / "uv.lock") == hashlib.sha256(tagged).hexdigest()


def _work_dirs_gone(result: subprocess.CompletedProcess, temp: Path) -> None:
    assert not list(temp.glob("gepetto-release-prepare-*")), "a prepare work dir was left behind"
    for line in result.stdout.splitlines():
        if line.startswith("[prepare] work dir removed: "):
            assert not os.path.lexists(line.split(": ", 1)[1])


# --------------------------------------------------------------------------- #
# The cut-over
# --------------------------------------------------------------------------- #


@pytest.mark.os_organism_proof("dev.release_tooling.non_vacuity")
class TestActivationCycle:
    @_on_capable_releases
    def test_activate_activate_switch_back_activate(self, prod):
        """From the state the product left (current r1, previous r2): activate
        r2, switch back, activate r2 again. (A first cut-over, previous
        absent: test_an_interrupted_first_cutover_leaves_previous_absent; a
        capable target always was active and left.)"""
        prod.link("current", "r1")
        prod.link("previous", "r2")
        second = prod.activate("r2")
        assert second.returncode == EXIT_OK, second.stdout + second.stderr
        assert prod.junctions() == ("r2", "r1")
        assert prod.journal_doc() | {"started_at": "", "updated_at": ""} == {
            "op": "activate", "target": "r2", "old_current": "r1", "step": "done",
            "started_at": "", "updated_at": "",
        }

        back = prod.run(SWITCH_BACK)
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert prod.junctions() == ("r1", "r2")
        doc = prod.journal_doc()
        assert (doc["op"], doc["target"], doc["old_current"], doc["step"]) == ("switch-back", "r1", "r2", "done")
        _assert_guarded_start_hint(back.stdout, prod.root / "current" / "bin" / "os.cmd")

        again = prod.activate("r2")
        assert again.returncode == EXIT_OK, again.stdout + again.stderr
        assert prod.junctions() == ("r2", "r1")

    @_on_capable_releases
    def test_every_leg_runs_the_active_releases_own_assessment_venv(self, prod, store):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        for leg, rid in (("activate", "r2"), ("switch-back", "r1"), ("activate", "r2")):
            result = prod.activate(rid) if leg == "activate" else prod.run(SWITCH_BACK)
            assert result.returncode == EXIT_OK, result.stdout + result.stderr
            assert f"[verify] release {rid} intact" in result.stdout
            _assert_runs_its_assessment_world(prod, store, rid)

    @_on_capable_releases
    def test_activate_prints_the_start_command_and_starts_nothing(self, prod):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        result = prod.activate("r2")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        _assert_guarded_start_hint(result.stdout, prod.root / "current" / "bin" / "os.cmd")
        for port in prod.ports.values():
            with socket.socket() as probe:
                assert probe.connect_ex(("127.0.0.1", port)) != 0, f"something listens on {port}"
        assert not prod.lock.exists()

    def test_through_current_the_identity_is_the_real_release_path(self, prod):
        prod.link("current", "r1")
        ident = sr.release_identity(root=prod.root / "current")
        assert ident.root == (prod.root / "releases" / "r1").resolve()
        assert ident.root != prod.root / "current"
        assert ident.rehearsal is True

    def test_only_the_active_release_is_production(self, prod, tmp_path):
        """End to end in real processes: a sealed non-rehearsal
        release, its state outside it, asked through the `release-identity`
        entry the bootstrap reads, with the release's own code. Materialized but not what
        `current` names -> not production; `current` re-pointed at it -> it is.
        The scratch ProdRoot is the only one touched; its r1 and r2 are
        production releases, as beside every production release."""
        _production_releases(prod)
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

    # -- the forwarder <ProdRoot>\os.cmd ------------------------------------------------

    # Each command line is passed to cmd.exe as typed (not built by
    # list2cmdline), so a quoted verb, an empty argument and cmd's own
    # delimiters reach the forwarder exactly as an MCP client's config writes
    # them. The expected argv is stated here, never read from an installed
    # forwarder. os.cmd reaches the entry modules of r1 through
    # bin\os[-mcp].cmd (BL-205) and sets both layouts' instance variables.
    @pytest.mark.parametrize("forwarder", ["os.cmd"])
    @pytest.mark.parametrize("line,entry,argv,code", [
        pytest.param("start", "bootstrap", ["start"], 0, id="start"),
        pytest.param("status --service router", "bootstrap", ["status", "--service", "router"], 3, id="status"),
        pytest.param("mcp", "mcp", [], 0, id="mcp-bare"),
        pytest.param('mcp --flag "a b" k=v', "mcp", ["--flag", "a b", "k=v"], 5, id="mcp-args", marks=pytest.mark.tier_b),
        pytest.param('status "a&b" "50%" "c^d" "e!f"', "bootstrap", ["status", "a&b", "50%", "c^d", "e!f"], 0,
                     id="lifecycle-cmd-specials", marks=pytest.mark.tier_b),
    ])
    def test_the_forwarder_dispatches_into_the_current_release(
        self, prod, store, tmp_path, line, entry, argv, code, forwarder
    ):
        prod.link("current", "r1")
        shutil.copyfile(store.parent / forwarder, prod.root / forwarder)
        report = tmp_path / "report.json"
        env = {key: value for key, value in without_instance_roots(os.environ).items()
               if key not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPATH", "OS_ENTRY_NAME")}
        env |= {"OS_ORGANISM_FIXTURE_REPORT": str(report), "OS_ORGANISM_FIXTURE_EXIT": str(code)}
        # /s: cmd strips exactly the outer pair of quotes, whatever the line holds.
        result = subprocess.run(f'cmd.exe /d /s /c ""{prod.root / forwarder}" {line}"',
                                cwd=tmp_path, env=env, capture_output=True, text=True,
                                creationflags=NO_WINDOW)
        assert result.returncode == code, result.stderr
        assert result.stdout == "", "the forwarder and the wrapper print nothing of their own"
        seen = json.loads(report.read_text(encoding="utf-8"))
        assert (seen["entry"], seen["argv"]) == (entry, argv)
        assert seen["env"] == {
            "GEPETTO_INSTANCE_DIR": str(prod.root / "instance"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(prod.root / "releases" / "r1"),   # the wrapper binds the physical tree
            "OS_ORGANISM_ROOT": str(prod.root / "releases" / "r1" / "os_organism"),
            "OS_ORGANISM_REPO": None,
            "GEPETTO_FORWARD_ARGS": None,
            "OS_ORGANISM_INSTANCE_DIR": str(prod.root / "instance"),
            "OS_FORWARD_ARGS": None,
            "OS_ENTRY_NAME": None,   # the pass-through's name never reaches the child
            "OS_ENTRY": None,
        }
        assert seen["dont_write_bytecode"] == 1
        real = (prod.root / "releases" / "r1").resolve()
        assert seen["code_root"] == str(real)            # Python resolves through it
        assert sr.release_identity(root=Path(seen["code_root"])).root == real

    @pytest.mark.parametrize("forwarder", ["os.cmd"])
    def test_the_forwarder_passes_the_mcp_stream_through_untouched(self, prod, store, tmp_path, forwarder):
        prod.link("current", "r1")
        shutil.copyfile(store.parent / forwarder, prod.root / forwarder)
        payload = '{"jsonrpc": "2.0", "id": 1, "result": {}}\n'
        env = without_instance_roots(os.environ) | {"OS_ORGANISM_FIXTURE_REPORT": str(tmp_path / "r.json"),
                                                    "OS_ORGANISM_FIXTURE_STDOUT": payload}
        result = subprocess.run(["cmd.exe", "/c", str(prod.root / forwarder), "mcp"],
                                cwd=tmp_path, env=env, capture_output=True, creationflags=NO_WINDOW)
        assert result.returncode == 0
        assert result.stdout == payload.encode("utf-8")

    # A root without a usable `current` (a prepared new root, a renamed old
    # one whose junction dangles): the failed launch used to fall through the
    # labels back into itself -- an MCP client hung on a cmd.exe burning CPU.
    # Now each route ends at once, naming its target and the ProdRoot on
    # stderr, nothing on stdout. A scratch root: only the forwarder.
    @pytest.mark.parametrize("forwarder,line,target", [
        pytest.param("os.cmd", "status --service router", r"current\bin\os.cmd", id="os-lifecycle"),
        pytest.param("os.cmd", "mcp", r"current\bin\os-mcp.cmd", id="os-mcp"),
        pytest.param("os.cmd", "release v9.9.9 --source x", "current", id="os-release"),
    ])
    @pytest.mark.parametrize("current", ["missing", "dangling"])
    def test_the_forwarder_ends_at_once_without_a_usable_current(self, tmp_path, current, forwarder, line, target):
        root = tmp_path / "prod root"
        root.mkdir()
        shutil.copyfile(TOOLS / forwarder, root / forwarder)
        if current == "dangling":
            (root / "releases" / "gone").mkdir(parents=True)
            subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "current"), str(root / "releases" / "gone")],
                           check=True, capture_output=True, creationflags=NO_WINDOW)
            (root / "releases" / "gone").rmdir()
        result = subprocess.run(f'cmd.exe /d /s /c ""{root / forwarder}" {line}"', cwd=tmp_path,
                                capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        assert result.returncode == EXIT_REFUSED, result.stderr[:2000]
        assert result.stdout == ""
        assert result.stderr.splitlines() == [
            f'{forwarder.removesuffix(".cmd")}: no usable current release under ProdRoot "{root}\\": "{root / target}" '
            + ("is missing or dangling" if target == "current" else "does not exist")]

    def test_os_forwarder_never_falls_back_to_the_gepetto_wrappers(self, tmp_path):
        """A current release without bin\\os.cmd (one that predates BL-205) is
        refused by os.cmd even though its v1-layout Gepetto\\bin wrapper is there:
        never a second try (the forwarder that reached it, gepetto.cmd, is retired)."""
        root = tmp_path / "prod"
        release = root / "releases" / "old"
        (release / "Gepetto" / "bin").mkdir(parents=True)
        write(release / "Gepetto" / "bin" / "gepetto.cmd", "@echo off\r\n>&2 echo REACHED\r\nexit /b 0\r\n")
        shutil.copyfile(TOOLS / "os.cmd", root / "os.cmd")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "current"), str(release)],
                       check=True, capture_output=True, creationflags=NO_WINDOW)
        try:
            result = subprocess.run(f'cmd.exe /d /s /c ""{root / "os.cmd"}" status"', cwd=tmp_path,
                                    capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        finally:
            os.rmdir(root / "current")  # the junction only
        assert result.returncode == EXIT_REFUSED
        assert "REACHED" not in result.stderr
        assert result.stderr.splitlines() == [
            f'os: no usable current release under ProdRoot "{root}\\": "{root / "current" / "bin" / "os.cmd"}" does not exist']

    @pytest.mark.tier_b
    @pytest.mark.parametrize("forwarder", ["os.cmd"])
    def test_the_forwarder_carries_no_absolute_path_and_is_crlf(self, forwarder):
        raw = (TOOLS / forwarder).read_bytes()
        assert raw.count(b"\n") == raw.count(b"\r\n")
        text = raw.decode("ascii")
        assert ":\\" not in text and "%~dp0" in text
        assert 'set "GEPETTO_INSTANCE_DIR=%~dp0instance"' in text
        if forwarder == "os.cmd":
            # BL-205: no package name, only the release-level entries.
            assert 'set "OS_ORGANISM_INSTANCE_DIR=%~dp0instance"' in text
            executable = [line for line in text.splitlines() if not line.lower().startswith("rem")]
            assert not [line for line in executable if "os_organism" in line or "gepetto" in line], (
                "os.cmd names a package or the old wrappers")
        executable = [line for line in text.splitlines() if not line.lower().startswith("rem")]
        assert not [line for line in executable if line.strip().lower().startswith("echo")]
        # cmd expands percent signs before it sees `rem`: a comment with one
        # would rewrite itself from the caller's arguments.
        assert not [line for line in text.splitlines() if line.lower().startswith("rem") and "%" in line]

    # -- the release verb ---------------------------------------------------------

    # The verb is decided like `mcp`: `release` / `"release"` in any case after
    # cmd's own delimiters. The entry runs from the current release, binds the
    # ProdRoot from the forwarder's location and hands tag and source on
    # unchanged -- a source path full of cmd's special characters included.
    @pytest.mark.parametrize("line,code,forwarder", [
        pytest.param('release v9.9.9 --source "{src}"', 0, "os.cmd", id="bare"),
        pytest.param('RELEASE v9.9.9 --source "{src}"', 5, "os.cmd", id="upper-exit-passes",
                     marks=pytest.mark.tier_b),
    ])
    def test_the_forwarder_routes_release_to_the_entry_of_the_current_release(
        self, prod, store, tmp_path, line, code, forwarder
    ):
        prod.link("current", "r1")
        shutil.copyfile(store.parent / forwarder, prod.root / forwarder)
        _install_stage_stub(prod)
        src = _source_worktree(tmp_path / "src a&b 50% c^d!e (1)")
        report = tmp_path / "report.json"
        result = _forward(prod, line.format(src=src), tmp_path, forwarder=forwarder,
                          OS_ORGANISM_FIXTURE_REPORT=str(report), OS_ORGANISM_FIXTURE_EXIT=str(code))
        assert result.returncode == code, result.stdout + result.stderr
        assert result.stdout == ""
        seen = json.loads(report.read_text(encoding="utf-8"))
        assert (seen["entry"], seen["tag"], seen["source"], seen["prod_root"], seen["rest"]) == (
            "release-prepare", "v9.9.9", str(src), str(prod.root), [])
        assert Path(seen["here"]).resolve() == (prod.root / "releases" / "r1" / "tools" / "release").resolve()
        assert seen["instance_dir"] == seen["legacy_instance_dir"] == str(prod.root / "instance")
        assert seen["forward_args"] is None, "os.cmd clears its argument variable before the launch"
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()

    # Only a leading verb is the release verb: everything else keeps the
    # lifecycle route as typed, exactly as before the verb existed.
    @pytest.mark.tier_b
    @pytest.mark.parametrize("line,argv", [
        ('"release', ["release"]),
        ("status release", ["status", "release"]),
    ], ids=["unbalanced-quote-is-no-verb", "release-as-argument"])
    def test_a_line_without_the_leading_release_verb_keeps_the_lifecycle_route(
        self, prod, store, tmp_path, line, argv
    ):
        prod.link("current", "r1")
        shutil.copyfile(store.parent / "os.cmd", prod.root / "os.cmd")
        _install_stage_stub(prod)
        report = tmp_path / "report.json"
        result = _forward(prod, line, tmp_path, OS_ORGANISM_FIXTURE_REPORT=str(report), OS_ORGANISM_FIXTURE_EXIT="0")
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout == ""
        seen = json.loads(report.read_text(encoding="utf-8"))
        assert (seen["entry"], seen["argv"]) == ("bootstrap", argv)

    def test_release_prepares_an_approved_tag_and_the_candidate_reports_prepared(self, prod, store, source, tmp_path):
        """End to end in real processes: forwarder -> entry ->
        prepare (the outgoing r1's) -> the clone's materializer -> the sealed
        candidate's release-flow, run by its absolute releases\\<tag> path.
        Without a typed confirmation it ends CANCELLED after PREPARED: nothing
        is stopped or re-pointed, and the source is never touched."""
        pinned = _bridged(prod, store)
        source_state = [git(source, *args) for args in (("rev-parse", "HEAD"), ("status", "--porcelain"),
                                                         ("for-each-ref",))]
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        tip = git(source, "rev-parse", "refs/remotes/origin/master")
        result, temp = _release(prod, "v2.0.0", source, tmp_path)
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert ("[CANCELLED] not confirmed with 'v2.0.0'; nothing was stopped, snapshotted, pruned or re-pointed"
                in result.stdout)
        assert "    services   NOT_RUN (not stopped by this run)" in result.stdout
        assert "    restart" not in result.stdout
        assert not (temp / "stop.json").exists() and not (prod.root / "release.lock").exists()

        candidate = prod.root / "releases" / "v2.0.0"
        out = result.stdout
        assert f"[prepare] origin/master {tip} (local ref, not fetched; ref updated" in out
        assert f"[prepare] hand-over to {candidate / 'tools' / 'release' / 'release-flow.ps1'}" in out
        assert f"[flow] {candidate / 'tools' / 'release' / 'release-flow.ps1'}" in out
        assert f"[flow] forwarder os.cmd matches its pin ({pinned})" in out
        assert "[flow] forwarder gepetto.cmd" not in out, "the retired forwarder is neither required nor installed"
        assert "[flow] forwarders: releases\\r1 through os.cmd, releases\\v2.0.0 through os.cmd" in out
        assert f"| tag=v2.0.0 | commit={commit_id} | rehearsal=False | root={candidate} | production=False" in out
        assert f"[PREPARED] tag=v2.0.0 commit={commit_id}" in out
        assert f"    candidate  {candidate}" in out
        assert f"    current    releases\\r1 (outgoing {prod.root / 'releases' / 'r1'})" in out
        assert "    previous   (none)" in out
        assert "    prunes     (none: no existing restore point is deleted)" in out

        manifest = json.loads((candidate / "release.json").read_text(encoding="utf-8"))
        assert (manifest["tag"], manifest["commit"], manifest["rehearsal"]) == ("v2.0.0", commit_id, False)
        assert (candidate / "os_organism" / "core.py").read_text(encoding="utf-8") == "VALUE = 3\n"
        assert not (candidate / "untracked.txt").exists()
        with pytest.raises(PermissionError):  # sealed by the materializer
            (candidate / "late.txt").write_text("x", encoding="utf-8")

        assert prod.junctions() == ("r1", None) and not prod.journal.exists()
        assert sha(prod.root / "os.cmd") == pinned, "the forwarder is never replaced"
        assert not (prod.root / "gepetto.cmd").exists(), "the retired forwarder is never installed"
        _work_dirs_gone(result, temp)
        assert [git(source, *args) for args in (("rev-parse", "HEAD"), ("status", "--porcelain"),
                                                ("for-each-ref",))] == source_state

    def test_a_confirmed_release_stops_production_and_snapshots_every_database(self, prod, store, source, prepared,
                                                                               tmp_path):
        """Legs 2 and 3 end to end on a quiet production: confirmation, lock,
        writer check (the real process table), stop through the forwarder, the
        real port/lock proof, holder check and snapshot CLI of the outgoing r1,
        each snapshot verified; then the sealed candidate's own activate.ps1
        behind the fence, under the handed-over lock. Ten older manual registry
        snapshots make retention prune its oldest: listed under PREPARED,
        confirmed with `<tag> prune`, then really removed. The snapshots
        stay where the producer wrote them and the outgoing generation is
        frozen after them; the candidate builds its own generation before
        the cut-over.

        Real side: the pointer moves while processes launched through
        `current` are alive -- the release entry (`current\\tools\\release`)
        and the outgoing prepare stage wait on the flow.

        Leg 4 starts the new release (its stub answers READY) and asks its
        identity: the candidate prepare built, on the venv the materializer
        synced from its lock, answers production=True for v2.0.0 @ commit --
        PASS, exit 0, the receipt PASS and the clients sent back."""
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        pinned = _bridged(prod, store)
        old = prod.state / "registry" / "snapshots"
        for day in range(1, 11):
            write(old / f"registry.202001{day:02d}T000000Z.v13.manual.snapshot.db", "an older restore point")
        _conformant_governance(prod, prepared, tmp_path)   # the prepared v2.0.0 is the code prepare builds
        _productive(prod)
        result, temp = _release(prod, "v2.0.0", source, tmp_path, answers="v2.0.0 prune\n")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr

        out = result.stdout
        candidate = prod.root / "releases" / "v2.0.0"
        # One stub report file: the stop wrote it first, the new release's start last.
        started = json.loads((temp / "stop.json").read_text(encoding="utf-8"))
        assert (started["argv"], started["code_root"]) == (["start", "--release"], str(candidate.resolve()))
        assert ("    prunes     registry: registry.20200101T000000Z.v13.manual.snapshot.db "
                "(oldest manual restore point; the snapshot retention deletes it)") in out
        assert "[confirm] type 'v2.0.0 prune' to stop production" in out
        assert "[window] no tunnel, MCP adapter or uninspectable python of this host blocks" in out
        assert "[stop] services stopped (ports " in out
        assert "[quiet] every file of registry, governance, access, assessment opens exclusively; no sidecar is held" in out
        assert not (old / "registry.20200101T000000Z.v13.manual.snapshot.db").exists()
        assert (old / "registry.20200102T000000Z.v13.manual.snapshot.db").exists()
        for name in _DB_NAMES:
            assert f"    kept       {name}: 0 release restore point(s), 0 bytes (outside the manual pool" in out
        receipt_paths = {item["db"]: (item["path"], item["sha256"]) for item in _receipt(prod)["snapshots"]}
        for name in _DB_NAMES:
            # The stop-state snapshot stays in the manual pool, where the producer wrote it.
            made = Path(receipt_paths[name][0])
            assert made.parent == prod.state / name / "snapshots" and made.name.endswith(".manual.snapshot.db"), name
            assert receipt_paths[name][1] == sha(made), name
            assert f"[snapshot] {name}: {made} (integrity ok, {made.stat().st_size} bytes, sha256 {sha(made)})" in out
            with closing(sqlite3.connect(made.as_uri() + "?mode=ro", uri=True)) as con:
                assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not list(prod.state.glob("*/snapshots/*.release_*.snapshot.db")), "no snapshot leaves the manual pool"
        assert "[SNAPSHOTTED] tag=v2.0.0" in out
        assert out.index("[SNAPSHOTTED]") < out.index("[FROZEN] base (") < out.index("[BUILT] ") < out.index("[cutover]")
        assert f"[cutover] {candidate / 'tools' / 'release' / 'activate.ps1'} -Tag v2.0.0 -Commit " in out
        assert "[fence] services stopped (ports " in out and f"(probes on {prod.root / 'releases' / 'r1'})" in out
        assert "[SWITCHED] current -> releases\\v2.0.0; previous -> releases\\r1; journal done" in out
        assert f'[start] "{prod.root / "os.cmd"}" start --release   (cwd {candidate})' in out
        assert "    services   READY (started by start --release: READY)" in out
        assert f"[verify] release | OK | tag=v2.0.0 | commit={commit_id} | production=True" in out
        assert "    current    releases\\v2.0.0\n    previous   releases\\r1\n" in out
        assert ("[reopen] not part of the services verdict:\n"
                "    reopen Claude Desktop and every other MCP client of this production\n") in out
        assert "[PASS] releases\\v2.0.0 is current, READY and production=True" in out
        assert "diagnosis" not in out and "    stop  " not in out and "    back  " not in out
        assert "start again" not in out and "current is unchanged" not in out and "WARNING" not in result.stderr
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"], receipt["start"]["verdict"]) == ("PASS", "VERIFIED", "READY")
        assert f"    receipt    {prod.root / 'release-ops' / (receipt['attempt_id'] + '.json')}\n" in out
        identity = receipt["identity"]
        assert (identity["proven"], identity["problem"]) == (True, None)
        assert (identity["answer"]["tag"], identity["answer"]["commit"], identity["answer"]["production"]) == (
            "v2.0.0", commit_id, True)
        assert identity["answer"]["root"] == str(candidate.resolve())
        assert identity["answer"]["state_root"] == str(prod.state.resolve())
        site = candidate / ".venv" / "Lib" / "site-packages"
        borrowed = [line for pth in site.glob("*.pth") for line in pth.read_text(encoding="utf-8").splitlines()
                    if line.strip() and not line.startswith(("import ", "#"))]
        assert borrowed == [], "the candidate's runtime is its own: no .pth adds another site"
        assert {path.name.split("-")[0].lower() for path in site.glob("*.dist-info")} >= {"pydantic", "pyyaml"}

        assert prod.junctions() == ("v2.0.0", "r1")
        doc = prod.journal_doc()
        assert (doc["op"], doc["target"], doc["old_current"], doc["step"]) == ("activate", "v2.0.0", "r1", "done")
        for port in prod.ports.values():
            with socket.socket() as probe:
                assert probe.connect_ex(("127.0.0.1", port)) != 0, f"something listens on {port}"
        assert not (prod.root / "release.lock").exists()
        assert sha(prod.root / "os.cmd") == pinned
        _work_dirs_gone(result, temp)

    def test_a_confirmed_release_starts_proves_and_passes_with_its_receipt(self, prod, store, source, prepared, tmp_path):
        """Legs 1-4 end to end: the new release's start through the forwarder
        (its stub answers READY), then its own state_root on its own
        interpreter reports production=True for v2.0.0 @ commit. PASS, exit 0;
        the receipt beside releases\\ holds every field, each observation
        with its source and time. Outgoing and candidate carry the same
        reference artifacts and migrations: the candidate's preview finds
        nothing to change, its final rehearsal answers NO-CHANGE and the
        receipt's rehearsals stay empty; the build still makes a complete
        generation of its own. A BUILDING generation of this id an earlier
        attempt left is named in the confirmation and removed before the
        build."""
        from os_organism.persistence import store_generation

        stale = prod.state / "generations" / "v2.0.0"
        write(stale / "generation.json", json.dumps({"release_id": "v2.0.0", "state": "BUILDING"}))
        write(stale / "registry" / "leftover.bin", b"left by an earlier attempt")
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        result, candidate = _run_leg4(prod, store, prepared, commit_id, temp)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        assert "[PREVIEWED] 0 WARN, 4 INFO, no BLOCK; changes expected: False" in out
        assert "    | release-rehearse | NO-CHANGE | " in out
        assert "[REHEARSED] NO-CHANGE: nothing to rehearse; rehearsals stay empty" in out
        assert "    | release-receipt-check | OK | 0 record(s) and 0 approval(s) as the rehearsal returned them" in out
        assert "    | release-build | 4 migrate | NO-OP | no target store has pending migrations or reference ADDs" in out
        assert out.index("[PREVIEWED]") < out.index("[confirm]") < out.index("[SNAPSHOTTED]") < out.index(
            "[FROZEN] base (") < out.index("[REHEARSED]") < out.index("[receipt check]") < out.index(
            "[BUILT] ") < out.index("[cutover]") < out.index("[SWITCHED]") < out.index("[start]")
        assert "[migrate]" not in out and "[MIGRATED]" not in out
        assert f"    stale      {stale} (BUILDING, left by an earlier attempt; removed before the build)" in out
        assert f", removing the stale store generation {stale} (BUILDING) (anything else cancels): " in out
        assert f"[build] removed the stale store generation {stale} (BUILDING)" in out
        assert out.index("[build] removed the stale") < out.index("    | release-build | 1 source")
        assert not (stale / "registry" / "leftover.bin").exists()
        assert store_generation.validity_problem(stale, release_id="v2.0.0", commit=commit_id) is None
        assert not list(temp.glob("gepetto-release-rehearse-*")), "the rehearsal scratch was left behind"
        forwarder = prod.root / "os.cmd"   # the candidate carries bin/os.cmd (BL-205)
        assert json.loads((temp / "stop-r1.json").read_text(encoding="utf-8"))["argv"] == ["stop"]
        started = json.loads((temp / "stop.json").read_text(encoding="utf-8"))
        assert (started["argv"], started["code_root"]) == (["start", "--release"], str(candidate.resolve()))
        assert out.count("[start] ") == 1
        assert f'[start] "{forwarder}" start --release   (cwd {candidate})' in out
        assert f"[verify] release | OK | tag=v2.0.0 | commit={commit_id} | production=True" in out
        assert "[PASS] releases\\v2.0.0 is current, READY and production=True" in out
        assert "    services   READY (started by start --release: READY)" in out
        assert ("[reopen] not part of the services verdict:\n"
                "    reopen Claude Desktop and every other MCP client of this production\n"
                "    start the tunnel again if it ran before the window\n") in out
        assert "start again" not in out and "WARNING" not in result.stderr
        assert prod.junctions() == ("v2.0.0", "r1") and not prod.release_lock.exists()

        receipt = _receipt(prod)
        assert re.fullmatch(r"\d{8}T\d{6}Z-v2\.0\.0-[0-9a-f]{8}", receipt["attempt_id"])
        assert (receipt["tag"], receipt["commit"], receipt["terminal"], receipt["phase"]) == (
            "v2.0.0", commit_id, "PASS", "VERIFIED")
        # The admission contract, as a real run writes it: the lock the flow
        # held during the start (read by the start's entry stub) has exactly
        # persistence's lock keys and names this receipt; the receipt has
        # exactly the key set persistence's shape test feeds admission.
        lock = json.loads(started["release_lock"])
        assert set(lock) == LOCK_KEYS and (lock["op"], lock["attempt_id"]) == ("release", receipt["attempt_id"])
        assert set(receipt) == FLOW_RECEIPT_KEYS
        assert (receipt["receipt_version"], receipt["outgoing_release_id"], receipt["rehearsals"],
                receipt["approvals"]) == (1, "r1", [], [])
        assert receipt["confirmed_at"] and receipt["started_at"] <= receipt["confirmed_at"]
        assert sorted(item["db"] for item in receipt["snapshots"]) == sorted(_DB_NAMES)
        assert {item["path"] for item in receipt["snapshots"]} == {str(path) for path in _snapshots(prod)}
        assert (receipt["current"]["value"], receipt["previous"]["value"]) == ("releases\\v2.0.0", "releases\\r1")
        assert receipt["current"]["source"] == f"junction {prod.root / 'current'}"
        assert receipt["last_command"] | {"at": ""} == {
            "command": f'"{forwarder}" start --release', "cwd": str(candidate), "exit": 0, "at": ""}
        assert (receipt["start"]["exit"], receipt["start"]["verdict"], receipt["start"]["refused"]) == (0, "READY", [])
        identity = receipt["identity"]
        assert identity["proven"] is True and identity["answer"]["production"] is True
        assert identity["source"] == f"candidate state_root on {candidate / '.venv' / 'Scripts' / 'python.exe'}"
        assert "reopen Claude Desktop and every other MCP client of this production" in receipt["manual_actions"]
        assert {item["what"] for item in receipt["observations"]} >= {
            "candidate identity before the cut-over", "release preview", "PL confirmation", "services after the stop",
            "final rehearsal", "services after the cut-over"}
        for item in [*receipt["observations"], *receipt["snapshots"], receipt["start"], identity,
                     receipt["current"], receipt["previous"]]:
            assert item["source"] and item["at"].endswith("Z"), item
        seen = {item["what"]: item["value"] for item in receipt["observations"]}
        assert (seen["release preview"]["exit"], seen["release preview"]["result"]["changes_expected"]) == (0, False)
        assert (seen["final rehearsal"]["exit"], seen["final rehearsal"]["verdict"]) == (0, "NO-CHANGE")
        assert (seen["receipt check"]["exit"], seen["receipt check"]["ok"]) == (0, True)
        # The candidate's own fence probes answered before the confirmation;
        # what they read is bound for the way back, the operator line names
        # only keys and counts.
        assert out.index("[PREVIEWED]") < out.index("[probes] ") < out.index("[confirm]")
        probes = seen["candidate probes before the stop"]
        assert (probes["release_id"], probes["port_observation"]) == ("v2.0.0", "probe")
        assert probes["read_at"].endswith("Z") and probes["services"] == dict(sorted(prod.ports.items()))
        assert Path(probes["lifecycle_lock"]) == prod.lock.resolve()
        # A capable candidate on a marked root resolves its stores into its
        # own generation: what its probes bind is where it will run.
        own = prod.state / "generations" / "v2.0.0"
        assert probes["stores"] == {name: {"db": str(own / name / f"{name}.db"),
                                           "sidecars": [str(own / name / f"{name}.db{suffix}")
                                                        for suffix in ("-wal", "-shm", "-journal")]}
                                    for name in _DB_NAMES}
        assert "-wal" in probes["sidecar_rule"] and "FREE or ABSENT" in probes["sidecar_rule"]
        lines = [line for line in out.splitlines() if line.startswith("[probes] ")]
        assert lines[0] == (f"[probes] releases\\v2.0.0 answers its fence probes: {len(SERVICES)} service port(s) "
                            f"({', '.join(sorted(prod.ports))}), the lifecycle lock, 4 store(s) "
                            f"({', '.join(probes['stores'])}) with 3 sidecar(s) each; port observation made (by the probe)")
        assert "an early warning, not a proof that this code still runs after the cut-over" in lines[1]
        assert lines[2].startswith("[probes] the emergency proof runs: the outgoing release's own manifest reader "
                                   "answered; 0 listener(s) on bound ports, lifecycle lock absent, ")
        assert lines[2].endswith(" not judged before the stop")
        assert seen["emergency proof exercise"]["listeners"] == 0
        assert receipt["generation"]["outgoing"] == "base" and len(receipt["generation"]["freeze_sha256"]) == 64
        assert receipt["generation"]["candidate"] == {"id": "v2.0.0", "state": "COMPLETE"}
        assert seen["release-build"]["exit"] == 0

    @pytest.mark.parametrize(("reply", "approved"), [("Y", True), (" y ", True), ("", False)],
                             ids=["Y", "padded-y", "empty-line"])
    def test_each_required_approval_is_one_y_or_n_question(self, prod, store, source, prepared, tmp_path,
                                                          reply, approved):
        """Production holds external_2 as the outgoing release named it; the
        candidate renames it: a CONFLICT the owner proves, so the final
        rehearsal requires one CONFLICT_EXCEPTION. The flow shows its text
        and asks once. One approve row (`Y`: the short form, upper case) and
        one decline row (an empty line: anything but y/yes declines); a
        padded " y " approves (the trimmed reader of the cut-over tools). Approved:
        the returned entry and the records go into the receipt, the real
        admission of the build accepts the exception on the marked state root
        (nothing to write: NO-OP), the release passes and its generation keeps
        production's row. Declined: no approval and no record written, no
        cut-over, production stopped on the unchanged release, the full start
        of it named."""
        # external_2 is a client of this production: its topology entry
        # (echoing its row's client_kind) builds it into the governance, and
        # declares the name production keeps -- else the build's conformity
        # (the start preflight's reconstruction) finds the kept row drifted.
        rows = json.loads(REPO_ROOT.joinpath(*_GOV_BASELINE).read_text(encoding="utf-8"))
        _write_machine(prod.root / "instance", "client_topology.local.json", {"version": 1, "clients": [
            {"client_id": "external_2", "client_kind": _client(rows, "external_2")["client_kind"],
             "display_name": "ChatGPT Old", "workspace_root": None, "bindings": [
                 {"binding_kind": "process_anchor", "binding_value": "a-e2", "status": "active"}]}]})
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        result, candidate = _run_leg4(prod, store, prepared, commit_id, temp, answers=f"v2.0.0\n{reply}\n",
                                      stores=_conflict_on_external_2)
        out = result.stdout
        assert "    | release-rehearse | governance | APPROVAL_REQUIRED | state=OBSERVED | reasons=-" in out, [
            line for line in out.splitlines() if "release-rehearse |" in line]
        assert ("[approval 1/1] CONFLICT_EXCEPTION governance\n"
                "    CONFLICT_EXCEPTION governance external_2\n"
                '      display_name: production="ChatGPT Old" candidate="ChatGPT"\n'
                "      production keeps its row as stored; the candidate's reference row is not written\n"
                "      owner proof: MK judge_client: COMPATIBLE\n"
                "[approval 1/1] approve this CONFLICT_EXCEPTION for governance? "
                "y/yes approves, anything else declines: ") in out
        receipt = _receipt(prod)
        answered = [item["value"] for item in receipt["observations"] if item["what"] == "PL approval 1/1"]
        assert answered == [{"kind": "CONFLICT_EXCEPTION", "db": "governance", "answer": "y" if approved else "declined"}]
        if approved:
            assert result.returncode == EXIT_OK, result.stdout + result.stderr
            assert "[REHEARSED] APPROVAL_REQUIRED: 4 record(s) and 1 approval(s) in the receipt" in out
            [entry] = receipt["approvals"]
            [governance] = [item["record"] for item in receipt["rehearsals"] if item["db"] == "governance"]
            assert (entry["kind"], entry["db"], entry["id"]) == ("CONFLICT_EXCEPTION", "governance", "external_2")
            assert (entry["attempt_id"], entry["record_digest"]) == (receipt["attempt_id"], governance["record_digest"])
            assert "    | release-receipt-check | OK | 4 record(s) and 1 approval(s) as the rehearsal returned them" in out
            assert "    | release-build | 4 migrate | NO-OP | no target store has pending migrations or reference ADDs" in out
            assert (receipt["terminal"], receipt["generation"]["candidate"]["state"], prod.junctions()) == (
                "PASS", "COMPLETE", ("v2.0.0", "r1"))
            sql = "SELECT display_name FROM clients WHERE client_id = 'external_2'"
            assert _live(prod, "governance", sql, "v2.0.0") == [("ChatGPT Old",)], "the generation keeps the row as stored"
            assert _live(prod, "governance", sql) == [("ChatGPT Old",)]
            return
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert ("[CANCELLED] approval 1/1 (CONFLICT_EXCEPTION governance) declined; no approval written, production "
                "is stopped on the unchanged release releases\\r1; nothing was switched") in out
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in out
        _assert_unchanged_start_named(out, candidate)
        assert "[cutover]" not in out and "[REHEARSED]" not in out and not (temp / "stop.json").exists()
        assert (receipt["terminal"], receipt["phase"], receipt["approvals"], receipt["rehearsals"]) == (
            "CANCELLED", "SNAPSHOTTED", [], [])
        assert prod.junctions() == ("r1", None) and not prod.journal.exists() and not prod.release_lock.exists()

    def test_the_whole_chain_adds_the_references_in_the_build_before_the_cut_over(
            self, prod, store, source, prepared, tmp_path):
        """One release, preview to start, on a marked scratch state root with
        production code on both sides: the candidate's references introduce
        the client external_2 and the profile trt-gptoss120b, which
        production lacks. The preview names both, the rehearsal records them,
        the receipt check holds, then the build -- the real admission, a
        direct child of the flow's pwsh -- adds the client, then the
        profile, in the candidate's own generation; only then the cut-over
        and the start. Both rows are in the new generation afterwards; the
        frozen base stays without them.

        The outgoing reference also names a client the candidate omits
        (external_9, not in production): the preview reports it, the final
        rehearsal judges it REPORT and leaves it unchanged. The four records
        go into the receipt byte-faithfully (each still matches its
        record_digest after the flow's JSON round trip) and no rehearsal
        scratch is left behind. (Its migration half: TestCapableBuild.)"""
        profile = "trt-gptoss120b"
        _edit_outgoing_governance(prod, lambda d: _clients(d).remove(_client(d, "external_2")))
        _edit_outgoing_governance(prod, lambda d: _clients(d).append(
            {**_client(d, "external_1"), "client_id": "external_9", "display_name": "Probe"}))
        rows = _profiles(json.loads((REPO_ROOT.joinpath(*_REG_BASELINE)).read_text(encoding="utf-8")))
        _edit_json(prod.root / "releases" / "r1", _REG_BASELINE, lambda d: _profiles(d).remove(
            next(r for r in _profiles(d) if r["runtime_profile_id"] == profile)))
        instance = prod.root / "instance"
        # Each entry echoes its artifact row's client_kind: the build's
        # conformity reads this file through MK's own topology loader.
        candidate_rows = json.loads(REPO_ROOT.joinpath(*_GOV_BASELINE).read_text(encoding="utf-8"))
        internal_2 = {**_I2_ENTRY, "client_kind": _client(candidate_rows, "internal_2")["client_kind"]}
        external_2 = {"client_id": "external_2", "client_kind": _client(candidate_rows, "external_2")["client_kind"],
                      "workspace_root": "D:/ws/probe", "display_name": "ChatGPT",
                      "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e2", "status": "active"}]}
        _write_machine(instance, "client_topology.local.json", {"version": 1, "clients": [internal_2, external_2]})
        _write_machine(instance, "registry_placement.local.json", {"version": 1, "profiles": _placement(
            [r for r in rows if r["runtime_profile_id"] == profile])})

        def without_external_2(prod: Prod) -> None:
            with closing(sqlite3.connect(prod.state / "governance" / db_file_name("governance"))) as conn:
                for table in ("client_bindings", "clients"):
                    conn.execute(f"DELETE FROM {table} WHERE client_id = 'external_2'")
                conn.commit()

        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        result, _ = _run_leg4(prod, store, prepared, commit_id, temp, stores=without_external_2)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        assert "    | release-preview | INFO | governance | introduced: external_2" in out
        assert f"    | release-preview | INFO | registry | introduced: {profile}" in out
        assert "    | release-preview | INFO | governance | omitted: external_9" in out
        for role in ("governance", "registry"):
            assert f"    | release-rehearse | {role} | PASS | state=MUTATED | reasons=-" in out, role
        assert ("    | release-rehearse | governance | REPORT: governance external_9: omitted by the candidate "
                "reference, not in production; left unchanged") in out
        assert "[REHEARSED] PASS: 4 record(s) and 0 approval(s) in the receipt" in out
        assert "    | release-receipt-check | OK | 4 record(s) and 0 approval(s) as the rehearsal returned them" in out
        assert "    | release-build | 4 migrate | governance | ADD | external_2 | ADDED" in out
        assert f"    | release-build | 4 migrate | registry | ADD | {profile} | ADDED" in out
        assert out.index("[REHEARSED]") < out.index("| release-build | 4 migrate | governance | ADD") < out.index(
            "| release-build | 4 migrate | registry | ADD") < out.index("[BUILT] ") < out.index(
            "[cutover]") < out.index("[SWITCHED]") < out.index("[start]")
        assert "[migrate]" not in out and "[MIGRATED]" not in out
        assert "[PASS] releases\\v2.0.0 is current, READY and production=True" in out
        assert "a-e2" not in out + result.stderr, "a binding value reached a line"
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"], receipt["generation"]["candidate"]["state"]) == (
            "PASS", "VERIFIED", "COMPLETE")
        assert receipt["approvals"] == []
        assert sorted(item["db"] for item in receipt["rehearsals"]) == sorted(_DB_NAMES)
        for item in receipt["rehearsals"]:
            assert item["record"]["verdict"] == "PASS" and item["record"]["record_digest"] == record_digest(item["record"])
        assert prod.junctions() == ("v2.0.0", "r1")
        assert not list(temp.glob("gepetto-release-rehearse-*")), "the rehearsal scratch was left behind"
        client = "SELECT client_id FROM clients WHERE client_id = 'external_2'"
        assert _live(prod, "governance", client, "v2.0.0") == [("external_2",)]
        assert _live(prod, "registry", f"SELECT client_id FROM runtime_instances WHERE runtime_profile_id = "
                                       f"'{profile}'", "v2.0.0") == [("internal_2",)]
        assert _live(prod, "governance", client) == [], "the frozen base is never written"

    def test_an_adapter_whose_ancestor_names_a_foreign_dev_root_is_cleared(self, prod, store, source, prepared, tmp_path):
        """The same root-less adapter process as in the writer case, but its
        parent (a venv launcher, created first) names a git checkout that is
        not this ProdRoot: provably a different, non-production root. The
        window clears, the post-stop listing clears, and the leg completes.
        Seam (`_run_seamed_flow`); real side: a uv venv launcher and its base
        child appear exactly so in this host's process table."""
        candidate = _build_case(prod, store, prepared, tmp_path, stop_stub=False)
        dev = tmp_path / "dev checkout"
        (dev / ".git").mkdir(parents=True)
        base = "C:\\Users\\op\\AppData\\Roaming\\uv\\python\\cpython-3.14.7-windows-x86_64-none\\python.exe"
        launcher = f"{dev}\\.venv\\Scripts\\python.exe"
        table = _ps_table(
            {"ProcessId": 4250, "Name": "python.exe", "ExecutablePath": launcher,
             "CommandLine": f'"{launcher}" -m x.file_service.adapters.mcp_adapter'},
            {"ProcessId": 4243, "ParentProcessId": 4250, "Name": "python.exe", "ExecutablePath": base,
             "CommandLine": f'"{base}" -m x.file_service.adapters.mcp_adapter'})
        result = _run_seamed_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                                  "v2.0.0\n", table)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr  # the leg-4 start answers READY
        assert "still running" not in result.stdout
        assert "[window] no tunnel, MCP adapter or uninspectable python of this host blocks" in result.stdout
        assert len(_snapshots(prod)) == 4
        assert prod.junctions() == ("v2.0.0", "r1")

    @_on_capable_releases
    def test_a_prod_root_without_stores_switches_and_reports_them_absent(self, prod):
        """An absent store is held by nobody: the fence lets the switch pass and
        names each one ABSENT. The tool creates none, and says the switch is
        not readiness. Here the stores of the generation production leaves
        (r1's) are gone; the target's own generation must be valid, and the
        operator accepts the potential data loss the cut-over names."""
        left = _store_root(prod, "r1")
        for name in _DB_NAMES:
            (left / name / f"{name}.db").unlink()
        prod.link("current", "r1")
        prod.link("previous", "r2")
        prod.temp.mkdir(parents=True, exist_ok=True)
        result = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                 str(prod.tools / "tools" / "release" / "activate.ps1"), "-Tag", "r2",
                                 "-ProdRoot", str(prod.root)], input="y\n", capture_output=True, text=True,
                                env=child_env(prod.temp), timeout=600, creationflags=NO_WINDOW)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "[data] POTENTIAL DATA LOSS: what r1 holds and releases\\r2 will not see:" in result.stdout
        for name in _DB_NAMES:
            assert f"    {name}/{name}.db: only in the target" in result.stdout
        assert prod.junctions() == ("r2", "r1")
        for name in _DB_NAMES:
            db = left / name / f"{name}.db"
            assert (f"[fence] store {name} {db} ABSENT (not created here; a switch proves nothing about readiness)"
                    in result.stdout), result.stdout
        assert not any((left / name / f"{name}.db").exists() for name in _DB_NAMES), "a cut-over never creates a store"

    @_on_capable_releases
    def test_a_stale_lifecycle_lock_does_not_block(self, prod):
        gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                              capture_output=True, text=True, check=True).stdout.strip()
        write(prod.lock, json.dumps({"pid": int(gone), "run_id": "campaign:old", "started_at": "x",
                                     "start_marker": "x"}))
        prod.link("current", "r1")
        prod.link("previous", "r2")
        result = prod.activate("r2")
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


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestInterruptedCutover:
    # Both tools finish a journal through the same Resume-Journal (release-common.ps1):
    # every crash point on activate, two on switch-back.
    @pytest.mark.parametrize("tool,step,previous,current", [
        *(pytest.param("activate", *state.values, id=f"activate-{state.id}") for state in _CRASH_STATES),
        *(pytest.param("switch-back", *state.values, id=f"switch-back-{state.id}")
          for state in (_CRASH_STATES[0], _CRASH_STATES[4])),
    ])
    @_on_capable_releases
    def test_any_tool_start_finishes_the_journal(self, prod, step, previous, current, tool):
        prod.link("previous", previous)
        prod.link("current", current)
        prod.write_journal(step=step)
        result = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"from step {step}" in result.stdout
        # The target passed a new cut-over's checks first -- after-current_done
        # included, where it is already current.
        assert "[verify] release r2 intact" in result.stdout and "[verify] interpreter " in result.stdout
        assert prod.junctions() == ("r2", "r1")
        assert prod.journal_doc()["step"] == "done"

    @_on_capable_releases
    def test_a_resume_holds_the_target_generation_to_the_fence(self, prod):
        """The interrupted activation r1 -> r2 (journal at intent): while a
        process holds a store of r2's generation the resume is refused and
        changes nothing; once the hold is released it finishes."""
        prod.link("current", "r1")
        prod.write_journal(step="intent")
        before = prod.journal.read_bytes()
        held = prod.state / "generations" / "r2" / "access" / db_file_name("access")
        with open(held, "rb"):
            refused = prod.run(ACTIVATE, "-Resume")
        assert refused.returncode == EXIT_REFUSED, refused.stdout + refused.stderr
        assert f"BLOCKED: not provably free: {held} HELD" in refused.stderr
        assert prod.journal.read_bytes() == before and prod.junctions() == ("r1", None)
        resumed = prod.run(ACTIVATE, "-Resume")
        assert resumed.returncode == EXIT_OK, resumed.stdout + resumed.stderr
        assert prod.journal_doc()["step"] == "done" and prod.junctions() == ("r2", "r1")

    @_on_capable_releases
    def test_resuming_a_finished_journal_changes_nothing(self, prod):
        prod.link("previous", "r1")
        prod.link("current", "r2")
        prod.write_journal(step="done")
        before = prod.journal.read_bytes()
        result = prod.run(ACTIVATE, "-Resume")
        assert result.returncode == EXIT_OK
        assert prod.junctions() == ("r2", "r1")
        assert prod.journal.read_bytes() == before

    @_on_capable_releases
    def test_an_interrupted_first_cutover_leaves_previous_absent(self, prod):
        prod.write_journal(target="r1", old_current=None, step="intent")
        result = prod.activate("r2")  # recovery first, then the new activation
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "[resume] finishing the interrupted activate -> r1 from step intent" in result.stdout
        assert prod.junctions() == ("r2", "r1")

    @_on_capable_releases
    def test_a_damaged_release_beside_production_blocks_no_recovery(self, prod):
        """WO-3-E MUST 0: a production root (r1, r2 rehearsal: false, the
        productive marker) holding one damaged release -- a manifest that is
        no JSON -- still finishes an interrupted cut-over and makes a new
        production release current in the same run, switches back, and
        finishes an interrupted activation by explicit -Resume. The
        production rule never judges a resume or a switch-back, and here the
        root's production evidence classifies it."""
        write(prod.root / "releases" / "damaged" / "release.json", "{broken")
        prod.write_journal(target="r1", old_current=None, step="intent")
        first = prod.activate("r2")
        assert first.returncode == EXIT_OK, first.stdout + first.stderr
        assert "[resume] finishing the interrupted activate -> r1 from step intent" in first.stdout
        assert prod.junctions() == ("r2", "r1")
        back = prod.run(SWITCH_BACK)
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert prod.junctions() == ("r1", "r2")
        prod.write_journal(step="intent")   # activate r1 -> r2, interrupted before previous moved
        resumed = prod.run(ACTIVATE, "-Resume")
        assert resumed.returncode == EXIT_OK, resumed.stdout + resumed.stderr
        assert prod.journal_doc()["step"] == "done" and prod.junctions() == ("r2", "r1")

    # -- every journal state behind the fence (pointers as (current, previous)) --

    @pytest.mark.parametrize("tool,journal,pointers", [
        pytest.param("activate", None, ("r1", None), id="activate-none"),
        pytest.param("switch-back", {"step": "done", "target": "r1", "old_current": "r2"}, ("r1", "r2"),
                     id="switch-back-done"),
    ])
    @_on_capable_releases
    def test_resume_without_a_pending_journal_runs_the_fence_and_changes_nothing(self, prod, journal, pointers, tool):
        prod.link("current", pointers[0])
        prod.link("previous", pointers[1])
        if journal:
            prod.write_journal(**journal)
        before = prod.journal.read_bytes() if journal else None
        result = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"(probes on {prod.root / 'releases' / 'r1'})" in result.stdout
        assert "[resume] nothing left to finish" in result.stdout and "finishing" not in result.stdout
        assert prod.junctions() == pointers
        assert (prod.journal.read_bytes() if journal else None) == before
        assert not prod.release_lock.exists()

    # One interruption per non-terminal step: an idle connection to a store
    # (invisible to the port proof) blocks finishing it, in both tools.
    @pytest.mark.parametrize("tool,step,previous,current", [
        pytest.param("activate", *_CRASH_STATES[0].values, id=f"activate-{_CRASH_STATES[0].id}"),
        pytest.param("switch-back", *_CRASH_STATES[6].values, id=f"switch-back-{_CRASH_STATES[6].id}"),
    ])
    @_on_capable_releases
    def test_a_held_database_blocks_the_resume_and_moves_nothing(self, prod, step, previous, current, tool):
        prod.link("previous", previous)
        prod.link("current", current)
        prod.write_journal(step=step)
        before = prod.journal.read_bytes()
        held = _store_root(prod, "r1") / "access" / "access.db"   # old_current's stores
        with _held(held):
            result = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
        _blocked_untouched(prod, result, (current, previous), before)
        assert f"{tool}: refused: BLOCKED: not provably free: {held} HELD" in result.stderr
        assert "[resume] finishing" not in result.stdout
        # The probes ran on the release production last ran on, not the target.
        held_free = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
        assert held_free.returncode == EXIT_OK, held_free.stdout + held_free.stderr
        assert f"(probes on {prod.root / 'releases' / 'r1'})" in held_free.stdout
        assert prod.junctions() == ("r2", "r1") and prod.journal_doc()["step"] == "done"

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["activate", "switch-back"])
    def test_an_altered_target_is_never_made_current_by_a_resume(self, prod, tool):
        """Finishing a journal makes its target current: a changed file in it
        refuses the resume like a new cut-over, naming the target, the failed
        check and the way out; the journal and the pointers stay byte-equal."""
        prod.link("current", "r1")
        prod.write_journal(step="intent")
        before = prod.journal.read_bytes()
        (prod.root / "releases" / "r2" / "os_organism" / "core.py").write_bytes(b"VALUE = 'altered'\n")
        result = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
        _blocked_untouched(prod, result, ("r1", None), before)
        assert (f"{tool}: refused: the interrupted activate -> r2 (step intent) is not finished: release r2 failed "
                "verification: os_organism/core.py: sha256 does not match release.files.sha256") in result.stderr
        assert f"{prod.journal} and the pointers are left as they are" in result.stderr
        assert "Way out: tools\\release\\README.md, activate, switch-back, resume" in result.stderr
        assert "[fence]" not in result.stdout, "the target is refused before the fence"

    def test_a_rehearsal_target_is_never_resumed_at_a_root_showing_production_authority(self, prod):
        """The rehearsal guard on the resume path, under the lock: the journal's
        target r2 is a rehearsal release and the instance binds a state root
        carrying the productive marker (WO MUST 2 d). `Resume-Journal` is called
        directly, past the tool's early guard, so this is the verified check
        in `Assert-CutoverPreconditions`; journal and pointers stay byte-equal."""
        prod.link("current", "r1")
        prod.write_journal(step="intent")
        before = prod.journal.read_bytes()
        marker = mark_state_root(prod.state)
        prod.temp.mkdir(exist_ok=True)
        script = (f". '{COMMON}'; $script:Uv = (Get-Command uv).Source; "
                  f"$lock = Enter-ReleaseLock '{prod.root}' 'activate' ''; "
                  f"try {{ [void](Resume-Journal '{prod.root}' $lock.Token $null -Always); 'resumed' }} "
                  "catch { if (Test-Refused $_) { 'refused: ' + $_.Exception.Message } else { throw } } "
                  "finally { Remove-Item -LiteralPath $lock.Path }")
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                             text=True, check=True, env=child_env(prod.temp), creationflags=NO_WINDOW).stdout
        assert ("refused: the interrupted activate -> r2 (step intent) is not finished: a rehearsal release is never "
                "materialized or activated at a root that shows production authority: the instance configuration "
                f"{prod.root / 'instance' / 'runtime.local.json'} binds the state root {prod.state.as_posix()}, "
                f"governed by the productive marker {marker}") in out, out
        assert prod.junctions() == ("r1", None) and prod.journal.read_bytes() == before
        assert not prod.release_lock.exists()

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["activate"])
    def test_a_listed_writer_blocks_the_resume_and_moves_nothing(self, prod, tool):
        prod.link("current", "r1")
        prod.write_journal(step="intent")
        before = prod.journal.read_bytes()
        with _bound_writer(prod) as writer:
            result = prod.run(ACTIVATE if tool == "activate" else SWITCH_BACK, "-Resume")
            assert writer.poll() is None, "the fence never ends a process"
        _blocked_untouched(prod, result, ("r1", None), before)
        assert f"{tool}: refused: BLOCKED: writers of this ProdRoot are running: " in result.stderr
        assert f"mcp adapter python.exe pid {writer.pid}" in result.stderr

    _FOREIGN_JOURNALS = [
        ({"target": "r9"}, ("r1", None), "orphaned activation journal {journal} (activate -> r9 at step intent): "
                                         "releases\\r9 does not exist"),
        ({"old_current": "r9"}, (None, None), "orphaned activation journal {journal} (activate -> r2 at step intent): "
                                              "releases\\r9 does not exist"),
        ({"step": "intent"}, ("r2", "r1"), "activation journal {journal} (activate -> r2 at step intent, old current "
                                           "releases\\r1) does not match the pointers (current releases\\r2, previous "
                                           "releases\\r1)"),
        ({"step": "previous_done"}, ("r1", None), "does not match the pointers (current releases\\r1, previous absent)"),
        ({"step": "current_done"}, ("r1", "r1"), "does not match the pointers (current releases\\r1, previous releases\\r1)"),
    ]
    _FOREIGN_IDS = ["target-missing", "old-current-missing", "intent-current-moved", "previous-not-repointed",
                    "current-not-repointed"]

    # Every reason on a pure resume; the other two entry points once each.
    @pytest.mark.parametrize("args,journal,pointers,named", [
        *(pytest.param((ACTIVATE, "-Resume"), *row, id=f"activate-resume-{rid}")
          for row, rid in zip(_FOREIGN_JOURNALS, _FOREIGN_IDS, strict=True)),
        pytest.param((ACTIVATE, "-Tag", "r2"), *_FOREIGN_JOURNALS[0], id="activate-target-missing"),
        pytest.param((SWITCH_BACK,), *_FOREIGN_JOURNALS[2], id="switch-back-intent-current-moved"),
    ])
    def test_a_journal_that_does_not_belong_here_is_refused_and_kept(self, prod, journal, pointers, named, args):
        """Orphaned (a release it names is gone) or contradicted by the pointers
        (no interruption of that journal leaves them so): never finished,
        never rewritten, nothing re-pointed."""
        prod.link("current", pointers[0])
        prod.link("previous", pointers[1])
        prod.write_journal(**journal)
        before = prod.journal.read_bytes()
        result = prod.run(*args)
        _blocked_untouched(prod, result, pointers, before)
        assert named.format(journal=prod.journal) in result.stderr, result.stderr
        assert "the journal is left as it is" in result.stderr

    @_on_capable_releases
    def test_inside_a_release_operation_another_cut_over_is_foreign(self, prod):
        """The flow's activate (-Commit, -ReleaseLock) finishes only its own
        cut-over: a pending journal for another target, or for its target
        whose manifest is not Tag @ Commit, is refused and kept."""
        commit_id = json.loads((prod.root / "releases" / "r2" / "release.json").read_text(encoding="utf-8"))["commit"]
        tags = {rid: json.loads((prod.root / "releases" / rid / "release.json").read_text(encoding="utf-8"))["tag"]
                for rid in ("r1", "r2")}
        lock = _flow_lock(prod)
        for journal, pointers, commit_arg, named in (
            ({"target": "r1", "old_current": None}, (None, None), commit_id,
             f"foreign activation journal {{journal}} (activate -> r1 at step intent; releases\\r1 is {tags['r1']} @ "),
            ({}, ("r1", None), "e" * 40,
             f"foreign activation journal {{journal}} (activate -> r2 at step intent; releases\\r2 is {tags['r2']} @ "),
        ):
            prod.link("current", pointers[0])
            prod.write_journal(**journal)
            before = prod.journal.read_bytes()
            result = prod.run(ACTIVATE, "-Tag", "r2", "-Commit", commit_arg, "-ReleaseLock", "f" * 32)
            assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
            assert named.format(journal=prod.journal) in result.stderr, result.stderr
            assert "never finishes another's cut-over" in result.stderr
            assert prod.junctions() == pointers and prod.journal.read_bytes() == before
            assert prod.release_lock.read_bytes() == lock, "a handed-over lock belongs to the flow"


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestEmergencyProof:
    """After a failed attempt of r2 whose own probes cannot
    run, switch-back (r2's own copy, as the way back runs it) proves the
    fence's facts from the attempt's binding with PowerShell and OS reads,
    or refuses. Prod level, no flow run: the attempt's disk state is written
    as the flow leaves it (`_failed_attempt`)."""

    @_on_capable_releases(current="r2")
    @pytest.mark.parametrize("interpreter", [
        pytest.param(True, id="probes-broken"),
        # BL-203: the machine file reaches the probe with no Python of r2 at all.
        pytest.param(False, id="interpreter-removed"),
    ])
    def test_a_quiet_host_switches_back_on_the_emergency_proof(self, prod, interpreter):
        receipt = _failed_attempt(prod)
        r2 = prod.root / "releases" / "r2"
        if not interpreter:
            (r2 / ".venv" / "Scripts" / "python.exe").unlink()
        result = _switch_back_from(prod)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert prod.probe_calls() == [f"probe {prod.observer_port} root={r2} config={prod.machine_file}"]
        out = result.stdout
        why = (f"BLOCKED: the port/lock proof failed on {r2} (exit 1)" if interpreter else
               f"the release tools need their root's interpreter: {r2 / '.venv' / 'Scripts' / 'python.exe'} is missing")
        assert f"[fence] the probes of releases\\r2 did not run: {why}" in out
        assert f"[fence] emergency proof: the failed attempt of releases\\r2, from its receipt {receipt}" in out
        assert (f"[fence] emergency proof (receipt {receipt}): no listener on {len(SERVICES)} bound port(s) "
                f"({', '.join(sorted(prod.ports))}); lifecycle lock absent; no process of releases\\r2 or current; "
                "no writer") in out
        r1 = json.loads((prod.root / "releases" / "r1" / "release.json").read_text(encoding="utf-8"))
        assert f"[verify] release r1 intact ({r1['tag']} @ {r1['commit']})" in out
        assert "[fence] services stopped" not in out
        assert prod.junctions() == ("r1", "r2")
        doc = prod.journal_doc()
        assert (doc["op"], doc["target"], doc["old_current"], doc["step"]) == ("switch-back", "r1", "r2", "done")
        assert not prod.release_lock.exists()

    def _refused(self, prod, result, named: str) -> None:
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"switch-back: refused: {named}" in result.stderr, result.stdout + result.stderr
        assert prod.junctions() == ("r2", "r1")
        doc = prod.journal_doc()
        assert (doc["op"], doc["target"], doc["step"]) == ("activate", "r2", "done")
        assert not prod.release_lock.exists()

    @staticmethod
    @contextmanager
    def _fact(prod, case: str):
        """One fact the emergency proof must not clear, held while switch-back
        runs. Yields (seam, the refusal it names, further stderr texts)."""
        r2 = prod.root / "releases" / "r2"
        if case == "listener-on-a-bound-port":
            port = prod.ports["router"]
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", port))
                listener.listen()
                yield "", f"services are running: listener on port {port} (pid {os.getpid()})", ()
        elif case == "process-of-the-failed-release":
            base = Path(sys.base_prefix) / "python.exe"
            child = subprocess.Popen([str(base), "-I", "-c", "import time; time.sleep(120)", str(r2 / "os_organism")],
                                     creationflags=NO_WINDOW)
            try:
                yield "", "BLOCKED: processes of releases\\r2 are running: ", (f"python.exe pid {child.pid}",)
            finally:
                child.kill()
                child.wait(timeout=30)
        elif case == "store-held":
            db = _store_root(prod, "r2") / "registry" / "registry.db"
            with _held(db):
                yield "", f"BLOCKED: not provably free: {db} HELD", ()
        elif case == "process-table-throws":
            yield ("function global:Get-CimInstance { throw 'Access denied (seam)' }",
                   "BLOCKED: the process table cannot be read (Access denied (seam))", ())
        elif case == "lifecycle-lock-held":
            write(prod.lock, json.dumps({"pid": os.getpid(), "run_id": "campaign:live", "started_at": "x"}))
            yield "", f"a lifecycle lock is held (held by live pid {os.getpid()}): {prod.lock}", ()
        elif case == "process-unreadable":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], creationflags=NO_WINDOW)
            try:
                table = _ps_table({"ProcessId": child.pid, "Name": "python.exe"})
                yield (f"function global:Get-CimInstance {{ {table} }}",
                       f"BLOCKED: processes that cannot be read cannot be cleared: python.exe pid {child.pid}; "
                       "this tool never ends a process", ())
            finally:
                child.kill()
                child.wait(timeout=30)
        else:
            yield ("function global:Get-NetTCPConnection { throw 'listener table denied (seam)' }",
                   "BLOCKED: the emergency proof cannot observe: the TCP listener table cannot be read "
                   "(listener table denied (seam))", ())

    @_on_capable_releases(current="r2")
    @pytest.mark.parametrize("case", [
        "listener-on-a-bound-port", "process-of-the-failed-release", "store-held", "process-table-throws",
        "lifecycle-lock-held", "process-unreadable", "listener-table-unreadable"])
    def test_what_the_emergency_proof_cannot_clear_refuses(self, prod, case):
        """Each fact the emergency proof sees or cannot clear refuses the
        switch-back, one row each: a listener on a bound port; a live process
        naming the failed release; a held store; a process table that cannot
        be read (seam: Get-CimInstance throws, as an access failure does);
        the bound lifecycle lock held by a live pid; a live python whose
        command line cannot be read (seam: the process table reports it
        without one, as CIM does for another user's process) still unreadable
        after the three re-asks; a TCP listener table that cannot be read
        (seam: Get-NetTCPConnection throws, as an access failure does)."""
        _failed_attempt(prod)
        with self._fact(prod, case) as (seam, named, stderr):
            result = _switch_back_from(prod, seam=seam)
        self._refused(prod, result, named)
        for text in stderr:
            assert text in result.stderr, text
        # The header line, and the absent summary line, for the rows known to print them so.
        if case not in ("process-of-the-failed-release", "store-held", "process-table-throws"):
            assert "[fence] emergency proof: the failed attempt of releases\\r2" in result.stdout
        if case in ("lifecycle-lock-held", "process-unreadable", "listener-table-unreadable"):
            assert "[fence] emergency proof (receipt" not in result.stdout

    @_on_capable_releases(current="r2")
    def test_a_target_its_own_interpreter_cannot_read_is_refused(self, prod):
        """The failed release's interpreter is gone, so the target's manifest
        was not read on it either; the second way reads it on the target's
        own interpreter, whose manifest reader does not answer: refused."""
        _failed_attempt(prod)
        r1 = prod.root / "releases" / "r1"
        (prod.root / "releases" / "r2" / ".venv" / "Scripts" / "python.exe").unlink()
        _break_manifest_reader(r1)
        result = _switch_back_from(prod)
        self._refused(prod, result, f"release r1 cannot be verified on its own interpreter: the manifest reader "
                                    f"failed on {r1} (exit 1)")
        assert "[fence] emergency proof: the failed attempt of releases\\r2" in result.stdout
        assert "[verify] release r1 intact" not in result.stdout

    @pytest.mark.parametrize("attempt,named", [
        ({"receipt": False}, "no receipt in "),
        ({"phase": "SNAPSHOTTED"}, "is at phase SNAPSHOTTED, not SWITCHED or later"),
        ({"terminal": "PASS"}, "ended PASS, not FAILED_AFTER_STOP or INCOMPLETE"),
        ({"bound": None}, "holds 0 binding(s) 'candidate probes before the stop', not exactly one"),
        ({"bound": "r1"}, "the binding is for release 'r1', not r2"),
    ], ids=["no-receipt", "before-switched", "terminal-pass", "binding-missing", "binding-of-another-release"])
    @_on_capable_releases(current="r2")
    def test_an_attempt_that_is_not_qualified_keeps_todays_refusal(self, prod, attempt, named):
        _failed_attempt(prod, **attempt)
        result = _switch_back_from(prod)
        r2 = prod.root / "releases" / "r2"
        self._refused(prod, result, f"BLOCKED: the port/lock proof failed on {r2} (exit 1) (no emergency proof: ")
        assert named in result.stderr
        assert "[fence] emergency proof" not in result.stdout

    @_on_capable_releases(current="r2")
    def test_probes_that_run_and_report_a_listener_never_reach_the_emergency_proof(self, prod):
        _failed_attempt(prod)
        probes = prod.root / "releases" / "r2" / "os_organism" / "EC" / "bootstrap" / "probes.py"
        write(probes, probes.read_text(encoding="utf-8").replace(_BROKEN_PROBES, ""))
        port = prod.ports["router"]
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
            listener.listen()
            result = _switch_back_from(prod)
        self._refused(prod, result, f"services are running: listener on port {port} (pid {os.getpid()})")
        assert "emergency" not in result.stdout + result.stderr


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestFailedReleaseGuard:
    """With the newest release's tools: a release a receipt proves
    failed is never made current again by a new cut-over, and a receipt that
    cannot be read refuses a new cut-over -- except the return from a
    completed activation, which its journal proves."""

    @staticmethod
    def _after_way_back(prod: Prod) -> Path:
        """The pointers and journal a way back leaves (current r1, previous
        the failed r2, journal switch-back done) and r2's failed receipt."""
        prod.link("current", "r1")
        prod.link("previous", "r2")
        prod.write_journal(op="switch-back", target="r1", old_current="r2", step="done")
        return _attempt_receipt(prod, "r2", "STARTED", "FAILED_AFTER_STOP")

    @staticmethod
    def _untouched(prod: Prod, result, journal: bytes, pointers, named: str) -> None:
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert named in result.stderr, result.stdout + result.stderr
        assert prod.junctions() == pointers and prod.journal.read_bytes() == journal
        assert not prod.release_lock.exists()

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["switch-back", "activate"])
    def test_a_failed_release_is_never_made_current_again(self, prod, tool):
        receipt = self._after_way_back(prod)
        journal = prod.journal.read_bytes()
        result = prod.run(SWITCH_BACK) if tool == "switch-back" else prod.activate("r2")
        self._untouched(prod, result, journal, ("r1", "r2"),
                        f"refused: release r2 is a failed release attempt: its receipt {receipt} ended "
                        "FAILED_AFTER_STOP after the cut-over (phase STARTED); a failed release is never made "
                        "current again; release a new tag instead")

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["switch-back", "activate"])
    def test_an_unreadable_receipt_refuses_a_cut_over_it_cannot_judge(self, prod, tool):
        """After a way back the journal is a switch-back, not an activation:
        no exception carries the failed release back in."""
        prod.link("current", "r1")
        prod.link("previous", "r2")
        prod.write_journal(op="switch-back", target="r1", old_current="r2", step="done")
        bad = _unreadable_receipt(prod)
        journal = prod.journal.read_bytes()
        result = prod.run(SWITCH_BACK) if tool == "switch-back" else prod.activate("r2")
        self._untouched(prod, result, journal, ("r1", "r2"),
                        f"refused: the receipt {bad} cannot be read; whether release r2 failed cannot be judged, "
                        "so it is not made current")

    @_on_capable_releases(current="r2")
    @pytest.mark.parametrize("check", ["guard", "emergency-proof"])
    def test_records_that_cannot_be_read_are_no_receipts(self, prod, check):
        """A cut-over record and a thaw record that cannot be read sit in
        release-ops beside the receipts: neither blocks the failed-release
        guard nor the emergency proof, which read receipts only."""
        records = [prod.root / "release-ops" / f"{kind}-20261118T000000Z-{kind}-0a1b2c3d.json"
                   for kind in ("cutover", "thaw")]
        if check == "guard":
            receipt = self._after_way_back(prod)
            for record in records:
                write(record, "{ cut off")
            journal = prod.journal.read_bytes()
            result = prod.run(SWITCH_BACK)
            self._untouched(prod, result, journal, ("r1", "r2"),
                            f"refused: release r2 is a failed release attempt: its receipt {receipt} ended "
                            "FAILED_AFTER_STOP after the cut-over (phase STARTED)")
            assert "cannot be read" not in result.stderr
            return
        receipt = _failed_attempt(prod)
        for record in records:
            write(record, "{ cut off")
        (prod.root / "releases" / "r2" / ".venv" / "Scripts" / "python.exe").unlink()
        result = _switch_back_from(prod)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"[fence] emergency proof: the failed attempt of releases\\r2, from its receipt {receipt}" in result.stdout
        assert prod.junctions() == ("r1", "r2")

    @_on_capable_releases(current="r2")
    @pytest.mark.parametrize("receipt", ["unreadable", "pass", "before-switched"])
    def test_the_return_from_a_completed_activation_still_switches(self, prod, receipt):
        """current r2 activated from r1 (journal activate done): with a
        receipt that cannot be read the journal proves the return; after a
        PASS of r2 (a back-out) and beside a receipt of r1 frozen before
        SWITCHED nothing is proven failed."""
        prod.link("current", "r2")
        prod.link("previous", "r1")
        prod.write_journal(op="activate", target="r2", old_current="r1", step="done")
        if receipt == "unreadable":
            _unreadable_receipt(prod)
        elif receipt == "pass":
            _attempt_receipt(prod, "r2", "VERIFIED", "PASS")
        else:
            _attempt_receipt(prod, "r1", "SNAPSHOTTED", "FAILED_AFTER_STOP")
        result = prod.run(SWITCH_BACK)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert prod.junctions() == ("r1", "r2")
        assert ("[guard] 1 receipt(s) cannot be read; this is the return from the completed activation r1 -> r2"
                in result.stdout) == (receipt == "unreadable")

    @_on_capable_releases
    def test_a_pending_journal_resumes_beside_an_unreadable_receipt(self, prod):
        prod.link("current", "r1")
        prod.write_journal(op="activate", target="r2", old_current="r1", step="intent")
        _unreadable_receipt(prod)
        result = prod.run(ACTIVATE, "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert prod.junctions() == ("r2", "r1") and prod.journal_doc()["step"] == "done"


# --------------------------------------------------------------------------- #
# Refusals: exit 2, nothing re-pointed, no journal written
# --------------------------------------------------------------------------- #


# The faults that refuse a release before its stop. Each sets up one fault
# and returns (candidate, seam table or None, values the row's texts name).
def _preview_blocks(prod: Prod, store, prepared) -> tuple[Path, str | None, dict]:
    """Production runs a registry migration the candidate does not ship."""
    migrations = prod.root / "releases" / "r1" / "os_organism" / "EC" / "registry" / "migrations"
    newest = max(int(path.name[:3]) for path in migrations.glob("[0-9][0-9][0-9]_*.sql"))
    write(migrations / f"{newest + 1:03d}_only_in_production.sql", "SELECT 1;\n")
    return _candidate(prod, store, prepared), None, {"newest": newest, "next": newest + 1}


def _probes_fault(fault: str):
    """The candidate's own bootstrap probes made unable to answer."""
    def setup(prod: Prod, store, prepared) -> tuple[Path, str | None, dict]:
        candidate = _candidate(prod, store, prepared)
        probes = candidate / "os_organism" / "EC" / "bootstrap" / "probes.py"
        write(probes, probes.read_text(encoding="utf-8") + fault)
        return candidate, None, {}
    return setup


def _listener_table_denied(prod: Prod, store, prepared) -> tuple[Path, str | None, dict]:
    """The emergency proof's listener table cannot be read (seam)."""
    return _candidate(prod, store, prepared), _IDLE_TABLE, {}


def _earlier_attempt_failed(prod: Prod, store, prepared) -> tuple[Path, str | None, dict]:
    """An earlier attempt of v2.0.0 ended FAILED_AFTER_STOP."""
    candidate = _candidate(prod, store, prepared)
    return candidate, None, {"earlier": _attempt_receipt(prod, "v2.0.0", "STARTED", "FAILED_AFTER_STOP")}


def _outgoing_manifest_unreadable(prod: Prod, store, prepared) -> tuple[Path, str | None, dict]:
    """The outgoing r1's manifest reader, the emergency proof's future
    target read on its own interpreter, does not answer."""
    candidate = _candidate(prod, store, prepared)
    _break_manifest_reader(prod.root / "releases" / "r1")
    return candidate, None, {"outgoing": prod.root / "releases" / "r1"}


_ANSWERED = "[probes] releases\\v2.0.0 answers its fence probes"
_BEFORE_THE_STOP = [
    pytest.param(
        _preview_blocks, "",
        "release: refused: the candidate's release-preview blocks this release (", "PREPARED",
        ("    | release-preview | BLOCK | registry | CODE_OLDER_THAN_PRODUCTION: candidate v{newest}, outgoing v{next}",
         "    services   NOT_RUN (not stopped by this run)"),
        ("[PREVIEWED]",), {"release preview": 1}, id="preview-blocks"),
    pytest.param(
        _probes_fault(_BROKEN_PROBES), "",
        "release: refused: the candidate's probe the port/lock proof did not answer: BLOCKED: "
        "the port/lock proof failed on {candidate} (exit 1); nothing was stopped", "PREVIEWED",
        ("[PREVIEWED]",), ("[probes] ",), {"candidate probes before the stop": None}, id="probe-cannot-run"),
    pytest.param(
        _probes_fault('\n_NETSTAT_ARGV = ("os-organism-no-such-netstat",)\n'), "",
        "release: refused: the candidate's probe the port/lock proof could not observe the ports "
        "(probe: the TCP table (netstat) could not be run: FileNotFoundError", "PREVIEWED",
        ("[PREVIEWED]",), ("[probes] ",), {"candidate probes before the stop": None},
        id="port-observation-not-made"),
    pytest.param(
        _listener_table_denied, "function Get-NetTCPConnection { throw 'listener table denied (seam)' };",
        "release: refused: the emergency proof cannot run before the stop: the TCP listener table cannot be "
        "read (listener table denied (seam)); nothing was stopped", "PREVIEWED",
        (_ANSWERED,), (), {}, id="emergency-proof-cannot-run"),
    pytest.param(
        _earlier_attempt_failed, "",
        "release: refused: release v2.0.0 is a failed release attempt: its receipt {earlier} ended "
        "FAILED_AFTER_STOP after the cut-over (phase STARTED); a failed release is never made current "
        "again; release a new tag instead; nothing was stopped", "PREVIEWED",
        (_ANSWERED,), ("[probes] the emergency proof runs",), {}, id="tag-proved-failed"),
    pytest.param(
        _outgoing_manifest_unreadable, "",
        "release: refused: the emergency proof cannot run before the stop: the manifest reader failed on "
        "{outgoing} (exit 1); nothing was stopped", "PREVIEWED",
        (_ANSWERED,), (), {}, id="outgoing-manifest-unreadable"),
]


def _without_observer_fact(release: Path) -> None:
    """`release`'s own bootstrap code without the Observer fact: an outgoing
    release older than the Observer, whose service probes name no Observer port."""
    facts = release / "os_organism" / "EC" / "bootstrap" / "facts.py"
    with facts.open("a", encoding="utf-8") as stream:
        stream.write('\nSERVICE_FACTS = tuple(fact for fact in SERVICE_FACTS if fact.identity != "epoptis")\n')


def _observer_unaware(release: Path) -> None:
    """`release` as one built before the Observer: no Observer lane command, no binary,
    no Observer fact -- its inventory recomputed, so it still verifies."""
    (release / OBSERVER_LANE_COMMAND).unlink()
    shutil.rmtree(release / "os_organism" / "Epoptis" / "observer" / "bin")
    _without_observer_fact(release)
    _reseal_inventory(release)


def _machine_config_dir_vectors() -> tuple[tuple[str, str | None, str], ...]:
    """`MACHINE_CONFIG_DIR_VECTORS` of os_organism/config/tests/test_loader.py,
    the one vector list of the Python rule, read as a literal from that file:
    importing a test module here would add a consumer-map edge."""
    path = REPO_ROOT / "os_organism" / "config" / "tests" / "test_loader.py"
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == "MACHINE_CONFIG_DIR_VECTORS":
            return ast.literal_eval(node.value)
    raise AssertionError(f"no MACHINE_CONFIG_DIR_VECTORS in {path}")


def _unset_machine_config_dir(prod: Prod) -> None:
    """F203-02: the scratch instance without paths.machine_config_dir (Prod
    sets one by default)."""
    _edit_json(prod.root, ("instance", "runtime.local.json"), lambda doc: doc["paths"].pop("machine_config_dir"))


@contextmanager
def _listening(port: int):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
        listener.listen()
        yield


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestObserverAbsenceProof:
    """No pointer moves unless the
    instance's Observer is proven absent -- the `probe` of the lane command of
    the checkout the tool runs from answers "not running" for the Observer
    port (Caddy + 820) AND nothing listens on that port. The proof is
    read-only: activate and switch-back still stop nothing. Older
    targets pass the same fence. The stand-in lane command answers as
    the case sets it (`Prod.observer`), and records the port it was asked.

    Failure mechanism guarded: an Observer that runs without its listener is
    invisible to every port check, and an outgoing release older than the
    Observer names no Observer port at all; either way the pointer would
    move under a live Observer holding the old release's binary and its
    collectors."""

    @pytest.mark.parametrize("tool", ["activate", "switch-back"])
    @pytest.mark.parametrize("answer,named", [
        ("running", "is running: [probe] instance=stand-in port={port} running: as the test set it; "
                    "this tool never stops it (os stop ends it)"),
        ("cannot-tell", "cannot be proven absent, the probe cannot tell: [probe] instance=stand-in "
                        "port={port} cannot-tell"),
        ("refused", "cannot be proven absent, the lane command refused: [BLOCKED] port {port}: "
                    "no instance in the stand-in machine file has this port"),
    ], ids=["running", "cannot-tell", "no-instance-entry"])
    @_on_capable_releases
    def test_anything_but_not_running_refuses_before_any_pointer_moves(self, prod, tool, answer, named):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        prod.observer(answer)
        result = prod.activate("r2") if tool == "activate" else prod.run(SWITCH_BACK)
        _blocked_untouched(prod, result, ("r1", "r2"), None)
        port = prod.observer_port
        assert (f"{tool}: refused: BLOCKED: the Observer of port {port} (the Observer fact of "
                f"{prod.root / 'releases' / 'r1'}) {named.format(port=port)}") in result.stderr
        assert prod.probe_calls() == [f"probe {port} root={prod.tools} config={prod.machine_file}"], (
            "the running tool's own lane command, given the instance's machine file")

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["activate", "switch-back"])
    def test_not_running_but_the_port_held_refuses(self, prod, tool):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        port = prod.observer_port
        with _listening(port):
            result = prod.activate("r2") if tool == "activate" else prod.run(SWITCH_BACK)
        _blocked_untouched(prod, result, ("r1", "r2"), None)
        assert f"{tool}: refused: services are running: listener on port {port} (pid {os.getpid()})" in result.stderr

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["activate", "switch-back"])
    def test_not_running_and_the_port_free_proceeds(self, prod, tool):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        result = prod.activate("r2") if tool == "activate" else prod.run(SWITCH_BACK)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert prod.junctions() == ("r2", "r1")
        port = prod.observer_port
        assert (f"[fence] Observer absent: port {port} free; [probe] instance=stand-in port={port} not-running: "
                f"as the test set it (the Observer fact of {prod.root / 'releases' / 'r1'}; probe by "
                f"{prod.tools / OBSERVER_LANE_COMMAND.replace('/', os.sep)} -Config {prod.machine_file})"
                ) in result.stdout
        assert prod.probe_calls() == [f"probe {port} root={prod.tools} config={prod.machine_file}"]

    @_on_capable_releases(current="r2")
    @pytest.mark.parametrize("tool", ["activate", "switch-back", "emergency"])
    def test_an_unset_machine_config_dir_refuses_before_the_probe(self, prod, tool):
        """F203-02. Failure mechanism: with paths.machine_config_dir unset
        nothing names the file the instance's Observer reads (the lane command
        has no default), so a probe -- against no file, or a guessed one --
        cannot prove this instance's Observer absent: the pointer must stay.
        The stand-in would answer "not running"; it must never be asked."""
        if tool == "emergency":
            journal = None
            _failed_attempt(prod)
        else:
            prod.link("current", "r2")
            prod.link("previous", "r1")
            journal = prod.journal.read_bytes() if prod.journal.exists() else None
        _unset_machine_config_dir(prod)
        if tool == "activate":
            result = prod.activate("r1")
        elif tool == "switch-back":
            result = prod.run(SWITCH_BACK)
        else:
            result = _switch_back_from(prod)
        if tool == "emergency":
            assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
            assert prod.junctions() == ("r2", "r1")
            assert not prod.release_lock.exists()
        else:
            _blocked_untouched(prod, result, ("r2", "r1"), journal)
        config = prod.root / "instance" / "runtime.local.json"
        assert (f"refused: paths.machine_config_dir is not set in {config}: the Observer cannot be proven "
                "absent; nothing was changed") in result.stderr
        assert prod.probe_calls() == [], "the lane command is never called"

    @_on_capable_releases
    def test_an_outgoing_release_without_the_observer_fact_still_has_the_port_checked(self, prod):
        """r1's code names no Observer port: the fence derives Caddy + 820
        itself, asks the probe for it, and judges its listener."""
        _without_observer_fact(prod.root / "releases" / "r1")
        prod.link("current", "r1")
        port = prod.observer_port
        with _listening(port):
            result = prod.activate("r2")
        _blocked_untouched(prod, result, ("r1", None), None)
        assert (f"activate: refused: BLOCKED: the Observer of port {port} (Caddy port + 820, derived: "
                f"{prod.root / 'releases' / 'r1'} has no Observer fact) is not running, but its port {port} "
                f"is held (pid {os.getpid()})") in result.stderr
        assert prod.probe_calls() == [f"probe {port} root={prod.tools} config={prod.machine_file}"]
        prod.observer(None)
        freed = prod.activate("r2")
        assert freed.returncode == EXIT_OK, freed.stdout + freed.stderr
        assert "Caddy port + 820, derived" in freed.stdout and prod.junctions() == ("r2", "r1")

    @_on_capable_releases(current="r2")
    def test_switch_back_to_an_observer_unaware_target_proceeds_when_absent(self, prod):
        """R2 (H17): no old-target refusal. r1 has no lane command, no binary
        and no Observer fact; the proof is the running tool's and the outgoing
        release's, so the switch back to it goes ahead."""
        _observer_unaware(prod.root / "releases" / "r1")
        prod.link("current", "r2")
        prod.link("previous", "r1")
        result = prod.run(SWITCH_BACK)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert prod.junctions() == ("r1", "r2")
        port = prod.observer_port
        assert f"[fence] Observer absent: port {port} free" in result.stdout
        assert f"(the Observer fact of {prod.root / 'releases' / 'r2'};" in result.stdout

    @_on_capable_releases(current="r2")
    def test_the_emergency_proof_refuses_a_running_observer(self, prod):
        """The emergency switch-back moves the pointer too: its proof from the
        failed attempt's binding asks the same probe (r2's own copy here)."""
        _failed_attempt(prod)
        prod.observer("running")
        result = _switch_back_from(prod)
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        port = prod.observer_port
        assert (f"switch-back: refused: BLOCKED: the Observer of port {port} (the bound Observer port) "
                f"is running: [probe] instance=stand-in port={port} running") in result.stderr
        assert prod.junctions() == ("r2", "r1")
        assert prod.probe_calls() == [f"probe {port} root={prod.root / 'releases' / 'r2'} config={prod.machine_file}"]

    def test_the_release_flow_stops_at_the_fence_when_the_observer_runs(self, prod, store, source, prepared,
                                                                         tmp_path):
        """The flow's STOP returned 0, but the Observer is still alive: the
        candidate's activate refuses before SWITCH; current stays r1."""
        candidate = _build_case(prod, store, prepared, tmp_path, stop_stub=False)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        temp.mkdir()
        (temp / OBSERVER_PROBE_ANSWER).write_text("running", encoding="utf-8")
        result = _run_flow(prod, candidate, commit_id, temp, "v2.0.0\n")
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        port = prod.observer_port
        assert f"BLOCKED: the Observer of port {port} (the Observer fact of {prod.root / 'releases' / 'r1'}) is running" in (
            result.stdout + result.stderr)
        assert "the candidate's activate.ps1 returned exit 2" in result.stderr
        assert "[SWITCHED]" not in result.stdout
        assert prod.target("current") == "r1"
        assert prod.probe_calls(temp) == [f"probe {port} root={candidate} config={prod.machine_file}"]


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestCutoverRefusals:
    @pytest.mark.parametrize("args,text", [
        pytest.param(("activate", "-Tag", "r2"), "{broken", id="activate-not-json"),
        pytest.param(("switch-back",), "[]", id="switch-back-not-an-object"),
        pytest.param(("activate", "-Resume"), '{"op": "activate"}', id="resume-keys-missing"),
        pytest.param(("activate", "-Tag", "r2"),
                     json.dumps({"op": "activate", "target": "r2", "old_current": "r1",
                                 "step": "halfway", "started_at": "", "updated_at": ""}), id="activate-unknown-step"),
    ])
    def test_an_unparsable_journal_stops_every_tool(self, prod, text, args):
        prod.link("current", "r1")
        write(prod.journal, text)
        result = prod.run(ACTIVATE if args[0] == "activate" else SWITCH_BACK, *args[1:])
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"unparsable activation journal {prod.journal}" in result.stderr
        assert prod.junctions() == ("r1", None)
        assert prod.journal.read_text(encoding="utf-8") == text

    def test_the_rehearsal_guard_reads_what_the_root_holds(self, tmp_path):
        """The rule on the shared function, every case of WO MUST 2 and every
        allowed shape, each on its own isolated root: the problem names what
        the root shows (a production manifest, a pointer, a manifest without
        the property, a productive marker -- damaged, a directory, on an
        ancestor, behind a junction -- an invalid configuration, records
        without releases), or nothing for an absent, empty or rehearsal-only
        root. Reading is all it does: every tree is unchanged."""
        named = {
            "a-production-release": "release p1 is a production release (its manifest says rehearsal: false)",
            "b-current-production": "which is not a release of this root",
            "b-current-outside-releases": "which is not a release of this root",
            "b-previous-dangling": "which does not exist",
            "b-current-not-a-junction": "exists but is not a junction",
            "c-manifest-missing": "release r3 has no readable manifest with a rehearsal property",
            "c-manifest-unreadable": "release r3 has no readable manifest with a rehearsal property",
            "c-manifest-without-rehearsal": "release r3 has no readable manifest with a rehearsal property",
            "c-rehearsal-not-a-boolean": "release r3 has no readable manifest with a rehearsal property",
            "d-marker-on-the-state-root": "state\\gepetto-productive-state-root.json",
            "d-marker-damaged": "state\\gepetto-productive-state-root.json",
            "d-marker-a-directory": "state\\gepetto-productive-state-root.json",
            "d-marker-on-an-ancestor": "state\\gepetto-productive-state-root.json",
            "d-state-root-behind-a-junction": "hall\\gepetto-productive-state-root.json",
            "d-state-root-below-a-junction": "hall\\gepetto-productive-state-root.json",
            "e-config-not-json": "runtime.local.json is not a readable JSON object",
            "e-config-not-an-object": "runtime.local.json is not a readable JSON object",
            "e-config-without-data-dir": "runtime.local.json names no absolute paths.data_dir",
            "e-data-dir-relative": "runtime.local.json names no absolute paths.data_dir",
            "f-journal-without-releases": "holds no release but carries",
            "f-handover-without-releases": "holds no release but carries",
            "f-journal-with-empty-releases": "holds no release but carries",
        }
        assert set(named) == {case for case, letter in REHEARSAL_TARGET_CASES.items() if letter}
        roots = {case: rehearsal_target_root(tmp_path / case, case) for case in REHEARSAL_TARGET_CASES}
        before = tree_state(tmp_path)
        script = f". '{COMMON}'; " + "".join(
            f"$p = Get-RehearsalTargetProblem '{root}'; '{case}|' + $(if ($p) {{ $p }} else {{ '' }}); "
            for case, root in roots.items())
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, creationflags=NO_WINDOW).stdout
        seen = dict(line.split("|", 1) for line in out.strip().splitlines())
        assert set(seen) == set(REHEARSAL_TARGET_CASES)
        for case, letter in REHEARSAL_TARGET_CASES.items():
            if letter is None:
                assert seen[case] == "", (case, seen[case])
            else:
                assert named[case] in seen[case], (case, seen[case])
        assert tree_state(tmp_path) == before

    def test_the_forwarder_of_a_release_is_chosen_from_its_verified_listing(self, tmp_path):
        """BL-205 (`Get-ForwarderName`): os.cmd exactly when release.files.sha256
        -- the file tree_digest names -- lists `bin/os.cmd` as a whole path.
        A release without it was reached only through the retired gepetto.cmd
        (WO-R-1): a refusal, never a fallback -- the release flow asks this for
        the outgoing and the candidate release before it stops anything. A
        listing that does not match tree_digest, or none, is a refusal too:
        the choice is never made by trying a forwarder."""
        listings = {
            "with-entry": f"{'1' * 64}  Gepetto/bin/gepetto.cmd\n{'2' * 64}  bin/os.cmd\n",
            "without-entry": f"{'1' * 64}  Gepetto/bin/gepetto.cmd\n",
            "only-lookalikes": f"{'2' * 64}  tools/bin/os.cmd\n{'3' * 64}  bin/os.cmd.bak\n",
        }
        cases = {}
        for case, text in listings.items():
            write(tmp_path / case / "release.files.sha256", text)
            cases[case] = (tmp_path / case, "sha256:" + sha(tmp_path / case / "release.files.sha256"))
        (tmp_path / "empty").mkdir()
        cases["digest-mismatch"] = (tmp_path / "with-entry", "sha256:" + "0" * 64)
        cases["no-listing"] = (tmp_path / "empty", "sha256:" + "0" * 64)
        script = f". '{COMMON}'; " + "".join(
            f"$r = try {{ Get-ForwarderName '{root}' @{{ tree_digest = '{digest}' }} }} "
            f"catch {{ 'REFUSED ' + $_.Exception.Message }}; '{case}|' + $r; "
            for case, (root, digest) in cases.items())
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, creationflags=NO_WINDOW).stdout
        seen = dict(line.split("|", 1) for line in out.strip().splitlines())
        unchosen = "the forwarder of that release cannot be chosen"
        retired = ("its verified listing names no bin/os.cmd; such a release was reached only through the retired "
                   "forwarder gepetto.cmd, and no forwarder these release tools serve reaches it")
        assert seen == {
            "with-entry": "os.cmd",
            "without-entry": f"REFUSED {tmp_path / 'without-entry'}: {retired}",
            "only-lookalikes": f"REFUSED {tmp_path / 'only-lookalikes'}: {retired}",
            "digest-mismatch": f"REFUSED {tmp_path / 'with-entry' / 'release.files.sha256'}: does not match "
                               f"tree_digest; {unchosen}",
            "no-listing": f"REFUSED {tmp_path / 'empty' / 'release.files.sha256'}: missing; {unchosen}",
        }

    def test_the_process_patterns_know_the_release_level_entries(self, tmp_path):
        """BL-205: an adapter started through `os.cmd mcp` or `bin\\os-mcp.cmd` is a
        writer, the os names anchored behind a separator, quote or blank, so a
        name merely ending in them is not; the old shapes still are. A path to
        `<root>\\bin\\os[-mcp].cmd` or the forwarder `<root>\\os.cmd` names that root."""
        adapter = {
            'cmd.exe /c "D:\\P\\os.cmd" mcp': True,
            "C:\\WINDOWS\\system32\\cmd.exe /c D:\\P\\os.cmd \"mcp\"": True,
            'cmd.exe /c ""D:\\P\\current\\bin\\os-mcp.cmd" "': True,
            "cmd.exe /c os-mcp.cmd": True,
            'cmd.exe /c "D:\\P\\gepetto.cmd" mcp': True,
            "cmd.exe /c D:\\P\\current\\Gepetto\\bin\\gepetto-mcp.cmd": True,
            "python.exe -P -m os_organism.EC.file_service.adapters.mcp_adapter": True,
            'cmd.exe /c "D:\\P\\chaos-mcp.cmd"': False,
            "cmd.exe /c D:\\P\\pos.cmd mcp": False,
            'cmd.exe /c "D:\\P\\os.cmd" status': False,
            "cmd.exe /c D:\\P\\current\\bin\\os.cmd start": False,
        }
        roots = {
            "cmd.exe /c D:\\P\\current\\bin\\os-mcp.cmd": "D:\\P\\current\\",
            'cmd.exe /c "D:\\P\\os.cmd" mcp': "D:\\P\\",
            "cmd.exe /c D:\\P\\current\\bin\\os.cmd start": "D:\\P\\current\\",
            "cmd.exe /c D:\\P\\current\\Gepetto\\bin\\gepetto.cmd": "D:\\P\\current\\",
            "cmd.exe /c D:\\P\\chaos.cmd": "",
        }
        data = tmp_path / "lines.json"
        write(data, json.dumps({"adapter": list(adapter), "roots": list(roots)}))
        script = (f". '{COMMON}'; $c = Get-Content -Raw -LiteralPath '{data}' | ConvertFrom-Json; "
                  "foreach ($l in $c.adapter) { 'A|' + [bool]($l -match $ADAPTER_PATTERN) }; "
                  "foreach ($l in $c.roots) { 'R|' + ((@([regex]::Matches($l, $ROOT_PATTERN) | "
                  "ForEach-Object { $_.Groups['root'].Value })) -join ';') }")
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, creationflags=NO_WINDOW).stdout
        lines = out.splitlines()
        assert [line.split("|", 1)[1] == "True" for line in lines if line.startswith("A|")] == list(adapter.values())
        assert [line.split("|", 1)[1] for line in lines if line.startswith("R|")] == list(roots.values())

    @pytest.mark.parametrize("args", [
        pytest.param((ACTIVATE, "-Tag", "r1"), id="activate"),
        pytest.param((ACTIVATE, "-Resume"), id="resume"),
        pytest.param((ACTIVATE, "-Tag", "r1", "-AdoptFrom", "{tmp}"), id="adopt"),
        pytest.param((SWITCH_BACK,), id="switch-back"),
    ])
    @pytest.mark.parametrize("given", [None, "", "no-such-rel\\prod"], ids=["missing", "empty", "relative"])
    def test_no_absolute_prod_root_is_refused_with_one_line(self, tmp_path, args, given):
        """There is no default root: without an absolute `-ProdRoot` every
        parameter set refuses with one line, no prompt (-NonInteractive), and
        nothing is created -- under the scratch tree or at the relative
        spelling."""
        temp = tmp_path / "temp"
        temp.mkdir()
        before = tree_state(tmp_path)
        script, *rest = (str(tmp_path / "no-adopt-root") if arg == "{tmp}" else arg for arg in args)
        result = run_script(script, temp, *rest, *(() if given is None else ("-ProdRoot", given)))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        tool = "activate" if script == ACTIVATE else "switch-back"
        assert result.stderr.strip().splitlines() == [
            f"{tool}: refused: -ProdRoot is required and must be an absolute path: the release tools have "
            f"no default root (given: '{given or ''}'); nothing was changed"]
        assert tree_state(tmp_path) == before
        assert not Path("no-such-rel").exists()

    @pytest.mark.parametrize("case", ["a-production-release", "b-current-production", "c-manifest-missing",
                                      "d-state-root-behind-a-junction", "e-config-not-json"])
    @pytest.mark.parametrize("tool", ["activate", "switch-back", "resume"])
    def test_a_rehearsal_is_refused_before_the_lock(self, tmp_path, case, tool):
        """WO MUST 2 at the tools, one representative per case (the shared rule
        holds every variant): activate of the rehearsal r1, switch-back to the
        rehearsal `previous` r2, and the resume of a journal targeting r1 are
        refused with one line before the release lock, the journal or any
        pointer is touched; the isolated root, its state root and every alias
        are unchanged, listing and bytes."""
        root = rehearsal_target_root(tmp_path / "case", case)
        if tool == "resume":
            write(root / "activation.json", json.dumps({
                "op": "activate", "target": "r1", "old_current": "r2", "step": "intent",
                "started_at": "2026-10-13T00:00:00.000Z", "updated_at": "2026-10-13T00:00:00.000Z"}))
        before = tree_state(tmp_path / "case")
        args = {"activate": (ACTIVATE, "-Tag", "r1"), "switch-back": (SWITCH_BACK,),
                "resume": (ACTIVATE, "-Resume")}[tool]
        result = run_script(args[0], tmp_path / "temp", *args[1:], "-ProdRoot", str(root))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        lines = result.stderr.strip().splitlines()
        name = "switch-back" if tool == "switch-back" else "activate"
        assert len(lines) == 1, result.stderr
        assert lines[0].startswith(f"{name}: refused: a rehearsal release is never materialized or activated at a "
                                   "root that shows production authority: "), lines[0]
        assert lines[0].endswith("; nothing was changed")
        assert tree_state(tmp_path / "case") == before
        assert not (root / "release.lock").exists()

    @pytest.mark.parametrize("tool,step,target,guarded", [
        pytest.param("switch-back", "intent", "p1", True, id="switch-back-pending"),
        pytest.param("switch-back", "done", "p1", False, id="switch-back-done"),
        pytest.param("resume", "intent", "p1", False, id="resume-pending"),
        pytest.param("activate", "done", "p1", False, id="activate-done"),
        pytest.param("activate", "done", "r2", False, id="activate-done-rehearsal-target"),
    ])
    def test_the_journal_names_a_rehearsal_only_while_it_is_pending(self, tmp_path, tool, step, target, guarded):
        """A root holding the production release p1 and the rehearsals r1/r2
        (no pointer), with a journal <target> <- r1: while it is pending, switch-back
        would make r1 current after finishing it and is refused before the
        lock; a resume only makes the production p1 current, and a finished
        journal names nothing to come, so neither is the rehearsal guard's
        to refuse, even when it names the rehearsal r2 -- the normal direction
        stays as it was (WO MUST 3)."""
        root = rehearsal_target_root(tmp_path / "case", "a-production-release")
        os.rmdir(root / "previous")
        write(root / "activation.json", json.dumps({
            "op": "activate", "target": target, "old_current": "r1", "step": step,
            "started_at": "2026-10-13T00:00:00.000Z", "updated_at": "2026-10-13T00:00:00.000Z"}))
        before = tree_state(tmp_path / "case")
        args = {"switch-back": (SWITCH_BACK,), "resume": (ACTIVATE, "-Resume"),
                "activate": (ACTIVATE, "-Tag", "p1")}[tool]
        result = run_script(args[0], tmp_path / "temp", *args[1:], "-ProdRoot", str(root))
        refusal = "a rehearsal release is never materialized or activated at a root that shows production authority"
        assert (refusal in result.stderr) == guarded, result.stdout + result.stderr
        if guarded:
            assert result.returncode == EXIT_REFUSED and len(result.stderr.strip().splitlines()) == 1
            assert tree_state(tmp_path / "case") == before

    def test_the_verified_manifest_is_guarded_under_the_lock(self, prod):
        """The second check, on the verified manifest: `Assert-CutoverPreconditions`
        refuses the rehearsal r2 at a root whose instance binds a marked state
        root, and allows it once the marker is gone -- the check every
        activate, switch-back (the emergency proof's `-OwnReader` included),
        resume and adoption passes through."""
        marker = mark_state_root(prod.state)
        script = (f". '{COMMON}'; $script:Uv = (Get-Command uv).Source; foreach ($own in @($false, $true)) {{ "
                  f"try {{ [void](Assert-CutoverPreconditions '{prod.root}' 'r2' -OwnReader:$own); 'allowed' }} "
                  "catch { if (Test-Refused $_) { 'refused: ' + $_.Exception.Message } else { throw } } }")
        prod.temp.mkdir(exist_ok=True)

        def ask() -> list[str]:
            """The verdict lines; the allowed path also prints its [verify] lines."""
            out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                                 text=True, check=True, env=child_env(prod.temp), creationflags=NO_WINDOW).stdout
            return [line for line in out.splitlines() if line == "allowed" or line.startswith("refused: ")]

        refused = ask()
        assert len(refused) == 2 and all(
            line.startswith("refused: a rehearsal release is never materialized or activated at a root that shows "
                            "production authority: ") and str(marker) in line for line in refused), refused
        marker.unlink()
        assert ask() == ["allowed", "allowed"]

    # "Gepetto": a layout-table package the fixture release does not carry.
    @pytest.mark.parametrize("package", ["Other", "Gepetto"])
    def test_an_unknown_or_contradicting_layout_is_refused_under_the_lock(self, prod, package):
        """BL-205 WO-2-B2: the target layout is the verified manifest's own. A
        v2 manifest naming a package outside the layout table, or one the
        release does not carry (its listing has no `<package>/__init__.py`), is
        refused by the strict reader and by the emergency proof's own-reader
        path alike; nothing is changed."""
        _rewrite_manifest(prod.root / "releases" / "r2", schema_version=2, package=package)
        script = (f". '{COMMON}'; $script:Uv = (Get-Command uv).Source; foreach ($own in @($false, $true)) {{ "
                  f"try {{ [void](Assert-CutoverPreconditions '{prod.root}' 'r2' -OwnReader:$own); 'allowed' }} "
                  "catch { if (Test-Refused $_) { 'refused: ' + $_.Exception.Message } "
                  "else { 'failed: ' + $_.Exception.Message } } }")
        prod.temp.mkdir(exist_ok=True)
        before = tree_state(prod.root)
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                             text=True, env=child_env(prod.temp), creationflags=NO_WINDOW)
        verdicts = [line for line in out.stdout.splitlines() if line.startswith(("allowed", "refused: ", "failed: "))]
        assert len(verdicts) == 2 and all(line.startswith("refused: ") for line in verdicts), out.stdout + out.stderr
        assert all("r2" in line for line in verdicts), verdicts
        assert tree_state(prod.root) == before

    def test_the_production_rule_reads_what_the_root_holds(self, tmp_path):
        """WO-3-E MUST 1 on the shared function: every refusing shape names
        what the root shows -- a rehearsal release, a pointer naming one, a
        release that cannot be classified at a root without production
        evidence (a damaged marker, one on an ancestor only, a marker behind an
        unreadable instance configuration are no evidence) -- and every
        allowed shape, the damaged production root included, answers nothing.
        The WO-3-D rehearsal roots are judged too: each that holds a rehearsal
        release refuses. Reading is all it does: every tree is unchanged."""
        named = {"a": "is a rehearsal release (its manifest says rehearsal: true)",
                 "b": "names a rehearsal release (the manifest behind it says rehearsal: true)",
                 "c": "and the root shows no production evidence"}
        reason = {"c-release-a-file": "is not a plain release directory",
                  "c-release-a-junction": "is not a plain release directory",
                  "c-releases-a-file": "releases is not a plain directory",
                  "c-releases-a-junction": "releases is not a plain directory (a reparse point)",
                  **dict.fromkeys(("c-current-dangling", "c-current-outside-the-root", "c-previous-a-folder"),
                                  "is not a junction to a release of this root with a readable manifest carrying "
                                  "a boolean rehearsal")}
        roots = {case: production_target_root(tmp_path / "p" / case, case) for case in PRODUCTION_TARGET_CASES}
        expected = dict(PRODUCTION_TARGET_CASES)
        for case in REHEARSAL_TARGET_CASES:
            roots[f"wo3d-{case}"] = root = rehearsal_target_root(tmp_path / "r" / case, case)
            expected[f"wo3d-{case}"] = "a" if (root / "releases" / "r1").is_dir() else None
        before = tree_state(tmp_path)
        script = f". '{COMMON}'; " + "".join(
            f"$p = Get-ProductionTargetProblem '{root}'; '{case}|' + $(if ($p) {{ $p }} else {{ '' }}); "
            for case, root in roots.items())
        out = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, check=True, creationflags=NO_WINDOW).stdout
        seen = dict(line.split("|", 1) for line in out.strip().splitlines())
        assert set(seen) == set(expected)
        for case, letter in expected.items():
            if letter is None:
                assert seen[case] == "", (case, seen[case])
            else:
                assert named[letter] in seen[case], (case, seen[case])
                if letter == "c":
                    assert reason.get(case, "has no readable manifest with a boolean rehearsal property") in seen[case]
        assert tree_state(tmp_path) == before

    @pytest.mark.parametrize("case,variant", [
        *((case, "standalone") for case, letter in PRODUCTION_TARGET_CASES.items() if letter),
        *((case, variant) for case in ("a-rehearsal-beside-production", "b-current-rehearsal", "c-marker-damaged")
          for variant in ("pending-journal", "release-flow")),
        ("c-manifest-missing", "target-vouches"),
        ("c-manifest-missing", "target-vouches-other-case"),
    ])
    def test_a_new_production_cutover_is_refused_before_the_lock(self, tmp_path, case, variant):
        """WO-3-E MUST 2/4 at activate: a production target (p2, or the absent
        p9 -- no manifest saying rehearsal: true) at a root showing a, b or c
        is refused with one line before the release lock and before the
        implicit resume: a pending journal stays as it is, for an explicit
        -Resume; inside the release flow (its lock token) too. A target whose
        own manifest says rehearsal: false is no evidence for an
        unclassifiable root, however -Tag spells its name. A foreign
        release.lock stands in the root: a refusal after the lock would name
        it instead. The isolated root, its state root and everything beside
        it are unchanged."""
        root = production_target_root(tmp_path / "case", case)
        if variant.startswith("target-vouches"):
            write(root / "releases" / "p9" / "release.json", json.dumps({"schema": 1, "rehearsal": False}))
        target = "p2" if (root / "releases" / "p2").is_dir() else "p9"
        if variant == "target-vouches-other-case":
            target = "P9"
        write(root / "release.lock", "held by another run\n")
        extra = ("-ReleaseLock", "a-flow-token") if variant == "release-flow" else ()
        if variant == "pending-journal":
            write(root / "activation.json", json.dumps({
                "op": "activate", "target": target, "old_current": "p1", "step": "intent",
                "started_at": "2026-10-13T00:00:00.000Z", "updated_at": "2026-10-13T00:00:00.000Z"}))
        before = tree_state(tmp_path / "case")
        result = run_script(ACTIVATE, tmp_path / "temp", "-Tag", target, *extra, "-ProdRoot", str(root))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        lines = result.stderr.strip().splitlines()
        assert len(lines) == 1, result.stderr
        assert lines[0].startswith("activate: refused: a production release is never materialized or activated at a "
                                   "root that holds rehearsal releases or cannot be classified: "), lines[0]
        assert lines[0].endswith("; nothing was changed")
        assert tree_state(tmp_path / "case") == before

    def test_an_absent_prod_root_is_never_created(self, prod, tmp_path):
        """An absent ProdRoot is refused, not made: past its existence check the
        tool takes the release lock and may resume the journal, both writes."""
        absent = tmp_path / "no-prod-root"
        result = run_script(ACTIVATE, prod.temp, "-Tag", "r1", "-ProdRoot", str(absent))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"no ProdRoot at {absent}" in result.stderr
        assert not os.path.lexists(absent)

    @pytest.mark.parametrize("tamper,named", [
        (lambda rel: (rel / "os_organism" / "core.py").write_bytes(b"VALUE = 3\n"),
         "os_organism/core.py: sha256 does not match release.files.sha256"),
        (lambda rel: (rel / "os_organism" / "extra.py").write_bytes(b""),
         "os_organism/extra.py: in the release tree but not listed"),
        (lambda rel: (rel / "docs" / "with space.txt").unlink(),
         "docs/with space.txt: listed but missing"),
        (lambda rel: (rel / "os_organism" / "EC" / "caddy" / "runtime" / "caddy.exe").write_bytes(b"MZ other"),
         "os_organism/EC/caddy/runtime/caddy.exe: does not match caddy.sha256"),
    ], ids=["changed", "unlisted", "missing", "caddy"])
    @_on_capable_releases
    def test_a_tampered_release_is_refused_naming_the_path(self, prod, tamper, named):
        prod.link("current", "r1")
        tamper(prod.root / "releases" / "r2")
        result = prod.activate("r2")
        _refused_untouched(prod, result, ("r1", None))
        assert f"release r2 failed verification: {named}" in result.stderr

    @pytest.mark.parametrize("tamper,named", [
        (lambda venv: (venv / "pyvenv.cfg").write_bytes(b"home = C:\\elsewhere\n"),
         f"{ASSESSMENT}/.venv/pyvenv.cfg: sha256 does not match release.files.sha256"),
        (lambda venv: (venv / "Lib" / "site-packages" / "yaml" / "__init__.py").unlink(),
         f"{ASSESSMENT}/.venv/Lib/site-packages/yaml/__init__.py: listed but missing"),
        (lambda venv: (venv / "Lib" / "site-packages" / "planted.py").write_bytes(b""),
         f"{ASSESSMENT}/.venv/Lib/site-packages/planted.py: in the release tree but not listed"),
    ], ids=["changed", "missing", "unlisted"])
    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["activate"])
    def test_a_tampered_assessment_venv_is_refused_naming_the_path(self, prod, tool, tamper, named):
        """The nested venv has no digest of its own: the tree listing is what guards it."""
        prod.link("current", "r1")
        if tool == "switch-back":
            prod.link("previous", "r2")
        tamper(prod.root / "releases" / "r2" / ASSESSMENT / ".venv")
        result = prod.activate("r2") if tool == "activate" else prod.run(SWITCH_BACK)
        _refused_untouched(prod, result, ("r1", "r2" if tool == "switch-back" else None))
        assert f"release r2 failed verification: {named}" in result.stderr

    @_on_capable_releases
    def test_switch_back_without_a_previous_release_is_refused(self, prod):
        prod.link("current", "r1")
        result = prod.run(SWITCH_BACK)
        _refused_untouched(prod, result, ("r1", None))
        assert "there is no previous release to switch back to" in result.stderr

    @_on_capable_releases
    def test_the_current_release_is_not_activated_again(self, prod):
        prod.link("current", "r1")
        result = prod.activate("r1")
        _refused_untouched(prod, result, ("r1", None))
        assert "release r1 is already current" in result.stderr

    @_on_capable_releases
    def test_a_missing_instance_configuration_is_refused(self, prod):
        """Without the instance configuration the state root cannot be
        resolved: the target's stores cannot be found, refused naming the
        file before the fence."""
        config = prod.root / "instance" / "runtime.local.json"
        config.unlink()
        prod.link("current", "r1")
        prod.link("previous", "r2")
        result = prod.activate("r2")
        _refused_untouched(prod, result, ("r1", "r2"))
        assert f"activate: refused: the state root cannot be read: {config}" in result.stderr

    @_on_capable_releases
    def test_a_listener_on_a_configured_port_is_refused(self, prod):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", prod.ports["router"]))
            listener.listen()
            result = prod.activate("r2")
        _refused_untouched(prod, result, ("r1", "r2"))
        assert f"services are running: listener on port {prod.ports['router']} (pid {os.getpid()})" in result.stderr

    @pytest.mark.parametrize("probe,fault,listen,named", [
        ("this", '_NETSTAT_ARGV = ("os-organism-no-such-netstat",)', False,
         "the port observation was not made (probe: the TCP table (netstat) could not be run: FileNotFoundError"),
        ("this", '_NETSTAT_ARGV = (sys.executable, "-c", "raise SystemExit(7)")', False,
         "the port observation was not made (probe: the TCP table (netstat) exited 7"),
        ("v1.5.0", _OLD_NETSTAT_FAULT, True, "services are running: listener on port {router} (pid {pid})"),
        ("v1.5.0", _OLD_WITNESS_FAULT, False,
         "the port observation was not made (witness: the witness TCP table (psutil) could not be read: AccessDenied"),
        ("v1.5.0", "", False, None),
    ], ids=["netstat-not-executable", "netstat-non-zero-exit", "old-probe-blind-witness-sees",
            "old-probe-witness-fails", "old-probe-quiet-passes"])
    @_on_capable_releases
    def test_a_port_observation_not_made_is_refused(self, prod, probe, fault, listen, named):
        """At the fence: the outgoing release's probe answers. Its
        netstat failing is a refusal naming it, never "no listener". A probe
        older than the signal (production's v1.5.0, read from its tag) is
        judged by the witness read: a listener its blind netstat missed still
        blocks, a witness that cannot read refuses, a quiet host passes."""
        r1 = prod.root / "releases" / "r1"
        package = "os_organism"
        if probe != "this":
            # v1.5.0 predates the rename: its probe runs in a release of the
            # Gepetto layout, as production's did (BL-205).
            as_v1_release(r1)
            package = "Gepetto"
        bootstrap = r1 / package / "EC" / "bootstrap"
        if probe != "this":
            # The fence loads EC.bootstrap (probes, facts, observations, ports)
            # and EC.mainhost_lifecycle.guard from the outgoing release's own
            # root, so in a real cut-over they are always of one release: r1
            # carries both packages of the tag, never a mix with this tree's.
            for owner in ("bootstrap", "mainhost_lifecycle"):
                listing = subprocess.run(
                    [GIT, "-C", str(REPO_ROOT), "ls-tree", "--name-only", probe, f"Gepetto/EC/{owner}/"],
                    capture_output=True, check=True, text=True, creationflags=NO_WINDOW).stdout.split()
                for path in [p for p in listing if p.endswith(".py")]:
                    write(r1 / path, subprocess.run(
                        [GIT, "-C", str(REPO_ROOT), "show", f"{probe}:{path}"],
                        capture_output=True, check=True, creationflags=NO_WINDOW).stdout)
        if fault:
            write(bootstrap / "probes.py", (bootstrap / "probes.py").read_text(encoding="utf-8") + "\n" + fault + "\n")
        prod.link("current", "r1")
        with socket.socket() as listener:
            if listen:
                listener.bind(("127.0.0.1", prod.ports["router"]))
                listener.listen()
            result = prod.activate("r2")
        if named is None:
            assert result.returncode == EXIT_OK, result.stdout + result.stderr
            assert "[fence] port observation made (by the witness)" in result.stdout
            return
        _refused_untouched(prod, result, ("r1", None))
        assert named.format(router=prod.ports["router"], pid=os.getpid()) in result.stderr

    @pytest.mark.parametrize("holder,verdict", [
        (lambda: {"pid": os.getpid(), "run_id": "campaign:live", "started_at": "x"}, "UNKNOWN"),
    ], ids=["unverifiable-live-holder"])
    @_on_capable_releases
    def test_a_held_lifecycle_lock_is_refused(self, prod, holder, verdict):
        write(prod.lock, json.dumps(holder()))
        prod.link("current", "r1")
        prod.link("previous", "r2")
        result = prod.activate("r2")
        _refused_untouched(prod, result, ("r1", "r2"))
        assert f"a lifecycle lock is held ({verdict}): {prod.lock}" in result.stderr

    @_on_capable_releases
    def test_an_interpreter_that_is_not_uv_managed_is_refused(self, prod):
        cfg = prod.root / "releases" / "r1" / ".venv" / "pyvenv.cfg"
        text = cfg.read_text(encoding="utf-8").splitlines()
        cfg.write_text("\n".join("home = C:\\Windows" if line.startswith("home") else line for line in text) + "\n",
                       encoding="utf-8")
        result = prod.activate("r1")
        _refused_untouched(prod, result, (None, None))
        assert "release r1 interpreter check failed" in result.stderr and "is not uv-managed" in result.stderr

    @_on_capable_releases
    @pytest.mark.parametrize("tool", ["activate", "switch-back"])
    def test_a_tool_tree_that_is_not_capable_is_refused_before_any_change(self, prod, tmp_path, tool):
        """Every tool tree of this code carries the capability
        file; a tool run from one without it refuses before it takes the
        lock, reads a journal or moves a pointer."""
        legacy = tmp_path / "legacy-tools"
        shutil.copytree(prod.tools, legacy)
        (legacy / _CAPABILITY).unlink()
        prod.link("current", "r1")
        prod.link("previous", "r2")
        prod.write_journal(step="previous_done")
        journal = prod.journal.read_bytes()
        script = legacy / "tools" / "release" / ("activate.ps1" if tool == "activate" else "switch-back.ps1")
        result = run_script(script, prod.temp, *(["-Tag", "r2"] if tool == "activate" else []),
                            "-ProdRoot", str(prod.root))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert (f"{tool}: refused: the tool tree {legacy} is not capable of store generations "
                f"(no tools\\release\\store-generations.v1 in it)") in result.stderr
        assert prod.junctions() == ("r1", "r2") and prod.journal.read_bytes() == journal
        assert not prod.release_lock.exists()

    @_on_capable_releases
    def test_a_missing_release_is_refused(self, prod):
        result = prod.activate("r9")
        _refused_untouched(prod, result, (None, None))
        assert "no release r9 at" in result.stderr

    # -- the fence before a new cut-over (both tools: current r1, previous r2) --

    @_on_capable_releases
    @pytest.mark.parametrize("tool,block", [("activate", "held-database"), ("switch-back", "listed-writer")],
                             ids=["activate-held-database", "switch-back-listed-writer"])
    def test_a_held_database_or_a_listed_writer_blocks_the_cutover(self, prod, block, tool):
        prod.link("current", "r1")
        prod.link("previous", "r2")
        args = (ACTIVATE, "-Tag", "r2") if tool == "activate" else (SWITCH_BACK,)
        held = _store_root(prod, "r1") / "governance" / "governance.db"   # the outgoing release's stores
        with (_held(held) if block == "held-database" else _bound_writer(prod)) as holder:
            result = prod.run(*args)
        _blocked_untouched(prod, result, ("r1", "r2"), None)
        assert "[verify] release r2 intact" in result.stdout, "the fence runs last, right before the cut-over"
        if block == "held-database":
            assert f"{tool}: refused: BLOCKED: not provably free: {held} HELD" in result.stderr
        else:
            assert f"mcp adapter python.exe pid {holder.pid}" in result.stderr
            assert "this tool never ends a process" in result.stderr

    @pytest.mark.parametrize("args", [(ACTIVATE, "-Tag", "r2"), (SWITCH_BACK, "-Resume")],
                             ids=["activate", "switch-back-resume"])
    def test_a_foreign_release_lock_refuses_every_tool_and_is_never_broken(self, prod, args):
        prod.link("current", "r1")
        prod.write_journal(step="intent")
        journal = prod.journal.read_bytes()
        write(prod.release_lock, '{"pid": 1, "tag": "v1.9.9", "host": "elsewhere", "started_at": "x"}\n')
        lock = prod.release_lock.read_bytes()
        result = prod.run(*args)
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert f"refused: a release operation holds {prod.release_lock}" in result.stderr
        assert prod.release_lock.read_bytes() == lock
        assert prod.junctions() == ("r1", None) and prod.journal.read_bytes() == journal

    @pytest.mark.parametrize("token,pid,accepted", [
        ("e" * 32, None, False),
    ], ids=["other-token"])
    @_on_capable_releases
    def test_a_handed_over_lock_must_be_this_operations(self, prod, token, pid, accepted):
        """activate -ReleaseLock takes no lock of its own: the one on disk must
        carry that token and belong to its parent (here this test process).
        (The accepted row -- the flow's own lock and its attempt's generation:
        TestAttemptTargetGeneration::test_the_attempt_s_own_valid_generation_is_activated.)"""
        prod.link("current", "r1")
        lock = _flow_lock(prod, token, pid)
        result = prod.run(ACTIVATE, "-Tag", "r2", "-ReleaseLock", "f" * 32)
        assert prod.release_lock.read_bytes() == lock, "never removed by the tool it was handed to"
        if accepted:
            assert result.returncode == EXIT_OK, result.stdout + result.stderr
            assert prod.junctions() == ("r2", "r1")
        else:
            _refused_untouched(prod, result, ("r1", None))
            assert "activate: refused: the release lock does not carry the token this activation was given" in result.stderr

    # -- the release entry: refused before any further action --------------------

    # `{src}` a valid source, `{nogit}` a directory without `.git`, `{bare}` a
    # worktree without the materializer, `{inside}` a valid one inside the
    # ProdRoot, `{absent}` nothing at all. `src` also exists relative to the
    # cwd, so the relative case proves no path is resolved against it.
    @pytest.mark.parametrize("line,named", [
        pytest.param('release "v9 x" --source "{src}"', "release tag 'v9 x' is not a safe release name",
                     id="unsafe-tag"),
        pytest.param('release v9.9.9 --source "{src}" -ProdRoot "{src}"', "unknown argument '-ProdRoot'",
                     id="prod-root-retyped"),
        pytest.param('release v9.9.9 --source "{inside}"', "source {inside} lies inside the ProdRoot",
                     id="source-inside-prod-root"),
        pytest.param("release", "no release tag given", id="no-tag", marks=pytest.mark.tier_b),
        pytest.param('release v9.9.9 --source "{nogit}"', "source {nogit} is not a git worktree root (no .git)",
                     id="not-a-worktree", marks=pytest.mark.tier_b),
    ])
    def test_a_release_line_the_entry_cannot_bind_is_refused(self, prod, store, tmp_path, line, named):
        prod.link("current", "r1")
        shutil.copyfile(store.parent / "os.cmd", prod.root / "os.cmd")
        _install_stage_stub(prod)
        paths = {
            "src": _source_worktree(tmp_path / "src"),
            "nogit": _source_worktree(tmp_path / "nogit", git_dir=False),
            "bare": _source_worktree(tmp_path / "bare", materializer=False),
            "inside": _source_worktree(prod.root / "src"),
            "absent": tmp_path / "absent",
        }
        report = tmp_path / "report.json"
        result = _forward(prod, line.format(**paths), tmp_path,
                          OS_ORGANISM_FIXTURE_REPORT=str(report), OS_ORGANISM_FIXTURE_EXIT="0")
        _refused_untouched(prod, result, ("r1", None))
        assert result.stdout == ""
        assert f"release: refused: {named.format(**paths)}" in result.stderr
        assert not report.exists(), "the next stage must not run"

    def test_a_release_without_its_next_stage_does_nothing(self, prod, store, tmp_path):
        prod.link("current", "r1")
        shutil.copyfile(store.parent / "os.cmd", prod.root / "os.cmd")
        (prod.root / "releases" / "r1" / "tools" / "release" / "release-prepare.ps1").unlink()  # an older release
        src = _source_worktree(tmp_path / "src")
        result = _forward(prod, f'release v9.9.9 --source "{src}"', tmp_path)
        _refused_untouched(prod, result, ("r1", None))
        assert result.stdout == ""
        stage = prod.root / "current" / "tools" / "release" / "release-prepare.ps1"
        assert f"release: refused: this release carries no release flow yet ({stage}); nothing was done" in result.stderr

    def test_a_current_release_without_the_entry_refuses_the_verb(self, prod, store, tmp_path):
        """The installed v1.0.x shape: the forwarder is new, the active release
        predates the verb. The forwarder refuses on its own; nothing runs."""
        prod.link("current", "r1")
        shutil.copyfile(store.parent / "os.cmd", prod.root / "os.cmd")
        (prod.root / "releases" / "r1" / "tools" / "release" / "release-entry.ps1").unlink()
        src = _source_worktree(tmp_path / "src")
        result = _forward(prod, f'release v9.9.9 --source "{src}"', tmp_path)
        _refused_untouched(prod, result, ("r1", None))
        assert result.stdout == ""
        assert "os: the current release carries no release entry" in result.stderr

    # -- the prepare stage: refused before the clone exists -----------------------

    @pytest.mark.parametrize("tag,case,named", [
        ("v7.7.7", "source", "no tag 'v7.7.7' in {source}"),
        ("v2.1.0", "source", "tag v2.1.0 ({side}) is not contained in origin/master ({tip}) as present locally"),
        ("r1", "source", "release r1 is already current"),
    ], ids=["unknown-tag", "tag-outside-origin-master", "already-current"])
    def test_prepare_refuses_before_the_build(self, prod, store, source, tmp_path, tag, case, named):
        _bridged(prod, store)
        repo = store.parent.parent / "repo" if case == "no-origin" else source  # store's repo has no origin
        inactive = prod.root / "releases" / "v2.0.0"
        if case == "exists":  # sealed the way materialize step 8 seals
            inactive.mkdir()
            write(inactive / "release.json", "{}\n")
            subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", _SEAL.format(path=inactive)],
                           check=True, capture_output=True, text=True, creationflags=NO_WINDOW)
        pointers = ("r1", "r2") if case == "previous" else ("r1", None)
        if case == "previous":
            prod.link("previous", "r2")
        listing = sorted(path.name for path in (prod.root / "releases").iterdir())
        names = {"source": repo, "releases": prod.root / "releases"}
        if "{side}" in named:
            names |= {"side": git(repo, "rev-parse", f"{tag}^{{commit}}"),
                      "tip": git(repo, "rev-parse", "refs/remotes/origin/master")}
        result, temp = _release(prod, tag, repo, tmp_path)
        _refused_untouched(prod, result, pointers)
        assert f"release: refused: {named.format(**names)}" in result.stderr
        assert sorted(path.name for path in (prod.root / "releases").iterdir()) == listing
        _work_dirs_gone(result, temp)
        remove = f'Remove-Item -LiteralPath "{inactive}" -Recurse -Force'
        if case != "exists":
            assert "Remove-Item" not in result.stderr and "icacls" not in result.stderr
            return
        command = f'icacls "{inactive}" /remove:d *{operator_sid()} /t; {remove}'
        assert f"after checking nothing of it runs:\n  {command}" in result.stderr
        with pytest.raises(PermissionError):
            (inactive / "release.json").unlink()
        done = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", command],
                              capture_output=True, text=True, creationflags=NO_WINDOW)
        assert done.returncode == 0 and not inactive.exists(), done.stdout + done.stderr

    def test_prepare_refuses_a_production_release_beside_rehearsals(self, prod, store, source, tmp_path):
        """WO-3-E option B: the active release's prepare judges the root after
        the handover check and before anything is written, whatever the
        candidate tag's own materializer would do. At the bridged root
        (current r1, beside r2, both rehearsal releases) `release v2.0.0` is
        refused with one line; the root and its state root are unchanged and
        no work dir was made."""
        _bridged(prod, store)
        temp = tmp_path / "release-temp"
        temp.mkdir()
        before = (tree_state(prod.root), tree_state(prod.state))
        result = _forward(prod, f'release v2.0.0 --source "{source}"', tmp_path, timeout=600,
                          UV_OFFLINE="1", TEMP=str(temp), TMP=str(temp))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        lines = result.stderr.strip().splitlines()
        assert len(lines) == 1, result.stderr
        assert re.fullmatch(r"release: refused: a production release is never materialized or activated at a root "
                            r"that holds rehearsal releases or cannot be classified: release r[12] is a rehearsal "
                            r"release \(its manifest says rehearsal: true\); nothing was changed", lines[0]), lines[0]
        assert (tree_state(prod.root), tree_state(prod.state)) == before
        assert list(temp.iterdir()) == []
        # Before the tag lookup, the work dir and the clone: no prepare step ran.
        assert "[prepare]" not in result.stdout, result.stdout

    def test_a_failed_materialization_leaves_no_release_and_no_work_dir(self, prod, store, source, tmp_path):
        """v2.0.1 pins a Caddy archive that does not exist: the tag's own
        materializer fails at step 6 and removes its partial release; prepare
        reports the failure and removes its clone."""
        _bridged(prod, store)
        result, temp = _release(prod, "v2.0.1", source, tmp_path)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "release: FAILED: the materializer failed (exit 1); it removed its partial release itself" in result.stderr
        assert "[prepare] work dir removed: " in result.stdout
        assert not (prod.root / "releases" / "v2.0.1").exists()
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()
        _work_dirs_gone(result, temp)

    def test_the_candidate_flow_checks_every_binding_and_the_pin(self, prod, store, source, tmp_path):
        """Prepare without a pin: the candidate is made, its flow refuses, and it
        stays materialized and inactive. The same sealed flow, then called
        directly, refuses each wrong binding and accepts the right one.

        The forwarders (BL-205 WO-R-1): os.cmd, the forwarder of r1 and of the
        candidate, is required and checked against its own pin. The retired
        gepetto.cmd is required no more -- the accepted run has neither it nor
        its pin -- but it stays in the integrity set: installed without its
        pin, its pin without it, or with other bytes than pinned, it refuses."""
        pinned = _bridged(prod, store)
        pin = prod.root / "instance" / "os.cmd.sha256"
        pin.unlink()
        result, temp = _release(prod, "v2.0.0", source, tmp_path)
        _refused_untouched(prod, result, ("r1", None))
        assert f"release: refused: no forwarder pin at {pin}" in result.stderr
        assert not (prod.root / "gepetto.cmd").exists(), "prepare's materializer installs no retired forwarder"
        candidate = prod.root / "releases" / "v2.0.0"
        assert (candidate / "release.json").is_file(), "prepare never deletes a release"
        _work_dirs_gone(result, temp)

        flow = candidate / "tools" / "release" / "release-flow.ps1"
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        good = {"-Tag": "v2.0.0", "-Commit": commit_id, "-ProdRoot": str(prod.root),
                "-Candidate": str(candidate), "-Outgoing": str(prod.root / "releases" / "r1")}

        def run(script: Path = flow, **override: str) -> subprocess.CompletedProcess:
            args = [item for pair in (good | override).items() for item in pair]
            return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                                   str(script), *args], input="", capture_output=True, text=True,
                                  env=child_env(temp), timeout=600, creationflags=NO_WINDOW)

        forwarder = prod.root / "os.cmd"
        os_bytes = forwarder.read_bytes()
        legacy, legacy_pin = prod.root / "gepetto.cmd", prod.root / "instance" / "gepetto.cmd.sha256"
        legacy_bytes = b"@echo off\r\nrem the retired forwarder as a ProdRoot may still hold it\r\n"
        legacy_sha = hashlib.sha256(legacy_bytes).hexdigest()
        for change, named in (
            (lambda: write(pin, f"{'0' * 64}  os.cmd\n"), f"the installed forwarder {forwarder}"),
            (lambda: write(pin, f"{pinned}\n"), "is not one line '<sha256>  os.cmd'"),
            (lambda: write(pin, f"{pinned}  os.cmd\r\n"), "is not one line '<sha256>  os.cmd'"),
            (lambda: write(pin, f"{pinned}  gepetto.cmd\n"), "is not one line '<sha256>  os.cmd'"),
            (lambda: forwarder.unlink(), f"no installed forwarder at {forwarder}"),
            (lambda: (pin.unlink(), forwarder.unlink()), f"no forwarder pin at {pin}"),
            (lambda: write(legacy, legacy_bytes), f"no forwarder pin at {legacy_pin}"),
            (lambda: write(legacy_pin, f"{legacy_sha}  gepetto.cmd\n"), f"no installed forwarder at {legacy}"),
            (lambda: (write(legacy, legacy_bytes), write(legacy_pin, f"{'0' * 64}  gepetto.cmd\n")),
             f"the installed forwarder {legacy}"),
        ):
            write(pin, f"{pinned}  os.cmd\n")
            change()
            refused = run()
            assert refused.returncode == EXIT_REFUSED and named in refused.stderr, refused.stdout + refused.stderr
            write(forwarder, os_bytes)
            for leftover in (legacy, legacy_pin):
                leftover.unlink(missing_ok=True)
        write(pin, f"{pinned}  os.cmd\n")
        for override, named in (
            ({"-Commit": "f" * 40}, f"the candidate manifest names v2.0.0 @ {commit_id}, expected v2.0.0 @ {'f' * 40}"),
            ({"-Candidate": str(prod.root / "current")}, f"is not {candidate}"),
            ({"-Outgoing": "releases\\r1"}, "outgoing release 'releases\\r1' is not an absolute path"),
            ({"-Outgoing": str(prod.root / "releases" / "r2")},
             f"current no longer names the outgoing release {prod.root / 'releases' / 'r2'} (current: releases\\r1)"),
        ):
            refused = run(**override)
            assert refused.returncode == EXIT_REFUSED and named in refused.stderr, refused.stdout + refused.stderr
        elsewhere = run(TOOLS / "release-flow.ps1")
        assert elsewhere.returncode == EXIT_REFUSED
        assert "release-flow runs only from the candidate by its absolute path" in elsewhere.stderr

        accepted = run()  # every binding holds: PREPARED, then no confirmation at end of input
        assert accepted.returncode == EXIT_REFUSED, accepted.stdout + accepted.stderr
        assert f"[PREPARED] tag=v2.0.0 commit={commit_id}" in accepted.stdout
        assert "[CANCELLED] not confirmed" in accepted.stdout
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()

    # -- leg 2: nothing is stopped before a typed confirmation and a quiet window --

    @pytest.mark.parametrize("answers", ["v2.0.1\n"], ids=["other-tag"])
    def test_without_the_typed_tag_nothing_is_stopped(self, prod, store, source, prepared, tmp_path, answers):
        candidate = _candidate(prod, store, prepared)
        result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t", answers)
        _refused_untouched(prod, result, ("r1", None))
        assert "[PREPARED] tag=v2.0.0" in result.stdout
        assert ("[CANCELLED] not confirmed with 'v2.0.0'; nothing was stopped, snapshotted, pruned or re-pointed"
                in result.stdout)
        assert "    services   NOT_RUN (not stopped by this run)" in result.stdout
        assert "[reopen]" not in result.stdout, "before the window no client was asked to close"
        assert not (tmp_path / "t" / "stop.json").exists()
        assert not (prod.root / "release.lock").exists() and not _snapshots(prod)

    def test_a_held_release_lock_refuses_and_is_never_broken(self, prod, store, source, prepared, tmp_path):
        candidate = _candidate(prod, store, prepared)
        lock = prod.root / "release.lock"
        write(lock, '{"pid": 1, "tag": "v1.9.9", "host": "elsewhere", "started_at": "2026-10-18T00:00:00.000Z"}\n')
        before = lock.read_bytes()
        result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t", "v2.0.0\n")
        _refused_untouched(prod, result, ("r1", None))
        assert f"release: refused: a release operation holds {lock}" in result.stderr
        assert "delete that file by hand and start again; it is never removed automatically" in result.stderr
        assert lock.read_bytes() == before
        assert not (tmp_path / "t" / "stop.json").exists() and not _snapshots(prod)

    def test_writers_bound_to_the_prod_root_are_named_and_never_ended(self, prod, store, source, prepared, tmp_path):
        """Two live processes with the real tunnel and adapter command-line
        shapes, naming this scratch ProdRoot: the real process table reports
        both on every check; after the bounded checks the flow refuses, both
        still run, and nothing was stopped."""
        candidate = _candidate(prod, store, prepared)
        idle = "import time; time.sleep(300)"
        adapter_args = [sys.executable, "-c", idle, "-m", "file_service.adapters.mcp_adapter", str(prod.root / "current")]
        tunnel_args = [sys.executable, "-c", idle, "run", "--mcp.command",
                       f"command={prod.root.as_posix()}/tools/OpenAITunnelclient/start_chatgpt_mcp.cmd"]
        writers = [subprocess.Popen(args, creationflags=NO_WINDOW) for args in (adapter_args, tunnel_args)]
        try:
            result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                               "v2.0.0\n\n\n")
            assert [writer.poll() for writer in writers] == [None, None], "the flow must never end a process"
        finally:
            for writer in writers:  # this test's own children, by handle
                writer.kill()
                writer.wait(timeout=30)
        _refused_untouched(prod, result, ("r1", None))
        for kind, writer in (("mcp adapter", writers[0]), ("tunnel", writers[1])):
            assert result.stdout.count(f"[window] still running: {kind} python.exe pid {writer.pid}: ") == 3
        assert result.stdout.count(f"[window]   to end it yourself: taskkill /PID {writers[1].pid} /T /F") == 3
        assert f"taskkill /PID {writers[0].pid} " not in result.stdout, "an adapter is closed by its client"
        assert "stop_tunnel" not in result.stdout
        assert ("release: refused: BLOCKED: writers of this ProdRoot are still running or cannot be cleared "
                "after 3 checks; this tool never ends a process; nothing was stopped") in result.stderr
        assert "    services   NOT_RUN (not stopped by this run)" in result.stdout
        # Never stopped: the old release still serves, so the clients closed
        # for the window are sent back to it.
        assert ("[reopen] not part of the services verdict:\n"
                "    reopen Claude Desktop and every other MCP client of this production\n") in result.stdout
        for kind in ("mcp adapter", "tunnel"):  # a venv launcher and its base child each
            assert f"    closed for the window: {kind} python.exe: " in result.stdout
        assert "reopen Claude Desktop and every other MCP client of this production" in _receipt(prod)["manual_actions"]
        assert not (tmp_path / "t" / "stop.json").exists() and not _snapshots(prod)
        assert not (prod.root / "release.lock").exists()

    def test_a_held_database_blocks_every_snapshot(self, prod, store, source, prepared, tmp_path):
        """An idle connection to access.db -- the shape of an unmanaged MCP
        adapter -- is invisible to the port proof; the holder check of the
        outgoing code finds it and no snapshot is taken. Services stay stopped
        and the full start of the unchanged release is named."""
        candidate = _candidate(prod, store, prepared)
        held = prod.state / "access" / "access.db"
        with closing(sqlite3.connect(held)) as connection:
            connection.execute("SELECT 1").fetchone()
            result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                               "v2.0.0\n")
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert f"release: FAILED: BLOCKED: not provably free: {held} HELD" in result.stderr, result.stdout + result.stderr
        stop = json.loads((tmp_path / "t" / "stop.json").read_text(encoding="utf-8"))
        assert (stop["argv"], stop["code_root"]) == (["stop"], str((prod.root / "releases" / "r1").resolve()))
        assert not _snapshots(prod)
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout
        _assert_unchanged_start_named(result.stdout, candidate)
        assert "[reopen]" not in result.stdout, "stopped: nothing serves the clients until the restart"
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()
        assert not (prod.root / "release.lock").exists()

    def test_a_missing_database_blocks_every_snapshot(self, prod, store, source, prepared, tmp_path):
        """The snapshot stage needs all four stores present: an absent one is
        BLOCKED before the first snapshot, and nothing is created in its place."""
        candidate = _candidate(prod, store, prepared)
        missing = prod.state / "assessment" / "assessment.db"
        missing.unlink()
        result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t", "v2.0.0\n")
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert f"release: FAILED: BLOCKED: not provably free: {missing} ABSENT; no snapshot was taken" in result.stderr
        assert not _snapshots(prod) and not missing.exists()
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()

    def test_a_database_held_after_the_snapshots_blocks_the_freeze(self, prod, store, source, prepared, tmp_path):
        """A connection opened once the last snapshot exists -- after the
        flow's own quiet proof -- is found by the FREEZE of the outgoing
        generation: no build, no pointer moves, the snapshots stand, services
        stay stopped; the record never completed, so its integrity is not
        proven and, unanswered, the generation stays frozen."""
        candidate = _candidate(prod, store, prepared)
        last = prod.state / "assessment" / "snapshots"
        held = prod.state / "access" / "access.db"
        done, opened = threading.Event(), []

        def hold_after_the_last_snapshot():
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline and not done.is_set():
                if last.is_dir() and any(last.glob("assessment.*.snapshot.db")):
                    with _held(held):
                        opened.append(True)
                        done.wait(300)
                    return
                time.sleep(0.01)

        watcher = threading.Thread(target=hold_after_the_last_snapshot)
        watcher.start()
        try:
            result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                               "v2.0.0\n")
        finally:
            done.set()
            watcher.join(timeout=30)
        assert opened, "the watcher never held the store"
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert "is held for writing; the outgoing generation is not at rest" in result.stderr
        assert "[FROZEN]" not in result.stdout and "[cutover]" not in result.stdout
        assert len(_snapshots(prod)) == 4
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout
        assert f"    frozen     the outgoing generation base stays frozen ({_freeze_record(prod)})" in result.stdout
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()
        assert not (prod.root / "release.lock").exists()

    def test_a_file_that_cannot_be_opened_blocks_every_snapshot(self, prod, store, source, prepared, tmp_path):
        """Access denied is not "free": a Deny ReadData ACE on registry.db makes
        the exclusive open fail with something other than a sharing violation,
        and that is UNKNOWN, not FREE."""
        candidate = _candidate(prod, store, prepared)
        denied = prod.state / "registry" / "registry.db"
        _deny_read(denied)
        try:
            result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                               "v2.0.0\n")
        finally:
            _deny_read(denied, remove=True)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert f"release: FAILED: BLOCKED: not provably free: {denied} UNKNOWN:" in result.stderr
        assert not _snapshots(prod)
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout
        _assert_unchanged_start_named(result.stdout, candidate)

    @pytest.mark.parametrize("table,answers,named", [
        ("@([pscustomobject]@{ ProcessId = 4242; ParentProcessId = 4; Name = 'python.exe'; "
         "ExecutablePath = 'C:\\Python314\\python.exe'; CommandLine = $null })", "v2.0.0\n\n\n",
         "BLOCKED: writers of this ProdRoot are still running or cannot be cleared after 3 checks"),
    ], ids=["python-unreadable-command-line"])
    def test_a_process_table_that_cannot_clear_a_writer_blocks(self, prod, store, source, prepared,
                                                               tmp_path, table, answers, named):
        """Seam (`_run_seamed_flow`): neither shape can be produced on demand
        here. Real side (measured on this host): a python whose process DACL
        withholds PROCESS_VM_READ appears in Win32_Process with CommandLine =
        null; so does any process that is exiting, which the flow lets go only
        once it has exited."""
        candidate = _candidate(prod, store, prepared)
        temp = tmp_path / "t"
        result = _run_seamed_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), temp, answers, table)
        _refused_untouched(prod, result, ("r1", None))
        assert f"release: refused: {named}" in result.stderr, result.stdout + result.stderr
        if "4242" in table:
            assert result.stdout.count("[window] still running: unknown python.exe pid 4242: "
                                       "(command line unreadable: cannot be cleared)") == 3
        assert "    services   NOT_RUN (not stopped by this run)" in result.stdout
        assert not (temp / "stop.json").exists() and not _snapshots(prod)
        assert not (prod.root / "release.lock").exists()

    def test_an_adapter_command_line_without_the_prod_root_is_a_writer(self, prod, store, source, prepared, tmp_path):
        """A uv base interpreter running the adapter module names no venv and no
        root, and its parent is gone; a tunnel-client names none either. Both
        stay writers. Seam (`_run_seamed_flow`); real side: the live process
        table of this host shows exactly these command-line shapes for the
        production adapters' base children and the tunnel."""
        candidate = _candidate(prod, store, prepared)
        base = "C:\\Users\\op\\AppData\\Roaming\\uv\\python\\cpython-3.14.7-windows-x86_64-none\\python.exe"
        table = _ps_table(
            {"ProcessId": 4243, "ParentProcessId": 4999, "Name": "python.exe", "ExecutablePath": base,
             "CommandLine": f'"{base}" -m x.file_service.adapters.mcp_adapter'},
            {"ProcessId": 4244, "ParentProcessId": 4999, "Name": "tunnel-client.exe",
             "CommandLine": "tunnel-client.exe run --health.listen-addr 127.0.0.1:8085"})
        temp = tmp_path / "t"
        result = _run_seamed_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), temp,
                                  "v2.0.0\n\n\n", table)
        _refused_untouched(prod, result, ("r1", None))
        assert result.stdout.count("[window] still running: mcp adapter python.exe pid 4243: ") == 3
        assert result.stdout.count("[window] still running: tunnel tunnel-client.exe pid 4244: ") == 3
        assert result.stdout.count("taskkill /PID 4244 /T /F") == 3
        assert "release: refused: BLOCKED: writers of this ProdRoot are still running or cannot be cleared" in result.stderr
        assert not (temp / "stop.json").exists() and not _snapshots(prod)

    @pytest.mark.parametrize("answers", ["v2.0.0\nabort\n"], ids=["abort"])
    def test_an_aborted_writer_check_cancels_and_sends_the_clients_back(self, prod, store, source, prepared, tmp_path, answers):
        """The PL ends the window at the writer prompt: CANCELLED, exit 2,
        nothing stopped. The old release still serves, so the reopen list
        names the clients and the tunnel the window listed. Seam
        (`_run_seamed_flow`): a listed tunnel, as in the writer case above."""
        candidate = _candidate(prod, store, prepared)
        table = _ps_table({"ProcessId": 4244, "ParentProcessId": 4999, "Name": "tunnel-client.exe",
                           "CommandLine": "tunnel-client.exe run --health.listen-addr 127.0.0.1:8085"})
        temp = tmp_path / "t"
        result = _run_seamed_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), temp, answers, table)
        _refused_untouched(prod, result, ("r1", None))
        out = result.stdout
        assert out.count("[window] still running: tunnel tunnel-client.exe pid 4244: ") == 1
        assert "[CANCELLED] aborted at the writer check; nothing was stopped, snapshotted or re-pointed" in out
        assert "    services   NOT_RUN (not stopped by this run)" in out
        assert ("[reopen] not part of the services verdict:\n"
                "    reopen Claude Desktop and every other MCP client of this production\n"
                "    start the tunnel again if it ran before the window\n"
                "    closed for the window: tunnel tunnel-client.exe: tunnel-client.exe run --health.listen-addr "
                "127.0.0.1:8085\n") in out
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"]) == ("CANCELLED", "CONFIRMED")
        assert "start the tunnel again if it ran before the window" in receipt["manual_actions"]
        assert not (temp / "stop.json").exists() and not _snapshots(prod)
        assert not prod.release_lock.exists()

    def test_a_writer_that_appears_after_the_stop_blocks_every_snapshot(self, prod, store, source, prepared, tmp_path):
        """Real: the outgoing release's stop (here r1's stub, rewritten in its
        scratch copy) leaves a process with an adapter command line behind.
        The listing re-run after STOPPED finds it; no snapshot is taken. The
        process names this ProdRoot's gepetto.cmd, so concurrent cases bind it
        to a foreign root and are not disturbed."""
        candidate = _candidate(prod, store, prepared)
        marker = str(prod.root / "gepetto.cmd")
        write(prod.root / "releases" / "r1" / "os_organism" / "EC" / "bootstrap" / "__main__.py", _LATE_WRITER_STOP)
        temp = tmp_path / "t"
        try:
            result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), temp, "v2.0.0\n",
                               env={"OS_ORGANISM_LATE_MARKER": marker})
        finally:
            report = json.loads((temp / "stop.json").read_text(encoding="utf-8"))
            if report.get("late_pid"):
                _end_own_process(report["late_pid"], marker)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert (f"release: FAILED: BLOCKED: a writer appeared after the stop: mcp adapter python.exe pid "
                f"{report['late_pid']}; no snapshot was taken") in result.stderr
        assert "[stop] services stopped (ports " in result.stdout
        assert not _snapshots(prod)
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout
        _assert_unchanged_start_named(result.stdout, candidate)
        assert not (prod.root / "release.lock").exists()

    @pytest.mark.parametrize("stop_exit,listen,named", [
        (0, True, "after the stop: services are running: listener on port "),
        (3, False, "MainHost stop returned exit 3: the Observer was not stopped (MainHost stopped the other services only); "
                   "nothing was snapshotted or switched"),
    ], ids=["port-still-bound", "observer-not-stopped"])
    def test_a_stop_that_is_not_proven_never_reports_stopped(self, prod, store, source, prepared,
                                                             tmp_path, stop_exit, listen, named):
        candidate = _candidate(prod, store, prepared)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        with socket.socket() as listener:
            if listen:
                listener.bind(("127.0.0.1", prod.ports["router"]))
                listener.listen()
            result = _run_flow(prod, candidate, commit_id, tmp_path / "t", "v2.0.0\n", stop_exit=stop_exit)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert f"release: FAILED: {named}" in result.stderr
        assert "    services   ATTEMPTED (stop issued but NOT proven: some services may still run)" in result.stdout
        assert "STOPPED" not in result.stdout and "[reopen]" not in result.stdout
        _assert_unchanged_start_named(result.stdout, candidate)
        assert not _snapshots(prod) and not (prod.root / "release.lock").exists()
        assert _receipt(prod)["terminal"] == "FAILED_AFTER_STOP"

    # -- leg 4: the start's verdict and the identity decide; nothing is retried --

    def test_a_degraded_start_is_exit_3_never_pass(self, prod, store, source, prepared, tmp_path):
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        result, _ = _run_leg4(prod, store, prepared, commit_id, tmp_path / "t", start_exit=3)
        assert result.returncode == 3, result.stdout + result.stderr
        assert f"[verify] release | OK | tag=v2.0.0 | commit={commit_id} | production=True" in result.stdout
        assert "[DEGRADED] releases\\v2.0.0 is current, production=True; MainHost DEGRADED_USABLE" in result.stdout
        assert "    services   DEGRADED_USABLE (started by start --release: DEGRADED_USABLE)" in result.stdout
        assert "[reopen] not part of the services verdict:" in result.stdout
        assert "[PASS]" not in result.stdout and "diagnosis" not in result.stdout
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["start"]["verdict"], receipt["identity"]["proven"]) == (
            "DEGRADED", "DEGRADED_USABLE", True)

    # (answer injected as Get-ProductionAnswer, terminal, exit, what the diagnosis says was answered)
    @pytest.mark.parametrize("answer,terminal,code,answered", [
        ("@{{ tag = 'v9.9.9'; commit = '{c}'; production = $true; root = 'R'; state_root = 'S' }}",
         "FAILED_AFTER_STOP", EXIT_FAILED, "answered v9.9.9 @ {c}, production=True (root R, state root S)"),
        ("@{{ tag = 'v2.0.0'; commit = '{f}'; production = $true; root = 'R'; state_root = 'S' }}",
         "FAILED_AFTER_STOP", EXIT_FAILED, "answered v2.0.0 @ {f}, production=True (root R, state root S)"),
        ("@{{ tag = 'v2.0.0'; commit = '{c}'; production = $false; root = 'R'; state_root = 'S' }}",
         "FAILED_AFTER_STOP", EXIT_FAILED, "answered v2.0.0 @ {c}, production=False (root R, state root S)"),
        ("@{{ unanswered = 'the state root does not resolve (stub)' }}",
         "INCOMPLETE", 3, "answered nothing (the state root does not resolve (stub))"),
    ], ids=["wrong-tag", "wrong-commit", "production-false", "unanswerable"])
    def test_an_unproven_identity_never_sends_clients_back(self, prod, store, source, prepared,
                                                           tmp_path, answer, terminal, code, answered):
        """After a READY start: another tag or commit, or production=False, is
        a wrong production (FAILED_AFTER_STOP, exit 1); no answer at all is an
        incomplete proof (INCOMPLETE, exit 3). Neither prints [reopen]; both
        name what was expected and answered, the pointers, the two options
        (stop and start again, or the full way back) and the runbook. Seam:
        the identity answer."""
        candidate = _build_case(prod, store, prepared, tmp_path, stop_stub=False)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        names = {"c": commit_id, "f": "f" * 40}
        result = _run_seamed_flow(prod, candidate, commit_id, tmp_path / "t", "v2.0.0\n", _IDLE_TABLE,
                                  f"function Get-ProductionAnswer {{ {answer.format(**names)} }};")
        assert result.returncode == code, result.stdout + result.stderr
        out, forwarder = result.stdout, prod.root / "os.cmd"   # the candidate's forwarder
        assert f"[{terminal}] releases\\v2.0.0 is current and started (MainHost READY)" in out
        assert f"    diagnosis  expected v2.0.0 @ {commit_id}, production=True; {answered.format(**names)}" in out
        assert "    services   READY (started by start --release: READY; the release identity is NOT proven)" in out
        assert "    current    releases\\v2.0.0\n    previous   releases\\r1\n" in out
        # Started but unproven: it may run, so no lone switch-back -- stop
        # and start again, or the way back, stop first; nothing is restored.
        assert ("    stores     unchanged: releases\\v2.0.0 runs on its own store generation; the outgoing "
                "generation base stays as it was frozen") in out
        assert f'    A1         & "{forwarder}" stop' in out
        assert [kind for kind, _ in _way_back(out)] == ["stop", "switch-back", "status", "preflight", "start"]
        assert "    back       " not in out
        assert (f"    runbook    {candidate / 'tools' / 'release' / 'README.md'}"
                "   (The way back; nothing is retried automatically)") in out.splitlines()
        assert "[reopen]" not in out and "reopen Claude Desktop" not in out and "start again" not in out
        if terminal == "FAILED_AFTER_STOP":
            assert "release: FAILED: the identity answers " in result.stderr
        assert out.count("[start] ") == 1 and prod.junctions() == ("v2.0.0", "r1")
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["identity"]["proven"]) == (terminal, False)
        assert not any("Claude Desktop" in line for line in receipt["manual_actions"])
        assert f'option A: & "{forwarder}" stop' in receipt["manual_actions"]

    def test_a_refused_restore_ends_failed_after_stop_with_its_recovery_command(self, prod, store, source,
                                                                              prepared, tmp_path):
        """The start refuses a planned restore: FAILED_AFTER_STOP,
        exit 1, the REFUSED line and its recover command, the pointers as they
        are on disk and the manual options (the start again, or the way back
        with a stop first; nothing is restored). One start, no identity probe,
        no restart, no switch-back, and the snapshots stay as taken."""
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        result, candidate = _run_leg4(prod, store, prepared, commit_id, temp, start_exit=1,
                                      stdout=_REFUSED_START)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out, forwarder = result.stdout, prod.root / "os.cmd"   # the candidate's forwarder
        assert ("release: FAILED: start --release returned exit 1 (a planned restore was refused: registry | "
                "REFUSED | action=restore_snapshot); nothing is restarted, retried, restored or switched back"
                in result.stderr)
        assert ("[FAILED_AFTER_STOP] start --release of releases\\v2.0.0 failed (exit 1); current is the new "
                "release, its services did not start") in out
        assert "    services   START_FAILED (start --release did not succeed (START_FAILED)" in out
        assert "    refused    registry | REFUSED | action=restore_snapshot" in out
        assert f"    recovery   {_RECOVER}   (attended restore of that store; then start again)" in out
        assert "    current    releases\\v2.0.0\n    previous   releases\\r1\n" in out
        # The build completed and the start failed: both options, the start
        # again after diagnosis or the way back; no lone switch-back.
        assert ("    stores     unchanged: releases\\v2.0.0 runs on its own store generation; the outgoing "
                "generation base stays as it was frozen") in out
        assert f'    A1         & "{forwarder}" stop' in out and f'    A2         & "{forwarder}" start --release' in out
        assert out.index("    option A   ") < out.index("    option B   the way back") < out.index("    way back   ")
        steps = _way_back(out)
        assert [kind for kind, _ in steps] == ["stop", "switch-back", "status", "preflight", "start"]
        assert dict(steps)["switch-back"] == (f'pwsh -NoProfile -File "{candidate / "tools" / "release" / "switch-back.ps1"}" '
                                             f'-ProdRoot "{prod.root}"')
        assert "    back       " not in out
        _assert_way_back_notes(out)
        assert (f"    runbook    {candidate / 'tools' / 'release' / 'README.md'}"
                "   (The way back; nothing is retried automatically)") in out.splitlines()
        assert out.count("[start] ") == 1 and "[verify] release | OK" not in out and "[verify] NOT" not in out
        assert prod.junctions() == ("v2.0.0", "r1") and len(_snapshots(prod)) == 4
        assert not prod.release_lock.exists()
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"], receipt["identity"]) == ("FAILED_AFTER_STOP", "STARTED", None)
        assert receipt["start"] | {"at": ""} == {
            "exit": 1, "verdict": "FAILED (exit 1)", "refused": ["registry | REFUSED | action=restore_snapshot"],
            "recovery": [_RECOVER], "source": f'exit code and output of "{forwarder}" start --release', "at": ""}
        assert _RECOVER in receipt["manual_actions"]
        assert f'option A: & "{forwarder}" start --release' in receipt["manual_actions"]
        assert "migration" not in receipt and receipt["generation"]["candidate"]["state"] == "COMPLETE"

    def test_a_receipt_that_cannot_be_written_from_the_start_stops_nothing(
            self, prod, store, source, prepared, tmp_path):
        """release-ops is a file: the receipt's first write fails. The receipt
        is part of the release authorization, so the attempt ends there,
        before the preview and the confirmation: nothing stopped, no lock,
        no snapshot, no pointer moved."""
        write(prod.root / "release-ops", "in the way\n")
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        result, _ = _run_leg4(prod, store, prepared, commit_id, temp)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert f"release: WARNING: the receipt {prod.root / 'release-ops'}\\" in result.stderr
        assert (f"release: FAILED: the receipt {prod.root / 'release-ops'}\\" in result.stderr
                and "could not be written (see the warnings); nothing was stopped, snapshotted or re-pointed"
                in result.stderr)
        assert "[preview]" not in out and "[confirm]" not in out and "[PREPARED]" not in out
        assert "    services   NOT_RUN (not stopped by this run)" in out and "[FAILED] " in out
        assert not (temp / "stop-r1.json").exists() and not (temp / "stop.json").exists()
        assert not prod.release_lock.exists() and not _snapshots(prod)
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()
        assert (prod.root / "release-ops").read_text(encoding="utf-8") == "in the way\n"

    def test_a_failed_start_whose_probes_cannot_run_goes_back_on_the_emergency_proof(
            self, prod, store, source, prepared, tmp_path):
        """The whole chain: the candidate's probes answer before the stop;
        once it is current its bootstrap probes break (written into its copy
        at the start, after the cut-over verified it) and its start fails.
        The printed way back -- run as printed -- reaches switch-back, whose
        normal probes cannot run on the failed release; the receipt and the
        journal qualify it, the emergency proof answers from the bound data,
        and the outgoing release is current again and started."""
        candidate = _build_case(prod, store, prepared, tmp_path)
        probes = candidate / "os_organism" / "EC" / "bootstrap" / "probes.py"
        temp = tmp_path / "t"
        result = _flow_answering(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), temp, [
            ("[confirm] type 'v2.0.0'", None, "v2.0.0"),
            ("[start] ", lambda: write(probes, probes.read_text(encoding="utf-8") + _BROKEN_PROBES), None)],
            start_exit="1")
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "[probes] the emergency proof runs: " in out and "[SWITCHED]" in out
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"]) == ("FAILED_AFTER_STOP", "STARTED")
        steps = _way_back(out)
        assert [kind for kind, _ in steps] == ["stop", "switch-back", "status", "preflight", "start"]

        _reseal_inventory(prod.root / "releases" / "r1")     # the case's own edit of its r1 copy
        ran = _run_way_back(prod, out, temp / "way-back")
        back = {kind: result.stdout for kind, _, result in ran}["switch-back"]
        path = prod.root / "release-ops" / f"{receipt['attempt_id']}.json"
        assert f"[fence] the probes of releases\\v2.0.0 did not run: BLOCKED: the port/lock proof failed on {candidate}" in back
        assert f"[fence] emergency proof: the failed attempt of releases\\v2.0.0, from its receipt {path}" in back
        assert f"[fence] emergency proof (receipt {path}): no listener on {len(SERVICES)} bound port(s)" in back
        _assert_outgoing_started(prod, temp)

    def test_a_pruning_snapshot_needs_the_prune_token(self, prod, store, source, prepared, tmp_path):
        candidate = _candidate(prod, store, prepared)
        old = prod.state / "registry" / "snapshots"
        for day in range(1, 11):
            write(old / f"registry.202001{day:02d}T000000Z.v13.manual.snapshot.db", "an older restore point")
        before = sorted(path.name for path in old.iterdir())
        result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t", "v2.0.0\n")
        _refused_untouched(prod, result, ("r1", None))
        assert "    prunes     registry: registry.20200101T000000Z.v13.manual.snapshot.db" in result.stdout
        assert "[confirm] type 'v2.0.0 prune' to stop production" in result.stdout
        assert "[CANCELLED] not confirmed with 'v2.0.0 prune'" in result.stdout
        assert sorted(path.name for path in old.iterdir()) == before
        assert not (tmp_path / "t" / "stop.json").exists()

    def test_retention_that_moves_after_the_confirmation_stops_the_rest(self, prod, store, source, prepared, tmp_path):
        """Confirmed with nothing to prune; a tenth governance snapshot appears
        once the registry snapshot exists. The re-check before governance sees
        a prune the PL never confirmed: no further snapshot, nothing deleted,
        the registry snapshot taken is reported."""
        candidate = _candidate(prod, store, prepared)
        registry, governance = prod.state / "registry" / "snapshots", prod.state / "governance" / "snapshots"
        for day in range(1, 10):
            write(governance / f"governance.202001{day:02d}T000000Z.v7.manual.snapshot.db", "an older restore point")
        done = threading.Event()

        def tenth_after_the_registry_snapshot():
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline and not done.is_set():
                if registry.is_dir() and any(registry.glob("registry.*.snapshot.db")):
                    write(governance / "governance.20200110T000000Z.v7.manual.snapshot.db", "appeared late")
                    return
                time.sleep(0.01)

        watcher = threading.Thread(target=tenth_after_the_registry_snapshot)
        watcher.start()
        try:
            result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                               "v2.0.0\n")
        finally:
            done.set()
            watcher.join(timeout=30)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert ("release: FAILED: retention of governance changed since the confirmation "
                "([] -> [governance.20200101T000000Z.v7.manual.snapshot.db]); no further snapshot or deletion"
                in result.stderr)
        taken = list(registry.glob("registry.*.manual.snapshot.db"))
        assert len(taken) == 1
        assert f"    snapshot   registry: {taken[0]} (integrity ok," in result.stdout
        assert len(list(governance.iterdir())) == 10, "nothing of governance was snapshotted or deleted"
        assert not list((prod.state / "access").glob("snapshots/*")) and not list((prod.state / "assessment").glob("snapshots/*"))
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout

    def test_a_failed_snapshot_stops_the_rest_and_moves_no_pointer(self, prod, store, source, prepared, tmp_path):
        """The outgoing release's own snapshot of access fails (a file where
        its snapshots directory belongs): the snapshots taken before it stand
        and are reported, no later one runs, no pointer moves, services stay
        stopped and the full start of the unchanged current is named."""
        candidate = _candidate(prod, store, prepared)
        write(prod.state / "access" / "snapshots", "not a directory")
        result = _run_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t", "v2.0.0\n")
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        assert re.search(r"release: FAILED: snapshot of access failed \(exit [1-9]\d*\); no later step runs", result.stderr)
        assert [path.parts[-3] for path in _snapshots(prod)] == ["governance", "registry"]
        assert "    snapshot   registry: " in result.stdout and "    snapshot   governance: " in result.stdout
        assert "[SNAPSHOTTED]" not in result.stdout and "[cutover]" not in result.stdout
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in result.stdout
        _assert_unchanged_start_named(result.stdout, candidate)
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"]) == ("FAILED_AFTER_STOP", "STOPPED")
        assert sorted(item["db"] for item in receipt["snapshots"]) == ["governance", "registry"]
        assert prod.junctions() == ("r1", None) and not prod.journal.exists()
        assert not prod.release_lock.exists()

    @pytest.mark.parametrize("setup,seams,named,phase,shown,absent,observed", _BEFORE_THE_STOP)
    def test_a_release_refused_before_the_stop_touches_nothing(self, prod, store, source, prepared, tmp_path,
                                                               setup, seams, named, phase, shown, absent, observed):
        """One rule: a release refused before its typed confirmation ends
        BLOCKED with nothing touched -- no lock, no stop call, no snapshot,
        stores and pointers byte for byte as they were, the attempt's own
        receipt BLOCKED and never confirmed. Per row the fault: the
        candidate's release-preview blocks (its code is older than
        production); the candidate's own fence probes cannot answer, which
        switch-back would run on this release after a failed attempt (it
        cannot be imported, or its netstat cannot run); the emergency proof
        exercised before the stop cannot read its listener table (seam:
        Get-NetTCPConnection throws, as an access failure does); an earlier
        attempt of this tag ended FAILED_AFTER_STOP after its cut-over; the
        outgoing release, the emergency proof's future target, cannot read
        its manifest on its own interpreter."""
        candidate, table, values = setup(prod, store, prepared)
        values = {"candidate": candidate, **values}
        ops = prod.root / "release-ops"
        before = set(ops.glob("*.json")) if ops.is_dir() else set()
        stores = _store_hashes(prod)
        temp = tmp_path / "t"
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        if table is None:
            result = _run_flow(prod, candidate, commit_id, temp, "v2.0.0\n")
        else:
            result = _run_seamed_flow(prod, candidate, commit_id, temp, "v2.0.0\n", table, seams)
        _refused_untouched(prod, result, ("r1", None))
        assert named.format(**values) in result.stderr
        out = result.stdout
        assert "[confirm]" not in out
        for text in shown:
            assert text.format(**values) in out, text
        for text in absent:
            assert text not in out, text
        assert not (temp / "stop.json").exists() and not prod.release_lock.exists() and not _snapshots(prod)
        assert _store_hashes(prod) == stores
        [own] = [json.loads(path.read_text(encoding="utf-8")) for path in ops.glob("*.json") if path not in before]
        assert (own["terminal"], own["phase"], own["confirmed_at"]) == ("BLOCKED", phase, None)
        for what, exit_code in observed.items():
            exits = [item["value"]["exit"] for item in own["observations"] if item["what"] == what]
            assert exits == ([] if exit_code is None else [exit_code]), what

    def test_a_blocking_final_rehearsal_leaves_current_unchanged(self, prod, store, source, prepared, tmp_path):
        """The outgoing reference names external_1 differently from the
        candidate, and production holds no such row: a changed ID whose
        candidate. The preview only warns; after
        the snapshots and the FREEZE the final rehearsal blocks. No cut-over:
        current is unchanged, the services stay stopped, the untouched
        generation thaws as proven and the end block names the full start of
        the unchanged release; nothing goes into the receipt's rehearsals."""
        _edit_outgoing_governance(prod, lambda d: _client(d, "external_1").update(display_name="Claude Old"))
        temp = tmp_path / "t"
        result, candidate = _run_leg4(prod, store, prepared, git(source, "rev-parse", "v2.0.0^{commit}"), temp,
                                      build=False)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "    | release-preview | WARN | governance | POSSIBLE_CONFLICT: external_1 changed (display_name)" in out
        assert "[SNAPSHOTTED] tag=v2.0.0" in out and "    | release-rehearse | governance | BLOCK | state=" in out
        assert "[REHEARSED]" not in out and "[cutover]" not in out and not (temp / "stop.json").exists()
        assert "    diagnosis  the final rehearsal blocks releases\\v2.0.0: verdict BLOCK" in out
        assert "    services   STOPPED (proven stopped; not restarted by this tool)" in out
        assert f"    freeze     thawed: {_freeze_record(prod)} removed" in out
        _assert_unchanged_start_named(out, candidate)
        assert ("[FAILED_AFTER_STOP] the final rehearsal of releases\\v2.0.0 blocks; production is stopped on the "
                "unchanged release releases\\r1; nothing was switched") in out
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"], receipt["rehearsals"], receipt["approvals"]) == (
            "FAILED_AFTER_STOP", "SNAPSHOTTED", [], [])
        assert prod.junctions() == ("r1", None) and not prod.journal.exists() and not prod.release_lock.exists()
        assert not list(temp.glob("gepetto-release-rehearse-*")), "the rehearsal scratch was left behind"

    def test_the_entry_refuses_a_line_without_the_prod_root_pair(self, prod, tmp_path):
        """Shape only: the pair binds the ProdRoot, it does not prove the caller."""
        src = _source_worktree(tmp_path / "src")
        result = run_script(TOOLS / "release-entry.ps1", prod.temp, "v9.9.9", "--source", str(src))
        _refused_untouched(prod, result, (None, None))
        assert "release: refused: the release entry expects '-ProdRoot <ProdRoot>' first" in result.stderr


# --------------------------------------------------------------------------- #
# FREEZE of the outgoing generation (capable candidates only)
# --------------------------------------------------------------------------- #

_CAPABILITY = Path("tools") / "release" / CAPABILITY_FILE
_FREEZE_ATTEMPT = "20261126T000000Z-v2.0.0-0a1b2c3d"


def _make_capable(release: Path) -> None:
    """The capability file on a pre-generation tree (r1, r2 or a scratch
    tree; `build_repo` leaves the committed file out unless `capable=True`)."""
    write(release / _CAPABILITY, "")


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# The real Enter-GenerationFreeze in its own pwsh, holding its handles until
# a line arrives on stdin; one JSON line says FROZEN (or ENDED and why).
_FREEZE_HARNESS = """\
$ErrorActionPreference = 'Stop'
. '{common}'
try {{
    $f = Enter-GenerationFreeze '{prod}' '{source}' '{generation}' '{attempt}'
    [Console]::Out.WriteLine((@{{ state = 'FROZEN'; record = $f.Path; sha256 = $f.Sha256; held = $f.Handles.Count }} | ConvertTo-Json -Compress))
}} catch {{
    $written = $null -ne $script:GenerationFreeze -and $script:GenerationFreeze.Written
    [Console]::Out.WriteLine((@{{ state = 'ENDED'; error = $_.Exception.Message; written = $written }} | ConvertTo-Json -Compress))
    Exit-GenerationFreeze
    exit 0
}}
[void][Console]::In.ReadLine()
Exit-GenerationFreeze
[Console]::Out.WriteLine('RELEASED')
"""


@contextmanager
def _frozen(prod_root: Path, source: Path, generation: str):
    """A FREEZE held by its own pwsh while the block runs; released after it,
    or ended by this test's handle on a hang."""
    script = _FREEZE_HARNESS.format(common=COMMON, prod=prod_root, source=source, generation=generation,
                                    attempt=_FREEZE_ATTEMPT)
    process = subprocess.Popen([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
    try:
        answer = json.loads(process.stdout.readline())
        yield answer
        if answer["state"] == "FROZEN":
            process.stdin.write("\n")
            process.stdin.flush()
            assert process.stdout.readline().strip() == "RELEASED"
        process.communicate(timeout=60)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


# A plain read-write open and write attempt by a separate process, optionally
# started before the FREEZE and released by a file after it.
_WRITER_ATTEMPT = """\
import sqlite3, sys, time
from pathlib import Path
go = Path(sys.argv[2])
deadline = time.monotonic() + 120
while not go.exists():
    if time.monotonic() > deadline:
        sys.exit(98)
    time.sleep(0.05)
try:
    con = sqlite3.connect(sys.argv[1], timeout=1)
    con.execute("CREATE TABLE intruder (x)")
    con.commit()
    print("WROTE")
except sqlite3.Error as error:
    print(f"REFUSED {error}")
"""


def _freeze_state(tmp_path: Path, quiet_state: Path) -> tuple[Path, Path]:
    """A scratch ProdRoot directory and a copy of the four production-shaped
    stores (migrated by r1's own code, identity-stamped), with one restore
    point and one pending payload: the base layout the flow freezes."""
    prod_root, state = tmp_path / "prod", tmp_path / "state"
    shutil.copytree(quiet_state, state)
    snapshots = state / "registry" / "snapshots"
    snapshots.mkdir(exist_ok=True)
    with closing(sqlite3.connect(state / "registry" / db_file_name("registry"))) as conn:
        conn.execute("VACUUM INTO ?", (str(snapshots / "registry.20261126T000000Z.v1.manual.snapshot.db"),))
    write(state / "access" / "pending_payloads" / "p-1.json", "{}")
    write(state / "registry" / "operator-notes.txt", "not a store")
    prod_root.mkdir()
    return prod_root, state


def _code_dir(release: Path) -> Path:
    """The package directory `release`'s manifest states (v1: `Gepetto`)."""
    return release / json.loads((release / "release.json").read_text(encoding="utf-8")).get("package", "Gepetto")


def _capable_candidate(prod: Prod, store: Path, prepared: Path, *, stop_stub: bool = True) -> Path:
    """`_candidate`; with `stop_stub`, r1's stop as `_run_leg4` runs it."""
    candidate = _candidate(prod, store, prepared)
    if stop_stub:
        write(_code_dir(prod.root / "releases" / "r1") / "EC" / "bootstrap" / "__main__.py", _OUTGOING_STOP)
    return candidate


def _freeze_record(prod: Prod) -> Path:
    return prod.root / "release-ops" / "generation-frozen" / "base.json"


# --------------------------------------------------------------------------- #
# BUILD, cut-over and start of a capable candidate
# --------------------------------------------------------------------------- #

# The candidate's own interpreter, its code first, the scratch instance: the
# active release admits and opens a store of its own generation.
_OPENS_ITS_GENERATION = """\
import json, sys
sys.path.insert(0, sys.argv[1])
from contextlib import closing
from os_organism.persistence import db_registry, state_root
from os_organism.persistence._db import connect_read
out = {}
for name in ("registry", "access"):
    db = db_registry.DEFAULT_DB_REGISTRY[name].db_path
    marker = state_root.admit_state_path(db)
    with closing(connect_read(db)) as conn:
        version = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
    out[name] = {"db": str(db), "admitted": marker is not None, "version": version}
print(json.dumps(out))
"""


# The production chain (migrate, seed, topology) on the candidate's own code
# and interpreter, against the case's instance directory: the governance the
# build's conformity reconstructs, built where that reconstruction reads.
_GOVERNANCE_CHAIN = """import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from os_organism.MK.governance.reconstruction_oracle import build_reconstruction_oracle
print(build_reconstruction_oracle(Path(sys.argv[2])).db_path)
"""


def _release_python(prod: Prod, release: Path, temp: Path, script: str, *args: str) -> str:
    """`script` on `release`'s own interpreter (-I -B), its tree as argv[1], the case's instance, no OS_ORGANISM_ROOT;
    returns the last stdout line."""
    env = child_env(temp, OS_ORGANISM_INSTANCE_DIR=str(prod.root / "instance"))
    env.pop("OS_ORGANISM_ROOT", None)
    result = subprocess.run([str(release / ".venv" / "Scripts" / "python.exe"), "-I", "-B", "-c", script, str(release),
                             *args], cwd=release, env=env, capture_output=True, text=True, timeout=300,
                            creationflags=NO_WINDOW)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip().splitlines()[-1]


def _conformant_governance(prod: Prod, candidate: Path, tmp_path: Path) -> None:
    """Governance as the production chain builds it: the store the build's
    conformity -- the start preflight's governance leg, reconstruction
    oracle included -- finds without drift. The bare migrated `quiet_state`
    governance has no client rows and drifts."""
    build = tmp_path / "governance-chain"
    build.mkdir()
    governance = Path(_release_python(prod, candidate, tmp_path, _GOVERNANCE_CHAIN, str(build)))
    stamp_identity(governance, db_role="governance", schema_owner="MK")
    _place_store(prod, "governance", governance)


def _build_case(prod: Prod, store: Path, prepared: Path, tmp_path: Path, *, stop_stub: bool = True,
                stores=None) -> Path:
    """A capable candidate on a productive scratch root with a conformant
    governance; `stores(prod)` edits the stores after it, and `_productive`
    comes last, after every store edit of the case."""
    candidate = _capable_candidate(prod, store, prepared, stop_stub=stop_stub)
    _conformant_governance(prod, candidate, tmp_path)
    if stores is not None:
        stores(prod)
    _productive(prod)
    return candidate


def _run_capable(prod: Prod, candidate: Path, commit_id: str, temp: Path, answers: str = "v2.0.0\n",
                 **overrides: str) -> subprocess.CompletedProcess:
    return _run_flow(prod, candidate, commit_id, temp, answers,
                     env={"OS_ORGANISM_STOP_REPORT": str(temp / "stop-r1.json")}, **overrides)


def _generation_record(prod: Prod, rid: str) -> dict:
    return json.loads((prod.state / "generations" / rid / "generation.json").read_text(encoding="utf-8"))


def _candidate_opens(prod: Prod, candidate: Path, temp: Path) -> dict:
    return json.loads(_release_python(prod, candidate, temp, _OPENS_ITS_GENERATION))


def _ghost_client(prod: Prod, tmp_path: Path) -> None:
    """A cross-role fault the stores carry: a registry instance bound to a
    client governance does not know (C1, CrossDbReferenceCheck)."""
    from os_organism.EC.registry.models import RuntimeInstance
    from os_organism.EC.registry.store import RegistryStore

    build = tmp_path / "registry-build" / db_file_name("registry")
    build.parent.mkdir()
    shutil.copyfile(prod.state / "registry" / db_file_name("registry"), build)
    with RegistryStore(build) as registry:
        registry.add_instance(RuntimeInstance(
            runtime_profile_id="ghost-profile", model_id="ghost/model", runtime="vllm", device="spark",
            endpoint="http://127.0.0.1:8001", client_id="ghost_client",
            last_updated="2026-11-26T00:00:00Z", registered_at="2026-11-26T00:00:00Z"))
    _place_store(prod, "registry", build)


# --------------------------------------------------------------------------- #
# Retirement after a successful capable release
# --------------------------------------------------------------------------- #

_RETIRE_ATTEMPT = "20261126T120000Z-v-cand-0a1b2c3d"

# The real Get-RetirementPlan / Invoke-Retirement in a pwsh that holds the
# release lock: the plan (one JSON line), then -- after a line on stdin, while
# the test may change the layout -- the outcome (one JSON line).
_RETIRE_HARNESS = """\
$ErrorActionPreference = 'Stop'
. '{common}'
$lock = Enter-ReleaseLock '{prod}' 'release' 'v-cand' '{attempt}'
try {{
    $plan = Get-RetirementPlan '{prod}' '{state}' 'v-cand' 'v-out' '{attempt}'
    [Console]::Out.WriteLine((ConvertTo-Json -Compress -Depth 6 -InputObject @(ConvertTo-RetireEntries $plan)))
    [void][Console]::In.ReadLine()
    $done = Invoke-Retirement '{prod}' '{state}' $plan @{{ Token = $lock.Token; Candidate = 'v-cand'; Outgoing = 'v-out'; Verdict = 'READY'; Attempt = '{attempt}' }}
    [Console]::Out.WriteLine((ConvertTo-Json -Compress -Depth 6 -InputObject $done))
}} finally {{
    Remove-Item -LiteralPath $lock.Path -Force
}}
"""


def _retire_layout(tmp_path: Path) -> tuple[Path, Path]:
    """A ProdRoot after two capable releases and before a third: trees
    old (capable, its generation and freeze record), pre (pre-generation),
    v-out (capable, the new previous), v-cand (capable, the new current);
    the base layout with closed-list entries and everything that is never
    listed beside them."""
    prod, state = tmp_path / "prod", tmp_path / "state"
    for rid, capable in (("old", True), ("pre", False), ("v-out", True), ("v-cand", True)):
        write(prod / "releases" / rid / "release.json", json.dumps({"tag": rid}))
        write(prod / "releases" / rid / "os_organism" / "core.py", f"VALUE = {rid!r}\n")
        if capable:
            _make_capable(prod / "releases" / rid)
    for name, rid in (("current", "v-cand"), ("previous", "v-out")):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(prod / name), str(prod / "releases" / rid)],
                       check=True, capture_output=True, creationflags=NO_WINDOW)
    for rid in ("old", "v-out", "v-cand"):
        write(state / "generations" / rid / "generation.json", json.dumps({"release_id": rid}))
        write(state / "generations" / rid / "registry" / "registry.db", rid.encode())
    for rid in ("old", "base", "v-out"):
        write(prod / "release-ops" / "generation-frozen" / f"{rid}.json", json.dumps({"generation": rid}))
    mark_state_root(state)
    for role in _DB_NAMES:
        write(state / role / db_file_name(role), f"base {role}".encode())
    write(state / "registry" / "snapshots" / "registry.1.manual.snapshot.db", b"snap")
    write(state / "registry" / "backups" / "registry.bak.db", b"backup")
    write(state / "access" / "pending_payloads" / "p-1.json", "{}")
    return prod, state


_NEVER_RETIRED = ("registry/registry.db.bak", "assessment/evidence/run-1/result.json", "log/mainhost.log",
                  "epoptis/observer.json", "deployment-binding.json")


def _never_retired(state: Path) -> dict[str, bytes]:
    for relative in _NEVER_RETIRED:
        write(state / relative, f"keep {relative}")
    return {relative: (state / relative).read_bytes() for relative in _NEVER_RETIRED}


@contextmanager
def _retirement(prod: Path, state: Path):
    """Yields (plan, finish): `finish()` runs Invoke-Retirement and returns its outcome."""
    script = _RETIRE_HARNESS.format(common=COMMON, prod=prod, state=state, attempt=_RETIRE_ATTEMPT)
    process = subprocess.Popen([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
    try:
        line = process.stdout.readline()
        assert line, process.stderr.read()
        plan = json.loads(line)

        def finish() -> dict:
            process.stdin.write("\n")
            process.stdin.flush()
            outcome = process.stdout.readline()
            assert outcome, process.stderr.read()
            return json.loads(outcome)

        yield plan, finish
        process.communicate(timeout=120)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def _relative(prod: Path, state: Path, path: str) -> str:
    full = Path(path)
    for root, name in ((prod, "prod"), (state, "state")):
        if full.is_relative_to(root):
            return f"{name}/{full.relative_to(root).as_posix()}"
    raise AssertionError(path)


_EXPECTED_RETIRE = {
    ("tree", "prod/releases/old"), ("generation", "state/generations/old"),
    ("record", "prod/release-ops/generation-frozen/old.json"), ("tree", "prod/releases/pre"),
    ("base", "state/registry/registry.db"), ("base", "state/registry/snapshots"), ("base", "state/registry/backups"),
    ("base", "state/governance/governance.db"), ("base", "state/access/access.db"),
    ("base", "state/access/pending_payloads"), ("base", "state/assessment/assessment.db"),
    ("record", "prod/release-ops/generation-frozen/base.json"),
}


def _receipt_of(prod: Prod, tag: str) -> dict:
    [doc] = _receipts_of(prod, tag)
    return doc


def _receipts_of(prod: Prod, tag: str) -> list[dict]:
    """Every receipt of `tag`, oldest first (an attempt id starts with its UTC stamp)."""
    found = [json.loads(p.read_text(encoding="utf-8")) for p in (prod.root / "release-ops").glob("*.json")]
    return sorted((doc for doc in found if doc.get("tag") == tag), key=lambda doc: doc["attempt_id"])


def _next_candidate(prod: Prod, prepared: Path, tag: str) -> Path:
    candidate = prod.root / "releases" / tag
    _copy_release(prepared, candidate)
    _rewrite_manifest(candidate, tag=tag)
    _reseal_inventory(candidate)
    return candidate


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
class TestGenerationFreeze:
    """`Enter-GenerationFreeze` (release-common.ps1) in a real pwsh over real
    stores: the record PowerShell writes, the handles it keeps, what they
    exclude and what they still allow."""

    def test_the_freeze_excludes_writers_admits_byte_readers_and_records_the_bytes(self, tmp_path, quiet_state):
        from os_organism.persistence import store_generation

        prod_root, state = _freeze_state(tmp_path, quiet_state)
        registry = state / "registry" / db_file_name("registry")
        go = tmp_path / "go"
        early = subprocess.Popen([sys.executable, "-c", _WRITER_ATTEMPT, str(registry), str(go)],
                                 stdout=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
        try:
            before = _tree_bytes(state)
            with _frozen(prod_root, state, "base") as frozen:
                assert frozen["state"] == "FROZEN", frozen
                record_path = Path(frozen["record"])
                assert record_path == prod_root / "release-ops" / "generation-frozen" / "base.json"
                record = store_generation.read_freeze_record(record_path)     # (e) the Python reader accepts it
                assert record.complete and record.generation == "base" and record.operation_kind == "release"
                assert store_generation.frozen_integrity_problem(state, record) is None
                assert sha(record_path) == frozen["sha256"]
                names = {(f.role, f.name) for f in record.files}
                assert ("registry", "snapshots/registry.20261126T000000Z.v1.manual.snapshot.db") in names
                assert ("access", "pending_payloads/p-1.json") in names
                assert not any(name.endswith("operator-notes.txt") for _role, name in names)
                for item in record.files:                                         # (d) a byte reader reads all
                    data = (state / item.role / item.name).read_bytes()
                    assert len(data) == item.bytes and hashlib.sha256(data).hexdigest() == item.sha256
                with closing(sqlite3.connect(registry, timeout=1)) as conn:      # (c) a writer opened now
                    with pytest.raises(sqlite3.OperationalError, match="readonly"):
                        conn.execute("CREATE TABLE intruder (x)")
                go.touch()                                                         # (c) one started before
                out, _ = early.communicate(timeout=120)
                assert out.startswith("REFUSED"), out
                after = _tree_bytes(state)
                assert {k: after[k] for k in before} == before, "a held file changed"
                for name in set(after) - set(before):   # what a read-only fallback open may leave
                    assert name.endswith("-shm") or (name.endswith("-wal") and not after[name]), name
        finally:
            if early.poll() is None:
                early.kill()
                early.communicate()

    @pytest.mark.parametrize("file,data,named", [
        ("registry/registry.db-wal", b"x" * 32, "bytes of WAL: the store is not at rest"),
        ("governance/governance.db-journal", b"", "is a rollback journal"),
        ("access/recovery_breaker.access.json", b"{}", "is a recovery marker"),
        ("assessment/PANIC_recovery.assessment.marker", b"", "is a recovery marker"),
    ], ids=["wal", "journal", "breaker", "panic"])
    def test_a_generation_that_is_not_at_rest_ends_the_freeze(self, tmp_path, quiet_state, file, data, named):
        from os_organism.persistence import store_generation

        prod_root, state = _freeze_state(tmp_path, quiet_state)
        write(state / file, data)
        before = _tree_bytes(state)
        with _frozen(prod_root, state, "base") as ended:
            assert ended["state"] == "ENDED" and named in ended["error"], ended
            assert ended["written"] is True
        record = store_generation.read_freeze_record(prod_root / "release-ops" / "generation-frozen" / "base.json")
        assert not record.complete and record.files == ()     # written first, never completed
        assert _tree_bytes(state) == before, "no remedy is attempted"

    def test_a_pre_generation_write_after_the_handles_are_released_is_shown_at_the_return(
            self, prod, store, source, prepared, tmp_path):
        """(The accepted residual: shown, not prevented) r1 -> v2.0.0;
        between the release of the freeze handles and the cut-over call, a
        process on r1's (pre-generation) interpreter writes the base with
        plain SQLite. The release still passes; the return to r1 by v2.0.0's
        switch-back shows the base differing from base.json as INTEGRITY
        WARNING, names the written store, and goes on only on y."""
        candidate = _build_case(prod, store, prepared, tmp_path)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t1"
        writer = temp / "late_write.py"
        write(writer, "import sqlite3, sys\n"
                      "conn = sqlite3.connect(sys.argv[1])\n"
                      "conn.execute(\"INSERT INTO subjects (subject_identity, subject_json) VALUES (?, '{}')\", "
                      "('sha256:' + 'c' * 64,))\n"
                      "conn.commit()\nconn.close()\n")
        python = prod.root / "releases" / "r1" / ".venv" / "Scripts" / "python.exe"
        base = prod.state / "assessment" / db_file_name("assessment")
        # Only the first release of the handles is the one before the cut-over call (the end releases again).
        seam = ("$exitFreeze = ${function:Exit-GenerationFreeze}; function Exit-GenerationFreeze { & $exitFreeze; "
                "if (Get-Variable -Name LateWritten -Scope Global -ErrorAction Ignore) { return }; $global:LateWritten = $true; "
                f"& '{python}' -I '{writer}' '{base}'; if ($LASTEXITCODE -ne 0) {{ [Environment]::Exit(8) }} }}")
        result = _seamed_flow(prod, candidate, "v2.0.0", commit_id, "r1", temp, "v2.0.0\n", seam)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert _receipt_of(prod, "v2.0.0")["terminal"] == "PASS" and prod.junctions() == ("v2.0.0", "r1")
        sql = "SELECT count(*) FROM subjects WHERE subject_identity = 'sha256:" + "c" * 64 + "'"
        assert _live(prod, "assessment", sql) == [(1,)] and _live(prod, "assessment", sql, "v2.0.0") == [(0,)]

        _reseal_inventory(prod.root / "releases" / "r1")     # the case wrote r1's stop stub
        back = _capable_tool(prod, "switch-back.ps1", tmp_path / "back", "y\ny\n")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        out = back.stdout
        assert "[target] INTEGRITY WARNING: base differs from its freeze record" in out
        assert "assessment/assessment.db: " in out
        assert prod.junctions() == ("r1", "v2.0.0")
        [record] = _cutover_records(prod)
        assert (record["outcome"], record["answers"]["integrity"]) == ("CONFIRMED", "y")

    def test_a_capable_open_of_a_frozen_generation_is_refused(self, tmp_path, monkeypatch):
        """(b) The active, capable release opening its own generation once
        FREEZE step 2 wrote the record: GENERATION_FROZEN, in-process."""
        from os_organism.persistence import store_generation
        from os_organism.persistence.tests.test_state_root import (
            build_generation,
            capable_release,
        )

        prod_root, state = tmp_path / "prod", tmp_path / "state"
        capable_release(prod_root)
        monkeypatch.setattr(sr, "_code_root", lambda: prod_root / "current")
        monkeypatch.setattr(sr, "resolve_state_root", lambda **_: state)
        mark_state_root(state)
        generation = build_generation(state, "r1")
        store = generation / "registry" / "registry.db"
        assert sr.admit_state_path(store) is not None
        with _frozen(prod_root, generation, "r1") as frozen:
            assert frozen["state"] == "FROZEN", frozen
            record = store_generation.read_freeze_record(Path(frozen["record"]))
            assert store_generation.frozen_integrity_problem(generation, record) is None
            with pytest.raises(sr.GenerationRefused) as caught:
                sr.admit_state_path(store)
            assert caught.value.code == sr.GENERATION_FROZEN


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestCapableAttemptEnd:
    """A capable candidate's flow end to end: the snapshots left in the manual
    pool, FREEZE after them, an end before SWITCH (here: a build that cannot run on
    an unmarked root), and every way that end leaves the frozen outgoing
    generation."""

    def test_a_proven_freeze_is_thawed_and_production_may_restart(self, prod, store, source, prepared, tmp_path):
        candidate = _capable_candidate(prod, store, prepared)
        before = _tree_bytes(prod.state)
        result = _run_capable(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t")
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "is capable of store generations" in out
        assert "[SNAPSHOTTED]" in out and out.index("[SNAPSHOTTED]") < out.index("[FROZEN] base (") < out.index("[REHEARSED]")
        # On this unmarked root the build cannot place the candidate's stores in a generation and ends
        # before SWITCH.
        assert "    | release-build | FAILED | " in out
        assert "[FAILED_AFTER_STOP] the store generation of releases\\v2.0.0 was not built and proven" in out
        assert "    freeze     integrity proven: every file of the outgoing generation base equals its freeze record" in out
        assert f"    freeze     thawed: {_freeze_record(prod)} removed" in out
        # A capable attempt names the full start (Write-StartHint), not a bare `start`.
        assert "next (services are NOT started by this tool)" in out and "    restart    " not in out
        assert "[cutover]" not in out and not _freeze_record(prod).exists()
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"]) == ("FAILED_AFTER_STOP", "BUILDING")
        assert receipt["generation"]["outgoing"] == "base" and len(receipt["generation"]["freeze_sha256"]) == 64
        assert len(_snapshots(prod)) == 4 and all(item["path"].endswith(".manual.snapshot.db") for item in receipt["snapshots"])
        seen = {item["what"]: item["value"] for item in receipt["observations"]}
        assert seen["outgoing generation at the end"]["integrity"] == "PROVEN"
        assert prod.junctions() == ("r1", None) and not prod.journal.exists() and not prod.release_lock.exists()
        after = _tree_bytes(prod.state)
        assert {k: v for k, v in after.items() if "/snapshots/" not in k and k in before} == {
            k: v for k, v in before.items() if "/snapshots/" not in k}

    def test_a_file_held_for_writing_ends_the_attempt_and_stays_frozen_when_declined(
            self, prod, store, source, prepared, tmp_path):
        """(a) An open read-write connection appears between the snapshots
        and FREEZE: the attempt ends; the record was written but never
        completed, so integrity is not proven; declined, it stays frozen and
        no restart is offered."""
        candidate = _capable_candidate(prod, store, prepared)
        held = []

        def hold() -> None:
            connection = sqlite3.connect(prod.state / "registry" / db_file_name("registry"))
            connection.execute("SELECT 1").fetchone()
            held.append(connection)

        try:
            result = _flow_answering(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                                     [("[confirm]", None, "v2.0.0"), ("[freeze] folding", hold, None),
                                      ("[freeze] thaw", None, "n")])
        finally:
            for connection in held:
                connection.close()
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "is held for writing; the outgoing generation is not at rest" in result.stderr
        assert "[FROZEN]" not in out and "[REHEARSED]" not in out
        assert "    freeze     integrity not proven for the outgoing generation base:" in out
        assert "is incomplete: it lists no hashed files" in out
        assert "proven: every file" not in out
        assert f"    frozen     the outgoing generation base stays frozen ({_freeze_record(prod)})" in out
        assert "    restart    " not in out
        assert _freeze_record(prod).exists()
        assert json.loads(_freeze_record(prod).read_text(encoding="utf-8"))["complete"] is False
        assert prod.junctions() == ("r1", None) and not prod.release_lock.exists()

    def test_a_changed_generation_warns_and_thaws_only_on_yes(self, prod, store, source, prepared, tmp_path):
        """A complete record whose files differ at the end: INTEGRITY WARNING
        with the file, thawed on y, and only then the restart line. Seam
        (`_run_seamed_flow`): the release of the handles also changes a file,
        which no real process can do while they are held."""
        candidate = _capable_candidate(prod, store, prepared, stop_stub=False)
        registry = prod.state / "registry" / db_file_name("registry")
        seam = ("function Exit-GenerationFreeze { foreach ($s in @($script:GenerationFreeze.Handles)) { $s.Dispose() }; "
                "$script:GenerationFreeze.Handles.Clear(); "
                "if (-not (Get-Variable -Name Changed -Scope Script -ErrorAction Ignore)) { $script:Changed = $true; "
                f"[IO.File]::AppendAllText('{registry}', 'x') }} }};")
        result = _run_seamed_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                                  "v2.0.0\ny\n", _IDLE_TABLE, seam)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "    freeze     INTEGRITY WARNING: the outgoing generation base differs from its freeze record" in out
        assert "    differs    registry/registry.db: " in out
        assert f"    freeze     thawed: {_freeze_record(prod)} removed" in out
        # The full start (Write-StartHint), not a bare `start`.
        assert "next (services are NOT started by this tool)" in out and "    restart    " not in out
        assert not _freeze_record(prod).exists()
        seen = {item["what"]: item["value"] for item in _receipt(prod)["observations"]}
        assert (seen["outgoing generation at the end"]["integrity"], seen["outgoing generation at the end"]["thawed"]) == (
            "DIFFER", True)


@pytest.mark.os_organism_proof("dev.release_tooling.non_vacuity")
class TestCapableBuild:
    """The flow end to end on production-shaped stores with a
    pre-generation outgoing release: BUILD before the cut-over, no
    migration in place, the generation the new release then runs on."""

    def test_a_pending_migration_is_built_into_the_generation_and_the_release_starts_on_it(
            self, prod, store, source, prepared, tmp_path):
        """(a) Access one migration behind: the rehearsal records it, the
        build migrates the generation's copy, the flow switches and starts
        without a migration in place; the base stores stay byte for byte as
        frozen, and the new release opens its own generation."""
        from os_organism.persistence import store_generation

        newest = _access_behind(prod, tmp_path)
        candidate = _build_case(prod, store, prepared, tmp_path)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        temp = tmp_path / "t"
        result = _run_capable(prod, candidate, commit_id, temp)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        order = ["[FROZEN] base (", "[REHEARSED]", "[build] ", "    | release-build | 8 complete", "[BUILT] ",
                 "still equals its freeze record", "[cutover]", "[SWITCHED]", "[start]"]
        assert [out.index(mark) for mark in order] == sorted(out.index(mark) for mark in order)
        assert "[migrate]" not in out and "[MIGRATED]" not in out
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"]) == ("PASS", "VERIFIED") and "migration" not in receipt
        assert receipt["generation"]["candidate"] == {"id": "v2.0.0", "state": "COMPLETE"}
        assert prod.junctions() == ("v2.0.0", "r1")
        generation = prod.state / "generations" / "v2.0.0"
        assert store_generation.validity_problem(generation, release_id="v2.0.0", commit=commit_id) is None
        assert store_generation.build_integrity_problem(generation) is None
        assert _generation_record(prod, "v2.0.0")["built_from"] == "base"
        record = store_generation.read_freeze_record(_freeze_record(prod))
        assert store_generation.frozen_integrity_problem(prod.state, record) is None, "the base stores changed"
        opened = _candidate_opens(prod, candidate, temp / "open")
        assert opened["access"]["admitted"] and opened["access"]["version"] == newest
        assert Path(opened["access"]["db"]) == generation / "access" / db_file_name("access")

    def test_a_cross_role_fault_ends_the_build_at_step_5_before_the_switch(
            self, prod, store, source, prepared, tmp_path):
        """(b) The build's conformity (classify + the start preflight's
        cross-role owner checks) finds the orphan: the attempt ends before
        SWITCH, the BUILDING generation stays for the next attempt, the
        untouched base thaws as proven, and the full start command is named."""
        _ghost_client(prod, tmp_path)
        candidate = _build_case(prod, store, prepared, tmp_path)
        temp = tmp_path / "t"
        result = _run_capable(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), temp)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "    | release-build | FAILED | BUILD_NOT_CONFORMANT | " in out and "step 5: " in out
        assert "cross_db_fk_inconsistency" in out
        assert "    diagnosis  release-build ended: release-build | FAILED | BUILD_NOT_CONFORMANT" in out
        assert "[cutover]" not in out and "[BUILT]" not in out
        assert "    freeze     integrity proven: every file of the outgoing generation base equals its freeze record" in out
        assert "next (services are NOT started by this tool)" in out and "    restart    " not in out
        assert f"    rerun      a rerun of v2.0.0 needs the candidate tree {candidate} removed first" in out
        assert _generation_record(prod, "v2.0.0")["state"] == "BUILDING"
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"]) == ("FAILED_AFTER_STOP", "BUILDING")
        assert prod.junctions() == ("r1", None) and not prod.journal.exists() and not _freeze_record(prod).exists()
        # Thawed at the end, without -Resume: the outgoing release's own code opens its base again.
        base = json.loads(_release_python(prod, prod.root / "releases" / "r1", temp, _OPENS_ITS_BASE))
        assert base["admitted"] and Path(base["db"]) == prod.state / "access" / db_file_name("access")

    def test_an_outgoing_file_changed_before_the_switch_ends_the_attempt(
            self, prod, store, source, prepared, tmp_path):
        """(d) Frozen integrity through the held handles finds a changed
        outgoing file after a complete build: no switch; the end compares
        again, warns, thaws on y and names the full start. Seam
        (`_run_seamed_flow`): one held handle is let go, its file changed and
        held again -- what no process can do while the handle is held."""
        candidate = _build_case(prod, store, prepared, tmp_path, stop_stub=False)
        seam = ("$heldDifferences = ${function:Get-HeldFreezeDifferences}; "
                "function Get-HeldFreezeDifferences { "
                "$f = @($script:GenerationFreeze.Files | Where-Object { $_.Name -ceq 'registry.db' })[0]; "
                "$f.Stream.Dispose(); [IO.File]::AppendAllText($f.Path, 'x'); "
                "$f.Stream = [IO.File]::Open($f.Path, 'Open', 'Read', 'Read'); "
                "$script:GenerationFreeze.Handles.Add($f.Stream); & $heldDifferences };")
        result = _run_seamed_flow(prod, candidate, git(source, "rev-parse", "v2.0.0^{commit}"), tmp_path / "t",
                                  "v2.0.0\ny\n", _IDLE_TABLE, seam)
        assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
        out = result.stdout
        assert "[BUILT] " in out and "[cutover]" not in out
        assert "    diagnosis  the outgoing generation base changed while frozen: registry/registry.db: " in out
        assert "    freeze     INTEGRITY WARNING: the outgoing generation base differs from its freeze record" in out
        assert f"    freeze     thawed: {_freeze_record(prod)} removed" in out
        assert "next (services are NOT started by this tool)" in out
        receipt = _receipt(prod)
        assert (receipt["terminal"], receipt["phase"], receipt["generation"]["candidate"]["state"]) == (
            "FAILED_AFTER_STOP", "BUILT", "COMPLETE")
        assert prod.junctions() == ("r1", None)
        assert _generation_record(prod, "v2.0.0")["state"] == "COMPLETE", "an unactivated COMPLETE generation stays"

    def test_a_second_release_builds_from_the_outgoing_generation_never_from_base(
            self, prod, store, source, prepared, tmp_path):
        """(f) r1 -> v2.0.0 builds generations\\v2.0.0 from base; then
        v2.0.0 (capable, current) -> v2.0.2 (capable): FREEZE and the build
        take generations\\v2.0.0, never base, which stays as the first
        release froze it."""
        from os_organism.persistence import store_generation

        candidate = _build_case(prod, store, prepared, tmp_path)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        first = _run_capable(prod, candidate, commit_id, tmp_path / "t1")
        assert first.returncode == EXIT_OK, first.stdout + first.stderr
        base_before = _tree_bytes(prod.state / "registry")
        second_candidate = _next_candidate(prod, prepared, "v2.0.2")
        for receipt in (prod.root / "release-ops").glob("*.json"):
            receipt.rename(receipt.with_suffix(".first"))
        temp = tmp_path / "t2"
        temp.mkdir()
        result = _run_next_flow(prod, second_candidate, commit_id, "v2.0.0", temp)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        assert f"[FROZEN] v2.0.0 ({prod.state / 'generations' / 'v2.0.0'}): " in out
        receipt = _receipt(prod)
        assert receipt["generation"]["outgoing"] == "v2.0.0"
        assert receipt["generation"]["candidate"] == {"id": "v2.0.2", "state": "COMPLETE"}
        assert _generation_record(prod, "v2.0.2")["built_from"] == "v2.0.0"
        frozen = prod.root / "release-ops" / "generation-frozen" / "v2.0.0.json"
        record = store_generation.read_freeze_record(frozen)
        assert store_generation.frozen_integrity_problem(prod.state / "generations" / "v2.0.0", record) is None
        # A capable outgoing retires the base layout after the proven start; it was
        # never this build's source (built_from and the record above), and it is listed as retired.
        retired = {item["path"] for item in receipt["generation"]["retire"]["items"]}
        assert str(prod.state / "registry" / db_file_name("registry")) in retired
        assert set(base_before) and not (prod.state / "registry" / db_file_name("registry")).exists()
        assert prod.junctions() == ("v2.0.2", "v2.0.0")


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
class TestRecordMembershipContract:
    """The PowerShell base-store list and record membership
    (release-common.ps1) bind to persistence store_generation."""

    _NAMES = ["registry.db", "registry.db-wal", "registry.db-shm", "registry.db-journal", "REGISTRY.DB",
              "snapshots", "backups", "pending_payloads", "recovery_breaker.registry.json",
              "PANIC_recovery.registry.marker", "notes.txt", "registry.db.bak", "access.db"]

    def test_the_base_store_list_is_store_generation_s(self, tmp_path):
        from os_organism.persistence import store_generation

        roles = sorted(store_generation.GENERATION_ROLES)
        pairs = [(role, name) for role in roles for name in self._NAMES + [f"{role}.db", f"{role}.db-wal"]]
        script = (f". '{COMMON}'; " + "; ".join(
            f"[Console]::Out.WriteLine('{role}|{name}|' + (Test-BaseStoreName '{role}' '{name}'))"
            for role, name in pairs))
        result = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                                text=True, timeout=120, creationflags=NO_WINDOW)
        assert result.returncode == 0, result.stderr
        seen = {tuple(line.split("|")[:2]): line.split("|")[2] == "True" for line in result.stdout.splitlines()}
        assert seen == {(role, name): store_generation.is_base_store(role, [name]) for role, name in pairs}

    def test_a_record_of_the_flow_s_membership_is_one_the_build_accepts(self, tmp_path, quiet_state):
        """Snapshots, backups and payloads in the base layout: FREEZE lists
        them, frozen_integrity accepts the record, and the build copies only
        each <role>.db and the pending payloads."""
        from os_organism.persistence import generation_build, store_generation

        prod_root, state = _freeze_state(tmp_path, quiet_state)
        write(state / "registry" / "backups" / "registry.20261126.bak", b"backup")
        with _frozen(prod_root, state, "base") as frozen:
            assert frozen["state"] == "FROZEN", frozen
            record = store_generation.read_freeze_record(Path(frozen["record"]))
        assert store_generation.frozen_integrity_problem(state, record) is None
        listed = {(f.role, f.name) for f in record.files}
        assert ("registry", "backups/registry.20261126.bak") in listed
        copied = {(f.role, f.name) for f in record.files if not generation_build._not_copied(f)}
        assert copied == {(role, db_file_name(role)) for role in store_generation.GENERATION_ROLES} | {
            ("access", "pending_payloads/p-1.json")}


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
class TestCommittedCapabilityFile:
    """The capability file is committed, so every release
    materialized from this code is capable; a fixture repo carries it only
    when `build_repo(capable=True)` asks, and both readers then agree."""

    def test_build_repo_leaves_the_committed_file_out_unless_asked(self, tmp_path):
        from os_organism.persistence import store_generation

        assert store_generation.CAPABILITY_FILE == _CAPABILITY
        committed = REPO_ROOT / _CAPABILITY
        assert committed.is_file() and committed.stat().st_size == 0
        plain = build_repo(tmp_path / "plain", caddy_lock=False)
        capable = build_repo(tmp_path / "capable", caddy_lock=False, capable=True)
        assert not (plain / _CAPABILITY).exists()
        assert (capable / _CAPABILITY).read_bytes() == b""
        assert git(capable, "ls-files", "--", _CAPABILITY.as_posix()) == _CAPABILITY.as_posix()
        # Nothing else of tools/release differs between the two.
        listing = {repo: sorted(p.name for p in (repo / "tools" / "release").iterdir()) for repo in (plain, capable)}
        assert listing[capable] == sorted(listing[plain] + [_CAPABILITY.name])
        python = {repo: store_generation.tree_is_capable(repo) for repo in (plain, capable)}
        script = (f". '{COMMON}'; " + "; ".join(
            f"[Console]::Out.WriteLine('{name}|' + (Test-StoreGenerationsCapable '{repo}'))"
            for name, repo in (("plain", plain), ("capable", capable))))
        result = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                                text=True, timeout=120, creationflags=NO_WINDOW)
        assert result.returncode == 0, result.stderr
        powershell = dict(line.split("|") for line in result.stdout.splitlines() if "|" in line)
        assert python == {plain: False, capable: True}
        assert powershell == {"plain": "False", "capable": "True"}


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestRetirementRules:
    """`Get-RetirementPlan` and `Invoke-Retirement` (release-common.ps1) in a
    real pwsh holding the release lock, on a scratch layout."""

    def test_the_list_and_its_execution_leave_two_trees_and_two_generations(self, tmp_path):
        prod, state = _retire_layout(tmp_path)
        kept = _never_retired(state)
        with _retirement(prod, state) as (plan, finish):
            assert {(item["kind"], _relative(prod, state, item["path"])) for item in plan} == _EXPECTED_RETIRE
            marked = {_relative(prod, state, item["path"]) for item in plan if item["marked"]}
            assert marked == {"state/generations/old"}
            assert all(item["identity"].startswith(("dir;", "file;")) for item in plan)
            done = finish()
        assert done["State"] == "DONE" and not done["Remaining"], done
        assert sorted(p.name for p in (prod / "releases").iterdir()) == ["v-cand", "v-out"]
        assert sorted(p.name for p in (state / "generations").iterdir()) == ["v-cand", "v-out"]
        assert sorted(p.name for p in (prod / "release-ops" / "generation-frozen").iterdir()) == ["v-out.json"]
        assert {relative: (state / relative).read_bytes() for relative in _NEVER_RETIRED} == kept
        assert (state / sr.PRODUCTIVE_MARKER_NAME).is_file()
        assert sorted(p.name for p in (state / "registry").iterdir()) == ["registry.db.bak"]

    @pytest.mark.parametrize("change", ["added", "replaced"])
    def test_a_list_that_changed_after_the_confirmation_deletes_nothing(self, tmp_path, change):
        """(d) a release tree added since the confirmation; (e) a generation
        replaced under the same name with the same record bytes."""
        prod, state = _retire_layout(tmp_path)
        with _retirement(prod, state) as (plan, finish):
            if change == "added":
                write(prod / "releases" / "late" / "release.json", json.dumps({"tag": "late"}))
            else:
                old = state / "generations" / "old"
                record = (old / "generation.json").read_bytes()
                shutil.rmtree(old)
                write(old / "generation.json", record)
            before = {item["path"] for item in plan}
            done = finish()
        assert done["State"] == "RETENTION_PENDING" and not done["Removed"], done
        assert "the retirement list changed since the confirmation" in done["Reasons"][0]
        assert sorted(done["Remaining"]) == sorted(before)
        assert all(Path(path).exists() for path in before), "nothing was deleted"

    def test_a_reparse_point_or_a_held_file_inside_an_item_keeps_it_pending(self, tmp_path):
        """(f) A junction inside one tree: that tree is skipped, its target is
        untouched. A file held open inside another: that item stays, no
        process is ended. Everything else is retired."""
        prod, state = _retire_layout(tmp_path)
        outside = tmp_path / "outside"
        write(outside / "precious.txt", "never deleted")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(prod / "releases" / "old" / "link"), str(outside)],
                       check=True, capture_output=True, creationflags=NO_WINDOW)
        held = open(prod / "releases" / "pre" / "os_organism" / "core.py", "rb")   # no FILE_SHARE_DELETE
        try:
            with _retirement(prod, state) as (_plan, finish):
                done = finish()
        finally:
            held.close()
        assert done["State"] == "RETENTION_PENDING", done
        assert sorted(_relative(prod, state, p) for p in done["Remaining"]) == ["prod/releases/old", "prod/releases/pre"]
        assert any("a reparse point inside" in why for why in done["Reasons"])
        assert any("no process was ended" in why for why in done["Reasons"])
        assert (outside / "precious.txt").read_text() == "never deleted"
        assert not (state / "generations" / "old").exists() and not (state / "registry" / "registry.db").exists()


@pytest.mark.os_organism_proof("dev.release_tooling.non_vacuity")
class TestRetirementChain:
    """(a, b, c, f) Three capable releases end to end on production-shaped
    stores: r1 (pre-generation) -> v2.0.0 -> v2.0.2 -> v2.0.3."""

    def test_three_releases_retire_down_to_two_trees_and_two_generations(self, prod, store, source, prepared, tmp_path):
        from os_organism.persistence import store_generation

        candidate = _build_case(prod, store, prepared, tmp_path)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        kept = _never_retired(prod.state)
        # (a) the first capable release from a pre-generation outgoing retires nothing.
        first = _run_capable(prod, candidate, commit_id, tmp_path / "t1")
        assert first.returncode == EXIT_OK, first.stdout + first.stderr
        assert "    retire     (nothing: no release tree, store generation or base store is retired" in first.stdout
        assert "[retire] nothing to retire" in first.stdout
        retire = _receipt_of(prod, "v2.0.0")["generation"]["retire"]
        assert (retire["items"], retire["state"]) == ([], "NONE")
        record = store_generation.read_freeze_record(_freeze_record(prod))
        assert store_generation.frozen_integrity_problem(prod.state, record) is None, "the base is untouched"

        # (b) capable -> capable: the base (closed list), base.json and the pre-generation trees go;
        # (f) a file held open inside r2 keeps r2 pending; the release still passes.
        second = _next_candidate(prod, prepared, "v2.0.2")
        held = open(prod.root / "releases" / "r2" / "os_organism" / "core.py", "rb")
        try:
            result = _run_next_flow(prod, second, commit_id, "v2.0.0", tmp_path / "t2")
        finally:
            held.close()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        for line in (f"    retire     tree {prod.root / 'releases' / 'r1'}", f"    retire     tree {prod.root / 'releases' / 'r2'}",
                     f"    retire     base {prod.state / 'registry' / db_file_name('registry')}",
                     f"    retire     record {prod.root / 'release-ops' / 'generation-frozen' / 'base.json'}"):
            assert line in out, line
        assert "and retiring the " in out and out.index("    retire     ") < out.index("[confirm]")
        receipt = _receipt_of(prod, "v2.0.2")
        assert receipt["terminal"] == "PASS"
        assert receipt["generation"]["retire"]["state"] == "RETENTION_PENDING"
        assert receipt["generation"]["retire"]["remaining"] == [str(prod.root / "releases" / "r2")]
        assert not (prod.root / "releases" / "r1").exists() and not _freeze_record(prod).exists()
        for role in store_generation.GENERATION_ROLES:
            assert not (prod.state / role / db_file_name(role)).exists(), role
        assert {relative: (prod.state / relative).read_bytes() for relative in _NEVER_RETIRED} == kept

        # (c) a third release retires the oldest capable release (tree, generation, record) and the
        # pending r2, which its confirmation lists: two trees and two generations remain.
        third = _next_candidate(prod, prepared, "v2.0.3")
        result = _run_next_flow(prod, third, commit_id, "v2.0.2", tmp_path / "t3")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        attempt = receipt["attempt_id"]
        assert f"    retire     tree {prod.root / 'releases' / 'r2'} (left RETENTION_PENDING by {attempt})" in out
        assert (f"    retire     generation {prod.state / 'generations' / 'v2.0.0'} (was active after its build: "
                "its later writes exist nowhere else)") in out
        assert f"    retire     record {prod.root / 'release-ops' / 'generation-frozen' / 'v2.0.0.json'}" in out
        assert _receipt_of(prod, "v2.0.3")["generation"]["retire"]["state"] == "DONE"
        assert sorted(p.name for p in (prod.root / "releases").iterdir()) == ["v2.0.2", "v2.0.3"]
        assert sorted(p.name for p in (prod.state / "generations").iterdir()) == ["v2.0.2", "v2.0.3"]
        assert sorted(p.name for p in (prod.root / "release-ops" / "generation-frozen").iterdir()) == ["v2.0.2.json"]
        assert prod.junctions() == ("v2.0.3", "v2.0.2")
        assert {relative: (prod.state / relative).read_bytes() for relative in _NEVER_RETIRED} == kept

    @_on_capable_releases(current="r1")
    def test_after_a_return_to_gen1_gen3_builds_from_gen1_and_retires_gen2(self, prod, store, tmp_path):
        """Gen1 r1 -> Gen2 r2 -> the standalone return to r1 (`built`, every
        step by the product) -> Gen3 r3. r1 writes after the return; r3 is
        built from r1's generation and holds that write; r3's confirmation
        lists r2 (tree, generation marked as active after its build, freeze
        record) and the retirement removes it."""
        _on_built_world(prod, store, "r1", "r2")
        written = _assessment_subject(prod.state / "generations" / "r1" / "assessment" / db_file_name("assessment"), "a")
        third, commit_id = _built_candidate(prod, "r3")
        result = _run_next_flow(prod, third, commit_id, "r1", tmp_path / "t3")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        for line in (f"    retire     tree {prod.root / 'releases' / 'r2'}",
                     f"    retire     generation {prod.state / 'generations' / 'r2'} (was active after its build: "
                     "its later writes exist nowhere else)",
                     f"    retire     record {prod.root / 'release-ops' / 'generation-frozen' / 'r2.json'}"):
            assert line in out and out.index(line) < out.index("[confirm]"), line
        assert _generation_record(prod, "r3")["built_from"] == "r1"
        sql = f"SELECT subject_identity FROM subjects WHERE subject_identity = '{written}'"
        assert _live(prod, "assessment", sql, "r3") == [(written,)], "r1's write after the return is in Gen3"
        assert _receipt_of(prod, "r3")["terminal"] == "PASS"
        assert prod.junctions() == ("r3", "r1")
        assert sorted(p.name for p in (prod.state / "generations").iterdir()) == ["r1", "r3"]
        assert not (prod.root / "releases" / "r2").exists() and "r2.json" not in _frozen_names(prod)


# --------------------------------------------------------------------------- #
# The target's store generation at activation
# --------------------------------------------------------------------------- #

_FLOW_ATTEMPT = "20261018T000000Z-r2-0a1b2c3d"   # `_flow_lock`'s attempt


def _target_generation(prod: Prod, *, attempt: str = _FLOW_ATTEMPT, state: str = "COMPLETE",
                       commit: str | None = None) -> Path:
    """A capable r2 (its copy resealed) and its store generation in the
    case's state root, as a build of `attempt` leaves it."""
    release = prod.root / "releases" / "r2"
    _make_capable(release)
    _reseal_inventory(release)
    manifest = json.loads((release / "release.json").read_text(encoding="utf-8"))
    directory = prod.state / "generations" / "r2"
    for role in ("registry", "governance", "access", "assessment"):
        write(directory / role / db_file_name(role), b"")
    write(directory / "generation.json", json.dumps({
        "kind": "gepetto.store-generation", "schema_version": 1, "release_id": "r2",
        "commit": manifest["commit"] if commit is None else commit, "built_from": "base",
        "attempt_id": attempt, "state": state, "completed_at": "2026-10-18T00:00:00Z", "files": []}))
    return directory


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestAttemptTargetGeneration:
    """activate -ReleaseLock (inside a release attempt) of a capable target:
    its generation must be valid, this attempt's and unfrozen, and every
    file of it free; each refusal before the journal intent."""

    def test_the_attempt_s_own_valid_generation_is_activated(self, prod):
        prod.link("current", "r1")
        _flow_lock(prod)
        generation = _target_generation(prod)
        result = prod.run(ACTIVATE, "-Tag", "r2", "-ReleaseLock", "f" * 32)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"[target] the store generation {generation} is this attempt's" in result.stdout
        assert f"[fence] the target's store generation {generation}: every file free" in result.stdout
        assert prod.junctions() == ("r2", "r1")

    @pytest.mark.parametrize("break_it,named", [
        (lambda prod: _target_generation(prod, commit="e" * 40), "is not valid and COMPLETE: "),
        (lambda prod: _target_generation(prod, state="BUILDING"), "state BUILDING, not COMPLETE"),
        (lambda prod: _target_generation(prod, attempt="20261018T000000Z-r2-ffffffff"),
         "was built by attempt 20261018T000000Z-r2-ffffffff, not by this attempt " + _FLOW_ATTEMPT),
        (lambda prod: (_target_generation(prod),
                       write(prod.root / "release-ops" / "generation-frozen" / "r2.json", "{}")), "is frozen ("),
    ], ids=["invalid", "building", "foreign-attempt", "frozen"])
    def test_a_generation_that_is_not_the_attempt_s_valid_one_refuses_before_the_intent(self, prod, break_it, named):
        """(a) Each refusal: exit 2, no pointer changed, no journal written."""
        prod.link("current", "r1")
        _flow_lock(prod)
        break_it(prod)
        result = prod.run(ACTIVATE, "-Tag", "r2", "-ReleaseLock", "f" * 32)
        _refused_untouched(prod, result, ("r1", None))
        assert "activate: refused: " in result.stderr and named in result.stderr, result.stderr

    def test_a_holder_of_a_target_generation_file_ends_the_cut_over(self, prod):
        """(b) The fence's holder proof covers the target's generation."""
        prod.link("current", "r1")
        _flow_lock(prod)
        generation = _target_generation(prod)
        held = generation / "access" / db_file_name("access")
        with open(held, "rb"):
            result = prod.run(ACTIVATE, "-Tag", "r2", "-ReleaseLock", "f" * 32)
        _refused_untouched(prod, result, ("r1", None))
        assert f"activate: refused: BLOCKED: not provably free: {held} HELD" in result.stderr


# The Python side of the contract: the state root, the generation path and
# the freeze-record path as state_root / store_generation compute them for the
# case's instance, and validity_problem's verdict per generation.
_PYTHON_GENERATION_RULES = """\
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from os_organism.persistence import state_root, store_generation
prod, ids = Path(sys.argv[2]), sys.argv[3].split(",")
state = state_root.resolve_state_root()
out = {"state_root": str(state), "generation_dir": str(state_root.generation_dir(ids[0])),
       "freeze_record": str(store_generation.freeze_record_path(prod / "releases" / ids[0], ids[0])), "valid": {}}
for rid in ids:
    commit = json.loads((prod / "releases" / rid / "release.json").read_text(encoding="utf-8"))["commit"]
    out["valid"][rid] = store_generation.validity_problem(state / "generations" / rid, release_id=rid, commit=commit) is None
print(json.dumps(out))
"""


def _generation_variants(prod: Path, state: Path) -> list[str]:
    """One release per variant of the validity rule, with its generation."""
    variants = {
        "g-valid": {}, "g-extra-key": {"extra": 1}, "g-kind": {"kind": "other"},
        "g-version-bool": {"schema_version": True}, "g-version-2": {"schema_version": 2},
        "g-release-id": {"release_id": "g-other"}, "g-commit": {"commit": "e" * 40},
        "g-building": {"state": "BUILDING"}, "g-no-record": None, "g-missing-store": {},
    }
    for rid, overrides in variants.items():
        write(prod / "releases" / rid / "release.json", json.dumps({"commit": "c" * 40}))
        directory = state / "generations" / rid
        for role in _DB_NAMES:
            if not (rid == "g-missing-store" and role == "access"):
                write(directory / role / db_file_name(role), b"")
        if overrides is None:
            continue
        doc = {"kind": "gepetto.store-generation", "schema_version": 1, "release_id": rid, "commit": "c" * 40,
               "built_from": "base", "attempt_id": "a", "state": "COMPLETE", "completed_at": None, "files": []}
        doc.update(overrides)
        write(directory / "generation.json", json.dumps(doc))
    return list(variants)


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
class TestGenerationRulesContract:
    """Release-common's Get-StateRoot, generation path, freeze-record
    path and Get-GenerationProblem bind to persistence state_root and
    store_generation for the same instance and trees; its instance-file
    reader Get-MachineConfigFile binds to the config rule of
    paths.machine_config_dir (BL-203)."""

    def test_powershell_and_python_agree_on_paths_and_validity(self, tmp_path):
        prod, state = tmp_path / "prod", tmp_path / "state"
        write(prod / "instance" / "runtime.local.json", json.dumps({"paths": {"data_dir": state.as_posix()}}))
        ids = _generation_variants(prod, state)
        script = (f". '{COMMON}'; $s = Get-StateRoot '{prod}'; $out = [ordered]@{{ state_root = $s; "
                  f"generation_dir = (Get-GenerationDir $s '{ids[0]}'); freeze_record = (Get-FreezeRecordPath '{prod}' '{ids[0]}'); "
                  "valid = [ordered]@{} }; " + "; ".join(
                      f"$out.valid['{rid}'] = $null -eq (Get-GenerationProblem $s (Join-Path '{prod}\\releases' '{rid}'))"
                      for rid in ids) + "; $out | ConvertTo-Json -Compress")
        ps = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                            text=True, timeout=120, creationflags=NO_WINDOW)
        assert ps.returncode == 0, ps.stderr
        env = without_instance_roots(os.environ)
        env["OS_ORGANISM_INSTANCE_DIR"] = str(prod / "instance")
        py = subprocess.run([sys.executable, "-I", "-B", "-c", _PYTHON_GENERATION_RULES, str(REPO_ROOT), str(prod),
                             ",".join(ids)], env=env, capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW)
        assert py.returncode == 0, py.stderr
        ours, theirs = json.loads(ps.stdout), json.loads(py.stdout)
        for key in ("state_root", "generation_dir", "freeze_record"):
            assert os.path.normcase(os.path.abspath(ours[key])) == os.path.normcase(os.path.abspath(theirs[key])), key
        assert ours["valid"] == theirs["valid"]
        assert theirs["valid"]["g-valid"] and sum(theirs["valid"].values()) == 1, "the matrix must reach both verdicts"

    def test_the_machine_config_dir_reader_gives_the_python_rule_s_verdicts(self, tmp_path):
        """BL-203: Get-MachineConfigFile (the reader both fence paths use, no
        Python) answers every vector of the Python rule
        (`MACHINE_CONFIG_DIR_VECTORS`) with its verdict, and an instance
        file it cannot read, or whose `paths` is no object, is a refusal.
        Failure mechanism: a reader that read an invalid or unreadable value
        as UNSET would report the wrong cause (unset instead of the invalid
        value), and one that read it as SET would hand the probe a machine
        file MainHost never passes to the Observer."""
        cases = {name: ('{"paths": {"data_dir": "D:/state"}}' if raw is None
                        else '{"paths": {"data_dir": "D:/state", "machine_config_dir": %s}}' % raw, verdict)
                 for name, raw, verdict in _machine_config_dir_vectors()}
        cases |= {"no-paths": ("{}", "UNSET"), "unreadable": (None, "UNREADABLE"),
                  "not-json": ("{cut off", "UNREADABLE"), "paths-not-an-object": ('{"paths": []}', "PATHS")}
        for name, (text, _verdict) in cases.items():
            (tmp_path / name / "instance").mkdir(parents=True)
            if text is not None:
                (tmp_path / name / "instance" / "runtime.local.json").write_text(text, encoding="utf-8")
        script = (f". '{COMMON}'; $out = [ordered]@{{}}; foreach ($name in @({', '.join(repr(n) for n in cases)})) {{ "
                  f"try {{ $file = Get-MachineConfigFile (Join-Path '{tmp_path}' $name); "
                  "$out[$name] = if ($null -eq $file) { 'UNSET' } else { \"SET:$file\" } } "
                  "catch { $out[$name] = $(if (Test-Refused $_) { 'REFUSED:' } else { 'ERROR:' }) + $_.Exception.Message } }; "
                  "$out | ConvertTo-Json -Compress")
        ps = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                            text=True, timeout=120, creationflags=NO_WINDOW)
        assert ps.returncode == 0, ps.stderr
        answers = json.loads(ps.stdout)
        for name, (text, verdict) in cases.items():
            answer = answers[name]
            if verdict == "UNSET":
                assert answer == "UNSET", name
            elif verdict == "SET":
                directory = json.loads(text)["paths"]["machine_config_dir"]
                assert answer == f"SET:{directory}\\observer.local.json", name
            elif verdict == "INVALID":
                assert answer.startswith("REFUSED:paths.machine_config_dir in "), (name, answer)
            elif verdict == "UNREADABLE":
                assert answer.startswith("REFUSED:paths.machine_config_dir cannot be read: "), (name, answer)
                assert "is not a readable JSON object" in answer, (name, answer)
            else:
                assert answer.startswith("REFUSED:paths.machine_config_dir cannot be read: paths in "), (name, answer)
        assert {verdict for _text, verdict in cases.values()} >= {"UNSET", "SET", "INVALID"}


# --------------------------------------------------------------------------- #
# The standalone cut-over of a capable tool tree
# --------------------------------------------------------------------------- #

# The old (pre-generation) release's own interpreter opens its base stores.
_OPENS_ITS_BASE = """\
import json, sys
sys.path.insert(0, sys.argv[1])
from contextlib import closing
from os_organism.persistence import db_registry, state_root
from os_organism.persistence._db import connect_read
db = db_registry.DEFAULT_DB_REGISTRY["access"].db_path
marker = state_root.admit_state_path(db)
with closing(connect_read(db)) as conn:
    version = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
print(json.dumps({"db": str(db), "admitted": marker is not None, "version": version}))
"""


def _capable_tool(prod: Prod, tool: str, temp: Path, answers: str, *args: str) -> subprocess.CompletedProcess:
    """A release tool of the capable v2.0.0 tree, standalone (no flow lock),
    the operator's typed answers on stdin."""
    script = prod.root / "releases" / "v2.0.0" / "tools" / "release" / tool
    temp.mkdir(parents=True, exist_ok=True)
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
                           *args, "-ProdRoot", str(prod.root)], input=answers, capture_output=True, text=True,
                          env=child_env(temp), timeout=600, creationflags=NO_WINDOW)


def _first_capable_release(prod: Prod, store: Path, source, prepared: Path, tmp_path: Path, *, migrate: bool,
                           v1: bool = False) -> str:
    """r1 (pre-generation) -> v2.0.0 (capable), a real flow; production-shaped
    stores, Access one migration behind when `migrate`. `v1`: v2.0.0 is a
    capable release that predates the rename (layout Gepetto, `as_v1_release`)."""
    if migrate:
        _access_behind(prod, tmp_path)
    candidate = _build_case(prod, store, prepared, tmp_path)
    if v1:
        as_v1_release(candidate)
    commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
    first = _run_capable(prod, candidate, commit_id, tmp_path / "t1")
    assert first.returncode == EXIT_OK, first.stdout + first.stderr
    assert prod.junctions() == ("v2.0.0", "r1") and _freeze_record(prod).exists()
    # The case wrote r1's stop stub: r1 is resealed, so a return verifies it as a release.
    _reseal_inventory(prod.root / "releases" / "r1")
    return commit_id


def _cutover_records(prod: Prod) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((prod.root / "release-ops").glob("cutover-*.json"))]


def _frozen_names(prod: Prod) -> list[str]:
    return sorted(p.name for p in (prod.root / "release-ops" / "generation-frozen").glob("*.json"))


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestStandaloneCutover:
    """switch-back and activate of a capable tool tree outside a release
    attempt, end to end on production-shaped stores."""

    def test_a_return_and_a_reactivation_freeze_the_side_they_leave(self, prod, store, source, prepared, tmp_path):
        """(a) v2.0.0 -> r1: base integrity proven, the migrated Access store
        under POTENTIAL DATA LOSS, y: pointers moved, base.json gone,
        v2.0.0.json there, r1 opens its base stores. (g) The cut-over record,
        both answers in it, was written before the journal intent.
        (b) r1 -> v2.0.0 by a standalone activate: its frozen generation is
        thawed, the base frozen as found."""
        from os_organism.persistence import store_generation

        _first_capable_release(prod, store, source, prepared, tmp_path, migrate=True)
        back = _capable_tool(prod, "switch-back.ps1", tmp_path / "back", "y\n")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        out = back.stdout
        assert "[target] integrity proven: every file of base equals its freeze record" in out
        assert "[data] POTENTIAL DATA LOSS: what v2.0.0 holds and releases\\r1 will not see:" in out
        assert "    access/access.db: differs" in out
        assert prod.junctions() == ("r1", "v2.0.0")
        assert _frozen_names(prod) == ["v2.0.0.json"]
        left = store_generation.read_freeze_record(prod.root / "release-ops" / "generation-frozen" / "v2.0.0.json")
        assert (left.operation_kind, left.complete) == ("cutover", True)
        [record] = _cutover_records(prod)
        assert (record["operation"], record["target"], record["old_current"], record["outcome"]) == (
            "switch-back", "r1", "v2.0.0", "CONFIRMED")
        assert record["answers"] == {"integrity": "proven", "data_loss": "y"}
        assert record["target_side"]["freeze_sha256"] and record["left"]["files"] and record["target_side"]["files"]
        assert record["written_at"] <= prod.journal_doc()["started_at"], "the record precedes the journal intent"
        base = json.loads(_release_python(prod, prod.root / "releases" / "r1", tmp_path, _OPENS_ITS_BASE))
        assert base["admitted"] and Path(base["db"]) == prod.state / "access" / db_file_name("access")

        again = _capable_tool(prod, "activate.ps1", tmp_path / "again", "y\n", "-Tag", "v2.0.0")
        assert again.returncode == EXIT_OK, again.stdout + again.stderr
        assert "[target] integrity proven: every file of v2.0.0 equals its freeze record" in again.stdout
        assert prod.junctions() == ("v2.0.0", "r1")
        assert _frozen_names(prod) == ["base.json"]
        frozen = store_generation.read_freeze_record(_freeze_record(prod))
        assert frozen.operation_kind == "cutover"
        assert store_generation.frozen_integrity_problem(prod.state, frozen) is None, "the base frozen as found"

    def test_a_target_changed_since_its_freeze_warns_and_a_no_changes_nothing(
            self, prod, store, source, prepared, tmp_path):
        """(c) A base store changed after base.json: INTEGRITY WARNING names
        it; n: refused, the generation being left thawed, pointers and journal
        untouched."""
        _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        registry = prod.state / "registry" / db_file_name("registry")
        with registry.open("ab") as handle:
            handle.write(b"changed")
        journal = prod.journal.read_bytes()
        result = _capable_tool(prod, "switch-back.ps1", tmp_path / "back", "n\n")
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert "[target] INTEGRITY WARNING: base differs from its freeze record" in result.stdout
        assert "registry/registry.db: " in result.stdout
        assert "switch-back: refused: the target's integrity was not accepted (DIFFER)" in result.stderr
        assert prod.junctions() == ("v2.0.0", "r1") and prod.journal.read_bytes() == journal
        assert _frozen_names(prod) == ["base.json"], "the generation being left is thawed again"
        [record] = _cutover_records(prod)
        assert (record["outcome"], record["answers"]) == ("DECLINED", {"integrity": "declined", "data_loss": None})

    def test_a_target_without_stores_to_return_to_refuses_before_any_freeze(
            self, prod, store, source, prepared, tmp_path):
        """(d) A capable target that is missing its generation, has an invalid
        or BUILDING one, or was never active (no freeze record): refused
        before any freeze, record or pointer change."""
        commit_id = _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        other = _next_candidate(prod, prepared, "v2.0.2")
        generation = prod.state / "generations" / "v2.0.2"
        cases = [
            ("missing", None, "is not valid and COMPLETE: "),
            ("invalid", {"commit": "e" * 40}, "is not valid and COMPLETE: "),
            ("building", {"state": "BUILDING"}, "state BUILDING, not COMPLETE"),
            ("never-active", {}, "has no freeze record"),
        ]
        for name, overrides, named in cases:
            if overrides is not None:
                for role in ("registry", "governance", "access", "assessment"):
                    write(generation / role / db_file_name(role), b"")
                doc = {"kind": "gepetto.store-generation", "schema_version": 1, "release_id": "v2.0.2",
                       "commit": commit_id, "built_from": "base", "attempt_id": "a", "state": "COMPLETE",
                       "completed_at": None, "files": []} | overrides
                write(generation / "generation.json", json.dumps(doc))
            before = (_frozen_names(prod), prod.journal.read_bytes())
            result = _capable_tool(prod, "activate.ps1", tmp_path / name, "y\ny\n", "-Tag", "v2.0.2")
            assert result.returncode == EXIT_REFUSED, (name, result.stdout + result.stderr)
            assert named in result.stderr, (name, result.stderr)
            assert "[freeze]" not in result.stdout and not _cutover_records(prod), name
            assert (_frozen_names(prod), prod.journal.read_bytes()) == before, name
            assert prod.junctions() == ("v2.0.0", "r1"), name
        assert other.is_dir()

    def test_identical_stores_ask_nothing_and_an_unreadable_one_is_not_verifiable(
            self, prod, store, source, prepared, tmp_path):
        """(e) Without a store change the two generations hold the same stores
        and payloads: no data-loss question, in either direction. A file of the
        target that cannot be read: integrity not proven, and the store listed
        as not verifiable -- never as unchanged."""
        _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        for tool, args, temp in (("switch-back.ps1", (), "back"), ("activate.ps1", ("-Tag", "v2.0.0"), "again")):
            result = _capable_tool(prod, tool, tmp_path / temp, "", *args)
            assert result.returncode == EXIT_OK, (tool, result.stdout + result.stderr)
            assert "[data] no store and no pending payload differs between the two generations" in result.stdout
            assert "POTENTIAL DATA LOSS" not in result.stdout
        locked = prod.state / "assessment" / db_file_name("assessment")
        _deny_read(locked)
        try:
            back = _capable_tool(prod, "switch-back.ps1", tmp_path / "back2", "y\ny\n")
        finally:
            _deny_read(locked, remove=True)
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert "[target] integrity not proven for base" in back.stdout
        assert "    assessment/assessment.db: cannot be read" in back.stdout
        assert "    assessment/assessment.db: not verifiable (a file cannot be read)" in back.stdout
        assert _cutover_records(prod)[-1]["answers"] == {"integrity": "y", "data_loss": "y"}

    @_on_capable_releases(current="r2")
    def test_a_file_held_for_writing_at_the_freeze_refuses_and_changes_nothing(self, prod):
        """r2 -> r1 by r1's switch-back: a pending payload of r2's generation
        (no store file, so the fence passes) is held for writing when the
        generation being left is frozen. The return is refused (exit 2) and
        names the file; pointers, journal and freeze records are unchanged,
        and no cut-over record is written."""
        prod.link("current", "r2")
        prod.link("previous", "r1")
        payload = prod.state / "generations" / "r2" / "access" / "pending_payloads" / "held.bin"
        write(payload, b"payload")
        before = _frozen_names(prod)
        with open(payload, "r+b"):
            result = prod.run(SWITCH_BACK)
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert (f"switch-back: refused: the generation being left, r2, cannot be frozen: {payload} is held "
                "for writing; the outgoing generation is not at rest; nothing was changed") in result.stderr
        assert prod.junctions() == ("r2", "r1") and not prod.journal.exists()
        assert _frozen_names(prod) == before and not _cutover_records(prod)

    def test_a_left_generation_that_is_not_at_rest_does_not_block_the_return(
            self, prod, store, source, prepared, tmp_path):
        """(f) A -wal with content and a PANIC marker in the generation being
        left: recorded as found; the return completes."""
        from os_organism.persistence import store_generation

        _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        generation = prod.state / "generations" / "v2.0.0" / "registry"
        write(generation / "registry.db-wal", b"w" * 64)
        write(generation / "PANIC_recovery.registry.marker", "panic")
        back = _capable_tool(prod, "switch-back.ps1", tmp_path / "back", "y\n")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert prod.junctions() == ("r1", "v2.0.0")
        left = store_generation.read_freeze_record(prod.root / "release-ops" / "generation-frozen" / "v2.0.0.json")
        names = {f.name for f in left.files if f.role == "registry"}
        assert {"registry.db-wal", "PANIC_recovery.registry.marker"} <= names



# --------------------------------------------------------------------------- #
# Resume, thaw and a way back without the candidate
# --------------------------------------------------------------------------- #

# A run of a release tool ends hard (the process exits) the moment it would
# re-point `current`: the journal keeps its step, nothing after it runs.
_DIES_AT_CURRENT = (
    "function global:New-Item { [CmdletBinding()] param([Parameter(Position = 0)][string[]]$Path, [string]$ItemType, "
    "[object]$Target, [object]$Value, [switch]$Force, [string]$Name) "
    "if ($ItemType -eq 'Junction' -and ($Path -join '') -like '*\\current') { [Environment]::Exit(7) } "
    "Microsoft.PowerShell.Management\\New-Item @PSBoundParameters }")

# The active release's own interpreter admits a store of its generation, or
# names the refusal.
_ADMITS_ITS_STORE = """\
import json, sys
sys.path.insert(0, sys.argv[1])
from os_organism.persistence import db_registry, state_root
db = db_registry.DEFAULT_DB_REGISTRY["registry"].db_path
try:
    state_root.admit_state_path(db)
    print(json.dumps({"db": str(db), "refused": None}))
except state_root.GenerationRefused as exc:
    print(json.dumps({"db": str(db), "refused": exc.code}))
"""


def _seamed_tool(prod: Prod, release: str, tool: str, temp: Path, answers: str, seam: str,
                 *args: str) -> subprocess.CompletedProcess:
    """A release tool of `release`'s tree, standalone, `seam` (function
    definitions) made before it runs."""
    script = prod.root / "releases" / release / "tools" / "release" / tool
    temp.mkdir(parents=True, exist_ok=True)
    command = f"{seam}; & '{script}' {' '.join(args)} -ProdRoot '{prod.root}'; exit $LASTEXITCODE"
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
                          input=answers, capture_output=True, text=True, env=child_env(temp), timeout=600,
                          creationflags=NO_WINDOW)


def _tree_tool(prod: Prod, release: str, tool: str, temp: Path, answers: str) -> subprocess.CompletedProcess:
    """A release tool of `release`'s own tree (as the way back runs it)."""
    return _seamed_tool(prod, release, tool, temp, answers, "$null = 0")


def _thaw_records(prod: Prod) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((prod.root / "release-ops").glob("thaw-*.json"))]


def _admits(prod: Prod, rid: str, temp: Path) -> dict:
    return json.loads(_release_python(prod, prod.root / "releases" / rid, temp, _ADMITS_ITS_STORE))


def _interrupted_return(prod: Prod, tmp_path: Path) -> bytes:
    """v2.0.0 -> r1 by the capable tree's standalone switch-back, ended hard
    at the re-point of `current`: journal at previous_done, `current` gone,
    the cut-over record CONFIRMED, base.json and v2.0.0.json both present.
    The lock it left is removed by hand, as its refusal tells the operator.
    Returns base.json's bytes."""
    result = _seamed_tool(prod, "v2.0.0", "switch-back.ps1", tmp_path / "cut", "", _DIES_AT_CURRENT)
    assert result.returncode == 7, result.stdout + result.stderr
    doc = prod.journal_doc()
    assert (doc["op"], doc["target"], doc["old_current"], doc["step"]) == ("switch-back", "r1", "v2.0.0", "previous_done")
    assert prod.junctions() == (None, "v2.0.0")
    assert _frozen_names(prod) == ["base.json", "v2.0.0.json"]
    [record] = _cutover_records(prod)
    assert record["outcome"] == "CONFIRMED"
    prod.release_lock.unlink()
    return _freeze_record(prod).read_bytes()


def _failed_start(prod: Prod, candidate: Path, commit_id: str, temp: Path, tag: str, outgoing: str) -> None:
    """A capable flow whose candidate's start fails after the switch."""
    result = _run_flow(prod, candidate, commit_id, temp, f"{tag}\n", stop_exit=1,
                       env={"OS_ORGANISM_STOP_REPORT": str(temp / "stop-out.json")},
                       **{"-Tag": tag, "-Outgoing": str(prod.root / "releases" / outgoing)})
    assert result.returncode == EXIT_FAILED, result.stdout + result.stderr
    assert f"[SWITCHED] current -> releases\\{tag}" in result.stdout
    assert _receipt_of(prod, tag)["terminal"] == "FAILED_AFTER_STOP"
    assert prod.junctions() == (tag, outgoing)


# The last commit before the capability file was committed:
# its release tools are those a pre-generation release carries.
_PRE_GENERATION_TOOLS = "37fec3dc07632a96faadeb8d62916371ca59a8e6"


def _pre_generation_tools(release: Path) -> None:
    """`release`'s PowerShell tools as a pre-generation release carries them
    (`_PRE_GENERATION_TOOLS`): this code refuses to run from a tree without
    the capability file, which every pre-generation release is."""
    names = git(REPO_ROOT, "ls-tree", "--name-only", _PRE_GENERATION_TOOLS, "tools/release/").splitlines()
    for name in (n for n in names if n.endswith(".ps1")):
        write(release / name, subprocess.run([GIT, "-C", str(REPO_ROOT), "show", f"{_PRE_GENERATION_TOOLS}:{name}"],
                                             capture_output=True, check=True, creationflags=NO_WINDOW).stdout)


def _seamed_flow(prod: Prod, candidate: Path, tag: str, commit_id: str, outgoing: str, temp: Path, answers: str,
                 seam: str) -> subprocess.CompletedProcess:
    """The candidate's flow dot-sourced, `seam` (function definitions) made
    before Invoke-ReleaseFlow runs. A seam that calls [Environment]::Exit is
    a hard end: no end handling runs, as for a killed process."""
    flow = candidate / "tools" / "release" / "release-flow.ps1"
    temp.mkdir(parents=True, exist_ok=True)
    command = (f". '{flow}' -Tag {tag} -Commit {commit_id} -ProdRoot '{prod.root}' -Candidate '{candidate}' "
               f"-Outgoing '{prod.root / 'releases' / outgoing}'; {seam}; Invoke-ReleaseFlow")
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", command], cwd=REPO_ROOT,
                          input=answers, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW,
                          env=child_env(temp, OS_ORGANISM_FIXTURE_REPORT=str(temp / "stop.json"), OS_ORGANISM_FIXTURE_EXIT="0",
                                        OS_ORGANISM_STOP_REPORT=str(temp / "stop-out.json")))


# Hard ends of the flow process (`_seamed_flow`), each at one crash row of
# concept §3.4: the phase write that would record it never lands.
_DIES_AT_PHASE = ("$setPhase = ${{function:Set-Phase}}; function Set-Phase([string]$Phase) {{ "
                  "if ($Phase -ceq '{phase}') {{ [Environment]::Exit(9) }}; & $setPhase $Phase }}")
_DIES_AFTER_THE_BUILD = ("$build = ${function:Invoke-CandidateBuild}; function Invoke-CandidateBuild([string]$Token) { "
                         "$fault = & $build $Token; if (-not $fault) { [Environment]::Exit(9) }; $fault }")


def _on_built_world(prod: Prod, store: Path, current: str, previous: str) -> None:
    """A `capable_releases` case as a ProdRoot the flow runs on: the
    pointers the product left (`built`) and the forwarder with its pin."""
    prod.link("current", current)
    prod.link("previous", previous)
    _install_forwarder(prod, store)


def _built_candidate(prod: Prod, rid: str) -> tuple[Path, str]:
    """A next capable release `rid` of the built world (a copy of r2's tree,
    its manifest naming `rid` as tag), and its commit."""
    release = prod.root / "releases" / rid
    _copy_release(prod.root / "releases" / "r2", release)
    _rewrite_manifest(release, tag=rid, rehearsal=False)
    _reseal_inventory(release)
    return release, json.loads((release / "release.json").read_text(encoding="utf-8"))["commit"]


def _run_next_flow(prod: Prod, candidate: Path, commit_id: str, outgoing: str, temp: Path,
                    answers: str | None = None) -> subprocess.CompletedProcess:
    return _run_flow(prod, candidate, commit_id, temp, answers or f"{candidate.name}\n",
                     **{"-Tag": candidate.name, "-Outgoing": str(prod.root / "releases" / outgoing)})


def _assessment_subject(db: Path, letter: str) -> str:
    """One row written into an assessment store, as its release's process
    would write it; returns its key."""
    subject = "sha256:" + letter * 64
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("INSERT INTO subjects (subject_identity, subject_json) VALUES (?, '{}')", (subject,))
        conn.commit()
    return subject


def _without_tools_and_python(release: Path) -> None:
    shutil.rmtree(release / "tools" / "release")
    (release / ".venv" / "Scripts" / "python.exe").unlink()


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestResumeAndThaw:
    """A capable tool tree finishes an interrupted cut-over without a prompt
    and thaws only on a durable approval of that operation; -Resume decides a
    frozen current generation and records the decision before the thaw."""

    def test_an_interrupted_return_finishes_and_thaws_on_its_cutover_record(
            self, prod, store, source, prepared, tmp_path):
        """(a) No prompt, no new freeze or cut-over record; base.json thawed on
        the matching cut-over record, v2.0.0.json (the side left) kept."""
        _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        _interrupted_return(prod, tmp_path)
        left = (prod.root / "release-ops" / "generation-frozen" / "v2.0.0.json").read_bytes()
        [record] = _cutover_records(prod)
        result = _capable_tool(prod, "switch-back.ps1", tmp_path / "resume", "", "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        assert "[resume] finishing the interrupted switch-back -> r1 from step previous_done" in out
        assert "[resume] switch-back -> r1 done" in out
        assert f"[thaw] {_freeze_record(prod)} removed (the cut-over record {record['record_id']})" in out
        assert "[freeze]" not in out and "[target]" not in out and "[data]" not in out and "y/yes" not in out
        assert prod.junctions() == ("r1", "v2.0.0")
        assert _frozen_names(prod) == ["v2.0.0.json"]
        assert (prod.root / "release-ops" / "generation-frozen" / "v2.0.0.json").read_bytes() == left
        assert _cutover_records(prod) == [record]
        [thaw] = _thaw_records(prod)
        assert (thaw["generation"], thaw["detail"]["cutover_record"]) == (
            "base", str(prod.root / "release-ops" / f"cutover-{record['record_id']}.json"))

    def test_without_a_matching_record_the_target_stays_frozen_and_resume_decides(
            self, prod, store, source, prepared, tmp_path):
        """(b) The cut-over record is gone: the pointers are finished, base
        stays frozen and the tool says so. The following -Resume compares
        integrity (a base store changed: INTEGRITY WARNING) and asks; n keeps
        it frozen, y writes the thaw record before base.json goes."""
        _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        base = _interrupted_return(prod, tmp_path)
        for path in (prod.root / "release-ops").glob("cutover-*.json"):
            path.unlink()
        result = _capable_tool(prod, "activate.ps1", tmp_path / "resume", "", "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert ("[resume] releases\\r1 is current, but its store generation base stays frozen "
                f"({_freeze_record(prod)}): no cut-over record of this switch-back names that freeze record. "
                "Run -Resume to decide.") in result.stdout
        assert prod.junctions() == ("r1", "v2.0.0") and prod.journal_doc()["step"] == "done"
        assert _freeze_record(prod).read_bytes() == base and not _thaw_records(prod)

        registry = prod.state / "registry" / db_file_name("registry")
        with registry.open("ab") as handle:
            handle.write(b"changed")
        declined = _capable_tool(prod, "activate.ps1", tmp_path / "no", "n\n", "-Resume")
        assert declined.returncode == EXIT_OK, declined.stdout + declined.stderr
        assert "[resume] INTEGRITY WARNING: base differs from its freeze record" in declined.stdout
        assert "registry/registry.db: " in declined.stdout
        assert f"[resume] base stays frozen ({_freeze_record(prod)})" in declined.stdout
        assert _freeze_record(prod).read_bytes() == base and not _thaw_records(prod)

        accepted = _capable_tool(prod, "activate.ps1", tmp_path / "yes", "y\n", "-Resume")
        assert accepted.returncode == EXIT_OK, accepted.stdout + accepted.stderr
        assert f"[thaw] {_freeze_record(prod)} removed (y)" in accepted.stdout
        assert not _freeze_record(prod).exists()
        [thaw] = _thaw_records(prod)
        assert (thaw["generation"], thaw["decision"], thaw["detail"]["integrity"]) == ("base", "y", "DIFFER")
        assert thaw["freeze_sha256"] == hashlib.sha256(base).hexdigest(), "written while the record was present"

    def test_a_flow_ended_hard_after_freeze_is_thawed_by_resume_on_proven_integrity(
            self, prod, store, source, prepared, tmp_path):
        """(c) v2.0.0 -> v2.0.2 ends hard after FREEZE (the process exits at
        BUILD): v2.0.0's store open is refused GENERATION_FROZEN; -Resume
        proves integrity, records the thaw, and v2.0.0 opens its stores."""
        commit_id = _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        second = _next_candidate(prod, prepared, "v2.0.2")
        ended = _seamed_flow(prod, second, "v2.0.2", commit_id, "v2.0.0", tmp_path / "t2", "v2.0.2\n",
                             "function Invoke-CandidateBuild { [Environment]::Exit(9) }")
        assert ended.returncode == 9, ended.stdout + ended.stderr
        assert "[FROZEN] v2.0.0 (" in ended.stdout
        # base.json stays until a second capable release retires it (it is the side r1 left).
        assert _frozen_names(prod) == ["base.json", "v2.0.0.json"] and prod.junctions() == ("v2.0.0", "r1")
        assert _admits(prod, "v2.0.0", tmp_path / "o1")["refused"] == sr.GENERATION_FROZEN
        prod.release_lock.unlink()

        result = _capable_tool(prod, "activate.ps1", tmp_path / "resume", "", "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        assert "[resume] the current store generation v2.0.0 is frozen" in out
        assert "[resume] integrity proven: every file of v2.0.0 equals its freeze record" in out
        assert "y/yes" not in out
        assert _frozen_names(prod) == ["base.json"]
        [thaw] = _thaw_records(prod)
        assert (thaw["generation"], thaw["decision"], thaw["detail"]) == (
            "v2.0.0", "integrity proven", {"integrity": "PROVEN"})
        opened = _admits(prod, "v2.0.0", tmp_path / "o2")
        assert opened["refused"] is None
        assert Path(opened["db"]).parent.parent == prod.state / "generations" / "v2.0.0"

    def test_a_resume_whose_old_current_cannot_run_its_probes_takes_the_emergency_branch(self, prod):
        """(d) A capable failed release r2 (its Python removed) and the
        interrupted switch-back r2 -> r1: -Resume of r2's tree fences r2 on the
        emergency proof from the attempt's receipt and finishes the journal."""
        receipt = _failed_attempt(prod)
        r2 = prod.root / "releases" / "r2"
        _make_capable(r2)
        (r2 / ".venv" / "Scripts" / "python.exe").unlink()
        prod.write_journal(op="switch-back", target="r1", old_current="r2", step="intent")
        result = prod.run(r2 / "tools" / "release" / "switch-back.ps1", "-Resume")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        assert "[fence] the probes of releases\\r2 did not run: " in out
        assert f"[fence] emergency proof: the failed attempt of releases\\r2, from its receipt {receipt}" in out
        assert "[resume] switch-back -> r1 done" in out
        assert prod.junctions() == ("r1", "r2") and prod.journal_doc()["step"] == "done"


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestFlowHardEnd:
    """The flow process ends hard at a crash row of concept §3.4, on the
    world the product built (r2 current, r1 left): the next attempt finds
    the state it names and goes on from it. The lock the crash left is
    removed by hand, as its refusal tells the operator."""

    @pytest.mark.parametrize(("seam", "phase"), [
        (_DIES_AT_PHASE.format(phase="BUILT"), "BUILDING"),
        (_DIES_AFTER_THE_BUILD, "BUILT"),
    ], ids=["complete-receipt-not-built", "built-journal-not-written"])
    @_on_capable_releases(current="r2")
    def test_a_generation_built_before_a_hard_end_is_never_activated_and_is_rebuilt(
            self, prod, store, tmp_path, seam, phase):
        """(a) generation COMPLETE, receipt not yet BUILT; (b) receipt BUILT,
        no journal yet. r3's generation is never activatable by hand (it was
        never active); -Resume thaws the outgoing r2 on its proven integrity;
        the next attempt names r3's generation as stale, removes it before
        its build and builds its own."""
        _on_built_world(prod, store, "r2", "r1")
        candidate, commit_id = _built_candidate(prod, "r3")
        ended = _seamed_flow(prod, candidate, "r3", commit_id, "r2", tmp_path / "t1", "r3\n", seam)
        assert ended.returncode == 9, ended.stdout + ended.stderr
        assert "[FROZEN] r2 (" in ended.stdout and "[cutover]" not in ended.stdout
        first = _receipt_of(prod, "r3")
        assert (first["phase"], first.get("terminal")) == (phase, None)
        assert _generation_record(prod, "r3")["state"] == "COMPLETE"
        assert not prod.journal.exists() and prod.junctions() == ("r2", "r1")
        assert _frozen_names(prod) == ["r1.json", "r2.json"]
        prod.release_lock.unlink()

        by_hand = prod.run(ACTIVATE, "-Tag", "r3")
        assert by_hand.returncode == EXIT_REFUSED, by_hand.stdout + by_hand.stderr
        assert "has no freeze record" in by_hand.stderr
        assert prod.junctions() == ("r2", "r1") and not prod.journal.exists()

        resumed = prod.run(ACTIVATE, "-Resume")
        assert resumed.returncode == EXIT_OK, resumed.stdout + resumed.stderr
        assert "[resume] integrity proven: every file of r2 equals its freeze record" in resumed.stdout
        assert _frozen_names(prod) == ["r1.json"]

        stale = prod.state / "generations" / "r3"
        again = _run_next_flow(prod, candidate, commit_id, "r2", tmp_path / "t2")
        assert again.returncode == EXIT_OK, again.stdout + again.stderr
        out = again.stdout
        named = f"    stale      {stale} (COMPLETE, left by an earlier attempt; removed before the build)"
        assert named in out and out.index(named) < out.index("[confirm]")
        assert out.index(f"[build] removed the stale store generation {stale} (COMPLETE)") < out.index("[BUILT] ")
        [_, second] = _receipts_of(prod, "r3")
        assert second["attempt_id"] != first["attempt_id"] and second["terminal"] == "PASS"
        assert _generation_record(prod, "r3")["attempt_id"] == second["attempt_id"]
        assert prod.junctions() == ("r3", "r2")

    @_on_capable_releases(current="r2")
    def test_a_hard_end_after_the_journal_leaves_the_new_release_current_and_the_next_go_retires(
            self, prod, store, tmp_path):
        """(c) journal done, receipt not SWITCHED: r3 is current and not
        started, r2 left frozen as at every switch. -Resume has nothing to
        finish and nothing to thaw; the next release r4 from r3 lists both
        left generations, each marked as active after its build, retires
        them and passes."""
        _on_built_world(prod, store, "r2", "r1")
        candidate, commit_id = _built_candidate(prod, "r3")
        ended = _seamed_flow(prod, candidate, "r3", commit_id, "r2", tmp_path / "t1", "r3\n",
                             _DIES_AT_PHASE.format(phase="SWITCHED"))
        assert ended.returncode == 9, ended.stdout + ended.stderr
        assert "[SWITCHED]" not in ended.stdout and "[start]" not in ended.stdout
        assert _receipt_of(prod, "r3")["phase"] == "BUILT"
        doc = prod.journal_doc()
        assert (doc["op"], doc["target"], doc["old_current"], doc["step"]) == ("activate", "r3", "r2", "done")
        assert prod.junctions() == ("r3", "r2") and _frozen_names(prod) == ["r1.json", "r2.json"]
        prod.release_lock.unlink()

        resumed = prod.run(ACTIVATE, "-Resume")
        assert resumed.returncode == EXIT_OK, resumed.stdout + resumed.stderr
        assert "[resume] finishing" not in resumed.stdout and "frozen" not in resumed.stdout
        assert prod.junctions() == ("r3", "r2") and _frozen_names(prod) == ["r1.json", "r2.json"]

        fourth, _ = _built_candidate(prod, "r4")
        result = _run_next_flow(prod, fourth, commit_id, "r3", tmp_path / "t2")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        for rid in ("r1", "r2"):
            line = (f"    retire     generation {prod.state / 'generations' / rid} (was active after its build: "
                    "its later writes exist nowhere else)")
            assert line in out and out.index(line) < out.index("[confirm]"), rid
        assert _generation_record(prod, "r4")["built_from"] == "r3"
        assert _receipt_of(prod, "r4")["terminal"] == "PASS"
        assert sorted(p.name for p in (prod.state / "generations").iterdir()) == ["r3", "r4"]
        assert prod.junctions() == ("r4", "r3")


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.recovery")
class TestWayBackWithoutCandidate:
    """The outgoing tree's switch-back returns from a failed candidate whose
    tools\\release and Python are gone; a pre-generation return leaves a
    stale base.json that the next capable release names and replaces."""

    def test_a_capable_outgoing_returns_on_its_standalone_rules(self, prod, store, source, prepared, tmp_path):
        """(e, capable outgoing) v2.0.0 -> v2.0.2 failed at start; v2.0.2's
        tools\\release and Python removed; v2.0.0's own switch-back fences
        v2.0.2 on the emergency proof and applies the standalone rules."""
        commit_id = _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        outgoing = prod.root / "releases" / "v2.0.0"
        write(outgoing / "os_organism" / "EC" / "bootstrap" / "__main__.py", _OUTGOING_STOP)
        _reseal_inventory(outgoing)                          # the case's own edit of its v2.0.0 copy
        second = _next_candidate(prod, prepared, "v2.0.2")
        _failed_start(prod, second, commit_id, tmp_path / "t2", "v2.0.2", "v2.0.0")
        _without_tools_and_python(second)
        back = _capable_tool(prod, "switch-back.ps1", tmp_path / "back", "y\ny\n")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        out = back.stdout
        assert "[fence] the probes of releases\\v2.0.2 did not run: " in out
        assert "[fence] emergency proof: the failed attempt of releases\\v2.0.2, from its receipt " in out
        assert "[target] integrity proven: every file of v2.0.0 equals its freeze record" in out
        assert prod.junctions() == ("v2.0.0", "v2.0.2")
        # a failed start retires nothing: base.json (the side r1 left) stays
        assert _frozen_names(prod) == ["base.json", "v2.0.2.json"]
        [record] = _cutover_records(prod)
        assert (record["operation"], record["target"], record["old_current"], record["outcome"]) == (
            "switch-back", "v2.0.0", "v2.0.2", "CONFIRMED")

    @_on_capable_releases(current="r2")
    def test_the_outgoing_tools_return_from_a_candidate_whose_tools_are_gone_but_python_stays(
            self, prod, store, tmp_path):
        """(e, tools only) r1 -> r2 by the product; r2's tools\\release removed,
        its Python kept: r1's own switch-back returns on the standalone rules,
        its fence probes answered by r2's Python (no emergency branch)."""
        _on_built_world(prod, store, "r2", "r1")
        shutil.rmtree(prod.root / "releases" / "r2" / "tools" / "release")
        back = _tree_tool(prod, "r1", "switch-back.ps1", tmp_path / "back", "y\ny\n")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        out = back.stdout
        assert "did not run" not in out and "emergency proof" not in out
        assert "[target] integrity proven: every file of r1 equals its freeze record" in out
        assert prod.junctions() == ("r1", "r2") and _frozen_names(prod) == ["r2.json"]
        [record] = _cutover_records(prod)
        assert (record["operation"], record["target"], record["old_current"], record["outcome"]) == (
            "switch-back", "r1", "r2", "CONFIRMED")

    def test_a_pre_generation_return_leaves_a_stale_base_that_the_next_release_replaces(
            self, prod, store, source, prepared, tmp_path):
        """(e, pre-generation outgoing) r1 -> v2.0.0 failed at start; v2.0.0's
        tools\\release and Python removed; r1's own switch-back returns on the
        emergency proof; base still equals base.json. (f) The next capable
        release names the stale base.json, FREEZE replaces it, it builds from
        base and completes."""
        from os_organism.persistence import store_generation

        as_v1_release(prod.root / "releases" / "r1")   # a pre-generation release predates the rename
        candidate = _build_case(prod, store, prepared, tmp_path)
        commit_id = git(source, "rev-parse", "v2.0.0^{commit}")
        _failed_start(prod, candidate, commit_id, tmp_path / "t1", "v2.0.0", "r1")
        stale = _freeze_record(prod).read_bytes()
        _without_tools_and_python(candidate)
        _pre_generation_tools(prod.root / "releases" / "r1")
        _reseal_inventory(prod.root / "releases" / "r1")     # the case's own edits of its r1 copy
        back = _tree_tool(prod, "r1", "switch-back.ps1", tmp_path / "back", "")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert "[fence] emergency proof: the failed attempt of releases\\v2.0.0, from its receipt " in back.stdout
        assert prod.junctions() == ("r1", "v2.0.0")
        assert _freeze_record(prod).read_bytes() == stale, "a pre-generation tool knows no freeze record"
        record = store_generation.read_freeze_record(_freeze_record(prod))
        assert store_generation.frozen_integrity_problem(prod.state, record) is None

        second = _next_candidate(prod, prepared, "v2.0.2")
        result = _run_capable(prod, second, commit_id, tmp_path / "t2", "v2.0.2\n", **{"-Tag": "v2.0.2"})
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        named = f"    stale      {_freeze_record(prod)} (a freeze record a pre-generation return left behind"
        assert named in out and out.index(named) < out.index("[confirm]")
        assert f"replacing the stale base freeze record {_freeze_record(prod)}" in out
        assert f"[freeze] the stale base freeze record {_freeze_record(prod)} is replaced" in out
        assert _generation_record(prod, "v2.0.2")["built_from"] == "base"
        assert _receipt_of(prod, "v2.0.2")["terminal"] == "PASS"
        assert prod.junctions() == ("v2.0.2", "r1")

    def test_a_generation_left_by_a_pre_generation_return_is_retired_as_was_active(
            self, prod, store, source, prepared, tmp_path):
        """(Chain legacy -> Gen1 -> back with the pre-generation
        tools -> new release) r1 -> v2.0.0 passes; r1's own pre-generation
        switch-back returns and leaves no freeze record of v2.0.0, though it
        was active; the next release v2.0.2 lists v2.0.0's generation for
        retirement with the was-active notice, read from v2.0.0's receipt."""
        # The whole chain predates the rename: the pre-generation tools
        # (`_PRE_GENERATION_TOOLS`) can probe only a Gepetto-layout release.
        as_v1_release(prod.root / "releases" / "r1")
        commit_id = _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False, v1=True)
        _pre_generation_tools(prod.root / "releases" / "r1")
        _reseal_inventory(prod.root / "releases" / "r1")     # the case's own edits of its r1 copy
        back = _tree_tool(prod, "r1", "switch-back.ps1", tmp_path / "back", "")
        assert back.returncode == EXIT_OK, back.stdout + back.stderr
        assert prod.junctions() == ("r1", "v2.0.0")
        assert _frozen_names(prod) == ["base.json"], "a pre-generation tool writes no freeze record of v2.0.0"
        assert _receipt_of(prod, "v2.0.0")["terminal"] == "PASS"

        second = _next_candidate(prod, prepared, "v2.0.2")
        result = _run_capable(prod, second, commit_id, tmp_path / "t2", "v2.0.2\n", **{"-Tag": "v2.0.2"})
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        out = result.stdout
        listed = (f"    retire     generation {prod.state / 'generations' / 'v2.0.0'} (was active after its build: "
                  "its later writes exist nowhere else)")
        assert listed in out and out.index(listed) < out.index("[confirm]"), [
            line for line in out.splitlines() if "retire " in line]
        assert f"    retire     tree {prod.root / 'releases' / 'v2.0.0'}" in out
        assert _receipt_of(prod, "v2.0.2")["terminal"] == "PASS"
        assert prod.junctions() == ("v2.0.2", "r1")
        assert not (prod.state / "generations" / "v2.0.0").exists()

    def test_a_capable_outgoing_record_of_its_own_id_still_refuses(self, prod, store, source, prepared, tmp_path):
        """A capable outgoing whose own record already exists: the
        attempt still refuses (its own snapshot already refuses the frozen
        generation, before FREEZE); nothing is replaced."""
        commit_id = _first_capable_release(prod, store, source, prepared, tmp_path, migrate=False)
        own = prod.root / "release-ops" / "generation-frozen" / "v2.0.0.json"
        write(own, "{}")
        second = _next_candidate(prod, prepared, "v2.0.2")
        result = _run_next_flow(prod, second, commit_id, "v2.0.0", tmp_path / "t2")
        assert result.returncode != EXIT_OK, result.stdout + result.stderr
        assert "snapshot | REFUSED | GENERATION_FROZEN | " in result.stderr
        assert f"{own} is present" in result.stderr
        assert "stale base freeze record" not in result.stdout and "[FROZEN]" not in result.stdout
        assert own.read_text(encoding="utf-8") == "{}"


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestEmergencyAttribution:
    """(g) The emergency proof names the release a process really belongs to."""

    @_on_capable_releases(current="r2")
    def test_a_process_of_another_release_is_named_with_that_release(self, prod):
        _failed_attempt(prod)
        base = Path(sys.base_prefix) / "python.exe"
        r1 = prod.root / "releases" / "r1"
        r2 = prod.root / "releases" / "r2"
        first = subprocess.Popen([str(base), "-I", "-c", "import time; time.sleep(120)", str(r1 / "os_organism")],
                                 creationflags=NO_WINDOW)
        try:
            alone = _switch_back_from(prod)
            assert alone.returncode == EXIT_REFUSED, alone.stdout + alone.stderr
            assert (f"BLOCKED: processes of releases\\r1 are running: python.exe pid {first.pid}; "
                    "this tool never ends a process") in alone.stderr
            second = subprocess.Popen([str(base), "-I", "-c", "import time; time.sleep(120)", str(r2 / "os_organism")],
                                      creationflags=NO_WINDOW)
            try:
                both = _switch_back_from(prod)
                assert both.returncode == EXIT_REFUSED, both.stdout + both.stderr
                assert "BLOCKED: processes are running: " in both.stderr
                assert f"python.exe pid {first.pid} (releases\\r1)" in both.stderr
                assert f"python.exe pid {second.pid} (releases\\r2)" in both.stderr
            finally:
                second.kill()
                second.wait(timeout=30)
        finally:
            first.kill()
            first.wait(timeout=30)
        assert prod.junctions() == ("r2", "r1")


# --------------------------------------------------------------------------- #
# Production handover (handover.ps1)
# --------------------------------------------------------------------------- #

_HANDOVER_OPERATION = "20261203T000000Z-handover-0a1b2c3d"


def _handover_tool(prod: Prod, temp: Path, answers: str, *args: str) -> subprocess.CompletedProcess:
    """handover.ps1 of the capable tool checkout, the PL's typed answers on stdin."""
    script = prod.tools / "tools" / "release" / "handover.ps1"
    temp.mkdir(parents=True, exist_ok=True)
    return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
                           *args, "-ProdRoot", str(prod.root)], input=answers, capture_output=True, text=True,
                          env=child_env(temp), timeout=600, creationflags=NO_WINDOW)


def _handover_dir(prod: Prod) -> Path:
    return prod.root / "release-ops" / "handover"


def _handed_over(prod: Prod, temp: Path) -> dict:
    """r2 current (r1 previous, left by the product), handed over: returns the
    handover record."""
    result = _handover_tool(prod, temp, "handover r2\n")
    assert result.returncode == EXIT_OK, result.stdout + result.stderr
    return json.loads((_handover_dir(prod) / "handover.json").read_text(encoding="utf-8"))


def _on_r2(prod: Prod) -> None:
    prod.link("current", "r2")
    prod.link("previous", "r1")


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
class TestProductionHandover:
    """handover.ps1 freezes the current generation for an adoption elsewhere
    without moving `current`; while its record exists nothing thaws or
    releases; -Verify proves the frozen state read-only; -Revoke ends it."""

    @pytest.mark.parametrize("mode", [(), ("-Verify",), ("-Revoke",)], ids=["handover", "verify", "revoke"])
    @pytest.mark.parametrize("given", [None, ""], ids=["missing", "empty"])
    def test_no_prod_root_is_refused_in_every_mode_without_a_prompt(self, tmp_path, mode, given):
        """A mandatory -ProdRoot made PowerShell prompt for it (or, under
        -NonInteractive, fail binding with exit 1) instead of refusing. Every
        mode refuses with the release tools' one line, exit 2, before the lock:
        nothing is created anywhere."""
        temp = tmp_path / "temp"
        temp.mkdir()
        before = tree_state(tmp_path)
        result = run_script(TOOLS / "handover.ps1", temp, *mode, *(() if given is None else ("-ProdRoot", given)))
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert result.stderr.strip().splitlines() == [
            "handover: refused: -ProdRoot is required and must be an absolute path: the release tools have "
            f"no default root (given: '{given or ''}'); nothing was changed"]
        assert tree_state(tmp_path) == before

    @_on_capable_releases(current="r2")
    def test_a_handover_freezes_current_in_place_and_records_what_an_adoption_copies(self, prod, tmp_path):
        _on_r2(prod)
        write(prod.state / "deployment_targets.yaml", "targets: []\n")
        write(prod.state / "assessment" / "inputs" / "suite" / "a.json", "{}")
        write(prod.state / "release" / "note.txt", "kept")
        frozen_before = _frozen_names(prod)
        doc = _handed_over(prod, tmp_path / "hand")

        freeze = prod.root / "release-ops" / "generation-frozen" / "r2.json"
        manifest = json.loads((prod.root / "releases" / "r2" / "release.json").read_text(encoding="utf-8"))
        assert {k: doc[k] for k in ("kind", "schema_version", "generation", "current", "commit")} == {
            "kind": "gepetto.production-handover", "schema_version": 1, "generation": "r2", "current": "r2",
            "commit": manifest["commit"]}
        assert Path(doc["prod_root"]) == prod.root and Path(doc["state_root"]) == prod.state
        assert re.fullmatch(r"\d{8}T\d{6}Z-handover-[0-9a-f]{8}", doc["handover_id"])
        assert doc["freeze_sha256"] == hashlib.sha256(freeze.read_bytes()).hexdigest()
        record = json.loads(freeze.read_text(encoding="utf-8"))
        assert (record["operation"], record["complete"]) == ({"kind": "cutover", "id": doc["handover_id"]}, True)
        listed = {entry["path"]: entry for entry in doc["manifest"]}
        assert sorted(listed) == ["assessment/inputs/suite/a.json", "deployment_targets.yaml",
                                  "generations/r2/generation.json", sr.PRODUCTIVE_MARKER_NAME, "release/note.txt"]
        for path, entry in listed.items():
            data = (prod.state / path).read_bytes()
            assert (entry["bytes"], entry["sha256"]) == (len(data), hashlib.sha256(data).hexdigest()), path
        assert prod.junctions() == ("r2", "r1") and not prod.journal.exists() and not prod.release_lock.exists()
        assert _frozen_names(prod) == sorted([*frozen_before, "r2.json"])
        assert _admits(prod, "r2", tmp_path / "opens")["refused"] == sr.GENERATION_FROZEN

        before = (_tree_bytes(prod.root / "release-ops"), _tree_bytes(prod.state / "generations" / "r2"))
        verified = _handover_tool(prod, tmp_path / "verify", "", "-Verify")
        assert verified.returncode == EXIT_OK, verified.stdout + verified.stderr
        assert f"[verify] PASS: handover {doc['handover_id']} of releases\\r2, generation r2" in verified.stdout
        assert (_tree_bytes(prod.root / "release-ops"), _tree_bytes(prod.state / "generations" / "r2")) == before
        assert not prod.release_lock.exists()

    @pytest.mark.parametrize("case, named", [
        ("no-current", "no current release at "),
        ("pending-journal", "a handover never finishes a cut-over"),
        ("already-frozen", "the current store generation r2 is already frozen"),
        ("record-present", "this ProdRoot is already handed over"),
        ("fence", "services are running: listener on port "),
        ("not-folded", "store could not be folded completely"),
    ])
    @_on_capable_releases(current="r2")
    def test_a_handover_that_cannot_hold_refuses_and_changes_nothing(self, prod, tmp_path, case, named):
        _on_r2(prod)
        record = _handover_dir(prod) / "handover.json"
        if case == "no-current":
            prod.link("current", None)
        elif case == "pending-journal":
            prod.write_journal(op="activate", target="r2", old_current="r1", step="previous_done")
        elif case == "already-frozen":
            write(prod.root / "release-ops" / "generation-frozen" / "r2.json", "{}")
        elif case == "record-present":
            write(record, "{}")
        elif case == "not-folded":
            db = prod.root / "releases" / "r2" / "os_organism" / "persistence" / "_db.py"
            db.write_bytes(db.read_bytes() + b"\n\ndef checkpoint_wal(db_path):\n    return False\n")
        before = (prod.junctions(), _frozen_names(prod), record.read_bytes() if record.exists() else None,
                  prod.journal.read_bytes() if prod.journal.exists() else None)
        if case == "fence":
            with _listening(prod.ports["router"]):
                result = _handover_tool(prod, tmp_path / "hand", "handover r2\n")
        else:
            result = _handover_tool(prod, tmp_path / "hand", "handover r2\n")
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert named in result.stderr, result.stderr
        assert "[freeze] r2 (" not in result.stdout
        assert (prod.junctions(), _frozen_names(prod), record.read_bytes() if record.exists() else None,
                prod.journal.read_bytes() if prod.journal.exists() else None) == before
        assert not prod.release_lock.exists()

    @_on_capable_releases(current="r2")
    def test_verify_passes_only_on_the_unchanged_frozen_state_under_its_own_lock(self, prod, tmp_path):
        """A caller's lock (this process stands in for AP-2b's tool, the
        parent of handover.ps1) is used, never released; a foreign token is
        refused. A changed manifest file and a changed store file refuse."""
        _on_r2(prod)
        write(prod.state / "assessment" / "derived" / "d.json", "{}")
        _handed_over(prod, tmp_path / "hand")
        lock = _flow_lock(prod, token="a" * 32)
        own = _handover_tool(prod, tmp_path / "own", "", "-Verify", "-ReleaseLock", "a" * 32)
        assert own.returncode == EXIT_OK, own.stdout + own.stderr
        foreign = _handover_tool(prod, tmp_path / "foreign", "", "-Verify", "-ReleaseLock", "b" * 32)
        assert foreign.returncode == EXIT_REFUSED, foreign.stdout + foreign.stderr
        assert "a release operation holds " in foreign.stderr
        assert prod.release_lock.read_bytes() == lock, "the caller's lock is never taken over or removed"
        prod.release_lock.unlink()

        derived = prod.state / "assessment" / "derived" / "d.json"
        derived.write_text('{"changed": true}', encoding="utf-8")
        changed = _handover_tool(prod, tmp_path / "manifest", "", "-Verify")
        assert changed.returncode == EXIT_REFUSED, changed.stdout + changed.stderr
        assert "the handover manifest differs: assessment/derived/d.json: " in changed.stderr
        derived.write_text("{}", encoding="utf-8")

        registry = prod.state / "generations" / "r2" / "registry" / db_file_name("registry")
        with registry.open("ab") as handle:
            handle.write(b"changed")
        store = _handover_tool(prod, tmp_path / "store", "", "-Verify")
        assert store.returncode == EXIT_REFUSED, store.stdout + store.stderr
        assert "the frozen integrity of r2 is DIFFER: registry/registry.db: " in store.stderr
        assert not prod.release_lock.exists()

    @_on_capable_releases(current="r2")
    def test_revoke_thaws_and_archives_only_what_the_handover_left(self, prod, tmp_path):
        """Refused while claimed and on DIFFER (no question); then (a) record
        and PROVEN freeze: thaw record first, record archived; (c) record
        without its freeze: archived only; (b) an incomplete handover freeze
        without a record: thawed only."""
        _on_r2(prod)
        freeze = prod.root / "release-ops" / "generation-frozen" / "r2.json"
        doc = _handed_over(prod, tmp_path / "hand")
        record = _handover_dir(prod) / "handover.json"
        kept = (record.read_bytes(), freeze.read_bytes())

        claim = _handover_dir(prod) / "claim.json"
        write(claim, "{}")
        claimed = _handover_tool(prod, tmp_path / "claimed", "revoke r2\n", "-Revoke")
        assert claimed.returncode == EXIT_REFUSED and "the handover is claimed" in claimed.stderr, claimed.stderr
        claim.unlink()
        registry = prod.state / "generations" / "r2" / "registry" / db_file_name("registry")
        original = registry.read_bytes()
        registry.write_bytes(original + b"changed")
        differ = _handover_tool(prod, tmp_path / "differ", "revoke r2\n", "-Revoke")
        assert differ.returncode == EXIT_REFUSED and "the frozen integrity of r2 is DIFFER" in differ.stderr, differ.stderr
        assert "[confirm]" not in differ.stdout and "y/yes" not in differ.stdout
        assert (record.read_bytes(), freeze.read_bytes()) == kept and not _thaw_records(prod)
        registry.write_bytes(original)

        revoked = _handover_tool(prod, tmp_path / "a", "revoke r2\n", "-Revoke")
        assert revoked.returncode == EXIT_OK, revoked.stdout + revoked.stderr
        archived = _handover_dir(prod) / "archive" / f"{doc['handover_id']}-revoked.json"
        assert archived.read_bytes() == kept[0] and not record.exists() and not freeze.exists()
        [thaw] = _thaw_records(prod)
        assert (thaw["generation"], thaw["freeze_sha256"]) == ("r2", doc["freeze_sha256"])
        assert prod.junctions() == ("r2", "r1") and not prod.journal.exists()

        second = _handed_over(prod, tmp_path / "hand2")
        freeze.unlink()
        only = _handover_tool(prod, tmp_path / "c", "revoke r2\n", "-Revoke")
        assert only.returncode == EXIT_OK, only.stdout + only.stderr
        assert (_handover_dir(prod) / "archive" / f"{second['handover_id']}-revoked.json").exists()
        assert not record.exists() and len(_thaw_records(prod)) == 1

        write(freeze, json.dumps({"kind": "gepetto.generation-freeze", "schema_version": 1, "generation": "r2",
                                  "operation": {"kind": "cutover", "id": _HANDOVER_OPERATION},
                                  "frozen_at": "2026-12-03T00:00:00.000Z", "complete": False, "files": []}))
        incomplete = _handover_tool(prod, tmp_path / "b", "revoke r2\n", "-Revoke")
        assert incomplete.returncode == EXIT_OK, incomplete.stdout + incomplete.stderr
        assert not freeze.exists() and _thaw_records(prod)[-1]["generation"] == "r2"
        assert not prod.release_lock.exists()

    @_on_capable_releases(current="r2")
    def test_a_handed_over_prod_root_neither_thaws_nor_releases_nor_cuts_over(self, prod, tmp_path):
        _on_r2(prod)
        _handed_over(prod, tmp_path / "hand")
        freeze = prod.root / "release-ops" / "generation-frozen" / "r2.json"
        kept = freeze.read_bytes()
        for name, script, args in (("activate-resume", ACTIVATE, ("-Resume",)),
                                   ("switch-back-resume", SWITCH_BACK, ("-Resume",))):
            result = prod.run(script, *args)
            assert result.returncode == EXIT_REFUSED, (name, result.stdout + result.stderr)
            assert "the production handover record " in result.stderr and "handover -Revoke" in result.stderr, name
            assert freeze.read_bytes() == kept and not _thaw_records(prod), name
        temp = tmp_path / "release"
        prepare = prod.tools / "tools" / "release" / "release-prepare.ps1"
        released = run_script(prepare, temp, "-Tag", "v9.9.9", "-Source", str(prod.root), "-ProdRoot", str(prod.root))
        assert released.returncode == EXIT_REFUSED, released.stdout + released.stderr
        assert "release: refused: the production handover record " in released.stderr
        assert not list(temp.glob("gepetto-release-prepare-*")), "refused before the first write"
        for name, script, args in (("activate", ACTIVATE, ("-Tag", "r1")), ("switch-back", SWITCH_BACK, ())):
            result = prod.run(script, *args)
            assert result.returncode == EXIT_REFUSED, (name, result.stdout + result.stderr)
            assert ("the generation being left, r2, cannot be frozen: the outgoing generation r2 is already "
                    "frozen") in result.stderr, name
            assert freeze.read_bytes() == kept, name
        assert prod.junctions() == ("r2", "r1") and not prod.journal.exists()
        assert (_handover_dir(prod) / "handover.json").exists()


# --------------------------------------------------------------------------- #
# Production adoption, prepared (activate -AdoptFrom)
# --------------------------------------------------------------------------- #


class Target:
    """X: a new root holding the release tree r2 of A (`prod`) and nothing
    else, its own instance and ports; Y: X's state root, empty until
    `copy_from` places the marker, the frozen generation and the manifest
    files of A's handover there."""

    def __init__(self, prod: Prod, base: Path) -> None:
        self.prod = prod
        self.root = base / "x"
        self.state = base / "y"
        self.temp = base / "x-temp"
        _copy_release(prod.root / "releases" / "r2", self.root / "releases" / "r2")
        self.ports = _reserved_service_ports()
        # F203-02: X's fence needs X's Observer machine file named (Prod's rule).
        machine_config_dir = base / "x-machine-local" / "machine-config"
        write(self.root / "instance" / "runtime.local.json", json.dumps({
            "paths": {"data_dir": self.state.as_posix(), "machine_config_dir": str(machine_config_dir)},
            "services": {name: {"port": self.ports[name]} for name in CONFIGURED},
        }))
        self.state.mkdir(parents=True)

    def copy_from(self, record: dict) -> None:
        """The copy step: A's frozen generation and every manifest file,
        byte for byte, under Y."""
        shutil.copytree(self.prod.state / "generations" / record["generation"],
                        self.state / "generations" / record["generation"])
        for entry in record["manifest"]:
            target = self.state / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.prod.state / entry["path"], target)

    @property
    def claim(self) -> Path:
        return _handover_dir(self.prod) / "claim.json"

    @property
    def pending(self) -> Path:
        return self.root / "release-ops" / "handover" / "pending.json"

    def adopt(self, temp: Path, answers: str, *args: str, x: Path | None = None) -> subprocess.CompletedProcess:
        """activate.ps1 of the capable tool checkout in its -AdoptFrom mode,
        the PL's typed answers on stdin."""
        script = self.prod.tools / "tools" / "release" / "activate.ps1"
        temp.mkdir(parents=True, exist_ok=True)
        return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
                               "-Tag", "r2", "-ProdRoot", str(x or self.root), "-AdoptFrom", str(self.prod.root), *args],
                              input=answers, capture_output=True, text=True, env=child_env(temp), timeout=900,
                              creationflags=NO_WINDOW)

    def untouched(self) -> tuple:
        """What a refused or check-only adoption must leave as it was."""
        return (_tree_bytes(self.prod.root / "release-ops"), self.prod.junctions(),
                self.claim.exists(), self.pending.exists(),
                sorted(p.relative_to(self.root).as_posix() for p in (self.root / "release-ops").rglob("*"))
                if (self.root / "release-ops").exists() else [],
                os.path.lexists(self.root / "current"), os.path.lexists(self.root / "activation.json"))

    def no_locks(self) -> bool:
        return not self.prod.release_lock.exists() and not (self.root / "release.lock").exists()


def _adoptable(prod: Prod, tmp_path: Path, before_handover=None) -> tuple[Target, dict]:
    """A handed over on r2 (r1 previous), X and Y prepared and copied."""
    _on_r2(prod)
    write(prod.state / "deployment_targets.yaml", "targets: []\n")
    write(prod.state / "release" / "note.txt", "kept")
    if before_handover:
        before_handover(prod)
    record = _handed_over(prod, tmp_path / "hand")
    target = Target(prod, tmp_path)
    target.copy_from(record)
    return target, record


def _junction(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                   check=True, capture_output=True, creationflags=NO_WINDOW)


def _refused_unwritten(target: Target, result: subprocess.CompletedProcess, before: tuple, named: str, case: str) -> None:
    assert result.returncode == EXIT_REFUSED, (case, result.stdout + result.stderr)
    assert named in result.stderr, (case, result.stderr)
    assert "[confirm]" not in result.stdout, case
    assert target.untouched() == before, case
    assert target.no_locks(), case


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _relocated(path: Path, hid: str) -> Path:
    """A' (SA'): the name an adoption of the handover `hid` renames a root to."""
    return path.with_name(f"{path.name}.relocated-{hid}")


def _prepared_by_hand(target: Target, record: dict) -> None:
    """#9's end state, as the tool writes it: A's claim, X's pending record."""
    prod = target.prod
    hid = record["handover_id"]
    write(target.claim, json.dumps({"kind": "gepetto.production-claim", "schema_version": 1, "handover_id": hid,
                                    "target_prod_root": str(target.root), "target_state_root": str(target.state),
                                    "created_at": _stamp()}))
    freeze = prod.root / "release-ops" / "generation-frozen" / f"{record['generation']}.json"
    write(target.pending, json.dumps({
        "kind": "gepetto.production-adoption", "schema_version": 1, "handover_id": hid,
        "source_prod_root": str(prod.root), "source_state_root": str(prod.state),
        "target_prod_root": str(target.root), "target_state_root": str(target.state),
        "relocated_prod_root": str(_relocated(prod.root, hid)), "relocated_state_root": str(_relocated(prod.state, hid)),
        **{k: record[k] for k in ("generation", "commit", "freeze_sha256")},
        "freeze_record": freeze.read_bytes().decode("utf-8"), "manifest": record["manifest"], "created_at": _stamp()}))


def _renamed_by_hand(target: Target, record: dict, *, state: bool = True) -> tuple[Path, Path]:
    """#11's end state: A renamed to A', then SA to SA' (state False: a run
    stopped between the two renames)."""
    hid = record["handover_id"]
    a_rel, sa_rel = _relocated(target.prod.root, hid), _relocated(target.prod.state, hid)
    target.prod.root.rename(a_rel)
    if state:
        target.prod.state.rename(sa_rel)
    return a_rel, sa_rel


def _archived(target: Target, hid: str, what: str) -> Path:
    return target.root / "release-ops" / "handover" / "archive" / f"{hid}-{what}-adopted.json"


@contextmanager
def _naming(root: Path):
    """A live interpreter of this user whose command line names `root`, outside
    the adoption's own process tree (the base interpreter: no venv launcher
    child left behind), ended by its handle."""
    process = subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-c", "import time; time.sleep(600)",
                                str(root)], creationflags=NO_WINDOW)
    try:
        yield process
    finally:
        process.kill()
        process.wait(timeout=30)


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.refusal")
class TestProductionAdoption:
    """activate -Tag <id> -ProdRoot <X> -AdoptFrom <A> adopts the handed-over
    root: every rule checked under X's lock and A's (the four roots disjoint,
    Y, X, A's handover and claim, A's own -Verify, X's fence, the copy at Y),
    then A's claim and X's pending record (PREPARED); A renamed to A' and SA
    to SA' (a failed second rename takes A' back at once); the first
    cut-over at X, the journal written only once A and SA are absent. Re-runs
    continue after both renames, refuse a re-created old path or only A
    renamed, -Cancel renames back, and -Resume finishes an archiving left
    part-way but refuses once A exists again."""

    @_on_capable_releases(current="r2")
    def test_check_only_passes_and_writes_nothing_and_a_declined_confirmation_neither(self, prod, tmp_path):
        target, record = _adoptable(prod, tmp_path)
        before = target.untouched()
        checked = target.adopt(tmp_path / "check", "", "-CheckOnly")
        assert checked.returncode == EXIT_OK, checked.stdout + checked.stderr
        assert "CHECK PASSED" in checked.stdout and "[confirm]" not in checked.stdout
        assert f"[verify] PASS: handover {record['handover_id']}" in checked.stdout, "#5 ran A's own verify"
        assert target.untouched() == before and target.no_locks()

        declined = target.adopt(tmp_path / "declined", "no\n")
        assert declined.returncode == EXIT_REFUSED, declined.stdout + declined.stderr
        assert f"not confirmed with 'adopt {record['handover_id']}'" in declined.stderr
        assert target.untouched() == before and target.no_locks()

    @_on_capable_releases(current="r2")
    def test_a_process_naming_a_stops_at_10_and_the_prepared_adoption_reruns_refuses_and_cancels(self, prod, tmp_path):
        """#10's process check: a live interpreter whose command line names A
        (outside the adoption's own process tree) refuses after #9, before any
        rename. Failure mechanism: a process still working in A keeps
        reaching it through paths the rename does not take back. The PREPARED
        state it leaves re-runs, refuses the standalone activate and the
        revoke, and cancels back to handed over."""
        target, record = _adoptable(prod, tmp_path)
        hid = record["handover_id"]
        freeze = prod.root / "release-ops" / "generation-frozen" / "r2.json"
        kept = ((_handover_dir(prod) / "handover.json").read_bytes(), freeze.read_bytes())

        with _naming(prod.root) as process:
            prepared = target.adopt(tmp_path / "adopt", f"adopt {hid}\n")
            assert prepared.returncode == EXIT_REFUSED, prepared.stdout + prepared.stderr
            assert "[adopt] PREPARED: claim and pending record written" in prepared.stdout
            assert "BLOCKED: processes may reach the handed-over root or its state root: interpreter " in prepared.stderr
            assert f"pid {process.pid} (it names the root: " in prepared.stderr
            written = (target.claim.read_bytes(), target.pending.read_bytes())
            rerun = target.adopt(tmp_path / "rerun", f"adopt {hid}\n")
            assert rerun.returncode == EXIT_REFUSED and f"pid {process.pid} (it names the root: " in rerun.stderr, rerun.stderr
            assert "already this adoption's" in rerun.stdout and "pending record this adoption's in every field" in rerun.stdout
            assert (target.claim.read_bytes(), target.pending.read_bytes()) == written
        assert prod.root.is_dir() and not os.path.lexists(_relocated(prod.root, hid)), "nothing renamed"
        claim = json.loads(target.claim.read_text(encoding="utf-8"))
        assert sorted(claim) == ["created_at", "handover_id", "kind", "schema_version", "target_prod_root",
                                 "target_state_root"]
        assert (claim["kind"], claim["schema_version"], claim["handover_id"]) == ("gepetto.production-claim", 1, hid)
        assert Path(claim["target_prod_root"]) == target.root and Path(claim["target_state_root"]) == target.state
        pending = json.loads(target.pending.read_text(encoding="utf-8"))
        assert (pending["kind"], pending["schema_version"], pending["handover_id"]) == ("gepetto.production-adoption", 1, hid)
        assert Path(pending["source_prod_root"]) == prod.root and Path(pending["source_state_root"]) == prod.state
        assert Path(pending["target_prod_root"]) == target.root and Path(pending["target_state_root"]) == target.state
        assert {k: pending[k] for k in ("generation", "commit", "freeze_sha256", "manifest")} == {
            k: record[k] for k in ("generation", "commit", "freeze_sha256", "manifest")}
        assert pending["freeze_record"] == freeze.read_bytes().decode("utf-8")
        assert (pending["relocated_prod_root"], pending["relocated_state_root"]) == (
            str(_relocated(prod.root, hid)), str(_relocated(prod.state, hid)))
        assert not os.path.lexists(target.root / "current") and not os.path.lexists(target.root / "previous")
        assert not (target.root / "activation.json").exists()
        assert not (target.root / "release-ops" / "generation-frozen").exists()
        assert sorted(p.name for p in (target.root / "release-ops").rglob("*") if p.is_file()) == ["pending.json"]
        assert ((_handover_dir(prod) / "handover.json").read_bytes(), freeze.read_bytes()) == kept
        assert prod.junctions() == ("r2", "r1") and target.no_locks()

        standalone = run_script(prod.tools / "tools" / "release" / "activate.ps1", tmp_path / "standalone",
                                "-Tag", "r2", "-ProdRoot", str(target.root))
        assert standalone.returncode == EXIT_REFUSED, standalone.stdout + standalone.stderr
        assert "this ProdRoot is PREPARED for an adoption" in standalone.stderr
        assert not os.path.lexists(target.root / "current") and not (target.root / "activation.json").exists()

        revoke = _handover_tool(prod, tmp_path / "revoke", "revoke r2\n", "-Revoke")
        assert revoke.returncode == EXIT_REFUSED and "the handover is claimed" in revoke.stderr, revoke.stderr

        write(target.root / "activation.json", "{}")
        late = target.adopt(tmp_path / "late", f"cancel {hid}\n", "-Cancel")
        assert late.returncode == EXIT_REFUSED, late.stdout + late.stderr
        assert "exists at the target root: the adoption is past its commit point and no tool takes it back" in late.stderr
        assert (target.claim.read_bytes(), target.pending.read_bytes()) == written
        (target.root / "activation.json").unlink()

        cancelled = target.adopt(tmp_path / "cancel", f"cancel {hid}\n", "-Cancel")
        assert cancelled.returncode == EXIT_OK, cancelled.stdout + cancelled.stderr
        assert not target.pending.exists() and not target.claim.exists()
        [archived] = (_handover_dir(prod) / "archive").glob(f"{hid}-claim-*-cancelled.json")
        assert archived.read_bytes() == written[0]
        assert target.no_locks()

        revoked = _handover_tool(prod, tmp_path / "revoked", "revoke r2\n", "-Revoke")
        assert revoked.returncode == EXIT_OK, revoked.stdout + revoked.stderr
        assert not freeze.exists() and (_handover_dir(prod) / "archive" / f"{hid}-revoked.json").exists()

    @_on_capable_releases(current="r2")
    def test_the_state_root_and_the_target_root_refuse_each_rule(self, prod, tmp_path):
        """#2 (Y) and #3 (X), one refusal per rule, each before any question."""
        target, record = _adoptable(prod, tmp_path)
        answers = f"adopt {record['handover_id']}\n"
        instance = target.root / "instance" / "runtime.local.json"
        config = instance.read_bytes()
        marker = target.state / sr.PRODUCTIVE_MARKER_NAME
        manifest = target.root / "releases" / "r2" / "release.json"
        capability = target.root / "releases" / "r2" / _CAPABILITY

        def data_dir(path: Path) -> None:
            doc = json.loads(config)
            doc["paths"]["data_dir"] = path.as_posix()
            instance.write_text(json.dumps(doc), encoding="utf-8")

        def restore_config() -> None:
            instance.write_bytes(config)

        cases = [
            ("marker-missing", lambda: marker.rename(marker.with_suffix(".off")),
             lambda: marker.with_suffix(".off").rename(marker), "no productive marker at "),
            ("marker-invalid", lambda: write(marker, '{"kind": "other", "schema_version": 1}'),
             lambda: shutil.copyfile(prod.state / sr.PRODUCTIVE_MARKER_NAME, marker), "is not exactly {kind: "),
            ("base-store", lambda: write(target.state / "registry" / "registry.db", b""),
             lambda: shutil.rmtree(target.state / "registry"), "holds base stores: "),
            ("second-generation", lambda: (target.state / "generations" / "r1").mkdir(),
             lambda: (target.state / "generations" / "r1").rmdir(), "expected only the directory r2"),
            ("generation-invalid", lambda: (target.state / "generations" / "r2" / "access" / "access.db").rename(
                target.state / "generations" / "r2" / "access" / "access.off"),
             lambda: (target.state / "generations" / "r2" / "access" / "access.off").rename(
                 target.state / "generations" / "r2" / "access" / "access.db"), "is not valid and COMPLETE for releases\\r2"),
            ("current", lambda: _junction(target.root / "current", target.root / "releases" / "r2"),
             lambda: os.rmdir(target.root / "current"), "current exists: the target root is not empty"),
            ("previous", lambda: _junction(target.root / "previous", target.root / "releases" / "r2"),
             lambda: os.rmdir(target.root / "previous"), "previous exists: the target root is not empty"),
            ("journal", lambda: write(target.root / "activation.json", "{}"),
             lambda: (target.root / "activation.json").unlink(), "unparsable activation journal "),
            ("receipt", lambda: write(target.root / "release-ops" / "r.json", "{}"),
             lambda: shutil.rmtree(target.root / "release-ops"), "holds files (r.json)"),
            ("frozen", lambda: write(target.root / "release-ops" / "generation-frozen" / "r2.json", "{}"),
             lambda: shutil.rmtree(target.root / "release-ops"), "holds files (r2.json)"),
            ("second-release", lambda: (target.root / "releases" / "r1").mkdir(),
             lambda: (target.root / "releases" / "r1").rmdir(), "expected only the directory r2"),
            ("not-capable", lambda: capability.rename(capability.with_suffix(".off")),
             lambda: capability.with_suffix(".off").rename(capability), "is not capable of store generations"),
            ("rehearsal", lambda: _rewrite_manifest(target.root / "releases" / "r2", rehearsal=True),
             lambda: _rewrite_manifest(target.root / "releases" / "r2", rehearsal=False), "is a rehearsal"),
        ]
        for case, apply, undo, named in cases:
            before = target.untouched()
            apply()
            result = target.adopt(tmp_path / case, answers)
            undo()
            _refused_unwritten(target, result, before, named, case)
        assert manifest.exists() and not target.claim.exists() and target.no_locks()

    @_on_capable_releases(current="r2")
    def test_the_four_roots_must_be_physically_disjoint(self, prod, tmp_path):
        """A1, before any lock: each pair of A, SA, X and Y equal, nested or
        around refuses, and so does a Y that is SA through a junction.
        Failure mechanism: an overlap means renaming A (or SA) also moves
        part of X or Y -- or a later write at X lands inside A."""
        target, record = _adoptable(prod, tmp_path)
        answers = f"adopt {record['handover_id']}\n"
        x_config = target.root / "instance" / "runtime.local.json"
        a_config = prod.root / "instance" / "runtime.local.json"
        kept = {x_config: x_config.read_bytes(), a_config: a_config.read_bytes()}
        inner_x = prod.state / "x2"
        a, sa, x, y = "the handed-over root A (", "its state root SA (", "the target root X (", "the state root Y ("

        def data_dir(config: Path, path: Path) -> None:
            path.mkdir(parents=True, exist_ok=True)
            doc = json.loads(kept[config])
            doc["paths"]["data_dir"] = path.as_posix()
            config.write_text(json.dumps(doc), encoding="utf-8")

        def inside_sa() -> None:
            write(inner_x / "instance" / "runtime.local.json", json.dumps({"paths": {"data_dir": target.state.as_posix()}}))

        def undo() -> None:
            for config, data in kept.items():
                config.write_bytes(data)
            for path in (target.root / "inner", prod.root / "st", inner_x):
                if path.exists():
                    shutil.rmtree(path)
            if os.path.lexists(tmp_path / "y-link"):
                os.rmdir(tmp_path / "y-link")

        cases = [
            ("x-y", lambda: data_dir(x_config, target.root / "inner"), None, (x, y)),
            ("sa-y", lambda: data_dir(x_config, prod.state), None, (sa, y)),
            ("a-x", lambda: None, prod.root, (a, x)),
            ("a-sa", lambda: data_dir(a_config, prod.root / "st"), None, (a, sa)),
            ("a-y", lambda: data_dir(x_config, tmp_path), None, (a, y)),
            ("sa-x", inside_sa, inner_x, (sa, x)),
            ("y-junction-to-sa", lambda: (_junction(tmp_path / "y-link", prod.state), data_dir(x_config, tmp_path / "y-link")),
             None, (sa, y)),
        ]
        for case, apply, x_root, labels in cases:
            before = target.untouched()
            apply()
            result = target.adopt(tmp_path / case, answers, x=x_root)
            undo()
            _refused_unwritten(target, result, before, "are not disjoint: physically ", case)
            assert all(label in result.stderr for label in labels), (case, result.stderr)
        assert not (inner_x / "release.lock").exists() and not prod.release_lock.exists()

    @_on_capable_releases(current="r2")
    def test_the_handed_over_root_refuses_each_rule_and_a_foreign_claim(self, prod, tmp_path):
        """#4: A's current, its commit, its journal, its handover record, the
        freeze record's sha256 and the claim."""
        target, record = _adoptable(prod, tmp_path)
        answers = f"adopt {record['handover_id']}\n"
        handover = _handover_dir(prod) / "handover.json"
        kept_record = handover.read_bytes()
        freeze = prod.root / "release-ops" / "generation-frozen" / "r2.json"
        kept_freeze = freeze.read_bytes()
        a_manifest = prod.root / "releases" / "r2" / "release.json"
        kept_manifest = a_manifest.read_bytes()
        foreign = {"kind": "gepetto.production-claim", "schema_version": 1, "handover_id": record["handover_id"],
                   "target_prod_root": str(tmp_path / "other"), "target_state_root": str(tmp_path / "other-y"),
                   "created_at": "2026-12-03T00:00:00.000Z"}

        def edit_record(**fields) -> None:
            handover.write_text(json.dumps(json.loads(kept_record) | fields), encoding="utf-8")

        cases = [
            ("current", lambda: prod.link("current", "r1"), lambda: prod.link("current", "r2"),
             "the current release of the handed-over root "),
            ("commit", lambda: _rewrite_manifest(prod.root / "releases" / "r2", commit="0" * 40),
             lambda: a_manifest.write_bytes(kept_manifest), "names commit " + "0" * 40),
            ("journal", lambda: prod.write_journal(op="activate", target="r2", old_current="r1", step="previous_done"),
             lambda: prod.journal.unlink(), "of the handed-over root is pending"),
            ("no-record", lambda: handover.rename(handover.with_suffix(".off")),
             lambda: handover.with_suffix(".off").rename(handover), "is not handed over"),
            ("record-invalid", lambda: write(handover, "{}"), lambda: handover.write_bytes(kept_record),
             "the handover record "),
            ("record-names-other", lambda: edit_record(state_root=str(tmp_path / "elsewhere")),
             lambda: handover.write_bytes(kept_record), "names state_root "),
            ("freeze-sha", lambda: freeze.write_bytes(kept_freeze + b"\n"), lambda: freeze.write_bytes(kept_freeze),
             "the handover " + record["handover_id"] + " recorded "),
            ("foreign-claim", lambda: write(target.claim, json.dumps(foreign)), lambda: target.claim.unlink(),
             "is claimed by another adoption"),
        ]
        for case, apply, undo, named in cases:
            before = target.untouched()
            apply()
            during = target.untouched()
            result = target.adopt(tmp_path / case, answers)
            assert target.untouched() == during, case
            undo()
            _refused_unwritten(target, result, before, named, case)

    @_on_capable_releases(current="r2")
    def test_a_handed_over_root_changed_after_the_handover_fails_its_verify(self, prod, tmp_path):
        """#5: A's own handover -Verify, a direct child under A's lock, refuses
        a manifest file changed at A after the handover; nothing is written."""
        target, record = _adoptable(prod, tmp_path)
        before = target.untouched()
        write(prod.state / "release" / "note.txt", "changed at A")
        result = target.adopt(tmp_path / "changed", f"adopt {record['handover_id']}\n")
        assert result.returncode == EXIT_REFUSED, result.stdout + result.stderr
        assert "is not silent and unchanged since the handover: handover -Verify exited 2" in result.stderr
        assert "the handover manifest differs: release/note.txt: " in result.stderr
        assert "[confirm]" not in result.stdout
        assert target.untouched() == before and target.no_locks()

    @_on_capable_releases(current="r2")
    def test_the_target_preconditions_fence_and_instance_text_refuse(self, prod, tmp_path):
        """#6: X's release integrity, X's fence (no current at X: the probes run
        on the tool's tree), an instance file of X naming A."""
        target, record = _adoptable(prod, tmp_path)
        answers = f"adopt {record['handover_id']}\n"
        stray = target.root / "releases" / "r2" / "stray.txt"
        extra = target.root / "instance" / "extra.json"
        config = target.root / "instance" / "runtime.local.json"
        kept_config = config.read_bytes()
        machine = tmp_path / "x-local" / "machine-config" / "observer.local.json"
        for case, named in (("integrity", "release r2 failed verification"),
                            ("fence", "services are running: listener on port "),
                            ("instance-names-a", "(the handed-over root or its state root)"),
                            ("instance-names-a-state", "(the handed-over root or its state root)"),
                            ("machine-file-names-a", f"{machine} names ")):
            before = target.untouched()
            if case == "integrity":
                write(stray, "x")
            elif case == "instance-names-a":
                write(extra, json.dumps({"source": str(prod.root)}))
            elif case == "instance-names-a-state":
                write(extra, json.dumps({"source": prod.state.as_posix()}))
            elif case == "machine-file-names-a":
                # A4: the Observer machine file X's instance names, read by
                # the text check of #6 (and handed to the stand-in probe).
                write(machine, json.dumps({"instances": [{"root": str(prod.root)}]}))
                _edit_json(target.root, ("instance", "runtime.local.json"),
                           lambda doc: doc["paths"].update(machine_config_dir=str(machine.parent)))
            if case == "fence":
                with _listening(target.ports["router"]):
                    result = target.adopt(tmp_path / case, answers)
            else:
                result = target.adopt(tmp_path / case, answers)
            stray.unlink(missing_ok=True)
            extra.unlink(missing_ok=True)
            config.write_bytes(kept_config)
            _refused_unwritten(target, result, before, named, case)
        calls = prod.probe_calls(tmp_path / "machine-file-names-a")
        assert any(call.endswith(f" config={machine}") for call in calls), ("X's fence probe got the machine file", calls)

    @_on_capable_releases(current="r2")
    def test_the_copy_at_y_refuses(self, prod, tmp_path):
        """#7: a changed store file, a changed manifest file, an extra file and
        a reparse point at Y."""
        target, record = _adoptable(prod, tmp_path)
        answers = f"adopt {record['handover_id']}\n"
        registry = target.state / "generations" / "r2" / "registry" / db_file_name("registry")
        kept_registry = registry.read_bytes()
        note = target.state / "release" / "note.txt"
        extra = target.state / "assessment" / "inputs" / "extra.json"
        link = target.state / "release" / "link"
        outside = tmp_path / "outside"
        outside.mkdir()
        cases = [
            ("store", lambda: registry.write_bytes(kept_registry + b"changed"), lambda: registry.write_bytes(kept_registry),
             "against the freeze record "),
            ("manifest-file", lambda: note.write_text("changed at Y", encoding="utf-8"),
             lambda: note.write_text("kept", encoding="utf-8"), "does not hold at "),
            ("extra-file", lambda: write(extra, "{}"), lambda: shutil.rmtree(target.state / "assessment"),
             "assessment/inputs/extra.json: not in the manifest"),
            ("reparse", lambda: _junction(link, outside), lambda: os.rmdir(link), "release/link: a reparse point"),
        ]
        for case, apply, undo, named in cases:
            before = target.untouched()
            apply()
            result = target.adopt(tmp_path / case, answers)
            undo()
            _refused_unwritten(target, result, before, named, case)
        if (target.state / "release" / "note.txt").exists():
            assert (target.state / "release" / "note.txt").read_text(encoding="utf-8") == "kept"

    def _assert_adopted(self, target: Target, record: dict, result: subprocess.CompletedProcess) -> dict:
        """The end state of #14: current at X, the journal done, the cut-over
        record naming A, A' and SA', the pending record archived, no
        previous, no freeze record and no lock at X; A and SA absent, A' and
        SA' holding them. Returns the archived pending record."""
        prod, hid = target.prod, record["handover_id"]
        a_rel, sa_rel = _relocated(prod.root, hid), _relocated(prod.state, hid)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert f"ADOPTED: {target.root} runs releases\\r2 on {target.state}, adopted from {prod.root} (handover {hid})" in result.stdout
        assert Path(os.readlink(target.root / "current")).name == "r2" and not os.path.lexists(target.root / "previous")
        journal = json.loads((target.root / "activation.json").read_text(encoding="utf-8"))
        assert (journal["op"], journal["target"], journal["old_current"], journal["step"]) == ("activate", "r2", None, "done")
        [cutover] = (target.root / "release-ops").glob("cutover-*.json")
        doc = json.loads(cutover.read_text(encoding="utf-8"))
        assert (doc["operation"], doc["target"], doc["old_current"], doc["outcome"]) == ("activate", "r2", None, "CONFIRMED")
        assert doc["adopted_from"] == {"prod_root": str(prod.root), "state_root": str(prod.state),
                                       "relocated_prod_root": str(a_rel), "relocated_state_root": str(sa_rel),
                                       "handover_id": hid, "freeze_sha256": record["freeze_sha256"]}
        assert not target.pending.exists()
        pending = json.loads(_archived(target, hid, "pending").read_text(encoding="utf-8"))
        assert (pending["relocated_prod_root"], pending["relocated_state_root"]) == (str(a_rel), str(sa_rel))
        assert sorted(p.name for p in (target.root / "release-ops" / "handover").rglob("*")) == sorted([
            "archive", f"{hid}-pending-adopted.json"])
        assert not (target.root / "release-ops" / "generation-frozen").exists()
        assert not (target.root / "release.lock").exists()
        assert not os.path.lexists(prod.root) and not os.path.lexists(prod.state)
        assert (a_rel / "release-ops" / "handover" / "claim.json").is_file() and (sa_rel / sr.PRODUCTIVE_MARKER_NAME).is_file()
        assert not (a_rel / "release.lock").exists()
        return pending

    @_on_capable_releases(current="r2")
    def test_a_full_adoption_renames_a_and_sa_and_switches_x_through_the_first_cutover(self, prod, tmp_path):
        """#1-#14. An open handle under A refuses #11 with nothing renamed;
        one under SA refuses the second rename and A' is renamed back at
        once. Failure mechanism: a rename half done leaves A renamed while SA
        stays live under its old name, and a later run builds on it. Then the
        adoption renames both and switches X through the first-cut-over
        branch, the cut-over record naming A, A' and SA'. -Resume after the
        journal is done finishes an archiving left part-way, which a plain
        re-run refuses."""
        target, record = _adoptable(prod, tmp_path)
        hid = record["handover_id"]
        a_rel, sa_rel = _relocated(prod.root, hid), _relocated(prod.state, hid)
        handover = _handover_dir(prod) / "handover.json"
        kept = handover.read_bytes()

        def unrenamed(case: str) -> None:
            assert prod.root.is_dir() and prod.state.is_dir(), case
            assert not os.path.lexists(a_rel) and not os.path.lexists(sa_rel), case
            assert target.claim.exists() and target.pending.exists() and target.no_locks(), case
            assert not (target.root / "activation.json").exists() and not os.path.lexists(target.root / "current"), case

        with open(handover, "rb"):
            held = target.adopt(tmp_path / "held-a", f"adopt {hid}\n")
        assert held.returncode == EXIT_REFUSED, held.stdout + held.stderr
        assert f"the handed-over root {prod.root} cannot be renamed to {a_rel}: " in held.stderr
        assert "nothing was renamed" in held.stderr
        unrenamed("held-a")
        with open(prod.state / sr.PRODUCTIVE_MARKER_NAME, "rb"):
            second = target.adopt(tmp_path / "held-sa", f"adopt {hid}\n")
        assert second.returncode == EXIT_REFUSED, second.stdout + second.stderr
        assert f"[adopt] renamed {prod.root} -> {a_rel}" in second.stdout
        assert f"the state root {prod.state} cannot be renamed to {sa_rel}: " in second.stderr
        assert f"{a_rel} was renamed back to {prod.root}: nothing is renamed" in second.stderr
        unrenamed("held-sa")

        adopted = target.adopt(tmp_path / "adopt", f"adopt {hid}\n")
        self._assert_adopted(target, record, adopted)
        assert "previous stays absent (first cut-over)" in adopted.stdout
        # F203-16: the #4 line names the release id, not the handover id twice.
        assert f"[adopt] A {prod.root}: handed over ({hid}), current r2 @ " in adopted.stdout
        assert "[journal] activate -> r2 (old current: none): the adoption's commit point" in adopted.stdout
        assert (a_rel / "release-ops" / "handover" / "handover.json").read_bytes() == kept

        again = target.adopt(tmp_path / "again", "", "-Resume")
        assert again.returncode == EXIT_OK and "nothing left to finish" in again.stdout, again.stdout + again.stderr

        # The journal done, the pending record not archived: only -Resume finishes.
        _archived(target, hid, "pending").rename(target.pending)
        plain = target.adopt(tmp_path / "plain", f"adopt {hid}\n")
        assert plain.returncode == EXIT_REFUSED and "is past its commit point" in plain.stderr, plain.stderr
        assert target.pending.exists() and "[confirm]" not in plain.stdout
        resumed = target.adopt(tmp_path / "resume", "", "-Resume")
        self._assert_adopted(target, record, resumed)
        assert "(already written)" in resumed.stdout and "[confirm]" not in resumed.stdout
        assert sum(line.startswith("[archive] ") for line in resumed.stdout.splitlines()) == 1

    @_on_capable_releases(current="r2")
    def test_a_pending_record_that_differs_or_names_another_target_refuses_before_anything(self, prod, tmp_path):
        """A2: a present pending record unequal in one field to what this run
        writes refuses at #4. Item 1: the record keeps the X and Y the PL
        confirmed; a run (#4, and -Resume past the commit point) whose X or Y
        is physically another directory refuses, one that reaches them
        through a junction passes. Failure mechanism: a changed instance file
        would switch the adoption to a Y the PL never confirmed."""
        target, record = _adoptable(prod, tmp_path)
        hid = record["handover_id"]
        _prepared_by_hand(target, record)
        kept = target.pending.read_bytes()
        before = target.untouched()
        target.pending.write_text(json.dumps(json.loads(kept) | {"freeze_record": json.loads(kept)["freeze_record"] + " "}),
                                  encoding="utf-8")
        during = target.untouched()
        differs = target.adopt(tmp_path / "differs", f"adopt {hid}\n")
        assert target.untouched() == during
        target.pending.write_bytes(kept)
        _refused_unwritten(target, differs, before, "differs from what this adoption writes: freeze_record;", "a2")

        y2, x2, alias = tmp_path / "y2", tmp_path / "x2", tmp_path / "y-alias"
        y2.mkdir()
        x2.mkdir()
        _junction(alias, target.state)

        def bound(**fields) -> None:
            target.pending.write_text(json.dumps(json.loads(kept) | fields), encoding="utf-8")

        journal = target.root / "activation.json"
        cases = [
            ("other-y", {"target_state_root": str(y2)}, (), f"target_state_root {y2} is not this run's Y "),
            ("other-x", {"target_prod_root": str(x2)}, (), f"target_prod_root {x2} is not this run's X "),
            ("resume-other-y", {"target_state_root": str(y2)}, ("-Resume",), f"target_state_root {y2} is not this run's Y "),
        ]
        for case, fields, args, named in cases:
            bound(**fields)
            if args:
                write(journal, json.dumps({"op": "activate", "target": "r2", "old_current": None, "step": "intent",
                                           "started_at": _stamp(), "updated_at": _stamp()}))
            during = target.untouched()
            result = target.adopt(tmp_path / case, f"adopt {hid}\n", *args)
            assert target.untouched() == during, case
            assert "was written for another target: " in result.stderr, (case, result.stderr)
            target.pending.write_bytes(kept)
            if args:
                journal.unlink()
            _refused_unwritten(target, result, before, named, case)

        bound(target_state_root=str(alias))
        aliased = target.adopt(tmp_path / "aliased", "", "-CheckOnly")
        assert aliased.returncode == EXIT_OK and "CHECK PASSED" in aliased.stdout, aliased.stdout + aliased.stderr
        target.pending.write_bytes(kept)
        assert target.untouched() == before and target.no_locks()

    @_on_capable_releases(current="r2")
    def test_only_a_renamed_or_a_recreated_old_path_refuses_and_cancel_renames_back(self, prod, tmp_path):
        """Only A renamed (a run stopped between its renames): a re-run
        refuses naming -Cancel; the cancel renames A' back. Both renamed with
        a journal intent at X: only -Resume continues (a plain re-run, the
        standalone activate and the cancel refuse). An old path re-created
        beside its renamed counterpart refuses the re-run, -Resume and
        -Cancel alike and changes nothing. Without the journal the cancel
        renames SA' and A' back, and the revoke then succeeds. Failure
        mechanism: a run that overwrites or builds on a re-created path, a
        cancel that renames onto an existing name, or a state only manual
        repair leaves."""
        target, record = _adoptable(prod, tmp_path)
        hid = record["handover_id"]
        _prepared_by_hand(target, record)
        a_rel, sa_rel = _renamed_by_hand(target, record, state=False)
        pending = target.pending.read_bytes()
        partial = target.adopt(tmp_path / "partial", f"adopt {hid}\n")
        assert partial.returncode == EXIT_REFUSED, partial.stdout + partial.stderr
        assert "stopped part-way through its renames (" in partial.stderr
        assert f"-AdoptFrom {prod.root} -Cancel renames back what was renamed; nothing was changed" in partial.stderr
        assert "[confirm]" not in partial.stdout and target.pending.read_bytes() == pending
        assert a_rel.is_dir() and not os.path.lexists(prod.root) and prod.state.is_dir() and not os.path.lexists(sa_rel)
        assert not (target.root / "activation.json").exists() and target.no_locks()

        cancelled = target.adopt(tmp_path / "cancel-partial", f"cancel {hid}\n", "-Cancel")
        assert cancelled.returncode == EXIT_OK, cancelled.stdout + cancelled.stderr
        assert f"[cancel] renamed {a_rel} -> {prod.root}" in cancelled.stdout
        assert prod.root.is_dir() and not os.path.lexists(a_rel) and prod.state.is_dir()
        assert not target.pending.exists() and not target.claim.exists() and target.no_locks()

        _prepared_by_hand(target, record)
        _renamed_by_hand(target, record)
        pending = target.pending.read_bytes()
        journal = target.root / "activation.json"
        write(journal, json.dumps({"op": "activate", "target": "r2", "old_current": None, "step": "intent",
                                   "started_at": _stamp(), "updated_at": _stamp()}))
        kept = journal.read_bytes()
        plain = target.adopt(tmp_path / "plain", f"adopt {hid}\n")
        assert plain.returncode == EXIT_REFUSED and "is past its commit point" in plain.stderr, plain.stderr
        assert f"-AdoptFrom {prod.root} -Resume" in plain.stderr
        standalone = run_script(prod.tools / "tools" / "release" / "activate.ps1", tmp_path / "standalone",
                                "-Tag", "r2", "-ProdRoot", str(target.root))
        assert standalone.returncode == EXIT_REFUSED and "is the cut-over of an adoption" in standalone.stderr, standalone.stderr
        late = target.adopt(tmp_path / "late", f"cancel {hid}\n", "-Cancel")
        assert late.returncode == EXIT_REFUSED and "no tool takes it back" in late.stderr, late.stderr

        prod.root.mkdir()
        for case, answers, args in (("run", f"adopt {hid}\n", ()), ("resume", "", ("-Resume",)),
                                    ("cancel", f"cancel {hid}\n", ("-Cancel",))):
            result = target.adopt(tmp_path / f"recreated-{case}", answers, *args)
            assert result.returncode == EXIT_REFUSED, (case, result.stdout + result.stderr)
            assert f"{prod.root} exists beside {a_rel}, its renamed counterpart" in result.stderr, (case, result.stderr)
            assert "nothing was changed" in result.stderr and "[confirm]" not in result.stdout, case
            assert os.listdir(prod.root) == [] and a_rel.is_dir() and sa_rel.is_dir(), case
            assert journal.read_bytes() == kept and target.pending.read_bytes() == pending, case
            assert not os.path.lexists(target.root / "current") and target.no_locks(), case
        prod.root.rmdir()
        journal.unlink()

        cancelled = target.adopt(tmp_path / "cancel-both", f"cancel {hid}\n", "-Cancel")
        assert cancelled.returncode == EXIT_OK, cancelled.stdout + cancelled.stderr
        assert cancelled.stdout.index(f"[cancel] renamed {sa_rel} -> {prod.state}") < cancelled.stdout.index(
            f"[cancel] renamed {a_rel} -> {prod.root}")
        assert prod.root.is_dir() and prod.state.is_dir() and not os.path.lexists(a_rel) and not os.path.lexists(sa_rel)
        assert not target.pending.exists() and not target.claim.exists() and target.no_locks()
        assert len(list((_handover_dir(prod) / "archive").glob(f"{hid}-claim-*-cancelled.json"))) == 2

        revoked = _handover_tool(prod, tmp_path / "revoke", "revoke r2\n", "-Revoke")
        assert revoked.returncode == EXIT_OK, revoked.stdout + revoked.stderr

    @_on_capable_releases(current="r2")
    def test_both_renamed_continue_at_12_and_a_recreated_a_stops_resume(self, prod, tmp_path):
        """Both renamed and no journal (a run stopped after #11): a `current`
        that appeared at X since refuses (#3 again); a declined confirmation
        moves nothing; the continuation (X's lock only) finishes #12-#14,
        #7 against the freeze record at A'. Afterwards a plain re-run and the
        cancel refuse, and -Resume refuses once A exists again. Failure
        mechanism: a continuation that skips #3 or the PL, or a -Resume that
        goes on while something re-created A."""
        target, record = _adoptable(prod, tmp_path)
        hid = record["handover_id"]
        _prepared_by_hand(target, record)
        a_rel, _ = _renamed_by_hand(target, record)

        _junction(target.root / "current", target.root / "releases" / "r2")
        grown = target.adopt(tmp_path / "grown", f"adopt {hid}\n")
        assert grown.returncode == EXIT_REFUSED, grown.stdout + grown.stderr
        assert f"{target.root / 'current'} exists: the target root is not empty" in grown.stderr
        assert "[confirm]" not in grown.stdout and not (target.root / "activation.json").exists()
        os.rmdir(target.root / "current")

        declined = target.adopt(tmp_path / "declined", "no\n")
        assert declined.returncode == EXIT_REFUSED, declined.stdout + declined.stderr
        assert "are renamed and X has no journal: the adoption continues at #12" in declined.stdout
        assert f"not confirmed with 'adopt {hid}'" in declined.stderr
        assert not (target.root / "activation.json").exists() and not os.path.lexists(target.root / "current")

        continued = target.adopt(tmp_path / "continued", f"adopt {hid}\n")
        self._assert_adopted(target, record, continued)
        assert "the adoption continues at #12" in continued.stdout

        plain = target.adopt(tmp_path / "plain", f"adopt {hid}\n")
        assert plain.returncode == EXIT_REFUSED and "has adopted " in plain.stderr, plain.stderr
        cancel = target.adopt(tmp_path / "cancel", f"cancel {hid}\n", "-Cancel")
        assert cancel.returncode == EXIT_REFUSED and "no tool takes it back" in cancel.stderr, cancel.stderr
        prod.root.mkdir()
        resumed = target.adopt(tmp_path / "resume", "", "-Resume")
        assert resumed.returncode == EXIT_REFUSED, resumed.stdout + resumed.stderr
        assert f"{prod.root} exists beside {a_rel}, its renamed counterpart" in resumed.stderr
        assert os.listdir(prod.root) == [] and a_rel.is_dir()

    @_on_capable_releases(current="r2")
    def test_revoke_shares_the_record_validation_and_thaws_a_complete_handover_freeze_only_on_proven(self, prod, tmp_path):
        """A record naming another commit refuses Verify and Revoke alike; a
        COMPLETE handover freeze without its record is thawed only when its
        integrity is PROVEN."""
        _on_r2(prod)
        doc = _handed_over(prod, tmp_path / "hand")
        record = _handover_dir(prod) / "handover.json"
        freeze = prod.root / "release-ops" / "generation-frozen" / "r2.json"
        kept = (record.read_bytes(), freeze.read_bytes())
        record.write_text(json.dumps(json.loads(kept[0]) | {"commit": "0" * 40}), encoding="utf-8")
        for name, args, answers in (("verify", ("-Verify",), ""), ("revoke", ("-Revoke",), "revoke r2\n")):
            result = _handover_tool(prod, tmp_path / name, answers, *args)
            assert result.returncode == EXIT_REFUSED, (name, result.stdout + result.stderr)
            assert f"names commit {'0' * 40}, the ProdRoot has {doc['commit']}" in result.stderr, (name, result.stderr)
            assert freeze.read_bytes() == kept[1] and not _thaw_records(prod), name
        record.unlink()

        registry = prod.state / "generations" / "r2" / "registry" / db_file_name("registry")
        original = registry.read_bytes()
        registry.write_bytes(original + b"changed")
        differ = _handover_tool(prod, tmp_path / "differ", "revoke r2\n", "-Revoke")
        assert differ.returncode == EXIT_REFUSED, differ.stdout + differ.stderr
        assert "the frozen integrity of r2 is DIFFER" in differ.stderr and "is not thawed" in differ.stderr
        assert "[confirm]" not in differ.stdout and freeze.read_bytes() == kept[1] and not _thaw_records(prod)
        registry.write_bytes(original)

        thawed = _handover_tool(prod, tmp_path / "proven", "revoke r2\n", "-Revoke")
        assert thawed.returncode == EXIT_OK, thawed.stdout + thawed.stderr
        assert "the complete freeze of the handover " + doc["handover_id"] in thawed.stdout
        [thaw] = _thaw_records(prod)
        assert (thaw["generation"], thaw["freeze_sha256"]) == ("r2", doc["freeze_sha256"])
        assert (thaw["detail"]["integrity"], thaw["detail"]["complete"]) == ("PROVEN", True)
        assert not freeze.exists() and prod.junctions() == ("r2", "r1") and not prod.release_lock.exists()

    @_on_capable_releases(current="r2")
    def test_verify_refuses_a_manifest_that_is_no_exact_set(self, prod, tmp_path):
        """Item 3 at A: a file added under a manifest tree, a reparse point in
        one, and a duplicated manifest path each refuse -Verify."""
        _on_r2(prod)
        write(prod.state / "assessment" / "derived" / "d.json", "{}")
        _handed_over(prod, tmp_path / "hand")
        record = _handover_dir(prod) / "handover.json"
        kept = record.read_bytes()
        added = prod.state / "assessment" / "derived" / "added.json"
        write(added, "{}")
        result = _handover_tool(prod, tmp_path / "added", "", "-Verify")
        assert result.returncode == EXIT_REFUSED and "assessment/derived/added.json: not in the manifest" in result.stderr, result.stderr
        added.unlink()
        link = prod.state / "assessment" / "derived" / "link"
        _junction(link, prod.state / "generations")
        result = _handover_tool(prod, tmp_path / "reparse", "", "-Verify")
        assert result.returncode == EXIT_REFUSED and "assessment/derived/link: a reparse point" in result.stderr, result.stderr
        os.rmdir(link)
        doc = json.loads(kept)
        doc["manifest"].append(doc["manifest"][0])
        record.write_text(json.dumps(doc), encoding="utf-8")
        result = _handover_tool(prod, tmp_path / "twice", "", "-Verify")
        assert result.returncode == EXIT_REFUSED and ": listed twice" in result.stderr, result.stderr
        record.write_bytes(kept)
        result = _handover_tool(prod, tmp_path / "kept", "", "-Verify")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr


# A release test module of its own, run in a child pytest whose environment
# carries the decoys: a module-scoped builder (set-up and teardown) and a test,
# each recording what this process, an implicitly inheriting child, a
# `child_env` child and a release tool started by `run_script` see of the
# instance/root variables, and what reaches them when a caller sets them.
_ISOLATION_PROBE = r'''
import json
import os
import subprocess
import sys

import pytest

from os_organism.E3.devtools.tests.release_fixtures import (  # noqa: F401 - autouse fixture
    NO_WINDOW, child_env, isolated_instance_roots, run_script,
)

NAMES = json.loads(os.environ["OS_ORGANISM_FIXTURE_NAMES"])
MARKER = os.environ["OS_ORGANISM_FIXTURE_MARKER"][::-1]  # reversed: its own variable never matches
# Each name's value, plus every variable whose value holds the decoy marker.
DUMP = ("import json, os, sys; names, marker = json.loads(sys.argv[1]), sys.argv[2]; "
        "print(json.dumps({'names': {n: os.environ.get(n) for n in names}, "
        "'marked': sorted(k for k, v in os.environ.items() if marker in v)}))")
TOOL = ("$names = $args[0] | ConvertFrom-Json; $marker = $args[1]; $o = [ordered]@{}; "
        "foreach ($n in $names) { $o[$n] = [Environment]::GetEnvironmentVariable($n) }; "
        "$m = @(Get-ChildItem Env: | Where-Object { $_.Value.Contains($marker) } | ForEach-Object Name | Sort-Object); "
        "[ordered]@{ names = $o; marked = $m } | ConvertTo-Json -Compress")


def _python(env=None):
    out = subprocess.run([sys.executable, "-c", DUMP, json.dumps(NAMES), MARKER], env=env,
                         capture_output=True, text=True, check=True, creationflags=NO_WINDOW)
    return json.loads(out.stdout)


def _tool(temp, **env):
    script = temp / "seen.ps1"
    script.write_text(TOOL, encoding="utf-8")
    result = run_script(script, temp, json.dumps(NAMES), MARKER, **env)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _here():
    return {"names": {n: os.environ.get(n) for n in NAMES},
            "marked": sorted(k for k, v in os.environ.items() if MARKER in v)}


def observe(stage, temp):
    temp.mkdir(parents=True, exist_ok=True)
    explicit = {name: "explicit:" + name for name in NAMES}
    seen = {
        "in_process": _here(),
        "implicit": _python(),
        "child_env": _python(child_env(temp)),
        "release_tool": _tool(temp),
        "child_env_explicit": _python(child_env(temp, **explicit)),
        "release_tool_explicit": _tool(temp, **explicit),
    }
    with open(os.environ["OS_ORGANISM_FIXTURE_REPORT"], "a", encoding="utf-8") as report:
        report.write(json.dumps({"stage": stage, "seen": seen}) + "\n")


@pytest.fixture(scope="module")
def builder(tmp_path_factory):
    observe("builder_setup", tmp_path_factory.mktemp("setup"))
    yield
    observe("builder_teardown", tmp_path_factory.mktemp("teardown"))


def test_case(builder, tmp_path):
    observe("test", tmp_path)
'''


@pytest.mark.os_organism_proof("dev.release_tooling.oracle.integrity")
class TestAmbientInstanceIsolation:
    """AC8 (BL-206 AP-A5): a release test started from a shell whose
    instance/root variables point at an installation never hands them to the
    code it runs. Inherited, they bind every child -- the release tools, the
    migrations of a builder, the release's own Python -- to that
    installation's configuration and state instead of the scratch ProdRoot."""

    def test_the_name_list_holds_every_loader_location_and_its_legacy_spelling(self):
        """The literal list (PL ruling E43) is what the isolation removes: a
        location the loader resolves but the list lacks would reach every child."""
        loader = {name for (_path, name), reason in DIRECT_ENV_REGISTRY.items()
                  if reason is EnvReason.SOURCE_OVERRIDE}
        assert loader, "the registry names the loader's location variables"
        assert loader <= set(INSTANCE_ROOT_VARIABLES), sorted(loader - set(INSTANCE_ROOT_VARIABLES))
        assert "GEPETTO_ROOT" in INSTANCE_ROOT_VARIABLES
        assert "GEPETTO_INSTANCE_DIR" in INSTANCE_ROOT_VARIABLES

    #: The oracle's own spelling of the four, independent of the list under test.
    AMBIENT = ("OS_ORGANISM_ROOT", "OS_ORGANISM_INSTANCE_DIR", "GEPETTO_ROOT", "GEPETTO_INSTANCE_DIR")

    def test_a_release_test_started_with_ambient_roots_hands_none_of_them_on(self, tmp_path):
        marker = "decoy-installation-bl206-a5"
        decoy = tmp_path / marker
        write(decoy / "config" / "runtime.json", json.dumps({"decoy": "BL-206 AP-A5"}))
        write(decoy / "instance" / "runtime.local.json", json.dumps({"decoy": "BL-206 AP-A5"}))
        before = tree_state(decoy)
        decoys = {name: str(decoy / ("instance" if name.endswith("INSTANCE_DIR") else "") / name.lower())
                  for name in self.AMBIENT}
        probe = tmp_path / "probe" / "test_isolation_probe.py"
        write(probe, _ISOLATION_PROBE)
        write(tmp_path / "probe" / "pytest.ini", "[pytest]\n")
        report = tmp_path / "seen.jsonl"
        # The decoys exist only in this child's environment, as in a shell
        # that sets them; no pytest option or plugin of this run is inherited.
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYTEST_")}
        env |= decoys | {"PYTHONPATH": str(REPO_ROOT), "PYTHONDONTWRITEBYTECODE": "1",
                         "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "OS_ORGANISM_FIXTURE_REPORT": str(report),
                         "OS_ORGANISM_FIXTURE_NAMES": json.dumps(self.AMBIENT), "OS_ORGANISM_FIXTURE_MARKER": marker[::-1]}
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", str(probe), "-q", "-p", "no:cacheprovider",
             "-c", str(tmp_path / "probe" / "pytest.ini"), "--rootdir", str(tmp_path / "probe"),
             "--basetemp", str(tmp_path / "probe-temp")],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
        assert [row["stage"] for row in rows] == ["builder_setup", "test", "builder_teardown"]
        assert all(len(row["seen"]) == 6 for row in rows)
        leaked, lost = {}, {}
        for row in rows:
            for context, seen in row["seen"].items():
                where = f"{row['stage']}/{context}"
                if seen["marked"]:
                    leaked[where + "/<marker>"] = seen["marked"]
                for name in self.AMBIENT:
                    if context.endswith("_explicit"):
                        if seen["names"][name] != "explicit:" + name:
                            lost[f"{where}/{name}"] = seen["names"][name]
                    elif seen["names"][name] is not None:
                        leaked[f"{where}/{name}"] = "decoy" if seen["names"][name] == decoys[name] else "other"
        assert leaked == {}, f"inherited instance/root values reached the release test or its children: {leaked}"
        assert lost == {}, f"values the caller set explicitly did not arrive: {lost}"
        assert tree_state(decoy) == before

    def test_every_release_test_carries_the_isolation_fixture(self, tmp_path):
        """A release test module that does not import `isolated_instance_roots`
        runs its builders and children with whatever the shell set: the autouse
        fixture applies only where its name is imported (WO-206-A6, PM2). The
        modules are the ones importing from `release_fixtures`; their tests are
        read from a real collection, so what is checked is what pytest runs."""
        here = Path(__file__).resolve().parent
        modules = sorted(
            path for path in here.glob("test_*.py")
            if any(isinstance(node, ast.ImportFrom) and node.module == "os_organism.E3.devtools.tests.release_fixtures"
                   for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
        )
        assert {"test_release_activate.py", "test_release_materialize.py"} <= {path.name for path in modules}
        report = tmp_path / "fixtures.json"
        write(tmp_path / "plugin" / "release_isolation_probe.py", _FIXTURE_PROBE)
        # No option of this run (its basetemp, its xdist) reaches the collection.
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYTEST_")}
        env |= {"PYTHONPATH": os.pathsep.join((str(tmp_path / "plugin"), str(REPO_ROOT))),
                "PYTHONDONTWRITEBYTECODE": "1", "OS_ORGANISM_FIXTURE_REPORT": str(report)}
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", *map(str, modules), "--collect-only", "-q",
             "-p", "release_isolation_probe", "-p", "no:cacheprovider", "-p", "no:xdist",
             "--basetemp", str(tmp_path / "collect-temp")],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=300, creationflags=NO_WINDOW,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        carried = json.loads(report.read_text(encoding="utf-8"))
        assert {nodeid.partition("::")[0].rpartition("/")[2] for nodeid in carried} == {path.name for path in modules}
        assert [nodeid for nodeid, has in carried.items() if not has] == []


#: Records, for every collected test, whether its fixture closure holds the
#: isolation fixture (autouse fixtures included, as pytest resolves them).
_FIXTURE_PROBE = """
import json
import os


def pytest_collection_finish(session):
    seen = {item.nodeid: "isolated_instance_roots" in item.fixturenames for item in session.items}
    with open(os.environ["OS_ORGANISM_FIXTURE_REPORT"], "w", encoding="utf-8") as report:
        json.dump(seen, report)
"""
