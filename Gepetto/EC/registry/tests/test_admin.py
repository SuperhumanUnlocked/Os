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

from Gepetto.EC.registry.admin import _format_list, _format_show, main
from Gepetto.EC.registry.models import Device, Profile, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore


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
