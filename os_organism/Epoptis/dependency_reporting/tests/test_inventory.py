"""BL-207 AP-1a: host prerequisite rows and the offline inventory view. Offline throughout.

Each test names the defect it catches. Owner text (Verify) and evidence
envelopes are synthetic but carry the exact shapes their owners write; no test
spawns a provisioner, an ssh client, WSL or npm.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import adapters as ad
from os_organism.Epoptis.dependency_reporting import inventory as inv
from os_organism.Epoptis.dependency_reporting import probes
from os_organism.Epoptis.dependency_reporting import report as rp
from os_organism.Epoptis.dependency_reporting.cache import ResponseCache
from os_organism.Epoptis.dependency_reporting.constraints import (
    evaluate_declared,
    resolve_all,
)
from os_organism.Epoptis.dependency_reporting.manifest import load_manifest

REAL_MANIFEST = Path(__file__).resolve().parent.parent / "dependency_manifest.yaml"
REPO_ROOT = Path(__file__).resolve().parents[4]


# ==========================================================================
# G1: the Node.js chain and the `bundled` kind
# ==========================================================================


def test_the_node_chain_is_bound_to_one_installation():
    """winget -> node -> npm -> git-mcp-server, every probe at the setup-managed path.

    Catches a chain row probing a bare name (a PATH shim of another
    installation would then answer for this one) and a broken manager edge.
    """
    rows = load_manifest(REAL_MANIFEST).by_id
    assert [rows[i]["manager_ref"] for i in ("node", "npm", "git-mcp-server")] == ["winget", "node", "npm"]
    assert rows["npm"]["acquisition_kind"] == ad.BUNDLED_KIND
    assert "unmanaged_reason" not in rows["git-mcp-server"]
    for row_id in ("node", "npm", "git-mcp-server"):
        assert rows[row_id]["version_check"]["bin"].startswith("%PROGRAMFILES%/nodejs/"), row_id


def test_a_bundled_row_names_its_parent_and_is_not_os_delivered(tmp_path):
    """Dispatch answers `bundled` before the null-source fallback.

    Catches the ordering defect: the OS fallback would label npm os-delivered.
    """
    adapters = ad.AdapterSet.build(ResponseCache(tmp_path))
    row = {"id": "npm", "class": "toolchain", "acquisition_kind": ad.BUNDLED_KIND, "manager_ref": "node",
           "latest_source": None}
    result = adapters.lookup(row, installed="11.21.3", roots={})
    assert (result.status, result.error, result.latest_version) == (ad.STATUS_SOURCE_UNAVAILABLE, None, None)
    assert "'node'" in result.source_note and "os-delivered" not in result.source_note


def test_npm_view_failure_is_not_parsed_or_cached(tmp_path, monkeypatch):
    """npm prints a JSON error body on failure; the exit code decides first.

    Catches reading `{"error": ...}` as package metadata and caching it, and
    asking a PATH npm instead of the row's verified one.
    """
    seen: list[list[str]] = []

    def failing(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
        seen.append(list(argv))
        return True, json.dumps({"error": {"code": "E404", "summary": "Not found"}}), 1

    monkeypatch.setattr(ad, "run_argv", failing)
    cache = ResponseCache(tmp_path / "cache")
    adapters = ad.AdapterSet.build(cache)
    row = {"id": "git-mcp-server", "class": "pm-tooling", "acquisition_kind": "npm-global",
           "latest_source": "npm:@cyanheads/git-mcp-server",
           "version_check": {"bin": "%PROGRAMFILES%/nodejs/npm.cmd"}}
    roots = {"%PROGRAMFILES%": r"C:\Program Files"}
    for _ in range(2):
        result = adapters.lookup(row, installed="3.0.1", roots=roots)
        assert result.status == ad.STATUS_SOURCE_UNAVAILABLE and "exited 1" in result.error
    assert len(seen) == 2, "a failure must not be served from the cache"
    assert seen[0][0] == r"C:\Program Files/nodejs/npm.cmd"


# ==========================================================================
# G7: the host Python declares nothing of the worlds
# ==========================================================================


def test_host_python_drift_from_a_world_pin_is_no_declared_violation():
    """F207-03: the host patch moving independently of world pins is no verdict.

    Catches the world pins returning to the python row, where a host patch
    other than a world's pin read as `violates`.
    """
    row = load_manifest(REAL_MANIFEST).by_id["python"]
    assert row["declared_constraints"] == []
    verdict, _ = evaluate_declared("3.14.0", resolve_all(row, REPO_ROOT))
    assert verdict == "no-declaration"


# ==========================================================================
# G8: each consumer resolved by its own mode
# ==========================================================================


def _exe(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.exe"
    path.write_bytes(b"")
    return path


def test_path_consumers_resolve_separately_and_in_path_order(tmp_path):
    """Git ssh first on PATH wins over System32 OpenSSH; scp is resolved on its own.

    Catches inferring scp from ssh, and reporting only one of several ssh
    candidates (the launch PATH decides which one a consumer starts).
    """
    git, openssh = tmp_path / "Git" / "usr" / "bin", tmp_path / "System32" / "OpenSSH"
    _exe(git, "ssh")
    _exe(openssh, "ssh")
    search = os.pathsep.join([str(git), str(openssh)])
    ssh = probes.resolve_consumer("ssh", probes.CONSUMER_PATH, search_path=search)
    assert [Path(c).parent for c in ssh.candidates] == [git, openssh]
    assert Path(ssh.resolved).parent == git
    scp = probes.resolve_consumer("scp", probes.CONSUMER_PATH, search_path=search)
    assert (scp.resolved, scp.candidates) == (None, ())


def test_a_fixed_path_consumer_never_falls_back_to_path(tmp_path, monkeypatch):
    """An absent declared path is absence, even when PATH has the name."""
    elsewhere = _exe(tmp_path / "onpath", "ssh")
    monkeypatch.setenv("PATH", str(elsewhere.parent))
    result = probes.resolve_consumer("ssh", probes.CONSUMER_FIXED, fixed=str(tmp_path / "missing" / "ssh.exe"))
    assert result.resolved is None and "PATH is not consulted" in result.reason


def test_wsl_utf16_output_is_decoded():
    """wsl.exe writes UTF-16LE without a BOM; read as UTF-8 no version would match."""
    raw = "WSL version: 3.0.5.0\r\nKernel version: 6.18.58.1-1\r\n".encode("utf-16-le")
    assert probes.decode_console(raw).splitlines()[0] == "WSL version: 3.0.5.0"
    assert probes.decode_console(b"OpenSSH_10.6p2, OpenSSL 4.1.0") == "OpenSSH_10.6p2, OpenSSL 4.1.0"


# ==========================================================================
# G9: Verify is read whole or not at all
# ==========================================================================

PINS = """[toolchain]
version = "1.100.0"
target = "x86_64-pc-windows-msvc"
profile = "minimal"
components = ["rustfmt", "clippy"]

[tool.cargo-audit]
version = "0.23.0"
"""
_VS = r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC\14.44.35207\bin\Hostx64\x64"


def _root(tmp_path: Path) -> Path:
    pins = tmp_path / "tools" / "rust" / "tool-pins.toml"
    pins.parent.mkdir(parents=True)
    pins.write_bytes(PINS.encode())
    return tmp_path


def _item(name, result="PASS", path="-", found="-", expected="-", owner="-", reason="-"):
    return f"ITEM={name} RESULT={result} PATH={path} FOUND={found} EXPECTED={expected} OWNER={owner} REASON={reason}"


def _verify_text(root: Path, *, items=None, terminal="PASS", code=0, digest=None) -> str:
    pins = root / "tools" / "rust" / "tool-pins.toml"
    digest = digest or hashlib.sha256(pins.read_bytes()).hexdigest()
    items = items if items is not None else [
        _item("rustup", found="1.29.3"),
        _item("toolchain:1.100.0-x86_64-pc-windows-msvc", found="1.100.0", expected="1.100.0"),
        _item("target:x86_64-pc-windows-msvc"),
        _item("component:rustfmt"),
        _item("component:clippy"),
        _item("tool:cargo-audit", found="0.23.0", expected="0.23.0"),
        _item("msvc:cl", path=_VS + r"\cl.exe", found="14.44.35230.0",
              owner="Visual Studio Installer: Visual Studio Build Tools 2022 17.14.38010.16"),
        _item("msvc:link", path=_VS + r"\link.exe", found="14.44.35230.0"),
        _item("sdk:windows", found="10.0.26100.0"),
    ]
    lines = [f"PINS={pins} SHA256={digest}", r"HOMES=CARGO_HOME:C:\h\.cargo RUSTUP_HOME:C:\h\.rustup", *items,
             f"RESULT={terminal}", f"EXIT_CODE={code}"]
    return "\n".join(lines) + "\n"


def test_a_complete_verify_answer_keeps_spaced_paths_and_owners(tmp_path):
    """Catches splitting on whitespace: VS paths and owners contain spaces."""
    root = _root(tmp_path)
    result = inv.normalize_rust_verify(_verify_text(root), 0, root, "2026-12-20T00:00:00+00:00", "live")
    assert result.failures == []
    by_name = {i["item"]: i for i in result.items}
    assert len(by_name) == 9
    assert by_name["msvc:cl"]["path"] == _VS + r"\cl.exe"
    assert by_name["msvc:cl"]["owner"].endswith("Build Tools 2022 17.14.38010.16")
    assert by_name["rustup"]["path"] is None, "'-' is an empty field"


def test_a_blocked_item_names_the_missing_component(tmp_path):
    """A consistent BLOCKED answer (exit 2) is a result, not a rejected response."""
    root = _root(tmp_path)
    text = _verify_text(root, terminal="BLOCKED", code=2)
    text = text.replace(_item("component:clippy"), _item("component:clippy", result="BLOCKED",
                                                           reason="component not installed"))
    result = inv.normalize_rust_verify(text, 2, root, "2026-12-20T00:00:00+00:00", "live")
    assert result.failures == []
    blocked = [i["item"] for i in result.items if i["result"] == "BLOCKED"]
    assert blocked == ["component:clippy"]
    statuses = {s["id"]: s["installation"]["status"] for s in inv.rust_subjects(result)}
    assert statuses["rust-provision:component:clippy"] == "blocked"


def _without(name):
    """The complete answer with the ITEM line of ``name`` removed."""
    return lambda root: "".join(
        line for line in _verify_text(root).splitlines(keepends=True) if not line.startswith(f"ITEM={name} ")
    )


_REJECTED = {
    "truncated": (lambda root: _verify_text(root).rsplit("RESULT=", 1)[0], 0, "truncated"),
    "duplicate field": (
        lambda root: _verify_text(root).replace(_item("component:rustfmt"),
                                                _item("component:rustfmt", reason="x OWNER=y")), 0, "ambiguous"),
    "duplicate item": (
        lambda root: _verify_text(root).replace(_item("component:rustfmt"),
                                                _item("component:rustfmt") + "\n" + _item("component:rustfmt")),
        0, "more than once"),
    "missing toolset item": (_without("msvc:cl"), 0, "not reported"),
    "missing sdk item": (_without("sdk:windows"), 0, "not reported"),
    "changed pins binding": (lambda root: _verify_text(root, digest="0" * 64), 0, "binding changed"),
    "exit code disagrees": (lambda root: _verify_text(root), 2, "inconsistent"),
    "PASS with a BLOCKED item": (
        lambda root: _verify_text(root).replace(_item("component:rustfmt"),
                                                _item("component:rustfmt", result="BLOCKED")), 0, "inconsistent"),
}


@pytest.mark.parametrize("case", list(_REJECTED))
def test_a_defective_verify_answer_is_rejected_whole(case, tmp_path):
    """Catches a reader that keeps the lines it understood and passes a broken answer as complete."""
    make, exit_code, needle = _REJECTED[case]
    root = _root(tmp_path)
    result = inv.normalize_rust_verify(make(root), exit_code, root, "2026-12-20T00:00:00+00:00", "live")
    assert result.items == [], case
    assert any(needle in failure for failure in result.failures), result.failures


# ==========================================================================
# D5: the CLI view and the snapshot
# ==========================================================================


@pytest.mark.parametrize("flags", [["--inventory", "--print-md"], ["--inventory", "--verify-anchors"],
                                   ["--evidence", "x.json"]])
def test_inventory_flag_conflicts_are_usage_errors(flags, capsys):
    """Catches a combination that would run two views or read evidence without the view."""
    with pytest.raises(SystemExit) as raised:
        rp.main(flags)
    assert raised.value.code == 2
    assert capsys.readouterr().out == ""


def test_inventory_refuses_a_child_envelope_inside_a_release(tmp_path, monkeypatch, capsys):
    """A sealed release is observed, never written into: exit 4 and no JSON."""
    release = tmp_path / "release"
    release.mkdir()
    (release / "release.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(rp, "observed_envelope", lambda: probes.ChildEnvelope.under(release / "cache"))
    assert rp.main(["--inventory"]) == rp.EXIT_OUTPUT_INSIDE_RELEASE
    assert capsys.readouterr().out == ""
    assert not (release / "cache").exists()


@pytest.fixture
def offline_inventory(monkeypatch, good_doc, manifest_factory, tmp_path):
    """collect_inventory on a fixture checkout with no host binary to spawn."""

    def no_binary(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
        return False, f"binary not found: {argv[0]}", None

    def no_bytes(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
        return False, b"", b"", -1, f"binary not found: {argv[0]}"

    monkeypatch.setattr(probes, "run_argv", no_binary)
    monkeypatch.setattr(inv, "run_argv_bytes", no_bytes)
    monkeypatch.setattr(inv, "path_candidates", lambda name, search_path=None: ())  # noqa: ARG005
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    manifest = manifest_factory(good_doc)

    def run(*evidence: Path):
        return inv.collect_inventory(manifest_path=manifest, repo_root=repo, evidence_files=evidence)

    return run, repo


def _envelope(path: Path, *, owner, binding, payload, captured_at="2026-12-20T00:00:00+00:00", **extra):
    document = {"owner": owner, "binding": binding, "captured_at": captured_at,
                "payload_sha256": hashlib.sha256(payload.encode()).hexdigest(), "payload": payload, **extra}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_partial_snapshot_exits_5_with_scoped_gaps_and_no_substitute(offline_inventory, tmp_path):
    """Catches unknowns reported as complete, and evidence of another binding being reused.

    The checkout's revision cannot be read here (no git), so the scope gap is
    stated and an envelope naming a revision is refused rather than accepted.
    """
    run, repo = offline_inventory
    stale = _envelope(tmp_path / "stale.json", owner=inv.RUST_PROVISION_OWNER,
                      binding={"repo_root": str(repo), "revision": "a" * 40}, payload="RESULT=PASS\n", exit_code=0)
    snapshot, code = run(stale)
    assert code == inv.EXIT_PARTIAL and snapshot["completeness"]["status"] == "partial"
    codes = {g["code"] for g in snapshot["gaps"]}
    assert {"revision-unresolved", "evidence-rejected"} <= codes
    assert snapshot["evidence"][0]["accepted"] is False and "another binding" in snapshot["evidence"][0]["reason"]
    assert not any(s["id"].startswith(inv.RUST_PROVISION_OWNER + ":") for s in snapshot["subjects"])
    json.dumps(snapshot)  # one JSON object, nothing unserialisable


@pytest.mark.parametrize("tamper", ["digest", "unknown owner", "extra key"])
def test_an_evidence_envelope_is_checked_before_its_payload_is_read(tamper, tmp_path):
    """Catches a payload accepted with a wrong digest, an unsupported owner or an open key set."""
    binding = {"repo_root": str(tmp_path), "revision": "b" * 40}
    path = _envelope(tmp_path / "e.json", owner=inv.DEPENDENCY_REPORT_OWNER, binding=binding, payload="{}")
    document = json.loads(path.read_text(encoding="utf-8"))
    if tamper == "digest":
        document["payload"] = "{ }"
    elif tamper == "unknown owner":
        document["owner"] = "assessment"
    else:
        document["environment"] = {"PATH": "x"}
    path.write_text(json.dumps(document), encoding="utf-8")
    evidence, problem = inv.load_evidence(path, binding)
    assert evidence is None and problem


def test_a_captured_report_of_the_same_binding_supplies_historical_updates(tmp_path):
    """Catches an update fact presented as live, or taken from a report of another root."""
    binding = {"repo_root": str(tmp_path), "revision": "c" * 40}
    captured_at = "2026-12-19T10:00:00+00:00"
    report = {"run": {"bl": "BL-121", "ap": "AP-4c", "generated_at": captured_at,
                      "observed_roots": {"%OS_ORGANISM_OS_ROOT%": {"path": str(tmp_path)}}},
              "observations": [{"id": "node", "latest_observed_version": "26.16.0", "comparison_upstream": "behind",
                                "observation_status": "ok"}]}
    path = _envelope(tmp_path / "r.json", owner=inv.DEPENDENCY_REPORT_OWNER, binding=binding,
                     payload=json.dumps(report), captured_at=captured_at)
    evidence, problem = inv.load_evidence(path, binding)
    assert problem is None
    subjects = {"row:node": {"update": None}}
    assert inv.apply_captured_report(evidence, tmp_path, subjects) is None
    update = subjects["row:node"]["update"]
    assert (update["historical"], update["latest_observed_version"]) == (True, "26.16.0")

    elsewhere = tmp_path / "other"
    assert "not " in inv.apply_captured_report(evidence, elsewhere, {"row:node": {}})
