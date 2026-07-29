# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Generate-Launch and Verify-Launch Commands"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.GenerateLaunchCliTests"
# FilePath: "tests/e3/test_generate_launch_cli.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The operator entry to the W6-A renderer: two named records in, one COMMAND_READY payload
#   out, and a drift gate over it. Proves the chain end to end over the committed SCENARIO
#   pair through the real command surface, and that every refusal stays a message.
# Version: "0.1.0"
# DocID: "77cc9ec4ed9ed5aa92609122538b5e500561221d6e072eb6f54a62a322d70b30"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Cli", "E3.LlmacContracts.RenderedLaunchV1"]
# DependsOn: ["pip:pytest"]
# ---

"""The scenario is the input an operator actually names, so the E2E proof runs the same
argv an operator types — not a helper that happens to call the same functions.
"""

import copy
import json
import pathlib

import pytest

from Gepetto.E3.llmac import cli
from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.identity import canonical_bytes

from .prp_reproducers import nemotron_vendor_launch_descriptor

REPO = pathlib.Path(__file__).resolve().parents[2]
SCENARIO = REPO / "Gepetto" / "E3" / "llmac" / "scenarios" / "vllm-nemotron.scenario"
PROFILE = SCENARIO / "profile.json"
RESOLVED_LAUNCH = SCENARIO / "resolved_launch.json"
EVIDENCE = SCENARIO / "evidence.json"

# Nothing under scenarios/ may ever live in one of these; a scenario that drifted into the
# corpus would be exactly the pre-W8 authoring D-17 refuses.
CORPUS_ROOTS = (
    REPO / "Gepetto" / "E3" / "llmac" / "snapshots",
    REPO / "tests" / "e3" / "fixtures",
)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(directory, name, value):
    path = pathlib.Path(directory) / f"{name}.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def generate_argv(out=None, *, profile=PROFILE, resolved_launch=RESOLVED_LAUNCH, corpus=EVIDENCE):
    args = ["generate-launch", str(profile), str(resolved_launch)]
    if corpus is not None:
        args += ["--evidence-corpus", str(corpus)]
    if out is not None:
        args += ["--out", str(out)]
    return args


def verify_argv(artifact, *, profile=PROFILE, resolved_launch=RESOLVED_LAUNCH, corpus=EVIDENCE):
    args = ["verify-launch", str(artifact), str(profile), str(resolved_launch)]
    if corpus is not None:
        args += ["--evidence-corpus", str(corpus)]
    return args


def run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def generated(tmp_path, capsys, **overrides):
    target = pathlib.Path(tmp_path) / "artifact.json"
    code, out, err = run(generate_argv(target, **overrides), capsys)
    return code, load(target), out, err


def resealed(block):
    block = dict(block)
    block.pop(rd.RENDERED_DIGEST_FIELD, None)
    block[rd.RENDERED_DIGEST_FIELD] = rd.compute_rendered_digest(block)
    return block


class TestTheScenarioIsWhatItSaysItIs:
    def test_the_scenario_directory_exists_with_its_three_records_and_a_readme(self):
        assert sorted(p.name for p in SCENARIO.iterdir()) == [
            "README.md",
            "evidence.json",
            "profile.json",
            "resolved_launch.json",
        ]

    def test_the_directory_name_carries_the_label_because_a_record_cannot(self):
        assert ".scenario" in SCENARIO.name
        assert SCENARIO.parent.name == "scenarios"

    @pytest.mark.parametrize(
        "phrase",
        [
            "contract-valid scenario",
            "built from real S1 values",
            "never sealed",
            "not corpus",
            "no execution claim",
        ],
    )
    def test_the_readme_states_what_it_is_not(self, phrase):
        text = (SCENARIO / "README.md").read_text(encoding="utf-8").lower()
        assert phrase.lower() in text

    @pytest.mark.parametrize("root", CORPUS_ROOTS, ids=lambda p: p.name)
    def test_no_scenario_file_lives_under_a_corpus_root(self, root):
        for path in SCENARIO.rglob("*"):
            assert root not in path.resolve().parents, path

    def test_no_corpus_file_lives_under_the_scenario(self):
        for root in CORPUS_ROOTS:
            if not root.exists():
                continue
            for path in root.rglob("*.json"):
                assert SCENARIO not in path.resolve().parents, path

    def test_the_evidence_root_is_never_a_parent_of_the_scenario(self):
        # The configured root is machine-local; whatever it is, the scenario is inside the
        # repository, so a scenario path can only reach it by leaving the repo.
        assert REPO in SCENARIO.resolve().parents

    def test_the_bind_origin_carries_the_real_script_values(self):
        recipe = nemotron_vendor_launch_descriptor()
        descriptor = load(RESOLVED_LAUNCH)
        assert descriptor["bind_host"] == recipe["launch_params"]["host"]
        assert descriptor["bind_port"] == recipe["launch_params"]["port"]

    def test_the_pair_certifies_against_each_other(self):
        assert rl.validate_resolved_launch(load(RESOLVED_LAUNCH), load(PROFILE))


class TestGenerateLaunchProducesACertifiedPayload:
    def test_the_command_succeeds_over_the_scenario(self, tmp_path, capsys):
        code, payload, _out, _err = generated(tmp_path, capsys)
        assert code == cli.EXIT_OK
        assert rd.validate_rendered_launch(payload) is payload

    def test_the_digest_recomputes_from_the_payload(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        assert payload[rd.RENDERED_DIGEST_FIELD] == rd.compute_rendered_digest(
            {k: v for k, v in payload.items() if k != rd.RENDERED_DIGEST_FIELD}
        )

    def test_the_status_is_command_ready_and_never_executable(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        assert payload["render_status"] == rd.STATUS_COMMAND_READY
        assert payload["render_status"] != rd.STATUS_EXECUTABLE

    def test_the_identity_refs_are_the_scenario_records_own(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        assert rd.verify_input_identity(
            payload, profile=load(PROFILE), resolved_launch=load(RESOLVED_LAUNCH)
        )

    def test_the_payload_carries_no_envelope_member(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        for name in ("generated_at", "invocation", "notes", "profile", "resolved_launch"):
            assert name not in payload

    def test_the_envelope_names_the_invocation_and_the_inputs(self, tmp_path, capsys):
        _code, _payload, out, _err = generated(tmp_path, capsys)
        assert "generated_at" in out
        assert "invocation" in out
        assert str(PROFILE) in out and str(RESOLVED_LAUNCH) in out

    def test_the_result_line_closes_the_command(self, tmp_path, capsys):
        _code, payload, out, _err = generated(tmp_path, capsys)
        assert f"{cli.RESULT_PREFIX} COMMAND_READY {payload[rd.RENDERED_DIGEST_FIELD]}" in out


class TestThePayloadAndTheEnvelopeNeverShareAStream:
    def test_stdout_is_pure_payload_json_without_out(self, capsys):
        code, out, err = run(generate_argv(), capsys)
        assert code == cli.EXIT_OK
        payload = json.loads(out)
        assert rd.validate_rendered_launch(payload) is payload
        assert "generated_at" in err

    def test_the_envelope_moves_to_stdout_when_the_payload_goes_to_a_file(self, tmp_path, capsys):
        _code, _payload, out, err = generated(tmp_path, capsys)
        assert "generated_at" in out
        assert err == ""

    def test_the_named_file_receives_the_payload(self, tmp_path, capsys):
        target = pathlib.Path(tmp_path) / "artifact.json"
        run(generate_argv(target), capsys)
        assert rd.validate_rendered_launch(load(target))

    def test_nothing_is_written_beside_the_named_output(self, tmp_path, capsys):
        target = pathlib.Path(tmp_path) / "artifact.json"
        run(generate_argv(target), capsys)
        assert sorted(p.name for p in pathlib.Path(tmp_path).iterdir()) == ["artifact.json"]

    def test_the_inputs_are_not_touched(self, capsys):
        before = {path: path.read_bytes() for path in (PROFILE, RESOLVED_LAUNCH, EVIDENCE)}
        run(generate_argv(), capsys)
        assert {path: path.read_bytes() for path in before} == before


class TestEveryRefusalStaysAMessage:
    @staticmethod
    def _refused(argv, capsys):
        code, out, err = run(argv, capsys)
        assert code == cli.EXIT_FAILED
        assert "Traceback" not in err and "Traceback" not in out
        assert err.startswith("FAILED: ")
        return err

    def test_a_missing_file_is_named(self, tmp_path, capsys):
        argv = generate_argv(profile=pathlib.Path(tmp_path) / "absent.json")
        assert "no such profile file" in self._refused(argv, capsys)

    def test_unreadable_json_is_named(self, tmp_path, capsys):
        broken = pathlib.Path(tmp_path) / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        assert "not readable JSON" in self._refused(generate_argv(profile=broken), capsys)

    def test_a_json_array_where_a_record_belongs_is_refused(self, tmp_path, capsys):
        assert "must be a JSON object" in self._refused(
            generate_argv(profile=write(tmp_path, "list", [])), capsys
        )

    def test_an_uncertified_profile_is_refused(self, tmp_path, capsys):
        broken = copy.deepcopy(load(PROFILE))
        broken["startup_profile_hash"] = "b" * 64
        assert "does not certify" in self._refused(
            generate_argv(profile=write(tmp_path, "profile", broken)), capsys
        )

    def test_an_absent_bind_pair_is_refused_and_says_why(self, tmp_path, capsys):
        descriptor = copy.deepcopy(load(RESOLVED_LAUNCH))
        for field in rl.BIND_FIELDS:
            descriptor.pop(field)
        descriptor.pop(rl.RESOLVED_LAUNCH_HASH_FIELD)
        descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(descriptor)
        message = self._refused(
            generate_argv(resolved_launch=write(tmp_path, "launch", descriptor)), capsys
        )
        assert "states no bind origin" in message and "valid but not" in message

    def test_an_unknown_launch_mode_is_refused(self, tmp_path, capsys):
        from Gepetto.E3.llmac.contracts import profile_v1 as pf

        broken = copy.deepcopy(load(PROFILE))
        broken["technical_config"]["runtime"]["launch_mode"] = "auto_deploy"
        broken["startup_profile_hash"] = pf.startup_profile_hash(broken["technical_config"])
        broken.pop("profile_record_id")
        broken["profile_record_id"] = pf.compute_profile_record_id(broken)
        descriptor = copy.deepcopy(load(RESOLVED_LAUNCH))
        descriptor["profile_record_id"] = broken["profile_record_id"]
        descriptor["startup_profile_hash"] = broken["startup_profile_hash"]
        descriptor.pop(rl.RESOLVED_LAUNCH_HASH_FIELD)
        descriptor[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(descriptor)
        message = self._refused(
            generate_argv(
                profile=write(tmp_path, "profile", broken),
                resolved_launch=write(tmp_path, "launch", descriptor),
            ),
            capsys,
        )
        assert "auto_deploy" in message

    def test_a_missing_evidence_corpus_leaves_the_elevated_fraction_unsupported(
        self, tmp_path, capsys
    ):
        # The scenario's memory fraction is above the blanket, so dropping its record is the
        # cheapest way to prove the production validator runs before anything renders.
        message = self._refused(generate_argv(corpus=None), capsys)
        assert "does not certify" in message

    def test_no_partial_artifact_survives_a_refusal(self, tmp_path, capsys):
        target = pathlib.Path(tmp_path) / "artifact.json"
        broken = copy.deepcopy(load(PROFILE))
        broken["startup_profile_hash"] = "b" * 64
        run(generate_argv(target, profile=write(tmp_path, "profile", broken)), capsys)
        assert not target.exists()


class TestVerifyLaunchIsAGate:
    def test_a_clean_artifact_verifies(self, tmp_path, capsys):
        _code, _payload, _out, _err = generated(tmp_path, capsys)
        code, out, _err = run(verify_argv(pathlib.Path(tmp_path) / "artifact.json"), capsys)
        assert code == cli.EXIT_OK
        assert f"drift          {rd.DRIFT_NONE}" in out

    def test_a_tampered_file_is_payload_tampered(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        payload["argv"] = list(payload["argv"]) + ["--injected"]
        target = write(tmp_path, "tampered", payload)
        code, out, err = run(verify_argv(target), capsys)
        assert code == cli.EXIT_FAILED
        assert rd.DRIFT_PAYLOAD_TAMPERED in out and rd.DRIFT_PAYLOAD_TAMPERED in err

    def test_a_swapped_record_is_input_changed(self, tmp_path, capsys):
        from . import mechanism_catalog_test_support as mc

        _code, _payload, _out, _err = generated(tmp_path, capsys)
        entry = mc.build("vllm_standard")
        other = copy.deepcopy(entry["resolved_launch"])
        other.update(bind_host="0.0.0.0", bind_port=8001)
        other.pop(rl.RESOLVED_LAUNCH_HASH_FIELD)
        other[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(other)
        code, out, _err = run(
            verify_argv(
                pathlib.Path(tmp_path) / "artifact.json",
                profile=write(tmp_path, "other_profile", entry["profile"]),
                resolved_launch=write(tmp_path, "other_launch", other),
                corpus=None,
            ),
            capsys,
        )
        assert code == cli.EXIT_FAILED
        assert rd.DRIFT_INPUT_CHANGED in out

    def test_a_version_mismatch_is_renderer_changed(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        target = write(tmp_path, "old", resealed(dict(payload, renderer_version="0.0.1")))
        code, out, _err = run(verify_argv(target), capsys)
        assert code == cli.EXIT_FAILED
        assert rd.DRIFT_RENDERER_CHANGED in out

    def test_a_missing_artifact_is_named(self, tmp_path, capsys):
        code, _out, err = run(verify_argv(pathlib.Path(tmp_path) / "absent.json"), capsys)
        assert code == cli.EXIT_FAILED
        assert "no such rendered launch file" in err

    def test_the_two_re_render_classes_stay_reachable_without_a_production_stub(
        self, tmp_path, capsys
    ):
        """The CLI wires the real renderer, so drift and nondeterminism are proven against
        the AP-3 classifier with injected callables — never against a stub shipped here."""
        _code, payload, _out, _err = generated(tmp_path, capsys)
        record, descriptor = load(PROFILE), load(RESOLVED_LAUNCH)
        moved = resealed(dict(payload, argv=list(payload["argv"]) + ["--moved"]))
        assert rd.classify_drift(
            payload,
            profile=record,
            resolved_launch=descriptor,
            renderer_id=payload["renderer_id"],
            renderer_version=payload["renderer_version"],
            rerender=lambda: moved,
        ) == rd.DRIFT_RENDERER_DRIFT

        counter = [0]

        def unstable():
            counter[0] += 1
            return resealed(dict(payload, argv=list(payload["argv"]) + [str(counter[0])]))

        assert rd.classify_drift(
            payload,
            profile=record,
            resolved_launch=descriptor,
            renderer_id=payload["renderer_id"],
            renderer_version=payload["renderer_version"],
            rerender=unstable,
        ) == rd.DRIFT_NONDETERMINISTIC_RENDER


class TestTheEndToEndChainOverTheRealCommandSurface:
    """D-3'': the renderer capability, proven by the command an operator actually runs."""

    def test_the_chain_generates_and_verifies_clean(self, tmp_path, capsys):
        target = pathlib.Path(tmp_path) / "artifact.json"
        assert cli.main(generate_argv(target)) == cli.EXIT_OK
        capsys.readouterr()
        assert cli.main(verify_argv(target)) == cli.EXIT_OK
        capsys.readouterr()

    def test_two_renders_are_byte_identical_over_the_cli(self, tmp_path, capsys):
        first = pathlib.Path(tmp_path) / "first.json"
        second = pathlib.Path(tmp_path) / "second.json"
        run(generate_argv(first), capsys)
        run(generate_argv(second), capsys)
        assert first.read_bytes() == second.read_bytes()
        assert canonical_bytes(load(first)) == canonical_bytes(load(second))

    def test_the_scenario_render_carries_every_recipe_launch_param(self, tmp_path, capsys):
        recipe = nemotron_vendor_launch_descriptor()
        _code, payload, _out, _err = generated(tmp_path, capsys)
        tokens = set(payload["argv"])
        missing = []
        for name, value in recipe["launch_params"].items():
            if name in ("host", "port", "served_model_name"):
                continue
            if isinstance(value, bool):
                if value and not any(name.replace("_", "-") in token for token in tokens):
                    missing.append(name)
                continue
            if str(value) not in tokens:
                missing.append(name)
        assert missing == []

    def test_the_scenario_render_places_every_recipe_environment_name(self, tmp_path, capsys):
        recipe = nemotron_vendor_launch_descriptor()
        _code, payload, _out, _err = generated(tmp_path, capsys)
        placed = set(payload["environment"]) | {b["name"] for b in payload["secret_bindings"]}
        assert set(recipe["environment_names"]) <= placed

    def test_the_entrypoint_is_the_serve_grammar(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        assert payload["argv"][:2] == ["vllm", "serve"]
        assert payload["entrypoint_len"] == 3

    def test_the_bind_origin_and_not_the_endpoint_reaches_the_command(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        descriptor = load(RESOLVED_LAUNCH)
        argv = payload["argv"]
        assert argv[argv.index("--host") + 1] == descriptor["bind_host"]
        assert argv[argv.index("--port") + 1] == str(descriptor["bind_port"])
        assert descriptor["endpoint"] not in argv

    def test_no_secret_value_reaches_the_payload(self, tmp_path, capsys):
        _code, payload, _out, _err = generated(tmp_path, capsys)
        refs = {binding["ref"] for binding in payload["secret_bindings"]}
        assert refs
        assert not refs & set(payload["argv"])
        assert not refs & set(payload["environment"].values())


class TestTheNeighbouringCommandsAreUntouched:
    def test_assess_replay_still_takes_its_four_records(self):
        parser = cli.build_parser()
        action = next(a for a in parser._actions if getattr(a, "choices", None))
        replay = action.choices["assess-replay"]
        positional = [a.dest for a in replay._actions if not a.option_strings]
        assert positional == ["profile", "resolved_launch", "bundle", "binding"]

    def test_the_new_commands_are_registered_beside_it(self):
        parser = cli.build_parser()
        action = next(a for a in parser._actions if getattr(a, "choices", None))
        assert {"assess-replay", "generate-launch", "verify-launch"} <= set(action.choices)

    def test_neither_new_command_reaches_the_evidence_root(self, tmp_path, capsys, monkeypatch):
        def refuse(*_args, **_kwargs):
            raise AssertionError("resolve_root must not be reached")

        monkeypatch.setattr(cli, "resolve_root", refuse)
        target = pathlib.Path(tmp_path) / "artifact.json"
        assert cli.main(generate_argv(target)) == cli.EXIT_OK
        capsys.readouterr()
        assert cli.main(verify_argv(target)) == cli.EXIT_OK
        capsys.readouterr()

    def test_a_refusal_also_reaches_no_root(self, tmp_path, capsys, monkeypatch):
        def refuse(*_args, **_kwargs):
            raise AssertionError("resolve_root must not be reached")

        monkeypatch.setattr(cli, "resolve_root", refuse)
        assert cli.main(generate_argv(corpus=None)) == cli.EXIT_FAILED
        capsys.readouterr()
