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
from inspect import signature
from pathlib import Path

import pytest
from inspect_ai import Task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.log import read_eval_log, write_eval_log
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
    DATASET_DIGEST_KEY,
    ENGINE_NAME,
    QUALITY_GENERATION_TIMEOUT_SECONDS,
    QUALITY_MAX_CONNECTIONS,
    SPEC_DOMAIN,
    SPEC_FINGERPRINT_KEY,
    CatalogExecutionEngine,
    CatalogTaskSpec,
    UnsupportedCanonicalSampleShape,
    _identity,
    catalog_assessment_task,
    dataset_digest,
    materialize_dataset,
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


GPQA_PIN = "41d1213cd7a4998605a26c2798500652572007161b3a92817ba46b35befcd305"
# Any well-formed digest; these offline tests never construct the real dataset,
# so what matters is the shape the field validates and the identity it moves.
SOME_DIGEST = f"sha256:{'ab' * 32}"


def spec(**overrides) -> CatalogTaskSpec:
    """A complete spec that needs neither the network nor the installed catalog."""
    values = {
        "inspect_evals_version": "0.21.0",
        "task_name": GPQA,
        "task_version": "3-D",
        "upstream_dataset_revision": GPQA_PIN,
        "choice_order_seed": 1734,
        "materialized_dataset_digest": SOME_DIGEST,
        "params": {
            "cot": True,
            "high_level_domain": None,
            "shuffle_choices": 42,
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
        ("upstream_dataset_revision", "0" * 64),
        ("upstream_dataset_revision", None),
        ("choice_order_seed", 1735),
        ("materialized_dataset_digest", f"sha256:{'cd' * 32}"),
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


def test_the_fingerprint_covers_the_whole_declared_field_set():
    """The parametrize above is only complete while it names every field.

    A field added to the dataclass and forgotten in `to_dict` is not a pin, and
    the per-field test cannot notice a field it was never told about.
    """
    hashed = set(spec().to_dict()) - {"schema_version"}
    assert hashed == set(CatalogTaskSpec.__dataclass_fields__)


def test_a_materialized_dataset_digest_is_mandatory_and_shaped():
    """The dataset identity is the one field with no honest absent value."""
    for value in (None, "", "deadbeef", f"sha256:{'ab' * 16}", "sha1:" + "a" * 64):
        with pytest.raises(ContractError, match="materialized_dataset_digest"):
            spec(materialized_dataset_digest=value)


def test_an_absent_upstream_revision_is_allowed_but_distinct():
    """`None` is honest for a task that declares no pin -- and is still hashed."""
    assert spec(upstream_dataset_revision=None).upstream_dataset_revision is None
    with pytest.raises(ContractError, match="upstream_dataset_revision"):
        spec(upstream_dataset_revision="   ")


def test_a_non_positive_choice_order_seed_is_refused():
    """`None` already means "no choices to order", so 0 cannot mean it too."""
    for value in (0, -1, True):
        with pytest.raises(ContractError, match="choice_order_seed"):
            spec(choice_order_seed=value)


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
        "materialized_dataset_digest": SOME_DIGEST,
        "choice_order_seed": 1734,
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

    That is the whole point of a complete parameter set, and 0.21 is what proved
    it: upstream dropped `epochs` and added `shuffle_choices`, and because both
    are read off the installation the change landed on the fingerprint instead of
    on the run.
    """
    value = installed_spec()
    assert dict(value.params) == {
        "cot": True,
        "high_level_domain": None,
        "shuffle_choices": 42,
        "subdomain": None,
    }
    assert value.task_version == "3-D"
    assert value.inspect_evals_version


def test_an_unknown_parameter_is_refused():
    with pytest.raises(ContractError, match="no parameters named"):
        installed_spec(params={"temperature": 0.0})


def test_a_revision_upstream_does_not_pin_is_refused():
    with pytest.raises(ContractError, match="not one of the pins"):
        installed_spec(upstream_dataset_revision="0" * 64)


def test_the_upstream_revision_is_read_off_the_installation():
    """The caller does not have to restate a declaration it cannot get wrong.

    `gpqa_diamond` declares exactly one pin beside the task, so a caller that
    says nothing gets it written in rather than a `None` that would lose it.
    """
    assert installed_spec().upstream_dataset_revision == GPQA_PIN


def test_a_task_the_catalog_does_not_register_is_refused():
    with pytest.raises(ContractError, match="registers no task"):
        CatalogTaskSpec.for_installed_task(
            "inspect_evals/not_a_real_task",
            materialized_dataset_digest=SOME_DIGEST,
            choice_order_seed=None,
            limit=1,
            epochs=1,
            seed=1,
            shuffle=False,
        )


def test_a_catalog_that_is_not_installed_is_refused():
    with pytest.raises(ContractError, match="entry point"):
        CatalogTaskSpec.for_installed_task(
            "not_a_catalog/some_task",
            materialized_dataset_digest=SOME_DIGEST,
            choice_order_seed=None,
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
# deterministic materialization
#
# Synthetic `MemoryDataset` fixtures throughout. The shapes are the ones
# measured on the four portfolio tasks -- `str` input, message-list input,
# `str`/`list[str]`/empty target, 2..13 choices, `int` and `str` sample ids,
# int-keyed metadata -- so these prove the seam against the real shapes without
# constructing a real dataset, which is a network call this package forbids.
# --------------------------------------------------------------------------


SEED = 1734


def memory_task(samples, **task_kwargs) -> Task:
    return Task(
        dataset=MemoryDataset(list(samples)),
        solver=generate(),
        scorer=choice(),
        **task_kwargs,
    )


def choice_samples(order=("delta", "alpha", "charlie", "bravo"), target="B"):
    """One sample whose choices arrive in a given (upstream-random) order."""
    return [Sample(id="s1", input="pick one", choices=list(order), target=target)]


def test_canonicalization_is_idempotent():
    """Running the seam twice is running it once: the second pass moves nothing."""
    task = memory_task(choice_samples())
    first = materialize_dataset(task, choice_order_seed=SEED)
    snapshot = [(s.choices, s.target) for s in task.dataset]
    second = materialize_dataset(task, choice_order_seed=SEED)
    assert first == second
    assert [(s.choices, s.target) for s in task.dataset] == snapshot


def test_the_digest_is_identical_across_two_canonicalize_and_seed_cycles():
    """The property AP-6 exists for.

    Two constructions of the same dataset that upstream permuted differently --
    which is exactly what an unseeded `random.Random(None)` produces -- must
    digest the same once canonicalized and seeded from that known state.
    """
    one = memory_task(choice_samples(("delta", "alpha", "charlie", "bravo"), "B"))
    two = memory_task(choice_samples(("alpha", "bravo", "charlie", "delta"), "A"))
    assert materialize_dataset(one, choice_order_seed=SEED) == materialize_dataset(
        two, choice_order_seed=SEED
    )


def test_an_unseeded_upstream_permutation_is_what_the_seam_removes():
    """The counter-proof: without canonicalizing, the two orders disagree.

    Kept as a test rather than a comment because it is the reason the seam
    canonicalizes before seeding, and a refactor that dropped the
    canonicalization would otherwise still pass every test above.
    """
    one = memory_task(choice_samples(("delta", "alpha", "charlie", "bravo"), "B"))
    two = memory_task(choice_samples(("alpha", "bravo", "charlie", "delta"), "A"))
    one.dataset.shuffle_choices(seed=SEED)
    two.dataset.shuffle_choices(seed=SEED)
    assert dataset_digest(one.dataset) != dataset_digest(two.dataset)


def test_the_target_is_remapped_for_a_string_target():
    task = memory_task(choice_samples(("delta", "alpha", "charlie", "bravo"), "B"))
    materialize_dataset(task, choice_order_seed=SEED)
    sample = list(task.dataset)[0]
    # Whatever the seeded permutation did, the letter still addresses "alpha".
    assert sample.choices[ord(sample.target) - ord("A")] == "alpha"


def test_the_target_is_remapped_for_a_list_target():
    """`truthfulqa` shape: several acceptable answers, all of them remapped."""
    task = memory_task(
        [
            Sample(
                id="s1",
                input="pick any",
                choices=["delta", "alpha", "charlie", "bravo"],
                target=["B", "D"],
            )
        ]
    )
    materialize_dataset(task, choice_order_seed=SEED)
    sample = list(task.dataset)[0]
    assert isinstance(sample.target, list)
    assert {sample.choices[ord(t) - ord("A")] for t in sample.target} == {
        "alpha",
        "bravo",
    }


def test_a_target_pointing_at_a_duplicated_choice_resolves_deterministically():
    """Two of `gpqa_diamond`'s 198 samples carry a duplicated distractor.

    Sorting alone leaves tied entries in whatever order upstream handed over,
    which is the random order the seam exists to remove. The lowest position
    holding the answer text is chosen instead, so the same dataset resolves the
    same way from either incoming order.
    """
    one = memory_task(
        [Sample(id="s1", input="q", choices=["same", "other", "same"], target="A")]
    )
    two = memory_task(
        [Sample(id="s1", input="q", choices=["same", "same", "other"], target="B")]
    )
    assert materialize_dataset(one, choice_order_seed=SEED) == materialize_dataset(
        two, choice_order_seed=SEED
    )


def test_the_seam_is_a_no_op_without_choices():
    """`ifeval` and `bfcl` shape: no choices, empty target, nothing to order."""
    task = memory_task(
        [Sample(id=1, input="write a poem", target="", metadata={"kwargs": {0: {}}})]
    )
    before = [(s.input, s.target, s.metadata) for s in task.dataset]
    digest = materialize_dataset(task, choice_order_seed=None)
    assert [(s.input, s.target, s.metadata) for s in task.dataset] == before
    assert digest == dataset_digest(task.dataset)


def test_a_choiceless_dataset_refuses_a_declared_seed():
    """A seed over a dataset with no choices would pin a permutation that never ran."""
    task = memory_task([Sample(id="s1", input="q", target="")])
    with pytest.raises(ContractError, match="no sample"):
        materialize_dataset(task, choice_order_seed=SEED)


def test_a_dataset_with_choices_refuses_an_absent_seed():
    task = memory_task(choice_samples())
    with pytest.raises(ContractError, match="choice_order_seed cannot be None"):
        materialize_dataset(task, choice_order_seed=None)


def test_an_empty_target_beside_choices_is_refused():
    """Never measured in the portfolio, and there is no answer position to remap."""
    task = memory_task([Sample(id="s1", input="q", choices=["a", "b"], target="")])
    with pytest.raises(UnsupportedCanonicalSampleShape, match="empty target"):
        materialize_dataset(task, choice_order_seed=SEED)


def test_a_message_list_input_is_projected_without_its_generated_ids():
    """`bfcl` shape. Inspect mints a fresh UUID per message at construction.

    Two datasets with identical content therefore carry different message ids,
    and a projection that included them would report every single run as a
    digest mismatch.
    """
    from inspect_ai.model import ChatMessageUser

    def built():
        return memory_task(
            [Sample(id="s1", input=[ChatMessageUser(content="call a tool")], target="x")]
        )

    one, two = built(), built()
    messages = [list(s.input)[0] for s in (list(one.dataset)[0], list(two.dataset)[0])]
    assert messages[0].id != messages[1].id
    assert dataset_digest(one.dataset) == dataset_digest(two.dataset)


def test_a_non_default_message_field_is_refused():
    from inspect_ai.model import ChatMessageUser

    task = memory_task(
        [
            Sample(
                id="s1",
                input=[ChatMessageUser(content="hi", metadata={"who": "upstream"})],
                target="x",
            )
        ]
    )
    with pytest.raises(UnsupportedCanonicalSampleShape, match="non-default"):
        dataset_digest(task.dataset)


@pytest.mark.parametrize(
    "field, value",
    [
        ("files", {"data.csv": "local.csv"}),
        ("setup", "echo hello"),
        ("sandbox", "docker"),
    ],
)
def test_an_unprojected_sample_field_is_refused(field, value):
    """Empty on all 2946 portfolio samples, so refusing them costs nothing now."""
    task = memory_task([Sample(id="s1", input="q", target="x", **{field: value})])
    with pytest.raises(UnsupportedCanonicalSampleShape, match=field):
        dataset_digest(task.dataset)


def test_integer_metadata_keys_are_accepted_as_an_index_map():
    """`ifeval` carries `metadata.kwargs` as `{0: {...}, 1: {...}}` on all 541.

    Accepted and rendered as decimal strings, because an all-integer key set
    cannot collide with a string key that is not there.
    """
    task = memory_task(
        [Sample(id=1, input="q", target="", metadata={"kwargs": {0: {}, 1: {"n": 3}}})]
    )
    assert dataset_digest(task.dataset).startswith("sha256:")


def test_mixed_metadata_keys_are_refused():
    """Rendering `0` as `"0"` is only lossless while no string key is already `"0"`."""
    task = memory_task(
        [Sample(id="s1", input="q", target="", metadata={"m": {0: "a", "0": "b"}})]
    )
    with pytest.raises(UnsupportedCanonicalSampleShape, match="object keys"):
        dataset_digest(task.dataset)


def test_a_non_json_metadata_value_is_refused():
    task = memory_task(
        [Sample(id="s1", input="q", target="", metadata={"path": Path("D:/local")})]
    )
    with pytest.raises(UnsupportedCanonicalSampleShape, match="not JSON data"):
        dataset_digest(task.dataset)


def test_the_digest_is_order_bearing():
    """Same samples, different order, is a different dataset."""
    first = Sample(id="a", input="one", target="x")
    second = Sample(id="b", input="two", target="y")
    assert dataset_digest(MemoryDataset([first, second])) != dataset_digest(
        MemoryDataset([second, first])
    )


def test_the_digest_separates_every_projected_field():
    """A field the digest does not distinguish is a field it does not cover."""
    base = dict(id="s1", input="q", choices=["a", "b"], target="A", metadata={"k": 1})
    variants = (
        {"id": "s2"},
        {"input": "different"},
        {"choices": ["a", "c"]},
        {"target": "B"},
        {"metadata": {"k": 2}},
    )
    baseline = dataset_digest(MemoryDataset([Sample(**base)]))
    for override in variants:
        moved = dataset_digest(MemoryDataset([Sample(**(base | override))]))
        assert moved != baseline, f"{sorted(override)} did not move the digest"


def test_materialize_dataset_requires_a_task():
    with pytest.raises(ContractError, match="Inspect Task"):
        materialize_dataset(object(), choice_order_seed=SEED)


# --------------------------------------------------------------------------
# construct(): the seam in place, without reaching the network
#
# `registry_create` is the one network call in `construct`, so it is the one
# thing stubbed. Every check around it -- the installed distribution version, the
# real entry point, the real eval metadata, the real parameter contract, the real
# dataset pins -- runs against the live installation.
# --------------------------------------------------------------------------


def constructed_offline(monkeypatch, built: Task, **spec_overrides):
    value = spec(**spec_overrides)
    monkeypatch.setattr(
        "Gepetto.E3.assessment.catalog_engine.registry_create",
        lambda kind, name, **params: built,
    )
    return value, CatalogExecutionEngine([value]).construct(value)


def task_shaped_like_gpqa(**kwargs) -> Task:
    """What `registry_create` would return: choices, and the version pin on it."""
    return memory_task(
        choice_samples(("delta", "alpha", "charlie", "bravo"), "B"),
        metadata={"full_task_version": "3-D"},
        **kwargs,
    )


def test_construct_canonicalizes_seeds_and_stamps_the_materialized_digest(monkeypatch):
    value, built = constructed_offline(monkeypatch, task_shaped_like_gpqa())
    stamped = built.metadata[DATASET_DIGEST_KEY]
    assert stamped == dataset_digest(built.dataset)
    # The final order is the seeded permutation of the canonical one, not the
    # canonical one itself -- the canonicalization is the known state the seed
    # permutes from, which is why it is not observable here. What is observable:
    # the choices survive intact and the target still addresses its answer.
    sample = list(built.dataset)[0]
    assert sorted(sample.choices) == ["alpha", "bravo", "charlie", "delta"]
    assert sample.choices[ord(sample.target) - ord("A")] == "alpha"
    # The version pin `construct` read is still on the task beside the digest.
    assert built.metadata["full_task_version"] == "3-D"
    assert value.choice_order_seed == SEED


def test_construct_still_refuses_a_model_after_the_seam(monkeypatch):
    """The seam did not displace the refusal: it is still `construct`'s last word."""
    built = task_shaped_like_gpqa()
    built.scorer = [resolves_a_model()]
    with pytest.raises(ContractError, match="get_model"):
        constructed_offline(monkeypatch, built)


def test_construct_is_digest_stable_across_two_constructions(monkeypatch):
    """The round trip a spec is pinned from: construct, digest, construct again."""
    first = constructed_offline(monkeypatch, task_shaped_like_gpqa())[1]
    digest = first.metadata[DATASET_DIGEST_KEY]
    second = constructed_offline(
        monkeypatch,
        memory_task(
            choice_samples(("alpha", "bravo", "charlie", "delta"), "A"),
            metadata={"full_task_version": "3-D"},
        ),
        materialized_dataset_digest=digest,
    )[1]
    assert second.metadata[DATASET_DIGEST_KEY] == digest


def test_execute_refuses_a_dataset_that_does_not_match_the_pinned_digest(
    monkeypatch, tmp_path
):
    """Before the eval, not after the bill.

    No model is bound and no endpoint is reached: the refusal lands before
    `inspect_eval`, which is the whole point of checking here.
    """
    value = spec()
    engine = CatalogExecutionEngine([value])
    monkeypatch.setattr(
        "Gepetto.E3.assessment.catalog_engine.registry_create",
        lambda kind, name, **params: task_shaped_like_gpqa(),
    )
    with pytest.raises(ContractError, match="not the dataset that was pinned"):
        engine.execute(
            subject=subject(),
            task=catalog_assessment_task(value, dimension="capability_quality"),
            target=target(),
            evidence_dir=tmp_path / "scratch",
        )


# --------------------------------------------------------------------------
# the Gepetto task contract
# --------------------------------------------------------------------------


def test_the_assessment_task_carries_the_spec_fingerprint():
    value = spec()
    task = catalog_assessment_task(value, dimension="capability_quality")
    assert task.inputs[SPEC_FINGERPRINT_KEY] == value.fingerprint()
    assert task.task_id == value.task_name
    assert task.task_version == value.task_version
    assert task.assets["materialized_dataset_digest"] == (
        value.materialized_dataset_digest
    )
    assert task.assets["upstream_dataset_revision"] == (
        value.upstream_dataset_revision
    )
    assert task.assets["choice_order_seed"] == value.choice_order_seed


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
def recorded_subject(recorded_log):
    """The subject the probe measured, exactly as it recorded it."""
    return AssessmentSubject.from_dict(
        (recorded_log.eval.metadata or {})["assessment_subject"]
    )


def test_the_recorded_log_is_self_consistent_under_the_v1_spec_schema(recorded_log):
    """The probe's own identities still round-trip -- as the V1 facts they are.

    BL-134 AP-6 replaced the single `dataset_revision` pin with three fields, so
    the payload on this log can no longer build a `CatalogTaskSpec`: the two new
    identity-bearing facts -- the choice-ordering seed and the materialized
    dataset digest -- were never recorded, and inventing them is exactly the guess
    the digest exists to prevent.

    What is still checkable is checked here: the recorded fingerprint really is
    the fingerprint of the recorded payload. That is the claim the old fixture
    made, stated over the data instead of over a dataclass that no longer accepts
    it, so the round-trip evidence survives the schema change.
    """
    metadata = recorded_log.eval.metadata or {}
    payload = metadata["assessment_task"]["inputs"]["catalog_spec"]
    assert payload["schema_version"] == 1
    assert _identity(SPEC_DOMAIN, payload) == metadata[SPEC_FINGERPRINT_KEY]


def test_a_v1_schema_log_is_not_recoverable_by_the_current_engine(
    tmp_path, recorded_log, recorded_subject
):
    """A V1 run is not V2 evidence, and refusing it is the correct outcome.

    The V1 spec pinned an upstream dataset revision, which never said what the
    construction came out as. This run's answer choices were permuted by an
    unseeded RNG and nothing recorded the result, so there is no current spec this
    log belongs to. Recovery says so instead of accepting the log under a
    fingerprint that now means something different.
    """
    metadata = recorded_log.eval.metadata or {}
    shutil.copyfile(RECORDED_LOG, tmp_path / RECORDED_LOG.name)
    engine = CatalogExecutionEngine([spec()])
    with pytest.raises(ContractError, match="no pinned catalog spec matches"):
        engine.recover_completed(
            subject=recorded_subject,
            task=AssessmentTask.from_dict(metadata["assessment_task"]),
            target=target(),
            evidence_dir=tmp_path,
        )


@pytest.fixture
def restamped(tmp_path, recorded_log, recorded_subject):
    """The recorded upstream log under a current-schema Gepetto identity.

    The committed fixture stays byte-verbatim on disk; this writes a working copy
    whose identity block is re-stamped for a current spec, because a V1 payload
    cannot be carried forward (see the two tests above).

    Only the Gepetto identity block moves -- the task and the spec fingerprint.
    The subject is the one the probe recorded, and every byte the mapping actually
    reads (`eval`, `plan`, `results`, `stats`, `samples`) is the real
    multi-sample upstream log. That is what the mapping tests prove and it is a
    property of the log's shape, not of the identity stamped on it.
    """
    value = spec()
    task = catalog_assessment_task(value, dimension="capability_quality")
    log = read_eval_log(str(RECORDED_LOG))
    log.eval.metadata = dict(log.eval.metadata or {}) | {
        "assessment_subject": recorded_subject.to_dict(),
        "assessment_task": task.to_dict(),
        SPEC_FINGERPRINT_KEY: value.fingerprint(),
    }
    write_eval_log(log, str(tmp_path / RECORDED_LOG.name))
    return value, task


@pytest.fixture
def recovered(tmp_path, restamped, recorded_subject):
    """Recover that log through the public engine path."""
    value, task = restamped
    engine = CatalogExecutionEngine([value])
    recovery = engine.recover_completed(
        subject=recorded_subject,
        task=task,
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


def test_recovery_counts_the_run_shape(recovered, recorded_log, restamped):
    value, _ = restamped
    observation = recovered.result.observation
    assert observation["n_samples"] == value.limit
    assert observation["n_epochs"] == value.epochs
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
    recovered, restamped
):
    value, _ = restamped
    provenance = recovered.result.provenance
    assert provenance["engine"] == ENGINE_NAME
    assert provenance["spec_fingerprint"] == value.fingerprint()
    assert provenance["catalog_spec"]["materialized_dataset_digest"] == (
        value.materialized_dataset_digest
    )
    # Gepetto-owned run control travels on the result, in one place, so a
    # recovered run still says how it was driven.
    assert provenance["execution_parameters"] == {
        "epochs": value.epochs,
        "limit": value.limit,
        "max_connections": QUALITY_MAX_CONNECTIONS,
    }
    assert provenance["log_identity"].startswith("sha256:")
    assert provenance["log_identity"] == provenance["log"]["identity"]


def test_recovery_refuses_a_log_from_another_subject(tmp_path, restamped):
    """A foreign log in a per-run scratch directory is a conflict, not noise."""
    value, task = restamped
    engine = CatalogExecutionEngine([value])
    with pytest.raises(AssessmentExecutionError, match="conflicts with task scope"):
        engine.recover_completed(
            subject=subject(device="some-other-device"),
            task=task,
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



# --------------------------------------------------------------------------
# the connection limit: a Gepetto-owned execution parameter with its own channel
#
# It used to be reachable only through `AssessmentSubject.sampling_parameters`,
# which put run control inside `subject_identity`. The channel is now the engine,
# and the old back-door is closed rather than merely out-prioritised.
# --------------------------------------------------------------------------


def test_quality_runs_use_the_one_fixed_campaign_connection_limit():
    """One fixed value for every Subject, and for the campaign it is 8.

    Fixing it is what makes quality numbers comparable: two Subjects measured at
    different concurrency are not measured under the same load. It is 8 rather
    than 1 because a quality run is not a latency probe -- the wall-clock of a
    concurrent run is not a latency measurement, and latency and TTCR come only
    from a separate sequential run, taken by overriding this explicitly.
    """
    assert QUALITY_MAX_CONNECTIONS == 8
    assert CatalogExecutionEngine([spec()]).max_connections == 8
    # The sequential latency run and a concurrency sweep are the same channel with
    # an explicit value, which is the point of it being a parameter at all.
    assert CatalogExecutionEngine([spec()], max_connections=1).max_connections == 1
    assert CatalogExecutionEngine([spec()], max_connections=16).max_connections == 16


@pytest.mark.parametrize("value", [0, -1, True, 1.0, None, "4"])
def test_a_non_positive_connection_limit_is_refused(value):
    with pytest.raises(ContractError, match="max_connections"):
        CatalogExecutionEngine([spec()], max_connections=value)


def offline_engine(monkeypatch, **engine_kwargs):
    """An engine whose spec pins the digest its stubbed task really materialises.

    `registry_create` returns a FRESH task per call, which matters: `construct`
    canonicalizes and seed-shuffles in place, so handing back one shared object
    would shuffle an already-shuffled dataset on the second construction.
    """
    monkeypatch.setattr(
        "Gepetto.E3.assessment.catalog_engine.registry_create",
        lambda kind, name, **params: task_shaped_like_gpqa(),
    )
    bootstrap = spec()
    digest = (
        CatalogExecutionEngine([bootstrap])
        .construct(bootstrap)
        .metadata[DATASET_DIGEST_KEY]
    )
    value = spec(materialized_dataset_digest=digest)
    return value, CatalogExecutionEngine([value], **engine_kwargs)


def test_a_subject_may_not_declare_the_connection_limit(monkeypatch, tmp_path):
    """Refused, not overridden, and refused before the installation is read.

    A Subject that declares a connection limit already carries it inside
    `subject_identity`; winning quietly here would leave that identity claiming
    something the run did not do.
    """
    value, engine = offline_engine(monkeypatch)
    polluted = subject(
        sampling_parameters={
            "temperature": 0.0,
            "max_tokens": 2048,
            "max_connections": 4,
        }
    )
    with pytest.raises(ContractError, match="Gepetto-owned execution parameter"):
        engine.execute(
            subject=polluted,
            task=catalog_assessment_task(value, dimension="capability_quality"),
            target=target(),
            evidence_dir=tmp_path / "scratch",
        )


def test_the_connection_limit_reaches_the_model_configuration(monkeypatch, tmp_path):
    """The channel is only a channel if the value arrives at the endpoint driver."""
    captured: dict[str, object] = {}

    def fake_get_model(name, **kwargs):
        captured["config"] = kwargs["config"]
        raise RuntimeError("stop before the eval")

    value, engine = offline_engine(monkeypatch, max_connections=3)
    monkeypatch.setattr(
        "Gepetto.E3.assessment.catalog_engine.get_model", fake_get_model
    )
    with pytest.raises(AssessmentExecutionError, match="stop before the eval"):
        engine.execute(
            subject=subject(),
            task=catalog_assessment_task(value, dimension="capability_quality"),
            target=target(),
            evidence_dir=tmp_path / "scratch",
        )
    config = captured["config"]
    assert config.max_connections == 3
    # The Subject still owns sampling, and the spec still owns the generation seed.
    assert config.temperature == 0.0
    assert config.seed == value.seed


# --------------------------------------------------------------------------
# the generation budget: the second Gepetto-owned execution parameter
#
# Gepetto passed Inspect no request timeout, so Inspect's own 600 s client
# default fired and returned an empty completion -- which scores as a wrong
# answer, charging a slower build quality points for being slow. The budget has
# its own channel now, on the same terms as the connection limit.
# --------------------------------------------------------------------------


def test_the_generation_budget_covers_a_full_length_completion():
    """The default is derived from measurement, not chosen.

    A completion cannot exceed `max_tokens`, which is 65536 subject-wide. The
    slowest decode rate measured anywhere in the campaign on a generation that
    actually decoded is 8.868 tok/s (4202 output tokens in 473.8 s of working
    time, `inspect_evals/gpqa_diamond` at concurrency 8), so a full-length
    completion needs 65536 / 8.868 = 7390 s. The longest long-context call
    measured adds ~455 s of prefill once scaled to that build.

    The assertion is the property, not the arithmetic: whatever the constant is,
    it must still cover a full-length completion at the slowest rate on record
    with margin left over.
    """
    max_tokens = 65536
    slowest_tokens_per_second = 8.868
    floor = max_tokens / slowest_tokens_per_second
    assert QUALITY_GENERATION_TIMEOUT_SECONDS >= 2 * floor
    # And it is the campaign constant, not a per-run choice.
    assert QUALITY_GENERATION_TIMEOUT_SECONDS == 18000
    assert CatalogExecutionEngine([spec()]).generation_timeout_seconds == 18000
    # A shorter budget is reachable the same way an explicit concurrency is,
    # which is the point of it being a parameter at all.
    assert (
        CatalogExecutionEngine(
            [spec()], generation_timeout_seconds=60
        ).generation_timeout_seconds
        == 60
    )


@pytest.mark.parametrize("value", [0, -1, True, 1.0, None, "600"])
def test_a_non_positive_generation_budget_is_refused(value):
    with pytest.raises(ContractError, match="generation_timeout_seconds"):
        CatalogExecutionEngine([spec()], generation_timeout_seconds=value)


def test_a_subject_may_not_declare_the_generation_budget(monkeypatch, tmp_path):
    """Refused, not overridden -- exactly as for the connection limit.

    The engine's merge would win anyway. That is not the point: a Subject that
    declares it is carrying an execution parameter inside `subject_identity`, so
    two runs of one Subject at two budgets would look like two Subjects.
    """
    value, engine = offline_engine(monkeypatch)
    polluted = subject(
        sampling_parameters={
            "temperature": 0.0,
            "max_tokens": 2048,
            "timeout": 600,
        }
    )
    with pytest.raises(ContractError, match="Gepetto-owned execution parameter"):
        engine.execute(
            subject=polluted,
            task=catalog_assessment_task(value, dimension="capability_quality"),
            target=target(),
            evidence_dir=tmp_path / "scratch",
        )


@pytest.mark.parametrize("remaining", [None, 17.25])
def test_the_generation_budget_reaches_both_deadlines(monkeypatch, tmp_path, remaining):
    """Both, because neither one alone is the fix.

    `GenerateConfig.timeout` is Inspect's budget for an entire request including
    retries, implemented as the retry loop's stop condition; it never reaches the
    model client. `client_timeout` is the provider-level budget and is what the
    httpx and OpenAI SDK clients are built with -- the 600 s default it replaces
    is the deadline that produced the `APITimeoutError`.
    """
    captured: dict[str, object] = {}

    def fake_get_model(name, **kwargs):
        captured.update(kwargs)
        raise RuntimeError("stop before the eval")

    value, engine = offline_engine(monkeypatch, generation_timeout_seconds=900)
    from Gepetto.E3.assessment.execution import ExecutionDeadline
    monkeypatch.setattr(
        "Gepetto.E3.assessment.catalog_engine.get_model", fake_get_model
    )
    with pytest.raises(AssessmentExecutionError, match="stop before the eval"):
        engine.execute(
            subject=subject(),
            task=catalog_assessment_task(value, dimension="capability_quality"),
            target=target(),
            evidence_dir=tmp_path / "scratch",
            **({"deadline": ExecutionDeadline(remaining, lambda: 0)} if remaining is not None else {}),
        )
    assert captured["config"].timeout == (900 if remaining is None else 18)
    assert captured["client_timeout"] == (900.0 if remaining is None else remaining)
    assert engine.generation_timeout_seconds == 900
    # The Subject still owns sampling and the spec still owns the seed.
    assert captured["config"].temperature == 0.0
    assert captured["config"].seed == value.seed


def test_the_budget_is_named_by_every_provider_route_the_adapter_can_produce():
    """A budget a provider would swallow into `**model_args` is not a budget.

    `_provider_prefix` produces exactly two shapes: the `vllm` provider, and the
    generic OpenAI-compatible one behind every `openai-api/*` name. Both take
    `client_timeout` as a named argument, so the value lands on a client rather
    than in a bag of unread kwargs.
    """
    from inspect_ai.model._providers.openai_compatible import OpenAICompatibleAPI
    from inspect_ai.model._providers.vllm import VLLMAPI

    for provider in (VLLMAPI, OpenAICompatibleAPI):
        assert "client_timeout" in signature(provider.__init__).parameters


def test_a_timed_out_attempt_cannot_be_retried_into_a_second_generation():
    """The retry decision, stated over Inspect's own stop condition.

    Inspect stops retrying once elapsed time reaches `config.timeout`. An attempt
    that exhausts the attempt budget has therefore also exhausted the retry
    budget -- they are the same number -- so the first timeout is the result and
    no regeneration is started from an empty KV cache.

    A cheap failure still retries, which is why this is a deadline and not
    `max_retries=0`: a connection blip that fails in a second must not become a
    scored-wrong sample.
    """
    from inspect_ai.model._retry import model_retry_config

    budget = QUALITY_GENERATION_TIMEOUT_SECONDS
    stop = model_retry_config(
        "m", None, budget, lambda _e: True, lambda _e: None, lambda _n, _s: None
    )["stop"]

    class _State:
        def __init__(self, attempt, elapsed):
            self.attempt_number = attempt
            self.seconds_since_start = elapsed

    # An attempt that ran out the budget ends the request.
    assert stop(_State(1, float(budget))) is True
    # A failure that came back fast is still retried.
    assert stop(_State(1, 1.0)) is False


def test_the_budget_changes_no_identity_and_no_record(
    tmp_path, restamped, recorded_subject
):
    """The proof for MUST 5, stated over two whole records rather than by eye.

    Two engines that differ only in the generation budget recover the same log.
    Recovery is deterministic -- `run_id`, `started_at` and `completed_at` all
    come off the log -- so if the budget touched `subject_identity`, the
    execution identity, the result identity or any byte of the record, these two
    dictionaries would differ. They must be equal.
    """
    value, task = restamped
    records = []
    for budget in (QUALITY_GENERATION_TIMEOUT_SECONDS, 61):
        engine = CatalogExecutionEngine([value], generation_timeout_seconds=budget)
        recovery = engine.recover_completed(
            subject=recorded_subject,
            task=task,
            target=target(),
            evidence_dir=tmp_path,
        )
        assert recovery is not None
        records.append(recovery.result.to_dict())

    default_record, short_record = records
    assert default_record == short_record
    # Named individually too, so a regression says which identity moved.
    for field in ("subject_identity", "task_identity", "run_id", "result_identity"):
        assert default_record[field] == short_record[field]
    assert (
        default_record["provenance"]["execution_identity"]
        == short_record["provenance"]["execution_identity"]
    )
    # And the record form itself is unchanged: the budget is not a recorded
    # execution parameter, because `provenance` is hashed into `result_identity`
    # and a key here would give one measurement two record identities.
    assert default_record["provenance"]["execution_parameters"] == {
        "epochs": value.epochs,
        "limit": value.limit,
        "max_connections": QUALITY_MAX_CONNECTIONS,
    }
