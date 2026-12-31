"""Device-side activation, exercised for real.

The script is the deliverable, so these tests run the actual bash rather than a
reimplementation: a fake ``agent_root``/``profiles_root``, recording stubs on
PATH, and a **live stub HTTP agent** so ``bundle_verify.py``'s urllib paths are
the ones under test. Nothing is monkeypatched inside the verifier.

**Why WSL.** activate.sh's contract is symlinks (`[[ -L ]]`, `readlink -f`,
`ln -sfn`, `mv -Tf`) plus `flock`. Git Bash on this host has no `flock` and
silently turns `ln -s` into a copy, so `[[ -L ]]` is false and the whole
current/previous mechanism would be untestable there — worse, it would pass
vacuously. WSL gives real Linux semantics and `python3` 3.12.3, the device's own
version, so what runs here is what runs on the device. Without WSL the module
skips rather than pretending.

Subprocess output is read as raw bytes and decoded explicitly — never
``text=True``, whose newline translation would make a shell trace
machine-dependent.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from os_organism.EC.device_agents.deploy import build

from ._release_fixture import CLIENT_ID, write_release

_TESTS = Path(__file__).resolve().parent
_REMOTE = _TESTS.parent / "deploy" / "remote"
ACTIVATE = _REMOTE / "activate.sh"
DRIVER = _TESTS / "device_sim" / "run_activation.sh"
STUB = _TESTS / "device_sim" / "stub_agent.py"

INSTALLED_AGENT_VERSION = build.AGENT_VERSION
PAYLOAD = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
INSTALLED_RELEASE = f"agent-{INSTALLED_AGENT_VERSION}-{PAYLOAD[:12]}"
IDENTITY = dict(device_id="local", device_name="fixture", client_id=CLIENT_ID, agent_id="fixture")


def _wsl_distro() -> str | None:
    """The WSL distro to run device scripts in, or None if WSL is unusable."""
    if shutil.which("wsl.exe") is None:
        return None
    try:
        probe = subprocess.run(
            ["wsl.exe", "--", "bash", "-c", "command -v flock >/dev/null && echo ok"],
            capture_output=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return "default" if b"ok" in probe.stdout else None


WSL = _wsl_distro()

pytestmark = pytest.mark.skipif(
    WSL is None,
    reason="activate.sh needs Linux semantics (symlinks + flock); no usable WSL here",
)


def _mnt(path: Path) -> str:
    """Windows path -> the /mnt/<drive>/... spelling WSL uses for it."""
    resolved = Path(path).resolve()
    drive = resolved.drive.rstrip(":").lower()
    rest = str(resolved)[len(resolved.drive):].replace("\\", "/").lstrip("/")
    return f"/mnt/{drive}/{rest}"


# ---------------------------------------------------------------- the device


class Device:
    """A fake device layout plus the driver that runs activate.sh over it."""

    def __init__(self, root: Path, release_dir: Path):
        self.root = root
        self.agent_root = root / "agent"
        self.profiles_root = root / "profiles"
        (self.profiles_root / "releases").mkdir(parents=True)

        installed = self.agent_root / "releases" / INSTALLED_RELEASE
        installed.mkdir(parents=True)
        self.installed_manifest = installed / "release-manifest.json"
        self.installed_manifest.write_text(json.dumps({
            "release_id": INSTALLED_RELEASE,
            "agent": {"version": INSTALLED_AGENT_VERSION,
                      "platform": "linux", "target_type": "dgx_spark"},
            "files": [],
            "agent_payload_id": PAYLOAD,
        }), encoding="utf-8")
        # The agent's own dependency policy, which the profiles uv gate reads
        # when a uv is supplied. Not used unless --uv-bin is passed.
        (installed / "pyproject.toml").write_text(
            '[tool.uv]\nrequired-version = ">=0.12.2"\n', encoding="utf-8",
        )

        (self.agent_root / "config").mkdir()
        (self.agent_root / "config/identity.json").write_text(json.dumps(IDENTITY), encoding="utf-8")
        self.bundle = root / "bundle"
        self.full_summary: dict | None = None
        self.make_bundle(release_dir)

    # -- bundle ------------------------------------------------------------
    def make_bundle(self, release_dir: Path, kind="profiles"):
        if self.bundle.exists():
            shutil.rmtree(self.bundle)
        tarball = self.root / "p.tar.gz"
        if tarball.exists():
            tarball.unlink()
        if kind == "full":
            self.full_summary = build.build_bundle(
                "dgx_spark", tarball, profiles_dir=release_dir, client_id=CLIENT_ID,
            )
        else:
            build.build_profiles_bundle(release_dir, CLIENT_ID, tarball)
        self.bundle.mkdir()
        with tarfile.open(tarball, "r:gz") as tar:
            tar.extractall(self.bundle)
        # Only replace Linux observation at its seam, inside the isolated archive copy.
        with (self.bundle / "_window_device.py").open("ab") as out:
            out.write((_TESTS / "device_sim/observation.py").read_bytes())

    @property
    def manifest(self) -> dict:
        return json.loads(
            (self.bundle / "profiles" / "profile-manifest.json").read_text(encoding="utf-8")
        )

    @property
    def bundle_id(self) -> str:
        return self.manifest["profile_bundle_id"]

    @property
    def profile_ids(self) -> list[str]:
        return [e["profile_id"] for e in self.manifest["entries"]]

    # -- run ---------------------------------------------------------------
    def run(self, *, mode="profiles", bundle_id=None, timeout="6", extra=(),
            info="match", resolve=True, use_stub=True) -> dict:
        """Run activate.sh once. Returns the driver's result dict.

        ``info`` is the /info body: "match" for one reporting this bundle,
        "stale" for a different id, "no-field" for an agent too old to report
        it, or an explicit dict.
        """
        wanted = bundle_id or self.bundle_id
        if info == "match":
            info_body = {"agent_version": INSTALLED_AGENT_VERSION,
                         "profile_bundle_id": wanted}
        elif info == "stale":
            info_body = {"agent_version": INSTALLED_AGENT_VERSION,
                         "profile_bundle_id": "0" * 64}
        elif info == "no-field":
            # An agent predating profile_bundle_id (the field arrives in 1.0.8).
            info_body = {"agent_version": "1.0.7"}
        else:
            info_body = info

        release_id = (self.full_summary or {}).get("release_id", "")
        # The simulator derives release_id from the selected live tree.
        payload = self.full_summary["agent_payload_id"] if self.full_summary else PAYLOAD
        target = dict(identity=IDENTITY, version=INSTALLED_AGENT_VERSION, payload=payload,
                      account="fixture", group="fixture")

        (self.root / "spec.json").write_text(json.dumps({
            "mode": mode,
            "bundle_id": wanted,
            "timeout": timeout,
            "extra": list(extra),
            "installed_release": INSTALLED_RELEASE if mode != "full" else "",
            "target": json.dumps(target).encode().hex(),
            "use_stub": "1" if use_stub else "0",
            "release_id": release_id,
            "service": "os-device-agent",
            "stub": {"info": info_body, "resolve_validated": resolve},
        }), encoding="utf-8")

        result = subprocess.run(
            ["wsl.exe", "--", "bash", _mnt(DRIVER),
             _mnt(self.root), _mnt(ACTIVATE), _mnt(STUB)],
            capture_output=True, timeout=300,
        )
        out = self.root / "result.json"
        assert out.is_file(), (
            "driver produced no result\n"
            + result.stdout.decode("utf-8", "replace")
            + result.stderr.decode("utf-8", "replace")
        )
        return json.loads(out.read_text(encoding="utf-8"))


@pytest.fixture
def release(tmp_path) -> Path:
    return write_release(tmp_path / "release")


@pytest.fixture
def device(tmp_path, release) -> Device:
    return Device(tmp_path / "dev", release)


# ==================================================================== syntax


def test_activate_sh_parses():
    assert subprocess.run(
        ["wsl.exe", "--", "bash", "-n", _mnt(ACTIVATE)], capture_output=True,
    ).returncode == 0


# ======================================================== profiles activation


class TestProfilesActivation:

    def test_flips_only_profiles_current_and_touches_no_service(self, device):
        result = device.run()

        assert result["rc"] == 0, result["stderr"]
        assert f"ACTIVATED bundle={device.bundle_id}" in result["stdout"]

        # The whole point of the mode.
        assert result["links"]["profiles_current"] == device.bundle_id
        assert result["links"]["agent_current"] == INSTALLED_RELEASE
        assert result["links"]["agent_previous"] == ""

        # No systemctl, no uv. The recorded trace is the evidence — not the
        # absence of a string in the script.
        assert result["trace"] == []

    def test_resolves_every_profile_the_manifest_claims(self, device):
        result = device.run()
        assert result["rc"] == 0
        assert sorted(result["resolve_calls"]) == sorted(device.profile_ids)

    def test_rerun_is_unchanged(self, device):
        assert device.run()["rc"] == 0
        again = device.run()
        assert again["rc"] == 0
        assert again["stdout"].strip() == "UNCHANGED"
        assert again["trace"] == []
        assert sorted(again["resolve_calls"]) == sorted(device.profile_ids)
        assert device.run(info="stale")["rc"] == 16
        retained = device.profiles_root / "releases" / device.bundle_id / "profile-manifest.json"
        retained.write_text(json.dumps(dict(device.manifest, min_agent_version="1.0.8")), encoding="utf-8")
        assert device.run()["rc"] == 11

    def test_previous_and_prune_across_two_releases(self, device, tmp_path):
        first = device.bundle_id
        assert device.run()["rc"] == 0

        changed = write_release(tmp_path / "release2")
        start = next(changed.glob("*_start.sh"))
        start.write_text(start.read_text(encoding="utf-8") + "# changed\n",
                         encoding="utf-8", newline="\n")
        device.make_bundle(changed)
        second = device.bundle_id
        assert second != first

        result = device.run()
        assert result["rc"] == 0, result["stderr"]
        assert result["links"]["profiles_current"] == second
        assert result["links"]["profiles_previous"] == first
        assert result["profile_releases"] == sorted([first, second])
        assert result["trace"] == []

    def test_prune_drops_a_release_that_is_neither_current_nor_previous(self, device):
        stale = device.profiles_root / "releases" / "stale-release"
        stale.mkdir(parents=True)
        (stale / "x").write_text("x", encoding="utf-8")
        result = device.run()
        assert result["rc"] == 0
        assert "stale-release" not in result["profile_releases"]


# ================================================================== rollback


class TestRollback:

    def test_failed_resolve_rolls_back(self, device, tmp_path):
        first = device.bundle_id
        assert device.run()["rc"] == 0

        changed = write_release(tmp_path / "release2")
        (changed / "vllm-extra.yaml").write_text(
            "profile:\n  id: vllm-extra\n  runtime: vllm\n"
            "exec_template:\n  script_name: vllm_extra_start.sh\n",
            encoding="utf-8", newline="\n")
        (changed / "vllm_extra_start.sh").write_text(
            "#!/usr/bin/env bash\necho x\n", encoding="utf-8", newline="\n")
        device.make_bundle(changed)
        second = device.bundle_id

        result = device.run(resolve={"vllm-extra": False})
        assert result["rc"] == 14, result["stdout"] + result["stderr"]
        assert "ACTIVATION_FAILED_ROLLED_BACK" in result["stdout"]
        assert result["links"]["profiles_current"] == first != second
        assert result["trace"] == []

    def test_stale_info_rolls_back(self, device):
        result = device.run(info="stale", timeout="2")
        assert result["rc"] == 16, result["stdout"]
        assert "ACTIVATION_UNVERIFIED" in result["stdout"]
        assert result["links"]["profiles_current"] == ""

    def test_absent_info_field_is_unverified_not_failed(self, device):
        """An agent too old to report profile_bundle_id cannot confirm the flip.
        That is not evidence the release is bad, so it gets its own code."""
        result = device.run(info="no-field", timeout="2")
        assert result["rc"] == 16, result["stdout"]
        assert "ACTIVATION_UNVERIFIED" in result["stdout"]
        assert result["links"]["profiles_current"] == ""
        assert result["trace"] == []

    def test_unreachable_agent_is_unverified(self, device):
        result = device.run(use_stub=False, timeout="2")
        assert result["rc"] == 16, result["stdout"]
        assert "ACTIVATION_UNVERIFIED" in result["stdout"]

    def test_rollback_restores_the_previous_release_not_just_any(self, device, tmp_path):
        first = device.bundle_id
        assert device.run()["rc"] == 0
        changed = write_release(tmp_path / "release2")
        start = next(changed.glob("*_start.sh"))
        start.write_text(start.read_text(encoding="utf-8") + "# v2\n",
                         encoding="utf-8", newline="\n")
        device.make_bundle(changed)

        result = device.run(info="stale", timeout="2")
        assert result["rc"] == 14
        assert result["links"]["profiles_current"] == first


# ============================================================= exact verify


class TestExactMembership:

    def test_extra_file_in_the_incoming_part_fails_validation(self, device):
        (device.bundle / "profiles" / "scripts" / "stowaway.sh").write_text(
            "#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
        result = device.run()
        assert result["rc"] == 10, result["stdout"]
        assert "VALIDATION_FAILED" in result["stdout"]
        assert result["links"]["profiles_current"] == ""

    def test_extra_file_under_a_staged_release_is_a_conflict(self, device):
        assert device.run()["rc"] == 0
        staged = device.profiles_root / "releases" / device.bundle_id
        (staged / "scripts" / "stowaway.sh").write_text(
            "#!/usr/bin/env bash\n", encoding="utf-8", newline="\n")
        # The exact check runs on both the idempotency short-circuit and the
        # stage-reuse path, so a staged dir that gained a file is refused
        # instead of being silently reused.
        result = device.run()
        assert result["rc"] == 11, result["stdout"]
        assert "INTEGRITY_CONFLICT" in result["stdout"]


# ============================================================ argument fence


class TestArgumentFence:

    def test_release_id_is_refused_in_profiles_mode(self, device):
        result = device.run(extra=("--release-id", INSTALLED_RELEASE))
        assert result["rc"] == 10
        assert "--release-id is not accepted" in result["stderr"]

    def test_unknown_mode_is_refused(self, device):
        result = device.run(mode="halfway")
        assert result["rc"] == 10
        assert "unknown --mode" in result["stderr"]

    def test_min_agent_floor_comes_from_the_installed_agent(self, device):
        """The bundle carries no agent part, so the floor is compared against
        the manifest already on the device."""
        data = json.loads(device.installed_manifest.read_text(encoding="utf-8"))
        data["agent"]["version"] = "1.0.0"
        device.installed_manifest.write_text(json.dumps(data), encoding="utf-8")

        result = device.run()
        assert result["rc"] == 10, result["stdout"]
        assert "VALIDATION_FAILED" in result["stdout"]
        assert result["links"]["profiles_current"] == ""


# ============================================================ full mode (M4)
#
# The full path is NOT the subject of this WO, so it is pinned rather than
# changed: its command trace is frozen here, and any future edit that adds,
# drops or reorders a systemctl/uv call in that path fails this test. The
# expected list is written out literally rather than derived from the script,
# so a wrong change to the script cannot silently rewrite its own expectation.

FULL_MODE_TRACE = [
    "uv --version",                       # the uv gate, before any mutation
    "uv python install --project {staged_agent}",
    "uv sync --project {staged_agent} --locked --managed-python --no-build --no-dev",
    "systemctl stop os-device-agent",
    "systemctl start os-device-agent",
]


class TestFullModeUnchanged:

    @pytest.fixture
    def full_device(self, tmp_path, release):
        device = Device(tmp_path / "devfull", release)
        device.make_bundle(release, kind="full")
        return device

    def test_full_mode_command_trace_is_unchanged(self, full_device):
        result = full_device.run(mode="full")
        assert result["rc"] == 0, result["stdout"] + result["stderr"]
        assert "ACTIVATED release=" in result["stdout"]

        staged = (
            f"{_mnt(full_device.profiles_root.parent)}/agent/releases/"
            f"{full_device.full_summary['release_id']}"
        )
        assert result["trace"] == [
            line.format(staged_agent=staged) for line in FULL_MODE_TRACE
        ]

    @pytest.mark.parametrize("survives", [True, False])
    def test_failed_switch_proves_exit_before_restore(self, device, tmp_path, survives):
        assert device.run()["rc"] == 0
        changed = write_release(tmp_path / "next")
        with next(changed.glob("*_start.sh")).open("ab") as handle:
            handle.write(b"# next\n")
        device.make_bundle(changed, kind="full")
        if survives:
            (device.root / "survivor").touch()
        result = device.run(mode="full", info="stale")
        assert result["rc"] == (15 if survives else 14), result
        assert result["links"]["agent_current"] == (
            device.full_summary["release_id"] if survives else INSTALLED_RELEASE)
        assert result["trace"][-1] == ("systemctl stop os-device-agent" if survives
                                      else "systemctl start os-device-agent")

    def test_same_content_floor_upgrade_and_live_reuse(self, device, release):
        assert device.run()["rc"] == 0
        retained = device.profiles_root / "releases" / device.bundle_id / "profile-manifest.json"
        retained.write_text(json.dumps(dict(device.manifest, min_agent_version="1.0.29")), encoding="utf-8")
        device.make_bundle(release, kind="full")
        first = device.run(mode="full")
        assert first["rc"] == 0, first
        assert json.loads(retained.read_bytes())["min_agent_version"] == build.AGENT_VERSION
        assert device.run(mode="full")["stdout"].strip() == "UNCHANGED"
        wrong = device.run(mode="full", info={"device_id": "foreign"})
        assert wrong["rc"] == 16 and wrong["trace"] == ["uv --version"]

    def test_full_mode_flips_both_symlinks(self, full_device):
        result = full_device.run(mode="full")
        assert result["rc"] == 0
        assert result["links"]["agent_current"] == full_device.full_summary["release_id"]
        assert result["links"]["profiles_current"] == full_device.bundle_id

    def test_full_mode_exit_codes_are_unchanged(self, full_device):
        """A corrupted incoming part still reports VALIDATION_FAILED / 10."""
        victim = next((full_device.bundle / "profiles" / "scripts").glob("*.sh"))
        victim.write_text("#!/usr/bin/env bash\n# tampered\n",
                          encoding="utf-8", newline="\n")
        result = full_device.run(mode="full")
        assert result["rc"] == 10, result["stdout"]
        assert "VALIDATION_FAILED" in result["stdout"]
