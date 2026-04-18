# ---
# Header_Standard: "V1.4"
# Title: "S0 Admin CLI Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_admin.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for admin CLI (BL-032 AP-a2 rewrite): list + show against schema v2."
# DocID: "d4e5f6a7b8c9012345678901234def04"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for S0 Admin CLI — BL-032 AP-a2 rewrite.

Covers only the two surviving subcommands (list + show) against schema v2.
The legacy test-suite for add/export/import/generate-specs was deleted in
this rewrite; those subcommands return in AP-b3/b4/b5 with fresh tests.

Categories:
  1. _format_list                (7)
  2. _format_show                (3)
  3. main() CLI end-to-end       (3)
"""
from datetime import datetime, timezone
from pathlib import Path

import pytest

from Gepetto.EC.registry.admin import (
    SyncResult,
    SyncStatus,
    _apply_sync_results,
    _compute_sync_results,
    _exit_code_for_results,
    _format_list,
    _format_show,
    _resolve_script_dir,
    _scraped_diff,
    main,
)
from Gepetto.EC.registry.models import Device, Profile, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.sync_parser import ProfileMetadata


# =====================================================================
# Fixtures & helpers
# =====================================================================


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_admin.db"


@pytest.fixture
def store(db_path):
    s = RegistryStore(db_path)
    yield s
    s.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _seed_device(
    store: RegistryStore,
    device_id: str = "local2",
    display_name: str = "DGX Spark",
    host: str = "192.168.50.151",
    port: int = 8000,
    type: str = "remote",
) -> None:
    store.add_device(Device(
        device_id=device_id,
        display_name=display_name,
        host=host,
        port=port,
        type=type,
        registered_at=_now(),
    ))


def _seed_profile(
    store: RegistryStore,
    profile_alias: str = "local2.vllm.qwen332b",
    device_id: str = "local2",
    model_alias: str = "qwen332b",
    model_handle: str = "nvidia/Qwen3-32B-NVFP4",
    runtime: str = "vllm",
    display_name: str | None = "Qwen3 32B (NVFP4, Spark)",
    worker_capable: bool = True,
    **kw,
) -> int:
    """Seed a profile. Returns the generated profile_id."""
    return store.add_profile(Profile(
        profile_id=0,
        profile_alias=profile_alias,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=model_handle,
        runtime=runtime,
        registered_at=_now(),
        display_name=display_name,
        worker_capable=worker_capable,
        **kw,
    ))


def _seed_instance(
    store: RegistryStore,
    profile_id: int,
    runtime_status: str = "idle",
    endpoint: str | None = None,
    **kw,
) -> None:
    store.add_instance(RuntimeInstance(
        profile_id=profile_id,
        last_updated=_now(),
        registered_at=_now(),
        endpoint=endpoint,
        runtime_status=runtime_status,
        **kw,
    ))


# =====================================================================
# 1. _format_list
# =====================================================================


class TestFormatList:

    def test_empty_store(self, store):
        """Empty DB yields the sentinel message — no header row."""
        output = _format_list(store)
        assert output == "(no profiles registered)"

    def test_lists_profile_and_instance(self, store):
        """A seeded profile + instance show up with their runtime status."""
        _seed_device(store)
        pid = _seed_profile(store, profile_alias="local2.vllm.qwen332b")
        _seed_instance(store, pid, runtime_status="idle")

        output = _format_list(store)

        assert "PROFILE_ALIAS" in output            # header present
        assert "local2.vllm.qwen332b" in output
        assert "vllm" in output
        assert "local2" in output
        assert "idle" in output

    def test_profile_without_instance(self, store):
        """Profiles without a runtime_instance render STATUS as em-dash."""
        _seed_device(store)
        _seed_profile(store, profile_alias="local2.vllm.qwen332b")
        # no instance

        output = _format_list(store)

        assert "local2.vllm.qwen332b" in output
        # The em-dash is our sentinel for "no instance"
        assert "—" in output

    def test_display_name_fallback_to_model_alias(self, store):
        """display_name=None falls back to model_alias in the table."""
        _seed_device(store)
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            display_name=None,
            model_alias="qwen332b",
        )

        output = _format_list(store)

        # DISPLAY_NAME column contains model_alias, not model_handle
        assert "qwen332b" in output
        assert "nvidia/Qwen3-32B-NVFP4" not in output

    def test_worker_capable_column(self, store):
        """worker_capable is rendered as yes/no."""
        _seed_device(store)
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            worker_capable=True,
        )
        _seed_profile(
            store,
            profile_alias="local2.ollama.qwen2532b",
            model_alias="qwen2532b",
            model_handle="qwen2.5:32b",
            runtime="ollama",
            worker_capable=False,
        )

        output = _format_list(store)

        # Both values must appear somewhere in the table body
        assert "yes" in output
        assert "no" in output

    def test_sort_order_stable_by_alias(self, store):
        """List is sorted by profile_alias (not display_name)."""
        _seed_device(store)
        # Insert in deliberately-reversed alphabetical order
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            display_name="A Priority",
        )
        _seed_profile(
            store,
            profile_alias="local2.ollama.qwen2532b",
            model_alias="qwen2532b",
            model_handle="qwen2.5:32b",
            runtime="ollama",
            display_name="Z Priority",
        )

        output = _format_list(store)
        lines = output.splitlines()
        ollama_idx = next(
            i for i, line in enumerate(lines)
            if "local2.ollama.qwen2532b" in line
        )
        vllm_idx = next(
            i for i, line in enumerate(lines)
            if "local2.vllm.qwen332b" in line
        )
        # alphabetical: ollama < vllm regardless of display_name
        assert ollama_idx < vllm_idx

    def test_total_count_line(self, store):
        """Footer reports profile + device counts."""
        _seed_device(store, device_id="local2")
        _seed_profile(store, profile_alias="local2.vllm.qwen332b")
        _seed_profile(
            store,
            profile_alias="local2.ollama.qwen2532b",
            model_alias="qwen2532b",
            model_handle="qwen2.5:32b",
            runtime="ollama",
        )

        output = _format_list(store)
        assert "Total: 2 profile(s) across 1 device(s)" in output


# =====================================================================
# 2. _format_show
# =====================================================================


class TestFormatShow:

    def test_show_not_found(self, store):
        """Unknown alias yields a clear 'Profile not found' string."""
        _seed_device(store)
        output = _format_show(store, "local2.vllm.does_not_exist")
        assert output.startswith("Profile not found")
        assert "local2.vllm.does_not_exist" in output

    def test_show_all_sections_present(self, store):
        """Complete profile+instance renders all four sections."""
        _seed_device(store)
        pid = _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            display_name="Qwen3 32B (NVFP4, Spark)",
            fc_parser="hermes",
            container_image="vllm:26.03.post1-py3",
            port=8001,
            max_tokens_default=32768,
            context_allowed_json="[2048, 32768]",
            capabilities_json='{"tools": true}',
            quirks_json='{"slow_response_time_sec": 15}',
        )
        _seed_instance(
            store,
            pid,
            runtime_status="idle",
            endpoint="http://192.168.50.151:8001",
            container_name="vllm_qwen32b",
            runtime_version="0.15.1",
        )

        output = _format_show(store, "local2.vllm.qwen332b")

        # Section 1: Identity
        assert "Identity:" in output
        assert "qwen332b" in output
        assert "nvidia/Qwen3-32B-NVFP4" in output
        # Section 2: Device
        assert "Device:" in output
        assert "DGX Spark" in output
        assert "192.168.50.151" in output
        # Section 3: Runtime Instance
        assert "Runtime Instance:" in output
        assert "idle" in output
        assert "http://192.168.50.151:8001" in output
        # Section 4: Technical Config
        assert "Technical Config:" in output
        assert "hermes" in output
        assert "32768" in output
        assert "vllm:26.03.post1-py3" in output

    def test_show_no_instance(self, store):
        """Profile without instance surfaces the sentinel message."""
        _seed_device(store)
        _seed_profile(store, profile_alias="local2.vllm.qwen332b")

        output = _format_show(store, "local2.vllm.qwen332b")

        assert "(no runtime instance registered)" in output
        # Identity & Device sections still rendered
        assert "Identity:" in output
        assert "Device:" in output
        # Technical Config still rendered (profile-level fields)
        assert "Technical Config:" in output


# =====================================================================
# 3. main() CLI end-to-end
# =====================================================================


class TestMainCLI:

    def test_main_list_returns_zero(self, db_path, capsys):
        """`main(["list"])` returns 0 and emits the header row."""
        # Pre-create an empty store so CLI doesn't need to bootstrap one.
        s = RegistryStore(db_path)
        s.close()

        rc = main(["--db", str(db_path), "list"])
        assert rc == 0

        captured = capsys.readouterr()
        assert "(no profiles registered)" in captured.out

    def test_main_show_returns_zero_on_found(self, db_path, capsys):
        """`main(["show", <alias>])` returns 0 when the profile exists."""
        s = RegistryStore(db_path)
        _seed_device(s)
        _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        s.close()

        rc = main(["--db", str(db_path), "show", "local2.vllm.qwen332b"])
        assert rc == 0

        captured = capsys.readouterr()
        assert "local2.vllm.qwen332b" in captured.out
        assert "Identity:" in captured.out

    def test_main_show_returns_one_on_not_found(self, db_path, capsys):
        """`main(["show", <missing>])` returns 1 and prints the error line."""
        s = RegistryStore(db_path)
        s.close()

        rc = main(["--db", str(db_path), "show", "local2.vllm.missing"])
        assert rc == 1

        captured = capsys.readouterr()
        assert "Profile not found" in captured.out


# =====================================================================
# sync-profiles — helpers (BL-032 AP-b3)
# =====================================================================


@pytest.fixture
def script_dir(tmp_path):
    """Empty profiles directory.

    Parent name MUST be 'profiles' so is_profile_script() recognizes
    *_start.sh files inside as profile scripts (per spec §1.1).
    """
    d = tmp_path / "profiles"
    d.mkdir()
    return d


def _write_script(
    target_dir: Path,
    name: str,
    *,
    profile_alias: str = "local2.vllm.qwen332b",
    device_id: str = "local2",
    model_alias: str = "qwen332b",
    model_handle: str = "nvidia/Qwen3-32B-NVFP4",
    runtime: str = "vllm",
    container_image: str = "nvcr.io/nvidia/vllm:26.03.post1-py3",
    port: int = 8001,
    body_model: str | None = None,
    body_port: int | None = None,
    skip_block: bool = False,
    raw_block: str | None = None,
    body: str | None = None,
) -> Path:
    """Write a mock profile script.

    Body MODEL=/PORT= default to header values (consistent script).
    Override body_model/body_port to create header/body mismatch fixtures.
    Use raw_block for malformed YAML / missing fields.
    """
    body_m = body_model if body_model is not None else model_handle
    body_p = body_port if body_port is not None else port

    if raw_block is not None:
        block_text = raw_block
    elif skip_block:
        block_text = ""
    else:
        block_text = (
            "# ┌─ GEPETTO PROFILE METADATA ─\n"
            f"# profile_alias: {profile_alias}\n"
            f"# device_id: {device_id}\n"
            f"# model_alias: {model_alias}\n"
            f"# model_handle: {model_handle}\n"
            f"# runtime: {runtime}\n"
            f"# container_image: {container_image}\n"
            f"# port: {port}\n"
            "# └──\n"
        )

    if body is None:
        body_text = (
            f'MODEL="{body_m}"\n'
            f'PORT={body_p}\n'
        )
    else:
        body_text = body

    path = target_dir / name
    path.write_text(
        f"#!/bin/bash\n{block_text}\n{body_text}",
        encoding="utf-8",
    )
    return path


def _make_meta(**overrides) -> ProfileMetadata:
    """Build a ProfileMetadata with sane defaults; override per-test."""
    defaults = dict(
        profile_alias="local2.vllm.qwen332b",
        device_id="local2",
        model_alias="qwen332b",
        model_handle="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm",
        container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
        port=8001,
    )
    defaults.update(overrides)
    return ProfileMetadata(**defaults)


# =====================================================================
# C. Pure utilities (_scraped_diff, _exit_code_for_results,
#    _resolve_script_dir)
# =====================================================================


class TestScrapedDiff:

    def test_no_diff_returns_empty(self, store):
        _seed_device(store)
        pid = _seed_profile(
            store,
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        prof = store.get_profile_by_id(pid)
        assert _scraped_diff(_make_meta(), prof) == {}

    def test_container_image_drift(self, store):
        _seed_device(store)
        pid = _seed_profile(
            store,
            container_image="nvcr.io/nvidia/vllm:26.02-py3",
            port=8001,
        )
        prof = store.get_profile_by_id(pid)
        diff = _scraped_diff(
            _make_meta(container_image="nvcr.io/nvidia/vllm:26.03.post1-py3"),
            prof,
        )
        assert diff == {
            "container_image": (
                "nvcr.io/nvidia/vllm:26.02-py3",
                "nvcr.io/nvidia/vllm:26.03.post1-py3",
            )
        }


class TestExitCode:

    def test_dry_run_no_fail_is_zero(self):
        results = [
            SyncResult(SyncStatus.UPDATED, "a.b.c", "x.sh", "drift"),
            SyncResult(SyncStatus.NEW, "a.b.d", "y.sh", "new"),
            SyncResult(SyncStatus.UNCHANGED, "a.b.e", "z.sh", "-"),
        ]
        assert _exit_code_for_results(results, verify_mode=False) == 0

    def test_dry_run_with_fail_is_one(self):
        results = [
            SyncResult(SyncStatus.UNCHANGED, "a.b.c", "x.sh", "-"),
            SyncResult(
                SyncStatus.FAIL, None, "broken.sh", "yaml",
                error_code="yaml_parse_error",
            ),
        ]
        assert _exit_code_for_results(results, verify_mode=False) == 1

    def test_verify_mode_unchanged_only_is_zero(self):
        results = [SyncResult(SyncStatus.UNCHANGED, "a.b.c", "x.sh", "-")]
        assert _exit_code_for_results(results, verify_mode=True) == 0

    def test_verify_mode_any_drift_is_one(self):
        results = [
            SyncResult(SyncStatus.UNCHANGED, "a.b.c", "x.sh", "-"),
            SyncResult(SyncStatus.UPDATED, "a.b.d", "y.sh", "drift"),
        ]
        assert _exit_code_for_results(results, verify_mode=True) == 1


class TestResolveScriptDir:

    def test_override_takes_precedence(self, tmp_path):
        """Override returns the override path even for known device_id."""
        d = tmp_path / "custom"
        d.mkdir()
        assert _resolve_script_dir("local2", override=d) == d

    def test_unknown_device_without_override_raises(self):
        with pytest.raises(ValueError, match="No default script-dir"):
            _resolve_script_dir("unknown_dev")

    def test_nonexistent_path_raises(self, tmp_path):
        bad = tmp_path / "does_not_exist"
        with pytest.raises(FileNotFoundError):
            _resolve_script_dir("local2", override=bad)


# =====================================================================
# A. _compute_sync_results — happy paths
# =====================================================================


class TestComputeSyncResults:

    def test_all_unchanged(self, store, script_dir):
        """Two scripts + matching DB profiles, scraped fields identical."""
        _seed_device(store)
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            profile_alias="local2.vllm.qwen332b",
            model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        _write_script(
            script_dir, "vllm_qwen14b_start.sh",
            profile_alias="local2.vllm.qwen314b",
            model_alias="qwen314b",
            model_handle="Qwen/Qwen3-14B",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8002,
        )
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen314b",
            model_alias="qwen314b",
            model_handle="Qwen/Qwen3-14B",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8002,
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 2
        assert all(r.status == SyncStatus.UNCHANGED for r in results)

    def test_updated_container_image_drift(self, store, script_dir):
        _seed_device(store)
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            container_image="nvcr.io/nvidia/vllm:26.04-py3",
            port=8001,
        )
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.UPDATED
        assert results[0].diff == {
            "container_image": (
                "nvcr.io/nvidia/vllm:26.03.post1-py3",
                "nvcr.io/nvidia/vllm:26.04-py3",
            )
        }

    def test_updated_port_drift(self, store, script_dir):
        _seed_device(store)
        _write_script(script_dir, "vllm_qwen32b_start.sh", port=8005)
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.UPDATED
        assert "port" in results[0].diff
        assert results[0].diff["port"] == (8001, 8005)

    def test_updated_multiple_fields(self, store, script_dir):
        _seed_device(store)
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            container_image="nvcr.io/nvidia/vllm:26.04-py3",
            port=8005,
        )
        _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.UPDATED
        assert set(results[0].diff.keys()) == {"container_image", "port"}

    def test_new_script_without_db_profile(self, store, script_dir):
        """NEW: script exists, no matching DB profile. MVP = report only."""
        _seed_device(store)
        _write_script(script_dir, "vllm_qwen32b_start.sh")
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.NEW
        assert results[0].profile_alias == "local2.vllm.qwen332b"
        assert "admin add-profile" in results[0].detail

    def test_db_only_profile_without_script(self, store, script_dir):
        """DB_ONLY: profile in DB, no script in dir."""
        _seed_device(store)
        _seed_profile(
            store,
            profile_alias="local2.vllm.deprecated",
            model_alias="deprecated",
            model_handle="legacy/model",
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.DB_ONLY
        assert results[0].profile_alias == "local2.vllm.deprecated"
        assert results[0].script_name is None

    def test_ollama_db_excluded_from_db_only(self, store, script_dir):
        """Ollama profiles must NOT appear as DB_ONLY (they have no scripts)."""
        _seed_device(store)
        _seed_profile(
            store,
            profile_alias="local2.ollama.qwen2532b",
            model_alias="qwen2532b",
            model_handle="qwen2.5:32b",
            runtime="ollama",
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert results == []

    def test_helper_script_silently_skipped(self, store, script_dir):
        """install_*.sh and *_stop.sh are not profile scripts. Silent."""
        _seed_device(store)
        (script_dir / "install_profiles.sh").write_text("#!/bin/bash\necho hi\n")
        (script_dir / "vllm_stop.sh").write_text("#!/bin/bash\necho stop\n")
        results = _compute_sync_results(script_dir, "local2", store)
        assert results == []


# =====================================================================
# B. _compute_sync_results — failure paths
# =====================================================================


class TestComputeSyncResultsFailures:

    def test_fail_yaml_parse_error(self, store, script_dir):
        _seed_device(store)
        bad_block = (
            "# ┌─ GEPETTO PROFILE METADATA ─\n"
            "# profile_alias: local2.vllm.broken\n"
            "# bad_yaml: [unclosed\n"
            "# └──\n"
        )
        _write_script(script_dir, "vllm_broken_start.sh", raw_block=bad_block)
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.FAIL
        assert results[0].error_code == "yaml_parse_error"

    def test_fail_body_header_mismatch_port(self, store, script_dir):
        """Header port=8001 but body PORT=8002 → FAIL per spec §7 #2."""
        _seed_device(store)
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            port=8001,
            body_port=8002,
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.FAIL
        assert results[0].error_code == "body_header_mismatch:port"

    def test_fail_missing_field(self, store, script_dir):
        _seed_device(store)
        bad_block = (
            "# ┌─ GEPETTO PROFILE METADATA ─\n"
            "# profile_alias: local2.vllm.qwen332b\n"
            "# device_id: local2\n"
            "# model_alias: qwen332b\n"
            "# model_handle: nvidia/Qwen3-32B-NVFP4\n"
            "# runtime: vllm\n"
            "# container_image: vllm:26.03\n"
            "# └──\n"
        )
        _write_script(script_dir, "vllm_qwen32b_start.sh", raw_block=bad_block)
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.FAIL
        assert results[0].error_code == "missing_field:port"

    def test_fail_device_id_mismatch(self, store, script_dir):
        """Script declares device_id=local1 in a local2-scoped sync → FAIL."""
        _seed_device(store)
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            profile_alias="local1.vllm.qwen332b",
            device_id="local1",
        )
        results = _compute_sync_results(script_dir, "local2", store)
        assert len(results) == 1
        assert results[0].status == SyncStatus.FAIL
        assert results[0].error_code == "device_id_mismatch"
        assert "local1" in results[0].detail

    def test_fail_missing_block_silent_in_dry_run_fails_in_verify(
        self, store, script_dir,
    ):
        """*_start.sh without block: silent in dry-run, FAIL in verify-all."""
        _seed_device(store)
        _write_script(script_dir, "vllm_qwen32b_start.sh", skip_block=True)

        results_dry = _compute_sync_results(
            script_dir, "local2", store, verify_mode=False,
        )
        assert results_dry == []

        results_verify = _compute_sync_results(
            script_dir, "local2", store, verify_mode=True,
        )
        assert len(results_verify) == 1
        assert results_verify[0].status == SyncStatus.FAIL
        assert results_verify[0].error_code == "missing_profile_block"


# =====================================================================
# D. _apply_sync_results — write path
# =====================================================================


class TestApplySyncResults:

    def test_apply_writes_only_updated(self, store):
        """Only UPDATED rows trigger UPDATE; other statuses ignored."""
        _seed_device(store)
        pid_drift = _seed_profile(
            store,
            profile_alias="local2.vllm.drift",
            model_alias="drift",
            container_image="vllm:26.02-py3",
            port=8001,
        )
        pid_stable = _seed_profile(
            store,
            profile_alias="local2.vllm.stable",
            model_alias="stable",
            container_image="vllm:26.03-py3",
            port=8002,
        )
        results = [
            SyncResult(
                status=SyncStatus.UPDATED,
                profile_alias="local2.vllm.drift",
                script_name="vllm_drift_start.sh",
                detail="container_image drift",
                diff={"container_image": ("vllm:26.02-py3", "vllm:26.04-py3")},
            ),
            SyncResult(
                status=SyncStatus.UNCHANGED,
                profile_alias="local2.vllm.stable",
                script_name="vllm_stable_start.sh",
                detail="-",
            ),
            SyncResult(
                status=SyncStatus.NEW,
                profile_alias="local2.vllm.notexisting",
                script_name="vllm_notexisting_start.sh",
                detail="hint",
            ),
            SyncResult(
                status=SyncStatus.FAIL,
                profile_alias=None,
                script_name="broken.sh",
                detail="yaml",
                error_code="yaml_parse_error",
            ),
        ]
        summary = _apply_sync_results(store, results)

        # Drift profile updated.
        prof_drift = store.get_profile_by_id(pid_drift)
        assert prof_drift.container_image == "vllm:26.04-py3"
        # Stable profile not touched.
        prof_stable = store.get_profile_by_id(pid_stable)
        assert prof_stable.container_image == "vllm:26.03-py3"
        # Summary correct.
        assert summary["written"] == 1
        assert summary["skipped_race"] == []
        assert summary["errors"] == []

    def test_apply_writes_diff_fields_only(self, store):
        """Apply sets ONLY the fields in diff (+ last_synced_at).

        Authored fields (display_name) and untouched scraped fields
        (port, model_handle) must remain pristine.
        """
        _seed_device(store)
        pid = _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            container_image="vllm:26.02-py3",
            port=8001,
            display_name="Curated Display Name",  # authored
        )
        result = SyncResult(
            status=SyncStatus.UPDATED,
            profile_alias="local2.vllm.qwen332b",
            script_name="vllm_qwen32b_start.sh",
            detail="container_image drift",
            diff={"container_image": ("vllm:26.02-py3", "vllm:26.03-py3")},
        )
        _apply_sync_results(store, [result])
        prof = store.get_profile_by_id(pid)
        # Diff field updated.
        assert prof.container_image == "vllm:26.03-py3"
        # Untouched scraped fields preserved.
        assert prof.port == 8001
        assert prof.model_handle == "nvidia/Qwen3-32B-NVFP4"
        # Authored field absolutely preserved.
        assert prof.display_name == "Curated Display Name"

    def test_apply_sets_last_synced_at(self, store):
        """last_synced_at is set to a fresh UTC ISO timestamp."""
        _seed_device(store)
        pid = _seed_profile(
            store,
            profile_alias="local2.vllm.qwen332b",
            container_image="vllm:26.02-py3",
            last_synced_at=None,
        )
        assert store.get_profile_by_id(pid).last_synced_at is None

        result = SyncResult(
            status=SyncStatus.UPDATED,
            profile_alias="local2.vllm.qwen332b",
            script_name="vllm_qwen32b_start.sh",
            detail="drift",
            diff={"container_image": ("vllm:26.02-py3", "vllm:26.03-py3")},
        )
        before = datetime.now(timezone.utc)
        _apply_sync_results(store, [result])
        after = datetime.now(timezone.utc)

        prof = store.get_profile_by_id(pid)
        assert prof.last_synced_at is not None
        ts = datetime.fromisoformat(prof.last_synced_at)
        assert before <= ts <= after

    def test_apply_skipped_race(self, store):
        """Profile vanished between compute and apply → skipped_race."""
        _seed_device(store)
        # No profile seeded — result references a vanished one.
        result = SyncResult(
            status=SyncStatus.UPDATED,
            profile_alias="local2.vllm.vanished",
            script_name="vllm_vanished_start.sh",
            detail="drift",
            diff={"container_image": ("a", "b")},
        )
        summary = _apply_sync_results(store, [result])
        assert summary["written"] == 0
        assert summary["skipped_race"] == ["local2.vllm.vanished"]
        assert summary["errors"] == []

    def test_apply_returns_summary_dict_shape(self, store):
        """Empty input still returns the expected three-key shape."""
        summary = _apply_sync_results(store, [])
        assert summary == {"written": 0, "skipped_race": [], "errors": []}


# =====================================================================
# E. main() CLI integration for sync-profiles
# =====================================================================


class TestSyncProfilesCLI:

    def test_main_sync_profiles_device_dry_run_unchanged(
        self, db_path, script_dir, capsys,
    ):
        """`--device` + matching script/DB → exit 0, output shows UNCHANGED."""
        s = RegistryStore(db_path)
        _seed_device(s)
        _seed_profile(
            s,
            profile_alias="local2.vllm.qwen332b",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        s.close()
        _write_script(script_dir, "vllm_qwen32b_start.sh")

        rc = main([
            "--db", str(db_path),
            "sync-profiles",
            "--device", "local2",
            "--script-dir", str(script_dir),
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "UNCHANGED" in out
        assert "Mode: dry-run" in out
        assert "Exit code: 0" in out

    def test_main_sync_profiles_device_apply_writes_drift(
        self, db_path, script_dir, capsys,
    ):
        """`--device --apply` with drift → DB updated, output shows 'Wrote 1'."""
        s = RegistryStore(db_path)
        _seed_device(s)
        pid = _seed_profile(
            s,
            profile_alias="local2.vllm.qwen332b",
            container_image="nvcr.io/nvidia/vllm:26.02-py3",  # OLD
            port=8001,
        )
        s.close()
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",  # NEW
        )

        rc = main([
            "--db", str(db_path),
            "sync-profiles",
            "--device", "local2",
            "--script-dir", str(script_dir),
            "--apply",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Wrote 1" in out
        assert "Mode: apply" in out

        # Verify the DB was actually written.
        s2 = RegistryStore(db_path)
        prof = s2.get_profile_by_id(pid)
        s2.close()
        assert prof.container_image == "nvcr.io/nvidia/vllm:26.03.post1-py3"

    def test_main_sync_profiles_verify_all_clean_exits_zero(
        self, db_path, script_dir, monkeypatch, capsys,
    ):
        """`--verify-all` with no drift → exit 0; no Action items section."""
        monkeypatch.setattr(
            "Gepetto.EC.registry.admin._DEVICE_DEFAULT_SCRIPT_DIRS",
            {"local2": script_dir},
        )
        s = RegistryStore(db_path)
        _seed_device(s)
        s.close()

        rc = main([
            "--db", str(db_path),
            "sync-profiles", "--verify-all",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Mode: verify-all" in out
        # Action items section is suppressed in verify-all by design.
        assert "Action items:" not in out

    def test_main_sync_profiles_verify_all_drift_exits_one(
        self, db_path, script_dir, monkeypatch, capsys,
    ):
        """`--verify-all` with script/DB drift → exit 1."""
        monkeypatch.setattr(
            "Gepetto.EC.registry.admin._DEVICE_DEFAULT_SCRIPT_DIRS",
            {"local2": script_dir},
        )
        s = RegistryStore(db_path)
        _seed_device(s)
        _seed_profile(
            s,
            profile_alias="local2.vllm.qwen332b",
            container_image="nvcr.io/nvidia/vllm:26.02-py3",
            port=8001,
        )
        s.close()
        _write_script(
            script_dir, "vllm_qwen32b_start.sh",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
        )

        rc = main([
            "--db", str(db_path),
            "sync-profiles", "--verify-all",
        ])
        assert rc == 1
        out = capsys.readouterr().out
        assert "UPDATED" in out
        assert "Mode: verify-all" in out

    def test_main_sync_profiles_verify_all_rejects_apply(
        self, db_path, capsys,
    ):
        """`--verify-all --apply` → exit 2 with error message on stderr."""
        s = RegistryStore(db_path)
        s.close()
        rc = main([
            "--db", str(db_path),
            "sync-profiles", "--verify-all", "--apply",
        ])
        assert rc == 2
        captured = capsys.readouterr()
        assert "exclusive" in captured.err.lower()
        assert "--apply" in captured.err

    def test_main_sync_profiles_no_scope_fails_argparse(self, db_path):
        """`sync-profiles` without scope flag → argparse SystemExit(2)."""
        s = RegistryStore(db_path)
        s.close()
        with pytest.raises(SystemExit) as exc_info:
            main(["--db", str(db_path), "sync-profiles"])
        assert exc_info.value.code == 2


# =====================================================================
# F. add-profile CLI (BL-032 AP-b4)
# =====================================================================


class TestAddProfile:

    def test_add_profile_minimal(self, db_path, capsys):
        """Only --model-handle required; alias decomposes to identity fields."""
        s = RegistryStore(db_path)
        _seed_device(s)
        s.close()
        rc = main([
            "--db", str(db_path),
            "add-profile", "local2.vllm.qwen332b",
            "--model-handle", "nvidia/Qwen3-32B-NVFP4",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Added profile" in out

        s2 = RegistryStore(db_path)
        prof = s2.get_profile_by_alias("local2.vllm.qwen332b")
        s2.close()
        assert prof is not None
        assert prof.model_handle == "nvidia/Qwen3-32B-NVFP4"
        assert prof.device_id == "local2"
        assert prof.runtime == "vllm"
        assert prof.model_alias == "qwen332b"
        assert prof.worker_capable is False        # default
        assert prof.container_image is None        # scraped, not set by add
        assert prof.port is None
        assert prof.display_name is None

    def test_add_profile_with_authored_options(self, db_path, capsys):
        s = RegistryStore(db_path)
        _seed_device(s)
        s.close()
        rc = main([
            "--db", str(db_path),
            "add-profile", "local2.vllm.qwen332b",
            "--model-handle", "nvidia/Qwen3-32B-NVFP4",
            "--display-name", "Qwen3 32B (NVFP4)",
            "--worker-capable",
            "--max-tokens-default", "32768",
            "--fc-parser", "hermes",
        ])
        assert rc == 0

        s2 = RegistryStore(db_path)
        prof = s2.get_profile_by_alias("local2.vllm.qwen332b")
        s2.close()
        assert prof.display_name == "Qwen3 32B (NVFP4)"
        assert prof.worker_capable is True
        assert prof.max_tokens_default == 32768
        assert prof.fc_parser == "hermes"

    def test_add_profile_alias_collision(self, db_path, capsys):
        """Adding an alias that already exists → IntegrityError → exit 1."""
        s = RegistryStore(db_path)
        _seed_device(s)
        _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        s.close()
        rc = main([
            "--db", str(db_path),
            "add-profile", "local2.vllm.qwen332b",
            "--model-handle", "nvidia/Qwen3-32B-NVFP4",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "Error" in err

    def test_add_profile_invalid_alias_format(self, db_path, capsys):
        """2-segment alias → caught by admin pre-check → exit 1."""
        s = RegistryStore(db_path)
        _seed_device(s)
        s.close()
        rc = main([
            "--db", str(db_path),
            "add-profile", "local2.qwen332b",
            "--model-handle", "nvidia/Qwen3-32B",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "invalid" in err.lower() and "profile_alias" in err.lower()

    def test_add_profile_unknown_device(self, db_path, capsys):
        """FK check: device derived from alias must exist in DB."""
        s = RegistryStore(db_path)
        # NO _seed_device — 'local2' does not exist.
        s.close()
        rc = main([
            "--db", str(db_path),
            "add-profile", "local2.vllm.qwen332b",
            "--model-handle", "nvidia/Qwen3-32B",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "device" in err.lower()


# =====================================================================
# G. update-profile CLI (BL-032 AP-b4)
# =====================================================================


class TestUpdateProfile:

    def test_update_profile_authored_field(self, db_path, capsys):
        s = RegistryStore(db_path)
        _seed_device(s)
        pid = _seed_profile(
            s, profile_alias="local2.vllm.qwen332b",
            display_name="Old Name",
        )
        s.close()
        rc = main([
            "--db", str(db_path),
            "update-profile", "local2.vllm.qwen332b",
            "--display-name", "New Name",
        ])
        assert rc == 0

        s2 = RegistryStore(db_path)
        prof = s2.get_profile_by_id(pid)
        s2.close()
        assert prof.display_name == "New Name"

    def test_update_profile_multiple_authored(self, db_path, capsys):
        s = RegistryStore(db_path)
        _seed_device(s)
        pid = _seed_profile(
            s, profile_alias="local2.vllm.qwen332b",
            worker_capable=False,
        )
        s.close()
        rc = main([
            "--db", str(db_path),
            "update-profile", "local2.vllm.qwen332b",
            "--worker-capable",
            "--max-tokens-default", "32768",
            "--fc-parser", "hermes",
        ])
        assert rc == 0

        s2 = RegistryStore(db_path)
        prof = s2.get_profile_by_id(pid)
        s2.close()
        assert prof.worker_capable is True
        assert prof.max_tokens_default == 32768
        assert prof.fc_parser == "hermes"

    def test_update_profile_scraped_field_rejected_with_clear_pointer(
        self, db_path, capsys,
    ):
        """--model-handle update → explicit error pointing to sync-profiles."""
        s = RegistryStore(db_path)
        _seed_device(s)
        _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        s.close()
        rc = main([
            "--db", str(db_path),
            "update-profile", "local2.vllm.qwen332b",
            "--model-handle", "evil/handle",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "scraped" in err.lower()
        assert "sync-profiles" in err
        assert "model_handle" in err

    def test_update_profile_unknown_alias(self, db_path, capsys):
        s = RegistryStore(db_path)
        _seed_device(s)
        s.close()
        rc = main([
            "--db", str(db_path),
            "update-profile", "local2.vllm.nonexistent",
            "--display-name", "X",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "not found" in err.lower()

    def test_update_profile_no_fields_errors(self, db_path, capsys):
        """Calling update-profile without any --<field> flag → explicit error."""
        s = RegistryStore(db_path)
        _seed_device(s)
        _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        s.close()
        rc = main([
            "--db", str(db_path),
            "update-profile", "local2.vllm.qwen332b",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "no fields" in err.lower()


# =====================================================================
# H. delete-profile CLI (BL-032 AP-b4)
# =====================================================================


class TestDeleteProfile:

    def test_delete_profile_no_instance(self, db_path, capsys):
        """Profile without runtime_instance → deletes cleanly."""
        s = RegistryStore(db_path)
        _seed_device(s)
        pid = _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        s.close()
        rc = main([
            "--db", str(db_path),
            "delete-profile", "local2.vllm.qwen332b",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Deleted profile" in out

        s2 = RegistryStore(db_path)
        assert s2.get_profile_by_id(pid) is None
        s2.close()

    def test_delete_profile_blocked_by_instance(self, db_path, capsys):
        """Profile with runtime_instance, no --force → refused."""
        s = RegistryStore(db_path)
        _seed_device(s)
        pid = _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        _seed_instance(s, pid, runtime_status="idle")
        s.close()
        rc = main([
            "--db", str(db_path),
            "delete-profile", "local2.vllm.qwen332b",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "runtime_instance" in err.lower()
        assert "--force" in err

        # Profile still in DB.
        s2 = RegistryStore(db_path)
        assert s2.get_profile_by_id(pid) is not None
        s2.close()

    def test_delete_profile_force_cascades_with_visibility(
        self, db_path, capsys,
    ):
        """--force cascades AND reports the cascade explicitly (no silent magic)."""
        s = RegistryStore(db_path)
        _seed_device(s)
        pid = _seed_profile(s, profile_alias="local2.vllm.qwen332b")
        _seed_instance(s, pid, runtime_status="idle")
        s.close()
        rc = main([
            "--db", str(db_path),
            "delete-profile", "local2.vllm.qwen332b",
            "--force",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        # Visibility: cascade reported, not silent.
        assert "Cascading delete" in out
        assert "runtime_instance" in out.lower()
        assert "Deleted profile" in out

        # Both gone.
        s2 = RegistryStore(db_path)
        assert s2.get_profile_by_id(pid) is None
        assert s2.get_instance(pid) is None
        s2.close()

    def test_delete_profile_unknown_alias(self, db_path, capsys):
        s = RegistryStore(db_path)
        s.close()
        rc = main([
            "--db", str(db_path),
            "delete-profile", "local2.vllm.nonexistent",
        ])
        assert rc == 1
        err = capsys.readouterr().err
        assert "not found" in err.lower()
