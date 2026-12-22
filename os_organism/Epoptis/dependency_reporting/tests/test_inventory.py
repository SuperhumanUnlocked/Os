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
    """An absent declared path is absence, even when PATH has the name.

    Asked of the Trial channel's ssh in this tree (F207-04). Also catches its
    call site moving away from the one the inventory locates, which would read
    as a tree without that consumer.
    """
    elsewhere = _exe(tmp_path / "onpath", "ssh")
    monkeypatch.setenv("PATH", str(elsewhere.parent))
    spec = next(s for s in inv.HOST_CONSUMERS if s.subject == "ssh-fixed")
    gaps: list[inv.Gap] = []
    subject = inv.host_consumer_subject(spec, REPO_ROOT, "os_organism", {"%SYSTEMROOT%": str(tmp_path)}, gaps)
    assert subject["consumer"]["occurrences"] == 1
    installation = subject["installation"]
    assert (installation["status"], installation["resolution"]["mode"]) == ("absent", probes.CONSUMER_FIXED)
    assert "PATH is not consulted" in installation["resolution"]["reason"]


def test_the_windows_terminal_query_never_starts_a_path_powershell(tmp_path, monkeypatch):
    """F207-12: a `powershell.exe` first on PATH was started, whatever it was.

    The system copy is absent here, so nothing starts and the error names it.
    """
    planted = _exe(tmp_path / "onpath", "powershell")
    monkeypatch.setenv("PATH", str(planted.parent))
    row = load_manifest(REAL_MANIFEST).by_id["windows-terminal"]
    result = probes.probe(row, {"%SYSTEMROOT%": str(tmp_path / "Windows")})
    assert result.failure_kind == probes.PROBE_SOURCE_UNAVAILABLE
    assert result.error.startswith(f"binary not found: {tmp_path / 'Windows'}")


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


@pytest.mark.parametrize("path,version,needle", [
    (None, "", "untrusted executable: "),
    ("T:/pwsh.exe", "PowerShell 7.3.12\n", "PowerShell version insufficient: "),
    ("T:/pwsh.exe", "PowerShell 8.0.0\n", "PowerShell version insufficient: "),
    ("T:/pwsh.exe", "", "PowerShell version unreadable: "),
    ("T:/pwsh.exe", "PowerShell 7.4.0\n", None),
], ids=["untrusted", "too-old", "other-major", "unreadable", "sufficient"])
def test_verify_runs_only_in_a_trusted_and_sufficient_powershell(tmp_path, monkeypatch, path, version, needle):
    """F207-09. Catches a Verify started in an unverified shell, and an
    identified shell of the wrong version reported as an untrusted one."""
    root = _root(tmp_path)
    provisioner = root / inv.RUST_PROVISIONER
    provisioner.write_bytes(b"# never runs\n")
    decision = probes.PwshDecision(path, path and "store", "untrusted executable: X" if path is None else "verified")
    monkeypatch.setattr(inv, "trusted_pwsh", lambda: decision)
    started: list[list[str]] = []

    def run(argv, timeout=probes.PROBE_TIMEOUT_SEC, envelope=None):  # noqa: ARG001
        started.append(list(argv))
        text = version if argv[1:] == ["--version"] else _verify_text(root)
        return True, text.encode(), b"", 0, None

    monkeypatch.setattr(inv, "run_argv_bytes", run)
    result = inv.capture_rust_verify(root)
    assert result.binding["shell"] == path
    if needle is None:
        assert result.failures == [] and len(result.items) == 9
        assert result.binding["shell_version"] == "7.4.0"
        assert started[1][0] == path and started[1][-1] == "Verify"
        return
    assert len(result.failures) == 1 and result.failures[0].startswith(needle), result.failures
    assert result.items == [] and not any("-File" in argv for argv in started)
    assert path is not None or started == [], "an untrusted executable is not even asked for its version"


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
    # A skipped upstream query is an unknown offer of the winget row, never a manager failure.
    updates = {s["row_id"]: s["update"] for s in snapshot["subjects"] if s["kind"] == "manifest-row"}
    assert (updates["mgr"]["offer"], updates["child"]["offer"]) == (None, "UNKNOWN")
    assert updates["child"]["status"] == "not-observed"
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
                                "observation_status": "ok"},
                               {"id": "git", "observation_status": "source-unavailable",
                                "upstream_note": "NO_UPDATE_OFFERED", "upstream_error": None},
                               {"id": "uv", "observation_status": "manager-failed", "upstream_note": "winget",
                                "upstream_error": "winget enumeration failed: exited 1"}]}
    path = _envelope(tmp_path / "r.json", owner=inv.DEPENDENCY_REPORT_OWNER, binding=binding,
                     payload=json.dumps(report), captured_at=captured_at)
    evidence, problem = inv.load_evidence(path, binding)
    assert problem is None
    subjects = {f"row:{i}": {"update": None} for i in ("node", "git", "uv")}
    assert inv.apply_captured_report(evidence, tmp_path, subjects) is None
    update = subjects["row:node"]["update"]
    assert (update["historical"], update["latest_observed_version"]) == (True, "26.16.0")
    git, uv = subjects["row:git"]["update"], subjects["row:uv"]["update"]
    assert (update["offer"], git["offer"], git["upstream_error"]) == (None, "NO_UPDATE_OFFERED", None)
    assert uv["offer"] == "UNKNOWN" and "exited 1" in uv["upstream_error"], "a failed query keeps its reason"

    elsewhere = tmp_path / "other"
    assert "not " in inv.apply_captured_report(evidence, elsewhere, {"row:node": {}})


# ==========================================================================
# AP-1b: dependency environments
# ==========================================================================

_SHA = "d" * 40
_IDENTITY = "sha256:" + "e" * 64
_ASSETS = ("gitleaks", "osv-scanner", "lychee", "scc", "posix_sh")


def _asset_text(names=_ASSETS):
    return "".join(f'[[binary]]\nname = "{n}"\nversion = "1"\nexe = "{n}.exe"\nsha256 = "{"0" * 64}"\n\n'
                   for n in names)


def _export_payload(tmp_path, *, root, export_path=None, layouts=("os_devinfra",), run_requested=False,
                    require_run=None, revision=_SHA, store="VERIFIED", names=_ASSETS):
    export = tmp_path / "common" / "gepetto-devinfra" / _SHA
    shown = str(export_path or export)
    verifier = str(export / layouts[0] / "revisions.py")
    binding = {"source_root": str(tmp_path / "devinfra"), "revision": revision, "export_identity": _IDENTITY}
    answers = {
        "resolve": {"binding": binding, "export": shown, "binaries": {}},
        "status": {"source_root": str(tmp_path / "devinfra"), "activated_revision": _SHA, "export_identity": _IDENTITY,
                   "export_state": "VERIFIED", "binary_store_state": store},
    }
    flags = (["--require-run"] if run_requested else []) if require_run is None else require_run
    resolutions = [
        {"action": a, "argv": ["python", "-I", "-B", verifier, a, "--repo-root", str(root),
                               *(flags if a == "resolve" else [])],
         "rc": 0, "stdout": json.dumps(answers[a]), "stderr": ""}
        for a in ("resolve", "status", "resolve")
    ]
    text = _asset_text(names)
    return json.dumps({
        "schema_version": 1, "product_root": str(root), "pythonpath": [str(root), str(export)],
        "executing_export": str(export), "layouts_found": list(layouts), "verifier": verifier,
        "interpreter": "python", "run_requested": run_requested, "resolutions": resolutions,
        "asset_manifest": {"path": str(export / "tools" / "bin" / "manifest.toml"),
                           "sha256": hashlib.sha256(text.encode()).hexdigest(), "text": text},
    })


@pytest.mark.parametrize(
    ("case", "outcome"),
    [
        ({}, "verified"),
        # The same directory written differently is the same export (Path.resolve()).
        ({"export_path": "{export}/../{sha}"}, "verified"),
        ({"revision": "f" * 40}, "divergent"),
        ({"export_path": "{tmp}/elsewhere"}, "divergent"),
        ({"store": "REFUSED"}, "divergent"),
        ({"layouts": ("os_devinfra", "gepetto_devinfra")}, "rejected"),
        ({"run_requested": True, "require_run": []}, "rejected"),
        ({"names": _ASSETS[:-1]}, "undeclared"),
    ],
    ids=["verified", "equivalent-path", "binding-changed", "other-export", "missing-asset", "ambiguous-layout",
         "run-without-require-run", "asset-not-declared"],
)
def test_the_export_route_verifies_assets_only_as_one_agreeing_group(tmp_path, case, outcome):
    """Catches a DevInfra asset reported verified when the E1 route disagrees, refuses or misses it.

    A divergent route keeps both identities and verifies no asset (a failed
    group check confirms no member); a malformed capture is rejected whole.
    """
    root = tmp_path / "repo"
    export = tmp_path / "common" / "gepetto-devinfra" / _SHA
    case = {k: v.format(export=export, sha=_SHA, tmp=tmp_path) if isinstance(v, str) else v for k, v in case.items()}
    payload = _export_payload(tmp_path, root=root, **case)
    evidence = inv.Evidence("e.json", inv.DEVINFRA_EXPORT_OWNER, {"repo_root": str(root), "revision": "a" * 40},
                            "2026-12-21T00:00:00+00:00", payload, hashlib.sha256(payload.encode()).hexdigest(), {})
    gaps: list[inv.Gap] = []
    result, subjects = inv.normalize_devinfra_export(evidence, root, gaps)
    assets = {s["id"]: s for s in subjects if s["kind"] == "devinfra-asset"}
    if outcome == "rejected":
        assert result.failures and subjects == []
        return
    assert result.failures == []
    codes = {g.code for g in gaps}
    if outcome == "verified":
        assert codes == set() and len(assets) == 5
        assert all(a["installation"]["status"] == "present" for a in assets.values())
    elif outcome == "divergent":
        identities = subjects[0]["installation"]["identities"]
        assert identities["resolve"] and identities["status"] and subjects[0]["installation"]["divergence"]
        assert all(a["installation"]["status"] == "not-observed" for a in assets.values())
        assert {"devinfra-export-divergent", "asset-unverified"} <= codes
    else:
        assert assets["devinfra-asset:posix_sh"]["installation"]["status"] == "absent" and "asset-undeclared" in codes


def test_devinfra_evidence_is_inapplicable_to_a_sealed_release(offline_inventory, tmp_path, monkeypatch):
    """Catches lane-tooling evidence attributed to a sealed release, or its absence counted as a gap."""
    run, repo = offline_inventory
    release_scope = inv.observe_scope

    def as_release(root, package, gaps):
        scope = release_scope(root, package, [])
        scope["environment"] = inv.ORIGIN_RELEASE
        scope["repository"]["revision"] = "a" * 40
        return scope

    monkeypatch.setattr(inv, "observe_scope", as_release)
    payload = _export_payload(tmp_path, root=repo)
    envelope = _envelope(tmp_path / "x.json", owner=inv.DEVINFRA_EXPORT_OWNER,
                         binding={"repo_root": str(repo), "revision": "a" * 40}, payload=payload)
    snapshot, _code = run(envelope)
    assert snapshot["evidence"][0]["applicability"] == "inapplicable"
    devinfra = [s for s in snapshot["subjects"] if s["id"].startswith("devinfra")]
    assert devinfra and all(s["applicability"].startswith("inapplicable") for s in devinfra)
    assert not [g for g in snapshot["gaps"] if g["subject"] and g["subject"].startswith("devinfra")]


def test_a_checkout_envelope_binds_its_own_checkout_never_the_observed_root(tmp_path):
    """Catches DevInfra checkout facts attributed to the Product root, or a Product binding reused for them."""
    scope = {"repo_root": str(tmp_path / "repo"), "revision": "a" * 40}
    own = _envelope(tmp_path / "c.json", owner=inv.DEVINFRA_CHECKOUT_OWNER,
                    binding={"repo_root": str(tmp_path / "devinfra"), "revision": "b" * 40}, payload="{}")
    assert inv.load_evidence(own, scope)[1] is None
    same = _envelope(tmp_path / "s.json", owner=inv.DEVINFRA_CHECKOUT_OWNER, binding=scope, payload="{}")
    assert "observed root itself" in inv.load_evidence(same, scope)[1]


class _Observer:
    def __init__(self, verdict):
        self.verdict = verdict

    def observe(self, world_id, world_root):
        from os_organism.Epoptis.dependency_reporting import worlds as w
        check = lambda name: w.WorldCheck(name, self.verdict, "ok", "stub")  # noqa: E731
        return w.WorldState(world_id, str(world_root), world_root.is_dir(), str(world_root / ".venv/python"),
                            [], [], None, check("lock-currency"), check("environment"),
                            check("interpreter-conformity"), {"kind": "dev-checkout"})


def test_worlds_are_attributed_per_root_and_an_absent_project_is_not_a_malformed_one(tmp_path):
    """Catches a lock count taken from another world, and an absent Cargo project reported as a fault (or back)."""
    from os_organism.Epoptis.dependency_reporting import worlds as w

    root = tmp_path / "repo"
    world = root / "w"
    (world / ".venv").mkdir(parents=True)
    (world / "pyproject.toml").write_text('[project]\nname = "w"\ndependencies = ["httpx>=1"]\n', encoding="utf-8")
    (world / "uv.lock").write_text('version = 1\n[[package]]\nname = "httpx"\nversion = "1.0"\n'
                                   '[package.source]\nregistry = "x"\n', encoding="utf-8")
    broken = root / "broken"
    broken.mkdir()
    (broken / "Cargo.toml").write_text("[package\n", encoding="utf-8")
    gaps: list[inv.Gap] = []
    uv = inv.uv_world_subject({"id": "uv-world-w", "world_id": "w"}, world, _Observer(w.UNKNOWN), None, gaps)
    assert (uv["lock"]["package_count"], uv["lock"]["packages"][0]["source"]) == (1, "registry")
    assert uv["declaration"]["entries"][0]["name"] == "httpx" and uv["installation"]["status"] == "failed"
    assert {g.code for g in gaps} == {"world-check-unobserved"}
    absent = inv.cargo_world_subject({"id": "cargo-world-x"}, root / "missing", root, gaps)
    assert absent["installation"]["status"] == "absent" and len(gaps) == 3
    malformed = inv.cargo_world_subject({"id": "cargo-world-y"}, broken, root, gaps)
    assert malformed["installation"]["status"] == "failed" and gaps[-1].code == "world-unreadable"


PIN = "python@sha256:" + "a" * 64


def _sandbox(server="present", image="present", digests=(PIN,)):
    down = None if server == "present" else "Cannot connect to the Docker daemon"
    held = image == "present"
    return {"client": {"status": "present", "version": "29.0.1", "reason": None},
            "server": {"status": server, "version": "29.0.2" if down is None else None, "reason": down},
            "image": {"declared": PIN, "status": image, "image_id": "sha256:" + "b" * 64 if held else None,
                      "repo_digests": list(digests) if held else None, "reason": None if held else "why"}}


def _oracle_payload(*, version="0.3.297", failures=(), names=("inspect_ai",), sandbox=None):
    return json.dumps({
        "schema_version": 1, "owner": inv.ASSESSMENT_ORACLE_OWNER, "observed_at": "2026-12-21T00:00:00+00:00",
        "binding": {"profile": "oracle-required", "runtime": {"distro": "U", "python": "/p"}, "sources": {},
                    "expected": {"python_version": "3.12.3", "inspect_ai_version": "0.3.297", "source": "pins"}},
        "applicability": "applicable", "guest": {}, "failures": list(failures),
        "sandbox": None if failures else sandbox or _sandbox(),
        "environment": None if failures else {"python_version": "3.12.3"},
        "items": [] if failures else [{"name": n, "version": version, "requires_dist": []} for n in names],
    })


@pytest.mark.parametrize(
    ("kwargs", "expect"),
    [({}, "conforms"), ({"version": "0.3.300"}, "violates"), ({"failures": ["guest not running"]}, "gap"),
     ({"names": ("inspect_ai", "inspect-ai")}, "rejected")],
    ids=["pinned", "changed-inspect", "unreachable-guest", "ambiguous"],
)
def test_oracle_evidence_is_held_against_the_e3_pins(kwargs, expect):
    """Catches a changed Inspect reported as conforming, an unreachable guest as observed, or an ambiguous answer read."""
    payload = _oracle_payload(**kwargs)
    evidence = inv.Evidence("o.json", inv.ASSESSMENT_ORACLE_OWNER, {}, "2026-12-21T00:00:00+00:00", payload,
                            hashlib.sha256(payload.encode()).hexdigest(), {})
    gaps: list[inv.Gap] = []
    result, subjects = inv.normalize_oracle(evidence, gaps)
    if expect == "rejected":
        assert result.failures and not subjects
        return
    by_id = {s["id"]: s for s in subjects}
    if expect == "gap":
        assert by_id["oracle:interpreter"]["installation"]["status"] == "failed"
        assert [g.code for g in gaps] == ["oracle-unobserved"] + ["sandbox-unobserved"] * 3
    else:
        assert by_id["oracle:dist:inspect-ai"]["installation"]["comparison_declared"] == expect and not gaps


@pytest.mark.parametrize(
    ("sandbox", "daemon", "image", "comparison"),
    [
        (_sandbox(), "present", "present", "conforms"),
        (_sandbox(digests=("mirror/python@sha256:" + "a" * 64,)), "present", "present", "violates: wrong repository"),
        (_sandbox(digests=("python@sha256:" + "c" * 64,)), "present", "present", "violates: digest mismatch"),
        (_sandbox(image="absent"), "present", "absent", None),
        (_sandbox(server="unreachable", image="not-observed"), "blocked", "not-observed", None),
        (_sandbox(server="unreachable"), None, None, "rejected"),
        (_sandbox(server="unreachable", image="absent"), None, None, "rejected"),
    ],
    ids=["pinned", "wrong-repository", "digest-mismatch", "missing", "daemon-unreachable", "held-without-daemon",
         "absent-without-daemon"],
)
def test_the_sandbox_image_is_held_against_its_pin_only_by_an_answering_daemon(sandbox, daemon, image, comparison):
    """Catches an image ID or foreign repository taken for the pin, and an unreachable daemon read as image evidence."""
    payload = _oracle_payload(sandbox=sandbox)
    evidence = inv.Evidence("o.json", inv.ASSESSMENT_ORACLE_OWNER, {}, "2026-12-21T00:00:00+00:00", payload,
                            hashlib.sha256(payload.encode()).hexdigest(), {})
    gaps: list[inv.Gap] = []
    result, subjects = inv.normalize_oracle(evidence, gaps)
    if comparison == "rejected":
        assert result.failures and not subjects
        return
    by_id = {s["id"]: s["installation"] for s in subjects}
    assert by_id["oracle:docker-daemon"]["status"] == daemon
    held = by_id["oracle:sandbox-image"]
    assert (held["status"], held["comparison_declared"]) == (image, comparison)
    # Absence is a result; an unasked image is a gap.
    assert [g.subject for g in gaps] == (["oracle:sandbox-image"] if image == "not-observed" else [])


def _judge_payload(judge, status="present", **changes):
    def item(tool, executable):
        selected = tool == judge
        return {"tool": tool, "executable": executable, "selected": selected, "path": "C:/x" if selected else None,
                "source": "PATH" if selected else None, "status": status if selected else "unselected",
                "version": "2.1.292" if selected and status == "present" else None, "reason": None}

    items = [item("claude-code", "claude"), item("codex", "codex")]
    return {"schema_version": 1, "owner": inv.ASSESSMENT_JUDGE_OWNER, "observed_at": "2026-12-21T00:00:00+00:00",
            "binding": {"judge": judge}, "items": items, "failures": [],
            "applicability": "applicable" if any(i["selected"] for i in items) else "inapplicable: x"} | changes


@pytest.mark.parametrize(
    ("payload", "expect", "gapped"),
    [
        (_judge_payload("codex"), {"claude-code": "not-observed", "codex": "present"}, []),
        (_judge_payload("claude-code", "missing"), {"claude-code": "absent", "codex": "not-observed"}, []),
        (_judge_payload("claude-code", "inaccessible"), {"claude-code": "blocked", "codex": "not-observed"},
         ["judge:claude-code"]),
        (_judge_payload("claude-code", "unverified"), {"claude-code": "failed", "codex": "not-observed"},
         ["judge:claude-code"]),
        (_judge_payload("none"), {"claude-code": "not-observed", "codex": "not-observed"}, []),
        (_judge_payload("codex", binding={"judge": "claude-code"}), None, None),
    ],
    ids=["present", "missing", "inaccessible", "unverified", "unjudged", "contradiction"],
)
def test_a_judge_cli_applies_only_to_the_run_that_selects_it(payload, expect, gapped):
    """Catches an unselected CLI reported as a requirement and an unidentified one reported as present or absent."""
    text = json.dumps(payload)
    evidence = inv.Evidence("j.json", inv.ASSESSMENT_JUDGE_OWNER, {}, "2026-12-21T00:00:00+00:00", text,
                            hashlib.sha256(text.encode()).hexdigest(), {})
    gaps: list[inv.Gap] = []
    result, subjects = inv.normalize_judge(evidence, gaps)
    if expect is None:
        assert result.failures and not subjects
        return
    assert {s["id"].removeprefix("judge:"): s["installation"]["status"] for s in subjects} == expect
    assert [g.subject for g in gaps] == gapped
    assert [s["id"] for s in subjects if s["applicability"].startswith("applicable")] == [
        f"judge:{tool}" for tool in expect if tool == payload["binding"]["judge"]]
