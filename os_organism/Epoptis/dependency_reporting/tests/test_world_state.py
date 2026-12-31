"""World-state observation.

The drift fixture at the bottom is the test this AP exists for. The existing
live smoke proves the reporter does not damage a *conforming* machine, which is
the easy case: nothing there is trying to reconcile anything. The interesting
case is a world that is visibly wrong — a pin that does not match the running
interpreter, an environment missing most of its packages and carrying one nobody
asked for — because that is precisely the state a package manager will try to
fix if it is given the chance. This test puts the reporter in front of exactly
that and then proves the canonical environment did not move.

The fixture is built in a throwaway directory and observed via ``--repo-root``.
The canonical ``.venv`` is never mutated to create a test condition; doing that
would be reproducing the 2026-08-16 incident on purpose and calling it coverage.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import constraints as _constraints
from os_organism.Epoptis.dependency_reporting import consumers as _consumers
from os_organism.Epoptis.dependency_reporting import probes as _probes
from os_organism.Epoptis.dependency_reporting import report as _report
from os_organism.Epoptis.dependency_reporting import worlds as w
from os_organism.Epoptis.dependency_reporting.manifest import (
    load_manifest as _load_manifest,
)

REPO_ROOT = Path(__file__).resolve().parents[4]

# --------------------------------------------------------------------------
# the non-interference guard
# --------------------------------------------------------------------------

_GOOD = ["uv", "tree", "--frozen", "--offline", "--no-python-downloads", "--project", "."]


@pytest.mark.parametrize("verb", [
    "sync",
    pytest.param("lock", marks=pytest.mark.tier_b),
    pytest.param("add", marks=pytest.mark.tier_b),
    pytest.param("pip", marks=pytest.mark.tier_b),
])
def test_every_reconciling_verb_is_refused(verb):
    """The allowlist, from the other side. `uv lock --check` is in here too.

    It reads like a harmless question, and this work order forbids `uv lock`
    without an exception clause — so the guard has none either.
    """
    argv = ["uv", verb, "--frozen", "--offline", "--no-python-downloads"]
    with pytest.raises(w.NonInterferenceError, match="allowlist"):
        w.assert_noninterfering(argv)


def test_uv_lock_check_specifically_is_refused():
    with pytest.raises(w.NonInterferenceError):
        w.assert_noninterfering(["uv", "lock", "--check", "--offline", "--no-python-downloads", "--frozen"])


@pytest.mark.parametrize("flag", [
    "--upgrade",
    pytest.param("--refresh", marks=pytest.mark.tier_b),
    pytest.param("--output-file", marks=pytest.mark.tier_b),
])
def test_flags_that_could_change_the_observed_state_are_refused(flag):
    with pytest.raises(w.NonInterferenceError, match="can change what it observes"):
        w.assert_noninterfering([*_GOOD, flag])


def test_run_uv_cannot_bypass_the_guard():
    """The guard is inside the spawn path, not merely next to it."""
    with pytest.raises(w.NonInterferenceError):
        w.run_uv(["uv", "sync"])


# --------------------------------------------------------------------------
# version comparison
# --------------------------------------------------------------------------


@pytest.mark.tier_b
@pytest.mark.parametrize(
    ("left", "right", "equal"),
    [
        ("1.0", "1.0.0", True),
        ("0.4.6", "0.4.6.post0", False),
        ("nightly", "other", False),
    ],
)
def test_versions_are_compared_by_pep_440_not_by_text(left, right, equal):
    assert w.versions_equal(left, right) is equal


@pytest.mark.tier_b
@pytest.mark.parametrize(
    ("pin", "actual", "expected"),
    [
        ("3.14", "3.14.7", True),
        ("3.14.6", "3.14.7", False),
    ],
)
def test_a_less_specific_pin_is_satisfied_by_any_matching_micro(pin, actual, expected):
    assert w.pin_satisfied(pin, actual) is expected


# --------------------------------------------------------------------------
# the four-way population comparison
# --------------------------------------------------------------------------


def test_the_four_sets_partition_the_union():
    expected = {"a": "1.0.0", "b": "2.0.0", "c": "3.0.0"}
    installed = {"a": "1.0.0", "b": "2.1.0", "d": "4.0.0"}
    result = w.compare_populations(expected, installed)

    assert [p["name"] for p in result.match] == ["a"]
    assert [p["name"] for p in result.mismatch] == ["b"]
    assert result.mismatch[0] == {"name": "b", "expected": "2.0.0", "installed": "2.1.0"}
    assert [p["name"] for p in result.missing] == ["c"]
    assert [p["name"] for p in result.extraneous] == ["d"]
    assert result.diverges


# --------------------------------------------------------------------------
# projection parsing
# --------------------------------------------------------------------------


def test_a_projection_that_could_not_be_taken_is_unknown_not_conforming(tmp_path):
    """A missing expected set must never read as an empty expected set."""
    projection = w.Projection({}, [], None, ["uv", "tree"], error="uv exploded", failure_kind="parse-failed")
    check = w.check_environment(tmp_path, tmp_path / ".venv", projection)
    assert check.verdict == w.UNKNOWN
    assert check.observation_status == "parse-failed"


# --------------------------------------------------------------------------
# what is installed, read off the disk without asking the network
#
# BL-138 AP-X-3-FIX (F138-11) moved this section here from
# `test_declarations.py`. It exercises `w.installed_distributions` and
# `w.site_packages`, which is this module's subject; it sat next to the
# upstream-declaration tests only because the AP that wrote it happened to be
# working in that file.
# --------------------------------------------------------------------------
def _dist_info(site_packages: Path, name: str, version: str, *, body: str = "") -> Path:
    """One `*.dist-info/METADATA` of the shape an installer writes."""
    directory = site_packages / f"{name}-{version}.dist-info"
    directory.mkdir(parents=True)
    header = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
    (directory / "METADATA").write_text(
        header + ("\n" + body if body else ""), encoding="utf-8"
    )
    return directory


@pytest.mark.os_organism_proof("epoptis.real_observation_contract.oracle.dist_info_metadata")
class TestInstalledMetadataIsRead:
    """The parser, against metadata this test wrote.

    `installed_distributions` is deliberately a filesystem read and not a uv or
    pip subprocess -- the one thing this observation must never do is reconcile
    the environment while measuring it. That makes the header parse the whole
    contract, and until now it was reachable only through `@pytest.mark.live`
    tests that no gate runs.
    """

    def test_a_dist_info_yields_its_canonical_name_and_version(self, tmp_path):
        _dist_info(tmp_path, "Some_Package", "1.2.3")
        assert w.installed_distributions(tmp_path) == {"some-package": "1.2.3"}

@pytest.mark.os_organism_proof("epoptis.real_observation_contract.non_vacuity.dist_info_metadata")
class TestInstalledMetadataLive:
    """The same parser, against the environment this suite is running in.

    The class above would pass unchanged against a `.venv` that had been
    deleted. This one is the non-vacuity half: it reads the executing
    interpreter's real `site-packages` and cross-checks it against
    `importlib.metadata`, which answers the same question through an entirely
    different code path. A hand parser that drifted would disagree with the
    stdlib one, and nothing else in this package would notice.

    The executing interpreter is the seam, not `<repo>/.venv`: a NonPrimary
    worktree has no local venv by contract, while `importlib.metadata` still
    answers for the interpreter that is running this test.
    """

    @staticmethod
    def _canonical_world() -> Path:
        found = w.site_packages(Path(sys.prefix))
        if found is None:
            pytest.skip("the executing interpreter has no site-packages on this host")
        return found

    def test_every_reading_agrees_with_the_stdlib_metadata_reader(self):
        installed = w.installed_distributions(self._canonical_world())
        compared = 0
        mismatches = []
        for name, version in sorted(installed.items()):
            try:
                stdlib = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                continue
            compared += 1
            if stdlib != version:
                mismatches.append((name, version, stdlib))
        assert not mismatches, f"disagrees with importlib.metadata: {mismatches}"
        assert compared > 20, (
            f"only {compared} distributions were cross-checked; the comparison is thin"
        )


# --------------------------------------------------------------------------
# environment origin — the projection follows how the environment was made
#
# BL-168 AP-3. Every layout below is a scratch directory. A dev lane carries a
# `.git` entry; a materialized release carries manifest v1 `release.json` whose
# lock_digest names its uv.lock and is synced `--no-dev`. The SAME installed
# population is judged under both, so a verdict that does not move with the
# origin evidence would fail here rather than pass by accident.
# --------------------------------------------------------------------------

RUNTIME = {"fastapi": "0.1.0", "anyio": "4.0.0"}
DEV_ONLY = {"pytest": "9.0.0"}
_LOCK_TEXT = "version = 1\n# scratch lock\n"


def _lock_digest(text: str = _LOCK_TEXT) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _release_manifest(**over: object) -> dict:
    doc = {
        "schema_version": 1,
        "tag": "v9.9.9",
        "commit": "a" * 40,
        "source_digest": "sha256:" + "1" * 64,
        "tree_digest": "sha256:" + "2" * 64,
        "lock_digest": _lock_digest(),
        "python": "3.14.0",
        "uv_version": "0.12.2",
        "materializer_version": "b" * 40,
        "caddy": {"version": "2.11.4", "sha256": "c" * 64},
        "venv_digest": "sha256:" + "3" * 64,
        "rehearsal": False,
        "materialized_at": "2026-10-16T00:00:00Z",
    }
    doc.update(over)
    return doc


def _world(root: Path, *, git: str | None = None, release: dict | None = None,
           installed: dict[str, str] | None = None) -> Path:
    """A scratch world: lock, pin, venv with exactly ``installed`` dist-infos."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "uv.lock").write_bytes(_LOCK_TEXT.encode("utf-8"))
    (root / "pyproject.toml").write_text('[project]\nname = "proj"\nversion = "0.1.0"\n', encoding="utf-8")
    (root / ".python-version").write_text("3.14\n", encoding="utf-8")
    if git == "dir":
        (root / ".git").mkdir()
    elif git == "file":
        (root / ".git").write_text("gitdir: elsewhere/.git/worktrees/x\n", encoding="utf-8")
    if release is not None:
        (root / "release.json").write_text(json.dumps(release), encoding="utf-8")
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"")
    site = root / ".venv" / "Lib" / "site-packages"
    site.mkdir(parents=True)
    for name, version in (installed if installed is not None else RUNTIME).items():
        _dist_info(site, name, version)
    return root


def _tree_payload(argv: list[str]) -> str:
    """uv tree's answer for the scratch lock: runtime always, `dev` unless --no-dev."""
    packages = dict(RUNTIME)
    roots = [{"id": "proj==0.1.0"}]
    if "--no-dev" not in argv:
        packages.update(DEV_ONLY)
        roots.append({"id": "proj:dev==0.1.0"})
    resolution = {
        f"{name}=={version}": {"name": name, "version": version, "source": {"registry": "https://pypi.org/simple"}}
        for name, version in packages.items()
    }
    resolution["proj==0.1.0"] = {"name": "proj", "version": "0.1.0", "source": {"virtual": "."}}
    return "uv chatter\n" + json.dumps({"schema": {"version": "preview"}, "roots": roots, "resolution": resolution})


@pytest.fixture
def fake_uv(monkeypatch):
    """Every uv argv the observer builds, answered offline and recorded."""
    calls: list[list[str]] = []

    def run(argv, timeout=w.UV_TIMEOUT_SEC):
        w.assert_noninterfering(argv)
        calls.append(list(argv))
        if argv[1] == "tree":
            return True, _tree_payload(argv), 0
        return True, "", 0

    monkeypatch.setattr(w, "run_uv", run)
    monkeypatch.setattr(w, "executed_interpreter_version", lambda _p: ("3.14.0", "ok"))
    return calls


def test_an_absent_world_root_states_an_unknown_origin_the_collector_can_read(tmp_path):
    """F205-30: the Observer's collector reads `world_state.environment_origin`
    as a required object (kind dev-checkout | materialized-release | unknown,
    projection_flags, reason, evidence; `report.rs` EnvironmentOrigin). A null
    there for one absent world root rejected the environment's whole report.
    The absent root is an origin of kind `unknown` that says why, with no
    projection flags; its three checks stay unknown."""
    missing = tmp_path / "not-there"
    state = w.UvWorldObserver(origin_root=tmp_path).observe("fixture", missing).to_dict()
    origin = state["environment_origin"]
    assert origin == {"kind": w.ORIGIN_UNKNOWN, "projection_flags": [],
                      "reason": f"project root does not exist: {missing}", "evidence": {}}
    assert state["world_root_exists"] is False
    assert {state[c]["verdict"] for c in ("lock_currency", "environment", "interpreter_conformity")} == {w.UNKNOWN}


class TestOriginClassification:
    """Which evidence selects which projection — and what evidence cannot."""

    @pytest.mark.parametrize("package", [None, "os_organism"], ids=["v1", "v2-os_organism"])
    def test_a_manifest_v1_naming_this_lock_is_a_release_projected_without_dev(self, tmp_path, package):
        """v1, and v2 whose package its own file listing confirms (BL-205)."""
        layout = {} if package is None else {"schema_version": 2, "package": package}
        world = _world(tmp_path / "release", release=_release_manifest(**layout))
        if package is not None:
            (world / "release.files.sha256").write_text(f"{'0' * 64}  {package}/__init__.py\n", encoding="utf-8")
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_RELEASE
        assert origin.projection_flags == ("--no-dev",)
        assert origin.evidence["lock_digest"] == origin.evidence["observed_lock_digest"]
        assert origin.evidence["tag"] == "v9.9.9"
        assert origin.evidence["package"] == (package or "Gepetto")
        assert "--no-dev" in origin.reason

    @pytest.mark.parametrize(
        ("label", "layout", "reason"),
        [
            ("release and checkout at once", {"git": "dir", "release": _release_manifest()}, "contradictory"),
            pytest.param("lock_digest names another lock",
                         {"release": _release_manifest(lock_digest="sha256:" + "f" * 64)}, "does not describe",
                         marks=pytest.mark.tier_b),
            pytest.param("schema_version 2", {"release": _release_manifest(schema_version=2)}, "schema_version 2",
                         marks=pytest.mark.tier_b),
        ],
    )
    def test_contradictory_or_malformed_evidence_is_unknown(self, tmp_path, label, layout, reason):
        world = _world(tmp_path / "w", **layout)
        origin = w.classify_origin(world, world)
        assert origin.kind == w.ORIGIN_UNKNOWN, label
        assert reason in origin.reason, origin.reason

# A release as the materializer leaves it, restated here: manifest v1 whose
# tree_digest is the sha256 of release.files.sha256 (sorted `<sha256>  <path>`
# lines), the Assessment world's markers listed there and present on disk.
_ASSESSMENT = "Gepetto/E3/assessment"
_ASSESSMENT_MARKERS = ("uv.lock", ".python-version", ".venv/pyvenv.cfg", ".venv/Scripts/python.exe")
_NESTED_REASONS = {
    "legacy": "Assessment venv is missing from this release",
    "unlisted": "not listed in release.files.sha256",
    "absent": "but missing on disk",
    "digest": "release inventory digest",
    "no-inventory": "missing or unreadable",
    "other-world": "only the root environment",
}


def _release_with_assessment(base: Path, *, venv: bool = True, listed: bool = True, on_disk: bool = True,
                             tree_digest: str | None = None, package: str | None = None) -> Path:
    """``package``: a manifest v2 of that layout (its ``__init__.py`` listed),
    the Assessment world under it; ``None``: manifest v1."""
    root = _world(base)
    world = _ASSESSMENT if package is None else f"{package}/E3/assessment"
    markers = [f"{world}/{marker}" for marker in _ASSESSMENT_MARKERS if venv or not marker.startswith(".venv/")]
    if on_disk:
        for marker in markers:
            (root / marker).parent.mkdir(parents=True, exist_ok=True)
            (root / marker).write_bytes(b"marker\n")
    entries = {"uv.lock": _LOCK_TEXT.encode("utf-8")} | ({marker: b"marker\n" for marker in markers} if listed else {})
    if package is not None:
        entries[f"{package}/__init__.py"] = b""
    inventory = "".join(f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in sorted(entries.items()))
    (root / "release.files.sha256").write_bytes(inventory.encode("utf-8"))
    digest = "sha256:" + hashlib.sha256(inventory.encode("utf-8")).hexdigest()
    layout = {} if package is None else {"schema_version": 2, "package": package}
    (root / "release.json").write_text(json.dumps(_release_manifest(tree_digest=tree_digest or digest, **layout)),
                                       encoding="utf-8")
    return root


class TestNestedReleaseWorld:
    """The Assessment world under a release is release origin on its inventory alone."""

    @pytest.mark.tier_b
    @pytest.mark.parametrize(("case", "layout", "world"), [
        ("legacy", {"venv": False}, _ASSESSMENT),
        ("digest", {"tree_digest": "sha256:" + "9" * 64}, _ASSESSMENT),
        ("other-world", {}, "Gepetto/EC/device_agents"),
    ])
    def test_every_unproven_nested_world_is_unknown_for_its_own_reason(self, tmp_path, case, layout, world):
        root = _release_with_assessment(tmp_path / "release", **layout)
        if case == "no-inventory":
            (root / "release.files.sha256").unlink()
        origin = w.classify_origin(root, root / world)
        assert origin.kind == w.ORIGIN_UNKNOWN
        assert origin.projection_flags == ()
        hits = [name for name, phrase in _NESTED_REASONS.items() if phrase in origin.reason]
        assert hits == [case], origin.reason


@pytest.mark.parametrize("package", [None, "os_organism"], ids=["v1-Gepetto", "v2-os_organism"])
def test_the_assessment_world_is_found_through_the_observed_release_layout(tmp_path, package):
    """The Assessment world lies under the package the observed release's
    manifest states, never under the observing code's own package: an
    Observer of one layout reads a release of the other (BL-205 WO-2-E)."""
    root = _release_with_assessment(tmp_path / "release", package=package)
    stated, other = ("Gepetto", "os_organism") if package is None else (package, "Gepetto")
    found = w.classify_origin(root, root / stated / "E3" / "assessment")
    assert (found.kind, found.projection_flags) == (w.ORIGIN_RELEASE, ("--no-dev",)), found.reason
    assert found.evidence["assessment_markers"] == [f"{stated}/E3/assessment/{m}" for m in _ASSESSMENT_MARKERS]
    wrong = w.classify_origin(root, root / other / "E3" / "assessment")
    assert wrong.kind == w.ORIGIN_UNKNOWN and _NESTED_REASONS["other-world"] in wrong.reason, wrong.reason


class TestObservationFollowsOrigin:
    """The full observer on scratch layouts, uv answered offline."""

    def test_a_release_missing_a_runtime_package_violates(self, tmp_path, fake_uv):
        world = _world(tmp_path / "release", release=_release_manifest(), installed={"fastapi": "0.1.0"})
        env = w.UvWorldObserver(origin_root=world).observe("fixture", world).environment
        assert env.verdict == w.VIOLATES
        assert env.evidence["missing"] == [{"name": "anyio", "expected": "4.0.0"}]

class TestReleaseSyncContractPin:
    """The release origin rests on what materialize.ps1 does; pin it to that.

    `classify_origin` maps manifest v1 to `--no-dev` because the materializer
    that writes v1 syncs `--no-dev`. Should the materializer change its sync or
    its manifest keys without a schema bump, the projection would silently ask
    the wrong question — so this reads the script and fails first.
    """

    MATERIALIZE = REPO_ROOT / "tools" / "release" / "materialize.ps1"

    def test_the_manifest_keys_epoptis_reads_are_the_ones_materialize_writes(self):
        text = self.MATERIALIZE.read_text(encoding="utf-8")
        block = text.split("$manifest = [ordered]@{", 1)[1]
        depth, end = 1, 0
        for end, char in enumerate(block):
            depth += {"{": 1, "}": -1}.get(char, 0)
            if depth == 0:
                break
        keys = set(re.findall(r"^\s{8}(\w+)\s*=", block[:end], re.MULTILINE))
        assert keys == w._RELEASE_KEYS


# --- the Observer lane command inside a release (BL-192 AP-9) ----------------
#
# `Invoke-Observer.ps1` lives in this package. Every case runs the real script
# under PowerShell 7 from a scratch root carrying a copy of it at its own place
# (`<root>/os_organism/Epoptis/dependency_reporting/`), so its root is the scratch
# root. No case builds: the binary is a stand-in file whose hash the receipt
# names, and the one case that reaches `cargo` meets a stand-in on PATH that
# records the build environment and fails. Every machine file is a scratch file
# under `tmp_path` (the lane command has no default one), and no case writes
# outside `tmp_path`.

_LC_SCRIPT = Path(__file__).resolve().parents[1] / "Invoke-Observer.ps1"
_LC_PWSH = shutil.which("pwsh")
_LC_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LC_COMMIT = "1" * 40
_LC_OTHER = "2" * 40
_LC_LOCK = b"# stand-in Cargo.lock\n"


_LC_SKIP_WINDOWS = pytest.mark.skipif(os.name != "nt", reason="the lane command is a Windows command")
_LC_SKIP_PWSH = pytest.mark.skipif(_LC_PWSH is None, reason="PowerShell 7 (pwsh) not available")


def _lc_sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lc_root(tmp_path: Path, *, release: bool, receipt: dict | None = None, binary: bytes = b"observer\n",
             root: Path | None = None) -> Path:
    """A root (`tmp_path/root` unless named) with the lane command, a
    Cargo.lock and the tree's binary and receipt; with `release`, a
    release.json naming _LC_COMMIT beside them."""
    root = root or tmp_path / "root"
    command = root / "os_organism" / "Epoptis" / "dependency_reporting" / "Invoke-Observer.ps1"
    command.parent.mkdir(parents=True)
    shutil.copyfile(_LC_SCRIPT, command)
    crate = root / "os_organism" / "Epoptis" / "observer"
    crate.mkdir(parents=True)
    (crate / "Cargo.lock").write_bytes(_LC_LOCK)
    bin_dir = crate / "bin"
    bin_dir.mkdir()
    (bin_dir / "epoptis-observer.exe").write_bytes(binary)
    doc = {
        "schema": 1, "crate": "epoptis-observer", "version": "epoptis-observer 0.0.0", "commit": _LC_COMMIT,
        "dirty": False, "cargo_lock_sha256": _lc_sha(_LC_LOCK), "binary_sha256": _lc_sha(binary),
        "toolchain": {"rustc": "rustc 1.100.0", "cargo": "cargo 1.100.0"}, "target": "x86_64-pc-windows-msvc",
        "profile": "release", "lane_root": str(root), "built_at": "2026-11-24T00:00:00Z",
    }
    doc.update(receipt or {})
    (bin_dir / "epoptis-observer.receipt.json").write_text(json.dumps(doc), encoding="utf-8")
    if release:
        (root / "release.json").write_text(json.dumps({"schema_version": 1, "commit": _LC_COMMIT}), encoding="utf-8")
    return root


def _lc_run(root: Path, *args: str, path_prefix: Path | None = None,
            extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, **(extra_env or {})}
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env.get('PATH', '')}"
    command = root / "os_organism" / "Epoptis" / "dependency_reporting" / "Invoke-Observer.ps1"
    return subprocess.run(
        [_LC_PWSH, "-NoProfile", "-NonInteractive", "-File", str(command), *args],
        capture_output=True, text=True, env=env, timeout=120, creationflags=_LC_NO_WINDOW,
    )


def _lc_lane_config(tmp_path: Path, instances: dict | None = None) -> Path:
    """The machine file path under a scratch machine-local root, whose root
    holds the lane's Observer; with `instances`, written with them."""
    config = tmp_path / "local" / "machine-config" / "observer.local.json"
    if instances is not None:
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"instances": instances}), encoding="utf-8")
    return config


def _lc_owned(tmp_path: Path, root: Path, instance: str = "lane-1", port: int = 47123, **extra: dict) -> Path:
    """The machine file whose `instance` (at `port`) belongs to `root`, plus
    the `extra` entries."""
    entry = {"port": port, "state_dir": str(tmp_path / "observer-state"), "launcher_root": str(root),
             "scratch_dir": str(tmp_path / "scratch")}
    return _lc_lane_config(tmp_path, {instance: entry, **extra})


def _lc_files(base: Path) -> dict[str, bytes | None]:
    """Every file (its bytes) and directory (None) under `base`."""
    return {str(p.relative_to(base)): (p.read_bytes() if p.is_file() else None) for p in sorted(base.rglob("*"))}


def _lc_junction(link: Path, target: Path) -> None:
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


def _lc_lane_dir(tmp_path: Path, root: Path) -> Path:
    """`<machine-local root>\\epoptis-observer\\<lane key>` (BL-194 B0-E)."""
    key = hashlib.sha256(str(root).lower().encode("utf-8")).hexdigest()[:12]
    return tmp_path / "local" / "epoptis-observer" / key


def _lc_lane_pair(tmp_path: Path, root: Path, binary: bytes = b"lane observer\n") -> Path:
    """The lane's bin\\ with a binary and the receipt naming it; returns bin\\."""
    bin_dir = _lc_lane_dir(tmp_path, root) / "bin"
    bin_dir.mkdir(parents=True)
    tree_bin = root / "os_organism" / "Epoptis" / "observer" / "bin"
    (bin_dir / "epoptis-observer.exe").write_bytes(binary)
    doc = json.loads((tree_bin / "epoptis-observer.receipt.json").read_text(encoding="utf-8"))
    doc["binary_sha256"] = _lc_sha(binary)
    (bin_dir / "epoptis-observer.receipt.json").write_text(json.dumps(doc), encoding="utf-8")
    return bin_dir


def _lc_git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=lane", "-c", "user.email=lane@example.invalid", *args],
        check=True, capture_output=True, text=True, env=env, creationflags=_LC_NO_WINDOW).stdout.strip()


def _lc_commit(root: Path) -> str:
    """Commits everything under `root`; returns the commit."""
    _lc_git(root, "add", "-A")
    _lc_git(root, "commit", "-q", "-m", "state")
    return _lc_git(root, "rev-parse", "HEAD")


def _lc_built(root: Path, bin_dir: Path, **receipt: object) -> str:
    """Makes `root` a git checkout with one source, the reporter launcher and
    a sheet, whose commit the lane receipt names (`receipt` overrides its
    keys): a current build. Returns the commit."""
    epoptis = root / "os_organism" / "Epoptis"
    (epoptis / "observer" / "src").mkdir()
    for path in ("observer/src/main.rs", "observer/FACT_SHEET.md", "dependency_reporting/Invoke-DependencyReport.ps1"):
        (epoptis / path).write_bytes(b"as built\n")
    _lc_git(root, "init", "-q")
    commit = _lc_commit(root)
    file = bin_dir / "epoptis-observer.receipt.json"
    doc = {**json.loads(file.read_text(encoding="utf-8")), "commit": commit, **receipt}
    file.write_text(json.dumps(doc), encoding="utf-8")
    return commit


# The recording binary, for the cases that must see whether and how the binary
# ran (probe's `control --action status`, start's `run`): a stand-in executable
# compiled once with the C# compiler Windows ships (.NET Framework `csc.exe`). It
# records its argv in `control.calls` beside itself and answers what the case
# wrote to `control.answer` there (first line its exit code).

_LC_CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
_LC_SKIP_CSC = pytest.mark.skipif(not _LC_CSC.is_file(), reason="the .NET Framework C# compiler is not available")
_LC_STAND_IN_SOURCE = r"""
using System;
using System.IO;

static class StandIn {
    static int Main(string[] args) {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        File.AppendAllText(Path.Combine(dir, "control.calls"), string.Join(" ", args) + "\n");
        string file = Path.Combine(dir, "control.answer");
        string[] lines = File.Exists(file) ? File.ReadAllLines(file) : new[] { "4", "control x: not running" };
        for (int i = 1; i < lines.Length; i++) { Console.WriteLine(lines[i]); }
        return int.Parse(lines[0]);
    }
}
"""


@pytest.fixture(scope="module")
def _lc_stand_in_exe(tmp_path_factory) -> bytes:
    work = tmp_path_factory.mktemp("lane-command-stand-in")
    (work / "stand_in.cs").write_text(_LC_STAND_IN_SOURCE, encoding="utf-8")
    exe = work / "stand_in.exe"
    subprocess.run([str(_LC_CSC), "/nologo", f"/out:{exe}", str(work / "stand_in.cs")],
                   check=True, capture_output=True, creationflags=_LC_NO_WINDOW)
    return exe.read_bytes()


@_LC_SKIP_WINDOWS
@_LC_SKIP_PWSH
class TestLaneCommandReleaseMode:
    """Failure mechanism: inside a release the command must use the tree's two
    files and nothing else -- a lane path would find no binary (or a lane's),
    and a receipt from another commit would start code the release does not
    carry."""

    def test_check_verifies_the_tree_binary_against_its_receipt_and_the_release(self, tmp_path):
        root = _lc_root(tmp_path, release=True)
        config = _lc_owned(tmp_path, root, "production")
        result = _lc_run(root, "check", "-Instance", "production", "-Config", str(config))
        assert result.returncode == 0, result.stdout + result.stderr
        binary = root / "os_organism" / "Epoptis" / "observer" / "bin" / "epoptis-observer.exe"
        assert f"[*] Observer: {binary}" in result.stdout
        assert "[OK] check: instance=production binary verified" in result.stdout

    @pytest.mark.parametrize("receipt,binary,refusal", [
        pytest.param({"commit": _LC_OTHER}, b"observer\n",
                     f"names commit {_LC_OTHER}, but the release", id="receipt-names-another-commit"),
        pytest.param({}, b"tampered\n", "is not the one the receipt names", id="binary-is-not-the-receipts"),
        pytest.param({"cargo_lock_sha256": "0" * 64}, b"observer\n", "differs from", id="lock-hash-differs"),
        pytest.param({"extra": 1}, b"observer\n", "has keys", id="receipt-key-set"),
    ])
    def test_a_mismatch_is_refused_and_never_suggests_a_build(self, tmp_path, receipt, binary, refusal):
        root = _lc_root(tmp_path, release=True, receipt=receipt)
        (root / "os_organism" / "Epoptis" / "observer" / "bin" / "epoptis-observer.exe").write_bytes(binary)
        config = _lc_owned(tmp_path, root, "production")
        result = _lc_run(root, "check", "-Instance", "production", "-Config", str(config))
        assert result.returncode == 2, result.stdout + result.stderr
        assert refusal in result.stdout
        assert "materialize it again" in result.stdout and "run: build" not in result.stdout

    @pytest.mark.parametrize("args", [
        pytest.param(("build",), id="lane-form"),
        pytest.param(("build", "-ReleaseCommit", _LC_COMMIT), id="release-build-form"),
    ])
    def test_build_is_refused_in_every_form(self, tmp_path, args):
        root = _lc_root(tmp_path, release=True)
        before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        if "-ReleaseCommit" not in args:   # the lane form needs a machine file to get this far
            args = (*args, "-Config", str(_lc_lane_config(tmp_path)))
        result = _lc_run(root, *args)
        assert result.returncode == 2, result.stdout + result.stderr
        assert "a sealed release never builds" in result.stdout
        assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before

    @_LC_SKIP_CSC
    @pytest.mark.parametrize("run_through,launcher_root", [
        pytest.param("current", "current", id="run-and-bound-through-current"),
        pytest.param("current", "release", id="run-through-current-bound-to-the-release"),
        pytest.param("release", "current", id="run-from-the-release-bound-through-current"),
    ])
    def test_a_production_instance_bound_through_current_is_this_release_s_own(
            self, tmp_path, _lc_stand_in_exe, run_through, launcher_root):
        """F203-02. Failure mechanism: production's launcher_root is
        <ProdRoot>\\current, a junction; compared as spelled, the release it
        points at would refuse its own instance, and MainHost could neither
        check, start nor stop production's Observer."""
        prod = tmp_path / "prod"
        release = _lc_root(tmp_path, release=True, binary=_lc_stand_in_exe, root=prod / "releases" / "r1")
        current = prod / "current"
        _lc_junction(current, release)
        bin_dir = release / "os_organism" / "Epoptis" / "observer" / "bin"
        (bin_dir / "control.answer").write_text("0\nrun x: ended", encoding="utf-8")
        config = _lc_owned(tmp_path, current if launcher_root == "current" else release, "production")
        tree = current if run_through == "current" else release
        check = _lc_run(tree, "check", "-Instance", "production", "-Config", str(config))
        assert check.returncode == 0, check.stdout + check.stderr
        assert "[OK] check: instance=production binary verified" in check.stdout
        start = _lc_run(tree, "start", "47123", str(config))
        assert start.returncode == 0, start.stdout + start.stderr
        calls = (bin_dir / "control.calls").read_text(encoding="utf-8")
        assert calls == f"run --config {config} --instance production\n"


@_LC_SKIP_WINDOWS
@_LC_SKIP_PWSH
class TestLaneCommandLaneMode:
    """Failure mechanism: release mode leaking into a lane (tree files found
    by a lane without release.json) would run a binary the lane never built."""

    def test_a_lane_ignores_tree_files_and_looks_in_its_bin_directory(self, tmp_path):
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_dir(tmp_path, root) / "bin"
        assert not bin_dir.exists()
        result = _lc_run(root, "check", "-Instance", "lane-1", "-Config", str(_lc_owned(tmp_path, root)))
        assert result.returncode == 2, result.stdout + result.stderr
        assert f"no binary at {bin_dir / 'epoptis-observer.exe'}; run: build" in result.stdout

    def test_check_needs_only_bin_not_the_build_target(self, tmp_path):
        """Failure mechanism: a check that still looked into cargo's target
        would fail once the disposable target is removed (BL-194 B0-E)."""
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_pair(tmp_path, root)
        _lc_built(root, bin_dir)
        assert not (_lc_lane_dir(tmp_path, root) / "target").exists()
        result = _lc_run(root, "check", "-Instance", "lane-1", "-Config", str(_lc_owned(tmp_path, root)))
        assert result.returncode == 0, result.stdout + result.stderr
        assert f"[*] Observer: {bin_dir / 'epoptis-observer.exe'}" in result.stdout
        assert "[OK] check: instance=lane-1 binary verified" in result.stdout

    @pytest.mark.parametrize("form", ["named", "after-the-port"])
    def test_the_machine_file_binds_by_name_and_after_the_port(self, tmp_path, form):
        """Failure mechanism: MainHost passes the machine file as the third
        positional argument (its pane quotes every argument). Without that
        position the call is refused before any check; bound anywhere else,
        the lane would look for its Observer under another machine-local root."""
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_pair(tmp_path, root)
        _lc_built(root, bin_dir)
        config = _lc_owned(tmp_path, root)
        given = ("-Config", str(config)) if form == "named" else (str(config),)
        result = _lc_run(root, "check", "47123", *given)
        assert result.returncode == 0, result.stdout + result.stderr
        assert f"[*] Observer: {bin_dir / 'epoptis-observer.exe'}" in result.stdout
        assert "[OK] check: instance=lane-1 port=47123 binary verified" in result.stdout

    @pytest.mark.parametrize("args", [
        pytest.param(("build",), id="build"),
        pytest.param(("start", "-Instance", "lane-1"), id="start"),
        pytest.param(("stop", "-Instance", "lane-1"), id="stop"),
        pytest.param(("check", "-Instance", "lane-1"), id="check"),
        pytest.param(("rebuild-state", "-Instance", "lane-1"), id="rebuild-state"),
        pytest.param(("probe", "-Instance", "lane-1"), id="probe"),
        # MainHost's form while its paths.machine_config_dir is unset: '' third.
        pytest.param(("start", "47123", ""), id="start-empty-third"),
        pytest.param(("check", "47123", ""), id="check-empty-third"),
        pytest.param(("stop", "47123", ""), id="stop-empty-third"),
    ])
    def test_without_a_machine_file_every_verb_but_the_release_build_refuses(self, tmp_path, args):
        """F203-02. Failure mechanism: a default machine file belongs to one
        machine layout; any tree run without -Config (or with MainHost's '')
        would act on whatever instance that file holds -- another lane's, or
        production's. The lane pair exists, so only the missing machine file
        can stop the call."""
        root = _lc_root(tmp_path, release=False)
        _lc_lane_pair(tmp_path, root)
        before = _lc_files(tmp_path)
        result = _lc_run(root, *args)
        assert result.returncode == 2, result.stdout + result.stderr
        assert result.stdout.strip() == (
            r"[BLOCKED] no machine file: name -Config <machine-config>\observer.local.json "
            "(MainHost and the release tools take it from paths.machine_config_dir)")
        assert _lc_files(tmp_path) == before

    @_LC_SKIP_CSC
    @pytest.mark.parametrize("verb", ["start", "stop", "check", "rebuild-state"])
    @pytest.mark.parametrize("selected", ["by-instance", "by-port"])
    def test_an_instance_of_another_tree_is_refused_before_the_binary(self, tmp_path, _lc_stand_in_exe, verb,
                                                                     selected):
        """F203-02. Failure mechanism: lane A's command handed lane B's (or
        production's) instance would run A's binary against B's state and
        collectors -- start it, stop it or rebuild its state. The binary is
        the recording stand-in: a refusal after it ran would leave its call."""
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_pair(tmp_path, root, binary=_lc_stand_in_exe)
        other = tmp_path / "other-lane"
        other.mkdir()
        config = _lc_owned(tmp_path, root, foreign={
            "port": 47124, "state_dir": str(tmp_path / "other-state"), "launcher_root": str(other),
            "scratch_dir": str(tmp_path / "other-scratch")})
        before = _lc_files(tmp_path)
        given = ("-Instance", "foreign", "-Config", str(config)) if selected == "by-instance" else ("47124", str(config))
        result = _lc_run(root, verb, *given)
        assert result.returncode == 2, result.stdout + result.stderr
        assert result.stdout.strip() == (
            f"[BLOCKED] instance foreign belongs to {other}, not to this tree {root}; nothing was changed")
        assert not (bin_dir / "control.calls").exists(), "the binary never ran"
        assert _lc_files(tmp_path) == before

    @pytest.mark.parametrize("entry,said", [
        pytest.param(None, "is not an entry of instances in", id="no-entry"),
        pytest.param({"port": 47123}, "has no valid launcher_root in {config} (missing)", id="missing"),
        pytest.param({"port": 47123, "launcher_root": 7}, "has no valid launcher_root in {config} ('7' is not",
                     id="not-a-string"),
        pytest.param({"port": 47123, "launcher_root": "root"}, "('root' is not a fully qualified path)",
                     id="relative"),
        pytest.param({"port": 47123, "launcher_root": "{gone}"}, "its launcher_root {gone} cannot be resolved",
                     id="absent-directory"),
        pytest.param({"port": 47123, "launcher_root": "{dangling}"},
                     "its launcher_root {dangling} cannot be resolved", id="dangling-junction"),
        pytest.param({"port": 47123, "launcher_root": "{lock}"}, "belongs to {lock}, not to this tree",
                     id="a-file-of-this-tree"),
    ])
    def test_an_instance_without_a_resolvable_launcher_root_is_refused(self, tmp_path, entry, said):
        """F203-02. Failure mechanism: an instance whose launcher_root cannot
        be compared would pass as nobody's -- unknown ownership must grant
        nothing. The lane pair exists, so the refusal is the ownership check."""
        root = _lc_root(tmp_path, release=False)
        _lc_lane_pair(tmp_path, root)
        gone = tmp_path / "gone"
        dangling = tmp_path / "dangling"
        lock = root / "os_organism" / "Epoptis" / "observer" / "Cargo.lock"
        named = {"{gone}": gone, "{dangling}": dangling, "{lock}": lock}
        if entry is not None and entry.get("launcher_root") in named:
            if entry["launcher_root"] == "{dangling}":
                target = tmp_path / "moved-away"
                target.mkdir()
                _lc_junction(dangling, target)
                target.rmdir()
            entry = {**entry, "launcher_root": str(named[entry["launcher_root"]])}
        config = _lc_lane_config(tmp_path, {} if entry is None else {"lane-1": entry})
        result = _lc_run(root, "check", "-Instance", "lane-1", "-Config", str(config))
        assert result.returncode == 2, result.stdout + result.stderr
        line = result.stdout.strip()
        assert line.startswith("[BLOCKED] instance lane-1") and line.endswith("; nothing was changed"), line
        assert said.format(config=config, gone=gone, dangling=dangling, lock=lock) in line

    @_LC_SKIP_CSC
    def test_a_lane_s_own_instance_starts_by_port(self, tmp_path, _lc_stand_in_exe):
        """F203-02, the lane side of the ownership rule (MainHost's form: port
        and machine file positional): an instance whose launcher_root is this
        lane passes, and the binary runs with that instance."""
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_pair(tmp_path, root, binary=_lc_stand_in_exe)
        _lc_built(root, bin_dir)
        (bin_dir / "control.answer").write_text("0\nrun x: ended", encoding="utf-8")
        config = _lc_owned(tmp_path, root)
        result = _lc_run(root, "start", "47123", str(config))
        assert result.returncode == 0, result.stdout + result.stderr
        assert (bin_dir / "control.calls").read_text(encoding="utf-8") == f"run --config {config} --instance lane-1\n"

    @pytest.mark.parametrize("changed,receipt,reason", [
        pytest.param("observer/src/main.rs", {}, "1 committed: os_organism/Epoptis/observer/src/main.rs",
                     id="source-committed"),
        pytest.param("dependency_reporting/Invoke-DependencyReport.ps1", {},
                     "1 uncommitted: os_organism/Epoptis/dependency_reporting/Invoke-DependencyReport.ps1",
                     id="launcher-edited"),
        pytest.param("observer/src/new.rs", {}, "1 uncommitted: os_organism/Epoptis/observer/src/new.rs",
                     id="source-untracked"),
        pytest.param(None, {"dirty": True}, "it was built from uncommitted changes", id="dirty-build"),
        pytest.param(None, {"commit": _LC_OTHER}, f"its receipt commit {_LC_OTHER} is not known", id="unknown-commit"),
    ])
    def test_a_build_that_is_not_current_is_refused_with_the_build_command(self, tmp_path, changed, receipt, reason):
        """F205-27. Failure mechanism: binary, receipt and Cargo.lock of an old
        build agree with each other, so without the comparison with the lane's
        sources it starts silently and its collectors fail."""
        root = _lc_root(tmp_path, release=False)
        _lc_built(root, _lc_lane_pair(tmp_path, root), **receipt)
        if changed:
            (root / "os_organism" / "Epoptis" / changed).write_bytes(b"changed since\n")
            if "1 committed" in reason:
                _lc_commit(root)
        config = _lc_owned(tmp_path, root)
        result = _lc_run(root, "check", "-Instance", "lane-1", "-Config", str(config))
        assert result.returncode == 2, result.stdout + result.stderr
        line = result.stdout.strip()   # one line: MainHost shows the check's last one
        assert line.startswith("[BLOCKED] the lane build is not current: ") and reason in line, line
        command = root / "os_organism" / "Epoptis" / "dependency_reporting" / "Invoke-Observer.ps1"
        assert line.endswith(f'; build it: pwsh -NoProfile -File "{command}" build -Config "{config}"'), line

    def test_a_change_outside_the_build_inputs_keeps_the_build_current(self, tmp_path):
        """Failure mechanism: comparing the receipt with HEAD itself would
        refuse the Observer after every commit of the lane."""
        root = _lc_root(tmp_path, release=False)
        built = _lc_built(root, _lc_lane_pair(tmp_path, root))
        (root / "os_organism" / "Epoptis" / "observer" / "FACT_SHEET.md").write_bytes(b"changed since\n")
        assert _lc_commit(root) != built
        (root / "os_organism" / "Epoptis" / "dependency_reporting" / "report.py").write_bytes(b"# new\n")
        result = _lc_run(root, "check", "-Instance", "lane-1", "-Config", str(_lc_owned(tmp_path, root)))
        assert result.returncode == 0, result.stdout + result.stderr

    @_LC_SKIP_CSC
    def test_a_stale_build_never_starts_but_still_stops(self, tmp_path, _lc_stand_in_exe):
        """Failure mechanism: a stop that asked for a current build would leave
        the stale Observer running, and the build cannot replace its binary."""
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_pair(tmp_path, root, binary=_lc_stand_in_exe)
        _lc_built(root, bin_dir)
        (bin_dir / "control.answer").write_text("0\nstop x: stopped", encoding="utf-8")
        (root / "os_organism" / "Epoptis" / "observer" / "src" / "main.rs").write_bytes(b"changed since\n")
        config = _lc_owned(tmp_path, root)
        start = _lc_run(root, "start", "47123", str(config))
        assert start.returncode == 2, start.stdout + start.stderr
        assert "[BLOCKED] the lane build is not current" in start.stdout
        assert not (bin_dir / "control.calls").exists(), "the binary never ran"
        stop = _lc_run(root, "stop", "47123", str(config))
        assert stop.returncode == 0, stop.stdout + stop.stderr
        assert (bin_dir / "control.calls").read_text(encoding="utf-8") == f"stop --config {config} --instance lane-1\n"

    def test_a_failed_build_keeps_the_previous_pair(self, tmp_path):
        """Failure mechanism: a build that wrote into bin\\ before it had a
        verified binary would leave a broken or mismatched pair behind."""
        root = _lc_root(tmp_path, release=False)
        bin_dir = _lc_lane_pair(tmp_path, root)
        before = {p.name: p.read_bytes() for p in bin_dir.iterdir()}
        tools = tmp_path / "tools"
        tools.mkdir()
        (tools / "rustc.cmd").write_text("@echo rustc 0.0.0-stand-in\r\n", encoding="ascii")
        (tools / "cargo.cmd").write_text(
            "@echo off\r\n"
            'if "%1"=="-V" (echo cargo 0.0.0-stand-in& exit /b 0)\r\n'
            "exit /b 101\r\n",
            encoding="ascii",
        )
        result = _lc_run(root, "build", "-Config", str(_lc_lane_config(tmp_path)), path_prefix=tools)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "[FAIL] cargo build exited 101" in result.stdout
        assert f"[*] Target: {_lc_lane_dir(tmp_path, root) / 'target'}" in result.stdout
        assert {p.name: p.read_bytes() for p in bin_dir.iterdir()} == before
        assert sorted(p.name for p in _lc_lane_dir(tmp_path, root).iterdir()) == ["bin"]


@_LC_SKIP_WINDOWS
@_LC_SKIP_PWSH
class TestLaneCommandReleaseBuildForm:
    """Failure mechanism: the release build form on a git checkout would place
    files in a worktree; a short or foreign commit would be written into the
    receipt; a build without /Brepro would not be reproducible."""

    def test_a_git_checkout_is_refused(self, tmp_path):
        root = _lc_root(tmp_path, release=False)
        (root / ".git").mkdir()
        result = _lc_run(root, "build", "-ReleaseCommit", _LC_COMMIT)
        assert result.returncode == 2, result.stdout + result.stderr
        assert "is a git checkout" in result.stdout

    @pytest.mark.parametrize("args,refusal", [
        pytest.param(("build", "-ReleaseCommit", "abc"), "is not a full lowercase commit id", id="short-commit"),
        pytest.param(("check", "-Instance", "x", "-ReleaseCommit", _LC_COMMIT), "belongs to build only",
                     id="other-verb"),
    ])
    def test_a_wrong_release_commit_argument_is_refused(self, tmp_path, args, refusal):
        root = _lc_root(tmp_path, release=False)
        result = _lc_run(root, *args)
        assert result.returncode == 2, result.stdout + result.stderr
        assert refusal in result.stdout

    def test_the_build_runs_with_brepro_and_without_rustflags(self, tmp_path):
        """The environment cargo sees (R1): the linker flag through the
        target-specific variable, and RUSTFLAGS / RUSTC_WRAPPER absent -- not
        defined-and-empty, which cargo would prefer to the target flags. The
        caller's own values are set to prove they are removed. The stand-in
        cargo fails, so nothing is placed and the tree keeps its files.
        F203-02: materialize step 6c runs it with no -Config; it reaches cargo
        with the tree's own target, derived from no machine file."""
        root = _lc_root(tmp_path, release=False)
        (root / "os_organism" / "Epoptis" / "observer" / "bin").rename(tmp_path / "moved-bin")
        tools = tmp_path / "tools"
        tools.mkdir()
        seen = tmp_path / "cargo-env.txt"
        (tools / "rustc.cmd").write_text("@echo rustc 0.0.0-stand-in\r\n", encoding="ascii")
        (tools / "cargo.cmd").write_text(
            "@echo off\r\n"
            'if "%1"=="-V" (echo cargo 0.0.0-stand-in& exit /b 0)\r\n'
            f'>"{seen}" set\r\n'
            f'>>"{seen}" echo ARGS=%*\r\n'
            "exit /b 101\r\n",
            encoding="ascii",
        )
        result = _lc_run(root, "build", "-ReleaseCommit", _LC_COMMIT, path_prefix=tools,
                         extra_env={"RUSTFLAGS": "-Cfrom-the-caller", "RUSTC_WRAPPER": "sccache"})
        assert result.returncode == 1, result.stdout + result.stderr
        assert "[FAIL] cargo build exited 101" in result.stdout
        key = hashlib.sha256(str(root).lower().encode("utf-8")).hexdigest()[:12]
        assert f"[*] Target: {Path(root.anchor) / 'Temp' / 'epoptis-observer' / key}" in result.stdout
        env = dict(line.split("=", 1) for line in seen.read_text(encoding="ascii").splitlines() if "=" in line)
        names = {name.upper() for name in env}
        assert env["CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS"] == "-Clink-arg=/Brepro"
        assert "RUSTFLAGS" not in names and "RUSTC_WRAPPER" not in names
        assert env["CARGO_NET_OFFLINE"] == "true" and env["RUSTUP_AUTO_INSTALL"] == "0"
        assert env["ARGS"] == "build --release --offline --frozen --target x86_64-pc-windows-msvc"
        assert not (root / "os_organism" / "Epoptis" / "observer" / "bin").exists()


# --- the lane command's language adapters (BL-207 AP-3a) ------------------------


def _lc_adapter_root(tmp_path: Path) -> Path:
    """A lane checkout with the real Python adapter package, but no `.venv`."""
    root = _lc_root(tmp_path, release=False)
    shutil.copytree(_LC_SCRIPT.parents[1] / "language_adapters" / "python",
                    root / "os_organism" / "Epoptis" / "language_adapters" / "python",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return root


@_LC_SKIP_WINDOWS
@_LC_SKIP_PWSH
class TestLaneCommandAdapters:
    """What a staged adapter does is tested in the Observer crate, which
    stages it with this command. Here: a staging that fails."""

    @pytest.mark.parametrize("old,new,said", [
        pytest.param('VERSION = "{version}"\n', 'VERSION = "{version}0"\n', "which is not its adapter.json",
                     id="another-version"),
        pytest.param("import ast\n", "import ast, nowhere\n", "does not start", id="does-not-start"),
    ])
    def test_a_package_that_is_not_what_it_says_leaves_the_staged_one(self, tmp_path, old, new, said):
        """Failure mechanism: a package put in place before it was started
        would replace a working adapter by one the Observer must refuse."""
        root = _lc_adapter_root(tmp_path)
        (root / ".venv" / "Scripts").mkdir(parents=True)
        for name in ("pyvenv.cfg", "Scripts/python.exe", "Scripts/ty.exe"):
            shutil.copyfile(Path(sys.prefix) / name, root / ".venv" / name)
        _lc_git(root, "init", "-q")
        _lc_commit(root)
        config = _lc_lane_config(tmp_path, {})
        first = _lc_run(root, "stage-adapters", "-Config", str(config))
        assert first.returncode == 0, first.stdout + first.stderr
        lane = _lc_lane_dir(tmp_path, root)
        before = _lc_files(lane)
        assert str(Path("adapters/python/adapter.receipt.json")) in before
        entry = root / "os_organism" / "Epoptis" / "language_adapters" / "python" / "adapter.py"
        version = json.loads(entry.with_name("adapter.json").read_text(encoding="utf-8"))["version"]
        old, new = old.format(version=version), new.format(version=version)
        text = entry.read_text(encoding="utf-8")
        assert old in text
        entry.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")

        result = _lc_run(root, "stage-adapters", "-Config", str(config))

        assert result.returncode == 1, result.stdout + result.stderr
        assert said in result.stdout
        assert _lc_files(lane) == before

    @_LC_SKIP_CSC
    def test_a_release_without_its_adapters_gets_no_observer(self, tmp_path, _lc_stand_in_exe):
        """Failure mechanism: an Observer placed before the adapters failed
        would leave a tree that looks built, to be sealed without them."""
        root = _lc_adapter_root(tmp_path)
        observer = root / "os_organism" / "Epoptis" / "observer"
        (observer / "bin").rename(tmp_path / "moved-bin")
        tools = tmp_path / "tools"
        tools.mkdir()
        (tools / "rustc.cmd").write_text("@echo rustc 0.0.0-stand-in\r\n", encoding="ascii")
        built = tmp_path / "built"
        built.mkdir()
        (built / "epoptis-observer.exe").write_bytes(_lc_stand_in_exe)
        (built / "control.answer").write_text("0\nepoptis-observer 0.0.0", encoding="utf-8")
        out = r"%CARGO_TARGET_DIR%\x86_64-pc-windows-msvc\release"
        (tools / "cargo.cmd").write_text(
            f'@if "%1"=="-V" (echo cargo 0.0.0-stand-in& exit /b 0)\r\n@mkdir "{out}"\r\n'
            f'@copy /y "{built}\\*" "{out}" >nul\r\n',
            encoding="ascii",
        )

        result = _lc_run(root, "build", "-ReleaseCommit", _LC_COMMIT, path_prefix=tools)

        assert result.returncode == 1, result.stdout + result.stderr
        assert "the language adapters need the root environment" in result.stdout
        assert not (observer / "bin").exists() and not (observer / "adapters").exists()


# --- the lane command's `probe` (BL-192 AP-9) ---------------------------------
#
# The probe asks the binary's `control --action status` and then looks for the
# Observer's stop event. The binary is the recording stand-in above. The stop
# event is created by the case itself, under a name computed here independently
# of the script -- the Observer's rule (`stop.rs`, `state/lock.rs`): FNV-1a 64 of
# the canonical, lowercased state directory.


def _lc_event_name(state_dir: Path) -> str:
    return _lc_event_name_of("\\\\?\\" + os.path.realpath(state_dir))


def _lc_event_name_of(canonical: str) -> str:
    value = 0xCBF29CE484222325
    for byte in canonical.lower().encode("utf-8"):
        value = ((value ^ byte) * 0x00000100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"Local\\epoptis-observer-stop-{value:016x}"


# The stop-event name rule's shared vector, pinned by the Observer too
# (`Epoptis/observer/src/stop.rs`, the test of `canonical_event_name`).
_LC_EVENT_VECTOR = ("\\\\?\\D:\\Gepetto_State\\epoptis\\observer", "Local\\epoptis-observer-stop-92ef138555cfb39e")


def _lc_probe_root(tmp_path: Path, exe: bytes, control: str | None) -> tuple[Path, Path, Path]:
    """A release root whose tree binary is the stand-in, a machine file
    naming instance `wo` with its state directory, and what `control`
    answers (first line its exit code). Returns (root, config, state_dir)."""
    root = _lc_root(tmp_path, release=True, binary=exe)
    state = tmp_path / "observer-state"
    config = tmp_path / "observer.json"
    config.write_text(json.dumps({"instances": {"wo": {
        "port": 47123, "state_dir": str(state), "launcher_root": str(root), "scratch_dir": str(tmp_path / "s")}}}),
        encoding="utf-8")
    if control is not None:
        (root / "os_organism" / "Epoptis" / "observer" / "bin" / "control.answer").write_text(control, encoding="utf-8")
    return root, config, state


@_LC_SKIP_WINDOWS
@_LC_SKIP_PWSH
@_LC_SKIP_CSC
class TestLaneCommandProbe:
    """Failure mechanism: an absence proof that trusts the listener misses an
    Observer running without it; one that trusts the control pipe alone says
    "not running" while the Observer still starts or shuts down (its stop
    event exists, its pipe does not); and a probe that signalled or wrote
    would be a stop, which the release tools must never do (PL R1)."""

    @pytest.mark.parametrize("control,with_state,with_event,code,said", [
        pytest.param('0\n{"outcome":"OK","start_id":"s-1"}', True, False, 0,
                     'running: its control pipe answered ({"outcome":"OK","start_id":"s-1"})', id="pipe-answers"),
        pytest.param("4\ncontrol wo: not running", False, False, 4,
                     "not running: no control pipe, and no state directory", id="no-state-directory"),
        pytest.param("4\ncontrol wo: not running", True, False, 4,
                     "not running: no control pipe and no stop event", id="no-pipe-no-event"),
        pytest.param("4\ncontrol wo: not running", True, True, 0,
                     "running: no control pipe, but its stop event", id="event-without-pipe"),
        pytest.param("1\ncontrol wo: access denied", True, False, 5,
                     "cannot tell: control exited 1 (control wo: access denied)", id="control-fails"),
    ])
    def test_the_answer_follows_pipe_and_stop_event(self, tmp_path, _lc_stand_in_exe, control, with_state,
                                                    with_event, code, said):
        import ctypes
        root, config, state = _lc_probe_root(tmp_path, _lc_stand_in_exe, control)
        if with_state:
            state.mkdir()
            (state / "current.json").write_text("{}", encoding="utf-8")
        before = sorted((p.name, p.read_bytes()) for p in state.iterdir()) if with_state else None
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateEventW.restype = ctypes.c_void_p
        handle = kernel.CreateEventW(None, True, False, _lc_event_name(state)) if with_event else None
        try:
            result = _lc_run(root, "probe", "-Instance", "wo", "-Config", str(config))
        finally:
            if handle:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        assert result.returncode == code, result.stdout + result.stderr
        assert f"[probe] instance=wo {said}" in result.stdout
        calls = (root / "os_organism" / "Epoptis" / "observer" / "bin" / "control.calls").read_text(encoding="utf-8")
        assert calls == f"control --config {config} --instance wo --action status\n", "one read, nothing else"
        if with_state:
            assert sorted((p.name, p.read_bytes()) for p in state.iterdir()) == before, "the probe writes nothing"
        if with_event:
            assert _lc_event_name(state) in result.stdout, "the Observer's own name for its stop event"

    def test_an_instance_without_a_state_dir_cannot_tell(self, tmp_path, _lc_stand_in_exe):
        root, config, _state = _lc_probe_root(tmp_path, _lc_stand_in_exe, "4\ncontrol: not running")
        config.write_text(json.dumps({"instances": {}}), encoding="utf-8")
        result = _lc_run(root, "probe", "-Instance", "wo", "-Config", str(config))
        assert result.returncode == 5, result.stdout + result.stderr
        assert "cannot tell: no state_dir for instances.wo" in result.stdout

    @pytest.mark.parametrize("selected", ["by-instance", "by-port"])
    def test_another_tree_s_instance_is_still_probed_and_nothing_is_written(self, tmp_path, _lc_stand_in_exe,
                                                                          selected):
        """F203-02: probe alone is exempt from instance ownership -- the
        release fence asks the running tool's own lane command about the
        outgoing release's Observer. Failure mechanism: an ownership refusal
        here would block every cut-over; a probe that wrote would be more than
        a question. Everything under tmp_path but the stand-in's own call
        record stays as it was."""
        root, config, state = _lc_probe_root(tmp_path, _lc_stand_in_exe, "4\ncontrol wo: not running")
        other = tmp_path / "outgoing-release"
        other.mkdir()
        doc = json.loads(config.read_text(encoding="utf-8"))
        doc["instances"]["wo"]["launcher_root"] = str(other)
        config.write_text(json.dumps(doc), encoding="utf-8")
        state.mkdir()
        (state / "current.json").write_text("{}", encoding="utf-8")
        before = _lc_files(tmp_path)
        given = ("-Instance", "wo") if selected == "by-instance" else ("47123",)
        result = _lc_run(root, "probe", *given, "-Config", str(config))
        assert result.returncode == 4, result.stdout + result.stderr
        assert "not running: no control pipe and no stop event" in result.stdout
        calls = root / "os_organism" / "Epoptis" / "observer" / "bin" / "control.calls"
        assert calls.read_text(encoding="utf-8") == f"control --config {config} --instance wo --action status\n"
        after = _lc_files(tmp_path)
        del after[str(calls.relative_to(tmp_path))]
        assert after == before

    def test_a_port_without_an_instance_entry_is_refused(self, tmp_path, _lc_stand_in_exe):
        root, config, _state = _lc_probe_root(tmp_path, _lc_stand_in_exe, None)
        result = _lc_run(root, "probe", "47999", "-Config", str(config))
        assert result.returncode == 2, result.stdout + result.stderr
        assert "port 47999: no instance in" in result.stdout

    def test_the_event_name_rule_meets_the_observer_s_shared_vector(self):
        canonical, name = _LC_EVENT_VECTOR
        assert _lc_event_name_of(canonical) == name


# --- rule tables ------------------------------------------------------------


def _rule_an_unreadable_version_gives_cannot_tell_not_no():
    """`None` and `False` are different answers and must stay different."""
    assert w.pin_satisfied("not-a-version", "3.14.7") is None
    assert w.pin_satisfied("3.14.7", "") is None


def _rule_extraneous_is_reported_not_swallowed():
    """A package nothing asked for is the residue of a half-done sync."""
    result = w.compare_populations({}, {"ghost": "9.9.9"})
    assert result.extraneous == [{"name": "ghost", "installed": "9.9.9"}]
    assert result.diverges


def _rule_a_conforming_environment_names_the_groups_it_was_projected_against(tmp_path):
    projection = w.Projection(
        packages={"fastapi": "0.1.0"},
        groups=["assessment", "dev"],
        schema="preview",
        command=["uv", "tree"],
    )
    site = tmp_path / ".venv" / "Lib" / "site-packages" / "fastapi-0.1.0.dist-info"
    site.mkdir(parents=True)
    (site / "METADATA").write_text("Name: fastapi\nVersion: 0.1.0\n\n", encoding="utf-8")

    check = w.check_environment(tmp_path, tmp_path / ".venv", projection)
    assert check.verdict == w.CONFORMS
    assert "assessment, dev" in check.detail
    assert check.evidence["projection_groups"] == ["assessment", "dev"]


def _rule_a_pin_the_environment_does_not_satisfy_violates(tmp_path, monkeypatch):
    (tmp_path / ".python-version").write_text("3.11.9\n", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("version = 3.14.7\n", encoding="utf-8")
    monkeypatch.setattr(w, "executed_interpreter_version", lambda _p: ("3.14.7", "ok"))

    check = w.check_interpreter_conformity(tmp_path, venv, venv / "python.exe")
    assert check.verdict == w.VIOLATES
    assert check.evidence["corroboration"] == w.CORROBORATION_AGREES


def _rule_pyvenv_contradiction_is_reported_rather_than_resolved(tmp_path, monkeypatch):
    """Two witnesses disagree; neither is quietly preferred over the other."""
    (tmp_path / ".python-version").write_text("3.14.7\n", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = x\nversion_info = 3.14.6\n", encoding="utf-8")
    monkeypatch.setattr(w, "executed_interpreter_version", lambda _p: ("3.14.7", "ok"))

    check = w.check_interpreter_conformity(tmp_path, venv, venv / "python.exe")
    assert check.verdict == w.CONFORMS
    assert check.evidence["corroboration"] == w.CORROBORATION_CONTRADICTED
    assert "3.14.6" in check.evidence["contradiction"]
    assert "3.14.7" in check.evidence["contradiction"]
    assert "Corroboration contradicted" in check.detail


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_an_unreadable_version_gives_cannot_tell_not_no,
    _rule_extraneous_is_reported_not_swallowed,
    _rule_a_conforming_environment_names_the_groups_it_was_projected_against,
    _rule_a_pin_the_environment_does_not_satisfy_violates,
    _rule_pyvenv_contradiction_is_reported_rather_than_resolved,
], ids=[
    'an_unreadable_version_gives_cannot_tell_not_no',
    'extraneous_is_reported_not_swallowed',
    'a_conforming_environment_names_the_groups_it_was_projected_against',
    'a_pin_the_environment_does_not_satisfy_violates',
    'pyvenv_contradiction_is_reported_rather_than_resolved',
])
def test_population_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_linked_worktree_git_file_is_a_dev_checkout_too(tmp_path):
    world = _world(tmp_path / "lane", git="file")
    assert w.classify_origin(world, world).kind == w.ORIGIN_DEV_CHECKOUT


def _rule_a_release_evidences_only_its_root_world(tmp_path):
    """materialize syncs the root world; a nested world's venv has no contract."""
    root = _world(tmp_path / "release", release=_release_manifest())
    nested = _world(root / "Gepetto" / "EC" / "device_agents")
    origin = w.classify_origin(root, nested)
    assert origin.kind == w.ORIGIN_UNKNOWN
    assert "only the root environment" in origin.reason


def _rule_installed_packages_never_select_the_projection(tmp_path):
    """Two environments, one with the dev group installed, one without: same origin."""
    with_dev = _world(tmp_path / "a", release=_release_manifest(), installed={**RUNTIME, **DEV_ONLY})
    without = _world(tmp_path / "b", release=_release_manifest(), installed=RUNTIME)
    left, right = w.classify_origin(with_dev, with_dev), w.classify_origin(without, without)
    assert (left.kind, left.projection_flags, left.reason) == (right.kind, right.projection_flags, right.reason)
    assert left.kind == w.ORIGIN_RELEASE


def _rule_no_marker_at_all_is_unknown(tmp_path):
    world = _world(tmp_path / "bare")
    assert w._vcs_marker(world) is None, "precondition: the scratch root sits under no checkout"
    origin = w.classify_origin(world, world)
    assert origin.kind == w.ORIGIN_UNKNOWN
    assert "nothing evidences" in origin.reason


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_linked_worktree_git_file_is_a_dev_checkout_too,
    _rule_a_release_evidences_only_its_root_world,
    _rule_installed_packages_never_select_the_projection,
    _rule_no_marker_at_all_is_unknown,
], ids=[
    'a_linked_worktree_git_file_is_a_dev_checkout_too',
    'a_release_evidences_only_its_root_world',
    'installed_packages_never_select_the_projection',
    'no_marker_at_all_is_unknown',
])
def test_origin_rules(rule, run_rule):
    run_rule(rule)


def _rule_a_dev_lane_missing_its_dev_group_violates(tmp_path, fake_uv):
    world = _world(tmp_path / "lane", git="dir", installed=RUNTIME)
    state = w.UvWorldObserver(origin_root=world).observe("fixture", world)
    env = state.environment
    assert env.verdict == w.VIOLATES
    assert env.evidence["missing"] == [{"name": "pytest", "expected": "9.0.0"}]
    assert state.projection_groups == ["dev"]
    assert "--no-dev" not in state.projection_command
    assert state.environment_origin["kind"] == w.ORIGIN_DEV_CHECKOUT


def _rule_the_same_population_conforms_as_a_materialized_release(tmp_path, fake_uv):
    """Missing `dev` packages are the release contract, not drift."""
    world = _world(tmp_path / "release", release=_release_manifest(), installed=RUNTIME)
    state = w.UvWorldObserver(origin_root=world).observe("fixture", world)
    env = state.environment
    assert env.verdict == w.CONFORMS, env.detail
    assert env.evidence["missing"] == [] and env.evidence["extraneous"] == []
    assert "--no-dev" in state.projection_command
    assert state.projection_groups == []
    assert env.evidence["environment_origin"]["kind"] == w.ORIGIN_RELEASE
    assert "origin materialized-release" in env.detail


def _rule_a_release_carrying_dev_packages_reports_them_extraneous(tmp_path, fake_uv):
    world = _world(tmp_path / "release", release=_release_manifest(), installed={**RUNTIME, **DEV_ONLY})
    env = w.UvWorldObserver(origin_root=world).observe("fixture", world).environment
    assert env.verdict == w.VIOLATES
    assert env.evidence["extraneous"] == [{"name": "pytest", "installed": "9.0.0"}]


def _rule_contradictory_evidence_leaves_only_the_environment_unknown(tmp_path, fake_uv):
    """No projection is taken; lock currency and interpreter still are."""
    world = _world(tmp_path / "w", git="dir", release=_release_manifest())
    state = w.UvWorldObserver(origin_root=world).observe("fixture", world)
    assert state.environment.verdict == w.UNKNOWN
    assert state.environment.observation_status == "source-unavailable"
    assert "contradictory" in state.environment.detail
    assert state.projection_command == [] and state.projection_groups == []
    assert [c[1] for c in fake_uv] == ["export"], "no projection may be taken without an evidenced origin"
    assert state.lock_currency.verdict == w.CONFORMS
    assert state.interpreter_conformity.verdict == w.CONFORMS


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_a_dev_lane_missing_its_dev_group_violates,
    _rule_the_same_population_conforms_as_a_materialized_release,
    _rule_a_release_carrying_dev_packages_reports_them_extraneous,
    _rule_contradictory_evidence_leaves_only_the_environment_unknown,
], ids=[
    'a_dev_lane_missing_its_dev_group_violates',
    'the_same_population_conforms_as_a_materialized_release',
    'a_release_carrying_dev_packages_reports_them_extraneous',
    'contradictory_evidence_leaves_only_the_environment_unknown',
])
def test_origin_follow_rules(rule, run_rule):
    run_rule(rule)


def _rule_the_assessment_world_of_a_release_is_release_origin_without_dev(tmp_path):
    root = _release_with_assessment(tmp_path / "release")
    origin = w.classify_origin(root, root / _ASSESSMENT)
    assert origin.kind == w.ORIGIN_RELEASE
    assert origin.projection_flags == ("--no-dev",)
    assert origin.excluded_groups == ("dev",)
    assert "Assessment environment" in origin.reason
    manifest = json.loads((root / "release.json").read_text(encoding="utf-8"))
    assert origin.evidence["tree_digest"] == origin.evidence["observed_tree_digest"] == manifest["tree_digest"]
    assert origin.evidence["inventory_entries"] == 1 + len(_ASSESSMENT_MARKERS)
    assert origin.evidence["assessment_markers"] == [f"{_ASSESSMENT}/{m}" for m in _ASSESSMENT_MARKERS]


def _rule_the_root_world_of_the_same_release_is_unchanged(tmp_path):
    root = _release_with_assessment(tmp_path / "release")
    plain = _world(tmp_path / "plain", release=_release_manifest())
    nested, flat = w.classify_origin(root, root), w.classify_origin(plain, plain)
    assert (nested.kind, nested.projection_flags, nested.reason) == (flat.kind, flat.projection_flags, flat.reason)
    assert set(nested.evidence) == set(flat.evidence)


@pytest.mark.tier_b
@pytest.mark.parametrize("rule", [
    _rule_the_assessment_world_of_a_release_is_release_origin_without_dev,
    _rule_the_root_world_of_the_same_release_is_unchanged,
], ids=[
    'the_assessment_world_of_a_release_is_release_origin_without_dev',
    'the_root_world_of_the_same_release_is_unchanged',
])
def test_nested_world_rules(rule, run_rule):
    run_rule(rule)


# --- BL-205 WO-3-C2: the Reporter's locations follow the observed tree's layout ---------

#: Every row whose locations lie below the code package: caddy, both nested uv
#: worlds and the Observer's Cargo world.
_PACKAGE_ROWS = ("caddy", "uv-world-device-agents", "uv-world-assessment", "cargo-world-observer")


def _layout_tree(base: Path, layout: str) -> Path:
    """``checkout``: no manifest; ``v1``: a v1 release (layout ``Gepetto``);
    ``v2``: a v2 release of layout ``os_organism`` its listing confirms;
    ``v2-unconfirmed``: the same manifest without the listing entry."""
    if layout == "checkout":
        base.mkdir(parents=True)
        return base
    package = None if layout == "v1" else "os_organism"
    root = _release_with_assessment(base, package=package)
    if layout == "v2-unconfirmed":
        (root / "release.files.sha256").write_text("", encoding="utf-8")
    return root


class TestReporterLayout:
    """Package-relative locations resolve below the observed tree's package."""

    @pytest.mark.parametrize(("layout", "package"), [
        ("checkout", "os_organism"), ("v1", "Gepetto"), ("v2", "os_organism"), ("v2-unconfirmed", None),
    ])
    def test_the_observed_package_is_the_validated_layout(self, tmp_path, layout, package):
        assert w.observed_package(_layout_tree(tmp_path / "t", layout)) == package

    def test_an_unreadable_manifest_states_no_layout(self, tmp_path):
        (tmp_path / "release.json").write_text("{not json", encoding="utf-8")
        assert w.observed_package(tmp_path) is None

    @pytest.mark.parametrize(("layout", "package"), [("v1", "Gepetto"), ("v2", "os_organism"), ("checkout", "os_organism")])
    def test_every_package_row_resolves_below_the_observed_package(self, tmp_path, layout, package):
        root = _layout_tree(tmp_path / "t", layout)
        roots = _probes.default_roots(root, package=w.observed_package(root))
        rows = {row["id"]: row for row in _load_manifest(_report.MODULE_DIR / _report.MANIFEST_FILENAME).rows}
        expected = {
            "caddy": ("EC/caddy/runtime", "EC/caddy/runtime/caddy.exe"),
            "uv-world-device-agents": ("EC/device_agents", "EC/device_agents/.venv/Scripts/python.exe"),
            "uv-world-assessment": ("E3/assessment", "E3/assessment/.venv/Scripts/python.exe"),
            "cargo-world-observer": ("Epoptis/observer", None),
        }
        for row_id in _PACKAGE_ROWS:
            location, binary = expected[row_id]
            row = rows[row_id]
            assert Path(_probes.resolve_tokens(row["install_location"], roots)) == root / package / location
            if binary is not None:
                assert Path(_probes.resolve_tokens(row["version_check"]["bin"], roots)) == root / package / binary

    def test_a_tree_with_no_validated_layout_leaves_package_rows_unexpanded(self, tmp_path):
        root = _layout_tree(tmp_path / "t", "v2-unconfirmed")
        roots = _probes.default_roots(root, package=w.observed_package(root))
        assert _probes.PACKAGE_ROOT_TOKEN not in roots
        resolved = _probes.resolve_tokens(f"{_probes.PACKAGE_ROOT_TOKEN}/E3/assessment", roots)
        assert resolved.startswith(_probes.PACKAGE_ROOT_TOKEN)

    def test_the_nested_worlds_are_found_under_a_v1_release(self, tmp_path):
        """The Assessment world of a v1 release is observed at Gepetto/E3/assessment."""
        root = _layout_tree(tmp_path / "t", "v1")
        roots = _probes.default_roots(root, package=w.observed_package(root))
        world = Path(_probes.resolve_tokens(f"{_probes.PACKAGE_ROOT_TOKEN}/E3/assessment", roots))
        assert world == root / "Gepetto" / "E3" / "assessment"
        assert (world / "uv.lock").is_file()
        assert w.classify_origin(root, world).kind == w.ORIGIN_RELEASE

    @pytest.mark.parametrize(("package", "under"), [("Gepetto", "Gepetto"), ("os_organism", "os_organism"), (None, "os_organism")])
    def test_declared_sources_below_the_package_are_read_from_the_observed_package(self, tmp_path, package, under):
        package_root = None if package is None else tmp_path / package
        cited = _constraints.cited_path("os_organism/E3/assessment/pyproject.toml", tmp_path, package_root)
        assert cited == tmp_path / under / "E3" / "assessment" / "pyproject.toml"
        assert _constraints.cited_path("tools/rust/seed/Cargo.toml", tmp_path, package_root) == (
            tmp_path / "tools" / "rust" / "seed" / "Cargo.toml")

    def test_a_declared_constraint_resolves_in_a_v1_release(self, tmp_path):
        source = tmp_path / "Gepetto" / "E3" / "assessment" / ".python-version"
        source.parent.mkdir(parents=True)
        source.write_text("3.14\n", encoding="utf-8")
        entry = {"source": "os_organism/E3/assessment/.python-version", "field": "pin", "anchor": {"whole_file": True}}
        found = _constraints.verify_anchor(entry, tmp_path, tmp_path / "Gepetto")
        assert found.status != _constraints.ANCHOR_FAILED, found
        missing = _constraints.verify_anchor(entry, tmp_path, tmp_path / "os_organism")
        assert missing.status == _constraints.ANCHOR_FAILED

    @pytest.mark.parametrize("package", ["Gepetto", "os_organism"])
    def test_the_reporter_directory_of_the_observed_package_is_not_a_consumer(self, tmp_path, package):
        own = tmp_path / package / "Epoptis" / "dependency_reporting" / "self.py"
        other = tmp_path / package / "EC" / "user.py"
        for path in (own, other):
            path.parent.mkdir(parents=True)
            path.write_text("import zzprobe\n", encoding="utf-8")
        facts = _consumers.scan(({"id": "zz", "aliases": ["zzprobe"]},), tmp_path, package)
        assert facts["zz"].consumer_edges == [f"{package}/EC/user.py"]

    @staticmethod
    def _unvalidated_scan(root: Path, files: tuple[str, ...]):
        """Scan a tree whose release.json is unreadable, as the report does."""
        (root / "release.json").write_text("{not json", encoding="utf-8")
        for rel in files:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("zzprobe\n", encoding="utf-8")
        package = w.observed_package(root)
        assert package is None
        return _consumers.scan(({"id": "zz", "aliases": ["zzprobe"]},), root, package)["zz"]

    def test_an_unvalidated_layout_binds_nothing_to_a_guessed_package(self, tmp_path):
        """No layout validates: neither this code's package nor the tree's is assumed.

        The tree's own Reporter (below ``Gepetto``) is still not a consumer; the
        package-bound flags stay unknown, also for files below this code's own
        package name, which a guess would have read as the boot path.
        """
        facts = self._unvalidated_scan(tmp_path, (
            "Gepetto/Epoptis/dependency_reporting/self.py",
            "Gepetto/setup.ps1",
            "Gepetto/EC/device_agents/deploy/ops.py",
            "Gepetto/EC/file_service/adapters/mcp_adapter.py",
            "os_organism/setup.ps1",
        ))
        assert facts.consumer_edges == [
            "Gepetto/EC/device_agents/deploy/ops.py",
            "Gepetto/EC/file_service/adapters/mcp_adapter.py",
            "Gepetto/setup.ps1",
            "os_organism/setup.ps1",
        ]
        assert (facts.on_boot_path, facts.on_deploy_path, facts.on_pm_access_path) == (
            _consumers.UNKNOWN, _consumers.UNKNOWN, _consumers.UNKNOWN)

    def test_an_unvalidated_layout_keeps_the_root_level_boot_entry(self, tmp_path):
        facts = self._unvalidated_scan(tmp_path, ("bin/os.cmd",))
        assert facts.consumer_edges == ["bin/os.cmd"]
        assert (facts.on_boot_path, facts.on_deploy_path, facts.on_pm_access_path) == (
            _consumers.OBSERVED, _consumers.UNKNOWN, _consumers.UNKNOWN)

    @pytest.mark.parametrize(("layout", "package", "source"), [
        ("v1", "Gepetto", "release.json layout"),
        ("checkout", "os_organism", "no release manifest: a checkout of this code"),
        ("v2-unconfirmed", None, "no validated layout: release.json is not accepted"),
    ])
    def test_the_run_records_the_package_root_it_resolved(self, tmp_path, layout, package, source):
        root = _layout_tree(tmp_path / "t", layout)
        entry = _report.observed_roots(root, True, None, None)[_probes.PACKAGE_ROOT_TOKEN]
        assert entry["path"] == (None if package is None else str(root / package))
        assert entry["source"] == source
