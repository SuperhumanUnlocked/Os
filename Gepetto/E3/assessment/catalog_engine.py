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

Four properties make that safe to treat as evidence.

*Pinned or refused.* A catalog task is only reproducible if every input that can
move underneath it is nailed down: the `inspect-evals` distribution version, the
upstream task version, the dataset, and the complete parameter set including the
upstream defaults the caller did not override. `CatalogTaskSpec` holds all of
them and hashes them into one fingerprint that travels into the `AssessmentTask`
and back out in the result. Anything upstream declares as a floating asset is
refused outright -- a floating dataset makes the declared revision a claim rather
than a fact.

*Measured, not declared.* A declared dataset revision is the weaker half of that.
It names an upstream file; it does not say what the construction came out as, and
two of the four portfolio tasks permute their answer choices with an unseeded RNG
at construction time, so the same revision yields a different dataset every run.
So the spec pins three facts instead of one: what upstream declares
(`upstream_dataset_revision`, informational), the seed that fixes the
permutation (`choice_order_seed`), and a digest of the dataset the run actually
materialized (`materialized_dataset_digest`, the identity). `construct` reaches
that digest through a canonicalize-then-seeded-shuffle seam, and `execute`
recomputes it and refuses a mismatch before the eval starts.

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
    ExecutionDeadline,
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
DATASET_DOMAIN = "assessment-materialized-dataset-v1"
DATASET_DIGEST_KEY = "materialized_dataset_digest"

_EXTENSION_GROUP = "inspect_ai"
_MODEL_FACTORY = "get_model"
_PINNED_ASSET_STATE = "pinned"
# The observation/output mapping schema, versioned separately from the spec
# payload below: what a persisted log maps to moves independently of what a
# spec pins.
_SCHEMA_VERSION = 1
# The spec payload schema, versioned separately because it did move. V1 pinned
# one `dataset_revision`; V2 pins the upstream declaration and the materialized
# dataset as two different facts, plus the seed that produced the second. A V1
# spec payload cannot be read forward -- the two new facts were never recorded --
# so the version is what says so rather than a silent field mismatch.
_SPEC_SCHEMA_VERSION = 2

# An upstream dataset pin lives as a module constant beside the task, not in the
# eval manifest, and upstream writes it in two widths: a `download_and_verify`
# asset pins a content sha256 (64 hex), while a dataset loaded from a revision
# pins that revision (40 hex, a git object id). Reading either back is what lets
# `upstream_dataset_revision` record what upstream declared. Measured on
# `inspect_evals` 0.19.0: `gpqa_diamond` declares the 64-hex form,
# `truthfulqa`/`ifeval`/`bfcl` the 40-hex one, and no module declares two.
_HEX_PIN_LITERAL = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_DIGEST_LITERAL = re.compile(r"^sha256:[0-9a-f]{64}$")

# Connection concurrency is a Gepetto-owned execution
# parameter, like `limit` and `epochs` -- not a Subject property. It used to be
# reachable only through `AssessmentSubject.sampling_parameters`, which is the
# wrong owner twice over: it put run control inside `subject_identity`, so two
# runs of the same Subject at different concurrency looked like two Subjects, and
# it let a throughput knob change a measurement identity.
#
# It lives on the engine rather than on the spec because of what it does and does
# not change. `limit` and `epochs` change what is measured, so they belong in the
# fingerprint. Concurrency changes only how fast the same measurement is taken, so
# putting it in the fingerprint would give two runs that measured the same thing
# two different identities.
#
# One fixed value for every Subject, and for the campaign that value is 8. Fixing
# it is what makes quality numbers comparable: two Subjects measured at different
# concurrency are not measured under the same load, so the value is a campaign
# constant rather than a per-run choice.
#
# It is 8 and not 1 because a quality run is not where latency comes from. The
# wall-clock of a concurrent run is not a latency measurement -- a per-sample
# duration taken at concurrency 8 includes queueing behind up to seven other
# generations, so reading it as the Subject's latency would be reading the
# harness. Latency and TTCR come only from a separate sequential run, and
# throughput and concurrency scaling are their own operational evidence; each is
# taken by passing an explicit override here. Freed from having to serve as a
# latency probe, the quality run is set where it finishes in reasonable
# wall-clock.
QUALITY_MAX_CONNECTIONS = 8
# The wall-clock budget one generation gets, and the second execution parameter
# Gepetto owns. It travels the same channel as the connection
# limit for the same reason: it changes how a measurement is taken, never what is
# measured, so it belongs on the engine and never inside `subject_identity`.
#
# Why it has to exist at all. Gepetto never passed Inspect a request timeout, so
# Inspect's own default fired instead -- a 600 s HTTP deadline on the model
# client. A generation that ran longer came back as `openai.APITimeoutError` with
# an empty completion, and an empty completion scores as a wrong answer. That
# turns "this build is slower" into "this build is less capable", which is a
# measurement defect twice over: throughput is already its own metric, and the
# quality number loses points for something it does not measure. Measured on
# `unsloth` on 2026-09-13, `inspect_evals/gpqa_diamond` spent ~68 minutes that
# way and returned no usable result.
#
# THE DERIVATION, and the canonical statement of it -- `inspect_adapter`'s V1
# budget is the same number and points here rather than restating it. From
# measurement and not from taste:
#
#   * A completion cannot exceed `max_tokens`, which is 65536 subject-wide.
#   * The slowest decode rate measured anywhere in the campaign on a generation
#     that actually decoded is 8.868 tok/s -- 4202 output tokens in 473.8 s of
#     working time, `inspect_evals/gpqa_diamond` at concurrency 8. The sequential
#     V1 tasks on the same build run 9.16-9.99 tok/s, so the concurrent figure is
#     the binding one.
#   * A full-length completion at that rate needs 65536 / 8.868 = 7390 s.
#   * Prefill is charged on top: the longest long-context call measured is 303.8 s
#     at a 189988-token prompt, ~455 s once scaled to the slowest build. Worst
#     case for one request is therefore ~7845 s.
#   * 18000 s is 5 hours: 2.4x the decode floor and 2.3x the worst-case request.
#     The margin is what makes the claim hold for a build slower than any measured
#     so far, which is the whole point of a budget derived from the slowest one.
#
# Erring long is close to free and erring short is the defect being fixed. The
# budget only ever fires when something is already wrong, no attempt is retried
# into a second one (see below), and the in-flight generations time out together
# -- so a wedged endpoint costs this once, not once per sample. After this,
# `max_tokens` is the only limit that may cut a generation short.
QUALITY_GENERATION_TIMEOUT_SECONDS = 18000
# The keys the Subject may not carry, because they now have their own channel.
# Left as a named set rather than inline strings: these are the sampling keys
# Gepetto owns, and a third would be added here.
_ENGINE_OWNED_SAMPLING_KEYS = frozenset({"max_connections", "timeout"})
# `Model` as a whole word, so `ModelOutput`, `ModelRole` and `ModelUsage` -- all
# legitimate in a clean task -- do not read as a grader model.
_MODEL_ANNOTATION = re.compile(r"\bModel\b")
_QUALIFIED_TASK_NAME = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)/([A-Za-z_][A-Za-z0-9_]*)$")

# The object graph behind a scorer is closures around closures; this bounds the
# walk without ever being reached by a task shaped like anything upstream ships.
_MAX_GRAPH_DEPTH = 12


class UnsupportedCanonicalSampleShape(ContractError):
    """`UNSUPPORTED_CANONICAL_SAMPLE_SHAPE` -- a sample the digest will not hash.

    A `ContractError` subclass so it refuses exactly like every other pinning
    failure: raised before the eval starts, and passed through `execute()`'s
    error funnel unchanged rather than reported as an execution failure.

    The digest is a positive projection -- it hashes named, typed material and
    refuses everything else -- because the alternative fails in the one direction
    that matters. A projection that skipped what it did not recognise would hash
    two different datasets to the same value, and a pin that cannot tell two
    datasets apart is not a pin.
    """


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

    The dataset is pinned by three fields rather than one, because V1's single
    `dataset_revision` conflated a declaration with a fact. What upstream says it
    loaded (`upstream_dataset_revision`) is not checkable for most tasks -- three
    of the four portfolio tasks declare a git revision, one declares a content
    sha256, and neither tells you what the constructed dataset came out as. What
    the dataset actually materialized to (`materialized_dataset_digest`) is
    measurable, and it is the identity. `choice_order_seed` is the third because
    the digest is only reproducible if the permutation that produced it is: two
    upstream tasks shuffle their answer choices unseeded at construction time, so
    without a declared seed the digest would differ every run.
    """

    inspect_evals_version: str
    task_name: str
    task_version: str
    # What upstream declares beside the task, when it declares anything:
    # informational provenance, checked against the installation when present,
    # never the reproducibility guarantee. `None` is honest for a task that
    # declares no pin at all.
    upstream_dataset_revision: str | None
    # The permutation that produced the digest. `None` means, and is only valid
    # for, a dataset no sample of which carries choices -- enforced against the
    # real dataset in `materialize_dataset`, since a spec alone cannot know.
    choice_order_seed: int | None
    # The identity. Mandatory and never `None`: a catalog run whose dataset is
    # not digested is not reproducible evidence, whatever else is pinned.
    materialized_dataset_digest: str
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
        if self.upstream_dataset_revision is not None:
            _text(
                self.upstream_dataset_revision,
                field="spec.upstream_dataset_revision",
            )
        if self.choice_order_seed is not None:
            # Positive for the same reason `seed` is: a seed that can be
            # confused with its own absence is not a pin, and `None` already
            # carries the "no choices to order" meaning.
            _positive(self.choice_order_seed, field="spec.choice_order_seed")
        if not isinstance(self.materialized_dataset_digest, str) or (
            _DIGEST_LITERAL.fullmatch(self.materialized_dataset_digest) is None
        ):
            raise ContractError(
                "spec.materialized_dataset_digest must be a canonical "
                "'sha256:<64 hex>' digest of the materialized dataset, not "
                f"{self.materialized_dataset_digest!r}"
            )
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
        """The complete spec as JSON data, which is what the fingerprint hashes.

        Written alphabetically for a reader; the order is cosmetic, because
        `canonical_json` sorts keys. What matters is that every field is here --
        a field missing from this payload is not a pin, and
        `tests/test_catalog_engine.py` fails on one.
        """
        return {
            "choice_order_seed": self.choice_order_seed,
            "epochs": self.epochs,
            "inspect_evals_version": self.inspect_evals_version,
            "limit": self.limit,
            "materialized_dataset_digest": self.materialized_dataset_digest,
            "params": _plain_data(self.params),
            "schema_version": _SPEC_SCHEMA_VERSION,
            "seed": self.seed,
            "shuffle": self.shuffle,
            "task_name": self.task_name,
            "task_version": self.task_version,
            "upstream_dataset_revision": self.upstream_dataset_revision,
        }

    def fingerprint(self) -> str:
        """Domain-framed sha256 over the canonical JSON of the complete spec."""
        return _identity(SPEC_DOMAIN, self.to_dict())

    @classmethod
    def for_installed_task(
        cls,
        task_name: str,
        *,
        materialized_dataset_digest: str,
        choice_order_seed: int | None,
        limit: int,
        epochs: int,
        seed: int,
        shuffle: bool,
        upstream_dataset_revision: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Self:
        """Complete a spec from the installed catalog, refusing anything unpinned.

        The caller states what it is choosing (overrides, run shape, the choice
        ordering seed, and the dataset digest it believes it is bound to);
        everything else -- the distribution version, the upstream task version,
        the remaining parameter defaults, and the upstream dataset declaration --
        is read off the installation so the spec cannot claim a pin the installed
        catalog does not actually have.

        `upstream_dataset_revision` is written in from the installation when the
        caller leaves it out, the same way parameter defaults are: a declaration
        the caller did not have to restate cannot be restated wrongly. Declaring
        it explicitly is still allowed, and is then checked.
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
        revision = _resolve_upstream_revision(
            upstream_dataset_revision, pins, task_name=task_name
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
            upstream_dataset_revision=revision,
            choice_order_seed=choice_order_seed,
            materialized_dataset_digest=materialized_dataset_digest,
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
    """The dataset pins declared beside the task definition, either width.

    Both widths, because upstream uses both and reading only one made three of
    the four portfolio tasks look unpinned when they are not: `truthfulqa`
    declares `TRUTHFULQA_DATASET_REVISION`, `ifeval` declares
    `IFEVAL_DATASET_REVISION` and `bfcl` declares `BFCL_GITHUB_COMMIT`, all
    40-hex git object ids, while `gpqa_diamond` declares a 64-hex content
    sha256. Measured on `inspect_evals` 0.19.0: exactly one per module, so
    widening the reader does not make any portfolio pin ambiguous.

    This is discovery, not verification. A declared revision says what upstream
    loaded, never what the construction came out as, so it is recorded and
    checked for agreement but it is not the identity -- the materialized dataset
    digest is.
    """
    module = sys.modules.get(getattr(factory, "__module__", "") or "")
    if module is None:
        return frozenset()
    return frozenset(
        value
        for name, value in vars(module).items()
        if not name.startswith("__")
        and isinstance(value, str)
        and _HEX_PIN_LITERAL.fullmatch(value) is not None
    )


def _resolve_upstream_revision(
    declared: str | None, pins: frozenset[str], *, task_name: str
) -> str | None:
    """Agree with the installation, or read the declaration off it.

    Three cases, and none of them is "accept whatever the caller said". A
    declared revision the installation contradicts is refused. An undeclared one
    is filled in when the installation names exactly one pin, and refused as
    ambiguous when it names several -- choosing between two upstream constants on
    the caller's behalf is exactly the guess that would make the field a claim
    again. A task that declares nothing leaves the field `None`, which is the
    honest value and costs nothing: the digest is the identity.
    """
    if declared is not None:
        _text(declared, field="upstream_dataset_revision")
        if pins and declared not in pins:
            raise ContractError(
                f"declared upstream_dataset_revision {declared!r} is not one of "
                f"the pins the installed {task_name} declares: {sorted(pins)!r}"
            )
        return declared
    if len(pins) == 1:
        return next(iter(pins))
    if pins:
        raise ContractError(
            f"{task_name} declares {len(pins)} dataset pins {sorted(pins)!r}; "
            "upstream_dataset_revision must name the one this spec is bound to"
        )
    return None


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


# --------------------------------------------------------------------------
# deterministic materialization
#
# Construction is where a catalog dataset stops being reproducible. Two of the
# four portfolio tasks permute each sample's answer choices with an unseeded
# `random.Random(None)` at construct time, and `truthfulqa` hard-codes the flag
# that does it, so no task parameter can switch it off. A run therefore measures
# a dataset nobody can rebuild, and the declared revision is a claim about an
# upstream file rather than a fact about the samples that were served.
#
# The seam closes that in three steps, in this order and for this reason:
#
#   canonicalize -> seeded shuffle -> digest
#
# Canonicalizing first is not optional. A seeded shuffle of an already random
# permutation is random: `Random(seed)` reproduces the same *permutation*, not
# the same *result*, so it only determines the outcome if the input order is
# already determined. Canonicalization is what determines it.
# --------------------------------------------------------------------------

_DATASET_SCHEMA_VERSION = 1
# Everything a `ChatMessage` can carry beyond role and text. Any of them set is
# refused rather than dropped: a projection that silently ignored a field would
# hash two different messages to the same value.
_MESSAGE_NON_DEFAULT_FIELDS = (
    "source",
    "metadata",
    "tool_calls",
    "tool_call_id",
    "internal",
    "reasoning",
)
# Sample fields the projection does not represent at all. Measured empty on all
# 2946 samples of the four portfolio tasks, so refusing them is free today and
# catches the upgrade that starts populating one.
_UNPROJECTED_SAMPLE_FIELDS = ("files", "setup", "sandbox")
_MAX_CHOICES = 26


def _is_absent(value: Any) -> bool:
    """Whether a field is at its default: unset, or an empty container."""
    return value is None or (
        isinstance(value, (str, bytes, list, tuple, dict, set, frozenset)) and not value
    )


def _unsupported(sample_id: str, detail: str) -> UnsupportedCanonicalSampleShape:
    return UnsupportedCanonicalSampleShape(
        f"UNSUPPORTED_CANONICAL_SAMPLE_SHAPE: sample {sample_id}: {detail}"
    )


def _index_to_letter(index: int) -> str:
    return chr(ord("A") + index)


def _letter_to_index(letter: Any, *, count: int, sample_id: str) -> int:
    """One choice letter as an index, accepting only a resolvable one.

    Case-insensitive and whitespace-tolerant on the way in, because that is
    presentation; the remapped target is always written back uppercase, because
    the digest must not depend on presentation.
    """
    if not isinstance(letter, str):
        raise _unsupported(
            sample_id,
            f"target entry is {type(letter).__name__}, not a choice letter",
        )
    token = letter.strip().upper()
    if len(token) != 1:
        raise _unsupported(
            sample_id, f"target entry {letter!r} is not a single choice letter"
        )
    index = ord(token) - ord("A")
    if not 0 <= index < count:
        raise _unsupported(
            sample_id,
            f"target entry {letter!r} addresses no choice among {count}",
        )
    return index


def _canonicalize_sample_choices(sample: Any, *, sample_id: str) -> None:
    """Order one sample's choices by exact text and remap its target to match.

    The order is the code-point order of the choice strings themselves -- exact,
    not normalized, so two choices differing only in case stay two choices.

    Ties are the part that needs a rule, and they are real: two of
    `gpqa_diamond`'s 198 samples carry a duplicated distractor. Sorting alone
    would leave their relative order inherited from whatever permutation upstream
    handed over, which is the random order this seam exists to remove. So a
    target is remapped to the *lowest* position holding its answer text. That is
    deterministic whatever the incoming order was, and it is semantically
    identical -- the positions it chooses between hold the same string.

    Inspect exposes only the forward mapping (`shuffle_choices` remaps targets
    itself), so the inverse is built here.
    """
    choices = list(sample.choices)
    for choice in choices:
        if not isinstance(choice, str):
            raise _unsupported(
                sample_id, f"choice is {type(choice).__name__}, not a string"
            )
    if len(choices) > _MAX_CHOICES:
        raise _unsupported(
            sample_id,
            f"{len(choices)} choices exceeds the {_MAX_CHOICES} a choice letter "
            "can address",
        )

    ordered = sorted(choices)
    lowest_position_of: dict[str, int] = {}
    for position, text in enumerate(ordered):
        lowest_position_of.setdefault(text, position)

    def remap(entry: Any) -> str:
        index = _letter_to_index(entry, count=len(choices), sample_id=sample_id)
        return _index_to_letter(lowest_position_of[choices[index]])

    target = sample.target
    if isinstance(target, str):
        if not target.strip():
            raise _unsupported(
                sample_id,
                "carries answer choices but an empty target, so no canonical "
                "answer position exists to remap",
            )
        remapped: Any = remap(target)
    elif isinstance(target, (list, tuple)):
        if not target:
            raise _unsupported(
                sample_id,
                "carries answer choices but an empty target list, so no "
                "canonical answer position exists to remap",
            )
        remapped = [remap(entry) for entry in target]
    else:
        raise _unsupported(
            sample_id,
            f"target is {type(target).__name__}; a sample with choices needs a "
            "choice letter or a list of them",
        )

    sample.choices = ordered
    sample.target = remapped


def _project_json(value: Any, *, sample_id: str, path: str) -> Any:
    """Strict JSON projection of scoring-relevant metadata.

    Type-exact, like `_freeze`: an `int` subclass or a stray object is refused
    rather than coerced, because a coercion is a place where two different
    datasets can be made to look alike.
    """
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise _unsupported(sample_id, f"{path} is a non-finite number")
        return value
    if isinstance(value, Mapping):
        return _project_object(value, sample_id=sample_id, path=path)
    if isinstance(value, (list, tuple)):
        return [
            _project_json(item, sample_id=sample_id, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    raise _unsupported(
        sample_id, f"{path} is {type(value).__name__}, which is not JSON data"
    )


def _project_object(value: Mapping[Any, Any], *, sample_id: str, path: str) -> dict[str, Any]:
    """One metadata object, with an all-string or all-integer key set.

    Integer keys are accepted and rendered as decimal strings because upstream
    uses them as an index map -- `ifeval` carries `metadata.kwargs` as
    `{0: {...}, 1: {...}}` on all 541 of its samples. The rule is all-or-nothing
    rather than per-key: rendering `0` as `"0"` is only lossless while no string
    key can already be `"0"`, so a mixed key set is refused instead of merged.
    """
    kinds = {type(key) for key in value}
    if kinds and kinds != {str} and kinds != {int}:
        raise _unsupported(
            sample_id,
            f"{path} has object keys of types "
            f"{sorted(kind.__name__ for kind in kinds)}; the canonical projection "
            "accepts an all-string or an all-integer key set",
        )
    return {
        str(key): _project_json(item, sample_id=sample_id, path=f"{path}.{key}")
        for key, item in value.items()
    }


def _project_message(message: Any, *, sample_id: str, position: int) -> dict[str, Any]:
    """One input message as role plus text.

    The message `id` is deliberately absent. Inspect mints a fresh UUID per
    message at construction, so including it would make two identical datasets
    digest differently -- which is exactly the failure this digest exists to
    detect, arriving as a false positive on every single run.
    """
    where = f"input[{position}]"
    role = getattr(message, "role", None)
    if not isinstance(role, str) or not role:
        raise _unsupported(sample_id, f"{where} has no message role")
    for field in _MESSAGE_NON_DEFAULT_FIELDS:
        if not _is_absent(getattr(message, field, None)):
            raise _unsupported(
                sample_id,
                f"{where} carries a non-default {field!r}, which the canonical "
                "projection does not represent",
            )
    content = getattr(message, "content", None)
    if not isinstance(content, str):
        raise _unsupported(
            sample_id,
            f"{where} content is {type(content).__name__}; only plain text "
            "content is projected",
        )
    return {"role": role, "text": content}


def _project_input(value: Any, *, sample_id: str) -> Any:
    if isinstance(value, str):
        return {"text": value}
    if isinstance(value, (list, tuple)):
        if not value:
            raise _unsupported(sample_id, "input is an empty message list")
        return [
            _project_message(message, sample_id=sample_id, position=position)
            for position, message in enumerate(value)
        ]
    raise _unsupported(
        sample_id,
        f"input is {type(value).__name__}; only a string or a message list is "
        "projected",
    )


def _project_target(value: Any, *, sample_id: str) -> Any:
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        for entry in value:
            if not isinstance(entry, str):
                raise _unsupported(
                    sample_id,
                    f"target list holds {type(entry).__name__}, not strings",
                )
        return list(value)
    raise _unsupported(
        sample_id,
        f"target is {type(value).__name__}; only a string or a list of strings "
        "is projected",
    )


def _project_sample(sample: Any, *, position: int) -> dict[str, Any]:
    """One sample as the scoring-relevant material the digest covers.

    `Sample.id` is normalized to `str` because upstream is not consistent about
    it -- `ifeval` numbers its samples with `int`, the other three with `str` --
    and an id whose JSON type depends on the task would make the digest depend on
    it too.
    """
    raw_id = getattr(sample, "id", None)
    sample_id = str(raw_id) if raw_id is not None else str(position)
    for field in _UNPROJECTED_SAMPLE_FIELDS:
        value = getattr(sample, field, None)
        if not _is_absent(value):
            raise _unsupported(
                sample_id,
                f"populates {field!r} ({type(value).__name__}), which the "
                "canonical projection does not represent",
            )
    choices = getattr(sample, "choices", None)
    return {
        "id": sample_id,
        "input": _project_input(getattr(sample, "input", None), sample_id=sample_id),
        "choices": (
            _project_target(list(choices), sample_id=sample_id) if choices else None
        ),
        "target": _project_target(getattr(sample, "target", None), sample_id=sample_id),
        "metadata": (
            _project_json(
                getattr(sample, "metadata", None), sample_id=sample_id, path="metadata"
            )
        ),
    }


def dataset_digest(dataset: Iterable[Any]) -> str:
    """Domain-framed sha256 over the projected samples, in dataset order.

    Order-bearing on purpose: the sample order a construction produced is part of
    what was served, so a dataset whose samples are the same but reordered is a
    different dataset and gets a different digest.

    Nothing host-specific is reachable from here. The projection reads `id`,
    `input`, `choices`, `target` and `metadata` and nothing else -- never
    `dataset.location`, `dataset.name`, a cache directory or a log path -- so the
    digest is the same on two machines with the same installation.
    """
    return _identity(
        DATASET_DOMAIN,
        {
            "schema_version": _DATASET_SCHEMA_VERSION,
            "samples": [
                _project_sample(sample, position=position)
                for position, sample in enumerate(dataset)
            ],
        },
    )


def materialize_dataset(task: Task, *, choice_order_seed: int | None) -> str:
    """Canonicalize, permute from that known state, and digest. Returns the digest.

    Mutates `task.dataset` in place, which is the point: the task that runs is
    the task that was digested.

    `choice_order_seed` is checked against the dataset rather than taken on
    trust, in both directions. A dataset with choices and no seed would be
    digested out of an order nobody chose; a seed declared over a dataset with no
    choices would pin a permutation that never happened. Neither is a pin, so
    both are refused.
    """
    if not isinstance(task, Task):
        raise ContractError("materialize_dataset expects an Inspect Task")
    if choice_order_seed is not None:
        _positive(choice_order_seed, field="spec.choice_order_seed")
    dataset = task.dataset
    samples = list(dataset)
    with_choices = [sample for sample in samples if getattr(sample, "choices", None)]

    if with_choices and choice_order_seed is None:
        raise ContractError(
            f"{task.name!r} carries answer choices on {len(with_choices)} of "
            f"{len(samples)} samples, so spec.choice_order_seed cannot be None: "
            "upstream permutes choices unseeded at construction and the digest "
            "would not be reproducible"
        )
    if not with_choices and choice_order_seed is not None:
        raise ContractError(
            f"spec.choice_order_seed is {choice_order_seed!r} but no sample of "
            f"{task.name!r} carries answer choices, so it would pin a "
            "permutation that never happened"
        )

    if with_choices:
        for position, sample in enumerate(samples):
            if getattr(sample, "choices", None):
                raw_id = getattr(sample, "id", None)
                _canonicalize_sample_choices(
                    sample,
                    sample_id=str(raw_id) if raw_id is not None else str(position),
                )
        dataset.shuffle_choices(seed=choice_order_seed)

    return dataset_digest(dataset)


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


def _refuse_engine_owned_sampling(subject: AssessmentSubject) -> None:
    """Refuse a Subject that carries a Gepetto-owned execution parameter.

    `sampling_parameters` is inside `subject_identity`, so a connection limit
    declared there makes two runs of one Subject at two concurrencies look like
    two Subjects -- and makes a throughput knob change a measurement identity.
    The limit has its own channel now (`QUALITY_MAX_CONNECTIONS`), so the old
    back-door is closed rather than merely out-prioritised.

    The generation budget is the same shape of parameter and is refused the same
    way (`QUALITY_GENERATION_TIMEOUT_SECONDS`). Refusing it matters even though
    the engine's merge would win: a Subject that declared it would still be
    carrying it inside `subject_identity`, which is the failure being closed.
    """
    sampling = _plain(subject.sampling_parameters)
    if not isinstance(sampling, Mapping):
        return
    owned = sorted(_ENGINE_OWNED_SAMPLING_KEYS.intersection(sampling))
    if owned:
        raise ContractError(
            f"subject.sampling_parameters declares {owned!r}, which is a "
            "Gepetto-owned execution parameter and not a Subject property; pass "
            "it to CatalogExecutionEngine(max_connections=..., "
            "generation_timeout_seconds=...) instead so it stays out of "
            "subject_identity"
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
            "choice_order_seed": spec.choice_order_seed,
            "inspect_evals_version": spec.inspect_evals_version,
            "materialized_dataset_digest": spec.materialized_dataset_digest,
            "task_name": spec.task_name,
            "upstream_dataset_revision": spec.upstream_dataset_revision,
        },
        expected=None,
    )


class CatalogExecutionEngine:
    """Run one pinned registered catalog task against one served endpoint."""

    def __init__(
        self,
        specs: Iterable[CatalogTaskSpec],
        *,
        max_connections: int = QUALITY_MAX_CONNECTIONS,
        generation_timeout_seconds: int = QUALITY_GENERATION_TIMEOUT_SECONDS,
    ) -> None:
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
        self._max_connections = _positive(
            max_connections, field="engine.max_connections"
        )
        self._generation_timeout_seconds = _positive(
            generation_timeout_seconds, field="engine.generation_timeout_seconds"
        )

    @property
    def specs(self) -> Mapping[str, CatalogTaskSpec]:
        """The pinned specs this engine will run, keyed by fingerprint."""
        return self._specs

    @property
    def max_connections(self) -> int:
        """How many generations this engine runs against the endpoint at once."""
        return self._max_connections

    @property
    def generation_timeout_seconds(self) -> int:
        """The wall-clock budget one generation gets before it is abandoned."""
        return self._generation_timeout_seconds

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
        deadline: ExecutionDeadline | None = None,
    ) -> AssessmentResult:
        """Resolve, verify and run one registered catalog task."""
        self.validate_target(subject=subject, target=target)
        # A precondition on the caller's Subject, so it is checked before anything
        # is read off the installation: the Subject owns sampling, the engine owns
        # run control. Refused rather than overridden -- a Subject that declares a
        # connection limit already carries it inside `subject_identity`, and
        # quietly winning here would leave that identity claiming something the
        # run did not do.
        _refuse_engine_owned_sampling(subject)
        spec = self._spec_for(task)
        inspect_task = self.construct(spec)

        # Before the eval, not after the bill. `construct` has canonicalized and
        # seeded the dataset; recomputing the digest here asks the one question
        # the spec cannot answer on its own -- whether this installation still
        # materializes the dataset this spec was pinned to. An upstream dataset
        # that moved underneath a pinned revision, a cache repopulated from a
        # different snapshot, a choice-ordering change: all of them land here.
        observed_digest = dataset_digest(inspect_task.dataset)
        if observed_digest != spec.materialized_dataset_digest:
            raise ContractError(
                f"{spec.task_name} materialized to {observed_digest!r} but the "
                f"spec pins {spec.materialized_dataset_digest!r}; the dataset "
                "this run would measure is not the dataset that was pinned"
            )

        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        generation_seconds = self._generation_timeout_seconds
        if deadline is not None:
            generation_seconds = min(generation_seconds, deadline.remaining_seconds())
        config = _generate_config(subject).merge(
            GenerateConfig(
                seed=spec.seed,
                max_connections=self._max_connections,
                # The retry deadline, and the whole of the retry decision. Inspect
                # documents `timeout` as the budget for an entire request
                # *including retries*, and implements it as the stop condition on
                # the retry loop -- not as a deadline on any one attempt.
                #
                # Setting it to the same budget the single attempt gets is what
                # stops a timeout from being retried: an attempt that exhausts the
                # budget has, by construction, also exhausted the retry loop's, so
                # the stop condition fires and the first timeout is the result.
                # That is the outcome wanted. A regenerated attempt starts from an
                # empty KV cache and cannot be faster than the one that just ran
                # out of time, so retrying a timeout buys nothing and spends the
                # budget again; the run that motivated this change spent 2 retries
                # per timed-out sample doing exactly that. The timeout instead
                # reaches the record through the existing `timeout` field that
                # `inspect_adapter._classify_failure` already sets.
                #
                # A deadline rather than `max_retries=0`, because the two differ
                # exactly where it matters. `max_retries=0` would also stop a
                # connection blip that failed in a second from being retried,
                # turning a harness event into a scored-wrong sample -- the same
                # defect class this change exists to remove. The deadline retries
                # a cheap failure and refuses to retry an expensive one. It is
                # also the stronger guarantee: it holds even if a Subject smuggles
                # `max_retries` through `sampling_parameters`, because the stop
                # condition fires on either limit.
                timeout=math.ceil(generation_seconds),
            )
        )
        model_name = _inspect_model_name(subject, target)

        try:
            model = get_model(
                model_name,
                base_url=target.endpoint,
                api_key=_inspect_api_key(subject, target),
                config=config,
                # The attempt deadline, and the half of this that actually stops
                # the defect. `GenerateConfig.timeout` above never reaches the
                # model client -- it only bounds the retry loop -- so on its own it
                # would leave the 600 s default on the HTTP client in place and the
                # `APITimeoutError` would still fire. `client_timeout` is the
                # provider-level budget: both routes `_provider_prefix` can produce
                # take it as a named argument (`vllm`, and `openai-api/*` through
                # `OpenAICompatibleAPI`), and each stamps it on both the httpx
                # client and the OpenAI SDK client.
                #
                # One value drives both because they are one budget seen twice: the
                # longest a generation may take, and -- since a timed-out attempt
                # is never retried -- the longest the request containing it may
                # take.
                client_timeout=float(generation_seconds),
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
        if (
            spec.upstream_dataset_revision is not None
            and pins
            and spec.upstream_dataset_revision not in pins
        ):
            raise ContractError(
                f"spec records upstream dataset revision "
                f"{spec.upstream_dataset_revision!r} but the installed "
                f"{spec.task_name} declares {sorted(pins)!r}"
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

        # The materialization seam. It sits here, and not after the refusal,
        # deliberately: `refuse_if_model_used` stays `construct`'s last statement,
        # so the task that is refused is the task that is returned. It walks
        # `model`, `model_roles`, `setup`, `solver`, `cleanup`, `scorer`,
        # `metrics` and `sample_source` -- never `dataset` -- so a seam that only
        # reorders samples' choices is outside what the refusal examines and
        # cannot narrow it.
        #
        # The digest is stamped onto the task rather than only returned, so it
        # reaches the durable log through `execute`'s metadata merge and a
        # recovered result can still say which dataset it measured. `execute`
        # recomputes it anyway: `construct` deliberately does NOT compare it
        # against the spec, because that is how a spec's digest is discovered in
        # the first place.
        digest = materialize_dataset(task, choice_order_seed=spec.choice_order_seed)
        task.metadata = dict(task.metadata or {}) | {DATASET_DIGEST_KEY: digest}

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
            # The Gepetto-owned run control, in one place, so a recovered result
            # still says how the run was driven. `max_connections` is recorded but
            # not in any identity: it changes how fast the measurement was taken,
            # never what was measured.
            #
            # `generation_timeout_seconds` is deliberately NOT here, and this is
            # the one place that would look like an omission. `provenance` is
            # hashed into `result_identity`, so adding a key would give the same
            # measurement two record identities depending on a budget that -- when
            # the run succeeds -- never fired at all. The budget's evidence is the
            # `timeout` field on a failed sample, which is where a budget that
            # actually bit belongs. Putting it here is a record-form change and
            # needs to be decided as one.
            "execution_parameters": {
                "epochs": spec.epochs,
                "limit": spec.limit,
                "max_connections": self._max_connections,
            },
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

    Upstream records two versions: a full one in task metadata -- upstream's
    `TaskVersion`, shaped `<comparability>-<interface>` -- and the comparability
    half alone on `Task.version`. The full one is the stricter pin, so it wins
    where the task publishes it.

    The shape stands in for a sample value deliberately: task versions move
    upstream, and the example that stood here had already stopped existing by
    the time anyone read it (BL-161 F161-u).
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
