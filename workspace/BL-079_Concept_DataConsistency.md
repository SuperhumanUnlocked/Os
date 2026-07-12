# BL-079 Concept — Owner-Semantic Data-Consistency Validation

**Status:** DRAFT — awaiting Triangle review (CROSS-Pflicht)
**Date:** 2026-07-12
**Author:** Claude (Architect) | **Operator decisions:** Mirko, 2026-07-12
**IST basis:** Phase-A read-only analysis by Claude Code, 2026-07-12 (all file:line refs verified there)

---

## 1. Purpose & Justification (Gate 2b)

The structural export/boot gates (BL-054) prove a database file is *intact*; nothing proves its content is *coherent*. Demonstrated problem (Gate Q4: PASS): the BL-088 drift finding — reconfirmed live 2026-07-12 — plus two NEW findings surfaced by the IST itself: a second drifting field (`external_2.visible_in_ui` baseline=0/live=1) and three live-only orphan client slots unreachable via reconstruct. All found by accident or one-off analysis, never by the system. Secondary justification (Q3, weak PASS): BL-036/BL-052 depend on trustworthy reconstruction.

**Effect:** moves discovery of data problems from the disaster moment (restoring a structurally-valid but semantically-broken backup) to the everyday moment (export rejected while the live DB is still healthy). Detection only — no auto-repair; operator + existing recovery tooling repair.

## 2. IST Summary (deltas vs. the 2026-06-28 card)

- **All three BL-054 seams exist; the missing piece is emission, not seam construction.** `validate_export` has the discrete `_check_*` shape (seed_validation.py:86-175; explicitly not a plugin framework, :38-41). `plan_recovery`'s deferred-semantic branch is fully implemented and unreachable: `_DEFERRED_SEMANTIC_CLASSES = {"cross_db_fk_inconsistency", "data_drift"}` (recovery.py:80, consumed :187-204, disposition from policy). `classify`'s `failure_class` is an open string (startup_integrity.py:82); docstring reserves the two semantic classes (:31-36).
- **Oracle material (post-BL-062):** authoritative roster = seed(`internal_0`, seeds/001_all_slots.sql) + `client_topology.local.json` + `apply_topology` (topology_apply.py:108-163); pinned by test_reconstruction_guard.py:99-143. Baselines are single-table export artifacts (governance 7 rows schema_v6 / registry 16 rows all `internal_2`), both stale vs. the post-BL-088 seed model.
- **`_validate_client_fk` (tooling.py:482)** is a write-time scalar guard: raises on first miss, no enumeration, no accumulation, silent no-op without MKStore (:489-497). Not a scan.
- **Injection template:** `SeedRestore` Protocol (recovery.py:309-316) — persistence declares the callback shape, EC implements, bound at the CLI composition seam `_registry_seed_restore` (persistence/cli.py:503-516, lazy import). The only owner→persistence seam; the pattern to reuse.
- **Fire-point control flow:** export = classify-then-block, file not written on blocking fault (cli.py:462-500). Boot = preflight in launcher Phase 0, non-zero exit ⇒ services never start (Start_Gepetto_Workbench.ps1:600-617).

## 3. Operator Decisions (fixed 2026-07-12 — input to Triangle, not open)

- **D-OP1 — Oracle = reconstruct.** Expected state is derivable from seed(`internal_0`) + topology + apply semantics. Baseline JSONs are test *subjects*, never the reference. (Consistent application of BL-062, not a new ruling.)
- **D-OP2 — Orphan slots deleted pre-arming.** `external_3`, `internal_1`, `internal_3` are future-intent placeholders, not active state; removed from live `governance.db` so the validator starts green. Intents parked at BL-036 (andock note, BacklogMaster v0.68.0). Re-creation channel: topology entry + `apply-topology`.
- **D-OP3 — Seed corrected, live is right.** `internal_0` is the internal admin/governance interface (`gov=1`); it needs no worker grant. Seed `worker_authorized` 1→0 (001_all_slots.sql:26). Designated worker remains `internal_2` (worker=1 live and baseline). Bootstrap protection (authz_manifest.py:73-75) covers gov/reg flags only — no collision.
- **D-OP4 — `governance_baseline.json` regenerated** after cleanup via `export-baseline` (then: 4 rows, current schema).

## 4. Design Decisions (Triangle review targets)

**D1 — Two slices, export gate first.**
- **Slice 1 (this concept's build scope):** semantic checks fire at `validate_export` as additional `GateFault`s. Rationale: hard-block semantics already exist there; protects exactly the demonstrated failure (worthless backup); a false positive costs one rejected export, not a boot.
- **Slice 2 (separate GO, after Slice 1 proves out in operation):** `classify` emits `cross_db_fk_inconsistency` / `data_drift` into the already-built `plan_recovery` branch; disposition via policy `BootDecision`. No new wiring — emission only. A false positive here can hold the boot, hence the staging.

**D2 — Check set for Slice 1 (three checks, owner-implemented):**
- **C1 cross_db_fk:** every `registry.runtime_instances.client_id` resolves in `governance.clients`. Full-table scan, violations accumulated (not fail-first).
- **C2 required_singleton:** `internal_0` present with bootstrap flags intact — sourced from the authz manifest's `required: true` knowledge (authz_manifest.json:3-9), not duplicated. `internal_2` is NOT promoted: if it vanishes, C1 flags 16 orphans immediately — coverage for free, no second rule (avoids shadow knowledge).
- **C3 roster/field drift:** set comparison live-clients vs. reconstruct-derived expected set (D-OP1), plus field comparison on durable-curated columns (per classification manifest) for the intersection. No hardcoded field names; every divergence reported, severity is gate policy.

**D3 — Ownership & injection.** Checks are owner code (C1/C3 span EC registry + MK governance; C2 is MK). Persistence stays owner-free: `validate_export` gains an optional `semantic_checks: Sequence[SemanticCheck]` parameter (callback Protocol analogous to `SeedRestore`, returning `GateFault`s); binding happens at the CLI composition seam exactly like `_registry_seed_restore` (persistence/cli.py:503-516 pattern). Hardcoded bind list, no registry/plugin mechanism — honoring seed_validation.py:38-41.

**D4 — New scan component, no `_validate_client_fk` rewrite.** The write-time guard keeps its shape (scalar, raise-first — correct for writes). A new owner-side scan module enumerates `runtime_instances`, resolves against ONE governance connection (set/IN-batch), accumulates violations. The four gaps from IST §2 are its requirements spec.

**D5 — Forceability.** Semantic faults are blocking and NOT forceable by default (`_FORCEABLE` stays `{MIN_ROW_SHRINK}`). If operation shows a legitimate force case, extend then — not speculatively.

**D6 — Drift-check oracle mechanics (Triangle probe).** C3 needs the expected set *without* materializing a scratch DB. Preferred: derive expected roster directly from topology loader + seed constant (pure function, same sources apply_topology uses). Alternative (rejected as heavier): reconstruct into tempfile and diff. Triangle: confirm the pure-derivation approach is sound, or argue for reconstruct-diff.

## 5. Pre-Arming Cleanup (operator runbook — AP-0, before the validator ships)

1. Delete `external_3`, `internal_1`, `internal_3` from live `governance.db` (D-OP2). Exact mechanism (tooling CLI vs. governed delete path) to be determined in AP-0 Phase A — do NOT hand-write SQL if a tooling path exists. Pre-check: no `client_bindings` rows reference them (transient table, expected clean).
2. Seed fix `worker_authorized` 1→0 for `internal_0` (D-OP3). **Blast radius (from IST):** pinning tests test_persistence_integration.py:272-277, test_baseline_export.py:82-87, test_store.py:151 must be updated in the same commit.
3. Regenerate `governance_baseline.json` via `export-baseline` (D-OP4); commit.
4. Post-state: live = reconstruct = baseline = 4 slots, all field values agree. Validator baseline is green.

## 6. AP Sketch (cut finalized post-Triangle)

- **AP-0:** cleanup runbook (§5) — operator-executed, small code touch (seed + test pins + baseline regen).
- **AP-1:** `SemanticCheck` Protocol + `validate_export` parameter + CLI binding seam (persistence side, owner-free).
- **AP-2:** C1 scan component (EC/registry) + C2 (MK) + binding; export gate live for both.
- **AP-3:** C3 drift check (expected-set derivation + field diff) + binding.
- **Slice 2 (later, own GO):** classify emission + policy rules for the two semantic classes.
Full test suite per AP; each AP ships with its consumer (σ-Pivot: AP-1 alone is not mergeable without AP-2 — bind at least C1 in the same merge or cut AP-1+AP-2 as one AP; final call at WO time).

## 7. Open Questions for Triangle

1. **Gate placement staging (D1):** export-first, boot-emission deferred — agree, or argue both gates in Slice 1?
2. **Injection shape (D3):** optional parameter + CLI-seam binding (SeedRestore pattern) vs. any alternative that keeps persistence owner-free?
3. **Drift oracle mechanics (D6):** pure derivation vs. reconstruct-diff?
4. **C3 field scope:** durable-curated columns as the comparison set — correct boundary, or narrower (explicit allowlist)?
5. **AP-1/AP-2 merge geometry (§6):** one AP or two with joint merge?

---
*After Triangle verdict: decisions frozen here, AP cut confirmed, WOs issued per AP.*
