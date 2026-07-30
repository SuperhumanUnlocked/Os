# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Project Launch CLI Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.ProjectLaunchCliTests"
# FilePath: "tests/e3/test_project_launch_cli.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The consumer that closes the rendered-launch capability: refusals, atomic writes and force
#   semantics, the two-tier structural comparison against the real device scripts, and the full
#   generate -> project -> verify chain over the committed SCENARIO records.
# Version: "0.1.0"
# DocID: "6c0f5db098374ade55dc4ae7d4703b9c77cac3866514704af07bd28c3946bf47"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Cli", "E3.LlmacContracts.LaunchScriptProjectionV1", "E3.LlmacContracts.RenderedLaunchV1"]
# DependsOn: ["pip:pytest"]
# ---

"""Structural comparison scope is two-tier, and deliberately not more than that.

**Tier 1 — one pair, named allowances.** Exactly one record pair exists (the SCENARIO), so the
full comparison runs against exactly one real script, `vllm_nemotron_nano30b_start.sh`. Every
difference is either a named concept delta or a named decision, listed in ALLOWANCES below;
anything else must match structurally — the docker-run token classes, the prologue order, the
manifest block's position and the secret guard's placement.

**A constraint on tier 1 that is not a delta:** the SCENARIO pins the Super-120B-NVFP4 subject
while the real script serves Nano-30B-A3B-FP8. Value-level equality was therefore never
available for anything model-derived; tier 1 compares structure, order and token classes only,
and says so at every assertion that could be mistaken for a value comparison.

**Tier 2 — ten scripts, grammar only.** The uniform token classes of B-1 are checked against
the generated script as a grammar, informed by all ten vLLM scripts but comparing to none of
them individually. That is what keeps a single-pair comparison from being read as coverage.

This file is a test, not the consumer. The consumer is `project-launch` itself.
"""

import hashlib
import json
import pathlib
import shutil
import subprocess

import pytest

from Gepetto.E3.llmac import cli
from Gepetto.E3.llmac.contracts import launch_script_projection_v1 as lp
from Gepetto.E3.llmac.contracts import rendered_launch_v1 as rd

REPO = pathlib.Path(__file__).resolve().parents[2]
SCENARIO = REPO / "Gepetto" / "E3" / "llmac" / "scenarios" / "vllm-nemotron.scenario"
PROFILE = SCENARIO / "profile.json"
RESOLVED_LAUNCH = SCENARIO / "resolved_launch.json"
EVIDENCE = SCENARIO / "evidence.json"

SCRIPTS = (
    REPO / "Gepetto" / "EC" / "device_agents" / "targets" / "dgx_spark" / "scripts"
)
REAL = SCRIPTS / "vllm_nemotron_nano30b_start.sh"
CONTAINER = "vllm_nemotron_nano30b"

BASH = shutil.which("bash")

# §3.6's seven, plus the decisions that also make the two texts differ. Each name is an
# allowance the structural comparison consumes rather than a difference it may ignore.
ALLOWANCES = (
    ("D1_REVISION_FLAG", "the generated argv pins --revision; no real script does"),
    ("D2_PROFILE_HELD_DTYPE_QUANT", "dtype and quantization come from the Profile, not from a script literal"),
    ("D3_WRAPPER_VS_ARGV_SCOPE", "the real script wraps argv overrides, shell variables and a start banner; the projection inlines resolved values"),
    ("D4_DIGEST_VS_TAG_PIN", "the image is pinned by tag@digest, not by the bare tag"),
    ("D5_MOUNT_MODE_SUFFIX", "a mount states :rw or :ro explicitly"),
    ("D6_ABSOLUTE_ONLY_MOUNT_SOURCE", "a mount source must be absolute; the real scripts use ~/trtllm/hf-cache"),
    ("D7_EPILOGUE_FORM", "the epilogue is three lines and carries a health hint only when a port is published"),
    ("DB6_SECRET_NAME_ONLY", "the secret is forwarded as -e NAME; the real scripts expand -e NAME=\"$NAME\""),
    ("DB9_MANIFEST_EMISSION", "the manifest is base64 decoded to a temp file and renamed; the real scripts heredoc it in place, with created_at"),
    ("DB10_SHELL_OPTIONS", "set -eu at the top; the real scripts set -e after the cleanup prologue"),
    # Found by this comparison, not by the concept. Reported for AP-D: the two setup statements
    # are emitted in the opposite order, and neither depends on the other. Everything from the
    # cleanup onward is in the real script's order.
    ("D8_SETUP_STATEMENT_ORDER", "CONTAINER_NAME is assigned before the secrets source line; the real scripts source first"),
)

# The sections whose order the projection does reproduce. D8 is why the two setup statements
# are not in here: naming them would hide the difference this list exists to bound.
ORDERED_SECTIONS = ("cleanup", "race_guard", "residue", "manifest", "run")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(argv, capsys):
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def generate(tmp_path, capsys):
    """The artifact an operator would hand to project-launch, made by the real command."""
    target = tmp_path / "artifact.json"
    code, _out, _err = run(
        [
            "generate-launch",
            str(PROFILE),
            str(RESOLVED_LAUNCH),
            "--evidence-corpus",
            str(EVIDENCE),
            "--out",
            str(target),
        ],
        capsys,
    )
    assert code == cli.EXIT_OK
    return target


def project_argv(artifact, out_dir, *, force=False, evidence=True):
    argv = ["project-launch", str(artifact), str(PROFILE), str(RESOLVED_LAUNCH)]
    if evidence:
        argv += ["--evidence-corpus", str(EVIDENCE)]
    argv += ["--out-dir", str(out_dir)]
    if force:
        argv.append("--force")
    return argv


def projected(tmp_path, capsys, **kwargs):
    artifact = generate(tmp_path, capsys)
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    code, out, err = run(project_argv(artifact, out_dir, **kwargs), capsys)
    return code, out_dir, out, err


def script_text(tmp_path, capsys):
    code, out_dir, _out, _err = projected(tmp_path, capsys)
    assert code == cli.EXIT_OK
    return (out_dir / f"{CONTAINER}.sh").read_bytes().decode("utf-8")


def syntax_check(text):
    """`bash -n` over stdin, so no Windows path ever has to survive a shell's translation.

    `shutil.which("bash")` on this platform finds the WSL launcher, which eats backslashes in a
    passed filename; feeding the bytes in avoids the question entirely.
    """
    finished = subprocess.run(
        [BASH, "-n"], input=text.encode("utf-8"), capture_output=True, timeout=30
    )
    return finished.returncode, finished.stderr.decode("utf-8", "replace")


def docker_run_body(text):
    """Everything from the docker run invocation onward — which is also what excludes the
    comments above it, several of which mention the very flags being asserted absent."""
    return text.split("docker run", 1)[1]


def docker_run_options(text):
    """The option tokens of the docker run invocation, one per emitted continuation line."""
    body = text.split("docker run", 1)[1]
    lines = [line.strip().rstrip("\\").strip() for line in body.splitlines()]
    return [line for line in lines if line]


class TestTheCommandFollowsTheCliConventions:
    def test_the_positionals_are_the_three_records(self, tmp_path, capsys):
        code, _out_dir, _out, _err = projected(tmp_path, capsys)
        assert code == cli.EXIT_OK

    def test_the_out_dir_is_required(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        with pytest.raises(SystemExit) as exit_info:
            cli.main(["project-launch", str(artifact), str(PROFILE), str(RESOLVED_LAUNCH)])
        assert exit_info.value.code == cli.EXIT_USAGE

    def test_the_envelope_goes_to_stdout_because_the_records_go_to_files(self, tmp_path, capsys):
        _code, _out_dir, out, err = projected(tmp_path, capsys)
        assert "projection_status     SCRIPT_READY" in out
        assert err == ""

    def test_the_result_line_closes_the_command(self, tmp_path, capsys):
        _code, out_dir, out, _err = projected(tmp_path, capsys)
        manifest = load(out_dir / f"{CONTAINER}.projection.json")
        assert out.strip().splitlines()[-1] == (
            f"RESULT SCRIPT_READY {manifest['script_content_digest']}"
        )

    def test_the_envelope_names_the_digest_and_the_status(self, tmp_path, capsys):
        _code, out_dir, out, _err = projected(tmp_path, capsys)
        manifest = load(out_dir / f"{CONTAINER}.projection.json")
        assert f"script_content_digest {manifest['script_content_digest']}" in out
        assert "projector      docker-bash-projector" in out

    def test_the_evidence_corpus_is_optional_as_a_flag_but_this_profile_needs_it(
        self, tmp_path, capsys
    ):
        # The scenario's elevated memory fraction cites a record; without the corpus the
        # Profile does not authorize, and that is a named refusal rather than a traceback.
        artifact = generate(tmp_path, capsys)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        code, _out, err = run(project_argv(artifact, out_dir, evidence=False), capsys)
        assert code == cli.EXIT_FAILED
        assert err.startswith("FAILED:")

    def test_the_sibling_commands_are_untouched(self):
        parser = cli.build_parser()
        subcommands = [
            name for action in parser._subparsers._group_actions for name in action.choices
        ]
        for name in ("generate-launch", "verify-launch", "assess-replay", "project-launch"):
            assert name in subcommands


class TestEveryRefusalIsNamedAndLeavesNothingBehind:
    def test_a_missing_artifact_is_a_named_error(self, tmp_path, capsys):
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        code, _out, err = run(project_argv(tmp_path / "absent.json", out_dir), capsys)
        assert code == cli.EXIT_FAILED
        assert "no such rendered launch file" in err
        assert list(out_dir.iterdir()) == []

    def test_a_missing_output_directory_is_a_named_error(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        code, _out, err = run(project_argv(artifact, tmp_path / "absent"), capsys)
        assert code == cli.EXIT_FAILED
        assert "no such output directory" in err

    def test_unreadable_json_is_a_named_error(self, tmp_path, capsys):
        broken = tmp_path / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        code, _out, err = run(project_argv(broken, out_dir), capsys)
        assert code == cli.EXIT_FAILED
        assert "not readable JSON" in err

    def test_a_tampered_artifact_is_refused_with_no_traceback(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        payload = load(artifact)
        payload["entrypoint_len"] = 1
        artifact.write_text(json.dumps(payload), encoding="utf-8")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        code, _out, err = run(project_argv(artifact, out_dir), capsys)
        assert code == cli.EXIT_FAILED
        assert err.startswith("FAILED: ProjectionAdapterError:")
        assert "Traceback" not in err
        assert list(out_dir.iterdir()) == []

    def test_a_missing_g5_field_is_refused_and_writes_nothing(self, tmp_path, capsys):
        # The descriptor is edited and re-sealed, then a matching artifact is generated for it,
        # so the refusal reached is the G5 one and not an identity mismatch.
        from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl

        descriptor = load(RESOLVED_LAUNCH)
        stripped = {k: v for k, v in descriptor.items() if k != "ipc_mode"}
        stripped[rl.RESOLVED_LAUNCH_HASH_FIELD] = rl.compute_resolved_launch_hash(stripped)
        edited = tmp_path / "stripped.json"
        edited.write_text(json.dumps(stripped), encoding="utf-8")

        artifact = tmp_path / "artifact.json"
        code, _out, _err = run(
            [
                "generate-launch",
                str(PROFILE),
                str(edited),
                "--evidence-corpus",
                str(EVIDENCE),
                "--out",
                str(artifact),
            ],
            capsys,
        )
        assert code == cli.EXIT_OK
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        code, _out, err = run(
            [
                "project-launch",
                str(artifact),
                str(PROFILE),
                str(edited),
                "--evidence-corpus",
                str(EVIDENCE),
                "--out-dir",
                str(out_dir),
            ],
            capsys,
        )
        assert code == cli.EXIT_FAILED
        assert "states no ipc_mode" in err
        assert list(out_dir.iterdir()) == []

    def test_no_temp_file_survives_a_refusal(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        payload = load(artifact)
        payload["entrypoint_len"] = 1
        artifact.write_text(json.dumps(payload), encoding="utf-8")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        run(project_argv(artifact, out_dir), capsys)
        assert [p.name for p in out_dir.iterdir() if p.name.endswith(".tmp")] == []


class TestTheWritesAreAtomicAndRefuseToClobber:
    def test_both_records_are_written(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        assert sorted(p.name for p in out_dir.iterdir()) == [
            f"{CONTAINER}.projection.json",
            f"{CONTAINER}.sh",
        ]

    def test_no_temp_file_is_left_on_success(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        assert [p.name for p in out_dir.iterdir() if ".tmp" in p.name] == []

    def test_the_script_is_written_as_lf_bytes(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        assert b"\r" not in (out_dir / f"{CONTAINER}.sh").read_bytes()

    def test_an_existing_script_is_refused_without_force(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        artifact = tmp_path / "artifact.json"
        before = (out_dir / f"{CONTAINER}.sh").read_bytes()
        code, _out, err = run(project_argv(artifact, out_dir), capsys)
        assert code == cli.EXIT_FAILED
        assert "already exists" in err and "--force" in err
        assert (out_dir / f"{CONTAINER}.sh").read_bytes() == before

    def test_force_overwrites_both_records(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        (out_dir / f"{CONTAINER}.sh").write_bytes(b"stale\n")
        artifact = tmp_path / "artifact.json"
        code, _out, _err = run(project_argv(artifact, out_dir, force=True), capsys)
        assert code == cli.EXIT_OK
        assert (out_dir / f"{CONTAINER}.sh").read_bytes() != b"stale\n"

    def test_the_manifest_digest_describes_the_script_that_was_written(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        script = (out_dir / f"{CONTAINER}.sh").read_bytes()
        manifest = load(out_dir / f"{CONTAINER}.projection.json")
        assert manifest["script_content_digest"] == "sha256:" + hashlib.sha256(script).hexdigest()

    def test_the_written_manifest_validates_through_its_own_contract(self, tmp_path, capsys):
        _code, out_dir, _out, _err = projected(tmp_path, capsys)
        manifest = load(out_dir / f"{CONTAINER}.projection.json")
        assert lp.validate_launch_script_projection(manifest) is manifest


class TestTierOneStructuralComparisonAgainstTheOneRealScript:
    """One pair exists, so one real script. Every difference is a named allowance."""

    @staticmethod
    def real():
        return REAL.read_bytes().decode("utf-8")

    def test_the_seven_concept_deltas_are_all_named(self):
        named = {name for name, _why in ALLOWANCES}
        assert {
            "D1_REVISION_FLAG",
            "D2_PROFILE_HELD_DTYPE_QUANT",
            "D3_WRAPPER_VS_ARGV_SCOPE",
            "D4_DIGEST_VS_TAG_PIN",
            "D5_MOUNT_MODE_SUFFIX",
            "D6_ABSOLUTE_ONLY_MOUNT_SOURCE",
            "D7_EPILOGUE_FORM",
        } <= named
        assert len(named) == len(ALLOWANCES)

    def test_the_eighth_difference_is_declared_as_found_here_not_as_a_concept_delta(self):
        # §3.6 named seven. This comparison found one more, so it is listed and reported
        # rather than absorbed into a neighbour's description.
        assert "D8_SETUP_STATEMENT_ORDER" in {name for name, _why in ALLOWANCES}
        assert len([n for n, _w in ALLOWANCES if n.startswith("DB")]) == 3

    def test_the_subject_differs_so_no_value_comparison_is_available(self):
        # Stated as a test so it cannot be forgotten: the SCENARIO is a different model.
        assert "NVIDIA-Nemotron-3-Nano-30B-A3B-FP8" in self.real()
        assert "NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4" in load(PROFILE)["profile_scope"][
            "artifact_identity"
        ]

    def test_the_shebang_matches_exactly(self, tmp_path, capsys):
        assert script_text(tmp_path, capsys).splitlines()[0] == self.real().splitlines()[0]

    MARKERS = (
        ("source", "source "),
        ("container_name", "CONTAINER_NAME="),
        ("cleanup", "docker rm -f"),
        ("race_guard", "{1..10}"),
        ("residue", "CRITICAL: container name still present"),
        ("manifest", "MANIFEST_PATH="),
        ("run", "docker run"),
    )

    @classmethod
    def order(cls, text):
        present = [(name, token) for name, token in cls.MARKERS if token in text]
        assert len(present) == len(cls.MARKERS), "a section marker is missing entirely"
        return [name for name, _token in sorted(present, key=lambda m: text.index(m[1]))]

    def test_the_ordered_sections_match_the_real_script(self, tmp_path, capsys):
        generated, real = self.order(script_text(tmp_path, capsys)), self.order(self.real())
        keep = set(ORDERED_SECTIONS)
        assert [s for s in generated if s in keep] == [s for s in real if s in keep]

    def test_the_real_order_is_the_one_being_matched(self):
        assert self.order(self.real()) == [
            "source",
            "container_name",
            *ORDERED_SECTIONS,
        ]

    def test_the_two_setup_statements_are_the_only_reordered_pair(self, tmp_path, capsys):
        # Allowance D8, bounded: the swap is confined to these two, and both precede everything
        # the real script's order does reproduce.
        generated = self.order(script_text(tmp_path, capsys))
        assert generated[:2] == ["container_name", "source"]
        assert generated[2:] == list(ORDERED_SECTIONS)

    def test_the_manifest_block_sits_between_the_residue_check_and_the_run(self, tmp_path, capsys):
        for text in (script_text(tmp_path, capsys), self.real()):
            assert text.index("CRITICAL") < text.index("MANIFEST_PATH=") < text.index("docker run")

    def test_the_secret_guard_sits_before_the_run(self, tmp_path, capsys):
        generated = script_text(tmp_path, capsys)
        guard = ': "${HF_TOKEN:?missing secret binding HF_TOKEN}"'
        assert generated.index(guard) < generated.index("docker run")

    def test_the_real_script_names_the_secret_only_inside_the_run(self):
        # Allowance DB6: the real script has no separate guard, so its only HF_TOKEN mention is
        # the expanded value in the argument list. That absence is the thing the guard replaces.
        real = self.real()
        assert real.index("HF_TOKEN") > real.index("docker run")
        assert ":?" not in real

    def test_the_race_guard_shape_matches(self, tmp_path, capsys):
        generated = script_text(tmp_path, capsys)
        for token in ("{1..10}", "sleep 0.5", "grep -qx", "exit 1", "break"):
            assert token in generated, token
            assert token in self.real(), token

    def test_neither_run_auto_removes_the_container(self, tmp_path, capsys):
        # The invocation onward, because the real script's comment above it says "No --rm".
        assert "--rm" not in docker_run_body(script_text(tmp_path, capsys))
        assert "--rm" not in docker_run_body(self.real())

    def test_the_uniform_docker_option_classes_match(self, tmp_path, capsys):
        """The token classes B-1 found uniform, present in both — values excluded, since the
        subject differs and D4/D5/D6 cover the mount and image forms."""
        generated = docker_run_options(script_text(tmp_path, capsys))
        joined = " ".join(generated)
        for token in ('--name "$CONTAINER_NAME" -d', "--gpus all", "--ipc=host", "--network host"):
            assert token in " ".join((joined, generated[0])) or token in joined, token
        assert joined.count("--ulimit") == 2
        assert "memlock=-1" in joined and "stack=67108864" in joined
        real_body = self.real().split("docker run", 1)[1]
        for token in ("--gpus all", "--ipc=host", "--network host", "memlock=-1", "stack=67108864"):
            assert token in real_body, token

    def test_every_remaining_difference_is_a_named_allowance(self, tmp_path, capsys):
        """The catch-all. Each check below is one allowance; an unnamed structural difference
        would have to fail one of the matching assertions above instead."""
        generated = script_text(tmp_path, capsys)
        real = self.real()
        # Bodies, not whole texts, wherever the real script's comments mention the very flag
        # being asserted absent — "do NOT add --quantization or --dtype" is one such comment.
        real_body = docker_run_body(real)
        checks = {
            "D1_REVISION_FLAG": ("--revision" in generated, "--revision" not in real_body),
            "D2_PROFILE_HELD_DTYPE_QUANT": (
                "'--quantization'" in generated,
                "--quantization" not in real_body,
            ),
            "D3_WRAPPER_VS_ARGV_SCOPE": ('KV_CACHE_BUDGET="${1:' in real, "${1:" not in generated),
            "D4_DIGEST_VS_TAG_PIN": ("@sha256:" in generated, "@sha256:" not in real),
            "D5_MOUNT_MODE_SUFFIX": (":rw'" in generated, ":rw" not in real_body),
            "D6_ABSOLUTE_ONLY_MOUNT_SOURCE": ("-v '/" in generated, "-v ~/" in real_body),
            "D7_EPILOGUE_FORM": (
                "Health check" not in generated,
                "Health check: curl http://localhost:$PORT" in real,
            ),
            "DB6_SECRET_NAME_ONLY": (
                "-e HF_TOKEN \\" in generated,
                '-e HF_TOKEN="$HF_TOKEN"' in real,
            ),
            "DB9_MANIFEST_EMISSION": (
                "base64 -d" in generated and "created_at" not in generated,
                "<<EOF" in real and "created_at" in real,
            ),
            "DB10_SHELL_OPTIONS": (
                generated.splitlines()[2] == "set -eu",
                "\nset -e\n" in real,
            ),
            "D8_SETUP_STATEMENT_ORDER": (
                generated.index("CONTAINER_NAME=") < generated.index("source "),
                real.index("source ") < real.index("CONTAINER_NAME="),
            ),
        }
        assert set(checks) == {name for name, _why in ALLOWANCES}
        for name, (in_generated, in_real) in checks.items():
            assert in_generated, f"{name}: generated side"
            assert in_real, f"{name}: real side"


class TestTierTwoUniformGrammarAcrossTheTenVllmScripts:
    """Grammar, not comparison: informed by all ten, compared to none individually."""

    @staticmethod
    def vllm_scripts():
        return sorted(SCRIPTS.glob("vllm_*_start.sh"))

    def test_there_are_ten_vllm_scripts_informing_the_grammar(self):
        assert len(self.vllm_scripts()) == 10

    @pytest.mark.parametrize(
        "token",
        ["--gpus all", "--ipc=host", "--network host", "memlock=-1", "stack=67108864"],
    )
    def test_the_token_is_uniform_across_all_ten(self, token):
        for path in self.vllm_scripts():
            assert token in path.read_bytes().decode("utf-8"), path.name

    @pytest.mark.parametrize(
        "token",
        ["--gpus all", "--ipc=host", "--network host", "memlock=-1", "stack=67108864"],
    )
    def test_the_generated_script_carries_the_uniform_token(self, token, tmp_path, capsys):
        assert token in script_text(tmp_path, capsys)

    def test_the_uniform_class_counts_match_the_grammar(self, tmp_path, capsys):
        generated = script_text(tmp_path, capsys)
        assert generated.count("--ulimit") == 2
        assert generated.count("--name") == 1
        assert generated.count("-d \\") == 1
        assert generated.count("-v ") >= 1
        assert generated.count("-e ") >= 1

    def test_no_real_script_publishes_a_port_and_neither_does_the_projection(
        self, tmp_path, capsys
    ):
        for path in self.vllm_scripts():
            assert " -p " not in path.read_bytes().decode("utf-8"), path.name
        assert " -p " not in script_text(tmp_path, capsys)


class TestTheFullChainOverTheRealCliSurfaces:
    def test_generate_then_project_then_verify(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        code, _out, _err = run(project_argv(artifact, out_dir), capsys)
        assert code == cli.EXIT_OK
        code, out, _err = run(
            [
                "verify-launch",
                str(artifact),
                str(PROFILE),
                str(RESOLVED_LAUNCH),
                "--evidence-corpus",
                str(EVIDENCE),
            ],
            capsys,
        )
        assert code == cli.EXIT_OK
        assert f"drift          {rd.DRIFT_NONE}" in out

    def test_the_projection_is_deterministic_across_two_cli_runs(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        digests = []
        for index in range(2):
            out_dir = tmp_path / f"out{index}"
            out_dir.mkdir()
            code, _out, _err = run(project_argv(artifact, out_dir), capsys)
            assert code == cli.EXIT_OK
            digests.append(
                (
                    (out_dir / f"{CONTAINER}.sh").read_bytes(),
                    load(out_dir / f"{CONTAINER}.projection.json"),
                )
            )
        assert digests[0][0] == digests[1][0]
        assert digests[0][1] == digests[1][1]

    def test_the_manifest_identity_refs_are_the_artifact_s_own(self, tmp_path, capsys):
        artifact = generate(tmp_path, capsys)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        run(project_argv(artifact, out_dir), capsys)
        manifest = load(out_dir / f"{CONTAINER}.projection.json")
        assert manifest["rendered_launch_digest"] == load(artifact)[rd.RENDERED_DIGEST_FIELD]
        assert lp.verify_script_ready(manifest)

    @pytest.mark.skipif(BASH is None, reason="bash not available on this machine")
    def test_the_emitted_script_is_valid_bash(self, tmp_path, capsys):
        assert syntax_check(script_text(tmp_path, capsys)) == (0, "")

    @pytest.mark.skipif(BASH is None, reason="bash not available on this machine")
    def test_the_real_script_is_also_valid_bash_so_the_check_means_something(self):
        assert syntax_check(REAL.read_bytes().decode("utf-8"))[0] == 0

    @pytest.mark.skipif(BASH is None, reason="bash not available on this machine")
    def test_the_syntax_check_can_actually_fail(self):
        # Otherwise the two checks above prove only that bash exited zero for some reason.
        assert syntax_check("if true then\n")[0] != 0
