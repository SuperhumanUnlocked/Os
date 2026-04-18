# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Profile Script Sync Parser Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_sync_parser.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for sync_parser (BL-032 AP-b2): block parsing, header validation, body contracts (MODEL=, PORT=), header/body consistency. Covers all SyncError codes from PROFILE_METADATA_SPEC v1.2 §10."
# DocID: "ab12cd34ef5678901234567890abcdef"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for sync_parser (BL-032 AP-b2).

Test clusters mirror the spec §10 Error Matrix. Each error code from the
matrix gets at least one positive trigger test. Cross-cluster invariants
(operator-friendly error semantics, stable codes) are baked into the
assertions.

Real-world fixtures (the actual Spark scripts produced in AP-b1) are in
TestRealWorldScripts and skip when the Spark repo is not present.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.EC.registry.sync_parser import (
    ProfileMetadata,
    SyncError,
    is_profile_script,
    parse_profile_script,
)


# =====================================================================
# Fixtures & helpers
# =====================================================================


_VALID_FIELDS: dict[str, object] = {
    "profile_alias": "local2.vllm.qwen332b",
    "device_id": "local2",
    "model_alias": "qwen332b",
    "model_handle": "nvidia/Qwen3-32B-NVFP4",
    "runtime": "vllm",
    "container_image": "nvcr.io/nvidia/vllm:26.03.post1-py3",
    "port": 8001,
}


def _build_block(fields: dict[str, object]) -> str:
    """Serialize a fields dict as a canonical metadata block."""
    lines = ["# ┌─ GEPETTO PROFILE METADATA ─"]
    for k, v in fields.items():
        lines.append(f"# {k}: {v}")
    lines.append("# └──")
    return "\n".join(lines)


def _build_script(
    fields: dict[str, object] | None = None,
    body_model: str = '"nvidia/Qwen3-32B-NVFP4"',
    body_port: str = "8001",
    extra_block: bool = False,
    omit_block: bool = False,
) -> str:
    """Assemble a full fake script: shebang, banner, block, body."""
    if fields is None:
        fields = dict(_VALID_FIELDS)
    parts = [
        "#!/bin/bash",
        "# ============================================================================",
        "# fake start-script for testing",
        "# ============================================================================",
        "",
    ]
    if not omit_block:
        parts.append(_build_block(fields))
        if extra_block:
            parts.append("")
            parts.append(_build_block(fields))
        parts.append("")
    parts.extend([
        "source ~/.config/gepetto/secrets.env",
        "",
        f"MODEL={body_model}",
        f"PORT={body_port}",
        "",
        "echo done",
    ])
    return "\n".join(parts)


@pytest.fixture
def make_script(tmp_path):
    """Returns a callable that writes script content under a profiles/ dir."""
    def _write(content: str, name: str = "vllm_qwen32b_start.sh") -> Path:
        profiles_dir = tmp_path / "profiles"
        profiles_dir.mkdir(exist_ok=True)
        p = profiles_dir / name
        p.write_text(content, encoding="utf-8")
        return p
    return _write


# =====================================================================
# 1. Happy path
# =====================================================================


class TestHappyPath:
    def test_vllm_canonical(self, make_script):
        p = make_script(_build_script())
        meta = parse_profile_script(p)
        assert isinstance(meta, ProfileMetadata)
        assert meta.profile_alias == "local2.vllm.qwen332b"
        assert meta.device_id == "local2"
        assert meta.model_alias == "qwen332b"
        assert meta.model_handle == "nvidia/Qwen3-32B-NVFP4"
        assert meta.runtime == "vllm"
        assert meta.container_image == "nvcr.io/nvidia/vllm:26.03.post1-py3"
        assert meta.port == 8001
        assert meta.notes is None
        assert meta.last_updated is None
        assert meta.generated_from_s0 is False

    def test_with_quant_suffix_alias(self, make_script):
        fields = dict(
            _VALID_FIELDS,
            profile_alias="local2.vllm.qwen38b.fp8",
            model_alias="qwen38b",
            model_handle="nvidia/Qwen3-8B-FP8",
        )
        content = _build_script(fields, body_model='"nvidia/Qwen3-8B-FP8"')
        p = make_script(content, name="vllm_qwen8b_fp8_start.sh")
        meta = parse_profile_script(p)
        assert meta.profile_alias == "local2.vllm.qwen38b.fp8"
        assert meta.model_alias == "qwen38b"

    def test_immutable_dto(self, make_script):
        p = make_script(_build_script())
        meta = parse_profile_script(p)
        with pytest.raises(Exception):
            meta.port = 9999  # type: ignore[misc]


# =====================================================================
# 2. is_profile_script utility
# =====================================================================


class TestIsProfileScript:
    def test_start_under_profiles(self, tmp_path):
        p = tmp_path / "profiles" / "vllm_foo_start.sh"
        assert is_profile_script(p) is True

    def test_helper_under_profiles(self, tmp_path):
        assert is_profile_script(tmp_path / "profiles" / "vllm_stop.sh") is False
        assert is_profile_script(tmp_path / "profiles" / "trt_stop.sh") is False
        assert is_profile_script(tmp_path / "profiles" / "install_profiles.sh") is False

    def test_start_outside_profiles(self, tmp_path):
        assert is_profile_script(tmp_path / "other" / "vllm_foo_start.sh") is False

    def test_arbitrary_sh_under_profiles(self, tmp_path):
        assert is_profile_script(tmp_path / "profiles" / "random.sh") is False


# =====================================================================
# 3. Block existence & duplicates
# =====================================================================


class TestBlockExistence:
    def test_no_block_returns_none(self, make_script):
        content = _build_script(omit_block=True)
        p = make_script(content)
        assert parse_profile_script(p) is None

    def test_helper_no_block_returns_none(self, make_script):
        content = "#!/bin/bash\necho stop\n"
        p = make_script(content, name="vllm_stop.sh")
        assert parse_profile_script(p) is None

    def test_duplicate_block_raises(self, make_script):
        p = make_script(_build_script(extra_block=True))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "duplicate_block"
        assert exc.value.script_path == p


# =====================================================================
# 4. YAML parse errors
# =====================================================================


class TestYAMLErrors:
    def test_invalid_yaml_syntax(self, make_script):
        # Unclosed quote inside the block
        content = "\n".join([
            "#!/bin/bash",
            "",
            "# ┌─ GEPETTO PROFILE METADATA ─",
            '# profile_alias: "unclosed',
            "# └──",
            "",
            "source x",
            'MODEL="foo"',
            "PORT=8001",
        ])
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "yaml_parse_error"

    def test_yaml_not_a_mapping(self, make_script):
        # Block contains a YAML list, not a mapping
        content = "\n".join([
            "#!/bin/bash",
            "",
            "# ┌─ GEPETTO PROFILE METADATA ─",
            "# - item1",
            "# - item2",
            "# └──",
            "",
            'MODEL="foo"',
            "PORT=8001",
        ])
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "yaml_parse_error"


# =====================================================================
# 5. Mandatory field missing
# =====================================================================


class TestMandatoryFields:
    @pytest.mark.parametrize("missing_field", [
        "profile_alias", "device_id", "model_alias", "model_handle",
        "runtime", "container_image", "port",
    ])
    def test_missing_field(self, make_script, missing_field):
        fields = dict(_VALID_FIELDS)
        del fields[missing_field]
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == f"missing_field:{missing_field}"


# =====================================================================
# 6. Field regex / type / range violations
# =====================================================================


class TestFieldInvalid:
    def test_bad_profile_alias_uppercase(self, make_script):
        fields = dict(_VALID_FIELDS, profile_alias="LOCAL2.vllm.qwen332b")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:profile_alias"

    def test_bad_profile_alias_too_few_parts(self, make_script):
        fields = dict(_VALID_FIELDS, profile_alias="local2.vllm")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:profile_alias"

    def test_bad_device_id_segment(self, make_script):
        # Hyphen invalid in segment regex; alias kept valid to isolate segment check
        fields = dict(_VALID_FIELDS, device_id="local-2")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        # Note: alias-segment-mismatch would also catch this, but field regex
        # validation runs first → field_invalid:device_id
        assert exc.value.code == "field_invalid:device_id"

    def test_bad_model_alias_segment(self, make_script):
        # Underscore invalid in segment regex
        fields = dict(_VALID_FIELDS, model_alias="qwen3_32b")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:model_alias"

    def test_invalid_runtime(self, make_script):
        # Use an alias whose segment 2 also says cudaengine to bypass alias-segment-mismatch
        fields = dict(
            _VALID_FIELDS,
            profile_alias="local2.cudaengine.qwen332b",
            runtime="cudaengine",
        )
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:runtime"

    def test_port_out_of_range(self, make_script):
        fields = dict(_VALID_FIELDS, port=80)
        p = make_script(_build_script(fields, body_port="80"))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:port"

    def test_port_not_integer(self, make_script):
        fields = dict(_VALID_FIELDS, port="not-a-number")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:port"

    def test_port_bool_rejected(self, make_script):
        # YAML 'true' becomes Python True (which is int subclass) - must reject
        fields = dict(_VALID_FIELDS, port=True)
        p = make_script(_build_script(fields, body_port="1"))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "field_invalid:port"


# =====================================================================
# 7. Alias segment mismatch
# =====================================================================


class TestAliasSegmentMismatch:
    def test_device_id_mismatch(self, make_script):
        fields = dict(_VALID_FIELDS, device_id="local1")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "alias_segment_mismatch:device_id"
        assert exc.value.detail["alias_segment"] == "local2"
        assert exc.value.detail["field_value"] == "local1"

    def test_runtime_mismatch(self, make_script):
        fields = dict(_VALID_FIELDS, runtime="trt")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "alias_segment_mismatch:runtime"

    def test_model_alias_mismatch(self, make_script):
        fields = dict(_VALID_FIELDS, model_alias="otheralias")
        p = make_script(_build_script(fields))
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "alias_segment_mismatch:model_alias"


# =====================================================================
# 8. MODEL= body contract (spec §5)
# =====================================================================


class TestModelBodyContract:
    def test_missing(self, make_script):
        # Strip the MODEL= line manually
        content = _build_script()
        content = "\n".join(
            line for line in content.split("\n") if not line.startswith("MODEL=")
        )
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_missing"

    def test_leading_whitespace_invalid(self, make_script):
        content = _build_script()
        content = content.replace(
            'MODEL="nvidia/Qwen3-32B-NVFP4"',
            '  MODEL="nvidia/Qwen3-32B-NVFP4"',
        )
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        # Critical: finder catches the indented form → invalid (NOT missing)
        assert exc.value.code == "model_body_invalid"

    def test_export_prefix_invalid(self, make_script):
        content = _build_script()
        content = content.replace('MODEL="nvidia/', 'export MODEL="nvidia/')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_invalid"

    def test_declare_prefix_invalid(self, make_script):
        content = _build_script()
        content = content.replace('MODEL="nvidia/', 'declare MODEL="nvidia/')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_invalid"

    def test_variable_expansion_invalid(self, make_script):
        content = _build_script(body_model='"foo-${BAR}"')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_invalid"

    def test_command_substitution_invalid(self, make_script):
        content = _build_script(body_model='"$(echo foo)"')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_invalid"

    def test_backtick_invalid(self, make_script):
        content = _build_script(body_model='"`hostname`"')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_invalid"

    def test_trailing_junk_invalid(self, make_script):
        content = _build_script(body_model='"foo" && echo done')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "model_body_invalid"

    def test_trailing_comment_ok(self, make_script):
        # spec §5.4: trailing comment permitted
        content = _build_script(
            body_model='"nvidia/Qwen3-32B-NVFP4"  # the model'
        )
        p = make_script(content)
        meta = parse_profile_script(p)
        assert meta.model_handle == "nvidia/Qwen3-32B-NVFP4"

    def test_unquoted_with_comment_ok(self, make_script):
        # Unquoted form with comment (Gemini's example)
        fields = dict(
            _VALID_FIELDS,
            profile_alias="local2.ollama.dsr132b",
            device_id="local2",
            runtime="ollama",
            model_alias="dsr132b",
            model_handle="deepseek-r1:32b",
        )
        content = _build_script(fields, body_model="deepseek-r1:32b # my comment")
        p = make_script(content, name="ollama_dsr132b_start.sh")
        meta = parse_profile_script(p)
        assert meta.model_handle == "deepseek-r1:32b"

    def test_single_quoted_ok(self, make_script):
        fields = dict(
            _VALID_FIELDS,
            profile_alias="local2.ollama.qwen2572b",
            device_id="local2",
            runtime="ollama",
            model_alias="qwen2572b",
            model_handle="qwen2.5:72b-instruct",
        )
        content = _build_script(fields, body_model="'qwen2.5:72b-instruct'")
        p = make_script(content, name="ollama_qwen2572b_start.sh")
        meta = parse_profile_script(p)
        assert meta.model_handle == "qwen2.5:72b-instruct"


# =====================================================================
# 9. PORT= body contract (spec §6)
# =====================================================================


class TestPortBodyContract:
    def test_missing(self, make_script):
        content = _build_script()
        content = "\n".join(
            line for line in content.split("\n") if not line.startswith("PORT=")
        )
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "port_body_missing"

    def test_export_prefix_invalid(self, make_script):
        content = _build_script()
        content = content.replace("PORT=8001", "export PORT=8001")
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "port_body_invalid"

    def test_non_numeric_invalid(self, make_script):
        content = _build_script(body_port="not-a-number")
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "port_body_invalid"

    def test_out_of_range_high(self, make_script):
        # Header port valid, body port out-of-range high.
        # Triggers body_header_mismatch:port first (since header=8001, body=99999)
        # To test port_body_invalid via range, need header == body == out-of-range.
        # But header validation runs first and rejects out-of-range header.
        # → port_body_invalid via range is only reachable if header validation
        #   somehow accepts out-of-range, which it doesn't.
        # Range-check on body is therefore defense-in-depth, not directly testable
        # in isolation. Skip — covered by non_numeric_invalid above.
        pytest.skip(
            "Body PORT range-check is unreachable while header range-check is strict"
        )


# =====================================================================
# 10. Duplicate body assignments
# =====================================================================


class TestDuplicateBodyAssignments:
    def test_duplicate_model(self, make_script):
        content = _build_script() + '\nMODEL="another"\n'
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "duplicate_body_assignment:MODEL"

    def test_duplicate_port(self, make_script):
        content = _build_script() + "\nPORT=9000\n"
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "duplicate_body_assignment:PORT"


# =====================================================================
# 11. Body-header mismatch (spec §7)
# =====================================================================


class TestBodyHeaderMismatch:
    def test_model_handle_mismatch(self, make_script):
        content = _build_script(body_model='"different/model"')
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "body_header_mismatch:model_handle"
        assert exc.value.detail["header"] == "nvidia/Qwen3-32B-NVFP4"
        assert exc.value.detail["body"] == "different/model"

    def test_port_mismatch(self, make_script):
        content = _build_script(body_port="9999")
        p = make_script(content)
        with pytest.raises(SyncError) as exc:
            parse_profile_script(p)
        assert exc.value.code == "body_header_mismatch:port"
        assert exc.value.detail["header"] == 8001
        assert exc.value.detail["body"] == 9999


# =====================================================================
# 12. Optional & unknown fields (spec §4 + §10 #14)
# =====================================================================


class TestOptionalAndUnknownFields:
    def test_unknown_field_ignored(self, make_script):
        fields = dict(_VALID_FIELDS, future_extension_field="hello")
        p = make_script(_build_script(fields))
        meta = parse_profile_script(p)
        assert meta.profile_alias == "local2.vllm.qwen332b"

    def test_optional_fields_populated(self, make_script):
        fields = dict(
            _VALID_FIELDS,
            notes="An operator note",
            last_updated="2026-04-18",
            generated_from_s0=False,
        )
        p = make_script(_build_script(fields))
        meta = parse_profile_script(p)
        assert meta.notes == "An operator note"
        assert meta.last_updated == "2026-04-18"
        assert meta.generated_from_s0 is False


# =====================================================================
# 13. Real-world fixtures (live Spark scripts from AP-b1)
# =====================================================================


_SPARK_PROFILES = Path(__file__).resolve().parent.parent.parent.parent.parent / "Spark" / "profiles"


class TestRealWorldScripts:
    """Integration smoke tests against the actual Spark scripts.

    Skipped when the Spark repo is not at the expected path. Locks the
    AP-b1 deliverable: the 16 hand-edited scripts must parse cleanly.
    """

    @pytest.mark.skipif(
        not _SPARK_PROFILES.exists(),
        reason="Spark profiles repo not present at expected path",
    )
    def test_vllm_qwen32b(self):
        meta = parse_profile_script(_SPARK_PROFILES / "vllm_qwen32b_start.sh")
        assert meta is not None
        assert meta.profile_alias == "local2.vllm.qwen332b"
        assert meta.model_handle == "nvidia/Qwen3-32B-NVFP4"
        assert meta.runtime == "vllm"
        assert meta.port == 8001

    @pytest.mark.skipif(
        not _SPARK_PROFILES.exists(),
        reason="Spark profiles repo not present at expected path",
    )
    def test_trt_qwen32b(self):
        meta = parse_profile_script(_SPARK_PROFILES / "trt_qwen32b_start.sh")
        assert meta is not None
        assert meta.profile_alias == "local2.trt.qwen332b"
        assert meta.runtime == "trt"
        assert meta.port == 8002

    @pytest.mark.skipif(
        not _SPARK_PROFILES.exists(),
        reason="Spark profiles repo not present at expected path",
    )
    def test_helper_returns_none(self):
        result = parse_profile_script(_SPARK_PROFILES / "vllm_stop.sh")
        assert result is None

    @pytest.mark.skipif(
        not _SPARK_PROFILES.exists(),
        reason="Spark profiles repo not present at expected path",
    )
    def test_all_16_profile_scripts_parse(self):
        """End-to-end: every *_start.sh under Spark/profiles produces
        a valid ProfileMetadata. Locks AP-b1 deliverable."""
        scripts = sorted(_SPARK_PROFILES.glob("*_start.sh"))
        assert len(scripts) == 16, f"Expected 16 start-scripts, found {len(scripts)}"
        for script in scripts:
            meta = parse_profile_script(script)
            assert meta is not None, f"{script.name} parsed as None"
            # Each header must be a valid Anlage A alias
            assert meta.profile_alias.startswith("local2."), \
                f"{script.name}: alias '{meta.profile_alias}' not under local2"
