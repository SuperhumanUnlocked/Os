"""Bootstrap-to-child static configuration snapshot agreement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_organism.config.env_registry import CONFIG_FINGERPRINT_ENV
from os_organism.config.errors import ConfigSnapshotMismatchError
from os_organism.config.loader import load_config
from os_organism.EC.bootstrap.observations import (
    EnvironmentObservation,
    PersistenceDryRun,
)
from os_organism.EC.bootstrap.preflight import run_preflight


def test_campaign_identity_is_propagated_and_rejected_after_source_drift(
    tmp_path, monkeypatch
) -> None:
    # The committed defaults, not the ambient config: the ambient one is the
    # operator's instance (BL-162 WO-1b -- no test resolves it).
    committed = Path(__file__).resolve().parents[3] / "config" / "runtime.json"
    source = json.loads(committed.read_text(encoding="utf-8"))
    monkeypatch.delenv("OS_ORGANISM_INSTANCE_DIR", raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "runtime.json").write_text(json.dumps(source), encoding="utf-8")

    campaign_config = load_config(tmp_path)
    environment = EnvironmentObservation(
        bundle_marker_present=True,
        interpreter_path="python",
        interpreter_present=True,
        caddy_bin_present=True,
        caddyfile_present=True,
        windows_terminal_present=True,
        repo_root=str(tmp_path.parent),
        bundle_root=str(tmp_path),
    )
    preflight = run_preflight(
        environment=environment,
        config=campaign_config,
        persistence=PersistenceDryRun(exit_code=0),
    )
    assert preflight.ok
    assert preflight.env_map[CONFIG_FINGERPRINT_ENV] == campaign_config.fingerprint

    monkeypatch.setenv(CONFIG_FINGERPRINT_ENV, campaign_config.fingerprint)
    assert load_config(tmp_path).fingerprint == campaign_config.fingerprint

    (config_dir / "runtime.local.json").write_text(
        json.dumps({"services": {"m2": {"port": 8201}}}), encoding="utf-8"
    )
    with pytest.raises(ConfigSnapshotMismatchError):
        load_config(tmp_path)
