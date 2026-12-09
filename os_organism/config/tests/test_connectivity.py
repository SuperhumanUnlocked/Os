from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.config.errors import RuntimeEndpointProjectionError
from os_organism.config.models import (
    MainHostConfig,
    MainHostServices,
    NetworkContext,
    RuntimeCapability,
    RuntimeTarget,
    RuntimeTargetConfig,
)


def _target(endpoint: str = "http://remote.example:8000") -> RuntimeTargetConfig:
    return RuntimeTargetConfig(
        endpoint=endpoint,
        health_defaults={"backoff_sec": [1, 2], "timeout_sec": 30},
    )


@pytest.mark.tier_b
def test_agent_projection_carries_neutral_semantics() -> None:
    projection = _target().agent

    assert projection.target is RuntimeTarget.DEFAULT
    assert projection.capability is RuntimeCapability.AGENT_CONTROL
    assert projection.network_context is NetworkContext.MAINHOST
    assert projection.endpoint == "http://remote.example:8000"


def test_projection_changes_only_address_and_preserves_authority_endpoint() -> None:
    projection = _target().project(
        RuntimeCapability.HEAVY_INFERENCE,
        "https://127.0.0.1:8002/health?ready=1",
    )

    assert projection.endpoint == "https://remote.example:8002/health?ready=1"


def test_invalid_authority_endpoint_is_a_named_sanitized_failure() -> None:
    secret = "not-a-url-secret"
    with pytest.raises(RuntimeEndpointProjectionError) as raised:
        _target().project(RuntimeCapability.HEAVY_INFERENCE, secret)

    assert raised.value.capability == "heavy.inference"
    assert secret not in str(raised.value)


RETIRED_CONNECTIVITY_TOKENS = (
    "OS_ORGANISM_SPARK_HOST",
    "spark.host",
    "spark.agent_port",
    "spark.timeout_ms",
    "SparkConfig",
)

ADMITTED_ROOTS = (
    ("os_organism", "config"),
    ("os_organism", "EC", "bootstrap"),
    ("os_organism", "EC", "router"),
    ("os_organism", "M2"),
    ("os_organism", "EC", "workerbee"),
)

SCANNED_SUFFIXES = frozenset({".py", ".json", ".yaml", ".yml"})


def _scanned_files(root: Path, *, include_tests: bool):
    for parts in ADMITTED_ROOTS:
        for path in root.joinpath(*parts).rglob("*"):
            if path.suffix not in SCANNED_SUFFIXES or path.name == "FACT_SHEET.md":
                continue
            if ("tests" in path.parts) is not include_tests:
                continue
            yield path


def _retired_hits(root: Path, *, include_tests: bool) -> list[str]:
    hits: list[str] = []
    for path in _scanned_files(root, include_tests=include_tests):
        text = path.read_text(encoding="utf-8-sig")
        for token in RETIRED_CONNECTIVITY_TOKENS:
            if token in text:
                hits.append(f"{path.relative_to(root).as_posix()}: {token}")
    return hits


def test_retired_connectivity_truth_cannot_return_to_production() -> None:
    root = Path(__file__).resolve().parents[3]
    assert _retired_hits(root, include_tests=False) == []


def _services(host: str) -> dict[str, dict[str, object]]:
    return {
        name: {"host": host, "port": port}
        for name, port in {
            "access": 8100, "router": 8000, "m2": 8200,
            "workerbee": 8300, "caddy": 8080,
        }.items()
    }


def test_direct_model_validation_keeps_the_control_surface_local() -> None:
    """BL-160: the rule is the model's own, not a loader predicate."""
    services = _services("10.4.4.4")
    with pytest.raises(ValueError) as raised:
        MainHostServices.model_validate(services)
    failures = {
        ".".join(str(part) for part in error["loc"]): error["type"]
        for error in raised.value.errors()
    }
    assert failures == {"router.host": "value_error", "caddy.host": "value_error"}

    services["router"]["host"] = services["caddy"]["host"] = "127.0.0.1"
    hydrated = MainHostServices.model_validate(services)
    assert (hydrated.access.host, hydrated.m2.host, hydrated.workerbee.host) == (
        "10.4.4.4", "10.4.4.4", "10.4.4.4",
    )


def test_committed_runtime_default_hydrates_the_mainhost_model() -> None:
    committed = Path(__file__).resolve().parents[1] / "runtime.json"
    runtime = json.loads(committed.read_text(encoding="utf-8"))
    mainhost = MainHostConfig.model_validate(
        {"paths": runtime["paths"], "services": runtime["services"]}
    )
    assert mainhost.services.router.host == "127.0.0.1"
    assert mainhost.services.caddy.host == "127.0.0.1"
