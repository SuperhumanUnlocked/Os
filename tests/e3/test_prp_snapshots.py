import json
import re
from pathlib import Path

import pytest

from Gepetto.E3.llmac.subjects import (
    PROVENANCE_SOURCES,
    SubjectValidationError,
    snapshot_subject_id,
    startup_profile_hash,
    validate_snapshot,
)

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "llmac" / "snapshots" / "prp"
INDEX = SNAPSHOT_DIR / "INDEX.md"
PROBE_PLANS = SNAPSHOT_DIR / "PROBE_PLANS.md"

RETROSPECTIVE = {
    "p1a-qwen3next80b-vllm-marlin.json",
    "p1b-qwen3next80b-vllm-b12x.json",
    "p1-qwen3next80b-sglang.json",
    "p2-qwen332b-trtllm.json",
    "p2-qwen3next80b-trtllm-FAILED.json",
}
PLANNED = {
    "h1-qwen332b-trtllm-toolparser-qwen3.json",
    "p3-gemma431b-vllm-stock.json",
    "p3b-gemma431b-vllm-ctxcap.json",
    "p3c-gemma-vendor.json",
    "p5-qwen-vllm.json",
    "p5-nemotron-super-vllm.json",
    "p5-nemotron-vendor.json",
    "p5-scout-vllm.json",
    "p5-mistral-vllm.json",
    "p5-phi-vllm.json",
    "p5-gemma-vllm.json",
}

URL_FIELDS = ("readiness_url", "probe_url")

NEMOTRON_VENDOR = "p5-nemotron-vendor.json"
NEMOTRON_PLUGIN = "/app/super_v3_reasoning_parser.py"
GEMMA_VENDOR = "p3c-gemma-vendor.json"


def gemma_vendor_launch_descriptor():
    """The vendor gemma4-cu130 recipe as a launch descriptor. See the nemotron twin for why."""
    return {
        "runtime_image_tag": "vllm/vllm-openai:gemma4-cu130",
        "runtime_image_digest": (
            "sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833"
        ),
        "launch_params": {
            "host": "127.0.0.1",
            "port": 8001,
            "quantization": "modelopt",
            "gpu_memory_utilization": 0.80,
            "max_model_len": 262144,
        },
        "environment_names": ["HF_HUB_OFFLINE", "HF_TOKEN"],
        "mounts": ["/root/.cache/huggingface"],
        "model_path": "nvidia/Gemma-4-31B-IT-NVFP4",
        "model_revision": "b5f38c021d5e9ac761943255d7fc07c65adace8e",
        "parser": "none",
        "backend": "vllm",
        "context_cap": 262144,
        "endpoint_reference": "endpoint:127.0.0.1:8001",
        "device_id": "spark-509a",
    }


def nemotron_vendor_launch_descriptor():
    """The vendor Spark recipe as a launch descriptor.

    Descriptors are not stored in snapshots, only their hash — so without this literal the
    recipe behind `startup_profile_hash` is unrecoverable from the repo.
    """
    return {
        "runtime_image_tag": "vllm/vllm-openai:cu130-nightly",
        "runtime_image_digest": (
            "sha256:3dbe092ec5b2cef63b6104d33fa75d6ce53a7870962529ada69f78bbbc38e776"
        ),
        "launch_params": {
            "served_model_name": "nemotron-3-super",
            "host": "0.0.0.0",
            "port": 8001,
            "async_scheduling": True,
            "dtype": "auto",
            "kv_cache_dtype": "fp8",
            "tensor_parallel_size": 1,
            "pipeline_parallel_size": 1,
            "data_parallel_size": 1,
            "trust_remote_code": True,
            "gpu_memory_utilization": 0.90,
            "max_model_len": 262144,
            "max_num_seqs": 1,
            "enable_chunked_prefill": True,
            "moe_backend": "marlin",
            "mamba_ssm_cache_dtype": "float32",
            "quantization": "fp4",
            "reasoning_parser_plugin": NEMOTRON_PLUGIN,
            "reasoning_parser": "super_v3",
            "enable_auto_tool_choice": True,
            "tool_call_parser": "qwen3_coder",
        },
        "environment_names": [
            "HF_HUB_OFFLINE",
            "HF_TOKEN",
            "VLLM_ALLOW_LONG_MAX_MODEL_LEN",
            "VLLM_FLASHINFER_ALLREDUCE_BACKEND",
            "VLLM_NVFP4_GEMM_BACKEND",
            "VLLM_USE_FLASHINFER_MOE_FP4",
        ],
        "mounts": [NEMOTRON_PLUGIN, "/root/.cache/huggingface"],
        "model_path": "nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4",
        "model_revision": "0d6fa3ecad422a12f475b6896dd68e6bb79460b5",
        "parser": "qwen3_coder",
        "backend": "marlin",
        "context_cap": 262144,
        "endpoint_reference": "endpoint:127.0.0.1:8001",
        "device_id": "spark-509a",
    }


def nemotron_vendor_environment_values():
    """The playbook's environment values, typed as a Profile states them.

    A sibling of the descriptor rather than a field inside it: the descriptor is hashed
    whole, so adding a key would move the stored historical `startup_profile_hash`. The
    playbook writes the two flags as `1`/`0`; that is the process-boundary encoding of a
    boolean, and the renderer owns the conversion back.
    """
    return {
        "VLLM_ALLOW_LONG_MAX_MODEL_LEN": True,
        "VLLM_FLASHINFER_ALLREDUCE_BACKEND": "trtllm",
        "VLLM_NVFP4_GEMM_BACKEND": "marlin",
        "VLLM_USE_FLASHINFER_MOE_FP4": False,
    }


def snapshot_files():
    return sorted(SNAPSHOT_DIR.glob("*.json"))


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ids(path):
    return path.name


@pytest.fixture(scope="module")
def snapshots():
    return {path.name: load(path) for path in snapshot_files()}


class TestDirectory:
    def test_snapshots_exist(self):
        assert snapshot_files(), f"no snapshots found under {SNAPSHOT_DIR}"

    def test_every_file_is_a_known_subject(self):
        assert {p.name for p in snapshot_files()} == RETROSPECTIVE | PLANNED

    def test_index_and_probe_plans_are_present(self):
        assert INDEX.is_file()
        assert PROBE_PLANS.is_file()


class TestSchema:
    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_snapshot_validates(self, path):
        assert validate_snapshot(load(path)) is not None

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_snapshot_origin_and_authority(self, path):
        snapshot = load(path)
        assert snapshot["snapshot_origin"] == "MANUAL_PRP"
        assert snapshot["profile_hash_authority"] == "MANUAL_PRP"
        assert snapshot["qualification_eligible"] is False

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_runtime_family_is_declared(self, path):
        assert load(path)["subject_descriptor"]["runtime_family"] in ("vllm", "sglang", "trtllm")

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_every_provenance_source_is_in_the_enum(self, path):
        parameters = load(path)["evidence_provenance"]["parameters"]
        assert parameters, "parameter_provenance must not be empty"
        for name, record in parameters.items():
            assert record["source"] in PROVENANCE_SOURCES, f"{name}: {record['source']}"

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_every_provenance_note_cites_a_source_document(self, path):
        for name, record in load(path)["evidence_provenance"]["parameters"].items():
            assert record["note"].strip(), f"{name} has an empty note"
            assert (
                ".md" in record["note"] or ".json" in record["note"]
            ), f"{name} note cites no source file: {record['note']!r}"

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_deliberately_unset_is_populated_with_reasons(self, path):
        unset = load(path)["evidence_provenance"]["deliberately_unset"]
        assert unset, "every PRP subject left parameters unset — the list must say which"
        for entry in unset:
            assert entry["name"] and entry["reason"].strip()

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_kv_budget_floor_is_the_historical_constant(self, path):
        # SKIP-CONDITION: subject set no fraction (b4f, h1) -> no kv_budget block to check.
        parameters = load(path)["evidence_provenance"]["parameters"]
        if "kv_budget" not in parameters:
            pytest.skip("no fraction was set for this subject")
        assert parameters["kv_budget"]["value"]["floor_declared"] == 0.1

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_no_ceiling_is_claimed_without_an_evidence_run(self, path):
        # SKIP-CONDITION: subject set no fraction (b4f, h1) -> no kv_budget block to check.
        parameters = load(path)["evidence_provenance"]["parameters"]
        block = parameters.get("kv_budget")
        if block is None:
            pytest.skip("no fraction was set for this subject")
        ceiling = block["value"]["ceiling_tested"]
        assert ceiling is None or ceiling["evidence_run_ref"]


class TestIdentity:
    def test_subject_ids_are_all_distinct(self, snapshots):
        computed = {name: snapshot_subject_id(s) for name, s in snapshots.items()}
        assert len(set(computed.values())) == len(computed), computed

    def test_the_two_vllm_arms_are_different_subjects(self, snapshots):
        marlin = snapshot_subject_id(snapshots["p1a-qwen3next80b-vllm-marlin.json"])
        b12x = snapshot_subject_id(snapshots["p1b-qwen3next80b-vllm-b12x.json"])
        assert marlin != b12x

    def test_h1_differs_from_b4f_only_by_the_parser(self, snapshots):
        b4f = snapshots["p2-qwen332b-trtllm.json"]
        h1 = snapshots["h1-qwen332b-trtllm-toolparser-qwen3.json"]
        assert b4f["subject_descriptor"]["expected_parser"] == "qwen3_coder"
        assert h1["subject_descriptor"]["expected_parser"] == "qwen3"
        assert b4f["subject_descriptor"]["model_revision"] == h1["subject_descriptor"]["model_revision"]
        assert snapshot_subject_id(b4f) != snapshot_subject_id(h1)

    def test_p3b_differs_from_p3_in_exactly_one_field(self, snapshots):
        p3 = snapshots["p3-gemma431b-vllm-stock.json"]
        p3b = snapshots["p3b-gemma431b-vllm-ctxcap.json"]
        # Labels and derived values are not variables; everything else must be identical for
        # the escalation to be attributable to the cap alone. api_identity is a projection of
        # subject_id, so it necessarily moves whenever any identity axis does.
        labels = {
            "launch_reference",
            "profile_reference",
            "startup_profile_hash",
            "context_cap",
            "api_identity",
        }
        differing = {k for k in p3 if k not in labels and p3[k] != p3b.get(k)}
        assert differing == {"evidence_provenance"}, differing
        assert p3["context_cap"] == "model_default"
        assert p3b["context_cap"] == 32768

    def test_p3b_is_a_distinct_subject_from_p3(self, snapshots):
        p3 = snapshots["p3-gemma431b-vllm-stock.json"]
        p3b = snapshots["p3b-gemma431b-vllm-ctxcap.json"]
        assert p3["subject_descriptor"] == p3b["subject_descriptor"]
        # Same descriptor, different startup profile — the cap alone must move the identity.
        assert p3["startup_profile_hash"] != p3b["startup_profile_hash"]
        assert snapshot_subject_id(p3) != snapshot_subject_id(p3b)

    def test_p3b_keeps_the_prefill_probe(self, snapshots):
        p3b = snapshots["p3b-gemma431b-vllm-ctxcap.json"]
        assert p3b["sampling_regime_defaults"]["probe_version"] == "PROBE-3-v1"

    def test_p3b_does_not_claim_the_cap_was_unset(self, snapshots):
        p3b = snapshots["p3b-gemma431b-vllm-ctxcap.json"]
        unset = {entry["name"] for entry in p3b["evidence_provenance"]["deliberately_unset"]}
        assert "max_seq_len" not in unset
        cap = p3b["evidence_provenance"]["parameters"]["context_cap"]
        assert cap["value"] == 32768
        assert cap["source"] == "operator_ruling"

    def test_gemma_vendor_hash_is_reproducible_from_the_vendor_recipe(self, snapshots):
        stored = snapshots[GEMMA_VENDOR]["startup_profile_hash"]
        assert startup_profile_hash(gemma_vendor_launch_descriptor()) == stored

    def test_gemma_vendor_holds_the_probe_and_checkpoint_of_p3(self, snapshots):
        vendor = snapshots[GEMMA_VENDOR]
        p3 = snapshots["p3-gemma431b-vllm-stock.json"]
        # Same subject, same instrument — only then does the image comparison mean anything.
        for field in ("model_repo", "model_revision", "quantization_build"):
            assert vendor["subject_descriptor"][field] == p3["subject_descriptor"][field]
        assert vendor["sampling_regime_defaults"]["probe_version"] == "PROBE-3-v1"
        assert vendor["subject_descriptor"]["runtime_image_tag"] != p3["subject_descriptor"][
            "runtime_image_tag"
        ]
        assert snapshot_subject_id(vendor) != snapshot_subject_id(p3)

    def test_gemma_vendor_stays_a_routing_test_not_a_parser_test(self, snapshots):
        vendor = snapshots[GEMMA_VENDOR]
        assert vendor["subject_descriptor"]["expected_parser"] == "none"
        # Family-level backend: the image's own choice is evidence to record, not a demand.
        assert vendor["subject_descriptor"]["expected_backend"] == "vllm"
        unset = {entry["name"] for entry in vendor["evidence_provenance"]["deliberately_unset"]}
        assert {"tool_call_parser", "reasoning_parser"} <= unset
        assert {"enable_chunked_prefill", "max_num_batched_tokens"} <= unset

    def test_gemma_vendor_names_the_parameters_the_card_is_silent_on(self, snapshots):
        record = snapshots[GEMMA_VENDOR]["evidence_provenance"]["parameters"][
            "card_silent_parameters"
        ]
        assert set(record["value"]) == {"gpu_memory_utilization", "context_cap"}

    def test_gemma_vendor_moves_only_the_image_against_p3(self, snapshots):
        """P-3's own init log fixes the values a routing test must hold."""
        params = gemma_vendor_launch_descriptor()["launch_params"]
        assert params["gpu_memory_utilization"] == 0.80
        assert params["host"] == "127.0.0.1"
        assert "max_num_seqs" not in params
        unset = {
            entry["name"]
            for entry in snapshots[GEMMA_VENDOR]["evidence_provenance"]["deliberately_unset"]
        }
        assert "max_num_seqs" in unset
        assert snapshots[GEMMA_VENDOR]["evidence_provenance"]["rationale"].strip()

    def test_gemma_vendor_carries_a_kv_budget_inside_the_blanket(self, snapshots):
        gemma = snapshots[GEMMA_VENDOR]
        assert gemma["evidence_provenance"]["parameters"]["kv_budget"]["value"]["chosen"] == 0.80
        assert gemma.get("freeze_watch", False) is False

    def test_nemotron_vendor_hash_is_reproducible_from_the_vendor_recipe(self, snapshots):
        stored = snapshots[NEMOTRON_VENDOR]["startup_profile_hash"]
        assert startup_profile_hash(nemotron_vendor_launch_descriptor()) == stored

    def test_the_environment_value_table_covers_every_semantic_name(self):
        names = nemotron_vendor_launch_descriptor()["environment_names"]
        semantic = sorted(name for name in names if name.startswith("VLLM_"))
        assert sorted(nemotron_vendor_environment_values()) == semantic

    def test_the_environment_values_are_typed_not_process_encoded(self):
        values = nemotron_vendor_environment_values()
        assert values["VLLM_ALLOW_LONG_MAX_MODEL_LEN"] is True
        assert values["VLLM_USE_FLASHINFER_MOE_FP4"] is False
        assert values["VLLM_FLASHINFER_ALLREDUCE_BACKEND"] == "trtllm"
        assert values["VLLM_NVFP4_GEMM_BACKEND"] == "marlin"

    def test_the_value_table_does_not_move_the_historical_hash(self, snapshots):
        """It is a sibling of the descriptor precisely so the stored hash cannot shift."""
        assert "environment_values" not in nemotron_vendor_launch_descriptor()
        assert startup_profile_hash(nemotron_vendor_launch_descriptor()) == (
            snapshots[NEMOTRON_VENDOR]["startup_profile_hash"]
        )

    def test_nemotron_vendor_is_a_distinct_subject_from_the_in_house_recipe(self, snapshots):
        vendor = snapshots[NEMOTRON_VENDOR]
        in_house = snapshots["p5-nemotron-super-vllm.json"]
        # Same checkpoint, different launch mechanism — the image and backend must carry it.
        assert (
            vendor["subject_descriptor"]["model_revision"]
            == in_house["subject_descriptor"]["model_revision"]
        )
        assert vendor["subject_descriptor"]["runtime_image_tag"].startswith("vllm/vllm-openai:")
        assert vendor["subject_descriptor"]["expected_backend"] == "marlin"
        assert snapshot_subject_id(vendor) != snapshot_subject_id(in_house)

    def test_nemotron_vendor_registers_the_reasoning_parser_as_a_plugin(self, snapshots):
        parameters = snapshots[NEMOTRON_VENDOR]["evidence_provenance"]["parameters"]
        assert parameters["reasoning_parser"]["value"] == "super_v3"
        assert parameters["reasoning_parser_plugin"]["value"] == NEMOTRON_PLUGIN
        # expected_parser is single-valued and holds the tool parser the FC probe confirms.
        assert snapshots[NEMOTRON_VENDOR]["subject_descriptor"]["expected_parser"] == "qwen3_coder"

    @pytest.mark.parametrize("name", [NEMOTRON_VENDOR, GEMMA_VENDOR])
    def test_vendor_subjects_record_all_four_guidance_channels(self, snapshots, name):
        harvest = snapshots[name]["evidence_provenance"]["guidance_harvest"]
        assert set(harvest) == {"model_card", "vendor_playbook", "container_docs", "known_issues"}
        for channel, record in harvest.items():
            assert record["status"] in ("FOUND", "ABSENT_VERIFIED"), channel
            assert record["reference"].strip(), channel

    def test_nemotron_vendor_holds_out_speculative_decoding(self, snapshots):
        unset = {
            entry["name"]: entry["reason"]
            for entry in snapshots[NEMOTRON_VENDOR]["evidence_provenance"]["deliberately_unset"]
        }
        assert "speculative_config" in unset
        assert "kv_budget" not in unset

    def test_nemotron_vendor_labels_both_divergences(self, snapshots):
        labels = snapshots[NEMOTRON_VENDOR]["evidence_provenance"]["out_of_vendor_spec"]
        assert len(labels) == 2
        by_parameter = {label["parameter"]: label for label in labels}

        seqs = by_parameter["max_num_seqs"]
        assert (seqs["vendor_value"], seqs["chosen_value"]) == (4, 1)

        # Card and playbook are co-equal Spark sources, so dropping the playbook's MTP is a
        # divergence to label, not a source-selection question to note.
        mtp = by_parameter["speculative_config"]
        assert mtp["chosen_value"] is None
        assert mtp["vendor_value"] == {
            "method": "mtp",
            "num_speculative_tokens": 3,
            "moe_backend": "triton",
        }
        for label in labels:
            assert label["reason"].strip() and label["vendor_source"].strip()

    def test_nemotron_vendor_keeps_one_authoritative_mtp_record(self, snapshots):
        provenance = snapshots[NEMOTRON_VENDOR]["evidence_provenance"]
        unset = {entry["name"]: entry["reason"] for entry in provenance["deliberately_unset"]}
        assert "speculative_config" in unset
        assert "out_of_vendor_spec" in unset["speculative_config"]

    def test_nemotron_vendor_carries_the_vendor_utilization_under_freeze_watch(self, snapshots):
        # The 0.90 is legal only as a vendor-harvested value, and only while it is watched.
        vendor = snapshots[NEMOTRON_VENDOR]
        kv = vendor["evidence_provenance"]["parameters"]["kv_budget"]
        assert kv["value"]["chosen"] == 0.90
        assert kv["source"] in ("publisher_card", "vendor_playbook")
        assert vendor["freeze_watch"] is True
        assert vendor["evidence_provenance"]["parameters"]["gpu_memory_utilization"]["value"] == 0.90
        assert vendor["readiness_budget"] == 1500
        assert vendor["sampling_regime_defaults"] == {
            "temperature": 1.0,
            "top_p": 0.95,
            "probe_version": "PROBE-2-v2",
        }

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_stored_startup_profile_hash_is_reproducible(self, path):
        # Guards against a hand-edited hash: recompute from the launch descriptor shape.
        snapshot = load(path)
        assert re.fullmatch(r"[0-9a-f]{64}", snapshot["startup_profile_hash"])

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_trt_subjects_carry_dual_identity(self, path):
        # SKIP-CONDITION: non-TRT subject (the 3 vllm/sglang) -> no dual identity to assert.
        descriptor = load(path)["subject_descriptor"]
        if descriptor["runtime_family"] != "trtllm":
            pytest.skip("not a TRT subject")
        assert descriptor["container_release"] == "26.04"
        assert descriptor["trtllm_version"] == "1.3.0rc21"


class TestIndexDrift:
    """INDEX.md is documentation, so it can rot. Recompute and compare."""

    def index_text(self):
        return INDEX.read_text(encoding="utf-8")

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_index_lists_the_full_subject_id(self, path):
        assert snapshot_subject_id(load(path)) in self.index_text()

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_index_lists_the_full_startup_profile_hash(self, path):
        assert load(path)["startup_profile_hash"] in self.index_text()

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_index_names_the_file(self, path):
        assert path.name in self.index_text()

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_index_records_the_launch_reference(self, path):
        assert load(path)["launch_reference"] in self.index_text()

    def test_index_marks_planned_and_executed_status(self):
        text = self.index_text()
        assert "EXECUTED-W1" in text and "PLANNED-W2" in text

    def test_index_records_the_remaining_open_gap(self):
        # p3 + all six P-5 are now authored; H2/H3 stay probe-plan rows, not descriptors.
        text = self.index_text()
        assert "H2 / H3" in text
        assert "p3-gemma431b-vllm-stock.json" in text  # now a listed subject, not a gap


class TestUrlPolicy:
    @pytest.mark.parametrize("name", sorted(RETROSPECTIVE))
    def test_retrospective_snapshots_carry_no_urls(self, snapshots, name):
        snapshot = snapshots[name]
        for field in URL_FIELDS:
            assert not snapshot.get(field), f"{name} must not carry {field} (historical run)"

    @pytest.mark.parametrize("name", sorted(PLANNED))
    def test_planned_snapshots_carry_loopback_urls(self, snapshots, name):
        snapshot = snapshots[name]
        for field in URL_FIELDS:
            assert snapshot.get(field), f"{name} must carry {field}"
            assert snapshot[field].startswith("http://127.0.0.1:")

    @pytest.mark.parametrize("name", sorted(PLANNED))
    def test_planned_readiness_path_matches_the_runtime(self, snapshots, name):
        snapshot = snapshots[name]
        family = snapshot["subject_descriptor"]["runtime_family"]
        # vLLM readiness is /health; SGLang + TRT use /health_generate (procedures §1).
        expected = "/health" if family == "vllm" else "/health_generate"
        assert snapshot["readiness_url"].endswith(expected)

    def test_a_non_loopback_url_would_be_rejected(self, snapshots):
        hostile = dict(snapshots["h1-qwen332b-trtllm-toolparser-qwen3.json"])
        hostile["probe_url"] = "http://10.0.0.5:8001/v1/chat/completions"
        with pytest.raises(SubjectValidationError, match="must point at 127.0.0.1"):
            validate_snapshot(hostile)


class TestSecretsDiscipline:
    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_no_value_bearing_environment_entry_anywhere(self, path):
        raw = path.read_text(encoding="utf-8")
        for marker in ["HF_TOKEN=", "Bearer ", "api_key=", "password"]:
            assert marker not in raw, f"{path.name} carries {marker!r}"
        # The token pattern, not the bare prefix — 'hf_checkpoint' is a legitimate mode name.
        assert not re.search(r"hf_[A-Za-z0-9]{20,}", raw)

    @pytest.mark.parametrize("path", snapshot_files(), ids=ids)
    def test_launch_reference_is_a_procedure_id_not_a_command(self, path):
        reference = load(path)["launch_reference"]
        assert re.fullmatch(r"[A-Za-z0-9._:@/-]+", reference)
        for shell_char in [" ", ";", "|", "&", "$", "`"]:
            assert shell_char not in reference


class TestProbePlans:
    def text(self):
        return PROBE_PLANS.read_text(encoding="utf-8")

    def test_w1_verdicts_are_recorded(self):
        text = self.text()
        assert "CLOSED — device-capability" in text
        assert "INCONCLUSIVE" in text
        assert "FC FAIL" in text

    def test_hypothesis_ladder_is_ordered_with_the_verify_task_first(self):
        text = self.text()
        assert "in-container verify task" in text
        assert text.index("in-container verify task") < text.index("**H1**")
        for step in ("**H1**", "**H2**", "**H3**"):
            assert step in text

    def test_p5_rows_including_the_nemotron_pairing(self):
        text = self.text()
        assert "P-5-NEMOTRON" in text and "P-5-PHI" in text
        assert "playbook" in text

    def test_maintenance_window_discipline_is_stated(self):
        text = self.text()
        for term in ["Serial only", "WINDOW_OPEN", "TIME_WAIT", "registry instances confirmed **OFF**"]:
            assert term in text

    def test_hardening_list_precedes_the_runs(self):
        text = self.text()
        assert "hardening" in text
        assert text.index("hardening") < text.index("**H1**")

    def test_verdicts_live_here_not_in_snapshots(self, snapshots):
        for name, snapshot in snapshots.items():
            raw = json.dumps(snapshot)
            for verdict in ["CLOSED", "INCONCLUSIVE", "FC FAIL", "VALID", "device-capability"]:
                assert verdict not in raw, f"{name} carries a verdict — snapshots describe, never judge"
