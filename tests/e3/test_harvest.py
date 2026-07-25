import json

import pytest

from Gepetto.E3.llmac import cli, harvest
from Gepetto.E3.llmac.harvest import HarvestValidationError

DROP = object()

REVISION = "b5f38c021d5e9ac761943255d7fc07c65adace8e"

BASE = {
    "record_schema_version": 1,
    "applicability": {
        "model": "nvidia/Gemma-4-31B-IT-NVFP4",
        "runtime": "vllm",
        "platform": "dgx-spark",
    },
    "source_class": "model_card",
    "source_locator": {"repo_id": "nvidia/Gemma-4-31B-IT-NVFP4", "revision": REVISION},
    "source_digest": "sha256:11ee6c6c0b2a4d2f9b1c8e7a5d3f0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f",
    "retrieved_at": "2026-07-25T10:00:00Z",
    "status": "FOUND",
    "excerpt": "Recommended --gpu-memory-utilization is 0.9 for this checkpoint.",
    "target": "kv_budget",
    "parameter_provenance": "GUIDANCE_FACT",
    "confidence": "high",
    "authority": "publisher",
    "supersedes": None,
}


def make(**overrides):
    """A valid record unless an override breaks it; record_id is sealed last."""
    record = {key: value for key, value in BASE.items()}
    record.update(overrides)
    record = {key: value for key, value in record.items() if value is not DROP}
    if "record_id" not in overrides:
        record["record_id"] = harvest.compute_record_id(record)
    return record


def absent_verified(**overrides):
    return make(**{
        "status": "ABSENT_VERIFIED",
        "excerpt": DROP,
        "search_scope": "model card README + config.json, full text",
        **overrides,
    })


def not_applicable(**overrides):
    return make(**{
        "status": "NOT_APPLICABLE",
        "excerpt": DROP,
        "reason": "Gemma-4 is not supported on this runtime (W2)",
        **overrides,
    })


def derived(**overrides):
    return make(**{
        "parameter_provenance": "DERIVED_CONSTRAINT",
        "derivation_rule": "kv_budget = min(vendor_ceiling, physical_max)",
        "rule_version": "v1",
        **overrides,
    })


class TestTheBaselineRecordIsValid:
    @pytest.mark.parametrize("factory", [make, absent_verified, not_applicable, derived])
    def test_each_status_and_provenance_shape_validates(self, factory):
        record = factory()
        assert harvest.validate_record(record) is record

    def test_the_validator_returns_the_record_unchanged(self):
        record = make()
        before = json.dumps(record, sort_keys=True)
        harvest.validate_record(record)
        assert json.dumps(record, sort_keys=True) == before


class TestRule1ConditionalRequirements:
    """Validator rule 1: excerpt / search_scope / derivation_rule are required-iff."""

    def test_found_without_an_excerpt_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'excerpt'"):
            harvest.validate_record(make(excerpt=DROP))

    def test_absent_verified_without_a_search_scope_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'search_scope'"):
            harvest.validate_record(absent_verified(search_scope=DROP))

    def test_derived_constraint_without_a_derivation_rule_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'derivation_rule'"):
            harvest.validate_record(derived(derivation_rule=DROP))

    def test_derived_constraint_without_a_rule_version_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'rule_version'"):
            harvest.validate_record(derived(rule_version=DROP))

    def test_an_excerpt_on_an_absent_verified_record_is_rejected(self):
        # "iff", not "if": a verbatim excerpt cannot exist for something proven absent.
        with pytest.raises(HarvestValidationError, match="'excerpt' is not permitted"):
            harvest.validate_record(absent_verified(excerpt="something"))

    def test_a_search_scope_on_a_found_record_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="'search_scope' is not permitted"):
            harvest.validate_record(make(search_scope="everywhere"))

    def test_a_derivation_rule_without_derived_constraint_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="'derivation_rule' is not permitted"):
            harvest.validate_record(make(derivation_rule="x", rule_version="v1"))

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_conditional_does_not_satisfy_the_requirement(self, blank):
        with pytest.raises(HarvestValidationError, match="excerpt"):
            harvest.validate_record(make(excerpt=blank))


class TestRule2RuntimeAll:
    """Validator rule 2: runtime=ALL is legal and means reusable across runtime columns."""

    def test_runtime_all_is_legal(self):
        record = make(applicability={**BASE["applicability"], "runtime": harvest.RUNTIME_ALL})
        assert harvest.validate_record(record)["applicability"]["runtime"] == "ALL"

    @pytest.mark.parametrize("runtime", ["vllm", "sglang", "trtllm"])
    def test_a_named_runtime_binds_the_record_to_that_column(self, runtime):
        record = make(applicability={**BASE["applicability"], "runtime": runtime})
        assert harvest.validate_record(record)["applicability"]["runtime"] == runtime

    def test_all_and_a_named_runtime_are_different_records(self):
        bound = make(applicability={**BASE["applicability"], "runtime": "vllm"})
        reusable = make(applicability={**BASE["applicability"], "runtime": harvest.RUNTIME_ALL})
        assert bound["record_id"] != reusable["record_id"]

    @pytest.mark.parametrize("field", ["model", "runtime", "platform"])
    def test_every_applicability_axis_is_required(self, field):
        block = {k: v for k, v in BASE["applicability"].items() if k != field}
        with pytest.raises(HarvestValidationError, match="applicability missing"):
            harvest.validate_record(make(applicability=block))

    def test_an_unknown_applicability_axis_is_rejected(self):
        block = {**BASE["applicability"], "gpu": "GB10"}
        with pytest.raises(HarvestValidationError, match="applicability has unknown"):
            harvest.validate_record(make(applicability=block))


class TestRule3NotApplicableIsFirstClass:
    """Validator rule 3: NOT_APPLICABLE states unsupported-ness; it is not a gap."""

    def test_not_applicable_is_a_valid_status(self):
        assert harvest.validate_record(not_applicable())["status"] == "NOT_APPLICABLE"

    def test_it_requires_a_reason(self):
        with pytest.raises(HarvestValidationError, match="requires 'reason'"):
            harvest.validate_record(not_applicable(reason=DROP))

    def test_it_forbids_an_excerpt(self):
        with pytest.raises(HarvestValidationError, match="'excerpt' is not permitted"):
            harvest.validate_record(not_applicable(excerpt="quoted text"))

    def test_a_reason_is_not_permitted_on_the_other_statuses(self):
        with pytest.raises(HarvestValidationError, match="'reason' is not permitted"):
            harvest.validate_record(make(reason="because"))

    def test_the_w2_case_records_cleanly_on_both_unsupported_runtimes(self):
        # W2 marks Gemma-4 unsupported on TRT and SGLang; each is its own stated record.
        for runtime in ("trtllm", "sglang"):
            record = not_applicable(
                applicability={**BASE["applicability"], "runtime": runtime}
            )
            assert harvest.validate_record(record)["status"] == "NOT_APPLICABLE"


class TestRule4Determinism:
    """Validator rule 4: same content -> same record_id, key order irrelevant."""

    def test_the_same_content_yields_the_same_id(self):
        assert harvest.compute_record_id(make()) == harvest.compute_record_id(make())

    def test_key_order_does_not_change_the_id(self):
        record = make()
        shuffled = {key: record[key] for key in reversed(list(record))}
        assert harvest.compute_record_id(shuffled) == harvest.compute_record_id(record)
        assert harvest.validate_record(shuffled)

    def test_nested_key_order_does_not_change_the_id(self):
        record = make()
        flipped = dict(record)
        flipped["applicability"] = {
            key: record["applicability"][key] for key in reversed(list(record["applicability"]))
        }
        assert harvest.compute_record_id(flipped) == harvest.compute_record_id(record)

    def test_a_content_change_changes_the_id(self):
        assert harvest.compute_record_id(make(target="context_cap")) != harvest.compute_record_id(make())

    def test_the_id_does_not_commit_to_itself(self):
        record = make()
        assert harvest.RECORD_ID_FIELD not in harvest.content_of(record)

    def test_a_stated_id_that_does_not_reproduce_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="does not reproduce"):
            harvest.validate_record(make(record_id="0" * 64))

    def test_editing_a_field_without_resealing_the_id_is_caught(self):
        tampered = make()
        tampered["confidence"] = "low"
        with pytest.raises(HarvestValidationError, match="does not reproduce"):
            harvest.validate_record(tampered)


class TestRule5UnknownFieldsAreRejected:
    """Validator rule 5: a typo must not silently become a new field."""

    def test_an_unknown_field_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="unknown field\\(s\\): notes"):
            harvest.validate_record(make(notes="freeform"))

    def test_a_misspelled_known_field_is_rejected_rather_than_absorbed(self):
        record = make(excerpt=DROP, exerpt="typo")
        with pytest.raises(HarvestValidationError, match="unknown field\\(s\\): exerpt"):
            harvest.validate_record(record)

    @pytest.mark.parametrize("field", sorted(harvest.REQUIRED_FIELDS))
    def test_every_required_field_is_actually_required(self, field):
        if field == harvest.RECORD_ID_FIELD:
            record = {k: v for k, v in make().items() if k != field}
        else:
            record = make(**{field: DROP})
        with pytest.raises(HarvestValidationError):
            harvest.validate_record(record)


class TestRule6Supersedes:
    """Validator rule 6: supersedes may only point at an existing record_id."""

    def test_null_supersedes_is_the_normal_case(self):
        assert harvest.validate_record(make())["supersedes"] is None

    def test_a_resolvable_pointer_passes(self):
        original = make()
        replacement = make(confidence="medium", supersedes=original["record_id"])
        verdicts = harvest.validate_corpus([original, replacement])
        assert [v.ok for v in verdicts] == [True, True]

    def test_a_dangling_pointer_fails(self):
        orphan = make(supersedes="a" * 64)
        verdicts = harvest.validate_corpus([orphan])
        assert verdicts[0].ok is False
        assert "not a record_id in this corpus" in verdicts[0].reason

    def test_the_superseded_record_is_not_edited_in_place(self):
        original = make()
        before = dict(original)
        replacement = make(confidence="medium", supersedes=original["record_id"])
        harvest.validate_corpus([original, replacement])
        assert original == before
        assert replacement["record_id"] != original["record_id"]

    def test_a_duplicate_record_id_is_rejected(self):
        record = make()
        verdicts = harvest.validate_corpus([record, dict(record)])
        assert verdicts[0].ok is True
        assert verdicts[1].ok is False
        assert "duplicate record_id" in verdicts[1].reason

    def test_order_does_not_matter_for_resolution(self):
        original = make()
        replacement = make(confidence="medium", supersedes=original["record_id"])
        verdicts = harvest.validate_corpus([replacement, original])
        assert all(v.ok for v in verdicts)


class TestTheClosedVocabularies:
    @pytest.mark.parametrize("source_class", list(harvest.SOURCE_CLASSES))
    def test_each_mandatory_source_class_is_accepted(self, source_class):
        assert harvest.validate_record(make(source_class=source_class))

    def test_the_four_mandatory_classes_are_exactly_these(self):
        assert harvest.SOURCE_CLASSES == (
            "model_card",
            "vendor_playbook",
            "container_docs",
            "known_issues",
        )

    def test_an_unlisted_source_class_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="source_class must be one of"):
            harvest.validate_record(make(source_class="blog_post"))

    @pytest.mark.parametrize("provenance", list(harvest.PARAMETER_PROVENANCES))
    def test_each_parameter_provenance_is_accepted(self, provenance):
        factory = derived if provenance == harvest.PROVENANCE_DERIVED else make
        assert harvest.validate_record(factory(parameter_provenance=provenance))

    def test_an_unlisted_parameter_provenance_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="parameter_provenance must be one of"):
            harvest.validate_record(make(parameter_provenance="VIBES"))

    def test_an_unlisted_status_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="status must be one of"):
            harvest.validate_record(make(status="MAYBE"))

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_only_schema_version_one_is_supported(self, version):
        with pytest.raises(HarvestValidationError, match="record_schema_version"):
            harvest.validate_record(make(record_schema_version=version))


class TestTheSourceLocatorIsImmutable:
    VARIANTS = [
        {"repo_id": "nvidia/Gemma-4-31B-IT-NVFP4", "revision": REVISION},
        {"image_digest": "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"},
        {"url": "https://example.invalid/notes", "retrieved_at": "2026-07-25T10:00:00Z"},
    ]

    @pytest.mark.parametrize("locator", VARIANTS)
    def test_each_immutable_variant_is_accepted(self, locator):
        assert harvest.validate_record(make(source_locator=locator))

    def test_a_bare_url_without_a_retrieval_moment_is_rejected(self):
        # A URL alone is not immutable; the retrieval moment is what pins it.
        with pytest.raises(HarvestValidationError, match="exactly one immutable variant"):
            harvest.validate_record(make(source_locator={"url": "https://example.invalid/x"}))

    def test_a_repo_without_a_revision_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="exactly one immutable variant"):
            harvest.validate_record(make(source_locator={"repo_id": "nvidia/x"}))

    def test_a_mixed_variant_is_ambiguous_and_rejected(self):
        mixed = {"repo_id": "nvidia/x", "revision": REVISION, "image_digest": "sha256:aa"}
        with pytest.raises(HarvestValidationError, match="exactly one immutable variant"):
            harvest.validate_record(make(source_locator=mixed))

    def test_an_empty_locator_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="source_locator"):
            harvest.validate_record(make(source_locator={}))


class TestItReusesTheOneCanonicalizer:
    def test_the_record_id_is_the_identity_modules_digest(self):
        from Gepetto.E3.llmac import identity

        record = make()
        assert record["record_id"] == identity.sha256_id(harvest.content_of(record))

    def test_the_id_is_a_valid_gate_identifier(self):
        from Gepetto.E3.llmac import identity

        assert identity.validate_id(make()["record_id"])

    def test_a_non_canonicalizable_value_is_refused_by_the_shared_checker(self):
        from Gepetto.E3.llmac.identity import CanonicalizationError

        with pytest.raises(CanonicalizationError):
            harvest.compute_record_id({"target": {"a", "b"}})


class TestNonRecords:
    @pytest.mark.parametrize("value", [None, [], "record", 7])
    def test_a_non_mapping_is_a_typed_failure(self, value):
        with pytest.raises(HarvestValidationError, match="must be a mapping"):
            harvest.validate_record(value)

    @pytest.mark.parametrize("value", [None, [], "record", 7])
    def test_verdict_for_never_raises(self, value):
        verdict = harvest.verdict_for(value)
        assert verdict.ok is False
        assert verdict.record_id == "-"

    def test_an_empty_corpus_is_vacuously_valid(self):
        assert harvest.validate_corpus([]) == []


class TestHarvestValidateCli:
    def write(self, path, name, payload):
        target = path / name
        target.write_text(json.dumps(payload), encoding="utf-8")
        return target

    def run(self, capsys, *argv):
        code = cli.main(list(argv))
        return code, capsys.readouterr().out

    def test_a_valid_file_exits_zero_and_reports_pass(self, tmp_path, capsys):
        record = make()
        self.write(tmp_path, "one.json", record)
        code, out = self.run(capsys, "harvest-validate", str(tmp_path / "one.json"))
        assert code == cli.EXIT_OK
        assert record["record_id"] in out
        assert "FOUND" in out and "PASS" in out

    def test_an_invalid_record_exits_non_zero_with_a_reason(self, tmp_path, capsys):
        self.write(tmp_path, "bad.json", make(notes="typo"))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path / "bad.json"))
        assert code != cli.EXIT_OK
        assert "FAIL" in out
        assert "unknown field" in out

    def test_a_directory_is_accepted_and_every_record_gets_a_line(self, tmp_path, capsys):
        self.write(tmp_path, "a.json", make())
        self.write(tmp_path, "b.json", absent_verified())
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
        assert out.count("PASS") == 2
        assert "2 record(s), 0 invalid" in out

    def test_one_bad_record_in_a_directory_fails_the_whole_run(self, tmp_path, capsys):
        self.write(tmp_path, "good.json", make())
        self.write(tmp_path, "bad.json", make(status="MAYBE"))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code != cli.EXIT_OK
        assert "1 invalid" in out

    def test_a_file_may_carry_a_list_of_records(self, tmp_path, capsys):
        original = make()
        replacement = make(confidence="medium", supersedes=original["record_id"])
        self.write(tmp_path, "pack.json", [original, replacement])
        code, out = self.run(capsys, "harvest-validate", str(tmp_path / "pack.json"))
        assert code == cli.EXIT_OK
        assert "2 record(s), 0 invalid" in out

    def test_supersession_resolves_across_files_in_a_directory(self, tmp_path, capsys):
        original = make()
        self.write(tmp_path, "1-original.json", original)
        self.write(tmp_path, "2-replacement.json", make(confidence="medium", supersedes=original["record_id"]))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK, out

    def test_an_empty_directory_is_reported_not_crashed(self, tmp_path, capsys):
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
        assert "no harvest records found" in out

    def test_a_missing_path_is_a_clean_failure(self, tmp_path, capsys):
        code, _ = self.run(capsys, "harvest-validate", str(tmp_path / "nope.json"))
        assert code == cli.EXIT_FAILED

    def test_malformed_json_is_a_clean_failure_not_a_traceback(self, tmp_path, capsys):
        (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
        code, _ = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_FAILED

    def test_validation_writes_nothing(self, tmp_path, capsys):
        record = make()
        target = self.write(tmp_path, "one.json", record)
        before = {p: p.read_bytes() for p in tmp_path.rglob("*")}
        self.run(capsys, "harvest-validate", str(tmp_path))
        after = {p: p.read_bytes() for p in tmp_path.rglob("*")}
        assert after == before
        assert list(after) == [target]

    def test_it_does_not_need_an_evidence_root(self, tmp_path, capsys, monkeypatch):
        # Read-only validation must not create the evidence layout, nor depend on config.
        def explode(*args, **kwargs):
            raise AssertionError("harvest-validate must not resolve the evidence root")

        monkeypatch.setattr(cli, "resolve_root", explode)
        self.write(tmp_path, "one.json", make())
        code, _ = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
