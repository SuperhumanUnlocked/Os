"""BL-157 AP-3A: the one lossless Assessment -> EC intake projection.

EC is asked, never imitated: every accepted payload goes through the live
`plan_intake` and `check_generatable`, and every EC-side mismatch is shown to be
refused by EC itself before anything is written.
"""
import json
import sqlite3
from pathlib import Path

import pytest

from Gepetto.E3.assessment import assessment_db as db
from Gepetto.E3.assessment import method_v2_summary as projection
from Gepetto.E3.assessment.contracts import AssessmentSubject, ContractError
from Gepetto.E3.assessment.method_v2_summary import FieldClass, RefusalCause
from Gepetto.EC.registry.generator import check_generatable, generate_client_release
from Gepetto.EC.registry.intake import plan_intake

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


def test_f134_22_language_model_only_reaches_the_generated_command(tmp_path):
    plan = plan_intake(projection.project_ec_intake(subject(), PLACEMENT), created_via="assessment", now=NOW)
    assert json.loads(plan.candidate.cli_flags)["runtime"]["language_model_only"] is True
    release = generate_client_release([plan.candidate], tmp_path, client_id="internal_2", dry_run=True)
    assert not release.refusals
    assert not list(tmp_path.iterdir())
    start = next(item.content for item in release.files if item.path == "vllm_qwen38_start.sh")
    serve = start[start.index("vllm serve"):]
    assert "--language-model-only" in serve
    assert '--max-model-len "$MAX_CONTEXT"' in serve and "--tool-call-parser qwen3_coder" in serve
    # A Subject tested without the flag projects without it: the flag is the Subject's, not a default.
    without = projection.project_ec_intake(subject(launch={"language_model_only": None}), PLACEMENT)
    assert "language_model_only" not in without["cli_flags"]["runtime"]


def test_a_runtime_native_parser_and_an_absent_parser_have_exact_tokens():
    payload = projection.project_ec_intake(subject(
        tool_parser={"mode": "runtime_native", "implementation": "gpt-oss-harmony"}, reasoning_parser=None,
        launch={"tool_call_parser": None, "reasoning_parser": None}), PLACEMENT)
    assert (payload["tool_parser"], payload["reasoning_parser"]) == ("runtime_native_harmony", "none")


def test_a_recorded_run_is_projected_from_the_store(tmp_path):
    from Gepetto.E3.assessment import provenance_snapshot
    from Gepetto.E3.assessment.tests.test_assessment_db import run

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

@pytest.mark.parametrize("quantization", ["NVFP4", "modelopt MIXED_PRECISION", "ModelOpt_NVFP4"])
def test_unrepresentable_quantization_is_refused(quantization):
    assert refused(subject(quantization=quantization, launch={"quantization": None})) == {
        ("quantization", RefusalCause.UNREPRESENTABLE_QUANTIZATION)}


def test_a_custom_chat_template_is_refused():
    assert refused(subject(launch={"chat_template": "/templates/custom.jinja"})) == {
        ("effective_launch_parameters.chat_template", RefusalCause.CUSTOM_CHAT_TEMPLATE)}


PINNED_IMAGE = "nvcr.io/nvidia/vllm@sha256:557747337846eecf34486866f3d992383c6f8af869fdb0e365b5093fcaee02c2"
IN_IMAGE_TEMPLATE = "/opt/vllm/vllm-src/examples/tool_chat_template_llama4_pythonic.jinja"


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


@pytest.mark.parametrize("identity,tag", [
    ("nvcr.io/nvidia/vllm:26.09-py3", "26.09-py3"),                  # a tag reference, no digest
    (f"nvcr.io/nvidia/vllm:26.08-py3@{DIGEST}", "26.09-py3"),         # already tagged
    (f"nvcr.io/nvidia/vllm@{DIGEST}", "26.09 py3"),                   # not a docker tag
    (f"nvcr.io/nvidia/vllm@{DIGEST}", ".hidden"),
    (f"nvcr.io/nvidia/vllm@{DIGEST}", "x" * 129),
])
def test_an_image_tag_that_cannot_be_composed_is_refused(identity, tag):
    assert refused(subject(container_identity=identity), PLACEMENT | {"image_tag": tag}) == {
        ("placement.image_tag", RefusalCause.IMAGE_TAG_NOT_COMPOSABLE)}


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


@pytest.mark.parametrize("suffix", ["", "two words", "x" * 33, 3])
def test_an_unusable_display_suffix_is_refused(suffix):
    assert refused(subject(), PLACEMENT | {"display_name_suffix": suffix}) == {
        ("placement.display_name_suffix", RefusalCause.INVALID_PLACEMENT)}


@pytest.mark.parametrize("sampling,fields", [
    ({"temperature": 0.0, "max_tokens": 4096, "seed": 7}, {"sampling_parameters.seed"}),
    ({"temperature": 0.2, "max_tokens": 4096, "top_p": 0.9, "top_k": 20},
     {"sampling_parameters.top_p", "sampling_parameters.top_k"}),
    ({"temperature": 0.0}, {"sampling_parameters.max_tokens"}),
    ({"max_tokens": 4096}, {"sampling_parameters.temperature"}),
    ({"temperature": True, "max_tokens": 0}, {"sampling_parameters.temperature", "sampling_parameters.max_tokens"}),
])
def test_unsupported_sampling_is_refused(sampling, fields):
    assert refused(subject(sampling_parameters=sampling)) == {
        (field, RefusalCause.UNSUPPORTED_SAMPLING) for field in fields}


@pytest.mark.parametrize("placement", [None, {}, {"container_name": "x"}])
def test_missing_placement_is_refused(placement):
    assert refused(subject(), placement) == {("placement.client_id", RefusalCause.MISSING_PLACEMENT)}


def test_unknown_placement_keys_are_refused():
    assert refused(subject(), PLACEMENT | {"container_image": "other:tag"}) == {
        ("placement.container_image", RefusalCause.INVALID_PLACEMENT)}


@pytest.mark.parametrize("value", [
    '{"method":"mtp"}', "two words", False, None, {}, []])
def test_a_launch_value_without_a_lossless_flag_form_is_refused(value):
    launch = SUBJECT["effective_launch_parameters"] | {"speculative_config": value}
    assert refused(subject(effective_launch_parameters=launch)) == {
        ("effective_launch_parameters.speculative_config", RefusalCause.UNREPRESENTABLE_LAUNCH_PARAMETER)}


@pytest.mark.parametrize("key,value", [
    ("container_env", {"VLLM_PLE_CPU_OFFLOAD": "1"}),   # WO-4-A G2: was rendered `--container-env '{...}'`
    ("cudagraph_capture_sizes", [4, 8]),
    ("hf_overrides", {"rope_scaling": None}),
])
def test_an_object_under_an_unknown_launch_key_is_refused(key, value):
    """BL-157 AP-4-pre: no silent mis-projection of an object into a serve flag."""
    assert refused(subject(launch={key: value})) == {
        (f"effective_launch_parameters.{key}", RefusalCause.UNKNOWN_STRUCTURED_LAUNCH_PARAMETER)}


def test_a_known_structured_flag_is_projected_as_canonical_json():
    compilation = {"mode": 0, "cudagraph_mode": "FULL_DECODE_ONLY", "cudagraph_capture_sizes": [4]}
    payload = projection.project_ec_intake(subject(launch={"compilation_config": compilation}), PLACEMENT)
    assert json.loads(payload["cli_flags"]["runtime"]["compilation_config"]) == compilation
    assert projection.STRUCTURED_LAUNCH_PARAMETERS == {"compilation_config", "default_chat_template_kwargs",
                                                       "limit_mm_per_prompt", "speculative_config"}   # WO-7-B


# --- BL-158 AP-7 WO-7-B (DP59): the Qwen3.8 nvidia-32k Subject has a lossless EC form ----------

NVIDIA = {"model_artifact": "nvidia/Qwen3.8-27B-NVFP4", "model_revision": "482ca0f3832238542f8f5295dde86b5f22711d80"}
KWARGS = {"reasoning_effort": "medium", "preserve_thinking": False}


def test_default_chat_template_kwargs_reach_the_serve_line_after_the_parsers():
    payload = projection.project_ec_intake(subject(launch={"default_chat_template_kwargs": KWARGS}), PLACEMENT)
    flag = payload["cli_flags"]["runtime"]["default_chat_template_kwargs"]
    assert flag == '{"preserve_thinking":false,"reasoning_effort":"medium"}'
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    script = _script(payload)
    line = "--default-chat-template-kwargs '{\"preserve_thinking\":false,\"reasoning_effort\":\"medium\"}'"
    assert line in script and script.index("--reasoning-parser qwen3") < script.index(line)


def test_modelopt_mixed_is_a_canonical_token_without_a_flag():
    payload = projection.project_ec_intake(subject(quantization="modelopt_mixed"), PLACEMENT)
    assert payload["quantization"] == "modelopt_mixed" and "--quantization" not in _script(payload)


@pytest.mark.parametrize("changes,sampling", [
    (NVIDIA, {"top_p": 0.95, "top_k": 20, "extra_body": {"thinking_token_budget": -1}}),   # generation_config
    ({}, {"top_p": 1.0, "top_k": 0}),                                                        # vLLM's own defaults
    (NVIDIA, {"extra_body": {"thinking_token_budget": -1}}),
])
def test_sampling_at_the_servers_default_is_accepted_and_noted(changes, sampling):
    payload = projection.project_ec_intake(
        subject(**changes, sampling_parameters={"temperature": 1.0, "max_tokens": 32768} | sampling), PLACEMENT)
    assert payload["notes"] == projection.SAMPLING_NOTE == "sampling_note = defaults; per-role knobs -> BL-127 (F158-53)"
    assert (payload["default_temperature"], payload["default_max_tokens"]) == (1.0, 32768)
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals


@pytest.mark.parametrize("changes,sampling,field", [
    (NVIDIA, {"top_p": 0.9}, "top_p"),                                     # not the checkpoint's 0.95
    ({}, {"top_k": 20}, "top_k"),                                          # 20 is no default of this checkpoint
    (NVIDIA | {"launch": {"generation_config": "vllm"}}, {"top_p": 0.95}, "top_p"),   # checkpoint defaults off
    (NVIDIA, {"extra_body": {"thinking_token_budget": 8192}}, "extra_body"),
    (NVIDIA, {"extra_body": {"thinking_token_budget": -1, "chat_template_kwargs": {}}}, "extra_body"),
])
def test_sampling_off_the_servers_default_stays_refused(changes, sampling, field):
    value = subject(**changes, sampling_parameters={"temperature": 1.0, "max_tokens": 32768} | sampling)
    assert refused(value) == {(f"sampling_parameters.{field}", RefusalCause.UNSUPPORTED_SAMPLING)}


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


def test_a_placement_container_section_becomes_cli_flags_container():
    """Placement-owned `cli_flags.container` (MUST 2): EC validates it and keeps it beside the runtime flags."""
    payload = projection.project_ec_intake(subject(), PLACEMENT | {"container": MOUNT})
    assert payload["cli_flags"]["container"] == MOUNT and "runtime" in payload["cli_flags"]
    plan = plan_intake(payload, created_via="assessment", now=NOW)
    assert plan.ok, plan.refusals
    assert json.loads(plan.candidate.cli_flags)["container"] == MOUNT
    assert "container" not in projection.PROJECTED_COLUMNS


@pytest.mark.parametrize("container,cause", [
    ({}, RefusalCause.INVALID_PLACEMENT),
    ("/hf:/root", RefusalCause.INVALID_PLACEMENT),
    ({"env": {"HF_TOKEN": "x"}}, RefusalCause.EC_VALUE_REFUSED),
    ({"volumes": {}}, RefusalCause.EC_VALUE_REFUSED),
])
def test_an_unusable_container_section_is_refused(container, cause):
    assert cause in {found for _, found in refused(subject(), PLACEMENT | {"container": container})}


K3 = {"num_speculative_tokens": 3, "method": "mtp", "draft": {"tensor_parallel_size": 1}}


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


def test_a_launch_key_restating_a_subject_field_must_agree():
    assert refused(subject(launch={"tool_call_parser": "hermes"})) == {
        ("effective_launch_parameters.tool_call_parser", RefusalCause.CONFLICTING_LAUNCH_PARAMETER)}


def test_a_parser_beyond_one_token_is_refused():
    assert refused(subject(tool_parser={"name": "qwen3_coder", "plugin": "x.py"},
                           launch={"tool_call_parser": None})) == {
        ("tool_parser", RefusalCause.UNREPRESENTABLE_PARSER)}
    assert refused(subject(reasoning_parser={"name": "invented"}, launch={"reasoning_parser": None})) == {
        ("reasoning_parser", RefusalCause.UNREPRESENTABLE_PARSER)}


def test_every_refusal_is_reported_at_once():
    causes = {cause for _, cause in refused(subject(
        quantization="NVFP4", sampling_parameters={"temperature": 0.0, "max_tokens": 1, "seed": 1},
        launch={"chat_template": "x", "quantization": None}), None)}
    assert causes == {RefusalCause.UNREPRESENTABLE_QUANTIZATION, RefusalCause.UNSUPPORTED_SAMPLING,
                      RefusalCause.CUSTOM_CHAT_TEMPLATE, RefusalCause.MISSING_PLACEMENT}


def test_ec_typed_validation_refuses_out_of_range_values():
    assert refused(subject(launch={"gpu_memory_utilization": 85})) >= {
        ("kv_cache_budget_default", RefusalCause.EC_VALUE_REFUSED)}


# --- F134-24: EC refuses any remaining mismatch before write --------------------------

@pytest.mark.parametrize("change,code", [
    ({"container_name": None, "start_script": None}, "REQUIRED_FIELD_NULL"),
    ({"start_script": "wrong_start.sh"}, "SCRIPT_NAME_MISMATCH"),
    ({"stop_script": None}, "SCRIPT_NAME_NULL"),
])
def test_f134_24_ec_refuses_an_incomplete_placement_before_write(change, code):
    placement = {key: value for key, value in (PLACEMENT | change).items() if value is not None}
    plan = plan_intake(projection.project_ec_intake(subject(), placement), created_via="assessment", now=NOW)
    assert plan.candidate is None and code in {item.code for item in plan.refusals}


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


def test_f134_24_the_live_intake_command_writes_nothing_on_a_temp_registry(tmp_path):
    from Gepetto.EC.registry.cli import main as registry_cli
    from Gepetto.EC.registry.test_support import apply_registry_migrations

    registry = tmp_path / "registry.db"
    apply_registry_migrations(registry)
    before = registry.read_bytes()
    payload = projection.project_ec_intake(subject(), {k: v for k, v in PLACEMENT.items() if k != "port"})
    source = tmp_path / "intake.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    assert registry_cli(["--db", str(registry), "intake", str(source), "--created-via", "assessment"]) == 1
    assert registry.read_bytes() == before
    with sqlite3.connect(registry) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runtime_instances").fetchone()[0] == 0
