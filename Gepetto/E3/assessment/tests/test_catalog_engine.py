# ---
# Header_Standard: "V1.4"
# Title: "E3 Catalog Assessment Execution Engine Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.CatalogAssessmentEngineTests"
# FilePath: "Gepetto/E3/assessment/tests/test_catalog_engine.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Pinning, model-refusal, endpoint and recorded-log mapping proofs for the catalog engine."
# DocID: "bl134-ap2-catalog-execution-engine-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.CatalogAssessmentEngine"]
# DependsOn: ["pip:pytest", "pip:inspect-ai", "pip:inspect-evals"]
# ---

"""Proofs for the catalog engine.

Every test here is offline. The pinning proofs read the installed catalog's
declarations without constructing a task -- construction materialises a dataset,
which is a network call. The result-mapping proofs read one log recorded by a
real run against a served runtime and committed beside them, rather than a
synthesised one: what is being proved is that the mapping survives the shape a
real upstream multi-sample eval actually writes, and a hand-built log would only
prove the mapping agrees with whatever the test author assumed that shape to be.

There is deliberately no `live`-marked test in this package. A live node would
sit inside `assessment.evaluation_pipeline`'s directory member, which claims
`Gepetto/E3/assessment` whole precisely because the tree carries no deselectable
marker; a marked node there would be attested by a gate that deselects it. The
live run that produced the fixture is an operator probe, and the fixture plus the
recorded identities on it are what that run leaves behind.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from inspect_ai import Task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.log import read_eval_log
from inspect_ai.model import Model, get_model
from inspect_ai.scorer import Score, accuracy, choice, model_graded_qa, scorer
from inspect_ai.solver import generate, multiple_choice, solver

from Gepetto.E3.assessment import (
    AssessmentExecutionEngine,
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentSubject,
    AssessmentTask,
    ContractError,
)
from Gepetto.E3.assessment.catalog_engine import (
    ENGINE_NAME,
    SPEC_FINGERPRINT_KEY,
    CatalogExecutionEngine,
    CatalogTaskSpec,
    catalog_assessment_task,
    refuse_if_model_used,
)
from Gepetto.E3.assessment.inspect_adapter import _provider_prefix

FIXTURES = Path(__file__).parent / "fixtures"
# The probe's own log, under the name the probe wrote it with: `list_eval_logs`
# discovers logs by Inspect's naming convention, so a renamed fixture is a log
# recovery cannot find. Its execution trace (`events`) and the de-duplicated blob
# store behind it (`attachments`) are stripped -- more than half the bytes, and
# nothing the mapping reads. Everything else is verbatim. The unstripped original
# is kept under D:\Gepetto_Evidence\BL-134.
RECORDED_LOG = FIXTURES / "2026-09-11T20-06-58-00-00_gpqa-diamond_YwkDsPeFto9YajwwTwzaYJ.json"

GPQA = "inspect_evals/gpqa_diamond"


# --------------------------------------------------------------------------
# builders
# --------------------------------------------------------------------------


def subject(**overrides):
    values = {
        "runtime_profile_id": "vllm-qwen32b-fp4",
        "device": "device-a",
        "hardware_provenance": {"gpu": "GB10", "driver": "1.2.3"},
        "model_artifact": "nvidia/Qwen3-32B-NVFP4",
        "model_revision": "revision-from-authoritative-source",
        "quantization": "NVFP4",
        "runtime": "vllm",
        "runtime_version": "26.07",
        "container_identity": "registry/vllm@sha256:authoritative-digest",
        "tool_parser": {"name": "hermes"},
        "reasoning_parser": None,
        "effective_launch_parameters": {"max_model_len": 40960},
        "sampling_parameters": {"temperature": 0.0, "max_tokens": 2048},
    }
    values.update(overrides)
    return AssessmentSubject.create(**values)


def spec(**overrides) -> CatalogTaskSpec:
    """A complete spec that needs neither the network nor the installed catalog."""
    values = {
        "inspect_evals_version": "0.19.0",
        "task_name": GPQA,
        "task_version": "2-B",
        "dataset_revision": "41d1213cd7a4998605a26c2798500652572007161b3a92817ba46b35befcd305",
        "params": {
            "cot": True,
            "epochs": 4,
            "high_level_domain": None,
            "subdomain": None,
        },
        "limit": 5,
        "epochs": 1,
        "seed": 20260911,
        "shuffle": True,
    }
    values.update(overrides)
    return CatalogTaskSpec(**values)


def target(endpoint="http://127.0.0.1:8001/v1") -> AssessmentExecutionTarget:
    return AssessmentExecutionTarget(
        endpoint=endpoint,
        provider_model_id="nvidia/Qwen3-32B-NVFP4",
        provider_max_model_len=40960,
    )


def offline_task(*, solver_value=None, scorer_value=None) -> Task:
    """A constructed Inspect task that never touches a dataset source."""
    return Task(
        dataset=MemoryDataset([Sample(input="q", choices=["a", "b"], target="A")]),
        solver=generate() if solver_value is None else solver_value,
        scorer=choice() if scorer_value is None else scorer_value,
    )


# --------------------------------------------------------------------------
# CatalogTaskSpec: what the fingerprint is required to cover
# --------------------------------------------------------------------------


def test_fingerprint_is_deterministic_and_domain_framed():
    assert spec().fingerprint() == spec().fingerprint()
    assert spec().fingerprint().startswith("sha256:")


@pytest.mark.parametrize(
    "field, value",
    [
        ("inspect_evals_version", "0.18.0"),
        ("task_name", "inspect_evals/gpqa"),
        ("task_version", "2-A"),
        ("dataset_revision", "0" * 64),
        ("params", {"cot": False, "epochs": 4, "high_level_domain": None, "subdomain": None}),
        ("limit", 6),
        ("epochs", 2),
        ("seed", 1),
        ("shuffle", False),
    ],
)
def test_every_pinned_input_moves_the_fingerprint(field, value):
    """A spec field that does not change the fingerprint is not a pin."""
    assert spec(**{field: value}).fingerprint() != spec().fingerprint()


def test_an_undeclared_dataset_revision_is_refused():
    with pytest.raises(ContractError, match="dataset_revision"):
        spec(dataset_revision=None)


def test_an_unqualified_task_name_is_refused():
    """A bare name cannot say which catalog it came from, so it cannot be pinned."""
    with pytest.raises(ContractError, match="task_name"):
        spec(task_name="gpqa_diamond")


def test_a_zero_seed_is_refused():
    """Inspect's `sample_shuffle` takes `bool | int`, where 0 reads as False."""
    with pytest.raises(ContractError, match="seed"):
        spec(seed=0)


def test_params_are_frozen_after_construction():
    value = spec()
    with pytest.raises(TypeError):
        value.params["cot"] = False


# --------------------------------------------------------------------------
# CatalogTaskSpec.for_installed_task: pinned against the real installation
# --------------------------------------------------------------------------


def installed_spec(**overrides) -> CatalogTaskSpec:
    values = {
        "dataset_revision": "41d1213cd7a4998605a26c2798500652572007161b3a92817ba46b35befcd305",
        "limit": 5,
        "epochs": 1,
        "seed": 20260911,
        "shuffle": True,
        "params": {"cot": True},
    }
    values.update(overrides)
    return CatalogTaskSpec.for_installed_task(GPQA, **values)


def test_upstream_defaults_are_written_into_the_spec():
    """The caller overrode `cot`; the other three defaults are frozen in beside it.

    That is the whole point of a complete parameter set: an upstream release that
    changes `epochs` from 4 moves the fingerprint instead of the run.
    """
    value = installed_spec()
    assert dict(value.params) == {
        "cot": True,
        "epochs": 4,
        "high_level_domain": None,
        "subdomain": None,
    }
    assert value.task_version == "2-B"
    assert value.inspect_evals_version


def test_an_unknown_parameter_is_refused():
    with pytest.raises(ContractError, match="no parameters named"):
        installed_spec(params={"temperature": 0.0})


def test_a_revision_upstream_does_not_pin_is_refused():
    with pytest.raises(ContractError, match="not one of the pins"):
        installed_spec(dataset_revision="0" * 64)


def test_a_task_the_catalog_does_not_register_is_refused():
    with pytest.raises(ContractError, match="registers no task"):
        CatalogTaskSpec.for_installed_task(
            "inspect_evals/not_a_real_task",
            dataset_revision="0" * 64,
            limit=1,
            epochs=1,
            seed=1,
            shuffle=False,
        )


def test_a_catalog_that_is_not_installed_is_refused():
    with pytest.raises(ContractError, match="entry point"):
        CatalogTaskSpec.for_installed_task(
            "not_a_catalog/some_task",
            dataset_revision="0" * 64,
            limit=1,
            epochs=1,
            seed=1,
            shuffle=False,
        )


def test_a_floating_upstream_asset_is_refused(monkeypatch):
    """A dataset upstream declares as moving makes the declared revision a claim."""
    from inspect_evals.metadata import AssetState, load_listing

    real = load_listing()
    metadata, task_metadata = real.find_task("gpqa_diamond")
    floated = metadata.model_copy(
        update={
            "external_assets": [
                asset.model_copy(update={"state": AssetState.FLOATING})
                for asset in metadata.external_assets
            ]
        }
    )

    class _Listing:
        def find_task(self, name):
            return floated, task_metadata

    monkeypatch.setattr(
        "Gepetto.E3.assessment.catalog_engine.load_listing", lambda: _Listing()
    )
    with pytest.raises(ContractError, match="does not pin"):
        installed_spec()


# --------------------------------------------------------------------------
# refuse_if_model_used: the four shapes a second model arrives in
# --------------------------------------------------------------------------


@scorer(metrics=[accuracy()])
def resolves_a_model():
    """The shape the refusal exists for: the factory call is inside the scorer."""

    async def score(state, target):
        grader = get_model()
        return Score(value="C", explanation=str(grader))

    return score


@scorer(metrics=[accuracy()])
def wraps(inner):
    """A cascade scorer: the model use is a closure cell away, not an attribute."""

    async def score(state, target):
        return await inner(state, target)

    return score


@solver
def takes_a_model_parameter():
    async def solve(state, generate, grader: Model | None = None):
        return state

    return solve


def test_a_clean_task_passes():
    """The upstream shape this engine is built to run must not be refused."""
    refuse_if_model_used(
        offline_task(solver_value=multiple_choice(), scorer_value=choice())
    )


def test_a_no_argument_get_model_call_is_refused():
    with pytest.raises(ContractError, match="get_model"):
        refuse_if_model_used(offline_task(scorer_value=resolves_a_model()))


def test_a_nested_scorer_is_refused():
    """Transitive, not shallow: the wrapper itself is clean."""
    with pytest.raises(ContractError, match="closure"):
        refuse_if_model_used(offline_task(scorer_value=wraps(resolves_a_model())))


def test_a_bound_model_parameter_is_refused():
    with pytest.raises(ContractError, match="Model"):
        refuse_if_model_used(
            offline_task(scorer_value=model_graded_qa(model=get_model("mockllm/model")))
        )


def test_a_model_typed_parameter_is_refused():
    with pytest.raises(ContractError, match="Model-typed parameter"):
        refuse_if_model_used(offline_task(solver_value=takes_a_model_parameter()))


def test_a_task_that_binds_its_own_model_is_refused():
    task = offline_task()
    task.model = get_model("mockllm/model")
    with pytest.raises(ContractError, match="Model"):
        refuse_if_model_used(task)


def test_refuse_if_model_used_requires_a_task():
    with pytest.raises(ContractError, match="Inspect Task"):
        refuse_if_model_used(object())


# --------------------------------------------------------------------------
# the Gepetto task contract
# --------------------------------------------------------------------------


def test_the_assessment_task_carries_the_spec_fingerprint():
    value = spec()
    task = catalog_assessment_task(value, dimension="capability_quality")
    assert task.inputs[SPEC_FINGERPRINT_KEY] == value.fingerprint()
    assert task.task_id == value.task_name
    assert task.task_version == value.task_version
    assert task.assets["dataset_revision"] == value.dataset_revision


# --------------------------------------------------------------------------
# CatalogExecutionEngine
# --------------------------------------------------------------------------


def test_the_engine_satisfies_the_execution_protocol():
    assert isinstance(CatalogExecutionEngine([spec()]), AssessmentExecutionEngine)


def test_an_engine_needs_at_least_one_spec():
    with pytest.raises(ContractError, match="at least one"):
        CatalogExecutionEngine([])


def test_duplicate_specs_are_refused():
    with pytest.raises(ContractError, match="duplicate"):
        CatalogExecutionEngine([spec(), spec()])


def test_validate_target_binds_the_engine_to_one_endpoint():
    """One engine measures one subject over one endpoint for its whole life."""
    engine = CatalogExecutionEngine([spec()])
    engine.validate_target(subject=subject(), target=target())
    engine.validate_target(subject=subject(), target=target())
    with pytest.raises(AssessmentExecutionError, match="bound to endpoint"):
        engine.validate_target(
            subject=subject(), target=target("http://127.0.0.1:8002/v1")
        )


def test_a_task_without_a_known_fingerprint_is_refused(tmp_path):
    engine = CatalogExecutionEngine([spec()])
    foreign = catalog_assessment_task(
        spec(limit=9), dimension="capability_quality"
    )
    with pytest.raises(ContractError, match="no pinned catalog spec"):
        engine.execute(
            subject=subject(),
            task=foreign,
            target=target(),
            evidence_dir=tmp_path,
        )


def test_a_task_without_a_fingerprint_at_all_is_refused(tmp_path):
    engine = CatalogExecutionEngine([spec()])
    bare = AssessmentTask.create(
        task_id=GPQA,
        task_version="2-B",
        dimension="capability_quality",
        inputs={"prompt": "not a catalog task"},
        assets={},
        expected=None,
    )
    with pytest.raises(ContractError, match=SPEC_FINGERPRINT_KEY):
        engine.execute(
            subject=subject(), task=bare, target=target(), evidence_dir=tmp_path
        )


def test_construct_refuses_a_version_the_installation_does_not_have():
    engine = CatalogExecutionEngine([spec(inspect_evals_version="0.0.1")])
    with pytest.raises(ContractError, match="is installed"):
        engine.construct(spec(inspect_evals_version="0.0.1"))


def test_recover_returns_nothing_when_the_scratch_directory_is_absent(tmp_path):
    engine = CatalogExecutionEngine([spec()])
    assert (
        engine.recover_completed(
            subject=subject(),
            task=catalog_assessment_task(spec(), dimension="capability_quality"),
            target=target(),
            evidence_dir=tmp_path / "run-that-never-started",
        )
        is None
    )


# --------------------------------------------------------------------------
# recorded-log mapping
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def recorded_log():
    """The log the live probe wrote, read back exactly as recovery reads it."""
    assert RECORDED_LOG.is_file(), (
        f"the recorded probe log is missing: {RECORDED_LOG}. It is committed "
        "evidence, not a generated artefact."
    )
    return read_eval_log(str(RECORDED_LOG))


@pytest.fixture(scope="module")
def recorded_identity(recorded_log):
    """Subject, task and spec exactly as the probe recorded them on the log."""
    metadata = recorded_log.eval.metadata or {}
    recorded_subject = AssessmentSubject.from_dict(metadata["assessment_subject"])
    recorded_task = AssessmentTask.from_dict(metadata["assessment_task"])
    recorded_spec = CatalogTaskSpec(
        **{
            key: value
            for key, value in recorded_task.inputs["catalog_spec"].items()
            if key != "schema_version"
        }
    )
    assert recorded_spec.fingerprint() == metadata[SPEC_FINGERPRINT_KEY]
    return recorded_subject, recorded_task, recorded_spec


@pytest.fixture
def recovered(tmp_path, recorded_identity):
    """Recover the committed log through the public engine path."""
    recorded_subject, recorded_task, recorded_spec = recorded_identity
    shutil.copyfile(RECORDED_LOG, tmp_path / RECORDED_LOG.name)
    engine = CatalogExecutionEngine([recorded_spec])
    recovery = engine.recover_completed(
        subject=recorded_subject,
        task=recorded_task,
        target=target(),
        evidence_dir=tmp_path,
    )
    assert recovery is not None
    return recovery


def test_recovery_maps_every_upstream_metric(recovered, recorded_log):
    """All of them, unrenamed: Gepetto does not get to choose a subset."""
    mapped = recovered.result.observation["metrics"]
    for score in recorded_log.results.scores:
        assert score.name in mapped
        assert set(mapped[score.name]["values"]) == set(score.metrics)
        for name, metric in score.metrics.items():
            assert mapped[score.name]["values"][name]["value"] == metric.value


def test_recovery_records_the_primary_metric_as_a_pointer(recovered, recorded_log):
    """A pointer, not a value: dereferencing it must still find the full set."""
    pointer = recovered.result.observation["primary_metric"]
    headline = recorded_log.results.headline
    if headline is None:
        assert pointer is None
        return
    assert pointer["scorer"] == headline.scorer
    assert pointer["metric"] == headline.metric
    assert pointer["score"] in recovered.result.observation["metrics"]


def test_recovery_counts_the_run_shape(recovered, recorded_log, recorded_identity):
    _, _, recorded_spec = recorded_identity
    observation = recovered.result.observation
    assert observation["n_samples"] == recorded_spec.limit
    assert observation["n_epochs"] == recorded_spec.epochs
    assert observation["n_capped"] == sum(
        1
        for sample in recorded_log.samples
        if sample.limit is not None
        or any(
            choice.stop_reason in {"max_tokens", "model_length"}
            for choice in sample.output.choices
        )
    )
    assert isinstance(observation["reasoning_present"], bool)


def test_recovery_counts_sample_outcomes(recovered, recorded_log):
    counts = recovered.result.output["counts"]
    total = sum(
        count for bucket in counts.values() for count in bucket.values()
    )
    assert total == len(recorded_log.samples) - recovered.result.output["unscored"]


def test_recovery_provenance_names_the_engine_and_binds_the_log(
    recovered, recorded_identity
):
    _, _, recorded_spec = recorded_identity
    provenance = recovered.result.provenance
    assert provenance["engine"] == ENGINE_NAME
    assert provenance["spec_fingerprint"] == recorded_spec.fingerprint()
    assert provenance["log_identity"].startswith("sha256:")
    assert provenance["log_identity"] == provenance["log"]["identity"]


def test_recovery_refuses_a_log_from_another_subject(tmp_path, recorded_identity):
    """A foreign log in a per-run scratch directory is a conflict, not noise."""
    _, recorded_task, recorded_spec = recorded_identity
    shutil.copyfile(RECORDED_LOG, tmp_path / RECORDED_LOG.name)
    engine = CatalogExecutionEngine([recorded_spec])
    with pytest.raises(AssessmentExecutionError, match="conflicts with task scope"):
        engine.recover_completed(
            subject=subject(device="some-other-device"),
            task=recorded_task,
            target=target(),
            evidence_dir=tmp_path,
        )


def test_the_recorded_log_stays_small_enough_to_carry_in_the_repository():
    """Committed evidence, so its size is a maintained property, not an accident."""
    assert RECORDED_LOG.stat().st_size <= 200 * 1024


# --------------------------------------------------------------------------
# _provider_prefix: the closed map plus a generic route
# --------------------------------------------------------------------------


def test_the_closed_provider_mappings_are_unchanged():
    assert _provider_prefix(subject(runtime="vllm")) == "vllm"
    assert (
        _provider_prefix(subject(runtime="TensorRT-LLM")) == "openai-api/tensorrt-llm"
    )


@pytest.mark.parametrize(
    "runtime, expected",
    [
        ("sglang", "openai-api/sglang"),
        ("llama.cpp", "openai-api/llama.cpp"),
        ("TGI", "openai-api/tgi"),
    ],
)
def test_a_runtime_outside_the_closed_map_reaches_the_generic_route(runtime, expected):
    """A new runtime is assessable without first earning a closed entry."""
    assert _provider_prefix(subject(runtime=runtime)) == expected


@pytest.mark.parametrize("runtime", ["vllm/extra", "with space", "sglang?x=1"])
def test_a_runtime_that_cannot_be_a_service_token_is_still_refused(runtime):
    with pytest.raises(AssessmentExecutionError, match="provider service"):
        _provider_prefix(subject(runtime=runtime))

