# ---
# Header_Standard: "V1.4"
# Title: "Resilience Policy Loader Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_resilience_policy.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the resilience policy loader, hardcoded fallback, and resilience-policy-check CLI (BL-054 AP-1a)."
# DocID: "a1b2c3d4e5f67890123456789abc1009"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for ``Gepetto.persistence.resilience_policy`` + the CLI command
``resilience-policy-check``.

Covers:
  - the shipped YAML loads as source=file with no faults
  - missing / unreadable / invalid-YAML / validation-error all engage the
    hardcoded fallback with the matching fault and source=fallback
  - the fallback passes the SAME validation path (it IS a ResiliencePolicy)
    and is fail-closed for every class except ok + missing_empty
  - boot is tri-state (true/false/conditional)
  - the CLI exits 0 on a clean file load and 3 when the fallback engages
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from Gepetto.persistence.cli import main
from Gepetto.persistence.resilience_policy import (
    DEFAULT_FAIL_CLOSED_POLICY,
    BootDecision,
    PolicyLoadFault,
    PolicyValidationError,
    ResiliencePolicy,
    load_resilience_policy,
    parse_policy,
)


def _valid_raw() -> dict:
    """A full, valid ``resilience_policy`` section (mirrors the shipped YAML)."""
    classes = [
        ("ok", True, False, False),
        ("missing_empty", True, False, False),
        ("file_header_corruption", False, False, True),
        ("schema_drift", "conditional", True, False),
        ("cross_db_fk_inconsistency", "conditional", True, False),
        ("data_drift", "conditional", True, False),
        ("semantic_validation_unavailable", "conditional", True, False),
        ("non_authoritative_db", False, False, True),
    ]
    return {
        "policy_version": 1,
        "severity_gradient": {
            name: {"boot": boot, "degraded": deg, "fail_closed": fc}
            for (name, boot, deg, fc) in classes
        },
        "circuit_breaker": {
            "max_attempts": 3,
            "window_minutes": 30,
            "stabilization_minutes": 10,
        },
        "classification_vocabulary": {
            "table_classes": ["durable-curated", "transient-runtime"],
            "column_classes": [
                "seedable-public",
                "seedable-local",
                "secret-never-seed",
                "runtime-never-seed",
            ],
        },
    }


def _write_policy(path: Path, raw: dict) -> Path:
    path.write_text(
        yaml.safe_dump({"resilience_policy": raw}), encoding="utf-8"
    )
    return path


# Shipped YAML + clean file load


class TestFileLoad:
    def test_shipped_policy_loads_clean(self):
        # Default path = the canonical MK policy. Must load as a file.
        result = load_resilience_policy()
        assert result.source == "file"
        assert result.faults == ()
        assert result.policy.policy_version == 1

    def test_shipped_policy_covers_all_classes(self):
        result = load_resilience_policy()
        gradient = result.policy.severity_gradient
        for name in (
            "ok", "missing_empty", "file_header_corruption", "schema_drift",
            "cross_db_fk_inconsistency", "data_drift", "non_authoritative_db",
        ):
            assert name in gradient

    def test_written_policy_roundtrip(self, tmp_path):
        path = _write_policy(tmp_path / "resilience_policy.yaml", _valid_raw())
        result = load_resilience_policy(path)
        assert result.source == "file"
        assert result.policy.circuit_breaker.max_attempts == 3
        assert result.policy.classification_vocabulary.table_classes == (
            "durable-curated",
            "transient-runtime",
        )


# Boot tri-state


class TestBootTriState:
    def test_boot_values(self):
        policy = parse_policy(_valid_raw())
        g = policy.severity_gradient
        assert g["ok"].boot is BootDecision.YES
        assert g["file_header_corruption"].boot is BootDecision.NO
        assert g["schema_drift"].boot is BootDecision.CONDITIONAL

    def test_invalid_boot_rejected(self):
        raw = _valid_raw()
        raw["severity_gradient"]["ok"]["boot"] = "maybe"
        with pytest.raises(PolicyValidationError):
            parse_policy(raw)


# Fallback: each fault path + shared validation


class TestFallback:
    def test_missing_file(self, tmp_path):
        result = load_resilience_policy(tmp_path / "nope.yaml")
        assert result.source == "fallback"
        assert result.faults == (PolicyLoadFault.MISSING_FILE,)
        assert result.policy is DEFAULT_FAIL_CLOSED_POLICY

    def test_unreadable_path(self, tmp_path):
        # A directory exists but cannot be read as text -> UNREADABLE.
        result = load_resilience_policy(tmp_path)
        assert result.source == "fallback"
        assert result.faults == (PolicyLoadFault.UNREADABLE,)

    def test_invalid_yaml(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("resilience_policy: : ::\n  - [", encoding="utf-8")
        result = load_resilience_policy(bad)
        assert result.source == "fallback"
        assert result.faults == (PolicyLoadFault.INVALID_YAML,)

    def test_missing_top_level_key(self, tmp_path):
        p = tmp_path / "p.yaml"
        p.write_text(yaml.safe_dump({"something_else": {}}), encoding="utf-8")
        result = load_resilience_policy(p)
        assert result.source == "fallback"
        assert result.faults == (PolicyLoadFault.VALIDATION_ERROR,)

    def test_missing_required_class(self, tmp_path):
        raw = _valid_raw()
        del raw["severity_gradient"]["data_drift"]
        p = _write_policy(tmp_path / "p.yaml", raw)
        result = load_resilience_policy(p)
        assert result.source == "fallback"
        assert result.faults == (PolicyLoadFault.VALIDATION_ERROR,)


class TestFallbackPolicyShape:
    def test_fallback_is_valid_policy(self):
        # Built through the same parse path; it IS a ResiliencePolicy.
        assert isinstance(DEFAULT_FAIL_CLOSED_POLICY, ResiliencePolicy)

    def test_fallback_only_ok_and_missing_boot(self):
        g = DEFAULT_FAIL_CLOSED_POLICY.severity_gradient
        booting = {
            name for name, rule in g.items()
            if rule.boot is BootDecision.YES
        }
        assert booting == {"ok", "missing_empty"}

    def test_fallback_others_fail_closed(self):
        g = DEFAULT_FAIL_CLOSED_POLICY.severity_gradient
        for name, rule in g.items():
            if name in ("ok", "missing_empty"):
                continue
            assert rule.fail_closed is True
            assert rule.boot is BootDecision.NO


# Validation rejects malformed circuit breaker / vocabulary


class TestValidation:
    def test_bool_rejected_as_int(self):
        raw = _valid_raw()
        raw["circuit_breaker"]["max_attempts"] = True
        with pytest.raises(PolicyValidationError):
            parse_policy(raw)

    def test_missing_circuit_breaker(self):
        raw = _valid_raw()
        del raw["circuit_breaker"]
        with pytest.raises(PolicyValidationError):
            parse_policy(raw)

    def test_vocabulary_must_be_strings(self):
        raw = _valid_raw()
        raw["classification_vocabulary"]["table_classes"] = [1, 2]
        with pytest.raises(PolicyValidationError):
            parse_policy(raw)


# CLI: exit-code contract (0 clean file, 3 fallback)


class TestCli:
    def test_clean_file_exits_zero(self, capsys):
        rc = main(["resilience-policy-check"])
        out, _ = capsys.readouterr()
        assert rc == 0
        assert "source: file" in out
        assert "fallback: false" in out

    def test_fallback_exits_three(self, tmp_path, capsys):
        rc = main(
            ["resilience-policy-check", "--policy-path", str(tmp_path / "x.yaml")]
        )
        out, _ = capsys.readouterr()
        assert rc == 3
        assert "source: fallback" in out
        assert "missing_file" in out
        assert "version: builtin-safe-default" in out


# === BL-149 AP-3: a duplicate key takes the fallback, it does not raise ===

def test_duplicate_key_engages_the_fallback_and_never_raises(tmp_path):
    """Owner semantics: fail closed, never raise. The docstring contract holds.

    This loader runs at bootstrap before M2 is up, so a raise here is a dead
    immune system rather than a loud one. Strictness must reach it as an
    ordinary INVALID_YAML fault and nothing more.
    """
    p = tmp_path / "resilience_policy.yaml"
    p.write_text(
        "resilience_policy:\n"
        "  policy_version: 1\n"
        "  policy_version: 2\n",
        encoding="utf-8",
    )

    result = load_resilience_policy(p)  # must not raise

    assert result.source == "fallback"
    assert result.faults == (PolicyLoadFault.INVALID_YAML,)
    assert result.policy == DEFAULT_FAIL_CLOSED_POLICY


def test_duplicate_key_that_drops_a_whole_section_still_never_raises(tmp_path):
    """The case that used to bypass the fallback entirely.

    A duplicated section key discarded the first block silently, so the policy
    arrived one field short without ever being treated as a load failure.
    """
    p = tmp_path / "resilience_policy.yaml"
    p.write_text(
        "resilience_policy:\n"
        "  policy_version: 1\n"
        "  classes:\n"
        "    ok: boot\n"
        "resilience_policy:\n"
        "  policy_version: 1\n",
        encoding="utf-8",
    )

    result = load_resilience_policy(p)  # must not raise

    assert result.source == "fallback"
    assert result.faults == (PolicyLoadFault.INVALID_YAML,)
    assert result.policy == DEFAULT_FAIL_CLOSED_POLICY


def test_a_clean_policy_file_is_unaffected(tmp_path):
    """Strictness changes nothing for a file without duplicates."""
    path = _write_policy(tmp_path / "resilience_policy.yaml", _valid_raw())

    result = load_resilience_policy(path)

    assert result.source == "file"
    assert result.faults == ()
