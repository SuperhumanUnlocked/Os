# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Catalog Mechanism Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerCatalogTests"
# FilePath: "tests/e3/test_ledger_catalog.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Author-resolve round trips for entries and result schemas, immutability under a frozen
#   version, the four refusal codes, the authority scope-lock for SPECIFICATION_AUTHORIZED,
#   and the guarantee that a binding ref survives the handoff contract's reference charset.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-catalog-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Every refusal here is produced against a ledger that really holds the entry, so a passing
refusal test is a refusal and not an empty database.

The interop assertion matters more than it looks: a binding ref that `window_handoff_v1`
rejects is a ref no consumer can ever store, so the shape is checked against that contract's
own validator rather than against a copy of its regex.
"""

import json

import pytest

from Gepetto.E3.llmac.contracts import window_handoff_v1 as wh
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts

ENTRY_BODY = {"probe": "fc", "expected": "PASS", "note": "mechanism fixture"}
SCHEMA_BODY = {"fields": ["fc_verdict", "fc_requests"], "schema_version": 1}
OTHER_DIGEST = "b" * 64
# These fixtures are sentinel-rooted, so a round-trip read has to opt in the way a
# production caller does. The strict default is exercised in TestAdmissionDefault.
OPT_IN = cat.SENTINEL_ADMISSIBLE_SCHEMES


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def author(db, *, entry_id="scenario-demo-fc", version="v1", kind=cat.ENTRY_KIND_CATALOG,
           body=None, authority=ev.AUTHORITY_OPERATOR_INTERIM, operation_id="op-1",
           stamp="2026-07-30T12:00:00+00:00"):
    return cat.author_entry(
        db,
        catalog_entry_id=entry_id,
        entry_version=version,
        entry_kind=kind,
        body=ENTRY_BODY if body is None else body,
        authority_ref=authority,
        operation_id=operation_id,
        recorded_at=stamp,
    )


class TestAuthorResolveRoundTrip:
    def test_an_entry_authors_and_resolves(self, db):
        result = author(db)
        assert result.authored is True
        with cx.read_session(db) as conn:
            entry = cat.resolve_binding(conn, result.entry.binding_ref, admissible_schemes=OPT_IN)
            body = cat.read_body(conn, entry)
        assert entry.catalog_entry_id == "scenario-demo-fc"
        assert entry.entry_kind == cat.ENTRY_KIND_CATALOG
        assert body == ENTRY_BODY

    def test_a_result_schema_authors_and_resolves(self, db):
        result = author(
            db, entry_id="fc-result-schema", kind=cat.ENTRY_KIND_RESULT_SCHEMA, body=SCHEMA_BODY
        )
        with cx.read_session(db) as conn:
            entry = cat.resolve_binding(conn, result.entry.binding_ref, admissible_schemes=OPT_IN)
            assert cat.read_body(conn, entry) == SCHEMA_BODY
        assert entry.entry_kind == cat.ENTRY_KIND_RESULT_SCHEMA

    def test_the_frozen_digest_is_the_authorizing_event_digest(self, db):
        result = author(db)
        with views.open_ledger(db) as conn:
            event = views.event_by_digest(conn, result.entry.frozen_digest)
        assert event is not None
        assert event["event_class"] == ev.CLASS_SPECIFICATION_AUTHORIZED

    def test_authoring_appends_exactly_one_event(self, db):
        author(db)
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 1

    def test_the_body_digest_is_derived_from_the_body(self, db):
        result = author(db)
        assert result.entry.body_digest == cat.body_digest(ENTRY_BODY)

    def test_an_entry_is_listed_with_its_identity_and_authority(self, db):
        author(db)
        with cx.read_session(db) as conn:
            entries = cat.list_entries(conn)
        assert len(entries) == 1
        assert entries[0].authority_scheme == ev.AUTHORITY_OPERATOR_INTERIM


class TestImmutability:
    def test_re_authoring_identical_content_is_a_reported_no_op(self, db):
        first = author(db)
        again = author(db, operation_id="op-2-entirely-different")
        assert again.authored is False
        assert again.entry.frozen_digest == first.entry.frozen_digest

    def test_a_no_op_re_author_appends_no_second_event(self, db):
        author(db)
        author(db, operation_id="op-2")
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 1

    def test_changed_content_under_a_frozen_version_is_refused(self, db):
        author(db)
        with pytest.raises(cat.CatalogError) as caught:
            author(db, body={"probe": "something-else"})
        assert caught.value.code == cat.CATALOG_VERSION_CONFLICT

    def test_a_refused_conflict_leaves_the_ledger_untouched(self, db):
        author(db)
        with pytest.raises(cat.CatalogError):
            author(db, body={"probe": "something-else"})
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 1

    def test_a_change_travels_as_a_new_version(self, db):
        first = author(db)
        second = author(db, version="v2", body={"probe": "fc", "expected": "FAIL"})
        assert second.authored is True
        assert second.entry.frozen_digest != first.entry.frozen_digest

    def test_both_versions_stay_resolvable_at_their_own_digests(self, db):
        first = author(db)
        second = author(db, version="v2", body={"probe": "fc", "expected": "FAIL"})
        with cx.read_session(db) as conn:
            assert cat.resolve_binding(conn, first.entry.binding_ref, admissible_schemes=OPT_IN).entry_version == "v1"
            assert cat.resolve_binding(conn, second.entry.binding_ref, admissible_schemes=OPT_IN).entry_version == "v2"

    def test_a_new_version_hides_nothing(self, db):
        author(db)
        author(db, version="v2", body={"probe": "fc", "expected": "FAIL"})
        with cx.read_session(db) as conn:
            assert len(cat.list_entries(conn)) == 2
            latest = cat.list_entries(conn, latest_only=True)
        assert [e.entry_version for e in latest] == ["v2"]


class TestRefusals:
    def test_a_missing_entry_is_refused(self, db):
        author(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as caught:
                cat.resolve_binding(conn, cat.binding_ref("no-such-entry", "v1", OTHER_DIGEST))
        assert caught.value.code == cat.CATALOG_MISSING

    def test_a_missing_version_of_a_known_entry_is_refused(self, db):
        author(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as caught:
                cat.resolve_binding(conn, cat.binding_ref("scenario-demo-fc", "v9", OTHER_DIGEST))
        assert caught.value.code == cat.CATALOG_MISSING

    def test_a_divergent_digest_is_refused(self, db):
        author(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as caught:
                cat.resolve_binding(
                    conn, cat.binding_ref("scenario-demo-fc", "v1", OTHER_DIGEST)
                )
        assert caught.value.code == cat.CATALOG_DIVERGENT

    def test_an_authority_the_context_does_not_admit_is_refused(self, db):
        result = author(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as caught:
                cat.resolve_binding(
                    conn, result.entry.binding_ref, admissible_schemes=(ev.SCHEME_CATALOG,)
                )
        assert caught.value.code == cat.CATALOG_UNAUTHORIZED

    @pytest.mark.parametrize(
        "bad",
        [
            "",
            "not-a-ref",
            "catalog:entry/v1",
            "catalog:entry/v1/short",
            "catalog:entry/v1/" + "A" * 64,
            "catalog:/v1/" + "a" * 64,
            "other:entry/v1/" + "a" * 64,
            7,
            None,
        ],
    )
    def test_a_malformed_binding_ref_is_refused_before_any_lookup(self, db, bad):
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as caught:
                cat.resolve_binding(conn, bad)
        assert caught.value.code == cat.CATALOG_BINDING_MALFORMED

    def test_every_refusal_carries_its_code_in_the_message(self, db):
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError, match=cat.CATALOG_BINDING_MALFORMED):
                cat.resolve_binding(conn, "nonsense")

    def test_a_malformed_entry_id_never_reaches_the_ledger(self, db):
        with pytest.raises(cat.CatalogError) as caught:
            author(db, entry_id="has spaces")
        assert caught.value.code == cat.CATALOG_BINDING_MALFORMED
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 0

    def test_an_unknown_entry_kind_is_refused(self, db):
        with pytest.raises(cat.CatalogError, match="entry_kind"):
            author(db, kind="SOMETHING_ELSE")

    def test_an_empty_body_is_refused(self, db):
        with pytest.raises(cat.CatalogError, match="non-empty body"):
            author(db, body={})


class TestAuthorityScopeLock:
    def test_the_interim_sentinel_is_accepted_here(self, db):
        assert author(db, authority=ev.AUTHORITY_OPERATOR_INTERIM).authored is True

    def test_the_sentinel_is_accepted_for_no_other_class(self):
        others = set(ev.EVENT_CLASSES) - {ev.CLASS_SPECIFICATION_AUTHORIZED}
        for event_class in sorted(others):
            with pytest.raises(ev.EventContractError, match="may not be authorized"):
                ev.validate_authority_ref(event_class, ev.AUTHORITY_OPERATOR_INTERIM)

    def test_a_chain_ref_authorizes_a_child_entry(self, db):
        parent = author(db)
        chain = f"catalog:{parent.entry.catalog_entry_id}@v1#{parent.entry.frozen_digest}"
        child = author(
            db, entry_id="scenario-demo-fc-child", body=SCHEMA_BODY,
            kind=cat.ENTRY_KIND_RESULT_SCHEMA, authority=chain, operation_id="op-child",
        )
        assert child.authored is True
        assert child.entry.authority_scheme == ev.SCHEME_CATALOG

    def test_legacy_is_refused_for_this_class(self, db):
        with pytest.raises(ev.EventContractError, match="may not be authorized"):
            author(db, authority=f"legacy:gate-thing#{'a' * 64}")

    def test_legacy_never_reaches_the_ledger(self, db):
        with pytest.raises(ev.EventContractError):
            author(db, authority=f"legacy:gate-thing#{'a' * 64}")
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 0

    def test_a_human_scheme_is_refused_for_this_class(self, db):
        """The frozen matrix admits the I9 chain and the sentinel, nothing else."""
        for authority in ("operator:mirko", "triangle:round-4", "mk:policy"):
            with pytest.raises(ev.EventContractError, match="may not be authorized"):
                author(db, authority=authority)

    def test_the_opt_in_set_matches_the_frozen_matrix(self):
        assert cat.SENTINEL_ADMISSIBLE_SCHEMES == (
            ev.SCHEME_CATALOG,
            ev.AUTHORITY_OPERATOR_INTERIM,
        )
        assert ev.AUTHORITY_MATRIX[ev.CLASS_SPECIFICATION_AUTHORIZED] == (ev.SCHEME_CATALOG,)

    def test_the_read_default_is_narrower_than_the_author_matrix(self):
        assert cat.DEFAULT_ADMISSIBLE_SCHEMES == (ev.SCHEME_CATALOG,)
        assert set(cat.DEFAULT_ADMISSIBLE_SCHEMES) < set(cat.SENTINEL_ADMISSIBLE_SCHEMES)


class TestOperationId:
    def test_the_class_requires_one(self, db):
        with pytest.raises(ev.EventContractError, match="requires a caller-supplied"):
            cat.author_entry(
                db,
                catalog_entry_id="scenario-demo-fc",
                entry_version="v1",
                entry_kind=cat.ENTRY_KIND_CATALOG,
                body=ENTRY_BODY,
                authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
                operation_id=None,
                recorded_at="t",
            )

    def test_the_catalog_module_generates_none_itself(self):
        import ast
        import pathlib

        tree = ast.parse(pathlib.Path(cat.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert not imported & {"uuid", "random", "secrets"}

    def test_the_operation_id_is_stored_with_the_entry(self, db):
        result = author(db, operation_id="catalog-decision-77")
        assert result.entry.operation_id == "catalog-decision-77"


class TestBindingRefInterop:
    def test_a_binding_ref_is_a_legal_handoff_reference(self, db):
        result = author(db)
        assert wh._require_reference(result.entry.binding_ref, "catalog_binding_ref")

    def test_the_ref_round_trips_through_its_parser(self, db):
        result = author(db)
        entry_id, version, digest = cat.parse_binding_ref(result.entry.binding_ref)
        assert (entry_id, version) == ("scenario-demo-fc", "v1")
        assert digest == result.entry.frozen_digest

    def test_an_at_or_hash_spelling_would_not_be_storable(self):
        """Why the parts are slash-separated: the handoff charset admits neither."""
        for spelling in (f"catalog:entry@v1#{'a' * 64}", f"catalog:entry#{'a' * 64}"):
            with pytest.raises(wh.WindowHandoffError):
                wh._require_reference(spelling, "catalog_binding_ref")


class TestReadModel:
    def test_the_catalog_is_a_view_over_the_events(self, db):
        author(db)
        with cx.read_session(db) as conn:
            names = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'view'"
                )
            }
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table'"
                )
            }
        assert {"catalog_entries", "catalog_entries_latest"} <= names
        assert not any(name.startswith("catalog") for name in tables)

    def test_a_descriptor_specification_is_not_a_catalog_entry(self, db):
        """SPECIFICATION_AUTHORIZED also carries the descriptor chain; the view filters
        on catalog_entry_id rather than on a flag either side would have to own."""
        lts.append(
            db,
            ev.CLASS_SPECIFICATION_AUTHORIZED,
            lts.specification_payload(),
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id="descriptor-1",
        )
        author(db, operation_id="catalog-1")
        with cx.read_session(db) as conn:
            entries = cat.list_entries(conn)
        assert [e.catalog_entry_id for e in entries] == ["scenario-demo-fc"]
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 2

    def test_the_view_survives_a_projector_rebuild(self, db, tmp_path):
        from Gepetto.E3.llmac.ledger import projection_rebuild

        result = author(db)
        report = projection_rebuild.rebuild(db, tmp_path / "scratch")
        assert report.parity_ok
        with cx.read_session(report.scratch_path) as conn:
            assert cat.resolve_binding(conn, result.entry.binding_ref, admissible_schemes=OPT_IN).entry_version == "v1"


class TestSpecFile:
    def test_a_spec_file_round_trips(self, tmp_path, db):
        spec = tmp_path / "entry.json"
        spec.write_text(
            json.dumps(
                {
                    "catalog_entry_id": "scenario-demo-fc",
                    "entry_version": "v1",
                    "entry_kind": cat.ENTRY_KIND_CATALOG,
                    "body": ENTRY_BODY,
                }
            ),
            encoding="utf-8",
        )
        loaded = cat.load_spec(spec)
        result = cat.author_entry(
            db,
            catalog_entry_id=loaded["catalog_entry_id"],
            entry_version=loaded["entry_version"],
            entry_kind=loaded["entry_kind"],
            body=loaded["body"],
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id="op-file",
            recorded_at="t",
        )
        assert result.authored is True

    def test_a_spec_missing_a_field_is_refused(self, tmp_path):
        spec = tmp_path / "entry.json"
        spec.write_text(json.dumps({"catalog_entry_id": "x"}), encoding="utf-8")
        with pytest.raises(cat.CatalogError, match="missing"):
            cat.load_spec(spec)

    def test_an_unreadable_spec_is_refused(self, tmp_path):
        with pytest.raises(cat.CatalogError, match="unreadable"):
            cat.load_spec(tmp_path / "absent.json")


class TestAdmissionDefault:
    """Reading is strict by default; the sentinel is opted into per call (D-S2b-1)."""

    def test_a_sentinel_rooted_entry_is_refused_by_default(self, db):
        result = author(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as caught:
                cat.resolve_binding(conn, result.entry.binding_ref)
        assert caught.value.code == cat.CATALOG_UNAUTHORIZED
        assert ev.AUTHORITY_OPERATOR_INTERIM in str(caught.value)

    def test_the_same_entry_resolves_under_explicit_opt_in(self, db):
        result = author(db)
        with cx.read_session(db) as conn:
            entry = cat.resolve_binding(
                conn, result.entry.binding_ref, admissible_schemes=OPT_IN
            )
        assert entry.authority_scheme == ev.AUTHORITY_OPERATOR_INTERIM

    def test_authoring_on_the_sentinel_is_unchanged(self, db):
        # The flip is a read-side rule; the sentinel may still root an I9 chain.
        assert author(db).authored is True

    def test_the_descriptor_gate_still_resolves_a_sentinel_rooted_descriptor(self, db):
        from Gepetto.E3.llmac.ledger import descriptor as d

        result = author(db, entry_id="spark-desc", kind=cat.ENTRY_KIND_DEVICE_DESCRIPTOR,
                        body={"device_descriptor_id": "spark-desc", "entry_version": "v1"})
        with cx.read_session(db) as conn:
            body = d.load_authorized_descriptor(conn, result.entry.binding_ref)
        assert body["device_descriptor_id"] == "spark-desc"
