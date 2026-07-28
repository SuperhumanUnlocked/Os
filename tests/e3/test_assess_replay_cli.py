# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Assess-Replay Command"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.AssessReplayCliTests"
# FilePath: "tests/e3/test_assess_replay_cli.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The operator entry to the R4 replay consumer: four named records in, one D21 outcome
#   out. Proves the command reaches no evidence root, no store and no runtime, and that a
#   refused replay never renders a RESULT line.
# Version: "0.1.0"
# DocID: "2fe548dbf7379e568350d2c9942cff9159d37a9d3bfb5a65bab14188a51bcc5f"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Every input is named on the command line; nothing is discovered. The bundle is the
repository copy of a real VALID vLLM run, so the outcome below is what the historical
evidence actually supports — INDETERMINATE, because that run persisted no call detail.
"""

import inspect
import json
import pathlib

import pytest

from Gepetto.E3.llmac import cli
from Gepetto.E3.llmac.adapters import vllm_replay_binding as vb

from . import mechanism_catalog_test_support as mc

BUNDLES = pathlib.Path(__file__).parent / "fixtures" / "s1_bundles"
VLLM_PASS = "019f8b04"

FIELD_NAMES = (
    "run_event_id",
    "replay_scope",
    "historical_equivalence",
    "current_profile_assessment",
    "d21_outcome",
)


def bundle(run=VLLM_PASS):
    return json.loads((BUNDLES / run / "manifest.json").read_text(encoding="utf-8"))


def binding_for(run=VLLM_PASS, **overrides):
    claim = {
        "binding_kind": vb.BINDING_REPLAY,
        "run_event_id": bundle(run)["run_event_id"],
        "probe_version": "PROBE-2-v2",
        "rationale": "R5-4 operator entry over an existing VALID run",
    }
    claim.update(overrides)
    return claim


def write(tmp_path, name, value):
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(value, indent=1), encoding="utf-8")
    return path


def inputs(tmp_path, fixture_key="vllm_plugin", run=VLLM_PASS, **overrides):
    """The four records plus the corpus, each its own operator-named file."""
    entry = mc.build(fixture_key)
    written = {
        "profile": write(tmp_path, "profile", overrides.get("profile", entry["profile"])),
        "resolved_launch": write(
            tmp_path, "launch", overrides.get("resolved_launch", entry["resolved_launch"])
        ),
        "bundle": write(tmp_path, "bundle", overrides.get("bundle", bundle(run))),
        "binding": write(tmp_path, "binding", overrides.get("binding", binding_for(run))),
        "corpus": write(tmp_path, "corpus", overrides.get("corpus", entry["evidence_records"])),
    }
    return written


def argv(written, corpus=True):
    args = [
        "assess-replay",
        str(written["profile"]),
        str(written["resolved_launch"]),
        str(written["bundle"]),
        str(written["binding"]),
    ]
    if corpus:
        args += ["--evidence-corpus", str(written["corpus"])]
    return args


def run_cli(written, capsys, corpus=True):
    code = cli.main(argv(written, corpus=corpus))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def rendered(text):
    return dict(
        line.split(maxsplit=1) for line in text.splitlines() if line and not line.startswith("RESULT")
    )


class TestTheRealBundleIsAssessed:
    """019f8b04 is a real VALID vLLM run that persisted no tool name or arguments."""

    def test_the_outcome_is_indeterminate_on_insufficient_evidence(self, tmp_path, capsys):
        code, out, _ = run_cli(inputs(tmp_path), capsys)
        fields = rendered(out)
        assert code == cli.EXIT_OK
        assert fields["d21_outcome"] == "INDETERMINATE"
        assert fields["indeterminate_reason"] == "INSUFFICIENT_EVIDENCE"

    def test_the_result_line_closes_the_command(self, tmp_path, capsys):
        _, out, _ = run_cli(inputs(tmp_path), capsys)
        expected = f"RESULT INDETERMINATE {bundle()['run_event_id']}"
        assert out.splitlines()[-1] == expected

    def test_every_deterministic_field_is_rendered(self, tmp_path, capsys):
        _, out, _ = run_cli(inputs(tmp_path), capsys)
        fields = rendered(out)
        for name in FIELD_NAMES:
            assert name in fields, name
        assert fields["run_event_id"] == bundle()["run_event_id"]
        assert fields["replay_scope"] == vb.SCOPE_MECHANISM_REPLAY

    def test_an_absent_optional_field_is_omitted(self, tmp_path, capsys):
        _, out, _ = run_cli(inputs(tmp_path), capsys)
        # INDETERMINATE carries a reason and no failure class; the absent one is not printed.
        assert "failure_class" not in rendered(out)

    def test_nothing_is_written_beside_the_inputs(self, tmp_path, capsys):
        written = inputs(tmp_path)
        before = sorted(p.name for p in tmp_path.iterdir())
        run_cli(written, capsys)
        assert sorted(p.name for p in tmp_path.iterdir()) == before


class TestTheDeviceMismatchStaysVisible:
    """The run recorded `spark`, the launch binds `spark-509a` — a real identity mismatch."""

    def test_historical_equivalence_is_not_asserted(self, tmp_path, capsys):
        _, out, _ = run_cli(inputs(tmp_path), capsys)
        assert rendered(out)["historical_equivalence"] == vb.NOT_ASSERTED

    def test_the_current_profile_is_not_asserted_either(self, tmp_path, capsys):
        _, out, _ = run_cli(inputs(tmp_path), capsys)
        assert rendered(out)["current_profile_assessment"] == vb.NOT_ASSERTED

    def test_the_mechanism_still_reads_compatible(self, tmp_path, capsys):
        """Mechanism and identity are separate questions; one device does not defeat the other."""
        _, out, _ = run_cli(inputs(tmp_path), capsys)
        assert rendered(out)["replay_scope"] == vb.SCOPE_MECHANISM_REPLAY

    def test_the_device_axis_is_the_one_that_is_not_matched(self, tmp_path):
        entry = mc.build("vllm_plugin")
        attribution = vb.compare_axes(
            entry["profile"], entry["resolved_launch"], bundle(), binding_for(),
            entry["evidence_records"],
        )
        assert attribution["not_matched_axes"] == ("device",)
        assert attribution["mechanism_contradicted_axes"] == ()


class TestTheCommandTouchesNoEvidenceRoot:
    """Read-only means the command works with no evidence root configured at all."""

    @staticmethod
    def _explode(*_args, **_kwargs):
        raise AssertionError("assess-replay must not reach the evidence root")

    def test_resolve_root_is_never_called(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr(cli, "resolve_root", self._explode)
        code, out, _ = run_cli(inputs(tmp_path), capsys)
        assert code == cli.EXIT_OK
        assert rendered(out)["d21_outcome"] == "INDETERMINATE"

    def test_no_evidence_layout_is_created(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr(cli.store, "ensure_layout", self._explode)
        monkeypatch.setattr(cli.store, "resolve_root", self._explode)
        assert run_cli(inputs(tmp_path), capsys)[0] == cli.EXIT_OK

    def test_no_driver_or_lifecycle_is_built(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr(cli, "build_driver", self._explode)
        monkeypatch.setattr(cli, "LlmacDriver", self._explode)
        monkeypatch.setattr(cli, "ManualPrpLifecycle", self._explode)
        monkeypatch.setattr(cli, "LlmacClient", self._explode)
        assert run_cli(inputs(tmp_path), capsys)[0] == cli.EXIT_OK

    def test_the_dispatch_sits_ahead_of_the_root(self):
        source = inspect.getsource(cli.main)
        assert source.index('"assess-replay"') < source.index("resolve_root()")


class TestTheArgumentContractIsExact:
    @staticmethod
    def _spy(monkeypatch, seen):
        """Bound before patching: `cli.vllm_replay_binding` IS the module the spy replaces."""
        original = vb.assess_replay

        def recorder(profile, resolved_launch, bundle_manifest, binding, evidence_records):
            seen.update(
                profile=profile,
                launch=resolved_launch,
                bundle=bundle_manifest,
                binding=binding,
                records=evidence_records,
            )
            return original(profile, resolved_launch, bundle_manifest, binding, evidence_records)

        monkeypatch.setattr(cli.vllm_replay_binding, "assess_replay", recorder)

    def test_the_corpus_is_optional_and_defaults_to_an_empty_tuple(self, tmp_path, capsys, monkeypatch):
        seen = {}
        self._spy(monkeypatch, seen)
        # The seed profile cites evidence, so without the corpus the Profile cannot certify.
        code, out, err = run_cli(inputs(tmp_path), capsys, corpus=False)
        assert seen["records"] == ()
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "FAILED:" in err

    def test_the_four_positional_records_are_passed_in_order(self, tmp_path, capsys, monkeypatch):
        seen = {}
        self._spy(monkeypatch, seen)
        entry = mc.build("vllm_plugin")
        assert run_cli(inputs(tmp_path), capsys)[0] == cli.EXIT_OK
        assert seen["profile"] == entry["profile"]
        assert seen["launch"] == entry["resolved_launch"]
        assert seen["bundle"] == bundle()
        assert seen["binding"] == binding_for()
        assert seen["records"] == tuple(entry["evidence_records"])

    def test_a_swapped_order_is_refused(self, tmp_path, capsys):
        written = inputs(tmp_path)
        swapped = dict(written, profile=written["resolved_launch"], resolved_launch=written["profile"])
        code, out, err = run_cli(swapped, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "FAILED:" in err

    def test_no_caller_supplied_expectation_exists(self):
        for surface in (cli._assess_replay, vb.assess_replay):
            assert "expectation" not in inspect.signature(surface).parameters
        assert "expectation" not in inspect.getsource(cli._assess_replay)


class TestMalformedInputFails:
    @pytest.mark.parametrize("name", ["profile", "resolved_launch", "bundle", "binding"])
    def test_unreadable_json_fails(self, tmp_path, capsys, name):
        written = inputs(tmp_path)
        written[name].write_text("{not json", encoding="utf-8")
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out
        assert "not readable JSON" in err

    @pytest.mark.parametrize("name", ["profile", "resolved_launch", "bundle", "binding"])
    def test_a_json_array_where_an_object_is_required_fails(self, tmp_path, capsys, name):
        written = inputs(tmp_path)
        written[name].write_text("[]", encoding="utf-8")
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out
        assert "must be a JSON object" in err

    def test_a_json_object_where_the_corpus_must_be_an_array_fails(self, tmp_path, capsys):
        written = inputs(tmp_path)
        written["corpus"].write_text("{}", encoding="utf-8")
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "must be a JSON array" in err

    def test_a_missing_file_fails(self, tmp_path, capsys):
        written = inputs(tmp_path)
        written["bundle"].unlink()
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "no such bundle manifest file" in err

    def test_an_invalid_binding_fails(self, tmp_path, capsys):
        written = inputs(tmp_path, binding=binding_for(binding_kind="GUESS"))
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "ReplayBindingError" in err

    def test_an_invalid_profile_fails(self, tmp_path, capsys):
        entry = mc.build("vllm_plugin")
        broken = {k: v for k, v in entry["profile"].items() if k != "technical_config"}
        code, out, err = run_cli(inputs(tmp_path, profile=broken), capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "ProfileContractError" in err


class TestARefusedReplayIsNotAnAssessment:
    def test_an_incompatible_configuration_fails(self, tmp_path, capsys):
        """A different vLLM subject contradicts the bundle on five mechanism axes."""
        code, out, err = run_cli(inputs(tmp_path, fixture_key="vllm_standard"), capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out
        assert "is not a replay of run" in err

    def test_an_unproven_replay_fails(self, tmp_path, capsys):
        """The bundle records nothing about one mechanism axis: unproven, not compatible."""
        thin = bundle()
        thin["_expected"] = {k: v for k, v in thin["_expected"].items() if k != "model_revision"}
        code, out, err = run_cli(inputs(tmp_path, bundle=thin), capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out
        assert "mechanism replay is unproven" in err

    def test_a_run_that_is_not_valid_is_refused(self, tmp_path, capsys):
        rejected = {**bundle(), "run_validity": "INVALID"}
        code, out, err = run_cli(inputs(tmp_path, bundle=rejected), capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "only a VALID run may be replayed" in err

    def test_an_unknown_probe_version_is_a_typed_replay_refusal(self, tmp_path, capsys):
        """Both sides name it, so every mechanism axis matches and expectation selection runs.

        That is the only way to reach the canonical lookup; a mismatch would be refused
        earlier and would never exercise it.
        """
        unknown = "PROBE-9-v9"
        renamed = bundle()
        renamed["request_params"] = {**renamed["request_params"], "probe_version": unknown}
        written = inputs(
            tmp_path, bundle=renamed, binding=binding_for(probe_version=unknown)
        )
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out
        assert "ReplayBindingError" in err and unknown in err
        assert "KeyError" not in err and "StopIteration" not in err
        assert "Traceback" not in err and "Traceback" not in out

    def test_a_binding_naming_another_run_is_refused(self, tmp_path, capsys):
        written = inputs(tmp_path, binding=binding_for(run_event_id="019f8194-0000-0000-0000-000000000000"))
        code, out, err = run_cli(written, capsys)
        assert code == cli.EXIT_FAILED
        assert cli.RESULT_PREFIX not in out and "but the bundle is" in err


class TestTheInputsAreNeverMutated:
    @pytest.mark.parametrize("name", ["profile", "resolved_launch", "bundle", "binding", "corpus"])
    def test_every_input_file_is_byte_identical_afterwards(self, tmp_path, capsys, name):
        written = inputs(tmp_path)
        before = written[name].read_bytes()
        run_cli(written, capsys)
        assert written[name].read_bytes() == before

    def test_the_repository_bundle_is_read_not_moved(self, tmp_path, capsys):
        source = BUNDLES / VLLM_PASS / "manifest.json"
        before = source.read_bytes()
        run_cli(inputs(tmp_path), capsys)
        assert source.read_bytes() == before
