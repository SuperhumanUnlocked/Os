# ---
# Header_Standard: "V1.4"
# Title: "Bundle Verifier Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_bundle_verify.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Windows-runnable tests for the stdlib-only bundle verifier: sha256 pass/tamper/missing, minimal-SemVer compare (incl. 1.10.0>1.9.0) + malformed, the uv-version gate read from [tool.uv] required-version, and mocked health polling."
# DocID: "da-test-bundle-verify-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
# ---
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from Gepetto.EC.device_agents.deploy.remote import bundle_verify as bv


def _write(path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _make_bundle(root):
    agent, profiles = root / "agent", root / "profiles"
    ha = _write(agent / "app" / "main.py", b"print('hi')\n")
    hp = _write(profiles / "scripts" / "x_start.sh", b"#!/bin/bash\n")
    (agent / "release-manifest.json").write_text(json.dumps({
        "release_id": "agent-1.0.0_profiles-2026.07.11.1",
        "agent": {"version": "1.0.0", "platform": "linux", "target_type": "dgx_spark"},
        "files": [{"path": "app/main.py", "sha256": ha}],
    }), encoding="utf-8")
    (profiles / "profile-manifest.json").write_text(json.dumps({
        "bundle_version": "2026.07.11.1", "min_agent_version": "1.0.0",
        "entries": [], "files": [{"path": "scripts/x_start.sh", "sha256": hp}],
    }), encoding="utf-8")
    return root


# === sha256 verification ===

def test_verify_pass(tmp_path):
    assert bv.verify_bundle(_make_bundle(tmp_path / "b")) == []


def test_verify_detects_tamper(tmp_path):
    b = _make_bundle(tmp_path / "b")
    (b / "agent" / "app" / "main.py").write_bytes(b"tampered\n")
    assert any("sha256 mismatch" in e for e in bv.verify_bundle(b))


def test_verify_detects_missing(tmp_path):
    b = _make_bundle(tmp_path / "b")
    (b / "profiles" / "scripts" / "x_start.sh").unlink()
    assert any("missing file" in e for e in bv.verify_bundle(b))


def test_cli_verify_exit_codes(tmp_path):
    b = _make_bundle(tmp_path / "b")
    assert bv.main(["verify", "--bundle", str(b)]) == 0
    (b / "agent" / "app" / "main.py").write_bytes(b"x")
    assert bv.main(["verify", "--bundle", str(b)]) == 1


# === minimal SemVer ===

def test_version_ten_beats_nine():
    assert bv.version_ge("1.10.0", "1.9.0") is True


def test_version_equal_passes():
    assert bv.version_ge("1.0.0", "1.0.0") is True


def test_version_below_min_rejected():
    assert bv.version_ge("1.8.0", "1.9.0") is False


def test_version_malformed_raises():
    with pytest.raises(ValueError):
        bv.parse_version("1.x.0")


def test_check_version_reads_manifest(tmp_path):
    b = _make_bundle(tmp_path / "b")  # min_agent_version = 1.0.0
    assert bv.check_version(b, "1.10.0") is True
    assert bv.check_version(b, "0.9.0") is False


def test_cli_check_version_exit_codes(tmp_path):
    b = _make_bundle(tmp_path / "b")
    assert bv.main(["check-version", "--bundle", str(b), "--agent-version", "1.0.0"]) == 0
    assert bv.main(["check-version", "--bundle", str(b), "--agent-version", "0.1.0"]) == 1
    assert bv.main(["check-version", "--bundle", str(b), "--agent-version", "bad"]) == 2


# === uv version gate (policy read from pyproject; uv never actually spawned) ===

class _Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_uv(stdout="uv 0.12.5\n", returncode=0, stderr=""):
    def run(argv, **kwargs):
        return _Proc(returncode, stdout, stderr)
    return run


def _pyproject(tmp_path, tool_uv='[tool.uv]\nrequired-version = ">=0.12.2"\n'):
    p = tmp_path / "pyproject.toml"
    p.write_text(
        '[project]\nname = "gepetto-device-agent"\nversion = "0.0.0"\n' + tool_uv,
        encoding="utf-8",
    )
    return p


def _gate(tmp_path, monkeypatch, installed, tool_uv=None, returncode=0):
    kwargs = {} if tool_uv is None else {"tool_uv": tool_uv}
    py = _pyproject(tmp_path, **kwargs)
    monkeypatch.setattr(subprocess, "run", _fake_uv(installed, returncode))
    return bv.main(["check-uv-version", "--pyproject", str(py), "--uv-bin", "/usr/bin/uv"])


# 0.11.9 and 0.12.2 are the pair a string compare gets wrong; 0.12.5 is what
# the device actually reports and what this gate exists to let through.
# Floors below the policy must be rejected regardless of how new they look.
@pytest.mark.parametrize("installed, expected", [
    ("uv 0.11.9\n", 1),
    ("uv 0.11.27\n", 1),
    ("uv 0.11.28\n", 1),
    ("uv 0.11.29\n", 1),   # previous floor, now below policy (BL-132 AP-4)
    ("uv 0.12.2\n", 0),
    ("uv 1.0.0\n", 0),
])
def test_check_uv_version_floor(tmp_path, monkeypatch, capsys, installed, expected):
    assert _gate(tmp_path, monkeypatch, installed) == expected
    if expected:
        assert "below the bundle policy >=0.12.2" in capsys.readouterr().err


def test_check_uv_version_accepts_version_with_build_suffix(tmp_path, monkeypatch):
    assert _gate(tmp_path, monkeypatch, "uv 0.12.5 (a1b2c3d4 2026-08-01)\n") == 0


def test_check_uv_version_policy_file_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", _fake_uv())
    code = bv.main(["check-uv-version",
                    "--pyproject", str(tmp_path / "nope" / "pyproject.toml"),
                    "--uv-bin", "/usr/bin/uv"])
    assert code == 2
    assert "cannot read dependency policy" in capsys.readouterr().err


def test_check_uv_version_policy_key_missing(tmp_path, monkeypatch, capsys):
    assert _gate(tmp_path, monkeypatch, "uv 1.0.0\n", tool_uv="[tool.uv]\npackage = false\n") == 2
    assert "no [tool.uv] required-version" in capsys.readouterr().err


@pytest.mark.parametrize("spec", ['"==0.12.2"', '"<0.13"', '"~=0.12.2"', '">=0.12"'])
def test_check_uv_version_rejects_non_minimum_operator(tmp_path, monkeypatch, capsys, spec):
    tool_uv = "[tool.uv]\nrequired-version = %s\n" % spec
    # Fail-closed even though the installed uv is far above any of these.
    assert _gate(tmp_path, monkeypatch, "uv 1.0.0\n", tool_uv=tool_uv) == 2
    assert "unsupported [tool.uv] required-version" in capsys.readouterr().err


def test_check_uv_version_unreadable_uv_output(tmp_path, monkeypatch, capsys):
    assert _gate(tmp_path, monkeypatch, "not a version line\n") == 2
    assert "unreadable uv --version output" in capsys.readouterr().err


def test_check_uv_version_uv_exits_nonzero(tmp_path, monkeypatch, capsys):
    assert _gate(tmp_path, monkeypatch, "", returncode=127) == 2
    assert "--version failed (exit 127)" in capsys.readouterr().err


def test_read_uv_version_runner_is_injectable():
    assert bv.read_uv_version("/usr/bin/uv", runner=lambda argv: _Proc(0, "uv 0.12.1\n")) == "0.12.1"


def test_read_uv_version_reports_unrunnable_binary():
    def runner(argv):
        raise OSError("Permission denied")

    with pytest.raises(ValueError, match="cannot execute"):
        bv.read_uv_version("/usr/bin/uv", runner=runner)


def test_parse_required_version_reads_the_shipped_policy():
    # The real device-agent pyproject must stay in the form the gate accepts,
    # whatever the floor is bumped to.
    shipped = Path(bv.__file__).resolve().parents[2] / "pyproject.toml"
    minimum = bv.parse_required_version(shipped)
    assert bv.version_ge(minimum, "0.0.0") is True
    assert '">=%s"' % minimum in shipped.read_text(encoding="utf-8")


# === activate.sh holds no version literal ===

def test_activate_sh_delegates_the_uv_gate():
    text = (Path(bv.__file__).parent / "activate.sh").read_text(encoding="utf-8")
    assert "check-uv-version" in text
    assert "--pyproject" in text
    assert "0.12.2" not in text, "activate.sh must read the floor from pyproject, not pin it"


# === activate.sh holds no Python patch literal either (BL-132 AP-4) ===

def _activate_sh() -> str:
    return (Path(bv.__file__).parent / "activate.sh").read_text(encoding="utf-8")


def test_activate_sh_pins_no_python_patch_version():
    """The bundle's .python-version is the only patch truth.

    activate.sh used to carry `uv python install 3.14.6` and `--python 3.14.6`,
    a second copy of the pin that could silently disagree with the project it
    was provisioning. No X.Y.Z literal may appear in the script at all.
    """
    found = re.findall(r"3\.\d+\.\d+", _activate_sh())
    assert found == [], f"activate.sh must carry no Python patch literal, found {found}"


def test_activate_sh_provisions_via_project_discovery_and_managed_python():
    """uv resolves the interpreter from the staged project, not from a flag."""
    text = _activate_sh()
    assert 'python install --project "$STAGED_AGENT"' in text, (
        "activate.sh must let uv discover the pin from the staged project"
    )
    assert "--managed-python" in text, "the staged sync must use uv-managed Python"
    assert "--python " not in text, (
        "an explicit --python request would override the project pin"
    )


# === health polling (mocked opener; zero real I/O) ===

class _FakeResp:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_wait_health_success():
    def opener(url, timeout=5):
        return _FakeResp(200)

    assert bv.wait_health("http://x", timeout=1.0, opener=opener) is True


def test_wait_health_timeout():
    def opener(url, timeout=5):
        raise OSError("connection refused")

    assert bv.wait_health("http://x", timeout=0.0, interval=0.01, opener=opener) is False


# =====================================================================
# Exact membership (BL-050 AP-4 WO-4-B1b)
# =====================================================================

def test_exact_flags_an_unlisted_file(tmp_path):
    """The listed-only walk cannot see an extra file, so without --exact a part
    that gained a stray artefact verifies clean and the device runs something
    the manifest never described."""
    root = _make_bundle(tmp_path)
    (root / "profiles" / "scripts" / "stowaway.sh").write_bytes(b"#!/bin/bash\n")

    assert bv.verify_part(root / "profiles", root / "profiles" / "profile-manifest.json") == []
    errors = bv.verify_part(
        root / "profiles", root / "profiles" / "profile-manifest.json", exact=True,
    )
    assert errors == ["unlisted file: scripts/stowaway.sh"]


def test_exact_names_every_offender(tmp_path):
    root = _make_bundle(tmp_path)
    (root / "profiles" / "a.txt").write_bytes(b"a")
    (root / "profiles" / "specs" / "b.yaml").parent.mkdir(parents=True, exist_ok=True)
    (root / "profiles" / "specs" / "b.yaml").write_bytes(b"b")
    errors = bv.verify_part(
        root / "profiles", root / "profiles" / "profile-manifest.json", exact=True,
    )
    assert errors == ["unlisted file: a.txt", "unlisted file: specs/b.yaml"]


def test_exact_does_not_flag_the_manifest_itself(tmp_path):
    root = _make_bundle(tmp_path)
    assert bv.verify_part(
        root / "profiles", root / "profiles" / "profile-manifest.json", exact=True,
    ) == []


def test_verify_profiles_only_ignores_a_missing_agent_part(tmp_path):
    """A profiles-only bundle has no agent/ at all; verifying it must not go
    looking for one."""
    root = _make_bundle(tmp_path)
    import shutil
    shutil.rmtree(root / "agent")
    assert bv.verify_bundle(root, profiles_only=True) == []


def test_cli_verify_profiles_exit_codes(tmp_path):
    root = _make_bundle(tmp_path)
    assert bv.main(["verify", "--bundle", str(root), "--profiles"]) == 0
    (root / "profiles" / "scripts" / "stowaway.sh").write_bytes(b"x")
    assert bv.main(["verify", "--bundle", str(root), "--profiles"]) == 1


def test_cli_verify_part_exact_flag(tmp_path):
    root = _make_bundle(tmp_path)
    (root / "profiles" / "stowaway").write_bytes(b"x")
    args = ["verify-part", "--dir", str(root / "profiles"),
            "--manifest", str(root / "profiles" / "profile-manifest.json")]
    assert bv.main(args) == 0
    assert bv.main(args + ["--exact"]) == 1


# =====================================================================
# Installed-agent version source
# =====================================================================

def test_installed_agent_version_is_read_from_the_device(tmp_path):
    root = _make_bundle(tmp_path)
    assert bv.installed_agent_version(root / "agent" / "release-manifest.json") == "1.0.0"


@pytest.mark.parametrize("payload,fragment", [
    ({"release_id": "r", "files": []}, "no agent.version"),
    ({"agent": {}}, "no agent.version"),
])
def test_installed_agent_version_refuses_a_manifest_without_one(tmp_path, payload, fragment):
    path = tmp_path / "release-manifest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match=fragment):
        bv.installed_agent_version(path)


def test_installed_agent_version_refuses_a_missing_file(tmp_path):
    with pytest.raises(ValueError, match="cannot read"):
        bv.installed_agent_version(tmp_path / "nope.json")


def test_cli_check_version_against_installed(tmp_path):
    root = _make_bundle(tmp_path)
    installed = str(root / "agent" / "release-manifest.json")
    # profile-manifest min_agent_version is 1.0.0, installed agent is 1.0.0.
    assert bv.main(["check-version", "--bundle", str(root), "--installed", installed]) == 0

    data = json.loads((root / "profiles" / "profile-manifest.json").read_text(encoding="utf-8"))
    data["min_agent_version"] = "1.0.8"
    (root / "profiles" / "profile-manifest.json").write_text(json.dumps(data), encoding="utf-8")
    assert bv.main(["check-version", "--bundle", str(root), "--installed", installed]) == 1


def test_cli_check_version_requires_exactly_one_source(tmp_path):
    root = _make_bundle(tmp_path)
    with pytest.raises(SystemExit):
        bv.main(["check-version", "--bundle", str(root)])
    with pytest.raises(SystemExit):
        bv.main(["check-version", "--bundle", str(root),
                 "--agent-version", "1.0.0", "--installed", "x"])


# =====================================================================
# Activation probes: tri-state by design
# =====================================================================

# resolve_check builds a urllib Request, which validates the URL string before
# any opener is consulted -- so these need a real scheme even though nothing
# ever reaches the network.
_URL = "http://127.0.0.1:9/resolve"


class _Response:
    def __init__(self, body):
        self._body = json.dumps(body).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _opener(body=None, raises=None):
    def open_it(request, timeout=None):
        if raises is not None:
            raise raises
        return _Response(body)
    return open_it


class TestWaitInfoBundle:

    def test_matching_id_passes(self):
        assert bv.wait_info_bundle(
            "u", "abc", timeout=0, opener=_opener({"profile_bundle_id": "abc"}),
        ) == 0

    def test_absent_field_is_unverifiable_not_a_mismatch(self):
        """An agent too old to report the field cannot confirm the flip. Saying
        'wrong' there would roll back a release that is very likely fine."""
        assert bv.wait_info_bundle(
            "u", "abc", timeout=0, opener=_opener({"agent_version": "1.0.7"}),
        ) == bv.EXIT_UNVERIFIABLE

    def test_unreachable_agent_is_unverifiable(self):
        assert bv.wait_info_bundle(
            "u", "abc", timeout=0, opener=_opener(raises=OSError("refused")),
        ) == bv.EXIT_UNVERIFIABLE

    def test_present_but_different_id_is_a_real_mismatch(self):
        assert bv.wait_info_bundle(
            "u", "abc", timeout=0, opener=_opener({"profile_bundle_id": "zzz"}),
        ) == 1


class TestResolveCheck:

    def test_validated_passes(self):
        assert bv.resolve_check(_URL, "p", opener=_opener({"validated": True})) == 0

    def test_not_validated_fails(self):
        assert bv.resolve_check(_URL, "p", opener=_opener({"validated": False})) == 1

    def test_unreachable_is_unverifiable(self):
        assert bv.resolve_check(
            _URL, "p", opener=_opener(raises=OSError("refused")),
        ) == bv.EXIT_UNVERIFIABLE

    def test_non_object_body_is_unverifiable(self):
        assert bv.resolve_check(_URL, "p", opener=_opener([1, 2])) == bv.EXIT_UNVERIFIABLE

    def test_posts_the_profile_id(self):
        seen = {}

        def open_it(request, timeout=None):
            seen["url"] = request.full_url
            seen["body"] = json.loads(request.data.decode("utf-8"))
            seen["method"] = request.get_method()
            return _Response({"validated": True})

        assert bv.resolve_check("http://x/resolve", "vllm-beta", opener=open_it) == 0
        assert seen["method"] == "POST"
        assert seen["body"] == {"profile_id": "vllm-beta", "overrides": {}}
