"""BL-157 AP-3A: the one lossless Assessment -> EC intake projection.

EC is asked, never imitated: every accepted payload goes through the live
`plan_intake` and `check_generatable`, and every EC-side mismatch is shown to be
refused by EC itself before anything is written.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
from pathlib import Path

import pytest

from os_organism.E3.assessment import assessment_db as db
from os_organism.E3.assessment import method_v2_summary as projection
from os_organism.E3.assessment.contracts import AssessmentSubject, ContractError
from os_organism.E3.assessment.method_v2_summary import FieldClass, RefusalCause
from os_organism.EC.registry.generator import check_generatable, generate_client_release
from os_organism.EC.registry.intake import plan_intake

pytestmark = pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.assessment")

NOW = "2026-10-04T12:00:00+00:00"

SUBJECT = dict(
    runtime_profile_id="vllm-qwen38-k0", device="spark",
    hardware_provenance={"device_id": "spark-509a-d001"},
    model_artifact="Qwen/Qwen3.8-35B-NVFP4", model_revision="16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
    quantization="modelopt_nvfp4", runtime="vllm", runtime_version="26.09",
    container_identity="nvcr.io/nvidia/vllm:26.09-py3",
    tool_parser={"name": "qwen3_coder"}, reasoning_parser={"name": "qwen3"},
    effective_launch_parameters={
        "max_model_len": 262144, "gpu_memory_utilization": 0.85, "kv_cache_dtype": "auto",
        "dtype": "bfloat16", "served_model_name": "qwen38", "max_num_seqs": 4,
        "max_num_batched_tokens": 8192, "enable_chunked_prefill": True,
        "enable_auto_tool_choice": True, "language_model_only": True,
        "tool_call_parser": "qwen3_coder", "reasoning_parser": "qwen3",
        "container_name": "vllm_assessment", "port": 8001, "host": "0.0.0.0",
    },
    sampling_parameters={"temperature": 0.0, "max_tokens": 4096},
)
PLACEMENT = {
    "client_id": "internal_2", "container_name": "vllm_qwen38", "port": 8199,
    "start_script": "vllm_qwen38_start.sh", "stop_script": "vllm_stop.sh",
}


def subject(**changes):
    values = json.loads(json.dumps(SUBJECT))
    launch = changes.pop("launch", {})
    values["effective_launch_parameters"].update(launch)
    values["effective_launch_parameters"] = {
        key: value for key, value in values["effective_launch_parameters"].items() if value is not None}
    return AssessmentSubject.create(**(values | changes))


def refused(subject_value, placement=PLACEMENT):
    with pytest.raises(projection.ProjectionError) as caught:
        projection.project_ec_intake(subject_value, placement)
    return {(item.field, item.cause) for item in caught.value.refusals}


# --- the field table -------------------------------------------------------------------

@pytest.mark.tier_b
def test_every_subject_field_is_classified_exactly_once():
    assert tuple(projection.SUBJECT_FIELDS) == AssessmentSubject._FIELDS
    assert all(kind in FieldClass and target for kind, target in projection.SUBJECT_FIELDS.values())
    provenance = {name for name, (kind, _) in projection.SUBJECT_FIELDS.items()
                  if kind is FieldClass.ASSESSMENT_PROVENANCE}
    assert provenance == {"schema_version", "subject_identity", "hardware_provenance"}
    assert projection.LAUNCH_PARAMETERS["container_name"][0] is FieldClass.EC_PLACEMENT


# --- lossless, deterministic, accepted by live EC -------------------------------------

def test_every_behavioural_fact_maps_losslessly():
    payload = projection.project_ec_intake(subject(), PLACEMENT)
    launch = SUBJECT["effective_launch_parameters"]
    assert payload == {
        "runtime_profile_id": "vllm-qwen38-k0", "device": "spark",
        "model_id": SUBJECT["model_artifact"], "model_revision": SUBJECT["model_revision"],
        "runtime": "vllm", "runtime_version": "26.09", "container_image": SUBJECT["container_identity"],
        "quantization": "modelopt_nvfp4", "tool_parser": "qwen3_coder", "reasoning_parser": "qwen3",
        "dtype": "bfloat16", "served_model_name": "qwen38", "kv_cache_dtype": "auto",
        "context_ui_max": 262144, "context_max_technical": 262144,
        "kv_cache_budget_default": 0.85, "kv_cache_budget_ui_max": 0.85, "kv_cache_budget_max_technical": 0.85,
        "default_temperature": 0.0, "default_max_tokens": 4096,
        "model_display_name": "Qwen3.8-35B-NVFP4 (Qwen)",
        "cli_flags": {"runtime": {key: launch[key] for key in (
            "enable_auto_tool_choice", "enable_chunked_prefill", "language_model_only",
            "max_num_batched_tokens", "max_num_seqs")}},
        **PLACEMENT,
    }
    # Placement is the operator's: the tested container name and port are not carried over.
    assert payload["container_name"] != launch["container_name"]
    assert "hardware_provenance" not in json.dumps(payload) and "sha256:" not in json.dumps(payload)


@pytest.mark.tier_b
def test_the_same_input_projects_to_byte_identical_payloads():
    first = projection.intake_payload_bytes(projection.project_ec_intake(subject(), PLACEMENT))
    reordered = dict(reversed(list(SUBJECT["effective_launch_parameters"].items())))
    again = projection.intake_payload_bytes(projection.project_ec_intake(
        subject(effective_launch_parameters=reordered), dict(reversed(list(PLACEMENT.items())))))
    assert first == again


def test_the_projection_passes_live_intake_and_generatability():
    plan = plan_intake(projection.project_ec_intake(subject(), PLACEMENT), created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    assert check_generatable(plan.candidate) == []


@pytest.mark.tier_b
def test_a_runtime_native_parser_and_an_absent_parser_have_exact_tokens():
    payload = projection.project_ec_intake(subject(
        tool_parser={"mode": "runtime_native", "implementation": "gpt-oss-harmony"}, reasoning_parser=None,
        launch={"tool_call_parser": None, "reasoning_parser": None}), PLACEMENT)
    assert (payload["tool_parser"], payload["reasoning_parser"]) == ("runtime_native_harmony", "none")


def test_a_recorded_run_is_projected_from_the_store(tmp_path):
    from os_organism.E3.assessment import provenance_snapshot
    from os_organism.E3.assessment.tests.test_assessment_db import run

    store = tmp_path / "assessment.db"
    db.migrate(store)
    recorded = run(provenance_snapshot.capture_instrument_snapshot(), subject=subject())
    db.record_run(store, recorded)
    # The recorded run adds its own verdict: the Worker badge (PL 2026-10-06).
    assert projection.project_recorded_run(store, recorded.run_identity, PLACEMENT) == \
        projection.project_ec_intake(subject(), PLACEMENT, role_qualification=recorded.role_qualification)
    with pytest.raises(db.AssessmentStoreError, match="no recorded run"):
        projection.project_recorded_run(store, "method-v2-absent", PLACEMENT)
    # BL-158 AP-1: an INCOMPLETE run with a suitability class projects worker_capable false.
    incomplete = run(provenance_snapshot.capture_instrument_snapshot(), subject=subject(),
                     run_identity="method-v2-0002", role_qualification="INCOMPLETE",
                     role_suitability_class="AUTONOMOUS_WORKER")
    db.record_run(store, incomplete)
    assert projection.project_recorded_run(store, incomplete.run_identity, PLACEMENT)["worker_capable"] is False


# --- classified refusals ------------------------------------------------------------

PINNED_IMAGE = "nvcr.io/nvidia/vllm@sha256:557747337846eecf34486866f3d992383c6f8af869fdb0e365b5093fcaee02c2"
IN_IMAGE_TEMPLATE = "/opt/vllm/vllm-src/examples/tool_chat_template_llama4_pythonic.jinja"


@pytest.mark.tier_b
def test_an_in_image_template_of_a_pinned_image_is_projected_and_generated(tmp_path):
    """BL-157 AP-4-pre: F152-11's first qualified consumer. EC's own rule decides,
    and the generated serve line carries the template path."""
    payload = projection.project_ec_intake(subject(container_identity=PINNED_IMAGE,
                                                   launch={"chat_template": IN_IMAGE_TEMPLATE}), PLACEMENT)
    assert payload["chat_template"] == IN_IMAGE_TEMPLATE
    assert "chat_template" in projection.PROJECTED_COLUMNS
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    release = generate_client_release([plan.candidate], tmp_path, client_id="internal_2", dry_run=True)
    start = next(item.content for item in release.files if item.path == "vllm_qwen38_start.sh")
    assert f"--chat-template {IN_IMAGE_TEMPLATE}" in start[start.index("vllm serve"):]


@pytest.mark.parametrize("image,template,placement_extra,code", [
    (PINNED_IMAGE, "templates/llama4.jinja", {}, "CHAT_TEMPLATE_NOT_IN_IMAGE"),
    ("nvcr.io/nvidia/vllm:26.09-py3", IN_IMAGE_TEMPLATE, {}, "CHAT_TEMPLATE_IMAGE_NOT_PINNED"),
    (PINNED_IMAGE, "/templates/llama4.jinja",
     {"container": {"mounts": {"tpl": "/srv/templates:/templates:ro"}}}, "CHAT_TEMPLATE_MOUNTED"),
])
def test_a_host_or_unpinned_template_is_still_refused(image, template, placement_extra, code):
    with pytest.raises(projection.ProjectionError) as caught:
        projection.project_ec_intake(subject(container_identity=image, launch={"chat_template": template}),
                                     PLACEMENT | placement_extra)
    assert [(item.field, item.cause) for item in caught.value.refusals] == [
        ("effective_launch_parameters.chat_template", RefusalCause.CUSTOM_CHAT_TEMPLATE)]
    assert code in caught.value.refusals[0].detail


@pytest.mark.parametrize("artifact,suffix,name", [
    # The newest productive row's own format (`Qwen3.6-27B-NVFP4 (nvidia)`).
    ("nvidia/Qwen3.6-27B-NVFP4", None, "Qwen3.6-27B-NVFP4 (nvidia)"),
    ("nvidia/Llama-4-Scout-17B-16E-Instruct-NVFP4", None, "Llama-4-Scout-17B-16E-Instruct-NVFP4 (nvidia)"),
    ("RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4", None, "Llama-4-Scout-17B-16E-Instruct-NVFP4 (RedHatAI)"),
    ("Mia-AiLab/Qwen3.8-Flash-Next-NVFP4", "K3", "Qwen3.8-Flash-Next-NVFP4 K3 (Mia-AiLab)"),
    ("/model", None, "model"),
])
@pytest.mark.tier_b
def test_the_display_name_is_derived_from_the_artifact(artifact, suffix, name):
    """F157-12 / PL 2026-10-06: derived, never typed; not a launch fact."""
    assert projection.derived_display_name(artifact, suffix) == name
    placement = PLACEMENT | ({"display_name_suffix": suffix} if suffix else {})
    payload = projection.project_ec_intake(subject(model_artifact=artifact, launch={"model": None}), placement)
    assert payload["model_display_name"] == name
    assert "model_display_name" in projection.PROJECTED_COLUMNS, "owned: an UPDATE re-derives it (PL 2026-10-06)"


DIGEST = "sha256:557747337846eecf34486866f3d992383c6f8af869fdb0e365b5093fcaee02c2"


def test_an_image_tag_is_composed_onto_the_digest_and_reaches_the_script(tmp_path):
    """R1 (BL-157 AP-4-pre): `<repo>:<tag>@<digest>`; the Subject (and its
    identity) keeps the digest-only reference, the digest stays binding."""
    pinned = subject(container_identity=f"nvcr.io/nvidia/vllm@{DIGEST}",
                     launch={"chat_template": IN_IMAGE_TEMPLATE})
    payload = projection.project_ec_intake(pinned, PLACEMENT | {"image_tag": "26.09-py3"})
    assert payload["container_image"] == f"nvcr.io/nvidia/vllm:26.09-py3@{DIGEST}"
    assert pinned.container_identity == f"nvcr.io/nvidia/vllm@{DIGEST}"
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals            # incl. the chat_template digest-pin rule
    assert plan.candidate.runtime_release == "vLLM 26.09-py3"
    release = generate_client_release([plan.candidate], tmp_path, client_id="internal_2", dry_run=True)
    start = next(item.content for item in release.files if item.path == "vllm_qwen38_start.sh")
    assert f'IMAGE="nvcr.io/nvidia/vllm:26.09-py3@{DIGEST}"' in start and '"$IMAGE"' in start
    spec = next(item.content for item in release.files if item.path.endswith(".yaml"))
    assert f"image: nvcr.io/nvidia/vllm:26.09-py3@{DIGEST}" in spec


@pytest.mark.parametrize("role,badge", [("QUALIFIED", True), ("NOT_QUALIFIED", False), ("INCOMPLETE", False),
                                        (None, None)])
def test_the_worker_badge_is_the_runs_qualification(role, badge):
    """PL 2026-10-06: `worker_capable` is derived from the run, never typed;
    NOT_QUALIFIED and INCOMPLETE (BL-158 AP-1) never set it; without a run
    (pure projection) it is not stated."""
    payload = projection.project_ec_intake(subject(), PLACEMENT, role_qualification=role)
    assert payload.get("worker_capable") is badge
    assert projection.QUALIFICATION_COLUMNS == {"worker_capable"}
    with pytest.raises(ContractError):
        projection.project_ec_intake(subject(), PLACEMENT, role_qualification="WORKER")


@pytest.mark.parametrize("suitability", sorted(db.ROLE_SUITABILITY_CLASSES))
@pytest.mark.parametrize("role", ["QUALIFIED", "INCOMPLETE"])
@pytest.mark.tier_b
def test_the_suitability_class_passes_through_unchanged(suitability, role):
    """BL-158 AP-1: EC has no suitability column. The class is checked and changes
    no projected value -- `worker_capable` stays the run's role verdict."""
    plain = projection.project_ec_intake(subject(), PLACEMENT, role_qualification=role)
    assert projection.project_ec_intake(subject(), PLACEMENT, role_qualification=role,
                                        role_suitability_class=suitability) == plain
    assert "role_suitability_class" not in plain
    with pytest.raises(ContractError, match="role_suitability_class"):
        projection.project_ec_intake(subject(), PLACEMENT, role_qualification=role,
                                     role_suitability_class="WORKER")


@pytest.mark.tier_b
def test_a_known_structured_flag_is_projected_as_canonical_json():
    compilation = {"mode": 0, "cudagraph_mode": "FULL_DECODE_ONLY", "cudagraph_capture_sizes": [4]}
    payload = projection.project_ec_intake(subject(launch={"compilation_config": compilation}), PLACEMENT)
    assert json.loads(payload["cli_flags"]["runtime"]["compilation_config"]) == compilation
    assert projection.STRUCTURED_LAUNCH_PARAMETERS == {"compilation_config", "default_chat_template_kwargs",
                                                       "engram_config", "limit_mm_per_prompt", "speculative_config"}


# --- BL-158 AP-7 WO-7-B (DP59): the Qwen3.8 nvidia-32k Subject has a lossless EC form ----------

NVIDIA = {"model_artifact": "nvidia/Qwen3.8-27B-NVFP4", "model_revision": "482ca0f3832238542f8f5295dde86b5f22711d80"}
KWARGS = {"reasoning_effort": "medium", "preserve_thinking": False}


@pytest.mark.tier_b
def test_default_chat_template_kwargs_reach_the_serve_line_after_the_parsers():
    payload = projection.project_ec_intake(subject(launch={"default_chat_template_kwargs": KWARGS}), PLACEMENT)
    flag = payload["cli_flags"]["runtime"]["default_chat_template_kwargs"]
    assert flag == '{"preserve_thinking":false,"reasoning_effort":"medium"}'
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    script = _script(payload)
    line = "--default-chat-template-kwargs '{\"preserve_thinking\":false,\"reasoning_effort\":\"medium\"}'"
    assert line in script and script.index("--reasoning-parser qwen3") < script.index(line)


@pytest.mark.tier_b
def test_modelopt_mixed_is_a_canonical_token_without_a_flag():
    payload = projection.project_ec_intake(subject(quantization="modelopt_mixed"), PLACEMENT)
    assert payload["quantization"] == "modelopt_mixed" and "--quantization" not in _script(payload)


@pytest.mark.parametrize("changes,sampling", [
    (NVIDIA, {"top_p": 0.95, "top_k": 20, "extra_body": {"thinking_token_budget": -1}}),   # generation_config
    ({}, {"top_p": 1.0, "top_k": 0}),                                                        # vLLM's own defaults
    (NVIDIA, {"extra_body": {"thinking_token_budget": -1}}),
])
@pytest.mark.tier_b
def test_sampling_at_the_servers_default_is_accepted_and_noted(changes, sampling):
    payload = projection.project_ec_intake(
        subject(**changes, sampling_parameters={"temperature": 1.0, "max_tokens": 32768} | sampling), PLACEMENT)
    assert payload["notes"] == projection.SAMPLING_NOTE == "sampling_note = defaults; per-role knobs -> BL-127 (F158-53)"
    assert (payload["default_temperature"], payload["default_max_tokens"]) == (1.0, 32768)
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals


@pytest.mark.tier_b
def test_without_a_default_key_no_note_is_written():
    assert "notes" not in projection.project_ec_intake(subject(), PLACEMENT)


def _script(payload):
    """The generated start script of one projected payload (EC's intake + generator, dry run, in memory)."""
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    release = generate_client_release([plan.candidate], Path("."), client_id="internal_2", dry_run=True)
    assert not release.refusals
    return next(item.content for item in release.files if item.path == "vllm_qwen38_start.sh")


MOUNT = {"mounts": {"hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"}}


@pytest.mark.tier_b
def test_a_placement_container_section_becomes_cli_flags_container():
    """Placement-owned `cli_flags.container` (MUST 2): EC validates it and keeps it beside the runtime flags."""
    payload = projection.project_ec_intake(subject(), PLACEMENT | {"container": MOUNT})
    assert payload["cli_flags"]["container"] == MOUNT and "runtime" in payload["cli_flags"]
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    assert json.loads(plan.candidate.cli_flags)["container"] == MOUNT
    assert "container" not in projection.PROJECTED_COLUMNS


@pytest.mark.parametrize("container,expected", [
    # Malformed before EC sees it: the projection refuses the placement itself.
    ({}, {("placement.container", RefusalCause.INVALID_PLACEMENT)}),
    ("/hf:/root", {("placement.container", RefusalCause.INVALID_PLACEMENT)}),
    # Well-formed but invalid for EC: EC's own validation refuses the cli_flags it lands in.
    ({"env": {"HF_TOKEN": "x"}}, {("cli_flags", RefusalCause.EC_VALUE_REFUSED)}),
    ({"volumes": {}}, {("cli_flags", RefusalCause.EC_VALUE_REFUSED)}),
])
@pytest.mark.tier_b
def test_an_unusable_container_section_is_refused(container, expected):
    assert refused(subject(), PLACEMENT | {"container": container}) == expected


K3 = {"num_speculative_tokens": 3, "method": "mtp", "draft": {"tensor_parallel_size": 1}}


@pytest.mark.tier_b
def test_k3_a_structured_launch_fact_is_one_canonical_json_string():
    """PL ruling E-1: scalar `cli_flags.runtime`, structured facts serialized once, canonically."""
    payload = projection.project_ec_intake(subject(launch={"speculative_config": K3}), PLACEMENT)
    flag = payload["cli_flags"]["runtime"]["speculative_config"]
    assert flag == '{"draft":{"tensor_parallel_size":1},"method":"mtp","num_speculative_tokens":3}'
    assert json.loads(flag) == K3
    reordered = dict(reversed(list(K3.items())))
    assert projection.project_ec_intake(subject(launch={"speculative_config": reordered}), PLACEMENT) == payload
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    assert check_generatable(plan.candidate) == []
    assert json.loads(json.loads(plan.candidate.cli_flags)["runtime"]["speculative_config"]) == K3


def _refusal(row_id, changes, expected, placement=PLACEMENT, exact=True):
    return pytest.param(changes, placement, expected, exact, id=row_id)


_SAMPLED = {"temperature": 1.0, "max_tokens": 32768}

_REFUSALS = [
    *(_refusal(quantization, {"quantization": quantization, "launch": {"quantization": None}},
               {("quantization", RefusalCause.UNREPRESENTABLE_QUANTIZATION)})
      for quantization in ["NVFP4", "modelopt MIXED_PRECISION", "ModelOpt_NVFP4"]),
    _refusal("a_custom_chat_template_is_refused", {"launch": {"chat_template": "/templates/custom.jinja"}},
             {("effective_launch_parameters.chat_template", RefusalCause.CUSTOM_CHAT_TEMPLATE)}),
    *(_refusal(f"an_image_tag_that_cannot_be_composed_is_refused-{index}", {"container_identity": identity},
               {("placement.image_tag", RefusalCause.IMAGE_TAG_NOT_COMPOSABLE)}, PLACEMENT | {"image_tag": tag})
      for index, (identity, tag) in enumerate([
          ("nvcr.io/nvidia/vllm:26.09-py3", "26.09-py3"),                  # a tag reference, no digest
          (f"nvcr.io/nvidia/vllm:26.08-py3@{DIGEST}", "26.09-py3"),         # already tagged
          (f"nvcr.io/nvidia/vllm@{DIGEST}", "26.09 py3"),                   # not a docker tag
          (f"nvcr.io/nvidia/vllm@{DIGEST}", ".hidden"),
          (f"nvcr.io/nvidia/vllm@{DIGEST}", "x" * 129),
      ])),
    *(_refusal(f"an_unusable_display_suffix_is_refused-{index}", {},
               {("placement.display_name_suffix", RefusalCause.INVALID_PLACEMENT)},
               PLACEMENT | {"display_name_suffix": suffix})
      for index, suffix in enumerate(["", "two words", "x" * 33, 3])),
    *(_refusal(f"unsupported_sampling_is_refused-{index}", {"sampling_parameters": sampling},
               {(field, RefusalCause.UNSUPPORTED_SAMPLING) for field in fields})
      for index, (sampling, fields) in enumerate([
          ({"temperature": 0.0, "max_tokens": 4096, "seed": 7}, {"sampling_parameters.seed"}),
          ({"temperature": 0.2, "max_tokens": 4096, "top_p": 0.9, "top_k": 20},
           {"sampling_parameters.top_p", "sampling_parameters.top_k"}),
          ({"temperature": 0.0}, {"sampling_parameters.max_tokens"}),
          ({"max_tokens": 4096}, {"sampling_parameters.temperature"}),
          ({"temperature": True, "max_tokens": 0},
           {"sampling_parameters.temperature", "sampling_parameters.max_tokens"}),
      ])),
    *(_refusal(f"missing_placement_is_refused-{index}", {},
               {("placement.client_id", RefusalCause.MISSING_PLACEMENT)}, placement)
      for index, placement in enumerate([None, {}, {"container_name": "x"}])),
    _refusal("unknown_placement_keys_are_refused", {},
             {("placement.container_image", RefusalCause.INVALID_PLACEMENT)},
             PLACEMENT | {"container_image": "other:tag"}),
    # Passed as the whole launch mapping so a `None` value reaches the projection unfiltered.
    *(_refusal(f"a_launch_value_without_a_lossless_flag_form_is_refused-{index}",
               {"effective_launch_parameters": SUBJECT["effective_launch_parameters"] | {"speculative_config": value}},
               {("effective_launch_parameters.speculative_config", RefusalCause.UNREPRESENTABLE_LAUNCH_PARAMETER)})
      for index, value in enumerate(['{"method":"mtp"}', "two words", False, None, {}, []])),
    # An object under an unknown launch key never silently becomes a serve flag.
    *(_refusal(f"an_object_under_an_unknown_launch_key_is_refused-{index}", {"launch": {key: value}},
               {(f"effective_launch_parameters.{key}", RefusalCause.UNKNOWN_STRUCTURED_LAUNCH_PARAMETER)})
      for index, (key, value) in enumerate([
          ("container_env", {"VLLM_PLE_CPU_OFFLOAD": "1"}),
          ("cudagraph_capture_sizes", [4, 8]),
          ("hf_overrides", {"rope_scaling": None}),
      ])),
    *(_refusal(f"sampling_off_the_servers_default_stays_refused-{index}",
               changes | {"sampling_parameters": _SAMPLED | sampling},
               {(f"sampling_parameters.{field}", RefusalCause.UNSUPPORTED_SAMPLING)})
      for index, (changes, sampling, field) in enumerate([
          (NVIDIA, {"top_p": 0.9}, "top_p"),                                     # not the checkpoint's 0.95
          ({}, {"top_k": 20}, "top_k"),                                          # 20 is no default of this checkpoint
          (NVIDIA | {"launch": {"generation_config": "vllm"}}, {"top_p": 0.95}, "top_p"),   # checkpoint defaults off
          (NVIDIA, {"extra_body": {"thinking_token_budget": 8192}}, "extra_body"),
          (NVIDIA, {"extra_body": {"thinking_token_budget": -1, "chat_template_kwargs": {}}}, "extra_body"),
      ])),
    _refusal("a_launch_key_restating_a_subject_field_must_agree", {"launch": {"tool_call_parser": "hermes"}},
             {("effective_launch_parameters.tool_call_parser", RefusalCause.CONFLICTING_LAUNCH_PARAMETER)}),
    _refusal("a_parser_beyond_one_token_is_refused-0",
             {"tool_parser": {"name": "qwen3_coder", "plugin": "x.py"}, "launch": {"tool_call_parser": None}},
             {("tool_parser", RefusalCause.UNREPRESENTABLE_PARSER)}),
    _refusal("a_parser_beyond_one_token_is_refused-1",
             {"reasoning_parser": {"name": "invented"}, "launch": {"reasoning_parser": None}},
             {("reasoning_parser", RefusalCause.UNREPRESENTABLE_PARSER)}),
    # EC's typed validation runs inside the projection; other refusals may accompany it.
    _refusal("ec_typed_validation_refuses_out_of_range_values", {"launch": {"gpu_memory_utilization": 85}},
             {("kv_cache_budget_default", RefusalCause.EC_VALUE_REFUSED)}, exact=False),
]


@pytest.mark.parametrize("changes,placement,expected,exact", _REFUSALS)
def test_unrepresentable_quantization_is_refused(changes, placement, expected, exact):
    found = refused(subject(**changes), placement)
    if exact:
        assert found == expected
    else:
        assert found >= expected


@pytest.mark.tier_b
def test_every_refusal_is_reported_at_once():
    causes = {cause for _, cause in refused(subject(
        quantization="NVFP4", sampling_parameters={"temperature": 0.0, "max_tokens": 1, "seed": 1},
        launch={"chat_template": "x", "quantization": None}), None)}
    assert causes == {RefusalCause.UNREPRESENTABLE_QUANTIZATION, RefusalCause.UNSUPPORTED_SAMPLING,
                      RefusalCause.CUSTOM_CHAT_TEMPLATE, RefusalCause.MISSING_PLACEMENT}


@pytest.mark.tier_b
def test_compressed_tensors_nvfp4_is_generated_without_a_quantization_flag(tmp_path):
    """BL-157 AP-3B: vLLM resolves a compressed-tensors checkpoint itself, so the
    canonical token reaches EC and the serve line carries no --quantization."""
    payload = projection.project_ec_intake(subject(quantization="compressed_tensors_nvfp4",
                                                   launch={"quantization": None}), PLACEMENT)
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    release = generate_client_release([plan.candidate], tmp_path, client_id="internal_2", dry_run=True)
    start = next(item.content for item in release.files if item.path == "vllm_qwen38_start.sh")
    assert "--quantization" not in start[start.index("vllm serve"):]

# Content hashes here describe isolated fixture bytes, never Device assets.
def _asset_input(key, kind, length=1):
    from os_organism.EC.device_agents.deploy.manifests import canonical_asset_manifest

    return canonical_asset_manifest({
        "version": 1, "mount_key": key, "kind": kind, "sources": {"fixture": "a" * 40},
        "recipe_sha256": "sha256:" + "b" * 64,
        "members": [{"path": "data/file", "length": length, "sha256": "sha256:" + "c" * 64}],
    })


def _composed_case(mia):

    image = "vllm/vllm-openai:qwen38-flash-next@sha256:fc120ece0a388cc0aa1caad4a9f1cd92113484ab7ec2fd0efadd62585be05bf8"
    # Synthetic policy for both fixtures, never an operating point.
    memory = {
        "auto_reserve_gib": 26, "auto_kv_target_gib": 20, "fixed_estimate_mib": 80774,
        "min_kv_mib": 4275, "cgroup_slack_gib": 5, "cgroup_host_reserve_gib": 16,
        "admission_extra_gib": 4, "context_tokens": 262144, "max_sequences": 1,
        "watchdog": {"poll_seconds": 1, "grace_seconds": 0, "consecutive_samples": 5,
                     "available_floor_gib": 6, "free_floor_gib": 2, "free_available_ceiling_gib": 10},
    }
    if mia:
        model = "Mia-AiLab/Qwen3.8-Flash-Next-NVFP4"
        revision = "925d7be6c14c6c9442ef83e8f05b5a3c39304f69"
        mounts = {
            "cache": ("/root/.cache/huggingface", "cache"),
            "ple": ("/root/.cache/vllm/ple_cache/Mia-AiLab--Qwen3.8-Flash-Next-NVFP4", "ple"),
        }
        env = {"HF_HOME": "/root/.cache/huggingface"}
    else:
        model = "primitive-ai/Qwen3.8-Flash-Next-mixed-NVFP4-FP8"
        revision = "07915ee79ec217c117e8a57bf2557a4a1418c10f"
        root = "/usr/local/lib/python3.12/dist-packages/vllm"
        mounts = {
            "cache": ("/root/.cache/huggingface", "cache"), "model": ("/model", "model_view"),
            "ple": ("/ples_nvfp4", "ple"), "worker": (root + "/v1/ple_offload/worker.py", "overlay"),
            "layer": (root + "/models/qwen3_8_flash_next/nvidia/ple_layer.py", "overlay"),
            "connector": (root + "/v1/ple_offload/connector.py", "overlay"),
        }
        env = {
            "HF_HOME": "/root/.cache/huggingface", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
            "VLLM_GDN_DECODE_KERNEL": "triton", "VLLM_PLE_CPU_OFFLOAD": "1",
            "VLLM_PLE_OFFLOAD_READY_TIMEOUT": "3600", "VLLM_PLE_QUANT_DIR": "/ples_nvfp4",
        }
    container = {"env": env, "mounts": {key: target + ":ro" for key, (target, _) in mounts.items()}}
    composition = {
        "version": 1,
        "invocation": {"mode": "image_entrypoint", "serve_locator": None if mia else "/model",
                       "revision_flag": "include" if mia else "omit"},
        "assets": [
            {"mount_key": key, "kind": kind, "manifest_sha256": _asset_input(key, kind)[0]}
            for key, (_, kind) in mounts.items()
        ],
        "resource_policy": {"version": 1, "memory": memory},
    }
    launch = {
        "container": container, "composition": composition, "max_num_seqs": 1,
        "served_model_name": "qwen3.8-flash-next" if mia else "qwen3.8-primitive",
        "language_model_only": None, "kv_cache_dtype": "fp8" if mia else "auto",
        "gpu_memory_utilization": 0.80 if mia else 0.85,
        "mamba_ssm_cache_dtype": "bfloat16", "load_format": "safetensors", "safetensors_load_strategy": "lazy",
        "speculative_config": {
            "method": "mtp", "num_speculative_tokens": 3,
            **({"use_local_argmax_reduction": True} if mia else {}),
        },
        **({"compilation_config": {"cudagraph_mode": "FULL_DECODE_ONLY", "cudagraph_capture_sizes": [4]}}
           if mia else {"distributed_executor_backend": "mp"}),
    }
    sources = {key: f"/fixture/assets/{key}" for key in mounts}
    return subject(model_artifact=model, model_revision=revision, container_identity=image, launch=launch), sources


@pytest.mark.parametrize("mia", [False, True], ids=["primitive", "mia"])
def test_composed_launch_projection_and_local_generation(mia, tmp_path):
    from copy import deepcopy
    from shlex import split

    import yaml

    item, sources = _composed_case(mia)
    payload = projection.project_ec_intake(item, PLACEMENT | {"mount_sources": sources})
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    candidate = plan.candidate
    assert generate_client_release([candidate], tmp_path, dry_run=True).refusals
    from os_organism.EC.device_agents.deploy.manifests import compute_profile_bundle_id
    from os_organism.EC.registry.generator.core import GenerationError
    from os_organism.EC.registry.intake import plan_update

    assets = payload["cli_flags"]["composition"]["assets"]
    inputs = tuple(_asset_input(a["mount_key"], a["kind"])[1] for a in assets)
    first = assets[0]
    digest, changed = _asset_input(first["mount_key"], first["kind"], 2)
    modified = (changed, *inputs[1:])
    duplicate = inputs[0].replace("{", '{"version":1,', 1)
    invalid = [
        duplicate, inputs[0].replace('"version":1', '"version":true'),
        inputs[0].replace("a" * 40, "main"), inputs[0].replace("c" * 64, "unknown"),
        inputs[0].replace('"length":1', '"length":false'), inputs[0].replace("b" * 64, "latest"),
        inputs[0].replace("{", '{"digest":null,', 1),
        _asset_input("other", first["kind"])[1], _asset_input(first["mount_key"], "config")[1],
    ]
    for bad in (modified, inputs[1:], inputs + inputs[:1], *((raw, *inputs[1:]) for raw in invalid)):
        with pytest.raises(GenerationError, match="asset manifest"):
            generate_client_release([candidate], tmp_path, local_composition=True, asset_manifests=bad)
        assert not list(tmp_path.iterdir())
    dry = generate_client_release([candidate], tmp_path, dry_run=True, local_composition=True,
                                  asset_manifests=inputs)
    flags = deepcopy(payload["cli_flags"])
    flags["composition"]["assets"][0]["manifest_sha256"] = digest
    updated = plan_update(candidate, {"cli_flags": flags}, now=NOW)
    assert updated.ok
    moved = generate_client_release([updated.candidate], tmp_path, dry_run=True, local_composition=True,
                                    asset_manifests=modified)
    assert moved.profile_bundle_id != dry.profile_bundle_id
    written = generate_client_release([candidate], tmp_path, local_composition=True, asset_manifests=inputs)
    assert written.profile_bundle_id == compute_profile_bundle_id(tmp_path)
    from os_organism.EC.device_agents.deploy.build import BuildError, classify_release

    assert not dry.refusals and not written.refusals
    with pytest.raises(BuildError, match="COMPOSITION_PREVIEW"):
        classify_release(tmp_path)
    assert dry.profile_bundle_id == written.profile_bundle_id
    mixed = tmp_path / "mixed"
    plain = projection.project_ec_intake(subject(runtime_profile_id="vllm-plain"), PLACEMENT | dict(
        container_name="vllm_plain", start_script="vllm_plain_start.sh", port=8200))
    ordinary = plan_intake(plain, created_via="assessment", now=NOW).candidate
    result = generate_client_release([candidate, ordinary], mixed, productive_composition=True,
                                     asset_manifests=inputs)
    assert result.ok and result.profile_bundle_id == compute_profile_bundle_id(mixed)
    assert result.profile_bundle_id != dry.profile_bundle_id
    specs, scripts = classify_release(mixed)
    assert len(specs) == len(inputs) + 2 and len(scripts) == 3
    assert (mixed / "vllm_qwen38_start.sh").read_bytes() == b"#!/bin/sh\nexit 126 # DEVICE_GUARD_REQUIRED\n"
    assert (mixed / next(tmp_path.glob("*.yaml")).name).read_bytes() == next(tmp_path.glob("*.yaml")).read_bytes()
    with pytest.raises(GenerationError, match="collision"):
        generate_client_release([candidate, candidate], mixed, productive_composition=True, asset_manifests=inputs)
    assert all((tmp_path / member.path).read_bytes() == member.content.encode() for member in dry.files)
    script = (tmp_path / "vllm_qwen38_start.sh").read_text(encoding="utf8")
    assert script.index("exit 78") < script.index("docker run")
    args = split(script[script.index("docker run"):].replace(" " + chr(92) + "\n", " "))
    image_index = args.index(item.container_identity)
    docker, serve = args[:image_index], args[image_index + 1:]
    assert serve[0] == (item.model_artifact if mia else "/model")
    assert serve[1] == "--host" and "serve" not in serve
    assert serve[1:5] == ["--host", "0.0.0.0", "--port", "8199"]
    assert serve.count("--revision") == int(mia)
    assert serve[serve.index("--served-model-name") + 1] == (
        "qwen3.8-flash-next" if mia else "qwen3.8-primitive"
    )
    assert serve[serve.index("--max-num-seqs") + 1] == "1"
    assert serve[serve.index("--max-num-batched-tokens") + 1] == "8192"
    assert json.loads(serve[serve.index("--speculative-config") + 1]) == {
        "method": "mtp", "num_speculative_tokens": 3,
        **({"use_local_argmax_reduction": True} if mia else {}),
    }
    assert [docker[i+1] for i, arg in enumerate(docker) if arg == "--volume"] == [
        payload["cli_flags"]["container"]["mounts"][key] for key in sorted(sources)
    ]
    assert "--cap-add" not in docker and "HF_TOKEN" not in docker
    assert "--memory" in docker and "--memory-swap" in docker
    spec = yaml.safe_load(next(tmp_path.glob("*.yaml")).read_text(encoding="utf8"))
    assert spec["profile"]["model"] == item.model_artifact
    assert spec["profile"]["port"] == 8199
    assert split(" ".join(spec["qualified"]["fixed_flags"])) == serve[:-6]
    assert spec["qualified"]["kv_cache_dtype"] == ("fp8" if mia else "auto")
    assert spec["defaults"]["kv_cache_budget"] == (0.80 if mia else 0.85)
    assert spec["metadata"]["composition"] == payload["cli_flags"]["composition"]
    assert set(refused(item, PLACEMENT | {"mount_sources": sources, "container": MOUNT}))


_PLE = ({"cpu_offload": False}, {"cpu_offload": True}, {"checkpoint_mapped": True}, {"disk_offload": True})


def _trial_candidate(mia, tmp_path, *, upgrade=False, selector=None):
    import hashlib

    from os_organism.EC.device_agents.deploy.build import (
        LocalAsset,
        build_trial_bundle,
        provision_local_assets,
    )
    from os_organism.EC.device_agents.deploy.manifests import canonical_asset_manifest

    subject, sources = _composed_case(mia)
    model = subject.model_artifact, subject.model_revision
    values = subject.to_dict()
    for derived in ("schema_version", "subject_identity"):
        values.pop(derived)
    if selector is not None:
        values["effective_launch_parameters"]["engram_config"] = selector
    if upgrade and upgrade != "direct":
        values["container_identity"] = (
            "nvcr.io/nvidia/vllm:26.12-py3@sha256:d67a0f152ac297159c7063a5b958beb7958b5c620b25e2a477ac63c98146da38"
            if upgrade == "ngc" else "other.example/test/wrapper:next@sha256:" + "9" * 64)
        values["effective_launch_parameters"]["composition"]["invocation"]["mode"] = "explicit_serve"
    if upgrade == "empty":
        values["container_identity"] = "other.example/test/empty:next@sha256:" + "7"*64
    assets = values["effective_launch_parameters"]["composition"]["assets"]
    inputs = {}
    serving = "cache" if mia else "model"
    for asset in assets:
        key, kind = asset["mount_key"], asset["kind"]
        pins = dict([model]) if key == serving else {"fixture/" + key: "a" * 40}
        recipe = b"fixture recipe " + key.encode()
        data = b"tiny " + key.encode()
        directory = kind != "overlay"
        name = "file" if directory else key + ".py"
        source = tmp_path / (key if directory else name)
        if key == serving:
            name = "weights/nested/shard"
            if mia:
                name = f"hub/models--{model[0].replace('/', '--')}/snapshots/{model[1]}/{name}"
            serving_name = name
        if not upgrade:
            if directory:
                (source / name).parent.mkdir(parents=True)
            (source / name if directory else source).write_bytes(data)
        digest, canonical = canonical_asset_manifest({
            "version": 1, "mount_key": key, "kind": kind, "sources": pins,
            "recipe_sha256": "sha256:" + hashlib.sha256(recipe).hexdigest(),
            "members": [{"path": name, "length": len(data),
                         "sha256": "sha256:" + hashlib.sha256(data).hexdigest()}],
        })
        asset["manifest_sha256"] = digest
        inputs[key] = LocalAsset(canonical.encode(), source, pins.copy(), recipe, directory)
        sources[key] = "/" + source.as_posix().replace(":", "").lstrip("/")

    payload = projection.project_ec_intake(AssessmentSubject.create(**values), PLACEMENT | {"mount_sources": sources})
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    flags = payload["cli_flags"]
    layout = {key: tmp_path / key for key in ("store", "agent_root", "profiles_root")}
    for root in layout.values():
        root.mkdir(exist_ok=True)
    if selector is None:
        assert "engram_config" not in flags["runtime"]
    else:
        word = json.dumps(selector, separators=(",", ":"))
        assert flags["runtime"]["engram_config"] == word
        assert json.loads(plan.candidate.cli_flags)["runtime"]["engram_config"] == word
    preview = tmp_path / ((upgrade or "preview") + (str(_PLE.index(selector)) if selector else ""))
    options = dict(local_composition=True, asset_manifests=tuple(a.manifest.decode() for a in inputs.values()))
    dry = generate_client_release([plan.candidate], preview, dry_run=True, **options)
    assert not dry.refusals and dry.profile_bundle_id
    with provision_local_assets(flags["composition"], inputs, container=flags["container"],
                                upstream=model, **layout) as verified:
        by_key = {mount.mount_key: mount for mount in verified}
        assert by_key.keys() == inputs.keys()
        assert (by_key[serving].path / serving_name).read_bytes() == b"tiny " + serving.encode()
        written = generate_client_release([plan.candidate], preview, **options)
        assert not written.refusals
        raw = build_trial_bundle(preview, expected_launch=dry.profile_bundle_id)
        bundle = json.loads(raw)
        assert bundle["expected_launch"] == written.profile_bundle_id
        for mount in verified:
            assert bundle["files"][f"asset-{mount.manifest_sha256[7:]}.json"].encode() == mount.manifest

    return raw, dict(
        inputs=inputs, composition=flags["composition"], container=flags["container"], upstream=model,
        image=values["container_identity"], configuration=bundle["files"][bundle["entry"]["spec"]].encode(),
        approved_roots={key: (tmp_path,) for key in inputs},
        argv=("0.80", "262144", "fp8") if mia else ("0.85", "262144", "auto"),
    )


@pytest.mark.parametrize("fault", [
    None, "overlay_free", "worker", "layer", "connector", "kind", "quant", "forward", "0", "true", "",
])
def test_legacy_ple_overlay(fault):
    item, sources = _composed_case(fault == "overlay_free")
    payload = projection.project_ec_intake(item, PLACEMENT | {"mount_sources": sources})
    assert plan_intake(payload, created_via="assessment", now=NOW).ok
    flags = payload["cli_flags"]
    container = flags["container"]
    env = container["env"]
    key = "VLLM_PLE_CPU_OFFLOAD"
    env[key] = "1"
    if fault in ("worker", "layer", "connector"):
        container["mounts"][fault] = container["mounts"][fault].replace(".py:", ".other:")
    elif fault == "kind":
        next(a for a in flags["composition"]["assets"] if a["mount_key"] == "layer")["kind"] = "config"
    elif fault == "quant":
        env["VLLM_PLE_QUANT_DIR"] = "/elsewhere"
    elif fault == "forward":
        del env[key]
        container["env_names"] = [key]
    elif fault in ("0", "true", ""):
        env[key] = fault
    assert plan_intake(payload, created_via="assessment", now=NOW).ok == (fault is None)
    if fault is None:
        for selector in _PLE:
            flags["runtime"]["engram_config"] = json.dumps(selector, separators=(",", ":"))
            assert not plan_intake(payload, created_via="assessment", now=NOW).ok


def test_composed_provision_and_trial_use_same_launch(tmp_path, monkeypatch):
    import hashlib
    import os
    import shutil
    import subprocess
    import sys

    from os_organism.EC.device_agents import app
    from os_organism.EC.device_agents.app.core import profile_inventory as pi
    from os_organism.EC.device_agents.deploy import build

    primitive, mia = tmp_path / "primitive", tmp_path / "mia"
    primitive.mkdir()
    mia.mkdir()
    first = _trial_candidate(False, primitive)
    second = _trial_candidate(True, mia)
    upgrades = [_trial_candidate(is_mia, folder, upgrade=pin)
                for pin in ("ngc", "synthetic") for is_mia, folder in ((True, mia), (False, primitive))]
    selections = [(_trial_candidate(True, mia, upgrade=mode, selector=selector), selector)
                  for mode, selector in [*(("ngc", choice) for choice in _PLE),
                                         ("direct", _PLE[0]), ("empty", _PLE[1])]]
    stage = tmp_path / "stage"
    shutil.copytree(Path(app.__file__).parent, stage / "app", ignore=shutil.ignore_patterns("__pycache__"))
    root = tmp_path / "trial"
    root.mkdir()
    monkeypatch.setattr(pi, "_authorize_trial", lambda request: request)
    monkeypatch.setattr(pi, "_trial_occupancy", lambda request: (request, True, True))
    monkeypatch.setattr(pi, "_observe_device", lambda q: pi._Occupancy(q, True, False, False, False))

    def restart():
        return pi.TrialSlot("fixture", root, agent_root=stage, profiles_root=primitive / "profiles_root")

    previous = restart().initialize()
    def member(item):
        return item.source / json.loads(item.manifest)["members"][0]["path"] if item.directory else item.source

    paths = {member(item) for _, case in (first, second) for item in case["inputs"].values()}
    opened = []
    raw_open, path_open = os.open, Path.open

    def observe(path, flags, *args, **kwargs):
        if Path(path) in paths:
            assert not flags & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_CREAT)
            opened.append(Path(path))
        return raw_open(path, flags, *args, **kwargs)

    def metadata_only(path, *args, **kwargs):
        assert path not in paths
        return path_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", observe)
    monkeypatch.setattr(Path, "open", metadata_only)
    prior = None
    cases = [(item, None) for item in (first, second, first, upgrades[0])]
    cases.extend(selections)
    cases.extend((item, None) for item in upgrades[1:])
    for step, ((raw, case), selector) in enumerate(cases):
        slot = restart()
        previous = slot.assign(previous, raw, bundle=hashlib.sha256(raw).hexdigest())
        entry = json.loads(raw)["entry"]
        fixture = [entry["start_script"], case["argv"], [str(x.source) for x in case["inputs"].values()], selector]

        def staged(expected):
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", _STAGED_TRIAL], cwd=stage,
                input=json.dumps([*fixture, expected]), text=True, capture_output=True, timeout=45,
            )
            assert result.returncode == 0, (result.stdout, result.stderr)
            assert "TRIAL_OK" in result.stdout

        staged("asset evidence refused")
        settings = build._settings(case["upstream"], case["image"], case["configuration"],
                                   case["composition"], case["container"])
        qualified = build.content_id([("launch", settings)])
        if step == 3 or selector is not None:
            with pytest.raises(ValueError, match="requalification"):
                build.approve_trial_assets(slot, previous, **case, qualified_launch=prior)
        build.approve_trial_assets(slot, previous, **case, qualified_launch=qualified)
        prior = qualified
        expected = [member(item) for item in case["inputs"].values()]
        assert sorted(opened) == (sorted(expected) if step < 2 else [])
        opened.clear()
        staged("preview refused")
        if step == 0:
            previous = slot.clear(previous)
    offline = case["inputs"]["model"].source
    offline.rename(primitive / "offline")
    staged("unavailable installed asset")


_STAGED_TRIAL = r"""
import json
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from app.core import profile_inventory as pi, resolver

script, argv, paths, selector, expected = json.load(sys.stdin)
base = Path.cwd().parent
root = base / "trial"
slot = pi.TrialSlot("fixture", root, agent_root=Path.cwd(), profiles_root=base / "primitive/profiles_root")
state = slot.summary()
intent = resolver.Intent("trial", state.display_name, state.revision, state.bundle, script, tuple(argv), state.session)
observed = []
def audit(event, args):
    if event in ("open", "os.listdir", "os.scandir") and isinstance(args[0], str):
        if any(Path(args[0]).is_relative_to(p) for p in paths):
            observed.append(args[0])
    if event == "subprocess.Popen":
        raise AssertionError("unexpected process")
sys.addaudithook(audit)

def refuse(reason, request=intent):
    try:
        resolver.start_heavy(slot, request)
    except (PermissionError, ValueError) as exc:
        assert reason in str(exc), (reason, str(exc))
    else:
        raise AssertionError("preview admitted")
    assert not observed, observed

refuse(expected)
if expected == "preview refused":
    refuse("stale namespace", replace(intent, session="stale"))
    refuse("foreign Trial", replace(intent, bundle="0"*64))
    refuse("wrong Heavy identity", replace(intent, revision="0"*64))
    refuse("stale Heavy command", replace(intent, argv=()))
    # Rebind the verified D5 fixture to an installed generation. Only the
    # release manifests and machine effects are synthetic here.
    from dataclasses import asdict
    from unittest.mock import MagicMock
    from app.core._asset_intake import _save_installed
    proof = pi._trial_deployment(state, root)
    agent = pi._AGENT = base / state.generation
    pi._PROFILES = base / "primitive/profiles_root"
    (agent / "config").mkdir(parents=True)
    (agent / "releases").mkdir()
    (agent / ".deploy.lock").touch()
    target = dict(device_id="fixture", client_id="fixture")
    release = "a"*64
    pi._agent_release = lambda: pi._canonical(dict(agent_payload_id=release))
    pi._installed_profiles = lambda: (None, None, None, pi._canonical(dict(client_id="fixture")))
    with pi._deployment() as (installed, _, check):
        record = slot._record(state.generation)
        record.update(device="local", deployment=dict(target=target, release=release, order="b"*64))
        raw = pi._canonical(record)
        generation = pi._sha(raw)
        (installed.root / generation).write_bytes(raw)
        installed._pointer.write_text(generation)
        (installed.root / state.bundle).write_bytes((root / state.bundle).read_bytes())
        proof["assignment"] = asdict(installed.summary())
        entry = dict(assets=proof, launch=state.expected_identity, release=release, device="spark")
        _save_installed(installed, {}, dict(target=target, approvals={generation: entry}), check)
    pi._observe_device = lambda q: pi._Occupancy(q, True, False, False, False)
    import shlex
    import yaml

    payload = json.loads((root / state.bundle).read_bytes())
    spec = yaml.safe_load(payload["files"][payload["entry"]["spec"]])
    preview = payload["files"][script]
    assert preview.index("exit 78") < preview.index("docker run")
    planned = shlex.split(preview[preview.index("docker run"):].replace(" " + chr(92) + "\n", " "))
    fixed = shlex.split(" ".join(spec["qualified"]["fixed_flags"]))
    assert planned[planned.index(state.image)+1:-6] == fixed
    assert fixed.count("--engram-config") == int(selector is not None)
    if selector is not None:
        assert fixed[fixed.index("--engram-config")+1] == json.dumps(selector, separators=(",", ":"))
    explicit = spec["metadata"]["composition"]["invocation"]["mode"] == "explicit_serve"
    upstream = spec["metadata"]["composition"]["invocation"]["serve_locator"] is None
    local_id = ("sha256:8dfb51692546996bdb95a33ba8bddfe37efd473e8ad39bc0b431de596c5b7918"
                if state.image.startswith("nvcr.io/") else "sha256:" + "c"*64)
    approved = state.image.split(":")[0]+"@"+state.image.split("@")[1]
    entrypoint = ["/opt/nvidia/nvidia_entrypoint.sh"] if explicit else ["vllm", "serve"]
    if state.image.startswith("other.example/test/empty:"):
        entrypoint = []
    def inspect(*args):
        assert args[:2] == ("image", "inspect")
        if args[-1] == state.image:
            return local_id + "|" + approved + "\n"
        assert args[-1] == local_id
        assert args[2:4] == ("--format", "{{json .Id}}\n{{json .Config}}")
        config = dict(Entrypoint=entrypoint, Env=[])
        return json.dumps(local_id) + "\n" + json.dumps(config) + "\n"
    resolver.linux._local = inspect
    total, cap = (124610, 102) if argv[0] == "0.80" else (160*1024, 141)
    facts = dict(total_mib=total, available_mib=(cap+4)*1024)
    resolver.linux._trial_memory_facts = lambda: facts.copy()
    store = MagicMock()
    store.check_before_launch.return_value.blocked = False
    resolver.CapabilityStore = lambda: store
    plan = resolver._precheck_trial(profile=state.display_name, revision=state.revision,
                                    session=state.session, bundle=state.bundle)
    assert plan["explicit_reserve_warning"] and plan["watchdog"]["grace_seconds"] == 0
    assert plan["memory_bytes"] == plan["memory_swap_bytes"] == cap << 30
    runner = resolver._trial_runner
    identity = "e"*64
    resolver.linux.named_container = MagicMock(side_effect=[None, None, None, None, None, identity])
    resolver.linux.verify_owned = MagicMock(return_value="running")
    runner._guarded = MagicMock(return_value=identity)
    runner.guard.require_progress = MagicMock()
    runner.subprocess = MagicMock()
    runner.subprocess.run.return_value.stdout = (identity+"\n").encode()
    start = resolver.TrialStart(**resolver.describe_trial()["start"])
    facts["available_mib"] -= 1
    try:
        resolver.start_trial(start)
    except resolver.HeavyConflict:
        pass
    else:
        raise AssertionError("stale precheck admitted")
    runner._guarded.assert_not_called()
    runner.subprocess.run.assert_not_called()
    facts["available_mib"] += 1
    if not explicit and selector is None:
        from copy import deepcopy
        from unittest.mock import patch

        key = "VLLM_PLE_CPU_OFFLOAD"
        if not upstream:
            # Exercise native conflicts with otherwise sufficient overlay evidence.
            for choice in ({"cpu_offload": False}, {"cpu_offload": True}, {"checkpoint_mapped": True}, {"disk_offload": True}):
                conflict = deepcopy(spec)
                word = shlex.quote(json.dumps(choice, separators=(",", ":")))
                conflict["qualified"]["fixed_flags"].append("--engram-config " + word)
                try:
                    resolver.validate_ple(conflict, proof["container"], proof["bindings"])
                except ValueError as exc:
                    assert "competing Trial PLE" in str(exc)
                else:
                    raise AssertionError(choice)
        faults = ["overlay_free"] if upstream else ["0", "true", "", "forward", "quant", "worker", "layer", "connector"]
        for fault in faults:
            changed = deepcopy(proof)
            container = changed["container"]
            env = container["env"]
            if fault in ("worker", "layer", "connector"):
                container["mounts"][fault] = container["mounts"][fault].replace(".py:", ".other:")
            elif fault == "quant":
                del env["VLLM_PLE_QUANT_DIR"]
            elif fault == "forward":
                del env[key]
                container["env_names"] = [key]
            else:
                env[key] = "1" if upstream else fault
            # Rebind approval so a stale settings digest cannot mask PLE admission.
            raw_spec = payload["files"][payload["entry"]["spec"]].encode()
            settings = pi._settings(tuple(changed["upstream"]), state.image, raw_spec,
                                    spec["metadata"]["composition"], container)
            changed["launch_id"] = pi._launch_digest({"launch": settings})
            with patch.object(pi, "_installed_approval", return_value=changed), patch.object(
                    resolver.linux, "named_container", return_value=None), patch.object(runner, "dispatch") as dispatch:
                try:
                    resolver.start_trial(start)
                except resolver.HeavyConflict:
                    pass
                else:
                    raise AssertionError(fault)
                dispatch.assert_not_called()
    if explicit and entrypoint and selector is None:
        from copy import deepcopy
        from unittest.mock import patch

        def refused_start(*, image_fault=False):
            with patch.object(runner, "dispatch") as dispatch:
                try:
                    resolver.start_trial(start)
                except resolver.HeavyConflict as exc:
                    if image_fault:
                        assert isinstance(exc.__context__, PermissionError), fault
                else:
                    raise AssertionError("unverified wrapper launch")
                dispatch.assert_not_called()

        for fault in ("repository", "digest", "id", "entry", "cmd"):
            injected = []
            def drift(*args):
                result = inspect(*args)
                if fault in ("repository", "digest"):
                    if args[-1] != state.image:
                        return result
                    repo, digest = approved.split("@")
                    changed = "foreign@" + digest if fault == "repository" else repo + "@sha256:" + "0"*64
                    altered = local_id + "|" + changed + "\n"
                elif args[-1] == local_id:
                    image, config = map(json.loads, result.splitlines())
                    if fault == "id":
                        image = "sha256:" + "1"*64
                    elif fault == "entry":
                        config["Entrypoint"] = ["/bin/sh"]
                    else:
                        config["Cmd"] = ["serve"]
                    altered = json.dumps(image) + "\n" + json.dumps(config) + "\n"
                else:
                    return result
                assert altered != result, fault
                injected.append(fault)
                return altered

            with patch.object(resolver.linux, "_local", drift):
                refused_start(image_fault=True)
            assert injected == [fault]
        for fault in ("revision", "mount"):
            changed = deepcopy(proof)
            if fault == "revision":
                changed["upstream"][1] = "2"*40
            else:
                mounts = changed["container"]["mounts"]
                key = "cache" if upstream else "model"
                mounts[key] = mounts[key][:-2] + "rw"
            with patch.object(pi, "_installed_approval", return_value=changed):
                refused_start()
        runner._guarded.assert_not_called()
    assert resolver.start_trial(start).instance_id == identity
    cmd, locks, limits, owner = runner._guarded.call_args.args
    legacy = [cmd[i+1] for i, arg in enumerate(cmd) if arg == "--env" and cmd[i+1].startswith("VLLM_PLE_CPU_OFFLOAD=")]
    assert legacy == ([] if upstream else ["VLLM_PLE_CPU_OFFLOAD=1"])
    assert len(locks) == 2 and limits == plan
    assert owner["launched"] == (local_id, state.revision)
    assert cmd[cmd.index(local_id)+1:-6] == fixed
    assert cmd.count("--engram-config") == int(selector is not None)
    assert "--entrypoint" not in cmd and cmd[cmd.index("--gpus")+1] == "all"
    assert sorted(cmd[i+1] for i, flag in enumerate(cmd) if flag == "--volume") == sorted(
        proof["container"]["mounts"].values())
    assert all(m.endswith(":ro") for m in proof["container"]["mounts"].values())
    runner.guard.require_progress.assert_called_once_with(identity, (state.session, state.bundle), plan["watchdog"])
    for flag in ("--memory", "--memory-swap"):
        assert cmd[cmd.index(flag)+1] == str(cap << 30)
    assert cmd[:4] == ["docker", "--host", "unix:///var/run/docker.sock", "run"]
    listener = cmd.index("--host", 4)
    assert cmd.count("--host") == 2 and cmd.count("--port") == 1
    assert cmd.count("serve") == int(explicit)
    model, revision = proof["upstream"]
    assert cmd[listener-1] == (model if upstream else "/model")
    assert cmd.count("--revision") == int(upstream)
    if upstream:
        assert cmd[cmd.index("--revision")+1] == revision
        assert "HF_HOME=" + proof["container"]["env"]["HF_HOME"] in cmd
    if explicit:
        assert cmd[listener-3:listener-1] == ["vllm", "serve"]
    assert cmd[listener:listener+4] == ["--host", "0.0.0.0", "--port", "8199"]
    assert "gepetto.candidate_session_id="+state.session in cmd
    assert "gepetto.candidate_bundle_id="+state.bundle in cmd
    assert cmd[-6:] == ["--gpu-memory-utilization", argv[0], "--max-model-len", argv[1], "--kv-cache-dtype", argv[2]]
    assert not observed, observed
assert not any(n == "os_organism" or n.startswith("os_organism.") for n in sys.modules)
print("TRIAL_OK")
"""


def test_composed_memory_distinguishes_explicit_warning_from_admission_refusal():
    from os_organism.EC.device_agents.app.core._trial_memory import _plan
    from os_organism.EC.registry.launch_schema import (
        CliFlagsShapeError,
        composed_memory_plan,
    )

    item, _ = _composed_case(True)
    policy = item.to_dict()["effective_launch_parameters"]["composition"]["resource_policy"]
    host = {"total_mib": 124610, "available_mib": 121856}
    result = composed_memory_plan(policy, **host, explicit_gmu_millis=800)
    for gmu in (None, 800):
        assert _plan(policy, **host, explicit_gmu_millis=gmu) == composed_memory_plan(
            policy, **host, explicit_gmu_millis=gmu)
    assert result["explicit_reserve_warning"] is True
    assert result["memory_bytes"] == result["memory_swap_bytes"] == 102 * (1 << 30)
    assert composed_memory_plan(policy, **host, explicit_gmu_millis=None)["gmu_millis"] < 800
    memory = policy["memory"]
    watchdog = memory["watchdog"]
    for evaluate, error in ((_plan, ValueError), (composed_memory_plan, CliFlagsShapeError)):
        for gmu, available, reason in [(850, 121856, "cgroup cap"), (800, 106*1024-1, "available memory"),
                                       (600, 121856, "KV budget")]:
            with pytest.raises(error, match=reason):
                evaluate(policy, total_mib=124610, available_mib=available, explicit_gmu_millis=gmu)
        for change in (dict(auto_reserve_gib=25), dict(auto_reserve_gib=27),
                       dict(cgroup_host_reserve_gib=15), dict(cgroup_host_reserve_gib=27),
                       dict(admission_extra_gib=3), dict(max_sequences=True),
                       dict(watchdog=dict(watchdog, grace_seconds=False)),
                       dict(watchdog=dict(watchdog, grace_seconds=1)),
                       dict(watchdog=dict(watchdog, poll_seconds=0)),
                       dict(watchdog=dict(watchdog, consecutive_samples=65537))):
            with pytest.raises(error):
                evaluate(dict(version=1, memory=memory | change), **host, explicit_gmu_millis=800)
        for invalid in (None, {}, {"version": 1, "memory": None}, {"version": 1, "memory": {}}):
            with pytest.raises(error):
                evaluate(invalid, **host, explicit_gmu_millis=800)


@pytest.mark.parametrize("artifact", [
    "primitive-ai/Qwen3.8-Flash-Next-mixed-NVFP4-FP8", "Mia-AiLab/Qwen3.8-Flash-Next-NVFP4",
    "nvidia/Qwen3.8-Flash-Next-FP4-Local", "nvidia/Qwen3.8-27B-NVFP4", "fixture",
])
def test_protected_composition_requires_bound_memory_even_on_another_image(artifact):
    from copy import deepcopy

    from os_organism.EC.device_agents.app.core._trial_memory import _bound_policy
    from os_organism.EC.registry.launch_schema import (
        CliFlagsShapeError,
        composition_for_row,
        parse_cli_flags,
    )

    item, sources = _composed_case(True)
    flags = projection.project_ec_intake(item, PLACEMENT | {"mount_sources": sources})["cli_flags"]
    row = dict(runtime="vllm", model_id=artifact, model_revision="a"*40, context_ui_max=262144,
               container_image="stock/vllm@sha256:" + "b"*64)
    spec = dict(profile=dict(model=artifact), qualified=dict(max_context=262144, fixed_flags=["--max-num-seqs 1"]))
    for fault in ("none", "absent", "null", "partial", "context", "sequence", "grace"):
        candidate = deepcopy(flags)
        composition = candidate["composition"]
        policy = composition["resource_policy"]
        memory = policy["memory"]
        if fault == "absent":
            del composition["resource_policy"]
        elif fault == "null":
            policy["memory"] = None
        elif fault == "partial":
            del memory["watchdog"]["poll_seconds"]
        elif fault == "context":
            memory["context_tokens"] -= 1
        elif fault == "sequence":
            memory["max_sequences"] += 1
        elif fault == "grace":
            memory["watchdog"]["grace_seconds"] = 1
        spec["metadata"] = dict(composition=composition)
        row["cli_flags"] = json.dumps(candidate)
        assert parse_cli_flags(row["cli_flags"]) == candidate
        if fault == "none":
            assert composition_for_row(row)["resource_policy"] == _bound_policy(spec)
        else:
            with pytest.raises(CliFlagsShapeError):
                composition_for_row(row)
            with pytest.raises(ValueError):
                _bound_policy(spec)


@pytest.mark.parametrize(("change", "reason"), [
    ({"invocation": {"mode": "image_entrypoint", "serve_locator": "/model", "revision_flag": "include"}},
     "local serve locator"),
    ({"assets": [{"mount_key": "model", "kind": "model_view", "manifest_sha256": "unknown"}]},
     "invalid asset manifest"),
    ({"resource_policy": {"version": 1, "memory": None, "cap_add": ["SYS_PTRACE"]}},
     "resource_policy requires exactly"),
])
def test_invalid_composition_cannot_reach_intake(change, reason):
    item, sources = _composed_case(False)
    values = item.to_dict()
    for field in ("schema_version", "subject_identity"):
        values.pop(field)
    values["effective_launch_parameters"]["composition"].update(change)
    invalid = AssessmentSubject.create(**values)
    with pytest.raises(projection.ProjectionError, match=reason):
        projection.project_ec_intake(invalid, PLACEMENT | {"mount_sources": sources})


@pytest.mark.parametrize("fault", ["missing", "redirect", "inherited", "wrong_mount"])
def test_upstream_preview_requires_exact_cache(fault):
    from os_organism.EC.registry.launch_schema import (
        CliFlagsShapeError,
        validate_cli_flags,
    )

    item, sources = _composed_case(True)
    flags = projection.project_ec_intake(item, PLACEMENT | {"mount_sources": sources})["cli_flags"]
    container = flags["container"]
    if fault == "missing":
        del container["env"]
    elif fault == "redirect":
        container["env"]["HF_HUB_CACHE"] = "/other"
    elif fault == "inherited":
        container["env_names"] = ["TRANSFORMERS_CACHE"]
    else:
        container["env"]["HF_HOME"] = "/other"
    reason = "reserved runtime cache environment" if fault in {"redirect", "inherited"} else "HF_HOME"
    with pytest.raises(CliFlagsShapeError, match=reason):
        validate_cli_flags(json.dumps(flags))


@pytest.mark.parametrize("value", [
    None, {}, [], True, False, 1, "cpu", '{"cpu_offload":false}', {"cpu_offload": 0},
    {"cpu_offload": "false"}, {"checkpoint_mapped": False}, {"disk_offload": False},
    {"cpu_offload": False, "disk_offload": True}, {"host_file_gather": True}, {"other": True},
])
def test_ple_refuses_lossy_projection(value):
    item, sources = _composed_case(True)
    values = item.to_dict()
    for key in ("schema_version", "subject_identity"):
        values.pop(key)
    values["effective_launch_parameters"]["engram_config"] = value
    invalid = AssessmentSubject.create(**values)
    with pytest.raises(projection.ProjectionError):
        projection.project_ec_intake(invalid, PLACEMENT | {"mount_sources": sources})


def test_ple_identity_and_omitted_adoption(tmp_path):
    from copy import deepcopy

    from os_organism.E3.assessment.ec_handoff import update_payload
    from os_organism.EC.registry.intake import plan_update
    from os_organism.EC.registry.launch_schema import profile_revision

    item, sources = _composed_case(True)
    placement = PLACEMENT | {"mount_sources": sources}
    omitted = projection.project_ec_intake(item, placement)
    original = plan_intake(omitted, created_via="assessment", now=NOW).candidate
    revisions = {profile_revision(original)}
    current = original
    for selector in _PLE:
        values = item.to_dict()
        for key in ("schema_version", "subject_identity"):
            values.pop(key)
        values["effective_launch_parameters"]["engram_config"] = selector
        selected = AssessmentSubject.create(**values)
        assert selected.subject_identity != item.subject_identity
        stated = projection.project_ec_intake(selected, placement)
        patch = update_payload(stated, {"cli_flags": current.cli_flags})
        result = plan_update(current, {"cli_flags": patch["cli_flags"]}, now=NOW)
        assert result.ok, result.refusals
        current = result.candidate
        revisions.add(profile_revision(current))
    assert len(revisions) == 5
    patch = update_payload(omitted, {"cli_flags": current.cli_flags})
    restored = plan_update(current, {"cli_flags": patch["cli_flags"]}, now=NOW).candidate
    assert restored.cli_flags == original.cli_flags
    assert projection.read_ec_cli_flags(restored.cli_flags) == omitted["cli_flags"]
    assert profile_revision(restored) == profile_revision(original)
    manifests = tuple(_asset_input(a["mount_key"], a["kind"])[1]
                      for a in omitted["cli_flags"]["composition"]["assets"])
    options = dict(dry_run=True, local_composition=True, asset_manifests=manifests)
    before = generate_client_release([original], tmp_path, **options)
    after = generate_client_release([restored], tmp_path, **options)
    assert before.ok and after.ok and before.files == after.files
    with pytest.raises(projection.ProjectionError):
        projection.project_ec_intake(subject(launch={"engram_config": _PLE[0]}), PLACEMENT)
    for key, value in [
        ("engram-config", '{"cpu_offload":true}'), ("engram_config.disk_offload", True),
        ("engram_config", '{"cpu_offload":false,"cpu_offload":true}'),
        ("engram_config", '{"cpu_offload": false}'), ("host_file_gather", True),
    ]:
        flags = deepcopy(omitted["cli_flags"])
        flags["runtime"][key] = value
        assert not plan_update(original, {"cli_flags": flags}, now=NOW).ok
    for env in ({"env_names": ["VLLM_ENGRAM_CONFIG"]}, {"env": {"HF_HOME": "/root/.cache/huggingface",
                                                               "VLLM_PLE_CPU_OFFLOAD": "1"}}):
        flags = deepcopy(omitted["cli_flags"])
        flags["container"].update(env)
        flags["runtime"]["engram_config"] = '{"cpu_offload":false}'
        assert not plan_intake(dict(omitted, cli_flags=flags), created_via="assessment", now=NOW).ok


def test_composition_revision_tracks_asset_and_policy_and_refuses_stale_updates():
    from copy import deepcopy

    from os_organism.EC.registry.intake import plan_update
    from os_organism.EC.registry.launch_schema import profile_revision

    item, sources = _composed_case(True)
    payload = projection.project_ec_intake(item, PLACEMENT | {"mount_sources": sources})
    prior = plan_intake(payload, created_via="assessment", now=NOW).candidate
    baseline = profile_revision(prior)
    for change in ("asset", "policy"):
        flags = deepcopy(payload["cli_flags"])
        composition = flags["composition"]
        if change == "asset":
            composition["assets"][0]["manifest_sha256"] = "sha256:" + "c" * 64
        else:
            composition["resource_policy"]["memory"]["watchdog"]["consecutive_samples"] += 1
        update = plan_update(prior, {"cli_flags": flags}, now=NOW)
        assert update.ok, update.refusals
        assert profile_revision(update.candidate) != baseline
    stale = deepcopy(payload["cli_flags"])
    stale["container"]["mounts"]["cache"] = "/fixture/new-cache:/root/.cache/huggingface:ro"
    assert not plan_update(prior, {"cli_flags": stale}, now=NOW).ok
    assert not plan_update(prior, {"cli_flags": {"runtime": {"max_num_seqs": 1}}}, now=NOW).ok
    assert plan_update(prior, {"cli_flags": None}, now=NOW).ok

@pytest.mark.parametrize("malformed", [{}, [], False, 0, "", None])
def test_present_falsey_composition_cannot_be_projected_as_legacy(malformed):
    item, sources = _composed_case(False)
    values = item.to_dict()
    for derived in ("schema_version", "subject_identity"):
        values.pop(derived)
    values["effective_launch_parameters"]["composition"] = malformed
    invalid = AssessmentSubject.create(**values)
    assert refused(invalid, PLACEMENT | {"mount_sources": sources}) == {
        ("cli_flags", RefusalCause.EC_VALUE_REFUSED),
    }
