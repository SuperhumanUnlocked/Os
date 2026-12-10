"""Typed hydration, named failures, and static snapshot identity."""

from __future__ import annotations

import json

import pytest

from os_organism.config.env_registry import CONFIG_FINGERPRINT_ENV
from os_organism.config.errors import (
    ConfigSnapshotMismatchError,
    ConfigSourceError,
    ConfigValidationError,
)
from os_organism.config.loader import load_config


def _valid() -> dict:
    return {
        "paths": {
            "logs_dir": "var/log",
            "data_dir": "var/data",
            "caddy_bin": "EC/caddy/caddy.exe",
            "caddyfile": "EC/caddy/Caddyfile",
            "ui_root": "EC/ui",
        },
        "services": {
            name: {"host": "127.0.0.1", "port": port}
            for name, port in {
                "access": 8100,
                "router": 8000,
                "m2": 8200,
                "workerbee": 8300,
                "caddy": 8080,
            }.items()
        },
        "spark": {
            "endpoint": "http://127.0.0.1:8000",
            "health_defaults": {"backoff_sec": [1, 2], "timeout_sec": 30},
        },
        "ollama": {
            "endpoint": "http://127.0.0.1:11434",
            "health_url": "http://127.0.0.1:11434/api/tags",
        },
        "ui": {"open_browser": True},
    }


def _bundle(tmp_path, value: object) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "runtime.json").write_text(json.dumps(value), encoding="utf-8")


def test_malformed_json_is_a_named_source_error(tmp_path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "runtime.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(ConfigSourceError) as raised:
        load_config(tmp_path)
    assert raised.value.source == "runtime.json"


# One row: every non-object JSON value takes the same `isinstance(dict)` branch.
@pytest.mark.parametrize("value", [[]])
def test_non_object_source_is_a_named_source_error(tmp_path, value) -> None:
    _bundle(tmp_path, value)
    with pytest.raises(ConfigSourceError, match="top-level value"):
        load_config(tmp_path)


def test_non_object_local_override_is_a_named_source_error(tmp_path) -> None:
    _bundle(tmp_path, _valid())
    (tmp_path / "config" / "runtime.local.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ConfigSourceError) as raised:
        load_config(tmp_path)
    assert raised.value.source == "runtime.local.json"


def test_invalid_is_not_replaced_by_a_default(tmp_path) -> None:
    value = _valid()
    value["services"]["m2"]["port"] = "8200"
    _bundle(tmp_path, value)
    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)
    assert raised.value.domain == "mainhost"
    assert any(issue.path == "services.m2.port" for issue in raised.value.issues)
    assert "8200" not in str(raised.value)


def test_missing_required_fact_is_named(tmp_path) -> None:
    value = _valid()
    del value["services"]["m2"]
    _bundle(tmp_path, value)
    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)
    assert any(
        issue.path == "services.m2" and issue.kind == "missing"
        for issue in raised.value.issues
    )


@pytest.mark.parametrize(
    ("section", "unknown_key", "domain", "issue_path"),
    [
        ("paths", "logz_dir", "mainhost", "paths.logz_dir"),
        ("services", "m22", "mainhost", "services.m22"),
        ("spark", "timeuot_ms", "runtime_target", "timeuot_ms"),
        ("ollama", "heath_url", "ollama", "heath_url"),
        ("ui", "open_browzer", "ui", "open_browzer"),
    ],
)
def test_each_admitted_domain_shape_rejects_unknown_fields(
    tmp_path, section, unknown_key, domain, issue_path
) -> None:
    value = _valid()
    value[section][unknown_key] = "synthetic-secret-value"
    _bundle(tmp_path, value)

    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)

    assert raised.value.domain == domain
    assert any(
        issue.path == issue_path and issue.kind == "extra_forbidden"
        for issue in raised.value.issues
    )
    assert "synthetic-secret-value" not in str(raised.value)


def test_nested_service_endpoint_rejects_unknown_field(tmp_path) -> None:
    value = _valid()
    value["services"]["m2"]["prt"] = 9999
    _bundle(tmp_path, value)

    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)

    assert raised.value.domain == "mainhost"
    assert any(
        issue.path == "services.m2.prt" and issue.kind == "extra_forbidden"
        for issue in raised.value.issues
    )
    assert "9999" not in str(raised.value)


def test_unknown_local_override_cannot_silently_preserve_base_value(tmp_path) -> None:
    _bundle(tmp_path, _valid())
    (tmp_path / "config" / "runtime.local.json").write_text(
        json.dumps({"services": {"m2": {"prt": 9999}}}), encoding="utf-8"
    )

    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)

    assert raised.value.domain == "mainhost"
    assert any(issue.path == "services.m2.prt" for issue in raised.value.issues)
    assert "9999" not in str(raised.value)


@pytest.mark.parametrize("domain", ["paths", "services", "spark", "ollama", "ui"])
def test_absent_domain_is_never_silently_materialised(tmp_path, domain) -> None:
    """An absent domain is a named failure, not an empty section.

    `paths` is the one assembly-time consumer: normalization must not default
    it to `{}` and hand hydration five detached "field required" issues in
    place of the single fact that the domain is missing.
    """
    value = _valid()
    del value[domain]
    _bundle(tmp_path, value)

    with pytest.raises((ConfigSourceError, ConfigValidationError)) as raised:
        load_config(tmp_path)

    if domain == "paths":
        assert isinstance(raised.value, ConfigSourceError)
        assert raised.value.source == "assembled"
        assert raised.value.path == "paths"


def test_unknown_assembled_top_level_key_is_rejected(tmp_path) -> None:
    _bundle(tmp_path, _valid())
    (tmp_path / "config" / "runtime.local.json").write_text(
        json.dumps({"servcies": {"m2": {"port": 9999}}}), encoding="utf-8"
    )

    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)

    assert raised.value.domain == "runtime"
    assert any(
        issue.path == "servcies" and issue.kind == "extra_forbidden"
        for issue in raised.value.issues
    )
    assert "9999" not in str(raised.value)


def test_invalid_runtime_target_endpoint_is_named_and_sanitized(tmp_path, monkeypatch) -> None:
    # The invalid value must reach validation: an ambient endpoint override
    # (either layout's name) would replace it before the check runs.
    monkeypatch.delenv("OS_ORGANISM_SPARK_ENDPOINT", raising=False)
    monkeypatch.delenv("GEPETTO_SPARK_ENDPOINT", raising=False)
    value = _valid()
    secret = "synthetic-secret-not-a-url"
    value["spark"]["endpoint"] = secret
    _bundle(tmp_path, value)

    with pytest.raises(ConfigValidationError) as raised:
        load_config(tmp_path)

    assert raised.value.domain == "runtime_target"
    assert raised.value.issues[0].path == "endpoint"
    assert secret not in str(raised.value)


def test_fingerprint_is_deterministic_for_equivalent_json(tmp_path) -> None:
    value = _valid()
    _bundle(tmp_path, value)
    first = load_config(tmp_path).fingerprint
    (tmp_path / "config" / "runtime.json").write_text(
        json.dumps(value, sort_keys=True), encoding="utf-8"
    )
    assert load_config(tmp_path).fingerprint == first


def test_matching_campaign_fingerprint_is_accepted(tmp_path, monkeypatch) -> None:
    _bundle(tmp_path, _valid())
    fingerprint = load_config(tmp_path).fingerprint
    monkeypatch.setenv(CONFIG_FINGERPRINT_ENV, fingerprint)
    assert load_config(tmp_path).fingerprint == fingerprint


def test_snapshot_mismatch_fails_before_config_use(tmp_path, monkeypatch) -> None:
    _bundle(tmp_path, _valid())
    monkeypatch.setenv(CONFIG_FINGERPRINT_ENV, "0" * 64)
    with pytest.raises(ConfigSnapshotMismatchError):
        load_config(tmp_path)
