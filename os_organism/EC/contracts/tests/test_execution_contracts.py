"""Execution contract: PreparedExecution / ExecutionResult invariants, the
Executor protocol, and the dumb-container import guard for the three AP-2
contract modules. Pure in-memory; no filesystem, no live state."""

from __future__ import annotations

import ast
import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

from os_organism.EC.contracts import containment, execution, executor_registry
from os_organism.EC.contracts.containment import (
    ContainmentEvidence,
    ContainmentReason,
    EndpointEvidence,
    EndpointRole,
    TargetKind,
)
from os_organism.EC.contracts.domains import fileops
from os_organism.EC.contracts.execution import (
    Confinement,
    ExecutionResult,
    ExecutionScope,
    Executor,
    PreparationRefusal,
    PreparedExecution,
)

# Built by joining parts on purpose: a dotted `os_organism.<pkg>` literal would be
# read by the consumer-map generator as an import of that package and give this
# test false edges onto the very packages it guards against.
FORBIDDEN_PREFIXES = tuple(
    ".".join(("os_organism",) + parts)
    for parts in (("MK",), ("M2",), ("EC", "file_service"), ("EC", "workerbee"))
)
CONTRACT_MODULES = (containment, execution, executor_registry)


@dataclasses.dataclass(frozen=True)
class _Params:
    path: str


@dataclasses.dataclass
class _MutableParams:
    path: str


def _evidence(contained: bool = True) -> ContainmentEvidence:
    if contained:
        endpoint = EndpointEvidence(
            role=EndpointRole.TARGET, requested_path="a.txt", resolved_path="/r/a.txt",
            relative_path="a.txt", target_kind=TargetKind.FILE,
        )
    else:
        endpoint = EndpointEvidence(
            role=EndpointRole.TARGET, requested_path="nope", reason=ContainmentReason.FILE_NOT_FOUND,
        )
    return ContainmentEvidence(client_root="/r", endpoints=(endpoint,))


def _prepared(**overrides) -> PreparedExecution:
    base = dict(
        client_id="internal_2", action="read", cluster="file_access",
        params=_Params("a.txt"), containment=_evidence(),
    )
    base.update(overrides)
    return PreparedExecution(**base)


# PreparedExecution


def test_uncontained_operation_is_never_prepared() -> None:
    with pytest.raises(ValueError, match="file_not_found"):
        _prepared(containment=_evidence(contained=False))


def test_prepared_execution_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        _prepared().action = "write"  # type: ignore[misc]


# ExecutionResult


def test_payload_is_stored_read_only() -> None:
    source = {"content": "x"}
    r = ExecutionResult(outcome="success", payload=source)
    source["content"] = "changed"
    assert r.payload["content"] == "x"
    with pytest.raises(TypeError):
        r.payload["content"] = "y"  # type: ignore[index]


def test_success_cannot_carry_a_failure() -> None:
    with pytest.raises(ValueError, match="success"):
        ExecutionResult(outcome="success", failure=fileops.STALE_BASE)


def test_refusal_carries_exactly_its_declared_data_fields() -> None:
    r = ExecutionResult(outcome="refused", failure=fileops.STALE_BASE)
    assert not r.ok and r.payload is None
    ok = ExecutionResult(outcome="refused", failure=fileops.INVALID_RANGE, payload={"line_count": 3})
    assert ok.failure is fileops.INVALID_RANGE
    with pytest.raises(ValueError, match="line_count"):
        ExecutionResult(outcome="refused", failure=fileops.INVALID_RANGE)
    with pytest.raises(ValueError, match="exactly"):
        ExecutionResult(outcome="refused", failure=fileops.STALE_BASE, payload={"sha": "x"})


def test_refusal_needs_a_typed_failure_reason() -> None:
    with pytest.raises(ValueError, match="FailureReason"):
        ExecutionResult(outcome="refused")
    with pytest.raises(ValueError, match="FailureReason"):
        ExecutionResult(outcome="refused", failure="stale_base")  # type: ignore[arg-type]


# Executor protocol


class _Dummy:
    cluster = "file_access"
    actions = frozenset({"read"})
    confinement = Confinement(workspace_bound=True, timeout_s=None, kills_tree=False)

    def prepare(self, scope, params, *, action):
        return PreparedExecution(
            client_id=scope.client_id, action=action, cluster=self.cluster,
            params=params, containment=_evidence(), scope=scope,
        )

    def execute(self, prepared: PreparedExecution) -> ExecutionResult:
        return ExecutionResult(outcome="success", payload={"action": prepared.action})


def test_structural_executor_satisfies_the_protocol() -> None:
    dummy = _Dummy()
    assert isinstance(dummy, Executor)
    assert dummy.execute(_prepared()).payload == {"action": "read"}


def test_object_without_execute_is_not_an_executor() -> None:
    class _NoExecute:
        cluster = "file_access"
        actions = frozenset({"read"})

    assert not isinstance(_NoExecute(), Executor)


def test_an_ap2_shaped_executor_without_prepare_is_not_an_executor() -> None:
    class _ExecuteOnly:
        cluster = "file_access"
        actions = frozenset({"read"})

        def execute(self, prepared):  # pragma: no cover - shape only
            return ExecutionResult(outcome="success")

    assert not isinstance(_ExecuteOnly(), Executor)


def test_two_phase_dummy_round_trip() -> None:
    dummy = _Dummy()
    prepared = dummy.prepare(_scope(), _Params("a.txt"), action="read")
    assert prepared.scope == _scope()
    assert dummy.execute(prepared).ok


# ExecutionScope / Confinement / PreparationRefusal (AP-3 additions)


def _scope(**overrides) -> ExecutionScope:
    base = dict(client_id="internal_2", workspace_root="/r", max_lines=0,
                max_bytes=0, channel="http")
    base.update(overrides)
    return ExecutionScope(**base)


@pytest.mark.tier_b
def test_scope_holds_primitives() -> None:
    scope = _scope(max_lines=10, max_bytes=20)
    assert (scope.max_lines, scope.max_bytes, scope.channel) == (10, 20, "http")
    with pytest.raises(dataclasses.FrozenInstanceError):
        scope.client_id = "x"  # type: ignore[misc]


def test_prepared_scope_must_match_the_client() -> None:
    assert _prepared(scope=_scope()).scope.client_id == "internal_2"
    assert _prepared(artifact=object()).artifact is not None
    with pytest.raises(ValueError, match="scope.client_id"):
        _prepared(scope=_scope(client_id="external_1"))
    with pytest.raises(ValueError, match="ExecutionScope"):
        _prepared(scope={"client_id": "internal_2"})


def test_confinement_shapes() -> None:
    Confinement(workspace_bound=True, timeout_s=None, kills_tree=False)
    Confinement(workspace_bound=True, timeout_s=300, kills_tree=True)
    for bad in (dict(workspace_bound=1, timeout_s=None, kills_tree=False),
                dict(workspace_bound=True, timeout_s=0, kills_tree=False),
                dict(workspace_bound=True, timeout_s=True, kills_tree=False),
                dict(workspace_bound=True, timeout_s=None, kills_tree=True)):
        with pytest.raises(ValueError):
            Confinement(**bad)


def _uncontained_evidence(reason=ContainmentReason.FILE_NOT_FOUND) -> ContainmentEvidence:
    return ContainmentEvidence(client_root="/r", endpoints=(EndpointEvidence(
        role=EndpointRole.TARGET, requested_path="nope", reason=reason),))


def test_containment_refusal_names_the_refusing_endpoint() -> None:
    refusal = PreparationRefusal(
        evidence=_uncontained_evidence(), reason=ContainmentReason.FILE_NOT_FOUND,
        role=EndpointRole.TARGET,
    )
    assert refusal.failure is None and refusal.payload is None
    with pytest.raises(ValueError, match="role"):
        PreparationRefusal(evidence=_uncontained_evidence(),
                           reason=ContainmentReason.FILE_NOT_FOUND)
    with pytest.raises(ValueError, match="role"):
        PreparationRefusal(evidence=_uncontained_evidence(),
                           reason=ContainmentReason.NOT_A_FILE, role=EndpointRole.TARGET)


def test_root_refusal_matches_root_reason() -> None:
    root = ContainmentEvidence(client_root="/r", endpoints=(),
                               root_reason=ContainmentReason.WORKSPACE_ROOT_INVALID)
    PreparationRefusal(evidence=root, reason=ContainmentReason.WORKSPACE_ROOT_INVALID,
                       detail="root gone")
    with pytest.raises(ValueError, match="root_reason"):
        PreparationRefusal(evidence=_uncontained_evidence(),
                           reason=ContainmentReason.WORKSPACE_ROOT_INVALID)


def test_plan_refusal_carries_exact_data_fields() -> None:
    refusal = PreparationRefusal(evidence=_evidence(), failure=fileops.DESTINATION_EXISTS)
    assert refusal.reason is None
    PreparationRefusal(evidence=_evidence(), failure=fileops.SYMLINK_ENDPOINT,
                       payload={"endpoint": "source"})
    with pytest.raises(ValueError, match="exactly"):
        PreparationRefusal(evidence=_evidence(), failure=fileops.SYMLINK_ENDPOINT)
    with pytest.raises(ValueError, match="contained"):
        PreparationRefusal(evidence=_uncontained_evidence(), failure=fileops.DESTINATION_EXISTS)
    with pytest.raises(ValueError, match="ContainmentReason or a FailureReason"):
        PreparationRefusal(evidence=_evidence())
    with pytest.raises(ValueError, match="no failure"):
        PreparationRefusal(evidence=_uncontained_evidence(), role=EndpointRole.TARGET,
                           reason=ContainmentReason.FILE_NOT_FOUND,
                           failure=fileops.STALE_BASE)


# Structural refusals: one malformed field or shape per row.
_STRUCTURAL_REFUSALS = [
    pytest.param(lambda: _prepared(client_id=""), "client_id", id="prepared-client_id-empty"),
    pytest.param(lambda: _prepared(client_id="  "), "client_id", id="prepared-client_id-blank"),
    pytest.param(lambda: _prepared(client_id=None), "client_id", id="prepared-client_id-none"),
    pytest.param(lambda: _prepared(action=""), "action", id="prepared-action-empty"),
    pytest.param(lambda: _prepared(cluster=""), "cluster", id="prepared-cluster-empty"),
    pytest.param(lambda: _prepared(params={"path": "a"}), "params", id="params-dict"),
    pytest.param(lambda: _prepared(params=_MutableParams("a")), "params", id="params-mutable-dataclass"),
    pytest.param(lambda: _prepared(params=_Params), "params", id="params-dataclass-type"),
    pytest.param(lambda: _prepared(params="a.txt"), "params", id="params-str"),
    pytest.param(lambda: ExecutionResult(outcome="denied"), "outcome", id="outcome-undeclared"),
    pytest.param(lambda: ExecutionResult(outcome=""), "outcome", id="outcome-empty"),
    pytest.param(lambda: ExecutionResult(outcome="SUCCESS"), "outcome", id="outcome-case"),
    pytest.param(lambda: _scope(client_id=""), "client_id", id="scope-client_id-empty"),
    pytest.param(lambda: _scope(workspace_root=" "), "workspace_root", id="scope-workspace_root-blank"),
    pytest.param(lambda: _scope(channel=None), "channel", id="scope-channel-none"),
    pytest.param(lambda: _scope(max_lines=-1), "max_lines", id="scope-max_lines-negative"),
    pytest.param(lambda: _scope(max_bytes=1.5), "max_bytes", id="scope-max_bytes-float"),
    pytest.param(lambda: _scope(max_lines=True), "max_lines", id="scope-max_lines-bool"),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("build", "field"), _STRUCTURAL_REFUSALS)
def test_malformed_contract_object_is_refused(build, field) -> None:
    with pytest.raises(ValueError, match=field):
        build()


# Import direction: contracts are a leaf (MUST 5, D5)


def _contracts_sources() -> list[Path]:
    root = Path(execution.__file__).parent
    return sorted(p for p in root.rglob("*.py") if "tests" not in p.relative_to(root).parts)


def _imported_modules(path: Path) -> set[str]:
    """Every module a source file imports, relative imports resolved."""
    package = list(path.relative_to(Path(__file__).resolve().parents[4]).with_suffix("").parts[:-1])
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            names.add(".".join(base + ([node.module] if node.module else [])))
    return names


@pytest.mark.tier_b
def test_contracts_import_no_forbidden_package() -> None:
    """No contracts source imports MK, M2, the file service or the worker; the
    three execution modules import only contracts; the domain package imports
    no Gepetto module at all, like facet_model."""
    contract_files = {Path(m.__file__).resolve() for m in CONTRACT_MODULES}
    offenders: list[str] = []
    for src in _contracts_sources():
        for name in _imported_modules(src.resolve()):
            if name.startswith(FORBIDDEN_PREFIXES):
                offenders.append(f"{src.name} -> {name}")
            elif src.resolve() in contract_files and name.startswith("os_organism")                     and not name.startswith("os_organism.EC.contracts"):
                offenders.append(f"{src.name} -> {name} (not contracts)")
            elif src.parent.name == "domains" and name.startswith("os_organism"):
                offenders.append(f"{src.name} -> {name} (domain leaf)")
    assert not offenders, offenders


@pytest.mark.tier_b
def test_importing_the_contracts_loads_no_forbidden_package() -> None:
    """Transitive check in a fresh interpreter: nothing the three modules pull
    in reaches MK, M2, the file service or the worker."""
    code = (
        "import json, sys\n"
        "import os_organism.EC.contracts.containment, os_organism.EC.contracts.execution, "
        "os_organism.EC.contracts.executor_registry\n"
        f"bad = sorted(m for m in sys.modules if m.startswith({FORBIDDEN_PREFIXES!r}))\n"
        "print(json.dumps(bad))\n"
    )
    repo_root = Path(__file__).resolve().parents[4]
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True,
        cwd=repo_root, env={**__import__("os").environ, "PYTHONPATH": str(repo_root)},
    )
    assert json.loads(done.stdout.strip().splitlines()[-1]) == []
