# ---
# Header_Standard: "V1.4"
# Title: "E3 Path-Scoped Evidence Families"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.ScopedCatalog"
# FilePath: "Gepetto/E3/quality/catalog_scoped.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "E3-owned evidence Families triggered by a path prefix: the lane-lifecycle drill surface, the repository git-hook surface, the Epoptis dependency-reporting surface, the managed persistence lifecycle, the assessment evaluation pipeline, and the comms-harness capture surface."
# DocID: "bl129-e3-scoped-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""E3-owned Families whose trigger is a path prefix rather than named files."""

from __future__ import annotations

from .catalog_devinfra import (
    DEPENDENCY_CONTRACT_TRIGGERS,
    DEV_LANES_HARNESS,
    DEV_LANES_HOOKS,
)
from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
)

PYTEST_PROVIDER = "pytest"

# The lockfiles, derived from the one dependency-contract set rather than
# restated: filtered, so a world added to `dep_surface` arrives here too and
# cannot be forgotten. Only the locks — see the comment on the Family below.
LOCKFILES: tuple[str, ...] = tuple(
    path for path in DEPENDENCY_CONTRACT_TRIGGERS if path.rsplit("/", 1)[-1] == "uv.lock"
)

SCOPED_FAMILY_IDS: tuple[str, ...] = (
    "assessment.evaluation_pipeline",
    "dev.lifecycle_drill_surface",
    "dev.master_guard_hooks",
    "e3.comms_harness_capture",
    "epoptis.dependency_reporting",
    "epoptis.real_observation_contract",
    "persistence.managed_database_lifecycle",
)

_PERSISTENCE_TESTS = "Gepetto/persistence/tests"

_REPORTING_ROOT = "Gepetto/Epoptis/dependency_reporting"
_REPORTING_TESTS = f"{_REPORTING_ROOT}/tests"
# BL-138 AP-7b. The modules in this package that read the live host, named one by
# one. `probes` resolves argv[0] through PATH/PATHEXT and spawns it, `worlds`
# reads `*.dist-info/METADATA` straight off an environment, `runtimes` locates a
# declared interpreter. The reporting Family already triggers the whole package;
# this one is about how those three read, not about what the report says.
OBSERVATION_MODULES: tuple[str, ...] = (
    f"{_REPORTING_ROOT}/probes.py",
    f"{_REPORTING_ROOT}/runtimes.py",
    f"{_REPORTING_ROOT}/worlds.py",
)

_LIFECYCLE_DRILLS = "Gepetto/E3/tests/test_lifecycle_drills.py"
_WORLD_STATE = f"{_REPORTING_TESTS}/test_world_state.py"
# The hook Family triggers on the whole .githooks directory, and
# .gitattributes lives in it: the bytes contract for the hooks is part of what a
# change there can break, so the case that proves it has to be a member. It was
# not, which left the Family claiming DERIVABLE_COMPLETE for a surface whose
# checkout normalization nothing in the selected set exercised.
_HOOK_CHECKOUT_CONTRACT = (
    f"{DEV_LANES_HOOKS}::TestHookCheckoutContract::test_fresh_autocrlf_clone_keeps_posix_hook_bytes"
)

# D22-b. `test_world_state.py` holds three `live`-marked tests alongside its
# offline ones, and D21's provider runs with `-m "not live"`. A file-level member
# would therefore be credited with evidence the run never produced: the receipt
# attests the whole file while pytest silently drops three of its tests. Naming
# the offline tests instead makes the member set and the executed set the same
# set, so nothing is attested that did not run.
#
# FUNCTION-level node ids, deliberately, not the 50 parametrised ones: a node id
# carrying a parametrise argument (`[3.14-3.14.7-True]`) breaks the catalog every
# time a case is added or a value is renamed, and each break costs a full
# CATALOG_CHANGE gate. The live/offline split is clean at function granularity --
# no function has both live and offline cases -- so these 26 select exactly the
# 50 offline nodes and none of the 3 live ones. The catalog test proves that
# against the live markers rather than trusting this comment.
_WORLD_STATE_OFFLINE: tuple[str, ...] = (
    "test_a_call_carrying_both_lock_modes_is_refused",
    "test_a_call_with_neither_frozen_nor_locked_is_refused",
    "test_a_conforming_environment_names_the_groups_it_was_projected_against",
    "test_a_less_specific_pin_is_satisfied_by_any_matching_micro",
    "test_a_missing_side_is_never_equal",
    "test_a_non_uv_argv_is_refused",
    "test_a_pin_the_environment_does_not_satisfy_violates",
    "test_a_projection_that_could_not_be_taken_is_unknown_not_conforming",
    "test_an_exact_environment_does_not_diverge",
    "test_an_unreadable_version_gives_cannot_tell_not_no",
    "test_every_argv_this_module_builds_passes_its_own_guard",
    "test_every_reconciling_verb_is_refused",
    "test_extraneous_is_reported_not_swallowed",
    "test_flags_that_could_change_the_observed_state_are_refused",
    "test_installed_distributions_reads_name_and_version_only",
    "test_output_with_no_document_is_an_error_not_a_guess",
    "test_pyvenv_contradiction_is_reported_rather_than_resolved",
    "test_run_uv_cannot_bypass_the_guard",
    "test_the_allowed_shape_passes",
    "test_the_document_is_found_whichever_side_the_chatter_lands_on",
    "test_the_four_sets_partition_the_union",
    "test_the_null_observer_declines_loudly",
    "test_the_required_flags_are_required",
    "test_the_world_row_no_longer_reads_its_own_declaration_source",
    "test_uv_lock_check_specifically_is_refused",
    "test_versions_are_compared_by_pep_440_not_by_text",
)


def _member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    *,
    deselected_markers: tuple[str, ...] = (),
) -> EvidenceMember:
    return EvidenceMember(
        f"{PYTEST_PROVIDER}:{selector}",
        PYTEST_PROVIDER,
        role,
        MemberDerivation.INDEPENDENT,
        deselected_markers=deselected_markers,
    )


def _family(
    family_id: str,
    property: str,
    category: str,
    trigger_prefix: str,
    selectors: tuple[str, ...],
    *,
    process_selectors: tuple[str, ...] = (),
    extra_triggers: tuple[str, ...] = (),
    consumers: tuple[str, ...] = (),
) -> EvidenceFamily:
    """`selectors` are the Family's own oracles; `consumers` its callers.

    BL-138 AP-3c WO-4, the same split `_m2_family` names for M2. A scoped Family
    covers a directory, and a suite that lives outside it and imports the module
    proves the module still serves that caller -- WIRING. Calling it an ORACLE of
    the directory's property would overstate what it checks.
    """
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner="E3",
        category=category,
        triggers=(f"{trigger_prefix}/**", *extra_triggers),
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback="OWNER:E3",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(
            *(_member(selector) for selector in selectors),
            *(_member(selector, MemberRole.WIRING) for selector in consumers),
            *(
                _member(selector, deselected_markers=("process",))
                for selector in process_selectors
            ),
        ),
    )


def scoped_families() -> tuple[EvidenceFamily, ...]:
    """Six Families whose trigger is a prefix, with deliberately different evidence shapes.

    The drill Family selects its whole directory, so a drill written later is covered the
    moment it lands -- no catalog edit, therefore no `CATALOG_CHANGE` broadening. The
    persistence Family takes the same directory-level shape, for the same reason and on
    the same evidence: that tree carries no marker at all (§ the Family below). The
    reporting Family enumerates its modules instead, because that directory also holds a
    `live`-marked host smoke that must never be pulled into a routine gate.

    Since D21 the provider does carry marker deselection (`-m "not live"`), which
    changed what enumeration has to protect against: not the smoke being pulled IN,
    but a member being credited for tests silently dropped OUT. Hence D22-b -- the
    one module that mixes live and offline tests is named test by test, so this
    Family attests exactly what it executes.

    The hook Family triggers on the whole `.githooks` directory -- a hook added later is
    covered without a catalog edit -- but enumerates node ids, because the drill module it
    draws from also holds the target-integrity and dependency-surface drills, which prove
    nothing about hook behaviour and would triple a hook-only gate for no evidence.

    The assessment and comms-harness Families (BL-138 AP-3b wave 2) take the directory
    shape for the same reason the drill and persistence ones do, and are entitled to it
    for the same measured reason: neither tree carries a single `live` or `process` node,
    so a directory member attests exactly what it executes. Both are leaves -- no code
    outside either tree imports it -- so neither needs a library-surface Family in
    `catalog_shared.py`, unlike the bounded capabilities registered in WO-6.

    A prefix trigger can never satisfy the planner's introduced-completeness check, which
    demands an exact trigger. A newly added path that is also structural (an `adapters` /
    `contracts` / `providers` / `routes` component) therefore still broadens to GLOBAL --
    name new directories under these prefixes accordingly.
    """
    return (
        _family(
            "assessment.evaluation_pipeline",
            "The assessment pipeline turns declared evals into recorded, scored, comparable baselines: discovery, adapter projection, scoring and inventory are one contract.",
            "evaluation_pipeline",
            "Gepetto/E3/assessment",
            # BL-138 AP-3b wave 2. `assessment.contracts` in `catalog.py` names
            # three files of this tree explicitly and covers 37 of its 191 nodes;
            # the other 154 matched no Family at all, so every edit here planned
            # `UNMAPPED_CHANGED_PATH` -> GLOBAL. Directory member, not an
            # enumeration, for the reason the drill and persistence Families give:
            # an eval or adapter added later is covered the day it lands, with no
            # catalog edit and therefore no `CATALOG_CHANGE` broadening. Safe to
            # take that shape here because the tree carries NO marker at all --
            # measured 0 of 191 nodes `live` or `process` -- so this member
            # attests exactly what it executes, which is what forced
            # `epoptis.dependency_reporting` to enumerate instead.
            ("Gepetto/E3/assessment",),
        ),
        _family(
            "e3.comms_harness_capture",
            "The comms harness captures, tokenizes and diffs a real S1/M2/worker exchange without changing what it observes.",
            "comms_harness_capture",
            "Gepetto/E3/comms_harness",
            # BL-138 AP-3b wave 2. All 106 nodes were unowned and all 11 tracked
            # files unmapped. Registered here rather than by widening the fenced
            # `E3` boundary to a fourth prefix: it needs no boundary, no
            # `FENCED_BOUNDARIES` edit and no completeness claim, and it delivers
            # the same bounded plan. Measured a leaf -- nothing outside this tree
            # imports it; it is a consumer of M2, MK, S1 and contracts, never a
            # producer -- so it needs no library-surface Family either. No marker
            # on any of its 106 nodes.
            ("Gepetto/E3/comms_harness",),
        ),
        _family(
            "dev.lifecycle_drill_surface",
            "Lane-lifecycle drills reproduce every guarded git state in disposable repositories without touching live lane state.",
            "lifecycle_drill_surface",
            "Gepetto/E3/tests",
            (),
            # D26/E2. The whole tree is `process`-marked, so the directory member
            # declares it. The glob trigger covers the directory by construction,
            # which is exactly the completeness the marker requires: any edit under
            # this prefix triggers this Family and the drills really run.
            process_selectors=("Gepetto/E3/tests",),
        ),
        _family(
            "dev.master_guard_hooks",
            "Repository hooks enforce the master guard for real, report activation in self-test mode, and write audit evidence only when they are not self-testing.",
            "master_guard_hooks",
            ".githooks",
            (),
            # Every member of this Family drives a real hook through a real shell,
            # so the whole set carries `process`: the four hook drills in the
            # lifecycle module (D26/E2 marked that tree) and the checkout-bytes
            # case in the dev-lanes matrix.
            process_selectors=(
                f"{_LIFECYCLE_DRILLS}::test_hook_self_test_writes_no_audit_log_on_master_with_break_glass",
                f"{_LIFECYCLE_DRILLS}::test_the_same_conditions_do_write_when_the_hook_runs_for_real",
                f"{_LIFECYCLE_DRILLS}::test_direct_master_commit_is_still_blocked_by_the_real_hook",
                f"{_LIFECYCLE_DRILLS}::test_hook_self_test_mode_is_wired_into_both_hooks",
                _HOOK_CHECKOUT_CONTRACT,
            ),
            # The checkout-bytes case lives in the dev-lanes matrix module,
            # and provenance gates it on this Family's triggers -- so this Family
            # has to name that module, or an edit to the case itself would never
            # trigger the only Family that binds it.
            extra_triggers=(DEV_LANES_HOOKS, DEV_LANES_HARNESS),
        ),
        _family(
            "epoptis.dependency_reporting",
            "Dependency observation, declaration loading, world state, and rendering stay contract-bound and free of observation interference; a lockfile change re-proves declaration truth, lock currency, environment population and interpreter conformity in both worlds, and proves nothing about the consumer impact of the versions it moved.",
            "dependency_reporting",
            "Gepetto/Epoptis/dependency_reporting",
            (
                f"{_REPORTING_TESTS}/test_adapters.py",
                f"{_REPORTING_TESTS}/test_declarations.py",
                # BL-138 AP-7b. Two modules the AP added, both file-level: each
                # is wholly offline -- measured 0 nodes carrying `live` or
                # `process` -- so a file member attests exactly what it executes,
                # which is the D22-b condition the enumeration below exists to
                # honour. They assert the transport every probe runs through and
                # the cache three offline suites replay it from; neither had an
                # assertion of its own before.
                f"{_REPORTING_TESTS}/test_host_observation_cache.py",
                f"{_REPORTING_TESTS}/test_liveness_and_output.py",
                f"{_REPORTING_TESTS}/test_manifest_loader.py",
                f"{_REPORTING_TESTS}/test_observation.py",
                f"{_REPORTING_TESTS}/test_probes.py",
                # BL-133 AP-2. The runtime-context module arrived in AP-1 carrying
                # three live tests of its own, which would have forced a second
                # node-level member set. They were moved into `test_live_smoke.py`
                # instead — wholly live, named nowhere here — leaving this module
                # offline end to end and file-level like its five neighbours. One
                # mixed module is a documented exception (D22-b); two would be a
                # shape.
                f"{_REPORTING_TESTS}/test_runtime_context.py",
                # File-level for the six modules that carry no live tests;
                # node-level only where a file mixes the two (D22-b).
                *(f"{_WORLD_STATE}::{name}" for name in _WORLD_STATE_OFFLINE),
            ),
            # The two lockfiles, exactly — not the whole dependency-contract set.
            # This Family answers "do both worlds still read consistently", and a
            # lock is the file that decides that: `test_world_state.py` checks lock
            # currency, environment population and interpreter conformity, and
            # `test_declarations.py` checks declaration truth against the real
            # worlds. `pyproject.toml` and `.python-version` are carried by
            # `dev.dependency_surface_preflight`; naming them here too would claim
            # evidence this Family does not hold.
            extra_triggers=LOCKFILES,
        ),
        # BL-133 AP-4.5 WO-3. The shared persistence framework — the one engine
        # over all three managed DBs (registry, governance, access) — owned no
        # Family at all. Every change under it planned `UNMAPPED_CHANGED_PATH`
        # and fell closed to GLOBAL; that is what the WO-2 gate did, and what
        # every persistence WO would have kept doing.
        #
        # Directory-level, like the drill Family and unlike the reporting one.
        # The reason enumeration exists is D22-b: a member must not be credited
        # for tests a marker deselection silently drops. This tree gives that
        # nothing to protect against — it carries no `live` and no `process`
        # marker, no `pytestmark`, and 17 of its 18 modules drive everything
        # through `tmp_path` (the 18th, `test_db_registry_guard.py`, only reads
        # source). Measured, not assumed: the full 382-test suite leaves all
        # three live DB files byte-identical. So the member set and the executed
        # set are already the same set, and the directory selector buys what
        # enumeration cannot — a persistence test written later is covered the
        # moment it lands, with no catalog edit and therefore no CATALOG_CHANGE
        # gate to pay for it.
        _family(
            "persistence.managed_database_lifecycle",
            "The managed-database lifecycle stays contract-bound end to end: migrations apply linearly, one transaction per file, and never below the SQLite version floor; bootstrap, identity and classification read a DB without mutating it; seed and baseline round-trip only through the export gate; snapshot and recovery restore a verified DB under the MK resilience policy; and every framework connection carries the floor, the FK pragma and the WAL journal mode that the single-file copy paths depend on.",
            "managed_database_lifecycle",
            "Gepetto/persistence",
            (_PERSISTENCE_TESTS,),
            # BL-138 AP-3c WO-4. `cross.persistence_library_surface` (WO-2) put
            # the eight modules consumed outside the package back on the full
            # run. These four are the direct consumers of the three that stayed
            # bounded -- `_db.py`, `cli.py` and `resilience_policy.py`. Measured
            # on `fd1739a0` with WO-2 in the tree: `_db.py` T1 382n running 0 of
            # its 1 direct consumer, `resilience_policy.py` 7 of 9, `cli.py` 8
            # of 9. WIRING: they read the framework, they do not prove the
            # lifecycle property.
            consumers=(
                "Gepetto/EC/registry/tests/test_import_baseline.py",
                "Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py",
                "Gepetto/MK/governance/tests/test_baseline_export.py",
                "Gepetto/MK/governance/tests/test_persistence_integration.py",
            ),
        ),
        # BL-138 AP-7b. What the reporting Family above could not say.
        #
        # Its evidence is how an observation is PROCESSED -- what the report says
        # about it. The act of observing was real all along (`host_observation_cache`
        # takes the first call per worker and replays the rest) and asserted
        # nowhere, which is the BL-085 shape exactly: if PATH resolution broke,
        # every probe would return `spawned=False`, every row would read
        # `unknown`, the report would render, and those tests would pass.
        #
        # DERIVABLE_COMPLETE, like every scoped Family: the mapping from these
        # three modules to the four classes that prove them is complete and
        # stated. Explicit triggers rather than a prefix -- a `**` here would
        # duplicate the reporting Family's own trigger on every edit.
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="epoptis.real_observation_contract",
            property=(
                "The reporter's readings of the live host are proved against it "
                "rather than against a transcript: argv is resolved through the "
                "real PATH before it is spawned, a process that never started is "
                "typed apart from one that exited non-zero, installed metadata is "
                "parsed from the environment's own `*.dist-info` and agrees with "
                "an independent reader, a declared interpreter is located on the "
                "real filesystem, and the cache three offline suites replay is a "
                "cache of a real observation and not a fake."
            ),
            owner="E3",
            category="real_observation",
            triggers=OBSERVATION_MODULES,
            edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:E3",
            semantic_proof_required=True,
            non_vacuity_required=True,
            members=(
                _member(f"{_REPORTING_TESTS}/test_probes.py::TestArgvTransportIsReal"),
                _member(
                    f"{_REPORTING_TESTS}/test_probes.py::TestArgvResolutionLive",
                    MemberRole.NON_VACUITY,
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_host_observation_cache.py"
                    "::TestObservationCacheIsACacheNotAFake"
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_host_observation_cache.py"
                    "::TestObservationCacheTakesALiveObservation",
                    MemberRole.NON_VACUITY,
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_declarations.py::TestInstalledMetadataIsRead"
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_declarations.py::TestInstalledMetadataLive",
                    MemberRole.NON_VACUITY,
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_runtime_context.py"
                    "::TestHostInventoryResolvesItsProbeBinary"
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_runtime_context.py::TestHostInventoryLive",
                    MemberRole.NON_VACUITY,
                ),
            ),
        ),
    )
