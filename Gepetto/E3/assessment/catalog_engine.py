# ---
# Header_Standard: "V1.4"
# Title: "E3 Catalog Assessment Execution Engine"
# DocType: "Code"
# CodeType: "Adapter"
# System: "Gepetto"
# Component: "Gepetto.E3.CatalogAssessmentEngine"
# FilePath: "Gepetto/E3/assessment/catalog_engine.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Executes one pinned, registered inspect_evals catalog task behind the Gepetto assessment boundary."
# DocID: "bl134-ap2-catalog-execution-engine-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentExecution", "Gepetto.E3.AssessmentContracts", "Gepetto.E3.InspectAssessmentAdapter"]
# DependsOn: ["pip:inspect-ai", "pip:inspect-evals"]
# ---

"""Second assessment engine: a registered upstream catalog task, fully pinned.

The V1 engine (`inspect_adapter`) projects one Gepetto-authored prompt into a
single-sample Inspect task. This engine runs the opposite shape: a task Gepetto
did not author, resolved by name out of the installed `inspect_evals` catalog,
multi-sample, with upstream's own solver, scorer and metrics left untouched.

Three properties make that safe to treat as evidence.

*Pinned or refused.* A catalog task is only reproducible if every input that can
move underneath it is nailed down: the `inspect-evals` distribution version, the
upstream task version, the dataset revision, and the complete parameter set
including the upstream defaults the caller did not override. `CatalogTaskSpec`
holds all of them and hashes them into one fingerprint that travels into the
`AssessmentTask` and back out in the result. Anything upstream declares as a
floating asset is refused outright -- a floating dataset makes the declared
revision a claim rather than a fact.

*No second model.* Upstream tasks are written for a world where any scorer may
reach for a grader model. Gepetto measures exactly one subject over exactly one
endpoint, so a task that resolves a model of its own is refused before the eval
starts, never diagnosed afterwards from a surprising bill. `refuse_if_model_used`
is that gate.

*Upstream metrics, unreduced.* The result carries every metric upstream computed
plus a pointer to the primary one. Gepetto does not pick a headline, recompute,
or drop the rest; picking is a later decision and needs the full set to remain
available.
"""

from __future__ import annotations

import functools
import importlib.metadata as importlib_metadata
import inspect
import math
import re
import sys
import types
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Self

from inspect_ai import Task
from inspect_ai import eval as inspect_eval
from inspect_ai.log import list_eval_logs
from inspect_ai.model import GenerateConfig, Model, get_model
from inspect_ai.util import registry_create, registry_info
from inspect_evals.metadata import load_listing

from .contracts import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    ContractError,
    canonical_json,
)
from .execution import (
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentRecovery,
)

# One implementation authority for the Inspect log/identity primitives. Forking
# them into this module would give the two engines two ways to digest the same
# durable log, and nothing would fail when they drifted apart.
from .inspect_adapter import (
    InspectExecutionEngine,
    _durable_log_path,
    _file_digest,
    _generate_config,
    _identity,
    _inspect_api_key,
    _inspect_model_name,
    _plain,
    _read_durable_log,
)

ENGINE_NAME = "catalog"
SPEC_FINGERPRINT_KEY = "spec_fingerprint"
SPEC_DOMAIN = "assessment-catalog-task-spec-v1"

_EXTENSION_GROUP = "inspect_ai"
_MODEL_FACTORY = "get_model"
_PINNED_ASSET_STATE = "pinned"
_SCHEMA_VERSION = 1

# An upstream `download_and_verify` asset pins its dataset with a sha256 that
# lives as a module constant beside the task, not in the eval manifest. Reading
# it back is what turns `dataset_revision` from a declaration into a check.
_SHA256_LITERAL = re.compile(r"^[0-9a-f]{64}$")
# `Model` as a whole word, so `ModelOutput`, `ModelRole` and `ModelUsage` -- all
# legitimate in a clean task -- do not read as a grader model.
_MODEL_ANNOTATION = re.compile(r"\bModel\b")
_QUALIFIED_TASK_NAME = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)/([A-Za-z_][A-Za-z0-9_]*)$")

# The object graph behind a scorer is closures around closures; this bounds the
# walk without ever being reached by a task shaped like anything upstream ships.
_MAX_GRAPH_DEPTH = 12


def _freeze(value: Any, *, field: str) -> Any:
    """Freeze validated JSON data so a spec cannot drift after fingerprinting."""
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ContractError(f"{field} contains a non-finite number")
        return value
    if isinstance(value, Mapping):
        frozen: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractError(f"{field} contains a non-string object key")
            frozen[key] = _freeze(item, field=f"{field}.{key}")
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(
            _freeze(item, field=f"{field}[{index}]")
            for index, item in enumerate(value)
        )
    raise ContractError(
        f"{field} contains non-JSON value of type {type(value).__name__}"
    )


def _text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{field} must be a non-empty string")
    return value


def _positive(value: Any, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ContractError(f"{field} must be a positive integer")
    return value


@dataclass(frozen=True, slots=True)
class CatalogTaskSpec:
    """Every input that can move underneath one registered catalog task.

    `params` is complete, not a diff: the upstream defaults the caller did not
    override are written in, so an upstream release that changes a default
    changes the fingerprint instead of silently changing the run.
    """

    inspect_evals_version: str
    task_name: str
    task_version: str
    dataset_revision: str
    params: Mapping[str, Any]
    limit: int
    epochs: int
    seed: int
    shuffle: bool

    def __post_init__(self) -> None:
        _text(self.inspect_evals_version, field="spec.inspect_evals_version")
        _text(self.task_name, field="spec.task_name")
        if _QUALIFIED_TASK_NAME.fullmatch(self.task_name) is None:
            raise ContractError(
                "spec.task_name must be a registered '<package>/<task>' name, "
                f"not {self.task_name!r}"
            )
        _text(self.task_version, field="spec.task_version")
        if self.dataset_revision is None:
            raise ContractError(
                "spec.dataset_revision must be declared; an undeclared dataset "
                "revision makes the run unreproducible"
            )
        _text(self.dataset_revision, field="spec.dataset_revision")
        if self.params is not None and not isinstance(self.params, Mapping):
            raise ContractError("spec.params must be a JSON object")
        object.__setattr__(
            self, "params", _freeze(dict(self.params or {}), field="spec.params")
        )
        _positive(self.limit, field="spec.limit")
        _positive(self.epochs, field="spec.epochs")
        # Positive rather than merely integral: Inspect's `sample_shuffle` takes
        # `bool | int`, where a seed of 0 is indistinguishable from "do not
        # shuffle". A seed that can silently mean its own opposite is not a pin.
        _positive(self.seed, field="spec.seed")
        if not isinstance(self.shuffle, bool):
            raise ContractError("spec.shuffle must be a boolean")

    @property
    def package(self) -> str:
        """The registry package prefix, i.e. the catalog this task comes from."""
        return self.task_name.split("/", 1)[0]

    @property
    def bare_name(self) -> str:
        """The task name upstream knows it by, without the registry prefix."""
        return self.task_name.split("/", 1)[1]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_revision": self.dataset_revision,
            "epochs": self.epochs,
            "inspect_evals_version": self.inspect_evals_version,
            "limit": self.limit,
            "params": _plain_data(self.params),
            "schema_version": _SCHEMA_VERSION,
            "seed": self.seed,
            "shuffle": self.shuffle,
            "task_name": self.task_name,
            "task_version": self.task_version,
        }

    def fingerprint(self) -> str:
        """Domain-framed sha256 over the canonical JSON of the complete spec."""
        return _identity(SPEC_DOMAIN, self.to_dict())

    @classmethod
    def for_installed_task(
        cls,
        task_name: str,
        *,
        dataset_revision: str,
        limit: int,
        epochs: int,
        seed: int,
        shuffle: bool,
        params: Mapping[str, Any] | None = None,
    ) -> Self:
        """Complete a spec from the installed catalog, refusing anything unpinned.

        The caller states what it is choosing (overrides, run shape, the dataset
        revision it believes it is bound to); everything else -- the distribution
        version, the upstream task version, the remaining parameter defaults --
        is read off the installation so the spec cannot claim a pin the installed
        catalog does not actually have.
        """
        _text(task_name, field="task_name")
        match = _QUALIFIED_TASK_NAME.fullmatch(task_name)
        if match is None:
            raise ContractError(
                f"task_name must be a registered '<package>/<task>' name, not {task_name!r}"
            )
        package, bare_name = match.group(1), match.group(2)

        factory = _catalog_factory(package, bare_name)
        eval_metadata = _upstream_eval_metadata(bare_name)
        _refuse_unpinned_assets(task_name, eval_metadata)

        overrides = dict(params or {})
        complete = _complete_params(factory, overrides, task_name=task_name)
        pins = _upstream_dataset_pins(factory)
        if pins and dataset_revision not in pins:
            raise ContractError(
                f"declared dataset_revision {dataset_revision!r} is not one of the "
                f"pins the installed {task_name} declares: {sorted(pins)!r}"
            )
        if not pins and _requires_verified_download(eval_metadata):
            raise ContractError(
                f"{task_name} declares a verified download but exposes no dataset "
                "pin to check the declared revision against"
            )

        return cls(
            inspect_evals_version=importlib_metadata.version(
                package.replace("_", "-")
            ),
            task_name=task_name,
            task_version=str(getattr(eval_metadata, "version", "") or ""),
            dataset_revision=dataset_revision,
            params=complete,
            limit=limit,
            epochs=epochs,
            seed=seed,
            shuffle=shuffle,
        )


def _plain_data(value: Any) -> Any:
    """Unfreeze a spec value back to plain JSON data for hashing and reporting."""
    if isinstance(value, Mapping):
        return {key: _plain_data(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain_data(item) for item in value]
    return value


def _catalog_extension(package: str) -> types.ModuleType:
    """Load the catalog through the one mechanism Inspect activates it by.

    An external eval catalog reaches Inspect as a setuptools entry point in the
    `inspect_ai` group whose module registers the packaged tasks on import. That
    module is also where the task functions themselves are named, which is how a
    parameter default or a dataset pin can be read without constructing the task
    -- construction materialises the dataset, which is a network call.
    """
    for entry_point in importlib_metadata.entry_points().select(
        group=_EXTENSION_GROUP
    ):
        if entry_point.name == package:
            return entry_point.load()
    raise ContractError(
        f"no {_EXTENSION_GROUP!r} entry point named {package!r}; the catalog is "
        "not installed, so no task in it can be pinned"
    )


def _catalog_factory(package: str, bare_name: str) -> Any:
    extension = _catalog_extension(package)
    factory = getattr(extension, bare_name, None)
    if factory is None or not callable(factory):
        raise ContractError(
            f"{package!r} registers no task named {bare_name!r}"
        )
    return factory


def _upstream_eval_metadata(bare_name: str) -> Any:
    eval_metadata, task_metadata = load_listing().find_task(bare_name)
    if eval_metadata is None or task_metadata is None:
        raise ContractError(
            f"the installed catalog listing declares no task {bare_name!r}"
        )
    return eval_metadata


def _refuse_unpinned_assets(task_name: str, eval_metadata: Any) -> None:
    """Refuse a task whose dataset upstream itself declares as moving."""
    unpinned = [
        f"{getattr(asset, 'source', None)} ({_enum_value(getattr(asset, 'state', None))})"
        for asset in getattr(eval_metadata, "external_assets", ()) or ()
        if _enum_value(getattr(asset, "state", None)) != _PINNED_ASSET_STATE
    ]
    if unpinned:
        raise ContractError(
            f"{task_name} depends on assets the catalog does not pin: {unpinned!r}"
        )


def _requires_verified_download(eval_metadata: Any) -> bool:
    return any(
        _enum_value(getattr(asset, "fetch_method", None)) == "download_and_verify"
        for asset in getattr(eval_metadata, "external_assets", ()) or ()
    )


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _upstream_dataset_pins(factory: Any) -> frozenset[str]:
    """The sha256 dataset pins declared beside the task definition."""
    module = sys.modules.get(getattr(factory, "__module__", "") or "")
    if module is None:
        return frozenset()
    return frozenset(
        value
        for name, value in vars(module).items()
        if not name.startswith("__")
        and isinstance(value, str)
        and _SHA256_LITERAL.fullmatch(value) is not None
    )


def _complete_params(
    factory: Any, overrides: Mapping[str, Any], *, task_name: str
) -> dict[str, Any]:
    """Write the upstream defaults in beside the overrides, refusing surprises."""
    try:
        signature = inspect.signature(factory)
    except (TypeError, ValueError) as error:
        raise ContractError(
            f"{task_name} exposes no inspectable parameter contract: {error}"
        ) from error

    complete: dict[str, Any] = {}
    for name, parameter in signature.parameters.items():
        if parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            raise ContractError(
                f"{task_name} takes variadic parameters, so its parameter set "
                "cannot be frozen completely"
            )
        if name in overrides:
            complete[name] = overrides[name]
        elif parameter.default is not inspect.Parameter.empty:
            complete[name] = parameter.default
        else:
            raise ContractError(
                f"{task_name} parameter {name!r} has no upstream default and was "
                "not supplied; the parameter set would be incomplete"
            )

    unknown = sorted(set(overrides) - set(signature.parameters))
    if unknown:
        raise ContractError(
            f"{task_name} has no parameters named {unknown!r}"
        )
    return complete


def _code_resolves_a_model(code: types.CodeType) -> bool:
    """Whether this code object, or anything nested in it, names `get_model`.

    `co_names` carries every global and attribute name the body references, so
    this sees `get_model()`, `get_model("x")` and `model.get_model()` alike, and
    sees them whether the call sits in the function body or in an inner `async
    def` that only runs at score time. It is deliberately name-based and
    deliberately fail-closed: a task that merely mentions the model factory is
    refused rather than run and explained afterwards.
    """
    if _MODEL_FACTORY in code.co_names:
        return True
    return any(
        isinstance(const, types.CodeType) and _code_resolves_a_model(const)
        for const in code.co_consts
    )


def _annotation_mentions_model(annotation: Any) -> bool:
    if annotation is inspect.Parameter.empty or annotation is None:
        return False
    if annotation is Model:
        return True
    if isinstance(annotation, str):
        return _MODEL_ANNOTATION.search(annotation) is not None
    name = getattr(annotation, "__name__", None)
    if isinstance(name, str) and name == "Model":
        return True
    return any(
        _annotation_mentions_model(arg)
        for arg in getattr(annotation, "__args__", ()) or ()
    )


def _signature_takes_a_model(callable_object: Any) -> bool:
    try:
        signature = inspect.signature(callable_object)
    except (TypeError, ValueError):
        return False
    return any(
        _annotation_mentions_model(parameter.annotation)
        for parameter in signature.parameters.values()
    )


def _walk_for_model_use(
    value: Any,
    path: str,
    seen: set[int],
    alive: list[Any],
    findings: list[str],
    depth: int,
) -> None:
    if value is None or depth > _MAX_GRAPH_DEPTH:
        return
    if id(value) in seen:
        return
    seen.add(id(value))
    # Ids are only unique among live objects; holding a reference keeps the
    # cycle guard from confusing a freed object with a later one.
    alive.append(value)

    if isinstance(value, Model):
        findings.append(f"{path} is a bound Model")
        return
    if isinstance(value, (str, bytes, bytearray, int, float, bool, types.ModuleType)):
        return

    if isinstance(value, functools.partial):
        _walk_for_model_use(value.func, f"{path}.func", seen, alive, findings, depth + 1)
        for index, argument in enumerate(value.args):
            _walk_for_model_use(
                argument, f"{path}.args[{index}]", seen, alive, findings, depth + 1
            )
        for name, argument in (value.keywords or {}).items():
            _walk_for_model_use(
                argument, f"{path}.keywords[{name}]", seen, alive, findings, depth + 1
            )
        return

    if isinstance(value, (list, tuple, set, frozenset)):
        for index, item in enumerate(value):
            _walk_for_model_use(
                item, f"{path}[{index}]", seen, alive, findings, depth + 1
            )
        return
    if isinstance(value, Mapping):
        for name, item in value.items():
            _walk_for_model_use(
                item, f"{path}[{name!r}]", seen, alive, findings, depth + 1
            )
        return

    if callable(value):
        target = inspect.unwrap(value)
        code = getattr(target, "__code__", None)
        if code is not None and _code_resolves_a_model(code):
            findings.append(f"{path} resolves a model through {_MODEL_FACTORY}()")
        if _signature_takes_a_model(target):
            findings.append(f"{path} takes a Model-typed parameter")
        for index, cell in enumerate(getattr(target, "__closure__", None) or ()):
            try:
                contents = cell.cell_contents
            except ValueError:  # an empty cell in a recursive closure
                continue
            _walk_for_model_use(
                contents, f"{path}.closure[{index}]", seen, alive, findings, depth + 1
            )
        bound_to = getattr(value, "__self__", None)
        if bound_to is not None:
            _walk_for_model_use(
                bound_to, f"{path}.__self__", seen, alive, findings, depth + 1
            )

    # A registered scorer carries its metrics as registry metadata rather than
    # as an attribute, so the graph continues through there.
    try:
        info = registry_info(value)
    except Exception:
        info = None
    if info is not None and info.metadata:
        _walk_for_model_use(
            dict(info.metadata),
            f"{path}.registry_metadata",
            seen,
            alive,
            findings,
            depth + 1,
        )

    if not callable(value) and hasattr(value, "__dict__"):
        for name, item in vars(value).items():
            _walk_for_model_use(
                item, f"{path}.{name}", seen, alive, findings, depth + 1
            )


def refuse_if_model_used(task: Task) -> None:
    """Refuse a catalog task that would reach for a model of its own.

    Gepetto measures one subject over one endpoint. An upstream task that grades
    with a second model, or that binds a model into its own definition, produces
    numbers about two models and a bill for both. The walk is transitive because
    the usual shape is indirect: a cascade scorer holding a graded scorer holding
    the factory call, reached through closure cells rather than attributes.

    Raises `ContractError` before the eval starts -- this is a property of the
    task definition, so there is no reason to discover it from a running eval.
    """
    if not isinstance(task, Task):
        raise ContractError("refuse_if_model_used expects an Inspect Task")

    seen: set[int] = set()
    alive: list[Any] = []
    findings: list[str] = []
    for attribute in (
        "model",
        "model_roles",
        "setup",
        "solver",
        "cleanup",
        "scorer",
        "metrics",
        "sample_source",
    ):
        _walk_for_model_use(
            getattr(task, attribute, None),
            f"task.{attribute}",
            seen,
            alive,
            findings,
            0,
        )
    if findings:
        raise ContractError(
            f"catalog task {task.name!r} resolves its own model, which would "
            f"measure something other than the subject: {findings!r}"
        )


def catalog_assessment_task(
    spec: CatalogTaskSpec, *, dimension: str
) -> AssessmentTask:
    """The Gepetto task contract for one catalog spec, carrying its fingerprint."""
    if not isinstance(spec, CatalogTaskSpec):
        raise ContractError("catalog_assessment_task expects a CatalogTaskSpec")
    _text(dimension, field="dimension")
    return AssessmentTask.create(
        task_id=spec.task_name,
        task_version=spec.task_version,
        dimension=dimension,
        inputs={
            SPEC_FINGERPRINT_KEY: spec.fingerprint(),
            "catalog_spec": spec.to_dict(),
        },
        assets={
            "catalog_package": spec.package,
            "dataset_revision": spec.dataset_revision,
            "inspect_evals_version": spec.inspect_evals_version,
            "task_name": spec.task_name,
        },
        expected=None,
    )


class CatalogExecutionEngine:
    """Run one pinned registered catalog task against one served endpoint."""

    def __init__(self, specs: Iterable[CatalogTaskSpec]) -> None:
        indexed: dict[str, CatalogTaskSpec] = {}
        for spec in specs:
            if not isinstance(spec, CatalogTaskSpec):
                raise ContractError("engine specs must be CatalogTaskSpec values")
            fingerprint = spec.fingerprint()
            if fingerprint in indexed:
                raise ContractError(
                    f"duplicate catalog spec for {spec.task_name}"
                )
            indexed[fingerprint] = spec
        if not indexed:
            raise ContractError("a catalog engine needs at least one task spec")
        self._specs = MappingProxyType(indexed)
        self._v1 = InspectExecutionEngine()
        self._endpoint: str | None = None

    @property
    def specs(self) -> Mapping[str, CatalogTaskSpec]:
        """The pinned specs this engine will run, keyed by fingerprint."""
        return self._specs

    def preflight_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> AssessmentExecutionTarget:
        """Bind the served model the same way V1 does; one endpoint owns both.

        The preflight question -- which model id is this endpoint actually
        serving, and at what context length -- is not engine-specific, and a
        second implementation of it would be a second answer.
        """
        self.validate_target(subject=subject, target=target)
        return self._v1.preflight_target(subject=subject, target=target)

    def validate_target(
        self,
        *,
        subject: AssessmentSubject,
        target: AssessmentExecutionTarget,
    ) -> None:
        """Fail before execution, and hold the engine to exactly one endpoint.

        One engine instance measures one subject over one endpoint for its whole
        life. Allowing a second endpoint would let a run's samples land on two
        different servings while every identity in the result still claims one.
        """
        self._v1.validate_target(subject=subject, target=target)
        if self._endpoint is None:
            self._endpoint = target.endpoint
        elif target.endpoint != self._endpoint:
            raise AssessmentExecutionError(
                f"catalog engine is bound to endpoint {self._endpoint!r} and "
                f"cannot also execute against {target.endpoint!r}"
            )

    def recover_completed(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentRecovery | None:
        """Remap the one completed log this run's scratch directory holds.

        The scratch directory is per run id, so any completed log in it belongs
        to this run. A log in there that does not match the subject and task is
        not something to skip past -- it means the directory is not what the
        caller thinks it is.
        """
        self.validate_target(subject=subject, target=target)
        spec = self._spec_for(task)
        evidence_dir = Path(evidence_dir)
        if not evidence_dir.exists():
            return None
        if not evidence_dir.is_dir():
            raise AssessmentExecutionError(
                f"catalog evidence path is not a directory: {evidence_dir}"
            )
        try:
            listing = list_eval_logs(
                str(evidence_dir), recursive=True, descending=False
            )
        except Exception as error:
            raise AssessmentExecutionError(
                f"catalog durable evidence listing failed: {error}"
            ) from error

        candidates: list[tuple[Any, Path]] = []
        for info in sorted(listing, key=lambda item: item.name):
            log_path = _durable_log_path(getattr(info, "name", None))
            log = _read_durable_log(log_path)
            status = _enum_value(getattr(log, "status", None))
            if status == "started":
                continue
            if status not in {"success", "error"}:
                raise AssessmentExecutionError(
                    f"catalog durable log has unsupported completed status "
                    f"{status!r}: {log_path}"
                )
            metadata = _plain(getattr(log, "metadata", {}))
            recorded_task = (
                metadata.get("assessment_task") if isinstance(metadata, Mapping) else None
            )
            if (
                not isinstance(metadata, Mapping)
                or metadata.get("assessment_subject") != subject.to_dict()
                or not isinstance(recorded_task, Mapping)
                or recorded_task.get("task_identity") != task.task_identity
                or metadata.get(SPEC_FINGERPRINT_KEY) != spec.fingerprint()
            ):
                raise AssessmentExecutionError(
                    f"catalog durable evidence conflicts with task scope: {log_path}"
                )
            candidates.append((log, log_path))

        if not candidates:
            return None
        if len(candidates) != 1:
            locations = sorted(str(item[1]) for item in candidates)
            raise AssessmentExecutionError(
                f"catalog durable evidence is ambiguous for {task.task_id}: {locations}"
            )
        log, log_path = candidates[0]
        return AssessmentRecovery(
            result=self._map_result(
                subject=subject, task=task, spec=spec, log=log, log_path=log_path
            ),
            source_location=log_path.resolve(),
        )

    def execute(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        target: AssessmentExecutionTarget,
        evidence_dir: Path,
    ) -> AssessmentResult:
        """Resolve, verify and run one registered catalog task."""
        self.validate_target(subject=subject, target=target)
        spec = self._spec_for(task)
        inspect_task = self.construct(spec)

        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        config = _generate_config(subject).merge(GenerateConfig(seed=spec.seed))
        model_name = _inspect_model_name(subject, target)

        try:
            model = get_model(
                model_name,
                base_url=target.endpoint,
                api_key=_inspect_api_key(subject, target),
                config=config,
                memoize=False,
            )
            # Identity travels on the log, not beside it: recovery reads these
            # back out of the durable log and re-checks them, and a log that
            # outlives the process it came from still says what it measured.
            inspect_task.metadata = dict(inspect_task.metadata or {}) | {
                "assessment_subject": subject.to_dict(),
                "assessment_task": task.to_dict(),
                SPEC_FINGERPRINT_KEY: spec.fingerprint(),
            }
            logs = inspect_eval(
                inspect_task,
                model=model,
                limit=spec.limit,
                epochs=spec.epochs,
                sample_shuffle=spec.seed if spec.shuffle else False,
                display="none",
                log_dir=str(evidence_dir),
                log_format="json",
                log_samples=True,
            )
        except Exception as error:
            if isinstance(error, (AssessmentExecutionError, ContractError)):
                raise
            raise AssessmentExecutionError(
                f"catalog execution failed before a durable result was returned: {error}"
            ) from error

        if len(logs) != 1:
            raise AssessmentExecutionError(
                f"catalog eval returned {len(logs)} logs for one assessment task"
            )
        location = getattr(logs[0], "location", None)
        if not isinstance(location, str) or not location:
            raise AssessmentExecutionError("catalog result has no durable log location")
        log_path = _durable_log_path(location)
        if not log_path.is_absolute():
            log_path = evidence_dir / log_path
        if not log_path.is_file():
            raise AssessmentExecutionError(
                f"catalog durable log does not exist: {log_path}"
            )
        return self._map_result(
            subject=subject,
            task=task,
            spec=spec,
            log=_read_durable_log(log_path),
            log_path=log_path,
        )

    def construct(self, spec: CatalogTaskSpec) -> Task:
        """Build the registered task from the spec, or refuse it.

        Resolution goes through Inspect's own registry (`registry_create`), which
        is what activates the catalog's entry point, so a task reachable here is
        a task Inspect would have run. Construction materialises the dataset, so
        everything cheap enough to check first -- the version, the parameter set
        -- is checked before the call, and the model refusal immediately after,
        while the eval still has not started.
        """
        if not isinstance(spec, CatalogTaskSpec):
            raise ContractError("construct expects a CatalogTaskSpec")
        installed = importlib_metadata.version(spec.package.replace("_", "-"))
        if installed != spec.inspect_evals_version:
            raise ContractError(
                f"spec pins {spec.package} {spec.inspect_evals_version} but "
                f"{installed} is installed"
            )
        factory = _catalog_factory(spec.package, spec.bare_name)
        _refuse_unpinned_assets(
            spec.task_name, _upstream_eval_metadata(spec.bare_name)
        )
        _complete_params(factory, dict(_plain_data(spec.params)), task_name=spec.task_name)
        pins = _upstream_dataset_pins(factory)
        if pins and spec.dataset_revision not in pins:
            raise ContractError(
                f"spec pins dataset revision {spec.dataset_revision!r} but the "
                f"installed {spec.task_name} declares {sorted(pins)!r}"
            )

        try:
            task = registry_create(
                "task", spec.task_name, **_plain_data(spec.params)
            )
        except LookupError as error:
            raise ContractError(
                f"{spec.task_name} is not registered with Inspect: {error}"
            ) from error
        except TypeError as error:
            raise ContractError(
                f"{spec.task_name} rejected the pinned parameter set: {error}"
            ) from error
        if not isinstance(task, Task):
            raise ContractError(
                f"{spec.task_name} resolved to {type(task).__name__}, not a Task"
            )

        observed = _observed_task_version(task)
        if observed != spec.task_version:
            raise ContractError(
                f"spec pins {spec.task_name} version {spec.task_version!r} but the "
                f"installed task constructs as {observed!r}"
            )
        refuse_if_model_used(task)
        return task

    def _spec_for(self, task: AssessmentTask) -> CatalogTaskSpec:
        if not isinstance(task, AssessmentTask):
            raise AssessmentExecutionError("task must be an AssessmentTask")
        fingerprint = task.inputs.get(SPEC_FINGERPRINT_KEY)
        if not isinstance(fingerprint, str) or not fingerprint:
            raise ContractError(
                f"task.inputs.{SPEC_FINGERPRINT_KEY} must name the pinned catalog spec"
            )
        spec = self._specs.get(fingerprint)
        if spec is None:
            raise ContractError(
                f"no pinned catalog spec matches fingerprint {fingerprint!r}"
            )
        return spec

    def _map_result(
        self,
        *,
        subject: AssessmentSubject,
        task: AssessmentTask,
        spec: CatalogTaskSpec,
        log: Any,
        log_path: Path,
    ) -> AssessmentResult:
        """Map one persisted multi-sample catalog log into the Gepetto contract."""
        eval_spec = getattr(log, "eval", None)
        stats = getattr(log, "stats", None)
        if eval_spec is None or stats is None:
            raise AssessmentExecutionError("catalog log lacks eval or stats identity")

        run_id = getattr(eval_spec, "run_id", None)
        started_at = getattr(stats, "started_at", None)
        completed_at = getattr(stats, "completed_at", None)
        if not all(
            isinstance(item, str) and item
            for item in (run_id, started_at, completed_at)
        ):
            raise AssessmentExecutionError(
                "catalog log lacks canonical run or timing identity"
            )

        log_path = Path(log_path)
        if not log_path.is_file():
            raise AssessmentExecutionError(f"catalog log does not exist: {log_path}")
        log_identity = _file_digest(log_path)

        samples: Sequence[Any] = getattr(log, "samples", None) or ()
        results = getattr(log, "results", None)
        status = _enum_value(getattr(log, "status", None))
        error = _plain(getattr(log, "error", None))

        execution_payload = {
            "engine": ENGINE_NAME,
            "log_identity": log_identity,
            "run_id": run_id,
            "spec_fingerprint": spec.fingerprint(),
            "subject_identity": subject.subject_identity,
            "task_identity": task.task_identity,
        }
        observation = {
            "schema_version": _SCHEMA_VERSION,
            "status": status,
            "metrics": _upstream_metrics(results),
            "primary_metric": _primary_metric_pointer(results),
            "n_samples": _distinct_sample_count(samples, results),
            "n_epochs": _configured_epochs(eval_spec),
            "n_capped": _capped_sample_count(samples),
            "reasoning_present": _reasoning_present(samples),
            "error": error,
            "error_identity": (
                _identity(
                    "assessment-execution-error-v1",
                    {**execution_payload, "error": error},
                )
                if error is not None
                else None
            ),
        }
        provenance = {
            "engine": ENGINE_NAME,
            "engine_versions": {
                "inspect_ai": importlib_metadata.version("inspect-ai"),
                spec.package: spec.inspect_evals_version,
            },
            "spec_fingerprint": spec.fingerprint(),
            "log_identity": log_identity,
            "catalog_spec": spec.to_dict(),
            "execution_identity": _identity(
                "assessment-execution-v1", execution_payload
            ),
            "inspect": {
                "eval": _plain(eval_spec),
                "plan": _plain(getattr(log, "plan", None)),
                "results": _plain(results),
                "stats": _plain(stats),
                "metadata": _plain(getattr(log, "metadata", {})),
            },
            "log": {
                "format": log_path.suffix.lstrip(".") or "unknown",
                "identity": log_identity,
                "name": log_path.name,
            },
            "subject": {
                "hardware_provenance": _plain(subject.hardware_provenance),
                "model_revision": subject.model_revision,
                "container_identity": subject.container_identity,
            },
        }
        return AssessmentResult.create(
            subject=subject,
            task=task,
            observation=observation,
            output=_outcome_counts(samples),
            run_id=run_id,
            started_at=started_at,
            completed_at=completed_at,
            provenance=provenance,
        )


def _observed_task_version(task: Task) -> str:
    """The version the constructed task actually carries.

    Upstream records two versions: a full one (`2-B`: comparability plus
    interface) in task metadata, and the comparability half on `Task.version`.
    The full one is the stricter pin, so it wins where the task publishes it.
    """
    metadata = task.metadata or {}
    full = metadata.get("full_task_version") if isinstance(metadata, Mapping) else None
    if isinstance(full, str) and full:
        return full
    return str(task.version)


def _upstream_metrics(results: Any) -> dict[str, Any]:
    """Every metric upstream computed, per score, unreduced and unrenamed."""
    metrics: dict[str, Any] = {}
    for score in getattr(results, "scores", None) or ():
        entry = {
            "scorer": getattr(score, "scorer", None),
            "reducer": getattr(score, "reducer", None),
            "params": _plain(getattr(score, "params", None)),
            "scored_samples": getattr(score, "scored_samples", None),
            "unscored_samples": getattr(score, "unscored_samples", None),
            "values": {
                str(name): {
                    "value": _plain(getattr(metric, "value", None)),
                    "group": getattr(metric, "group", None),
                    "params": _plain(getattr(metric, "params", None)),
                }
                for name, metric in (getattr(score, "metrics", None) or {}).items()
            },
        }
        metrics[str(getattr(score, "name", None))] = entry
    return metrics


def _primary_metric_pointer(results: Any) -> dict[str, Any] | None:
    """Where the primary metric lives, not what it is.

    Gepetto does not choose a headline; it records the one upstream declared so
    a later consumer can dereference it and still see the full set beside it.
    """
    headline = getattr(results, "headline", None)
    if headline is None:
        return None
    return {
        "metric": getattr(headline, "metric", None),
        "reducer": getattr(headline, "reducer", None),
        "score": getattr(headline, "score", None),
        "scorer": getattr(headline, "scorer", None),
    }


def _configured_epochs(eval_spec: Any) -> int:
    config = getattr(eval_spec, "config", None)
    epochs = getattr(config, "epochs", None)
    return epochs if isinstance(epochs, int) and not isinstance(epochs, bool) else 1


def _distinct_sample_count(samples: Sequence[Any], results: Any) -> int:
    """Dataset samples the run covered, which epochs multiply but do not widen."""
    if samples:
        return len(
            {
                str(getattr(sample, "id", None) or index)
                for index, sample in enumerate(samples)
            }
        )
    total = getattr(results, "total_samples", None)
    return total if isinstance(total, int) else 0


def _capped_sample_count(samples: Sequence[Any]) -> int:
    """Samples that stopped at a boundary rather than at an answer.

    Two boundaries, counted together because they are the same fact from two
    sides: an Inspect sample limit (token, message, time, working, cost), and a
    generation that ran out of output tokens. The second matters for a reasoning
    subject, whose visible answer is the last thing it writes -- truncate it and
    the sample scores as wrong while actually being unfinished.

    A capped sample is unfinished evidence, not a wrong answer, so this count is
    an execution-boundary fact and never a quality metric: it says how much of
    the run to distrust, not how well the subject did.
    """
    capped = 0
    for sample in samples:
        if getattr(sample, "limit", None) is not None:
            capped += 1
            continue
        choices = getattr(getattr(sample, "output", None), "choices", None) or ()
        if any(
            getattr(choice, "stop_reason", None) in {"max_tokens", "model_length"}
            for choice in choices
        ):
            capped += 1
    return capped


def _has_reasoning_content(message: Any) -> bool:
    if not isinstance(message, Mapping):
        return False
    if message.get("reasoning"):
        return True
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(part, Mapping) and part.get("type") == "reasoning"
        for part in content
    )


def _reasoning_present(samples: Sequence[Any]) -> bool:
    """Whether any sample carried separately-represented reasoning content.

    Three places, because no single one is reliable across runtimes: a reported
    reasoning-token count, the completion the run is scored on, and the
    transcript. vLLM's OpenAI surface reports no reasoning tokens at all, so a
    token-count-only check would call a visibly reasoning subject silent.
    """
    for sample in samples:
        for usage in (_plain(getattr(sample, "model_usage", None)) or {}).values():
            if isinstance(usage, Mapping) and usage.get("reasoning_tokens"):
                return True
        output = _plain(getattr(sample, "output", None)) or {}
        for choice in (output.get("choices") if isinstance(output, Mapping) else None) or ():
            if isinstance(choice, Mapping) and _has_reasoning_content(
                choice.get("message")
            ):
                return True
        if any(
            _has_reasoning_content(message)
            for message in _plain(getattr(sample, "messages", None)) or ()
        ):
            return True
    return False


def _outcome_counts(samples: Sequence[Any]) -> dict[str, Any]:
    """How the run's samples came out, counted per scorer.

    The counts are over score values as upstream wrote them; a non-scalar value
    is keyed by its canonical JSON so a structured score still aggregates
    deterministically instead of by `repr`.
    """
    counts: dict[str, dict[str, int]] = {}
    errors = 0
    unscored = 0
    for sample in samples:
        if getattr(sample, "error", None) is not None:
            errors += 1
        scores = _plain(getattr(sample, "scores", None)) or {}
        if not scores:
            unscored += 1
            continue
        for scorer_name, score in scores.items():
            value = score.get("value") if isinstance(score, Mapping) else score
            key = (
                value
                if isinstance(value, str)
                else canonical_json(value).decode("utf-8")
            )
            bucket = counts.setdefault(str(scorer_name), {})
            bucket[key] = bucket.get(key, 0) + 1
    return {
        "schema_version": _SCHEMA_VERSION,
        "counts": counts,
        "errors": errors,
        "unscored": unscored,
    }
