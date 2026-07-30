# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Docker Bash Projector"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Tests.DockerBashProjector"
# FilePath: "Gepetto/EC/launch/tests/test_docker_bash_projector.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Canonical bytes, the emission rules per field class, quoting under adversarial values, determinism, and the manifest byte-roundtrip that proves the payload stays opaque."
# DocID: "ec-launch-docker-bash-projector-tests-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""What a projector can get wrong is bytes, so most of this compares them. The adversarial
values are the ones a shell would act on if the quoting were wrong — a substitution, a command
separator, a newline — and the assertion is always that the emitted text still states them as
data.
"""

import base64
import hashlib

import pytest

from Gepetto.EC.launch import docker_bash_projector as dp
from Gepetto.EC.launch import plan as pl
from Gepetto.EC.launch import script_plan as sp
from Gepetto.EC.launch.docker_bash_projector import ProjectionError

IMAGE = "nvcr.io/nvidia/vllm:26.03.post1-py3@sha256:" + "3" * 64
PAYLOAD = b'{"profile_id":"vllm_qwen32b","effective_params":{"dtype":"bfloat16"}}'

# Values a wrong quoting rule would let the shell act on.
HOSTILE = (
    "$(id)",
    "`id`",
    "; rm -rf /",
    "&& echo pwned",
    "| cat /etc/passwd",
    "it's quoted",
    "$HOME",
    "${HF_TOKEN}",
    "two words",
    "*",
    "a\\b",
    '"double"',
    "#comment",
)


def script_plan(**overrides):
    fields = {
        "container_name": "vllm_qwen32b",
        "image_pin": IMAGE,
        "argv": ("vllm", "serve", "nvidia/Qwen3-32B-NVFP4", "--host", "0.0.0.0", "--port", "8001"),
        "entrypoint_len": 2,
        "manifest_path": "/tmp/gepetto_run_vllm_qwen32b.json",
        "manifest_payload": PAYLOAD,
        "ulimits": (sp.Ulimit("memlock", -1, -1), sp.Ulimit("stack", 67108864, 67108864)),
        "mounts": (sp.Mount("/mnt/models", "/root/.cache/huggingface", "rw"),),
        "environment": (pl.EnvironmentEntry("HF_HUB_OFFLINE", "1"),),
        "secret_names": ("HF_TOKEN",),
        "secrets_source_path": "~/.config/gepetto/secrets.env",
    }
    fields.update(overrides)
    return sp.ScriptPlan(**fields)


def decoded_manifest(text):
    """The test parses the payload; the projector never does."""
    lines = text.splitlines()
    start = lines.index(f"base64 -d <<'{dp.MANIFEST_HEREDOC}' > \"$MANIFEST_PATH.tmp\"") + 1
    end = lines.index(dp.MANIFEST_HEREDOC, start)
    return base64.b64decode("".join(lines[start:end]))


class TestTheCanonicalBytes:
    def test_the_shebang_is_the_one_all_sixteen_scripts_carry(self):
        assert dp.project(script_plan()).startswith("#!/bin/bash\n")
        assert dp.SHEBANG == "#!/bin/bash"

    def test_the_shell_options_are_stated_before_anything_runs(self):
        lines = dp.project(script_plan()).splitlines()
        assert "set -eu" in lines[:4]

    def test_the_bytes_are_utf8_without_a_bom(self):
        emitted = dp.script_bytes(script_plan())
        assert not emitted.startswith(b"\xef\xbb\xbf")
        assert emitted.decode("utf-8")

    def test_the_line_endings_are_lf_only(self):
        assert b"\r" not in dp.script_bytes(script_plan())

    def test_there_is_exactly_one_final_newline(self):
        emitted = dp.script_bytes(script_plan())
        assert emitted.endswith(b"\n")
        assert not emitted.endswith(b"\n\n")

    def test_the_dialect_and_identity_are_stated_as_constants(self):
        assert (dp.PROJECTOR_ID, dp.SHELL_DIALECT) == ("docker-bash-projector", "BASH")
        assert dp.PROJECTOR_VERSION

    def test_the_generated_text_says_it_is_generated(self):
        assert dp.PROJECTOR_ID in dp.project(script_plan())


class TestTheEmissionRules:
    def test_the_ipc_form_is_the_ten_vllm_scripts_form(self):
        # `--ipc host` is the six TRT scripts' spelling; emitting it would add a sixth delta.
        text = dp.project(script_plan())
        assert "--ipc=host" in text
        assert "--ipc host" not in text

    def test_the_container_is_never_auto_removed(self):
        # The agent's post-mortem reads docker inspect and logs after a crash.
        assert "--rm" not in dp.project(script_plan())

    def test_a_ulimit_with_equal_halves_emits_one_number(self):
        text = dp.project(script_plan())
        assert "--ulimit memlock=-1" in text
        assert "--ulimit stack=67108864" in text
        assert "memlock=-1:-1" not in text

    def test_a_ulimit_with_differing_halves_emits_both(self):
        text = dp.project(script_plan(ulimits=(sp.Ulimit("stack", 1024, 4096),)))
        assert "--ulimit stack=1024:4096" in text

    def test_a_mount_states_its_mode(self):
        assert "-v '/mnt/models:/root/.cache/huggingface:rw'" in dp.project(script_plan())

    def test_a_published_port_is_emitted_only_under_bridge_networking(self):
        text = dp.project(
            script_plan(network_mode="bridge", publish=(sp.PublishEntry(8001, 8000),))
        )
        assert "-p 8001:8000" in text
        assert "--network bridge" in text
        assert "-p " not in dp.project(script_plan())

    def test_the_gpu_request_is_emitted(self):
        assert "--gpus all" in dp.project(script_plan())

    def test_the_argv_is_emitted_token_wise(self):
        text = dp.project(script_plan())
        for token in script_plan().argv:
            assert f"  '{token}'" in text
        # Never assembled into one string the shell would have to split again.
        assert "'vllm serve" not in text

    def test_the_health_hint_needs_a_published_port(self):
        # Under host networking the port lives in the in-container argv, and reading a runtime
        # flag out of it would make the projector a second owner of the rendering rules.
        assert "Health check" not in dp.project(script_plan())
        assert "Health check: curl http://localhost:8001/v1/models" in dp.project(
            script_plan(network_mode="bridge", publish=(sp.PublishEntry(8001, 8000),))
        )


class TestTheSecretsAreNamesOnly:
    def test_a_bound_secret_is_forwarded_by_name(self):
        text = dp.project(script_plan())
        assert "-e HF_TOKEN \\" in text
        assert "HF_TOKEN=" not in text.split("docker run", 1)[1]

    def test_the_source_line_precedes_every_guard(self):
        lines = dp.project(script_plan()).splitlines()
        assert lines.index("source ~/'.config/gepetto/secrets.env'") < lines.index(
            ': "${HF_TOKEN:?missing secret binding HF_TOKEN}"'
        )

    def test_the_tilde_prefix_stays_unquoted_through_its_slash(self):
        # `~'/x'` is not expanded by bash; `~/'x'` is. Verified against bash, not assumed.
        assert dp.home_relative_word("~/.config/x", "p") == "~/'.config/x'"
        assert dp.home_relative_word("/etc/x", "p") == "'/etc/x'"


class TestTheTildeEmissionIsPinned:
    """The fix was found by reading emitted text, not by a failing test. These freeze it.

    A single-quoted tilde makes the shell look for a directory literally named `~`, so the
    start would fail to find its secrets file while every unit test stayed green.
    """

    def test_the_source_line_expands_rather_than_quoting_the_tilde(self):
        text = dp.project(script_plan())
        assert "source ~/'.config/gepetto/secrets.env'" in text

    def test_no_fully_quoted_tilde_form_appears_anywhere(self):
        for path in ("~/.config/gepetto/secrets.env", "~/x/y.env"):
            text = dp.project(script_plan(secrets_source_path=path))
            assert f"'{path}'" not in text
            assert "'~" not in text

    def test_an_absolute_source_path_carries_no_tilde_at_all(self):
        text = dp.project(script_plan(secrets_source_path="/etc/gepetto/secrets.env"))
        assert "~" not in text

    @pytest.mark.parametrize("path", ["~/.config/gepetto/secrets.env", "~/a/b/c.env"])
    def test_the_emitted_word_is_the_prefix_plus_a_quoted_remainder(self, path):
        remainder = path[len(dp.HOME_WORD_PREFIX):]
        assert dp.home_relative_word(path, "p") == dp.HOME_WORD_PREFIX + dp.quote(remainder)

    def test_a_mount_source_can_carry_no_tilde_to_emit(self):
        # The `-v` half of this pin is unreachable: the plan grammar refuses a home-relative
        # mount source, so no tilde can reach a mount token. Pinned as a refusal so the day
        # someone allows one, this test is what says the emission rule needs extending too.
        with pytest.raises(sp.ScriptPlanError, match="mount source must be an absolute POSIX path"):
            sp.Mount("~/trtllm/hf-cache", "/root/.cache/huggingface", "rw")
        assert "~" not in dp.project(script_plan(secrets_source_path="/etc/x.env"))

    def test_an_absolute_source_path_is_fully_quoted(self):
        assert "source '/etc/gepetto/secrets.env'" in dp.project(
            script_plan(secrets_source_path="/etc/gepetto/secrets.env")
        )

    def test_the_guard_expands_the_name_outside_the_docker_arguments(self):
        text = dp.project(script_plan())
        guard, run = text.split("docker run", 1)
        assert "${HF_TOKEN:?" in guard
        assert "${HF_TOKEN" not in run

    def test_no_secret_value_can_reach_the_argument_list(self):
        # A form-level assertion: the plan carries no value to leak, and the emitted text
        # contains no assignment for a bound name anywhere.
        text = dp.project(script_plan())
        assert "-e HF_TOKEN=" not in text

    def test_a_plan_without_secrets_emits_no_prologue(self):
        text = dp.project(script_plan(secret_names=(), secrets_source_path=None))
        assert "source" not in text
        assert ":?" not in text


class TestTheCleanupPrologue:
    def test_the_name_is_removed_before_it_is_reused(self):
        text = dp.project(script_plan())
        assert 'docker rm -f "$CONTAINER_NAME" 2>/dev/null || true' in text
        assert text.index("docker rm -f") < text.index("docker run")

    def test_the_race_guard_waits_and_then_refuses(self):
        text = dp.project(script_plan())
        assert f"for _attempt in {{1..{dp.RACE_ATTEMPTS}}}; do" in text
        assert f"sleep {dp.RACE_INTERVAL}" in text
        assert "exit 1" in text

    def test_the_residue_check_precedes_the_run(self):
        text = dp.project(script_plan())
        assert text.index("CRITICAL: container name still present") < text.index("docker run")


class TestTheManifestBlockIsAtomicAndOpaque:
    def test_the_payload_survives_the_roundtrip_byte_for_byte(self):
        assert decoded_manifest(dp.project(script_plan())) == PAYLOAD

    @pytest.mark.parametrize(
        "payload",
        [
            b"{}",
            b"\x00\x01\x02\xff\xfe",
            b'{"a":"' + "\n".join(HOSTILE).encode() + b'"}',
            ("{\"unicode\":\"é中\U0001f600\"}").encode("utf-8"),
            b"GEPETTO_MANIFEST_B64",
            b"'" * 100,
            b"a" * 5000,
            b"\r\n\r\n",
        ],
    )
    def test_an_adversarial_payload_survives_the_roundtrip(self, payload):
        assert decoded_manifest(dp.project(script_plan(manifest_payload=payload))) == payload

    def test_the_heredoc_delimiter_is_quoted_so_nothing_inside_expands(self):
        assert f"<<'{dp.MANIFEST_HEREDOC}'" in dp.project(script_plan())

    def test_the_write_is_atomic(self):
        text = dp.project(script_plan())
        assert '> "$MANIFEST_PATH.tmp"' in text
        assert 'mv "$MANIFEST_PATH.tmp" "$MANIFEST_PATH"' in text
        assert text.index('.tmp"') < text.index("mv ")

    def test_the_manifest_is_written_before_the_container_starts(self):
        text = dp.project(script_plan())
        assert text.index("MANIFEST_PATH=") < text.index("docker run")

    def test_the_projector_never_parses_the_payload(self):
        # Text-level, because a payload key read anywhere would make this module a second owner
        # of a schema it is only supposed to carry.
        source = dp.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        for name in ("import json", "json.loads", "json.dumps", "effective_params", "profile_id"):
            assert name not in text, name

    def test_the_base64_lines_are_wrapped_deterministically(self):
        text = dp.project(script_plan(manifest_payload=b"x" * 400))
        lines = text.splitlines()
        encoded = [
            line
            for line in lines
            if line and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=" for c in line)
        ]
        assert any(len(line) == dp.BASE64_LINE_LENGTH for line in encoded)
        assert all(len(line) <= dp.BASE64_LINE_LENGTH for line in encoded)


class TestQuotingUnderAdversarialValues:
    @pytest.mark.parametrize("value", HOSTILE)
    def test_an_environment_value_is_stated_as_data(self, value):
        text = dp.project(script_plan(environment=(pl.EnvironmentEntry("HOSTILE", value),)))
        assert f"-e HOSTILE={dp.quote(value)}" in text

    @pytest.mark.parametrize("value", HOSTILE)
    def test_an_argv_token_is_stated_as_data(self, value):
        text = dp.project(script_plan(argv=("vllm", "serve", value)))
        assert f"  {dp.quote(value)}" in text

    def test_a_single_quote_is_escaped_by_closing_and_reopening(self):
        assert dp.quote("it's") == "'it'\\''s'"

    def test_a_quoted_value_round_trips_through_a_shell_word_splitter(self):
        import shlex

        for value in HOSTILE:
            assert shlex.split(dp.quote(value)) == [value]

    @pytest.mark.parametrize("char", ["\n", "\r", "\x00", "\t", "\x1b", "\x7f"])
    def test_a_control_character_is_refused_rather_than_escaped(self, char):
        with pytest.raises(ProjectionError, match="carries control character"):
            dp.quote(f"value{char}here", "environment")

    def test_a_non_string_cannot_be_quoted(self):
        with pytest.raises(ProjectionError, match="must be a string to be quoted"):
            dp.quote(8001, "value")

    def test_an_identifier_is_validated_rather_than_quoted(self):
        assert "CONTAINER_NAME=vllm_qwen32b" in dp.project(script_plan())
        assert "CONTAINER_NAME='vllm_qwen32b'" not in dp.project(script_plan())


class TestDeterminism:
    def test_the_same_plan_projects_identical_bytes(self):
        assert dp.script_bytes(script_plan()) == dp.script_bytes(script_plan())

    def test_the_same_plan_projects_one_digest(self):
        digests = {hashlib.sha256(dp.script_bytes(script_plan())).hexdigest() for _ in range(5)}
        assert len(digests) == 1

    @pytest.mark.parametrize(
        "change",
        [
            {"container_name": "vllm_qwen8b"},
            {"image_pin": "nvcr.io/nvidia/vllm:26.06-py3"},
            {"argv": ("vllm", "serve", "other")},
            {"manifest_payload": b"{}"},
            {"manifest_path": "/tmp/other.json"},
            {"ulimits": ()},
            {"mounts": ()},
            {"environment": ()},
            {"secret_names": (), "secrets_source_path": None},
            {"ipc_mode": "host", "gpu_request": "all"},
        ],
    )
    def test_a_changed_plan_changes_the_bytes_unless_nothing_changed(self, change):
        baseline = dp.script_bytes(script_plan())
        altered = dp.script_bytes(script_plan(**change))
        expected_equal = change == {"ipc_mode": "host", "gpu_request": "all"}
        assert (baseline == altered) is expected_equal

    def test_nothing_outside_the_plan_reaches_the_bytes(self):
        # No clock, no environment, no filesystem: the same plan on another host is the same
        # script, which is what makes the content digest an identity rather than a sample.
        source = dp.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        for name in ("import os", "import time", "datetime", "getenv", "random", "pathlib", "open("):
            assert name not in text, name


class TestTheClassificationIsComplete:
    def test_every_plan_axis_is_classified_exactly_once(self):
        assert set(dp.AXIS_CLASSIFICATION) == set(sp.SCRIPT_PLAN_AXES)
        assert len(dp.AXIS_CLASSIFICATION) == len(sp.SCRIPT_PLAN_AXES)

    @pytest.mark.parametrize("axis", sp.SCRIPT_PLAN_AXES)
    def test_every_axis_carries_a_known_class(self, axis):
        assert dp.AXIS_CLASSIFICATION[axis] in dp.AXIS_CLASSES

    def test_the_only_unemitted_axis_is_the_argv_split(self):
        unemitted = sorted(
            axis for axis, cls in dp.AXIS_CLASSIFICATION.items() if cls != dp.CLASS_EMITTED
        )
        assert unemitted == ["entrypoint_len"]

    def test_an_unclassified_axis_is_refused_rather_than_ignored(self, monkeypatch):
        monkeypatch.setattr(sp, "SCRIPT_PLAN_AXES", sp.SCRIPT_PLAN_AXES + ("cgroup_parent",))
        with pytest.raises(ProjectionError, match="unclassified"):
            dp.project(script_plan())

    def test_the_classified_axes_are_reported_sorted(self):
        assert dp.classified_axes() == tuple(sorted(sp.SCRIPT_PLAN_AXES))


class TestTheProjectorRefusesWhatItCannotProject:
    def test_a_non_plan_is_refused(self):
        with pytest.raises(ProjectionError, match="must be a ScriptPlan"):
            dp.project({"container_name": "vllm_qwen32b"})

    def test_a_render_plan_is_not_a_script_plan(self):
        with pytest.raises(ProjectionError, match="must be a ScriptPlan"):
            dp.project(
                pl.RenderPlan(
                    runtime_family="vllm",
                    launch_mode="served",
                    artifact=pl.ArtifactIdentity(scheme="hf", model_ref="x/y", revision="a" * 40),
                    bind_host="0.0.0.0",
                    bind_port=8001,
                )
            )
