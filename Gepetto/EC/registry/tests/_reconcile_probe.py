# ---
# Header_Standard: "V1.4"
# Title: "Registry Reconcile Probes"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/_reconcile_probe.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Opt-in fixtures for observing the reconcile path: the hook factory, the deploy seam, and an authoritative-Registry redirect."
# DocID: "bl152-ap1-reconcile-probe-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest"]
# ---
"""
Probes for the reconcile path — imported per test module, never autouse.

Deliberately NOT a `conftest.py`. The planner broadens to T2 GLOBAL on any
path ending `/conftest.py` (`E3/quality/planner.py:236`), so a package-wide
fixture file costs this AP its owner-contained gate and drags in an
elevated batch. A plain module that test modules import their fixtures
from is the same arrangement without that cost — pytest binds a fixture by
its presence in the test module's namespace, not by the file it was
written in.

It is also no longer the safety mechanism. During BL-152 AP-1 WO-1B an
autouse barrier here was the ONLY thing standing between a test suite and
the production device, which is the wrong place for it: a test fixture
protects tests, and the run that actually reached `spark-509a` was a manual
command, which no fixture can see. WO-1C moved the guarantee into
production code — `store.is_state_root_registry`, consumed by
`cli._reconcile_hook_for` — so a non-authoritative database cannot converge
a device no matter who calls it. These probes now only OBSERVE that, and
`deploy_seam` is the assertion that it held.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from Gepetto.EC.device_agents.deploy.binding import Binding
from Gepetto.EC.profiles.contracts import (
    ClientSyncStatus,
    ProfileSyncResult,
    ProfileSyncStatus,
)

# A binding that names a host which cannot exist. Used wherever a test lets
# the REAL reconcile hook run: if `deploy_seam`'s patch ever missed its
# target, the fallback behaviour is an attempt against this name, not
# against the operator's device. Belt and braces, on purpose — the failure
# being guarded is one that already happened once.
UNREACHABLE_TEST_BINDING = Binding(
    name="probe-target",
    target_type="dgx_spark",
    host="host.invalid.probe-must-never-resolve",
    ssh_user="nobody",
    service_user="nobody",
    service_group="nobody",
    client_id="internal_2",
    agent_id="agent_probe",
    device_id="probe-d000",
    device_name="probe-target",
    uv_bin="/nonexistent/uv",
)


@dataclass
class HookSpy:
    """Reconcile hooks the composition built, and the changes they saw."""

    changes: list[Any] = field(default_factory=list)

    @property
    def calls(self) -> int:
        return len(self.changes)

    @property
    def profile_ids(self) -> tuple[str, ...]:
        return tuple(
            profile_id
            for change in self.changes
            for profile_id in change.profile_ids
        )


@dataclass
class DeploySpy:
    """Every call that reached the deploy port. Empty is the safe state."""

    calls: list[tuple[Any, Path]] = field(default_factory=list)

    @property
    def reached(self) -> bool:
        return bool(self.calls)

    @property
    def hosts(self) -> tuple[str, ...]:
        return tuple(binding.host for binding, _ in self.calls)


@pytest.fixture
def reconcile_hook(monkeypatch) -> HookSpy:
    """Replace the hook FACTORY, and record what the hook is asked to do.

    Answers "did the composition wire a real reconciliation, and for which
    profiles" without running one. A test using this fixture is asking
    about the decision, not about the convergence; for the convergence, use
    `deploy_seam`, which leaves the real factory in place.
    """
    spy = HookSpy()

    def fake_factory(*, store, bindings_loader, **kwargs):
        def hook(change):
            spy.changes.append(change)
            return ProfileSyncResult(
                status=ProfileSyncStatus.SYNCED,
                per_client={
                    client: ClientSyncStatus.ACTIVATED
                    for client in change.clients
                },
                message="reconcile hook observed by _reconcile_probe",
            )
        return hook

    monkeypatch.setattr(
        "Gepetto.EC.registry.cli.make_reconcile_hook", fake_factory
    )
    return spy


@pytest.fixture
def deploy_seam(monkeypatch) -> DeploySpy:
    """Let the REAL hook run, and intercept at the deploy port.

    This is the fixture that proves the guard: the production path is fully
    wired — real factory, real reconciler, real release generation — and
    the only thing replaced is the last step that would touch a machine.
    An empty `calls` list is therefore a positive result about production
    code, not about a stub.

    `reconcile_one` imports `deploy_profiles` lazily, from the module, at
    call time (`profiles/reconcile.py:234`), so patching the module
    attribute is what that import resolves to.

    The binding loader is replaced too. A test that reaches binding lookup
    would otherwise read the operator's real `deployment_targets.yaml` off
    the productive state root and hand the reconciler the live device.
    """
    spy = DeploySpy()

    def fake_deploy(binding, release_dir, **kwargs):
        spy.calls.append((binding, Path(release_dir)))
        raise AssertionError(
            "the deploy port was reached from a test; production code was "
            f"about to contact '{binding.host}'"
        )

    monkeypatch.setattr(
        "Gepetto.EC.device_agents.deploy.ops.deploy_profiles", fake_deploy
    )
    monkeypatch.setattr(
        "Gepetto.EC.registry.cli.load_bindings_or_empty",
        lambda: {"internal_2": UNREACHABLE_TEST_BINDING},
    )
    return spy


@pytest.fixture
def quiet_deploy_seam(monkeypatch) -> DeploySpy:
    """The complete successful real-reconcile environment.

    The real hook, reconciler and release generator stay in place. Three
    host facts are fixed so a dev checkout reaches the deploy port: the
    binding loader returns the unreachable probe target, the state-root
    guard answers external, and the deploy port records the call and
    returns ACTIVATED. Reaching the port is the expected result.
    """
    spy = DeploySpy()

    def fake_deploy(binding, release_dir, **kwargs):
        spy.calls.append((binding, Path(release_dir)))
        from Gepetto.EC.device_agents.deploy.ops import ProfileDeployResult

        return ProfileDeployResult(
            status=ClientSyncStatus.ACTIVATED.value,
            phase="activate",
            profile_bundle_id=None,
            detail="probe: deploy intercepted, nothing was contacted",
        )

    monkeypatch.setattr(
        "Gepetto.EC.device_agents.deploy.ops.deploy_profiles", fake_deploy
    )
    monkeypatch.setattr(
        "Gepetto.EC.registry.cli.load_bindings_or_empty",
        lambda: {"internal_2": UNREACHABLE_TEST_BINDING},
    )
    monkeypatch.setattr(
        "Gepetto.persistence.state_root.is_external_state_root",
        lambda **_: True,
    )
    return spy


def make_authoritative(monkeypatch, db_path: Path) -> None:
    """Make ``db_path`` answer as the active state root's Registry.

    The authority check reads `registry_db_path()` through the `store`
    module, deliberately ignoring the `_DEFAULT_DB_PATH` test slot, so this
    is the seam a test uses to exercise the ENABLED branch without going
    anywhere near `D:\\Gepetto_State`.
    """
    resolved = Path(db_path).resolve()
    monkeypatch.setattr(
        "Gepetto.EC.registry.store.registry_db_path", lambda **_: resolved
    )
