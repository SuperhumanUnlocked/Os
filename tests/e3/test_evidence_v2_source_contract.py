# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Evidence v2 Source Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.EvidenceV2SourceTests"
# FilePath: "tests/e3/test_evidence_v2_source_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the Evidence Record v2 source side: locators, spans, captures,
#   structured search, boundary semantics, source-version rules and path safety.
# Version: "0.1.0"
# DocID: "bba06a4a7682c9afb7212809d2314436c4b1d6a134a916ef035fa210bad1e2ea"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.EvidenceV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts.evidence_v2 import EvidenceContractError

from .evidence_v2_test_support import (
    DROP,
    REVISION,
    IMAGE_DIGEST,
    BARE_SHA,
    HF_LOCATOR,
    IMAGE_LOCATOR,
    URL_LOCATOR,
    GENERATED_LOCATOR,
    CAPTURE,
    SEARCH,
    source,
    scope_for,
)


class TestLocatorVariants:
    @pytest.mark.parametrize(
        "locator", [HF_LOCATOR, IMAGE_LOCATOR, URL_LOCATOR, GENERATED_LOCATOR], ids=lambda l: l["locator_type"]
    )
    def test_each_variant_is_accepted(self, locator):
        assert ev.validate_source_locator(copy.deepcopy(locator)) == locator["locator_type"]

    def test_the_discriminator_is_required(self):
        bare = {k: v for k, v in HF_LOCATOR.items() if k != "locator_type"}
        with pytest.raises(EvidenceContractError, match="missing required field: locator_type"):
            ev.validate_source_locator(bare)

    def test_an_unlisted_locator_type_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="locator_type must be one of"):
            ev.validate_source_locator({"locator_type": "url", "url": "https://x.invalid"})

    def test_a_foreign_key_names_its_owner(self):
        locator = {**HF_LOCATOR, "image_digest": IMAGE_DIGEST}
        with pytest.raises(EvidenceContractError, match="belongs to locator_type 'container_image'"):
            ev.validate_source_locator(locator)

    def test_an_unknown_locator_field_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="unknown field: 'branch'"):
            ev.validate_source_locator({**HF_LOCATOR, "branch": "main"})

    @pytest.mark.parametrize("revision", ["main", "refs/heads/main", REVISION.upper(), "b5f38c02", ""])
    def test_hf_repo_requires_an_immutable_revision(self, revision):
        with pytest.raises(EvidenceContractError, match="immutable 40-char commit sha"):
            ev.validate_source_locator({**HF_LOCATOR, "revision": revision})

    @pytest.mark.parametrize("repo", ["nvidia", "/name", "nvidia/", "two words/name", ""])
    def test_hf_repo_requires_an_owner_and_name(self, repo):
        with pytest.raises(EvidenceContractError, match="repo_id must be"):
            ev.validate_source_locator({**HF_LOCATOR, "repo_id": repo})

    @pytest.mark.parametrize("digest", [BARE_SHA, "sha256:short", "sha512:" + "a" * 64, ""])
    def test_container_image_requires_a_strict_digest(self, digest):
        with pytest.raises(EvidenceContractError, match="image_digest"):
            ev.validate_source_locator({**IMAGE_LOCATOR, "image_digest": digest})

    @pytest.mark.parametrize("kind", ev.SOURCE_VERSION_KINDS)
    def test_every_url_source_version_kind_is_accepted_with_its_own_shape(self, kind):
        # Per-kind value shapes are pinned in TestSourceVersionMeaning; this only proves
        # every declared kind is reachable.
        values = {
            "COMMIT": "a" * 40,
            "ETAG": 'W/"abc123"',
            "LAST_MODIFIED": "Fri, 25 Jul 2026 00:27:06 GMT",
            "ISSUE_UPDATED_AT": "2026-07-25T00:27:06Z",
            "CAPTURE_ONLY": "no publisher version",
        }
        locator = copy.deepcopy(URL_LOCATOR)
        locator["source_version"] = {"kind": kind, "value": values[kind]}
        assert ev.validate_source_locator(locator) == "url_capture"

    def test_url_capture_requires_a_source_version(self):
        locator = {k: v for k, v in URL_LOCATOR.items() if k != "source_version"}
        with pytest.raises(EvidenceContractError, match="missing required field\\(s\\): source_version"):
            ev.validate_source_locator(locator)

    @pytest.mark.parametrize("kind", ["commit", "COMMIT_SHA", "", None])
    def test_an_unknown_source_version_kind_is_rejected(self, kind):
        locator = copy.deepcopy(URL_LOCATOR)
        locator["source_version"] = {"kind": kind, "value": "x"}
        with pytest.raises(EvidenceContractError, match="source_version.kind must be one of"):
            ev.validate_source_locator(locator)

    @pytest.mark.parametrize("url", ["ftp://x.invalid", "not a url", "javascript:alert(1)", ""])
    def test_a_non_http_url_is_rejected(self, url):
        with pytest.raises(EvidenceContractError, match="must be an http"):
            ev.validate_source_locator({**URL_LOCATOR, "url": url})

    @pytest.mark.parametrize("stream", ev.OUTPUT_STREAMS)
    def test_generated_output_accepts_both_streams(self, stream):
        assert ev.validate_source_locator({**GENERATED_LOCATOR, "stream": stream}) == "generated_output"

    @pytest.mark.parametrize("stream", ["STDOUT", "stdin", "both", ""])
    def test_an_unknown_stream_is_rejected(self, stream):
        with pytest.raises(EvidenceContractError, match="stream must be one of"):
            ev.validate_source_locator({**GENERATED_LOCATOR, "stream": stream})

    @pytest.mark.parametrize("argv", [[], "trtllm-serve --help", [""], ["ok", 7], None])
    def test_generated_output_requires_a_non_empty_ordered_argv(self, argv):
        with pytest.raises(EvidenceContractError, match="argv"):
            ev.validate_source_locator({**GENERATED_LOCATOR, "argv": argv})

    def test_argv_order_is_preserved_and_never_executed(self):
        # argv is captured data; a shell-looking entry is stored verbatim, not run.
        locator = {**GENERATED_LOCATOR, "argv": ["sh", "-c", "echo hi; rm -rf /"]}
        assert ev.validate_source_locator(locator) == "generated_output"
        assert locator["argv"][2] == "echo hi; rm -rf /"

    def test_generated_output_is_reproducibly_locatable(self):
        # Producer digest plus exact argv plus stream identifies the output uniquely.
        one = source(source_locator=copy.deepcopy(GENERATED_LOCATOR))
        other_argv = {**copy.deepcopy(GENERATED_LOCATOR), "argv": ["trtllm-serve", "--help"]}
        two = source(source_locator=other_argv)
        assert one["record_id"] != two["record_id"]


class TestSpans:
    def test_lines_accepts_a_valid_range(self):
        assert ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": "LINES", "start": 1, "end": 5}})

    def test_lines_accepts_a_single_line(self):
        assert ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": "LINES", "start": 7, "end": 7}})

    @pytest.mark.parametrize(
        "span",
        [
            {"kind": "LINES", "start": 5, "end": 1},
            {"kind": "LINES", "start": 0, "end": 5},
            {"kind": "LINES", "start": -1, "end": 5},
            {"kind": "LINES", "start": 1},
            {"kind": "LINES", "start": True, "end": 5},
            {"kind": "LINES", "start": 1, "end": 5, "value": "x"},
        ],
    )
    def test_a_malformed_line_span_is_rejected(self, span):
        with pytest.raises(EvidenceContractError):
            ev.validate_source_locator({**HF_LOCATOR, "span": span})

    def test_text_anchor_requires_a_non_empty_value(self):
        assert ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": "TEXT_ANCHOR", "value": "## Usage"}})
        with pytest.raises(EvidenceContractError, match="span.value"):
            ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": "TEXT_ANCHOR", "value": "  "}})

    def test_json_pointer_must_start_with_a_slash(self):
        assert ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": "JSON_POINTER", "value": "/quant/algo"}})
        with pytest.raises(EvidenceContractError, match="must start with '/'"):
            ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": "JSON_POINTER", "value": "quant/algo"}})

    def test_a_non_line_span_forbids_start_and_end(self):
        with pytest.raises(EvidenceContractError, match="forbids field: start"):
            ev.validate_source_locator(
                {**HF_LOCATOR, "span": {"kind": "TEXT_ANCHOR", "value": "x", "start": 1}}
            )

    @pytest.mark.parametrize("kind", ["lines", "OFFSET", "", None])
    def test_an_unknown_span_kind_is_rejected(self, kind):
        with pytest.raises(EvidenceContractError, match="span.kind must be one of"):
            ev.validate_source_locator({**HF_LOCATOR, "span": {"kind": kind, "value": "x"}})

    def test_a_span_is_optional_on_every_variant(self):
        for locator in (HF_LOCATOR, IMAGE_LOCATOR, URL_LOCATOR, GENERATED_LOCATOR):
            assert ev.validate_source_locator(copy.deepcopy(locator))


class TestSourceCapture:
    def test_a_valid_capture_is_accepted(self):
        assert ev.validate_source_capture(copy.deepcopy(CAPTURE))

    @pytest.mark.parametrize("sha", [IMAGE_DIGEST, BARE_SHA.upper(), "abc", "g" * 64, 7])
    def test_the_digest_is_bare_lowercase_64_hex(self, sha):
        with pytest.raises(EvidenceContractError, match="sha256 must be bare lowercase 64-hex"):
            ev.validate_source_capture({**CAPTURE, "sha256": sha})

    def test_a_zero_byte_capture_is_legal(self):
        assert ev.validate_source_capture({**CAPTURE, "byte_length": 0})

    @pytest.mark.parametrize("length", [-1, 1.0, True, "7387", None])
    def test_a_negative_or_non_int_byte_length_is_rejected(self, length):
        with pytest.raises(EvidenceContractError, match="byte_length"):
            ev.validate_source_capture({**CAPTURE, "byte_length": length})

    @pytest.mark.parametrize("media", ["text/markdown", "application/json", "text/plain"])
    def test_a_mime_media_type_is_accepted(self, media):
        assert ev.validate_source_capture({**CAPTURE, "media_type": media})

    @pytest.mark.parametrize("media", ["markdown", "text/", "/markdown", "text markdown", "TEXT/MARKDOWN", ""])
    def test_a_non_mime_media_type_is_rejected(self, media):
        with pytest.raises(EvidenceContractError, match="media_type"):
            ev.validate_source_capture({**CAPTURE, "media_type": media})

    @pytest.mark.parametrize(
        "stamp",
        [
            "2026-07-26T09:20:01",          # no zone
            "2026-07-26T09:20:01+00:00",    # offset instead of Z
            "2026-07-26T09:20:01.123Z",     # sub-second precision
            "2026-07-26 09:20:01Z",         # space separator
            "2026-13-01T00:00:00Z",         # impossible month
            "2026-02-30T00:00:00Z",         # impossible day
            "",
            None,
        ],
    )
    def test_a_non_utc_second_precision_timestamp_is_rejected(self, stamp):
        with pytest.raises(EvidenceContractError, match="captured_at"):
            ev.validate_source_capture({**CAPTURE, "captured_at": stamp})

    @pytest.mark.parametrize(
        "ref",
        [
            "/absolute/path.md",
            "D:/Lab.evidence/x.md",
            "C:\\Lab.evidence\\x.md",
            "harvest\\bl-052\\x.md",
            "../escape.md",
            "harvest/../escape.md",
            "harvest/./x.md",
            "harvest//x.md",
            "",
            "   ",
        ],
    )
    def test_an_unsafe_raw_artifact_ref_is_rejected(self, ref):
        with pytest.raises(EvidenceContractError, match="raw_artifact_ref"):
            ev.validate_source_capture({**CAPTURE, "raw_artifact_ref": ref})

    def test_a_safe_relative_ref_is_accepted(self):
        assert ev.validate_raw_artifact_ref("harvest/bl-052-w5/gemma-4-31b/01-record.json")

    def test_an_unknown_capture_field_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="source_capture has unknown field"):
            ev.validate_source_capture({**CAPTURE, "encoding": "utf-8"})

    @pytest.mark.parametrize("missing", ev.CAPTURE_FIELDS)
    def test_every_capture_field_is_required(self, missing):
        block = {k: v for k, v in CAPTURE.items() if k != missing}
        with pytest.raises(EvidenceContractError, match="missing required field"):
            ev.validate_source_capture(block)


class TestSearchScope:
    def test_a_structured_search_is_accepted(self):
        assert ev.validate_search_scope(copy.deepcopy(SEARCH))

    def test_free_text_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="must be a mapping"):
            ev.validate_search_scope("searched the tracker")

    @pytest.mark.parametrize("method", ["grep", "EXACT GREP", "", None])
    def test_an_unknown_method_is_rejected(self, method):
        with pytest.raises(EvidenceContractError, match="search_scope.method must be one of"):
            ev.validate_search_scope({**SEARCH, "method": method})

    @pytest.mark.parametrize("boundary", ["NVIDIA/TensorRT-LLM", {"kind": "GITHUB_ISSUES"}, {"value": "x"}, None])
    def test_a_malformed_boundary_is_rejected(self, boundary):
        with pytest.raises(EvidenceContractError, match="boundary"):
            ev.validate_search_scope({**SEARCH, "boundary": boundary})

    @pytest.mark.parametrize("queries", [[], "one query", [""], ["ok", 7], None])
    def test_queries_must_be_a_non_empty_ordered_list_of_strings(self, queries):
        with pytest.raises(EvidenceContractError, match="queries"):
            ev.validate_search_scope({**SEARCH, "queries": queries})

    def test_query_order_is_preserved(self):
        ordered = ["first", "second"]
        assert ev.validate_search_scope({**SEARCH, "queries": ordered})["queries"] == ordered

    @pytest.mark.parametrize("fields", [["title", "title"], [], ["two words"], None])
    def test_searched_fields_must_be_unique_tokens(self, fields):
        with pytest.raises(EvidenceContractError, match="searched_fields"):
            ev.validate_search_scope({**SEARCH, "searched_fields": fields})

    def test_inspected_may_equal_candidate(self):
        assert ev.validate_search_scope({**SEARCH, "candidate_hit_count": 6, "inspected_hit_count": 6})

    def test_inspected_may_be_fewer_than_candidate(self):
        assert ev.validate_search_scope({**SEARCH, "candidate_hit_count": 209, "inspected_hit_count": 20})

    def test_inspected_may_not_exceed_candidate(self):
        with pytest.raises(EvidenceContractError, match="exceeds candidate_hit_count"):
            ev.validate_search_scope({**SEARCH, "candidate_hit_count": 6, "inspected_hit_count": 7})

    @pytest.mark.parametrize("field", ["candidate_hit_count", "inspected_hit_count"])
    def test_a_negative_count_is_rejected(self, field):
        with pytest.raises(EvidenceContractError, match="must not be negative"):
            ev.validate_search_scope({**SEARCH, field: -1})

    @pytest.mark.parametrize("field", ["candidate_hit_count", "inspected_hit_count"])
    def test_a_non_int_count_is_rejected(self, field):
        with pytest.raises(EvidenceContractError, match="must be an int"):
            ev.validate_search_scope({**SEARCH, field: True})

    def test_a_zero_hit_search_is_legal(self):
        assert ev.validate_search_scope({**SEARCH, "candidate_hit_count": 0, "inspected_hit_count": 0})

    def test_exclusions_are_optional(self):
        assert "exclusions" not in ev.validate_search_scope(copy.deepcopy(SEARCH))

    def test_exclusions_must_be_unique_and_non_empty(self):
        assert ev.validate_search_scope({**SEARCH, "exclusions": ["vendored cutlass"]})
        with pytest.raises(EvidenceContractError, match="exclusions"):
            ev.validate_search_scope({**SEARCH, "exclusions": ["dup", "dup"]})
        with pytest.raises(EvidenceContractError, match="exclusions"):
            ev.validate_search_scope({**SEARCH, "exclusions": [""]})

    @pytest.mark.parametrize("stamp", ["2026-07-26", "2026-07-26T11:05:00+00:00", "yesterday", None])
    def test_searched_at_must_be_utc_second_precision(self, stamp):
        with pytest.raises(EvidenceContractError, match="searched_at"):
            ev.validate_search_scope({**SEARCH, "searched_at": stamp})

    @pytest.mark.parametrize("missing", ev.SEARCH_REQUIRED)
    def test_every_non_optional_search_field_is_required(self, missing):
        block = {k: v for k, v in SEARCH.items() if k != missing}
        with pytest.raises(EvidenceContractError, match="missing required field"):
            ev.validate_search_scope(block)

    def test_an_unknown_search_field_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="search_scope has unknown field"):
            ev.validate_search_scope({**SEARCH, "notes": "freeform"})




class TestSearchBoundarySemantics:
    VALID_PAIRS = [
        ("REPOSITORY_SEARCH", "HF_REPO"),
        ("REPOSITORY_SEARCH", "GITHUB_REPOSITORY"),
        ("ISSUE_SEARCH", "GITHUB_ISSUES"),
        ("DOC_TREE_SCAN", "CONTAINER_IMAGE"),
        ("DOC_TREE_SCAN", "DOC_TREE"),
        ("INDEX_SCAN", "INDEX"),
    ] + [("EXACT_GREP", kind) for kind in ev.BOUNDARY_KINDS]

    INVALID_PAIRS = [
        ("ISSUE_SEARCH", "INDEX"),
        ("ISSUE_SEARCH", "HF_REPO"),
        ("ISSUE_SEARCH", "CONTAINER_IMAGE"),
        ("REPOSITORY_SEARCH", "GITHUB_ISSUES"),
        ("REPOSITORY_SEARCH", "INDEX"),
        ("REPOSITORY_SEARCH", "DOC_TREE"),
        ("DOC_TREE_SCAN", "GITHUB_ISSUES"),
        ("DOC_TREE_SCAN", "INDEX"),
        ("INDEX_SCAN", "DOC_TREE"),
        ("INDEX_SCAN", "GITHUB_REPOSITORY"),
    ]

    @pytest.mark.parametrize("method,kind", VALID_PAIRS, ids=lambda v: str(v))
    def test_a_compatible_pair_is_accepted(self, method, kind):
        assert ev.validate_search_scope(scope_for(method, kind))

    @pytest.mark.parametrize("method,kind", INVALID_PAIRS, ids=lambda v: str(v))
    def test_an_incompatible_pair_is_rejected(self, method, kind):
        with pytest.raises(EvidenceContractError, match="cannot search boundary kind"):
            ev.validate_search_scope(scope_for(method, kind))

    def test_the_work_orders_named_contradiction_is_rejected(self):
        with pytest.raises(EvidenceContractError, match="cannot search boundary kind"):
            ev.validate_search_scope(scope_for("ISSUE_SEARCH", "INDEX"))

    def test_exact_grep_reaches_every_declared_boundary(self):
        assert set(ev.BOUNDARY_KINDS_BY_METHOD["EXACT_GREP"]) == set(ev.BOUNDARY_KINDS)

    def test_every_method_declares_its_boundaries(self):
        assert set(ev.BOUNDARY_KINDS_BY_METHOD) == set(ev.SEARCH_METHODS)

    @pytest.mark.parametrize(
        "kind,bad",
        [
            ("HF_REPO", "nvidia/Gemma-4-31B-IT-NVFP4"),            # unpinned
            ("HF_REPO", "nvidia/Gemma-4-31B-IT-NVFP4@main"),       # mutable ref
            ("HF_REPO", "nvidia/Gemma@" + "A" * 40),               # uppercase hex
            ("GITHUB_REPOSITORY", "NVIDIA/TensorRT-LLM"),          # unpinned
            ("GITHUB_REPOSITORY", "NVIDIA@" + "a" * 40),           # no repo
            ("GITHUB_ISSUES", "NVIDIA"),                           # no owner/repo split
            ("GITHUB_ISSUES", "NVIDIA/TensorRT-LLM@" + "a" * 40),  # pinned where unpinned is meant
            ("GITHUB_ISSUES", "two words/repo"),
            ("CONTAINER_IMAGE", BARE_SHA),                         # missing sha256: prefix
            ("CONTAINER_IMAGE", "nvcr.io/nvidia/vllm:26.06-py3"),  # tag, not digest
            ("DOC_TREE", "/absolute/docs"),
            ("DOC_TREE", "../escape"),
            ("DOC_TREE", "docs\\windows"),
            ("INDEX", "D:/indexes/hash_index.json"),
            ("INDEX", "indexes/../escape.json"),
        ],
        ids=lambda v: str(v),
    )
    def test_a_boundary_value_must_match_its_kind(self, kind, bad):
        method = "EXACT_GREP"
        with pytest.raises(EvidenceContractError, match="search_scope.boundary.value"):
            ev.validate_search_scope(scope_for(method, kind, bad))

    @pytest.mark.parametrize("kind", ev.BOUNDARY_KINDS)
    def test_every_kind_has_a_valid_example(self, kind):
        assert ev.validate_search_scope(scope_for("EXACT_GREP", kind))

    @pytest.mark.parametrize("kind", ev.BOUNDARY_KINDS)
    def test_a_blank_boundary_value_is_rejected(self, kind):
        with pytest.raises(EvidenceContractError, match="search_scope.boundary.value"):
            ev.validate_search_scope(scope_for("EXACT_GREP", kind, "   "))

    def test_hit_counts_and_query_order_are_unchanged_by_the_boundary_rules(self):
        block = ev.validate_search_scope(
            {**scope_for("REPOSITORY_SEARCH", "HF_REPO"),
             "queries": ["first", "second"], "candidate_hit_count": 209, "inspected_hit_count": 20}
        )
        assert block["queries"] == ["first", "second"]
        assert block["inspected_hit_count"] == 20


class TestSourceVersionMeaning:
    def test_commit_requires_a_40_hex_sha(self):
        locator = {**URL_LOCATOR, "source_version": {"kind": "COMMIT", "value": "a" * 40}}
        assert ev.validate_source_locator(locator) == "url_capture"

    @pytest.mark.parametrize("value", ["x", "main", "A" * 40, "a" * 39, "a" * 64, BARE_SHA])
    def test_commit_rejects_anything_that_is_not_a_sha(self, value):
        locator = {**URL_LOCATOR, "source_version": {"kind": "COMMIT", "value": value}}
        with pytest.raises(EvidenceContractError, match="COMMIT must be a 40-char"):
            ev.validate_source_locator(locator)

    def test_issue_updated_at_requires_a_utc_timestamp(self):
        locator = {**URL_LOCATOR, "source_version": {"kind": "ISSUE_UPDATED_AT", "value": "2026-07-25T00:27:06Z"}}
        assert ev.validate_source_locator(locator) == "url_capture"

    @pytest.mark.parametrize(
        "value",
        ["x", "2026-07-25", "2026-07-25T00:27:06+00:00", "2026-07-25T00:27:06.5Z", "2026-02-30T00:00:00Z"],
    )
    def test_issue_updated_at_rejects_a_non_timestamp(self, value):
        locator = {**URL_LOCATOR, "source_version": {"kind": "ISSUE_UPDATED_AT", "value": value}}
        with pytest.raises(EvidenceContractError, match="ISSUE_UPDATED_AT"):
            ev.validate_source_locator(locator)

    @pytest.mark.parametrize("kind", ["ETAG", "LAST_MODIFIED", "CAPTURE_ONLY"])
    def test_the_free_form_kinds_accept_any_non_empty_string(self, kind):
        locator = {**URL_LOCATOR, "source_version": {"kind": kind, "value": 'W/"abc123"'}}
        assert ev.validate_source_locator(locator) == "url_capture"

    @pytest.mark.parametrize("kind", ["ETAG", "LAST_MODIFIED", "CAPTURE_ONLY"])
    def test_the_free_form_kinds_still_reject_blanks(self, kind):
        locator = {**URL_LOCATOR, "source_version": {"kind": kind, "value": "   "}}
        with pytest.raises(EvidenceContractError, match="source_version.value"):
            ev.validate_source_locator(locator)

    def test_capture_only_is_not_tied_to_capture_bytes_here(self):
        # Deliberately unlinked in this slice; it must validate on its own.
        locator = {**URL_LOCATOR, "source_version": {"kind": "CAPTURE_ONLY", "value": "no publisher version"}}
        assert ev.validate_source_locator(locator) == "url_capture"


class TestLocatorInternalPaths:
    @pytest.mark.parametrize(
        "path", ["README.md", "docs/source/index.rst", "_device-capture/trtllm-rc22/help.txt"]
    )
    def test_a_safe_relative_path_in_repo_is_accepted(self, path):
        assert ev.validate_source_locator({**HF_LOCATOR, "path_in_repo": path})

    @pytest.mark.parametrize(
        "path",
        [
            "/etc/passwd",
            "D:/Lab/secret.md",
            "C:\\Lab\\secret.md",
            "docs\\windows.md",
            "../escape.md",
            "docs/../escape.md",
            "docs/./x.md",
            "docs//x.md",
            "",
            "   ",
        ],
    )
    def test_an_unsafe_path_in_repo_is_rejected(self, path):
        with pytest.raises(EvidenceContractError, match="path_in_repo"):
            ev.validate_source_locator({**HF_LOCATOR, "path_in_repo": path})

    @pytest.mark.parametrize(
        "path", ["opt/vllm/vllm-src/docs/features/reasoning_outputs.md", "_meta/build.json"]
    )
    def test_a_safe_relative_path_in_image_is_accepted(self, path):
        assert ev.validate_source_locator({**IMAGE_LOCATOR, "path_in_image": path})

    @pytest.mark.parametrize(
        "path", ["/opt/vllm/docs.md", "C:\\opt\\x.md", "opt\\vllm.md", "../../escape", "opt/../escape", ""]
    )
    def test_an_unsafe_path_in_image_is_rejected(self, path):
        with pytest.raises(EvidenceContractError, match="path_in_image"):
            ev.validate_source_locator({**IMAGE_LOCATOR, "path_in_image": path})

    def test_the_locator_paths_keep_their_own_labels(self):
        # One shared grammar, but each caller still owns its own error surface.
        with pytest.raises(EvidenceContractError, match="source_locator.path_in_repo"):
            ev.validate_source_locator({**HF_LOCATOR, "path_in_repo": "../x"})
        with pytest.raises(EvidenceContractError, match="source_capture.raw_artifact_ref"):
            ev.validate_source_capture({**CAPTURE, "raw_artifact_ref": "../x"})




class TestContractMappingsAreImmutable:
    def test_authority_namespaces_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev.AUTHORITY_NAMESPACES_BY_KIND["PUBLISHER"] = ("github",)
        with pytest.raises(EvidenceContractError, match="requires an id namespace"):
            ev.validate_authority({"kind": "PUBLISHER", "id": "github:nvidia"})

    def test_a_new_authority_kind_cannot_be_injected(self):
        with pytest.raises(TypeError):
            ev.AUTHORITY_NAMESPACES_BY_KIND["ANONYMOUS"] = ("github",)
        with pytest.raises(EvidenceContractError, match="authority.kind must be one of"):
            ev.validate_authority({"kind": "ANONYMOUS", "id": "github:x"})

    def test_locator_variants_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev.LOCATOR_VARIANTS["ftp"] = {"required": (), "optional": ()}
        with pytest.raises(EvidenceContractError, match="locator_type must be one of"):
            ev.validate_source_locator({"locator_type": "ftp"})

    def test_a_nested_locator_shape_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev.LOCATOR_VARIANTS["hf_repo"]["required"] = ()
        with pytest.raises(TypeError):
            ev.LOCATOR_VARIANTS["hf_repo"]["optional"] = ("anything",)
        with pytest.raises(EvidenceContractError, match="missing required field\\(s\\): revision"):
            ev.validate_source_locator({"locator_type": "hf_repo", "repo_id": "nvidia/x"})

    def test_a_locator_variant_cannot_be_deleted(self):
        with pytest.raises(TypeError):
            del ev.LOCATOR_VARIANTS["hf_repo"]
        assert ev.validate_source_locator(copy.deepcopy(HF_LOCATOR)) == "hf_repo"

    def test_status_demands_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev._STATUS_DEMANDS["FOUND"] = ()
        with pytest.raises(EvidenceContractError, match="status=FOUND requires 'claim'"):
            ev.validate_record(source(claim=DROP))

    def test_the_variant_dispatch_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev._VARIANTS["SOURCE_ASSERTION"] = lambda block: None
        with pytest.raises(EvidenceContractError, match="unknown field\\(s\\): notes"):
            ev.validate_record(source(notes="freeform"))

    def test_a_new_variant_cannot_be_injected(self):
        with pytest.raises(TypeError):
            ev._VARIANTS["FREEFORM"] = lambda block: None
        with pytest.raises(EvidenceContractError, match="record_kind must be one of"):
            ev.validate_record(source(record_kind="FREEFORM"))

    def test_the_boundary_method_map_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev.BOUNDARY_KINDS_BY_METHOD["ISSUE_SEARCH"] = ev.BOUNDARY_KINDS
        with pytest.raises(EvidenceContractError, match="cannot search boundary kind"):
            ev.validate_search_scope(scope_for("ISSUE_SEARCH", "INDEX"))

    def test_the_locator_owner_map_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            ev._LOCATOR_OWNER["image_digest"] = "hf_repo"
        with pytest.raises(EvidenceContractError, match="belongs to locator_type 'container_image'"):
            ev.validate_source_locator({**HF_LOCATOR, "image_digest": IMAGE_DIGEST})
