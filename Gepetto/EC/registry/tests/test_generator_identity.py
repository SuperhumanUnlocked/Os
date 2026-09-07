# ---
# Header_Standard: "V1.4"
# Title: "Generator Release Identity Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_generator_identity.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   profile_bundle_id on ReleaseResult: determinism, sensitivity to a single
#   byte, agreement with the on-disk digest the bundle builder stamps, and the
#   empty-release digest.
# DocID: "reg-generator-identity-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""Identity of a generated profile release (BL-050 AP-4).

The generator reports the id before anything reaches disk; the bundle builder
recomputes it from the written directory. Both numbers must be the same one, or
nothing downstream can say which profile set is deployed.
"""
from __future__ import annotations

import pytest

import Gepetto.EC.registry.generator.vllm  # noqa: F401 - registers the emitter
from Gepetto.EC.device_agents.deploy.manifests import (
    compute_profile_bundle_id,
    content_id,
)
from Gepetto.EC.registry.generator import generate_client_release

from .test_generator_vllm import _row

# sha256 of empty input: the identity of a release with no artefacts.
EMPTY_DIGEST = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class TestProfileBundleId:

    def test_matches_the_written_release(self, tmp_path):
        """The reported id equals the digest of what actually landed on disk."""
        result = generate_client_release([_row()], tmp_path / "r")
        assert result.profile_bundle_id == compute_profile_bundle_id(tmp_path / "r")
        assert len(result.profile_bundle_id) == 64

    def test_two_runs_agree(self, tmp_path):
        one = generate_client_release([_row()], tmp_path / "a")
        two = generate_client_release([_row()], tmp_path / "b")
        assert one.profile_bundle_id == two.profile_bundle_id

    def test_one_changed_byte_moves_it(self, tmp_path):
        before = generate_client_release([_row()], tmp_path / "a")
        after = generate_client_release(
            [_row(served_model_name="bl052-qwen32b-x")], tmp_path / "b"
        )
        assert before.profile_bundle_id != after.profile_bundle_id

    def test_dry_run_reports_the_id_it_would_have_written(self, tmp_path):
        """A dry run must answer 'would this release change?' without writing —
        so it reports the same id the real run produces."""
        dry = generate_client_release([_row()], tmp_path / "r", dry_run=True)
        assert not (tmp_path / "r").exists()
        wet = generate_client_release([_row()], tmp_path / "r")
        assert dry.profile_bundle_id == wet.profile_bundle_id

    def test_empty_release_has_a_digest_not_a_null(self, tmp_path):
        result = generate_client_release([], tmp_path / "r")
        assert result.profile_bundle_id == EMPTY_DIGEST == content_id([])


class TestFraming:
    """The digest frames each element by length, so a path/content boundary
    cannot be moved by renaming a file."""

    def test_boundary_is_not_forgeable(self):
        assert content_id([("ab", b"c")]) != content_id([("a", b"bc")])

    def test_order_does_not_matter(self):
        pair = [("b.yaml", b"2"), ("a.yaml", b"1")]
        assert content_id(pair) == content_id(list(reversed(pair)))

    @pytest.mark.parametrize("entries", [[], [("a", b"")], [("", b"a")]])
    def test_degenerate_inputs_still_digest(self, entries):
        assert len(content_id(entries)) == 64
