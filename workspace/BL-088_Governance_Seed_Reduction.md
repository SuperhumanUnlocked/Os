# BL-088 — Governance Seed Reduction to `internal_0` Singleton

**Type:** REF | **Module:** MK | **Scope:** CROSS (test-breadth, not ARCH) | **Size:** M | **Branch:** `feature/bl-088`
**Status:** Concept v0.2 — Triangle approve-with-rework incorporated
**Baseline:** 2708 green (`master`, post BL-062 `--no-ff`)
**v0.1->v0.2:** AP-1 semantics reworked (bootstrap-only base + dummy bindings, no upsert helper); category-A/B split made explicit; D6 raw-fixture rule; guard test + D5 trigger sharpened; AP-2 split rule; "no re-scan" precised.

## Premises
- AI-for-AI, cold-start contract: IST frozen here, decisions closed here — a zero-memory chat implements from this doc alone.
- IST is **banked** from two BL-088 Claude Code analyses (test-surface audit + `visible_in_ui` probe). **No broad IST re-scan; AP-local verification before edits remains required** (which seed file, which fixture, which helper — confirm at the edit site).
- Not a correctness fix. Strongest justification = **consistency**: post-BL-062 the roster contract lives in topology + manifest; the 7-slot seed is an orphaned duplicate that ~18 tests still guard. No downstream unblock, no urgency — operator-accepted hygiene.

## Context
BL-062 moved roster ownership to `client_topology.local.json` + `authz_manifest.json` (form/values split, AP-3.5) and made `create_client` an atomic create-path (rejects without >=1 active binding). The governance migration seed still hardcodes all 7 legacy slots — a pre-AP-3.5 leftover. This concept reduces the seed to the `internal_0` bootstrap singleton and decouples the test fabric from the seeded roster.

## IST (frozen)
**Consumer surface** (corrected from card's ~33/~15):
- **21** test files depend on the 7-slot seed, via **two** fixture paths:
  - `make_test_governance_db` fabric — 15 files.
  - raw `apply_seeds` via local `seeded_db`/`seeded_db_path` fixtures — 5 files (`test_persistence_integration`, `test_store`, `test_cli`, `test_tooling`, `test_replace_bindings`). **Not routed through the fabric — breaks identically, must be covered.**
- Category split (load-bearing for the AP cut):
  - **A · seed-shape assertions** (~18) — assert on the roster/membership of the seed itself. Dead post-reduction.
  - **B · incidental-precondition** — need *a* non-bootstrap client to exist; identity incidental.
- Survivor count needing on-demand non-bootstrap provisioning: **~17 files** -> broad -> fabric-default model, not per-test slot lists.

**`visible_in_ui`** (probe verdict):
- Per-slot editorial policy by suffix (`_1`/`_2` active->visible, `_3` spare->hidden, `internal_0` bootstrap->hidden). **NOT derivable from `client_kind`** (external_1=1 vs external_3=0; internal_2=1 vs internal_3=0).
- `create_client` sets no value -> column DEFAULT 1 (migration 006).
- **Active reconstructed roster survives by default-alignment:** internal_0 stays seeded=0; internal_2 / external_1 / external_2 -> create_client default=1 = their seed value. The only seed values != default (external_3=0, internal_3=0) belong to spare slots the reduction drops.
- Seed inserts **7 today** (master.md §3 step 2 "internal_0" is ahead-of-code). Distribution preserved **only because the 7-slot seed runs** -> the reduction *introduces* the loss risk, scoped to spares; active roster unaffected.
- Production readers: 2 UI panels (`governance-panel.js:528`, `runtime-launch-panel.js:160`) filter `is_bound && visible_in_ui`, fed by unfiltered `GET /ops/clients` DTO. No governance/authz path reads it. `MKStore.list_clients(visible_only=True)` = CLI/test only.

## Design
**Model C:** seed `internal_0` only (visible=0 pinned); test fabric + raw fixtures provision the standard non-bootstrap set via the **public `create_client` path**, preserving the existing `SlotActivation` API. Fixtures exercise the real client-creation path instead of privileged seed magic.

**Constraints (BL-062 carry-over — the AP-1 landmines):**
- **Atomic create:** `create_client` rejects without >=1 active binding. The shared helper injects valid per-kind dummy bindings — internal -> loopback `ip_allowlist`; external -> dummy `process_anchor`. Executor confirms exact binding shape at AP-local IST.
- **No collision, no upsert:** the fabric/raw fixtures seed a **bootstrap-only base (`internal_0`)** into the scratch DB and provision the roster via `create_client` — they never seed the 7-slot roster, so `create_client` always targets a *missing* client. An `ensure/upsert` helper is **rejected**: it hides seed-dependence instead of proving it.
- **Single provisioning surface:** one shared helper serves both fixture paths; `SlotActivation` stays the test-facing entry.

**Fragility -> guarded invariant:** the active roster's visible=1 survival is coincidental (holds only while column default=1). The guard test (D4) pins the reconstruction distribution -> luck becomes a bounded, tested invariant.

**Sequencing (non-negotiable):** decouple fixtures first, reduce seed second.

## Decisions (closed — do not reopen)
- **D1:** Model C (fabric-default via `create_client`), not per-test explicit slot lists. Rationale: 17-file survivor breadth.
- **D2:** Both fixture paths in scope (fabric + raw `seeded_db`). Rationale: raw path breaks identically.
- **D3:** Dead roster-shape tests (~18) deleted in the **same commit** as the seed reduction (dead code with its replacement). Membership tests reduced to bootstrap-singleton shape.
- **D4:** Reconstruction visibility guard test added (see Testing).
- **D5 (σ-Pivot):** **no** durable `visible_in_ui` channel for hidden-but-active clients — none exist today; building it now = infrastructure without a consumer. See Deferred.
- **D6:** After AP-1, **no test may assume non-bootstrap clients from raw `apply_seeds` alone.** Any test needing them calls the shared provisioning helper. Prevents `apply_seeds` regressing into a hidden second fabric path.

## Affected files (preliminary — Executor confirms at AP-local IST)
- `Gepetto/MK/governance/migrations/001_all_slots.sql` (or the seed it drives) -> internal_0 singleton, visible=0.
- `Gepetto/MK/governance/testing.py` -> shared provisioning helper + `make_test_governance_db` bootstrap-only base.
- Raw-path fixtures: `test_persistence_integration`, `test_store`, `test_cli`, `test_tooling`, `test_replace_bindings`.
- ~18 roster-shape deletions across `test_persistence_integration` (TestGovernanceSeed), `test_store`, `test_baseline_export`, `test_cli`, `test_tooling`.
- New reconstruction guard test (governance tests).

## Work Packages
- **AP-0:** branch `feature/bl-088`.
- **AP-1 — decouple both fixture paths:** introduce a shared provisioning helper — seed **bootstrap-only base (`internal_0`)**, then `create_client` the required non-bootstrap slots with valid per-kind dummy bindings. Convert **category-B** fixture consumers (fabric + raw `seeded_db`) to it. **Do NOT touch category-A seed-shape tests** — they still validate the live 7-slot production seed until AP-2. `SlotActivation` API preserved.
  - *Validation (makes AP-1 provable):* category-B tests pass against a **bootstrap-only scratch DB** (proves seed-independence); full suite still green because category-A tests still see the un-reduced production seed. Split if the raw-path rewrite balloons past 1-2 responses.
- **AP-2 — reduce seed:** `001` -> `internal_0` (visible=0 pinned); reduce membership tests to bootstrap-singleton shape (seed produces exactly `internal_0`); delete ~18 dead roster-shape tests; add reconstruction guard test — **one commit** (dead code with replacement).
  - *Split rule:* if the deletion surface is too broad to review in one commit -> **AP-2a** = seed reduction + membership rewrite + guard; **AP-2b** = provably-redundant dead-test deletions.
- **AP-3 (Findings Collector):** orphans surfaced during impl (small fixes here; large -> existing/new BL).
- **AP-4:** docs (master.md §6 + §3 seed-truth reconcile — docs no longer ahead-of-code; BacklogMaster dissolve BL-088 card + andock D5 note) + `--no-ff` merge.

## Testing
- Full-suite Golden Path green per AP (commit gate; Admin-PowerShell for temp cleanup).
- Expected net: -~18 roster tests, +1 guard test; category-B tests unaffected (helper supplies the same roster via `create_client`).
- **Reconstruction guard test (D4)** — on a scratch governance.db: `migrate -> seed(internal_0) -> apply-topology(test topology fixture) -> apply authz manifest`; assert via store DTO / `GET /ops/clients`:
  - `internal_0` visible_in_ui = 0
  - active roster from the topology fixture (`internal_2`, `external_1`, `external_2` if present) visible_in_ui = 1
  - no `external_3` / `internal_3` phantom rows
  - Rationale: pins reconstruction truth, not the SQLite column default.
- **Branch-end live smoke (mandatory — reconstruction seed touched):** fresh `migrate -> seed(internal_0) -> apply-topology -> registry` on a real scratch governance.db; verify active roster present + `visible_in_ui` correct in `GET /ops/clients`. "Tests gruen != Live gruen" — BL-062 AP-6 precedent.

## Deferred
- **Durable `visible_in_ui` for hidden-but-active clients:** none exists today (create_client defaults 1; topology excludes it per AP-3.5b Decision B).
  - **Trigger:** the first active non-bootstrap client requiring `visible_in_ui=0` after reconstruction.
  - **Then decide** (not now — no premature manifest tree): whether visibility belongs in `authz_manifest`, the topology file, or a separate display manifest.
  - -> BacklogMaster note (own BL when the consumer appears).

## Handoff
- **Decided (don't reopen):** D1-D6 — Model C, both fixture paths, same-commit deletions, guard test, D5 deferral, raw-fixture rule. Bootstrap-only base + dummy bindings; no upsert helper.
- **Frozen (don't re-scan broadly):** consumer inventory (21 files / 2 paths), category split, survivor count 17, `visible_in_ui` distribution + reconstruction verdict, production readers.
- **AP-local verify (required before edits):** exact seed-file mechanism (SQL literal vs. driven), exact dummy-binding shape per kind, guard-test placement, which category-A tests live in which file.
- **Open:** none blocking.
- **Next:** AP-0 branch.
- **Baseline:** 2708 green.
