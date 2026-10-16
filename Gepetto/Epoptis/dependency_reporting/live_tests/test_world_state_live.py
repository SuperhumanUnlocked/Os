"""The drift fixture — a full observation run against a world that is wrong.

The live smoke next door proves the reporter does not damage a *conforming*
machine, which is the easy case: nothing there is trying to reconcile anything.
The interesting case is a world that is visibly wrong — a pin that does not
match the running interpreter, an environment missing most of its packages and
carrying one nobody asked for — because that is precisely the state a package
manager will try to fix if it is given the chance. These tests put the reporter
in front of exactly that and then prove the canonical environment did not move.

The fixture is built in a throwaway directory and observed via ``--repo-root``.
The canonical ``.venv`` is never mutated to create a test condition; doing that
would be reproducing the 2026-08-16 incident on purpose and calling it coverage.

BL-138 AP-X-3-FIX (F138-11) moved these three out of
``../tests/test_world_state.py``. They were the only `live` nodes in an
otherwise offline module, and while they sat there the catalog had to name that
module test by test — 26 node selectors that a single new offline test would
have silently left uncovered. Nothing about the tests changed; what changed is
that the offline directory beside this one now holds no live node at all and can
be claimed whole.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.Epoptis.dependency_reporting import worlds as w
from Gepetto.Epoptis.dependency_reporting.render import render_markdown
from Gepetto.Epoptis.dependency_reporting.report import generate_report
from Gepetto.Epoptis.dependency_reporting.tests.fingerprint import (
    REPO_ROOT,
    drift,
    fingerprint,
)

DRIFT_PIN = "3.11.9"
GHOST = ("ghost", "9.9.9")


def _build_drift_world(root: Path) -> Path:
    """A throwaway world whose pin, environment and lock all disagree.

    Built entirely inside ``root``. Nothing here reads or writes the canonical
    environment except to copy two files out of it and to borrow the running
    interpreter to create a fresh empty venv.
    """
    root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO_ROOT / "pyproject.toml", root / "pyproject.toml")
    shutil.copyfile(REPO_ROOT / "uv.lock", root / "uv.lock")
    # The origin evidence of a development checkout (BL-168 AP-3): without it
    # nothing says which groups this world was synced with, and the environment
    # check would rightly decline to project anything.
    (root / ".git").mkdir()

    # Divergence 1 — the pin names an interpreter this world does not run.
    (root / ".python-version").write_text(f"{DRIFT_PIN}\n", encoding="utf-8")

    # Divergence 2 — an environment that exists and is nearly empty, so almost
    # the whole projection comes out missing. `--without-pip` keeps it fast and
    # keeps the population under this test's control.
    subprocess.run(  # noqa: S603 - argv list, no shell, interpreter is sys.executable
        [sys.executable, "-m", "venv", "--without-pip", str(root / ".venv")],
        check=True,
        capture_output=True,
        timeout=300,
    )

    # Divergence 3 — a package nothing asked for.
    name, version = GHOST
    dist = root / ".venv" / "Lib" / "site-packages" / f"{name}-{version}.dist-info"
    if not dist.parent.is_dir():  # POSIX layout
        dist = next((root / ".venv" / "lib").glob("python*/site-packages")) / f"{name}-{version}.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\nplaced by the drift fixture\n",
        encoding="utf-8",
    )
    return root


def _drift_manifest(good_doc: dict) -> dict:
    row = good_doc["dependencies"][0]
    row.update(
        {
            "id": "fixture-world",
            "class": "uv-world",
            "world_id": "fixture",
            "acquisition_kind": "uv",
            "install_location": "%GEPETTO_OS_ROOT%",
            "declared_constraints": [
                {"source": ".python-version", "anchor": {"whole_file": True}, "field": "interpreter pin"}
            ],
            "version_check": {
                "strategy": "cli_regex",
                "bin": "%GEPETTO_OS_ROOT%/.venv/Scripts/python.exe",
                "args": ["--version"],
                "regex": r"^Python (\d+\.\d+\.\d+)",
            },
            "latest_source": None,
            "version_scheme": "none",
        }
    )
    good_doc["dependencies"] = [row]
    return good_doc


@pytest.mark.live
def test_observing_a_drifting_world_changes_nothing_on_the_canonical_one(
    good_doc, manifest_factory, tmp_path
):
    """MUST 11. The whole reporter, pointed at a world that is visibly wrong.

    Everything a package manager would want to fix is present at once: a pin the
    interpreter does not satisfy, an environment missing 100+ locked packages,
    and one package that is installed and unaccounted for. If any part of this
    package reconciles rather than observes, this is the run where it happens.
    """
    world = _build_drift_world(tmp_path / "drift-world")
    before = fingerprint()

    report = generate_report(
        manifest_path=manifest_factory(_drift_manifest(good_doc)),
        repo_root=world,
        cache_dir=tmp_path / "cache",
    )

    after = fingerprint()
    moved = drift(before, after)
    assert not moved, f"observing a drifting world mutated the canonical machine: {moved}"
    # BL-147 AP-1b: 14 -> 19, the Assessment world's three files, venv config and listing.
    assert len(before) == 19, f"the fingerprint must watch 19 fields, not {len(before)}"

    # ... and the observed world is not repaired either.
    assert (world / ".python-version").read_text(encoding="utf-8").strip() == DRIFT_PIN
    assert (world / "uv.lock").read_bytes() == (REPO_ROOT / "uv.lock").read_bytes()

    state = report["observations"][0]["world_state"]

    # Check 3 — the pin and the running interpreter disagree, and the row says so.
    interpreter = state["interpreter_conformity"]
    assert interpreter["verdict"] == "violates"
    assert interpreter["evidence"]["declared_pin"] == DRIFT_PIN
    assert interpreter["evidence"]["environment_interpreter"] != DRIFT_PIN

    # Check 2 — the environment is measured against uv's own projection.
    environment = state["environment"]
    assert environment["verdict"] == "violates"
    assert environment["observation_status"] == "ok"
    # Floors, not counts: the root projection is `dev` only since BL-147 AP-1b
    # moved the assessment group into its own world (measured 92, was > 100).
    assert environment["evidence"]["expected_count"] > 50
    assert len(environment["evidence"]["missing"]) > 50
    assert {"name": GHOST[0], "installed": GHOST[1]} in environment["evidence"]["extraneous"]
    assert state["projection_groups"], "the projection must name the groups it ran against"

    # Check 1 — this fixture's lock genuinely is current for its pyproject.
    assert state["lock_currency"]["verdict"] == "conforms"

    # The row's own reading is the environment's interpreter, never the pin file.
    assert report["observations"][0]["installed_version"] != DRIFT_PIN
    assert report["observations"][0]["comparison_declared"] == "violates"
    assert state["environment_origin"]["kind"] == w.ORIGIN_DEV_CHECKOUT
    assert "dev" in state["projection_groups"]

    # BL-168 AP-3, the same real lock as a materialized release. `--no-dev` is
    # uv's to honour, so it is proven against uv: a release populated with
    # exactly its runtime set conforms although every `dev` package is absent,
    # and one missing a runtime package violates — with the canonical machine
    # still untouched by either observation.
    release, runtime = _release_world(tmp_path / "release")
    full = w.project_expected(release, w.venv_python(release / ".venv"))
    assert full.error is None, full.error
    assert "dev" in full.groups and "dev" not in runtime.groups
    assert {"pytest", "ruff", "basedpyright"} <= set(full.packages) - set(runtime.packages)
    assert {"fastapi", "psutil", "packaging"} <= set(runtime.packages)

    released = w.UvWorldObserver(origin_root=release).observe("scratch-release", release)
    assert released.environment_origin["kind"] == w.ORIGIN_RELEASE
    assert released.environment.verdict == "conforms", released.environment.detail
    assert "--no-dev" in released.projection_command

    broken, _ = _release_world(tmp_path / "broken", drop="psutil")
    env = w.UvWorldObserver(origin_root=broken).observe("broken-release", broken).environment
    assert env.verdict == "violates"
    assert env.evidence["missing"] == [{"name": "psutil", "expected": runtime.packages["psutil"]}]
    assert env.evidence["extraneous"] == []
    assert not drift(before, fingerprint()), "observing a scratch release mutated the canonical machine"


@pytest.mark.live
def test_a_diverging_world_expands_to_packages_in_the_markdown(good_doc, manifest_factory, tmp_path):
    """MUST 9's other half: lossy while conforming, specific while diverging."""
    world = _build_drift_world(tmp_path / "drift-world")
    report = generate_report(
        manifest_path=manifest_factory(_drift_manifest(good_doc)),
        repo_root=world,
        cache_dir=tmp_path / "cache",
    )
    md = render_markdown(report)

    assert "lossy view" in md
    assert "`latest.json`" in md
    assert "### `fixture-world` — what diverges" in md
    assert f"`{GHOST[0]}` `{GHOST[1]}` — installed, not in the projection" in md
    assert "not installed" in md

    # JSON stays complete whatever the markdown chose to show: every package on
    # every side of the comparison survives a round trip, not just a count.
    complete = json.loads(json.dumps(report))["observations"][0]["world_state"]["environment"]["evidence"]
    assert complete["site_packages"]
    assert len(complete["missing"]) == complete["expected_count"] - len(complete["match"]) - len(
        complete["mismatch"]
    )
    assert all(set(entry) == {"name", "expected"} for entry in complete["missing"])
    assert all(set(entry) == {"name", "installed"} for entry in complete["extraneous"])


@pytest.mark.live
def test_a_stale_lock_is_reported_as_not_current(tmp_path):
    """Check 1's failing side, on a world whose pyproject moved past its lock."""
    world = tmp_path / "stale-world"
    world.mkdir()
    shutil.copyfile(REPO_ROOT / "uv.lock", world / "uv.lock")
    shutil.copyfile(REPO_ROOT / ".python-version", world / ".python-version")
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # Inject a dependency the copied lock cannot satisfy. Anchored on the
    # dependencies-table opening, not on any one specifier string: anchoring on a
    # specifier made this fixture silently degrade into a no-op the moment BL-132
    # AP-3 rewrote that declaration, and a no-op here reports "conforms".
    staged = text.replace(
        "dependencies = [" + chr(10),
        'dependencies = [' + chr(10) + '    "rich>=13,<14",' + chr(10),
        1,
    )
    assert staged != text, "stale-lock fixture failed to inject its extra dependency"
    (world / "pyproject.toml").write_text(staged, encoding="utf-8")

    before = fingerprint()
    check = w.check_lock_currency(world, Path(sys.executable))
    after = fingerprint()

    assert not drift(before, after), "a currency check must not repair the lock it fails"
    assert check.verdict == w.VIOLATES
    assert check.observation_status == "ok"
    assert check.evidence["exit_code"] != 0
    # The lock the check just failed is byte-identical to the one it was handed.
    assert (world / "uv.lock").read_bytes() == (REPO_ROOT / "uv.lock").read_bytes()


def _release_world(root: Path, drop: str | None = None) -> tuple[Path, w.Projection]:
    """A scratch release of the real root lock, populated with exactly its runtime set.

    The population is uv's own `--no-dev` projection written as dist-infos, so
    the environment holds what a materialized release holds and nothing of `dev`.
    """
    root.mkdir(parents=True)
    for name in ("pyproject.toml", "uv.lock", ".python-version"):
        shutil.copyfile(REPO_ROOT / name, root / name)
    lock_digest = "sha256:" + hashlib.sha256((root / "uv.lock").read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1, "tag": "v0.0.0-scratch", "commit": "0" * 40,
        "source_digest": "sha256:" + "0" * 64, "tree_digest": "sha256:" + "0" * 64, "lock_digest": lock_digest,
        "python": "3.14", "uv_version": "scratch", "materializer_version": "0" * 40,
        "caddy": {"version": "0", "sha256": "0" * 64}, "venv_digest": "sha256:" + "0" * 64,
        "rehearsal": True, "materialized_at": "2026-10-16T00:00:00Z",
    }
    (root / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    subprocess.run(  # noqa: S603 - argv list, no shell, interpreter is sys.executable
        [sys.executable, "-m", "venv", "--without-pip", str(root / ".venv")],
        check=True, capture_output=True, timeout=300,
    )
    runtime = w.project_expected(root, w.venv_python(root / ".venv"), w.RELEASE_PROJECTION_FLAGS)
    assert runtime.error is None, runtime.error
    site = w.site_packages(root / ".venv")
    assert site is not None
    for name, version in runtime.packages.items():
        if name == drop:
            continue
        dist = site / f"{name}-{version}.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\n", encoding="utf-8")
    return root, runtime

