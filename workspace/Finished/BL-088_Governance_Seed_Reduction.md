# BL-088 — Governance Seed Reduction to `internal_0` Singleton

**Type:** REF | **Module:** MK | **Scope:** CROSS (test-breadth, not ARCH) | **Size:** M | **Branch:** `feature/bl-088`
**Status:** Concept v0.3 — AP-1/AP-2 boundary reconciled to code reality (Executor AP-local IST)
**Baseline:** 2708 green (`master`, post BL-062 `--no-ff`)
**v0.1->v0.2:** AP-1 semantics reworked (bootstrap-only base + dummy bindings, no upsert helper); category-A/B split made explicit; D6 raw-fixture rule; guard test + D5 trigger sharpened; AP-2 split rule; "no re-scan" precised.
**v0.2->v0.3:** fabric default is NOT flipped in AP-1 (it becomes bootstrap-only for free when AP-2 reduces the seed); category-A + binding-state-sensitive tests confirmed on the FABRIC path; category-B fabric-consumer conversion split into AP-1b; unbound-client sourcing flagged as an AP-2 decision (create_client mandates >=1 binding).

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
  - **Correction (v0.3, AP-local IST):** category-A *and* binding-state-sensitive tests ride BOTH paths — several live on the FABRIC path (`test_baseline_export` count==7; `test_ops_authz` / `test_workspace_root_per_client` len==7 sub-assertions; `test_topology_apply` / `test_capture_delta_apply` / `test_identity_resolver` depend on seed rows existing + bindings absent). Hence the fabric default must stay full-seed until AP-2.
- Survivor count needing on-demand non-bootstrap provisioning: **~17 files** -> broad -> fabric-default model, not per-test slot lists.

**`visible_in_ui`** (probe verdict):
- Per-slot editorial policy by suffix (`_1`/`_2` active->visible, `_3` spare->hidden, `internal_0` bootstrap->hidden). **NOT derivable from `client_kind`** (external_1=1 vs external_3=0; internal_2=1 vs internal_3=0).
- `create_client` sets no value -> column DEFAULT 1 (migration 006).
- **Active reconstructed roster survives by default-alignment:** internal_0 stays seeded=0; internal_2 / external_1 / external_2 -> create_client default=1 = their seed value. The only seed values != default (external_3=0, internal_3=0) belong to spare slots the reduction drops.
- Seed inserts **7 today** (master.md §3 step 2 "internal_0" is ahead-of-code). Distribution preserved **only because the 7-slot seed runs** -> the reduction *introduces* the loss risk, scoped to spares; active roster unaffected.
- Production readers: 2 UI panels (`governance-panel.js:528`, `runtime-launch-panel.js:160`) filter `is_bound && visible_in_ui`, fed by unfiltered `GET /ops/clients` DTO. No governance/authz path reads it. `MKStore.list_clients(visible_only=True)` = CLI/test only.

## Design
**Model C:** seed `internal_0` only (visible=0 pinned); test fabric + raw fixtures provision the standard non-bootstrap set via the **public `create_client` path**, preserving the existing `SlotActivation` API. Fixtures exercise the real client-creation path instead of privileged seed magic.

**Fabric default is NOT flipped in AP-1.** `make_test_governance_db` runs `apply_seeds` against the live seed dir, so it becomes bootstrap-only *automatically* the moment AP-2 reduces `001`. Provisioning-via-helper is opt-in per consumer, never a fabric-default change — forcing the flip in AP-1 only pulls AP-2's deletions forward and breaks green between APs.

**Constraints (BL-062 carry-over — the AP-1 landmines):**
- **Atomic create:** `create_client` rejects without >=1 active binding. The shared helper injects valid per-kind dummy bindings — internal -> loopback `ip_allowlist`; external -> dummy `process_anchor`. Executor confirms exact binding shape at AP-local IST.
- **No collision, no upsert:** the fabric/raw fixtures seed a **bootstrap-only base (`internal_0`)** into the scratch DB and provision the roster via `create_client` — they never seed the 7-slot roster, so `create_client` always targets a *missing* client. An `ensure/upsert` helper is **rejected**: it hides seed-dependence instead of proving it.
- **Single provisioning surface:** one shared helper serves both fixture paths; `SlotActivation` stays the test-facing entry.
- **Roster-scoped injection, not blanket:** dummy bindings go ONLY on clients a test provisions/activates. Blanket injection breaks bare-DB resolver/topology tests that depend on *absent* bindings (recon-confirmed).
- **Unbound clients are unreachable via `create_client`** (atomic-create mandates >=1 binding). Tests needing an unbound non-bootstrap client draw that state today from the seed's unbound rows. Post-reduction sourcing (create-then-clear via public API, or a minimal test-local unbound seed) is an **AP-2 decision** — do not improvise.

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
- **AP-1 — helper + seed-independence proof:** introduce the shared provisioning helper — seed **bootstrap-only base (`internal_0`)**, then `create_client` requested non-bootstrap slots with roster-scoped per-kind dummy bindings. Convert only the **genuinely-clean category-B** consumers (no seed-shape assertion, no unbound-state dependence) to prove seed-independence on a bootstrap-only scratch DB. **Fabric default untouched** (stays full-seed); category-A and binding-state-sensitive tests left on the seed. `SlotActivation` API preserved.
  - *Clean-fixture caveat:* `test_replace_bindings` confirmed pure-B. **Verify `test_tooling` has no category-A sub-assertions** (earlier audit flagged 6+1 count + all-slot loop) before converting it; if present, it waits for AP-2.
  - *Acceptance:* helper exists; clean category-B tests green on a bootstrap-only DB; `001_all_slots.sql` byte-identical; full suite green.
- **AP-1b — convert category-B fabric consumers:** move the remaining plain category-B consumers (the ~11 EC/M2 fabric files that need a client to *exist* and set their own state) onto the helper. Fabric default still full-seed -> green throughout. Excludes binding-state-sensitive (resolver/topology) tests — those convert in AP-2 alongside the unbound-sourcing decision. Split if the surface balloons.
- **AP-2a — finish decoupling (green, seed untouched):** convert the *remaining* seed-dependent consumers onto the helper so that after 2a **only pure cat-A seed-shape tests still touch the 7-slot seed**. (a) cat-B-with-`len==7` files (`test_ops_authz` ~:200, `test_workspace_root_per_client` ~:807): route through the helper and rewrite the `len==7` sub-assertion to the provisioned-roster count. (b) binding-state-sensitive files (`test_authz_manifest`, `test_topology_apply`, `test_capture_delta_apply`, `test_identity_resolver`, `test_mcp_governance`/`conftest`): route through the helper, sourcing the unbound external per the rule below. (c) cat-B portions of mixed files (e.g. `test_cli` setters): convert now; their cat-A parts die in 2b. `001` untouched; full suite green.
- **AP-2b — the cut (green):** `001` -> `internal_0` (visible=0 pinned) — fabric default becomes bootstrap-only automatically. Same commit: (a) delete the pure cat-A dead roster-shape tests — `test_persistence_integration::TestGovernanceSeed`, `test_store` (roster-shape), `test_baseline_export` (seeded_slots count==7), `test_cli::TestClientList`/`TestClientShow` (dead code with its replacement); (b) fully handle the mixed file `test_tooling` — convert its cat-B setter/lifecycle tests (`TestCreateClient`/`TestDeactivateClient`, setters on external_1/internal_2) onto the helper (mirror `test_cli`'s `_BootstrapCliBase` split), AND rewrite/remove its cat-A sub-assertions (`post_migration_default_is_null` all-7-loop, `TestStatusFilter` 6+1); (c) rewrite the remaining membership tests to bootstrap-singleton shape (seed produces exactly `internal_0`); (d) add the reconstruction guard test (§Testing). Full suite green. Branch-end live reconstruction smoke (§Testing).
- **Why this ordering:** the seed cut breaks *every* un-decoupled fabric consumer at once (incl. the binding-sensitive set) — a 'seed-cut-first' AP-2a cannot close green. Decouple-then-cut (as AP-1 -> AP-1b -> here) keeps both commits green and isolates the production-truth change in the small AP-2b, next to its guard.
- **Unbound-sourcing rule (AP-2a, locked — operator + Triangle 2026-07):** (1) prefer create-then-clear via an *existing* public writer (IST-verify whether `replace_active_client_bindings([])` or an equivalent public GovernanceTooling/CLI path leaves a non-bootstrap client unbound). (2) **Hard fence:** do NOT add a new production writer solely for a test state. (3) Fallback: a minimal, explicitly-named test-local edge-state helper (e.g. `seed_unbound_client_for_resolver_test`), scoped ONLY to MISSING_BINDING/unbound resolver tests — a negative-state fixture, not a general provisioning surface. (4) Triangle only if a new production writer would be introduced.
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
- **Branch-end live smoke — WAIVED (operator + architect, 2026-07):** BL-088 touched only the `001` seed *content* + tests; **no reconstruction machinery** changed (apply-topology, topology file, manifest, registry, services all untouched). The BL-062 "green != live" burn was a *machinery* bug (`apply-topology --check-only` left the DB stale) — a risk class not in play here. The reconstruction guard test already runs the real chain (`migrate -> seed(internal_0) -> apply-topology(fixture) -> authz manifest`) against the reduced seed and proves the roster is *rebuilt* ({internal_0, internal_2, external_1, external_2}), not merely replaced. **Fixture-vs-real parity confirmed (2026-07):** the guard's fixture roster equals `client_topology.local.json` exactly ({internal_0, internal_2, external_1, external_2}), so the guard proof transfers 1:1 to production. A heavy service smoke adds ~nothing over the guard. (Coverage footnote: the fixture omits internal_0 from the topology — the 'apply-topology re-declares seeded internal_0' path is uncovered, but visibility is topology-independent per AP-3.5b Decision B, so the visibility invariant is unaffected.)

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
