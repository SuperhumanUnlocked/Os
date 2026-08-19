# ---
# Header_Standard: "V1.4"
# Title: "Plan-Bound Development Evidence Execution"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityExecution"
# FilePath: "Gepetto/E3/quality/execution.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Fail-closed plan validation, provider execution, source binding, and transient member attestations."
# DocID: "bl118-quality-execution-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityContracts", "Gepetto.E3.QualitySource"]
# DependsOn: []
# ---

"""Execute only catalog-validated DEVELOPMENT provider batches."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Self, Sequence

from .catalog import (
    FULL_PYTEST_PROVIDER,
    PYTEST_PROVIDER,
    EvidenceCatalog,
    representative_catalog,
)
from .catalog_devinfra import ELEVATED_PYTEST_PROVIDER
from .catalog_shared import POWERSHELL_SMOKE_PROVIDER
from .contracts import (
    SCHEMA_VERSION,
    Attestation,
    EvidencePlan,
    ExecutionContext,
    GateLevel,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderBatch,
    ProviderOutcome,
    ProviderResult,
)
from .identity import (
    ContractError,
    canonical_json,
    digest_payload,
    require_schema,
    require_text,
    strict_object,
    validate_digest,
)
from .source import collect_development_changeset

_PYTEST_PROVIDERS = frozenset({PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER})
_FULL_PYTEST_SCOPE = (
    "Gepetto/config/tests",
    "Gepetto/EC",
    "Gepetto/M2",
    "Gepetto/persistence/tests",
    "Gepetto/MK",
    "Gepetto/tests",
    "Gepetto/E3",
    # Narrow, not "Gepetto/Epoptis": the reporting Family's evidence must be
    # substitutable here, while the sibling live-marked host smoke stays out.
    "Gepetto/Epoptis/dependency_reporting/tests",
)
_SUPPORTED_PROVIDERS = frozenset(
    _PYTEST_PROVIDERS | {FULL_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER}
)


@dataclass(frozen=True, slots=True)
class ProviderInvocation:
    """A deterministic command derived solely from an authorized batch."""

    batch_id: str
    provider: str
    argv: tuple[str, ...]
    identity: str

    @classmethod
    def create(
        cls,
        *,
        plan: EvidencePlan,
        batch: ProviderBatch,
        actual_context: ExecutionContext,
        argv: tuple[str, ...],
    ) -> Self:
        if not argv or not all(isinstance(item, str) and item for item in argv):
            raise ContractError("provider invocation argv must be non-empty strings")
        identity = digest_payload(
            "provider-invocation-v1",
            {
                "argv": list(argv),
                "batch_id": batch.id,
                "context": actual_context.to_dict(),
                "plan_digest": plan.plan_digest,
                "provider": batch.provider,
            },
        )
        return cls(batch.id, batch.provider, argv, identity)


@dataclass(frozen=True, slots=True)
class ExecutionReceipt:
    """Versioned transient result for exactly one authorized ProviderBatch."""

    schema_version: int
    plan_digest: str
    catalog_digest: str
    source_identity: str
    batch_id: str
    provider: str
    invocation_identity: str
    execution_context: ExecutionContext
    provider_result: ProviderResult
    attestations: tuple[Attestation, ...]
    receipt_digest: str

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="ExecutionReceipt")
        for field in ("plan_digest", "catalog_digest", "source_identity"):
            validate_digest(getattr(self, field), field=f"execution_receipt.{field}")
        for field in ("batch_id", "provider", "invocation_identity"):
            require_text(getattr(self, field), field=f"execution_receipt.{field}")
        if not isinstance(self.execution_context, ExecutionContext):
            raise ContractError("execution_receipt.execution_context must be ExecutionContext")
        if not isinstance(self.provider_result, ProviderResult):
            raise ContractError("execution_receipt.provider_result must be ProviderResult")
        if not isinstance(self.attestations, tuple) or not all(
            isinstance(item, Attestation) for item in self.attestations
        ):
            raise ContractError("execution_receipt.attestations must be a tuple of Attestation")
        result = self.provider_result
        if (result.batch_id, result.provider, result.invocation_identity) != (
            self.batch_id, self.provider, self.invocation_identity,
        ):
            raise ContractError("provider result is not bound to its execution receipt")
        keys: set[tuple[str, str]] = set()
        for attestation in self.attestations:
            key = (attestation.family_id, attestation.member_id)
            if key in keys:
                raise ContractError("execution receipt contains duplicate member attestations")
            keys.add(key)
            if (
                attestation.plan_digest != self.plan_digest
                or attestation.catalog_digest != self.catalog_digest
                or attestation.source_identity != self.source_identity
                or attestation.batch_id != self.batch_id
                or attestation.provider != self.provider
                or attestation.invocation_identity != self.invocation_identity
                or attestation.execution_context != self.execution_context
                or attestation.outcome is not result.outcome
            ):
                raise ContractError("attestation is not exactly bound to its execution receipt")
        validate_digest(self.receipt_digest, field="execution_receipt.receipt_digest")
        if self.receipt_digest != digest_payload("execution-receipt-v1", self._payload()):
            raise ContractError("receipt_digest does not match execution receipt content")

    def _payload(self) -> dict[str, Any]:
        return {
            "attestations": [item.to_dict() for item in sorted(
                self.attestations, key=lambda value: (value.family_id, value.member_id)
            )],
            "batch_id": self.batch_id,
            "catalog_digest": self.catalog_digest,
            "execution_context": self.execution_context.to_dict(),
            "invocation_identity": self.invocation_identity,
            "plan_digest": self.plan_digest,
            "provider": self.provider,
            "provider_result": self.provider_result.to_dict(),
            "schema_version": self.schema_version,
            "source_identity": self.source_identity,
        }

    @classmethod
    def create(
        cls,
        *,
        plan: EvidencePlan,
        batch: ProviderBatch,
        invocation: ProviderInvocation,
        execution_context: ExecutionContext,
        provider_result: ProviderResult,
        attestations: tuple[Attestation, ...],
    ) -> Self:
        ordered = tuple(sorted(
            attestations, key=lambda value: (value.family_id, value.member_id)
        ))
        payload = {
            "attestations": [item.to_dict() for item in ordered],
            "batch_id": batch.id,
            "catalog_digest": plan.catalog_digest,
            "execution_context": execution_context.to_dict(),
            "invocation_identity": invocation.identity,
            "plan_digest": plan.plan_digest,
            "provider": batch.provider,
            "provider_result": provider_result.to_dict(),
            "schema_version": SCHEMA_VERSION,
            "source_identity": plan.source_identity,
        }
        return cls(
            SCHEMA_VERSION, plan.plan_digest, plan.catalog_digest, plan.source_identity,
            batch.id, batch.provider, invocation.identity, execution_context,
            provider_result, ordered, digest_payload("execution-receipt-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"receipt_digest": self.receipt_digest}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "plan_digest", "catalog_digest", "source_identity",
                "batch_id", "provider", "invocation_identity", "execution_context",
                "provider_result", "attestations", "receipt_digest",
            ),
            contract="ExecutionReceipt",
        )
        if not isinstance(item["attestations"], list):
            raise ContractError("execution_receipt.attestations must be an array")
        return cls(
            require_schema(item["schema_version"], contract="ExecutionReceipt"),
            validate_digest(item["plan_digest"], field="execution_receipt.plan_digest"),
            validate_digest(item["catalog_digest"], field="execution_receipt.catalog_digest"),
            validate_digest(item["source_identity"], field="execution_receipt.source_identity"),
            require_text(item["batch_id"], field="execution_receipt.batch_id"),
            require_text(item["provider"], field="execution_receipt.provider"),
            validate_digest(item["invocation_identity"], field="execution_receipt.invocation_identity"),
            ExecutionContext.from_dict(item["execution_context"]),
            ProviderResult.from_dict(item["provider_result"]),
            tuple(Attestation.from_dict(value) for value in item["attestations"]),
            validate_digest(item["receipt_digest"], field="execution_receipt.receipt_digest"),
        )


def _batch_identity(batch: ProviderBatch) -> str:
    identity = digest_payload(
        "provider-batch-selection-v1",
        {
            "context": batch.required_context.to_dict(),
            "members": [item.to_dict() for item in sorted(
                batch.members, key=lambda value: (value.family_id, value.member_id)
            )],
            "provider": batch.provider,
        },
    )
    return f"batch:{identity.partition(':')[2][:20]}"


def validate_development_plan(plan: EvidencePlan, catalog: EvidenceCatalog) -> None:
    """Bind a syntactically valid plan to the complete live catalog."""
    if not isinstance(plan, EvidencePlan):
        raise ContractError("execution requires a validated EvidencePlan")
    if not isinstance(catalog, EvidenceCatalog):
        raise ContractError("execution requires a validated EvidenceCatalog")
    if plan.lifecycle is not PlanLifecycle.DEVELOPMENT:
        raise ContractError("development execution accepts DEVELOPMENT plans only")
    if plan.requested_gate not in (GateLevel.T1, GateLevel.T2):
        raise ContractError("development execution accepts T1/T2 plans only")
    if plan.catalog_digest != catalog.digest:
        raise ContractError("plan catalog digest does not match live catalog content")
    selected = set(plan.family_ids)
    for family_id in selected:
        catalog.family(family_id)
    expected = {
        (family_id, member.id)
        for family_id in selected
        for member in catalog.family(family_id).members
        if member.required
    }
    actual: set[tuple[str, str]] = set()
    for batch in plan.batches:
        if batch.provider not in _SUPPORTED_PROVIDERS:
            raise ContractError(f"unsupported provider {batch.provider!r}")
        if batch.id != _batch_identity(batch):
            raise ContractError(f"batch {batch.id!r} has invalid deterministic identity")
        if batch.required_context != catalog.provider_context(batch.provider):
            raise ContractError(f"batch {batch.id!r} context does not match live provider context")
        for reference in batch.members:
            key = (reference.family_id, reference.member_id)
            if key in actual:
                raise ContractError(f"member reference {key!r} appears in multiple batches")
            actual.add(key)
            if reference.family_id not in selected:
                raise ContractError(f"batch references unselected Family {reference.family_id!r}")
            family = catalog.family(reference.family_id)
            member = next((item for item in family.members if item.id == reference.member_id), None)
            if member is None or not member.required:
                raise ContractError(f"batch references unknown or optional member {key!r}")
            if batch.provider == FULL_PYTEST_PROVIDER:
                if member.provider != PYTEST_PROVIDER:
                    raise ContractError("Full pytest may substitute only ordinary pytest members")
            elif batch.provider != member.provider:
                raise ContractError(f"provider mismatch for member reference {key!r}")
    if actual != expected:
        raise ContractError(
            "plan batches do not exactly cover required evidence: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )


def _selector(member_id: str, prefix: str) -> str:
    marker = prefix + ":"
    if not member_id.startswith(marker) or len(member_id) == len(marker):
        raise ContractError(f"member {member_id!r} is invalid for provider prefix {prefix!r}")
    return member_id[len(marker):]


def _selector_path(selector: str) -> str:
    return selector.partition("::")[0].replace("\\", "/")


def build_provider_invocation(
    *,
    plan: EvidencePlan,
    batch: ProviderBatch,
    actual_context: ExecutionContext,
    lane_root: Path,
    canonical_python: Path,
    powershell_path: Path,
    parallel_pytest: bool = False,
    pytest_basetemp: Path | None = None,
) -> ProviderInvocation:
    """Build a provider command without accepting caller command text."""
    if type(parallel_pytest) is not bool:
        raise ContractError("parallel_pytest must be a boolean")
    basetemp_policy = (
        (f"--basetemp={pytest_basetemp.resolve()}",)
        if pytest_basetemp is not None else ()
    )
    pytest_policy = basetemp_policy + (
        ("-q", "-n", "auto") if parallel_pytest else ("-q",)
    )
    if batch.provider in _PYTEST_PROVIDERS:
        prefix = "pytest" if batch.provider == PYTEST_PROVIDER else "pytest-elevated"
        selectors = tuple(sorted({_selector(item.member_id, prefix) for item in batch.members}))
        argv = (str(canonical_python), "-m", "pytest", *selectors, *pytest_policy)
    elif batch.provider == FULL_PYTEST_PROVIDER:
        selectors = tuple(_selector(item.member_id, "pytest") for item in batch.members)
        uncovered = sorted(
            selector for selector in selectors
            if not any(
                _selector_path(selector) == scope
                or _selector_path(selector).startswith(scope + "/")
                for scope in _FULL_PYTEST_SCOPE
            )
        )
        if uncovered:
            raise ContractError(
                f"Full pytest scope does not cover substituted selectors {uncovered}"
            )
        argv = (
            str(canonical_python), "-m", "pytest", *_FULL_PYTEST_SCOPE,
            *pytest_policy,
        )
    elif batch.provider == POWERSHELL_SMOKE_PROVIDER:
        if len(batch.members) != 1:
            raise ContractError("PowerShell smoke provider requires exactly one member")
        script = _selector(batch.members[0].member_id, "powershell")
        script_path = (lane_root / Path(script)).resolve()
        try:
            script_path.relative_to(lane_root.resolve())
        except ValueError as error:
            raise ContractError("PowerShell smoke selector escapes the lane root") from error
        argv = (
            str(powershell_path), "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(script_path),
        )
    else:
        raise ContractError(f"unsupported provider {batch.provider!r}")
    return ProviderInvocation.create(
        plan=plan, batch=batch, actual_context=actual_context, argv=tuple(argv)
    )


Runner = Callable[[tuple[str, ...], Path], Any]
SourceProbe = Callable[[], str]


def _default_runner(argv: tuple[str, ...], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)


def _result_detail(completed: Any) -> str:
    stdout = str(getattr(completed, "stdout", "") or "")
    stderr = str(getattr(completed, "stderr", "") or "")
    return (stdout + ("\n" if stdout and stderr else "") + stderr)[-16_384:]


def execute_plan_batch(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    invocation_gate: GateLevel | str,
    batch_id: str,
    actual_context: ExecutionContext,
    lane_root: Path,
    canonical_python: Path,
    powershell_path: Path,
    source_probe: SourceProbe,
    runner: Runner = _default_runner,
) -> ExecutionReceipt:
    """Execute one authorized batch and invalidate it on any source mutation."""
    validate_development_plan(plan, catalog)
    gate = invocation_gate if isinstance(invocation_gate, GateLevel) else GateLevel.parse(
        invocation_gate, field="invocation gate"
    )
    if gate is not plan.requested_gate:
        raise ContractError("invocation gate does not match EvidencePlan gate")
    batch = next((item for item in plan.batches if item.id == batch_id), None)
    if batch is None:
        raise ContractError(f"batch {batch_id!r} is not authorized by the EvidencePlan")
    if actual_context != batch.required_context:
        raise ContractError("actual execution context does not match required batch context")
    before = source_probe()
    validate_digest(before, field="fresh development identity")
    if before != plan.source_identity:
        raise ContractError("EvidencePlan source identity is stale before execution")

    invocation = build_provider_invocation(
        plan=plan,
        batch=batch,
        actual_context=actual_context,
        lane_root=lane_root,
        canonical_python=canonical_python,
        powershell_path=powershell_path,
        parallel_pytest=False,
    )
    outcome = ProviderOutcome.EXECUTION_ERROR
    detail = "provider did not execute"
    try:
        completed = runner(invocation.argv, lane_root)
        returncode = getattr(completed, "returncode", None)
        if type(returncode) is not int:
            detail = "provider returned a malformed result without an integer return code"
        else:
            outcome = ProviderOutcome.PASS if returncode == 0 else ProviderOutcome.FAIL
            detail = _result_detail(completed)
    except Exception as error:
        detail = f"provider execution error: {type(error).__name__}: {error}"

    try:
        after = source_probe()
        validate_digest(after, field="post-execution development identity")
    except Exception as error:
        after = ""
        outcome = ProviderOutcome.EXECUTION_ERROR
        detail = f"post-execution source validation error: {type(error).__name__}: {error}"
    if after != plan.source_identity:
        outcome = ProviderOutcome.EXECUTION_ERROR
        detail = "development identity changed during provider execution"

    result = ProviderResult(
        SCHEMA_VERSION, batch.id, batch.provider, invocation.identity, outcome, detail
    )
    attestations = tuple(
        Attestation.create(
            plan_digest=plan.plan_digest,
            catalog_digest=plan.catalog_digest,
            source_identity=plan.source_identity,
            family_id=reference.family_id,
            member_id=reference.member_id,
            batch_id=batch.id,
            provider=batch.provider,
            invocation_identity=invocation.identity,
            execution_context=actual_context,
            outcome=outcome,
        )
        for reference in batch.members
    )
    return ExecutionReceipt.create(
        plan=plan,
        batch=batch,
        invocation=invocation,
        execution_context=actual_context,
        provider_result=result,
        attestations=attestations,
    )


def validate_plan_satisfaction(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    receipts: Sequence[ExecutionReceipt],
    fresh_source_identity: str,
) -> tuple[Attestation, ...]:
    """Accept only one fresh PASS attestation for every required member."""
    validate_development_plan(plan, catalog)
    validate_digest(fresh_source_identity, field="fresh development identity")
    if fresh_source_identity != plan.source_identity:
        raise ContractError("attestations are stale for the current development identity")
    expected_batches = {batch.id: batch for batch in plan.batches}
    seen_batches: set[str] = set()
    accepted: dict[tuple[str, str], Attestation] = {}
    for receipt in receipts:
        if not isinstance(receipt, ExecutionReceipt):
            raise ContractError("plan satisfaction requires ExecutionReceipt values")
        if receipt.batch_id in seen_batches:
            raise ContractError(f"duplicate receipt for batch {receipt.batch_id!r}")
        seen_batches.add(receipt.batch_id)
        batch = expected_batches.get(receipt.batch_id)
        if batch is None:
            raise ContractError(f"receipt batch {receipt.batch_id!r} is unauthorized")
        if (
            receipt.plan_digest != plan.plan_digest
            or receipt.catalog_digest != catalog.digest
            or receipt.source_identity != plan.source_identity
            or receipt.provider != batch.provider
            or receipt.execution_context != batch.required_context
        ):
            raise ContractError("receipt binding does not match plan, catalog, source, or context")
        if receipt.provider_result.outcome is not ProviderOutcome.PASS:
            raise ContractError(f"batch {batch.id!r} did not PASS")
        expected_members = {(item.family_id, item.member_id) for item in batch.members}
        actual_members = {(item.family_id, item.member_id) for item in receipt.attestations}
        if actual_members != expected_members:
            raise ContractError(f"receipt for batch {batch.id!r} has fabricated or missing members")
        for attestation in receipt.attestations:
            if attestation.outcome is not ProviderOutcome.PASS:
                raise ContractError("only PASS attestations satisfy required evidence")
            accepted[(attestation.family_id, attestation.member_id)] = attestation
    if seen_batches != set(expected_batches):
        raise ContractError(
            f"missing provider batch receipts {sorted(set(expected_batches) - seen_batches)}"
        )
    return tuple(accepted[key] for key in sorted(accepted))


def _strict_json_file(path: Path) -> Mapping[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContractError(f"cannot load JSON contract {path}: {error}") from error
    if not isinstance(value, Mapping):
        raise ContractError(f"JSON contract {path} must contain an object")
    return value


def _external_output(path: Path, lane_root: Path) -> Path:
    target = path.resolve()
    try:
        target.relative_to(lane_root.resolve())
    except ValueError:
        pass
    else:
        raise ContractError("attestation output must be outside the source worktree")
    return target


def _write_atomic(path: Path, payload: bytes, lane_root: Path) -> None:
    target = _external_output(path, lane_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def _cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--gate", required=True, choices=("T1", "T2"))
    parser.add_argument("--batch", required=True)
    parser.add_argument("--lane-root", required=True, type=Path)
    parser.add_argument("--lane", required=True)
    parser.add_argument("--canonical-python", required=True, type=Path)
    parser.add_argument("--powershell", required=True, type=Path)
    parser.add_argument("--privilege", required=True, choices=("standard", "elevated"))
    parser.add_argument("--execution-owner", required=True)
    parser.add_argument("--serialized", required=True, choices=("true", "false"))
    parser.add_argument("--target-identity")
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args(argv)
    try:
        lane_root = arguments.lane_root.resolve()
        canonical_python = arguments.canonical_python.resolve()
        if canonical_python != Path(sys.executable).resolve():
            raise ContractError("execution module is not running under canonical Python")
        interpreter = f"{canonical_python}|{sys.version_info.major}.{sys.version_info.minor}"
        actual_context = ExecutionContext(
            lane_id=arguments.lane,
            worktree_identity=str(lane_root),
            privilege=PrivilegeLevel.parse(arguments.privilege, field="actual privilege"),
            interpreter_identity=interpreter,
            execution_owner=arguments.execution_owner,
            serialized=arguments.serialized == "true",
            target_identity=arguments.target_identity,
        )
        catalog_context = ExecutionContext(
            lane_id=actual_context.lane_id,
            worktree_identity=actual_context.worktree_identity,
            privilege=PrivilegeLevel.STANDARD,
            interpreter_identity=actual_context.interpreter_identity,
            execution_owner=actual_context.execution_owner,
            serialized=actual_context.serialized,
            target_identity=actual_context.target_identity,
        )
        catalog = representative_catalog(catalog_context)
        plan = EvidencePlan.from_dict(_strict_json_file(arguments.plan))
        output = _external_output(arguments.output, lane_root)
        receipt = execute_plan_batch(
            plan=plan,
            catalog=catalog,
            invocation_gate=arguments.gate,
            batch_id=arguments.batch,
            actual_context=actual_context,
            lane_root=lane_root,
            canonical_python=canonical_python,
            powershell_path=arguments.powershell.resolve(),
            source_probe=lambda: collect_development_changeset(
                lane_root, catalog.digest
            ).development_identity,
        )
        _write_atomic(output, canonical_json(receipt.to_dict()) + b"\n", lane_root)
        return 0 if receipt.provider_result.passed else 1
    except ContractError as error:
        print(f"[BLOCKED] {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
