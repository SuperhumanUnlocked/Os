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
# Summary: "E3-owned evidence Families triggered by a path prefix: the lane-lifecycle drill surface, the session write boundary, the repository git-hook surface, the Epoptis dependency-reporting and real-observation surfaces, the managed persistence lifecycle, the assessment evaluation pipeline, and the comms-harness capture surface."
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
    DRILL_TREE,
)
from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
    ObservationScope,
)
from .worlds import ASSESSMENT_PYTEST_PROVIDER, WORLD_MEMBER_PREFIXES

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
    "dev.session_write_boundary",
    "e3.comms_harness_capture",
    "epoptis.dependency_reporting",
    "epoptis.real_observation_contract",
    "persistence.managed_database_lifecycle",
)

# BL-138 AP-10 WO-C. The drill tree, split by what its evidence OBSERVES.
#
# Every module here builds disposable git universes under `tmp_path` and mirrors
# only `drill_harness.MIRRORED_MODULES` out of the live lane -- deliberately
# partial, "so a drift in some unrelated package cannot change a drill verdict"
# (`drill_harness.py:657-660`). Their observation scope is therefore devinfra,
# and `test_mirror_parity` already proves it stays that way: it asserts closure
# of the mirror list, so a mirrored module that began importing product code
# fails before it could widen what a drill sees.
#
# `test_write_boundary.py` is the exception and the reason for the split. It
# spawns the whole `Gepetto` scope in a subprocess and hashes every file under
# `Gepetto/**/data/` -- it observes EVERY session, repo-wide. Measured at AP-10
# WO-1: one directory member held both properties, and that single file made the
# whole Family cross-category, blocking 2098 s of drill evidence from ever being
# omitted under master.md 6.7.
DRILL_MODULES: tuple[str, ...] = (
    "Gepetto/E3/tests/test_assign_sync_drills.py",
    "Gepetto/E3/tests/test_control_state_drills.py",
    "Gepetto/E3/tests/test_drill_harness.py",
    "Gepetto/E3/tests/test_lifecycle_drills.py",
    "Gepetto/E3/tests/test_park_drills.py",
    "Gepetto/E3/tests/test_retire_recover_drills.py",
    "Gepetto/E3/tests/test_selfcheck_drills.py",
    "Gepetto/E3/tests/test_t3_orchestration_drills.py",
)
WRITE_BOUNDARY_MODULE = "Gepetto/E3/tests/test_write_boundary.py"
# The two halves the guard is made of, named separately because they are
# different evidence: the oracle runs the gate scope and refuses any difference;
# the sentinel half proves the snapshot would notice one.
WRITE_BOUNDARY_ORACLE = f"{WRITE_BOUNDARY_MODULE}::TestWriteBoundary"
WRITE_BOUNDARY_SENTINEL = f"{WRITE_BOUNDARY_MODULE}::TestSentinelCoverage"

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

# BL-138 AP-10 WO-E: the master-guard drills, in their own module so that this
# `cross` Family and the omissible drill surface are separately deselectable.
HOOK_DRILLS = "Gepetto/E3/tests/test_hook_drills.py"
# The hook Family triggers on the whole .githooks directory, and
# .gitattributes lives in it: the bytes contract for the hooks is part of what a
# change there can break, so the case that proves it has to be a member. It was
# not, which left the Family claiming DERIVABLE_COMPLETE for a surface whose
# checkout normalization nothing in the selected set exercised.
_HOOK_CHECKOUT_CONTRACT = (
    f"{DEV_LANES_HOOKS}::TestHookCheckoutContract::test_fresh_autocrlf_clone_keeps_posix_hook_bytes"
)

# BL-138 AP-X-3-FIX (F138-11) retired `_WORLD_STATE_OFFLINE`, the 26 node ids
# that used to sit here, and the eight file selectors beside them.
#
# They existed for D22-b: `test_world_state.py` held three `live`-marked tests
# among its offline ones, and D21's provider runs with `-m "not live"`, so a
# file-level member would have been credited with evidence the run never
# produced. Naming the offline tests kept the member set and the executed set
# the same set -- but at the cost of a hand-maintained enumeration that a new
# offline test in that module joined only if someone remembered, and that a new
# module in the package did not join at all: the equality ratchet in
# `test_devinfra_catalog.py` failed, and paying it cost a CATALOG_CHANGE gate.
#
# The mixing is gone instead of being described. Every `live` node in the
# package now lives in `Gepetto/Epoptis/dependency_reporting/live_tests/`, a
# sibling of the offline tests rather than a file among them, so the offline
# directory can be claimed whole the way the persistence and drill trees are:
# one member, no enumeration, and a test written later is covered the day it
# lands. A directory member cannot exclude a file -- that is exactly why AP-10
# WO-C gave one up for the drill tree -- so the file that had to be excluded was
# moved out of the directory instead.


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
    process_non_vacuity: tuple[str, ...] = (),
    non_vacuity_required: bool = False,
    extra_triggers: tuple[str, ...] = (),
    wiring: tuple[str, ...] = (),
    # BL-147 AP-1b. Selectors the Assessment dependency world executes -- same
    # ORACLE role, a different interpreter (`worlds.py`).
    assessment_selectors: tuple[str, ...] = (),
    # BL-138 AP-10 WO-A. This module is the one with no majority: five of its
    # eight Families are CROSS, two DEVINFRA and one PRODUCT, so the category is
    # required per call rather than defaulted. `tests/test_evidence_category.py`
    # re-derives all 88 structurally and fails on any difference.
    evidence_category: EvidenceCategory,
    observation_scope: ObservationScope = ObservationScope.NOT_ASSESSED,
) -> EvidenceFamily:
    """`selectors` are the Family's own oracles; `wiring` its callers.

    BL-138 AP-3c WO-4, the same split `_m2_family` names for M2. A scoped Family
    covers a directory, and a suite that lives outside it and imports the module
    proves the module still serves that caller -- WIRING. Calling it an ORACLE of
    the directory's property would overstate what it checks.

    The parameter was `consumers=` until AP-X-4, which is the same concept under
    a second name: `_m2_family` and `_capability_family` both spell it `wiring`,
    and all three build `MemberRole.WIRING` members. One concept reading as two
    is how a reader concludes the scoped set does something the other two do not.

    BL-138 AP-10 WO-C added `process_non_vacuity`: a `process`-marked member whose
    role is NON_VACUITY rather than ORACLE. It exists for
    `dev.session_write_boundary`, whose sentinel half proves the guard would
    notice -- evidence `non_vacuity_required` demands and that no ORACLE slot can
    honestly hold.
    """
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner="E3",
        category=category,
        triggers=(f"{trigger_prefix}/**", *extra_triggers),
        evidence_category=evidence_category,
        observation_scope=observation_scope,
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback="OWNER:E3",
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=(
            *(_member(selector) for selector in selectors),
            *(
                EvidenceMember(
                    f"{WORLD_MEMBER_PREFIXES[ASSESSMENT_PYTEST_PROVIDER]}:{selector}",
                    ASSESSMENT_PYTEST_PROVIDER,
                    MemberRole.ORACLE,
                    MemberDerivation.INDEPENDENT,
                )
                for selector in assessment_selectors
            ),
            *(_member(selector, MemberRole.WIRING) for selector in wiring),
            *(
                _member(selector, deselected_markers=("process",))
                for selector in process_selectors
            ),
            *(
                _member(
                    selector, MemberRole.NON_VACUITY, deselected_markers=("process",)
                )
                for selector in process_non_vacuity
            ),
        ),
    )


def scoped_families() -> tuple[EvidenceFamily, ...]:
    """The prefix-triggered Families, with deliberately different evidence shapes.

    The drill Family enumerates the modules under its prefix rather than selecting the
    directory whole, and pays a real price for it: a drill written later is NOT covered
    until it is named, so it costs a `CATALOG_CHANGE` sweep instead of a T1. That price
    is bought deliberately (BL-138 AP-10 WO-C). A directory member cannot exclude a
    file, and one file under this prefix -- `test_write_boundary.py` -- observes every
    test session repo-wide rather than the mirrored lane the drills observe. While one
    member covered both, the Family's evidence was repo-wide and the tree could never be
    omitted from a T3 that reaches no devinfra surface. The enumeration is not left to
    drift: `TestDrillTreePartition` asserts the two Families partition every collected
    node under the prefix, so an unnamed drill fails the suite rather than falling
    silently out of coverage. The persistence Family keeps the directory-level shape,
    for the reason the drill Family used to have and on the same evidence: that tree
    carries no marker at all and no repo-wide observer (§ the Family below). The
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
            (),
            # BL-147 AP-1b. The whole tree runs in the Assessment dependency world:
            # its modules import packages the root venv no longer carries.
            assessment_selectors=("Gepetto/E3/assessment",),
            # PL R3. The Assessment world declares the root runtime dependencies
            # itself, so a root lock move is a statement about packages this tree
            # also runs on: it re-runs this evidence, and the lock-parity tripwire
            # in `dev.dependency_surface_preflight` refuses a divergence.
            extra_triggers=("uv.lock",),
                    # BL-138 AP-10 WO-A. Neither region reaches `Gepetto/E3/assessment/`, and this Family's own
            # tests import product modules. Unclassifiable is CROSS (6.7).
            evidence_category=EvidenceCategory.CROSS,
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
                    # BL-138 AP-10 WO-A. Same shape as the assessment tree: reached by neither the shipped
            # launchers nor the gate drivers.
            evidence_category=EvidenceCategory.CROSS,
        ),
        _family(
            "dev.lifecycle_drill_surface",
            "Lane-lifecycle drills reproduce every guarded git state in disposable repositories built under tmp_path from a partial mirror of the lane root, observing nothing outside that mirror and never touching live lane state.",
            "lifecycle_drill_surface",
            "Gepetto/E3/tests",
            (),
            # D26/E2. Every module here is `process`-marked at module level, so a
            # file member declares the marker and attests exactly what it executes
            # -- the D22-b condition. The glob trigger still covers the whole
            # directory, which is the completeness the marker requires: any edit
            # under this prefix triggers this Family and the drills really run.
            #
            # BL-138 AP-10 WO-C replaced the single `Gepetto/E3/tests` directory
            # member with this enumeration. The directory member was the honest
            # shape while one property covered the tree; it stopped being honest
            # once `test_write_boundary.py` was recognised as a repo-wide
            # observer, because a directory member cannot exclude a file. The
            # enumeration does not drift silently: `TestDrillTreePartition` below
            # refuses any node under the prefix that neither Family claims, so a
            # drill added later fails the catalog suite until it is named here.
            process_selectors=DRILL_MODULES,
                    # BL-138 AP-10 WO-A. BOUNDED since WO-C removed the repo-wide observer from its members.
            # The drills observe only a `tmp_path` mirror of
            # `drill_harness.MIRRORED_MODULES`, and `test_mirror_parity` proves that
            # list stays closed inside `Gepetto/E3/`.
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.BOUNDED,
        ),
        _family(
            "dev.session_write_boundary",
            "No test session writes outside its basetemp: every file under the live data directories is hashed, the whole development-gate scope is run in a subprocess, and any difference is refused -- an observation of every session repo-wide, not of the drill tree that hosts it.",
            "session_write_boundary",
            # The same prefix the drill Family triggers on, deliberately. This
            # guard observes every session, so every edit that could introduce a
            # stray write is a reason to re-run it -- and before the split, a
            # change to any drill module did re-run it, because the drill Family's
            # directory member swept this file in. Narrowing the trigger to the
            # guard's own file would have made a drill edit stop running the
            # guard: a real loss of coverage, which WO-C forbids. Two Families
            # sharing one prefix is the price of not losing it, and it costs
            # nothing -- the same 241 nodes execute either way.
            "Gepetto/E3/tests",
            (),
            # `process`-marked and deliberately so: it spawns a full pytest matrix
            # and costs about as long as the run it observes
            # (`test_write_boundary.py:47-53`).
            process_selectors=(WRITE_BOUNDARY_ORACLE,),
            # The sentinel half is what keeps the oracle from passing vacuously:
            # it proves the snapshot notices a rewrite and that the data
            # directories it hashes were discovered at all. Required NON_VACUITY
            # evidence, enforced at construction (`contracts.py:376-379`).
            process_non_vacuity=(WRITE_BOUNDARY_SENTINEL,),
            non_vacuity_required=True,
                    # BL-138 AP-10 WO-A. The observer WO-C named: it spawns `GATE_SCOPE = ("Gepetto",)` and
            # `rglob`s every `Gepetto/**/data/` directory
            # (`test_write_boundary.py:70,100,133`). Never omittable.
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.REPO_WIDE,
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
            # BL-138 AP-10 WO-E. One module, not four node ids inside a module
            # another Family binds whole. The four cases are unchanged; what
            # moved with them is deselectability -- while they sat inside
            # `test_lifecycle_drills.py`, no T3 could omit the drill surface
            # without deleting this `cross` Family's evidence too, because
            # `--deselect` matches by node-id prefix.
            process_selectors=(HOOK_DRILLS, _HOOK_CHECKOUT_CONTRACT),
            # The checkout-bytes case lives in the dev-lanes matrix module,
            # and provenance gates it on this Family's triggers -- so this Family
            # has to name that module, or an edit to the case itself would never
            # trigger the only Family that binds it.
            # BL-138 AP-10 WO-E keeps the drill tree as a trigger although this
            # Family now names only one module inside it: before the split, ANY
            # edit under that prefix ran these four cases through the drill
            # Family's file member, and `drill_harness.py` is shared, so losing
            # that would be a real reduction in what a harness change re-proves.
            extra_triggers=(DEV_LANES_HOOKS, DEV_LANES_HARNESS, DRILL_TREE),
                    # BL-138 AP-10 WO-A. Its `.githooks/**` trigger sits at the repository root, a subtree
            # holding both regions. Fail-closed.
            evidence_category=EvidenceCategory.CROSS,
        ),
        _family(
            "epoptis.dependency_reporting",
            "Dependency observation, declaration loading, world state, and rendering stay contract-bound and free of observation interference; a lockfile change re-proves declaration truth, lock currency, environment population and interpreter conformity in every uv world, and proves nothing about the consumer impact of the versions it moved.",
            "dependency_reporting",
            "Gepetto/Epoptis/dependency_reporting",
            # One directory, holding every offline test in the package and no
            # live one. `live_tests/` beside it is triggered by this Family (the
            # trigger is the whole package root) and claimed by no member, which
            # is the honest statement: its nodes never run in a gate.
            (_REPORTING_TESTS,),
            # The lockfiles, exactly — one per uv world, not the whole dependency-
            # contract set. This Family answers "do the worlds still read consistently", and a
            # lock is the file that decides that: `test_world_state.py` checks lock
            # currency, environment population and interpreter conformity, and
            # `test_declarations.py` checks declaration truth against the real
            # worlds. `pyproject.toml` and `.python-version` are carried by
            # `dev.dependency_surface_preflight`; naming them here too would claim
            # evidence this Family does not hold.
            extra_triggers=LOCKFILES,
                    # BL-138 AP-10 WO-A. `Gepetto/Epoptis/` is reached by neither closure and its ancestor
            # `Gepetto/` is mixed.
            evidence_category=EvidenceCategory.CROSS,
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
            wiring=(
                "Gepetto/EC/device_agents/tests/test_binding.py::test_both_entry_points_default_to_the_state_root",
                "Gepetto/EC/profiles/tests/test_reconcile.py::TestRootGuard",
                "Gepetto/EC/registry/tests/test_import_baseline.py",
                "Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py",
                "Gepetto/MK/governance/tests/test_baseline_export.py",
                "Gepetto/MK/governance/tests/test_persistence_integration.py",
            ),
                    # BL-138 AP-10 WO-A. `Gepetto/persistence/` lies wholly inside the shipped-runtime import
            # closure -- the bootstrap spawns `-m Gepetto.persistence`.
            evidence_category=EvidenceCategory.PRODUCT,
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
            # BL-138 AP-10 WO-A. `Gepetto/Epoptis/` is reached by neither the
            # shipped-runtime nor the gate-driver import closure, so it resolves
            # to neither region: fail-closed CROSS, never omitted.
            evidence_category=EvidenceCategory.CROSS,
            observation_scope=ObservationScope.NOT_ASSESSED,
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
                # BL-138 AP-X-3-FIX (F138-11). These two moved with S13 from
                # `test_declarations.py` to `test_world_state.py`: they exercise
                # `worlds.installed_distributions` and `worlds.site_packages`,
                # which is that module's subject. They sat beside the
                # upstream-declaration tests only because the AP that wrote them
                # happened to be working in that file.
                _member(
                    f"{_REPORTING_TESTS}/test_world_state.py::TestInstalledMetadataIsRead"
                ),
                _member(
                    f"{_REPORTING_TESTS}/test_world_state.py::TestInstalledMetadataLive",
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
