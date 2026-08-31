from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.config.errors import RuntimeEndpointProjectionError
from Gepetto.config.models import (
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


def test_retired_connectivity_truth_cannot_return_to_production() -> None:
    root = Path(__file__).resolve().parents[3]
    retired = (
        "GEPETTO_SPARK_HOST",
        "spark.host",
        "spark.agent_port",
        "spark.timeout_ms",
        "SparkConfig",
    )
    production_roots = (
        root / "Gepetto" / "config",
        root / "Gepetto" / "EC" / "bootstrap",
        root / "Gepetto" / "EC" / "router",
        root / "Gepetto" / "M2",
        root / "Gepetto" / "EC" / "workerbee",
    )
    hits: list[str] = []
    for production_root in production_roots:
        for path in production_root.rglob("*"):
            if (
                path.suffix not in {".py", ".json"}
                or "tests" in path.parts
                or path.name == "FACT_SHEET.md"
            ):
                continue
            text = path.read_text(encoding="utf-8-sig")
            for token in retired:
                if token in text:
                    hits.append(f"{path.relative_to(root).as_posix()}: {token}")
    assert hits == []
