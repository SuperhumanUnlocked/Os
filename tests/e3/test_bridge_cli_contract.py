# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Bridge CLI Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.BridgeCliTests"
# FilePath: "tests/e3/test_bridge_cli_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the read-only bridge-validate command: versioned record and package
#   dispatch, dependency resolution, tamper refusal and evidence-tree non-mutation.
# Version: "0.1.0"
# DocID: "7e1c8d5b3a6f4092c1d8e7b6a5f403928d1c0b9a8e7f6d5c4b3a29180f7e6d5c"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Cli", "E3.Llmac.Bridge", "E3.Llmac.BridgeTestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import io
import json

import pytest

from Gepetto.E3.llmac import bridge, cli

from .bridge_test_support import (
    tree_digests,
    v1_package,
    v1_record,
    write_package,
    write_v2_package,
)
from .corpus_v2_test_support import coverage_record, open_manifest, source_record

SEALED_AT = "2026-07-26T12:00:00Z"


def run(argv):
    out = io.StringIO()
    code = cli.main(argv, stdout=out)
    return code, out.getvalue()


def v1_dir(tmp_path, records, *, name="v1", sidecars=()):
    manifest, sources = v1_package(records)
    return write_package(tmp_path / name, manifest, sources, sidecars=sidecars), manifest


def v2_dir(tmp_path, records, dependencies=(), *, name="v2", source_classes=("model_card",)):
    manifest = open_manifest(
        source_classes=source_classes,
        record_ids=[record["record_id"] for record in records],
        dependencies=[descriptor["manifest_digest"] for descriptor in dependencies],
    )
    sealed = bridge.validate_v2_package(manifest, list(records), list(dependencies), SEALED_AT)
    return write_v2_package(tmp_path / name, sealed, records), sealed


def descriptor_for(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    sources = {
        path.name: path.read_bytes()
        for path in sorted(directory.glob("*.json"))
        if path.name != "manifest.json"
    }
    return bridge.v1_dependency_descriptor(manifest, sources)


class TestSingleRecordValidation:
    def test_a_v1_record_file_validates(self, tmp_path):
        path = tmp_path / "record.json"
        path.write_text(json.dumps(v1_record()), encoding="utf-8")
        code, out = run(["bridge-validate", str(path)])
        assert code == cli.EXIT_OK
        assert " v1 PASS" in out
        assert out.strip().splitlines()[-1] == "RESULT VALID -"

    def test_a_v2_record_file_validates(self, tmp_path):
        path = tmp_path / "record.json"
        path.write_text(json.dumps(source_record()), encoding="utf-8")
        code, out = run(["bridge-validate", str(path)])
        assert code == cli.EXIT_OK
        assert " v2 PASS" in out

    def test_a_mixed_list_dispatches_per_record(self, tmp_path):
        path = tmp_path / "records.json"
        path.write_text(json.dumps([v1_record(), source_record()]), encoding="utf-8")
        code, out = run(["bridge-validate", str(path)])
        assert code == cli.EXIT_OK
        assert " v1 PASS" in out and " v2 PASS" in out
        assert "2 record(s), 0 invalid" in out

    def test_an_unknown_version_fails_the_command(self, tmp_path):
        path = tmp_path / "record.json"
        path.write_text(json.dumps(v1_record(record_schema_version=3)), encoding="utf-8")
        code, out = run(["bridge-validate", str(path)])
        assert code == cli.EXIT_FAILED
        assert "FAILED:" in out
        assert out.strip().splitlines()[-1] == "RESULT INVALID -"

    def test_a_missing_path_is_a_usage_level_error(self, tmp_path):
        code, _ = run(["bridge-validate", str(tmp_path / "absent.json")])
        assert code == cli.EXIT_FAILED


class TestV1DirectoryValidation:
    def test_a_sealed_v1_candidate_reports_its_digest_and_heads(self, tmp_path):
        directory, manifest = v1_dir(tmp_path, [v1_record(), v1_record(confidence="LOW")])
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_OK
        assert manifest[bridge.V1_DIGEST_FIELD] in out
        assert "2 valid, 2 effective head(s)" in out

    def test_a_superseded_record_is_not_a_head(self, tmp_path):
        first = v1_record()
        second = v1_record(confidence="LOW", supersedes=first["record_id"])
        directory, _ = v1_dir(tmp_path, [first, second])
        _, out = run(["bridge-validate", str(directory)])
        assert "2 valid, 1 effective head(s)" in out

    def test_sidecars_are_not_read_as_records(self, tmp_path):
        directory, _ = v1_dir(tmp_path, [v1_record()], sidecars=("path-log-vllm.json",))
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_OK
        assert "1 valid" in out

    def test_a_tampered_record_byte_fails_the_command(self, tmp_path):
        directory, _ = v1_dir(tmp_path, [v1_record()])
        target = next(path for path in directory.glob("*.json") if path.name != "manifest.json")
        target.write_bytes(target.read_bytes() + b" ")
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_FAILED
        assert "does not match its manifest digest" in out

    def test_a_tampered_manifest_digest_fails_the_command(self, tmp_path):
        directory, manifest = v1_dir(tmp_path, [v1_record()])
        manifest[bridge.V1_DIGEST_FIELD] = "0" * 64
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_FAILED
        assert "does not reproduce" in out

    def test_an_extra_record_file_fails_the_command(self, tmp_path):
        directory, _ = v1_dir(tmp_path, [v1_record()])
        (directory / "99-extra.json").write_text(
            json.dumps(v1_record(confidence="LOW")), encoding="utf-8"
        )
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_FAILED
        assert "the manifest does not list" in out

    def test_a_directory_without_a_manifest_is_an_error(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        code, _ = run(["bridge-validate", str(empty)])
        assert code == cli.EXIT_FAILED


class TestV2PackageValidation:
    def test_a_sealed_v2_package_validates(self, tmp_path):
        directory, sealed = v2_dir(tmp_path, [source_record()])
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_OK
        assert sealed["manifest_digest"] in out
        assert "1 declared, all covered" in out

    def test_a_declared_v1_dependency_resolves(self, tmp_path):
        v1 = v1_record()
        source, _ = v1_dir(tmp_path, [v1])
        cover = coverage_record(covered_by=[v1["record_id"]], source_class="model_card")
        directory, _ = v2_dir(tmp_path, [cover], [descriptor_for(source)])
        code, out = run(["bridge-validate", str(directory), "--dependency", str(source)])
        assert code == cli.EXIT_OK
        assert "1 dependency manifest(s) resolved" in out

    def test_a_missing_dependency_flag_fails_the_command(self, tmp_path):
        v1 = v1_record()
        source, _ = v1_dir(tmp_path, [v1])
        cover = coverage_record(covered_by=[v1["record_id"]], source_class="model_card")
        directory, _ = v2_dir(tmp_path, [cover], [descriptor_for(source)])
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_FAILED
        assert "neither a local record nor reachable" in out

    def test_a_v2_directory_is_refused_as_a_dependency(self, tmp_path):
        # A v2 dependency would have to be resealed against its own closure to be
        # trustworthy; this slice refuses it rather than project it unverified.
        source, _ = v2_dir(tmp_path, [source_record()], name="dep")
        directory, _ = v2_dir(tmp_path, [source_record(excerpt="other")], name="pkg")
        code, out = run(["bridge-validate", str(directory), "--dependency", str(source)])
        assert code == cli.EXIT_FAILED
        assert "SEALED v1 manifest only" in out

    def test_a_tampered_dependency_byte_fails_the_command(self, tmp_path):
        v1 = v1_record()
        source, _ = v1_dir(tmp_path, [v1])
        cover = coverage_record(covered_by=[v1["record_id"]], source_class="model_card")
        directory, _ = v2_dir(tmp_path, [cover], [descriptor_for(source)])
        target = next(path for path in source.glob("*.json") if path.name != "manifest.json")
        target.write_bytes(target.read_bytes() + b" ")
        code, out = run(["bridge-validate", str(directory), "--dependency", str(source)])
        assert code == cli.EXIT_FAILED
        assert "does not match its manifest digest" in out

    def test_a_tampered_v2_record_fails_the_command(self, tmp_path):
        directory, _ = v2_dir(tmp_path, [source_record()])
        target = next(path for path in directory.glob("*.json") if path.name != "manifest.json")
        record = json.loads(target.read_text(encoding="utf-8"))
        record["confidence"] = "LOW"
        target.write_text(json.dumps(record), encoding="utf-8")
        code, out = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_FAILED
        assert "record_id does not reproduce" in out


class TestReadOnly:
    """The command validates evidence; it must never rewrite, move or normalize it."""

    def test_validating_a_v1_candidate_leaves_every_byte_untouched(self, tmp_path):
        directory, _ = v1_dir(tmp_path, [v1_record(), v1_record(confidence="LOW")],
                              sidecars=("path-log-vllm.json",))
        before = tree_digests(directory)
        code, _ = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_OK
        assert tree_digests(directory) == before

    def test_a_failing_run_leaves_every_byte_untouched(self, tmp_path):
        directory, manifest = v1_dir(tmp_path, [v1_record()])
        manifest[bridge.V1_DIGEST_FIELD] = "0" * 64
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        before = tree_digests(directory)
        code, _ = run(["bridge-validate", str(directory)])
        assert code == cli.EXIT_FAILED
        assert tree_digests(directory) == before

    def test_validating_a_v2_package_leaves_the_v1_dependency_untouched(self, tmp_path):
        v1 = v1_record()
        source, _ = v1_dir(tmp_path, [v1])
        cover = coverage_record(covered_by=[v1["record_id"]], source_class="model_card")
        directory, _ = v2_dir(tmp_path, [cover], [descriptor_for(source)])
        before_v1 = tree_digests(source)
        before_v2 = tree_digests(directory)
        code, _ = run(["bridge-validate", str(directory), "--dependency", str(source)])
        assert code == cli.EXIT_OK
        assert tree_digests(source) == before_v1
        assert tree_digests(directory) == before_v2

    def test_no_evidence_root_is_required(self, tmp_path, monkeypatch):
        # Validation reads a caller-named path, so it must not touch the configured root.
        def fail(*args, **kwargs):
            raise AssertionError("bridge-validate must not resolve the evidence root")

        monkeypatch.setattr(cli, "resolve_root", fail)
        directory, _ = v1_dir(tmp_path, [v1_record()])
        assert run(["bridge-validate", str(directory)])[0] == cli.EXIT_OK


class TestCommandSurface:
    def test_the_command_is_registered(self):
        parser = cli.build_parser()
        actions = [action for action in parser._actions if action.dest == "command"]
        assert "bridge-validate" in actions[0].choices

    def test_the_dependency_flag_repeats(self, tmp_path):
        parser = cli.build_parser()
        args = parser.parse_args(["bridge-validate", "p", "--dependency", "a", "--dependency", "b"])
        assert args.dependency == ["a", "b"]

    def test_the_dependency_flag_defaults_to_empty(self):
        parser = cli.build_parser()
        assert parser.parse_args(["bridge-validate", "p"]).dependency == []

    def test_an_unknown_flag_is_a_usage_error(self):
        with pytest.raises(SystemExit) as excinfo:
            cli.build_parser().parse_args(["bridge-validate", "p", "--rewrite"])
        assert excinfo.value.code == cli.EXIT_USAGE
