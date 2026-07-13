# BL-079 — Owner-Semantic Data-Consistency Validation — Concept

**Version:** v3.0 FINAL (operator GO 2026-07-12; Triangle v2 CONDITIONAL APPROVE, delta-check waived by operator) · **Date:** 2026-07-12

## Premises (read first)
- **AI-for-AI.** Implementer = Claude Code via WOs (§10). Chat = PM/architect/reviewer; implements nothing beyond ≤30-LOC trivia.
- **Artifact lifecycle.** Chat artifact; persisted to `workspace/` only after final approval (delta-check) + open questions closed.
- **Cold-start contract.** Frozen IST §2 (Phase-A read-only WO, 2026-07-12; findings fully reproduced). Closed decisions §4. **Deliberate exception to no-re-scan:** §2.12's apply-coverage question is an identified IST *gap*, closed by AP-2's verification step — not a re-litigation.
- **Operating constraints.** System may be down during this BL (boot path touched only in AP-8). No bridge code. Golden-Path suite green per AP. **Quiescence:** semantic export validation assumes no concurrent governance/registry mutation; guarded, not just assumed — `PRAGMA data_version` captured per DB at scan start/end, change ⇒ blocking `semantic_validation_unavailable` (concurrent mutation detected).
- **Scope is renegotiable.** §8 with reopen triggers.
- **Dependency direction.** Reconstruction planner + tempfile oracle decided HERE; `apply_topology` consumes the planner; the oracle consumes both; BL-094 consumes the provisioning persistence; Slice 2 consumes Slice 1's proven checks.

**Glossary:** planner = pure expected-topology builder. Oracle = tempfile-reconstructed DB (real seed + real apply). Subject = the state being validated (export candidate at export; live DB at startup). C1/C2/C3 = the three checks. Reviewers = ChatGPT + Gemini (+ DeepSeek cold-read on v2).

---

## 1. Context
Split from BL-054 (2026-06-28): structural gates prove file intactness; nothing proves content coherence. Demonstrated problem: BL-088 drift (live-reconfirmed) + Phase-A finds (`external_2.visible_in_ui` divergence; three live-only roster rows). Triangle history: v1 CONDITIONAL REJECT (oracle incomplete / second-truth derivation / candidate-blind contract) → v2 CONDITIONAL APPROVE (remaining: seed_const duplication; visible_in_ui model). v3 resolves both per ruling: tempfile-reconstruct oracle; visibility stored-in-topology. Unblocks: trustworthy backups now; BL-036/BL-052 reconstruction confidence later.

**In scope:** durable provisioning input (ex-BL-094 Teil B, operator ruling 2026-07-12); shared topology planner (plan/execute split); tempfile reconstruction oracle; neutral `SemanticCheck` contract (export + startup); C1/C2/C3 at the export gate (Slice 1); boot-gate emission (Slice 2, separate operator GO, same BL — closes only after Slice 2); pre-arming live cleanup.

---

## 2. IST — frozen ground truth (live-verified 2026-07-12; do not re-scan)

- **2.1 Export-gate seam** — `validate_export` returns `tuple[GateFault,...]` (Gepetto/persistence/seed_validation.py:152,:177); discrete checks `_check_integrity` :86, `_check_foreign_keys` :94 (same-DB only, :95-97), `_check_schema_version` :108, `_check_min_row` :117; hardcoded inline sequence :164-175, explicitly NOT a plugin framework (:38-41). `GateFault` frozen dataclass :74-83; `_FORCEABLE = {MIN_ROW_SHRINK}` :71.
- **2.2 Recovery branch built, unreachable** — `_DEFERRED_SEMANTIC_CLASSES = {"cross_db_fk_inconsistency","data_drift"}` Gepetto/persistence/recovery.py:80; consuming branch :187-204 reads disposition from policy (`BootDecision.NO` → FAIL_CLOSED, else CONDITIONAL). Missing piece = emission.
- **2.3 classify** — top enum closed OK/INTEGRITY_FAULT/OPERATOR_SETUP (Gepetto/persistence/startup_integrity.py:62-66); `failure_class: str|None` open (:82); emitted today: missing_empty, file_header_corruption, schema_drift, non_authoritative_db, ok; two semantic classes reserved (:31-36); `_rule` lookup total, raises on unknown class (:94-103) — **a new class requires a policy rule**.
- **2.4 Write guard** — `_validate_client_fk(self, client_id: Optional[str]) -> None` Gepetto/EC/registry/tooling.py:482; raises on first miss; silent-pass on `None` (:489) and missing MKStore (:491); call sites :513,:552,:611; scalar, fresh governance connection per lookup (Gepetto/MK/governance/store.py:75-80). Scan gaps: no enumeration, no accumulation, no batching, no guaranteed-store entry.
- **2.5 Roster sources (post-BL-062)** — `client_topology.local.json` (machine-local) declares active roster incl. internal_0; committed template = internal_0 only. Loader Gepetto/MK/governance/topology_local.py:107-136. `apply_topology` Gepetto/MK/governance/topology_apply.py:108-163: create_client :130-140, replace_active_client_bindings :141-145, workspace_root :149-153, authz manifest as sole grant step :155-158. SQL seed = internal_0 only (Gepetto/MK/governance/seeds/001_all_slots.sql:1-7). test_reconstruction_guard.py:99-143 pins seed+topology as authority.
- **2.6 Required-singleton knowledge** — authz_manifest.json:3-9 `internal_0 required:true` (internal_2 :10-16 required:false), fatal enforcement Gepetto/MK/governance/authz_manifest.py:141-146; bootstrap-protected gov/reg flags :73-75 applied :154-163, writer mirror tooling.py:494. Seed row pinned by test_persistence_integration.py:272-277, test_baseline_export.py:82-87, test_store.py:151.
- **2.7 Baselines** — export via cmd_export_baseline Gepetto/persistence/cli.py:405 (registered :930-934), core Gepetto/persistence/baseline.py:67-119 (validate_manifest first :87, emits `_DURABLE_CURATED` only :52,:97). governance_baseline.json: schema_v6, 2026-07-02, clients, 7 rows. registry_baseline.json: schema_v8, 2026-06-27, runtime_instances, 16 rows all `client_id=internal_2`. client_bindings = transient (classification_manifest.yaml:61-98).
- **2.8 Live drift values (2026-07-12)** — Live 7 slots; reconstruct 4 {internal_0, internal_2, external_1, external_2}; baseline 7. `internal_0.worker_authorized`: seed=1 (001_all_slots.sql:26), live=0, baseline=1. `external_2.visible_in_ui`: baseline=0, live=1. Live-only roster rows: external_3, internal_1, internal_3 (operator: future placeholders → delete; intents parked at BL-036). Live (id|gov|reg|worker|ui): e1 0001, e2 0001+ui=1, e3 0000, i0 1100, i1 0001, i2 0011, i3 0000.
- **2.9 Fire points** — export: classify-then-block, blocking fault ⇒ file NOT written (Gepetto/persistence/cli.py:462-500, partition :471). Boot: launcher Phase 0 preflight, non-zero ⇒ services never start (Start_Gepetto_Workbench.ps1:600-617); cmd_preflight cli.py:636 (fallback-policy refusal :666-676, worst-of loop :685-692). recover chain: classify→plan_recovery→execute (recovery.py:706-728).
- **2.10 Injection template** — `SeedRestore` Protocol recovery.py:309-316; persistence declares shape only, never imports EC (:313-314); bound at CLI composition seam `_registry_seed_restore` cli.py:503-516 (lazy import :510, registry-only :536); test fake test_recovery.py:153-159.
- **2.11 Blast radius (module-dot grep)** — seed_validation.: cli.py:69,:462 + test_seed_validation.py. startup_integrity.: cli.py:63,130,607,714, recovery.py:69,719, snapshot_producer.py:55 + 3 test files. plan_recovery: recovery.py:588,727, cli.py:76,615,719 + test_recovery.py (11 sites). _validate_client_fk: tooling.py only.
- **2.12 external_2 provisioning (ex-BL-094 Teil B)** — workspace_root, read/write approvals, `visible_in_ui=1` are live-DB state, re-created via CLI recipe in master.md §3 (BL-087). workspace_root apply-covered (2.5); approvals presumed authz-manifest domain (sole grant step) — **IST gap, closed by AP-2 verification (deliberate exception, see Premises)**; `visible_in_ui` has no reconstruction source today.
- **2.13 visible_in_ui model** — stored column in `governance.clients`; BL-087 built a minimal set-visible mutator; internal_0 = active yet invisible (bootstrap self-lockout). Derived variant REJECTED by Triangle v2 (column would persist as shadow truth; authz manifest wrong home for UI projection).
- **2.14 Test baseline** — Golden-Path suite **2968 (+1 skipped)** post BL-063 (master.md).

---

## 3. Design

**Shared topology planner (blocker-2 heritage).** Extract pure MK-owned `build_topology_plan(topology, authz_manifest) -> TopologyPlan` covering everything `apply_topology` writes (client rows incl. visibility, bindings, workspace, grants). `apply_topology` refactors to plan→execute, same plan object. Plan describes **DB rows only** — filesystem side effects (workspace dir creation) stay in execute; the validator never compares filesystem state.

**Oracle = tempfile reconstruct (Triangle-v2 ruling A; no seed duplication).** Expected state for C3 is read from a scratch DB built by the *production* mechanisms: temp DB → migrations → execute real `001_all_slots.sql` → execute the TopologyPlan via the real apply path. No `seed_const`, no seed parser, no second representation of the seed — a future seed edit changes the oracle automatically. Loader identity: the oracle consumes topology/manifest through the same loaders as apply (asserted by test). Cost: one scratch SQLite per validated export/boot — negligible vs. oracle credibility.

**visible_in_ui stored, reconstructed from topology (ruling B).** The column stays; the topology client entry gains the declared value; apply sets it (present-client path extends beyond bindings/workspace). `internal_0.visible_in_ui=false` is a normal declared topology value — no foreign-manifest exception, no migration, no DTO special path; BL-087's mutator remains valid; C3 can check the demonstrated external_2 drift. Authz manifest stays a pure grant document.

**Neutral subject contract (ruling C).** `SemanticValidationContext`: `operation: EXPORT|STARTUP`, `target_db`, `subject` (export candidate at export; live DB at startup), `counterparts` (read surfaces), `oracle` (the reconstructed scratch DB handle/projection). `SemanticCheck.check(ctx) -> Sequence[GateFault]`. One check family serves both slices.

**Activation matrix (ruling E — recoverability, not just present-consistency):**

| Operation | Checks |
|---|---|
| Export governance | C1 (registry-live refs vs governance-**candidate**), C2, C3 |
| Export registry | C1 (registry-**candidate** vs governance-**oracle**) |
| Export access | none |
| Startup | once per boot on the governance leg, covering the pair: C1 (live registry vs live governance), C2, C3 (live vs oracle); faults mapped to the DB they indict |

Counterpart or oracle unavailable ⇒ blocking `semantic_validation_unavailable` — never a silent skip. Same fault on data_version change (Premises quiescence guard).

**Checks + ownership.** C1 (owner EC/registry, narrow MK client-existence read): full-table scan, accumulates all violations; `client_id IS NULL` = legitimate unbound (matches 2.4; explicit decision). New scan module; `_validate_client_fk` untouched. C2 (owner MK): manifest-generic — every `required:true` entry exists with declared protected properties. C3 (owner MK): roster set diff (extra/missing member as distinct faults) + field diff of the **durable-curated projection** (same projection the baseline export uses — one projection truth, both sides real DBs) between subject and oracle. **Single-report rule:** a row already faulted by C1 (orphan) or C3 roster-diff (unexpected/missing member) is skipped by field-diff — each logical fault reported exactly once. C2/C3 dual reporting on a required-row absence (required_row_missing + roster_member_missing) is ACCEPTED, not suppressed: C2 carries the bootstrap criticality C3 cannot know, and suppression would couple the checks (ratified at AP-6 live-smoke). Aggregation + blocking = persistence, neutral GateFaults only.

**Fault taxonomy + GateFault extension.** Subcodes: cross_db_orphan_reference, required_row_missing, required_field_mismatch, roster_member_unexpected, roster_member_missing, field_drift, semantic_validation_unavailable. `GateFault` gains an optional structured `detail` (frozen dataclass: check, owner, db/table, row identity, field?, expected, actual, expected_source) — **no JSON-string payloads** (Coding Invariant #8). None forceable (`_FORCEABLE` unchanged).

**Slice-2 emission mapping (ruling D):**

| Slice-1 subcode | Startup failure_class |
|---|---|
| cross_db_orphan_reference | `cross_db_fk_inconsistency` |
| required_row_missing / required_field_mismatch | `data_drift` |
| roster_member_unexpected / roster_member_missing | `data_drift` |
| field_drift | `data_drift` |
| semantic_validation_unavailable | `semantic_validation_unavailable` (**new class + new policy rule** — "could not check" ≠ "drifted"; infrastructure/operator problem, expected disposition CONDITIONAL boot / no restore, final severity in the policy file) |

Emission enters via classify running the same check family with `operation=STARTUP` subject; `_rule` totality (2.3) forces the new policy rule in the same commit. Worst-of aggregation at preflight unchanged.

**Slices.** Slice 1 = export gate (all above). Slice 2 = the mapping above into the prepared recovery branch; separate operator GO on measurable criteria (§6 AP-7); BL-079 closes only after Slice 2.

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| Oracle = tempfile reconstruct via production seed + apply | no second seed representation (v2 blocker A); real mechanisms = credible oracle; perf negligible |
| Shared topology planner, plan/execute split, DB-rows-only plan | one executable topology truth for apply + oracle; filesystem effects stay in execute |
| visible_in_ui stored, declared in topology, apply sets it | Triangle ruling B; derived rejected (shadow column; authz misuse); no migration; BL-087 mutator survives |
| Subject-neutral contract (EXPORT/STARTUP) | boot has no export candidate (v2 gap C); one check family, two gates |
| Registry-export C1 vs governance **oracle** | recoverability is the backup question; live-green/unrecoverable gap closed (ruling E) |
| Startup semantic run once per boot, governance leg, pair-covering | prevents contradictory double C1 runs (v2 gap D-3/4) |
| Fail-closed `semantic_validation_unavailable` incl. data_version quiescence guard | silent skip = worthless gate; concurrent mutation = deterministic detection, not assumption |
| `semantic_validation_unavailable` = own startup class + policy rule | "could not check" ≠ drift (ruling D); `_rule` totality forces the rule |
| C1 NULL client_id legitimate | matches write-guard domain semantics; stricter sets deferred (§8) |
| C2 manifest-generic (`required:true`) | consumer exists; zero code change for future required rows |
| internal_2 not a required singleton | C1 flags 16 orphans on loss; no shadow rule |
| C3 field scope = durable-curated projection (baseline's projection) | one projection truth; both comparands are real DBs — no allowlist, no planner metadata needed |
| Single-report rule (C1/roster faults suppress field-diff per row) | each logical fault exactly once; operator clarity |
| GateFault + structured optional `detail` dataclass | Invariant #8; no JSON hide-and-seek |
| Semantic faults non-forceable | extend only on demonstrated need; §8 names the logged-override shape |
| Export gate first; Slice 2 separate GO; one BL, closes after Slice 2 | false-positive cost asymmetry; no orphaned recovery branch |
| Cleanup before arming; reference scan by **method** (every table with a `client_id` column, schema-enumerated) | hardcoded table list = drift-prone; governance schema not fully in IST |
| Seed `internal_0.worker_authorized` 1→0 | operator ruling: internal_0 = admin interface; worker = internal_2 |
| Baselines = test subject; governance baseline regenerated post-cleanup | reference role belongs to the oracle |
| **(Addendum 2026-07-12, operator rulings post AP-2)** Read/write approvals = operational state: reconstruction revokes to 0/0 for ALL clients, **no exception — internal_0 included** (operator-confirmed; /ops admin surface hangs on bootstrap-protected gov=1, not on read — self-lockout structurally impossible, http_common.py:315-354, access_service.py:745-762); columns reclassified seedable-public → **runtime-never-seed** (the column-class vocabulary; "transient-runtime" in earlier wording was table-class vocabulary — corrected per AP-3 finding) (out of durable-curated projection, baseline, C3) | post-incident fail-safe posture — rights instantly re-grantable via UI; keeping them drift-comparable would permanently alarm on legitimate operational grants |
| **(Addendum)** display_name declared in topology, durable-curated, C3-comparable | reconstruction-owned UI legibility; same disease as visible_in_ui, same home |
| **(Addendum)** AP-3 completeness sweep: every durable-curated `clients` column names its reconstruction source (seed / topology / manifest / column-default); sourceless → declared or flagged, never silent | ends per-field whack-a-mole; C3 arms against a fully-sourced projection |

Most likely to be wrongly reopened: **tempfile oracle** (deliberate: honesty over elegance — do not resurrect pure-derivation, it duplicates the seed); **stored visible_in_ui** (deliberate: Triangle-rejected derived variant requires column removal, a scope this BL does not carry); **internal_2 non-promotion**; **non-forceability**.

---

## 5. Affected Files

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| `Gepetto/MK/governance/topology_apply.py` | Gepetto | plan/execute split; set visibility on present-client path | ~90 |
| `Gepetto/MK/governance/topology_plan.py` (new) | Gepetto | pure planner + TopologyPlan dataclass | ~110 |
| `Gepetto/MK/governance/topology_local.py` + `client_topology.local.json` (+ template) | Gepetto | visible_in_ui field in client entries | ~25 |
| `Gepetto/MK/governance/authz_manifest.py`/`.json` | Gepetto | verify/extend approval grants only (no UI data) | ~25 |
| `Gepetto/MK/governance/reconstruction_oracle.py` (new) | Gepetto | tempfile reconstruct (migrate + seed + apply) | ~90 |
| `Gepetto/MK/governance/consistency_checks.py` (new) | Gepetto | C2 + C3 (projection diff, single-report rule) | ~120 |
| `Gepetto/MK/governance/seeds/001_all_slots.sql` | Gepetto | worker_authorized 1→0 | ~1 |
| `Gepetto/EC/registry/consistency_scan.py` (new) | Gepetto | C1 batched scan | ~80 |
| `Gepetto/persistence/seed_validation.py` | Gepetto | SemanticCheck Protocol, ctx, GateFault.detail, param | ~100 |
| `Gepetto/persistence/cli.py` | Gepetto | binding seam, subject/counterpart/oracle wiring, data_version guard | ~80 |
| Slice 2: `Gepetto/persistence/startup_integrity.py` + recovery policy file | Gepetto | STARTUP run + 3-class emission + new policy rule | ~70 |
| pinned tests (2.6) ×3 | Gepetto | seed-value pins | ~10 |
| new tests (§7) | Gepetto | contract/check/oracle/planner suites | ~420 |
| `Gepetto/MK/governance/seeds/governance_baseline.json` | Gepetto | regenerate post-cleanup | data |
| `workspace/master.md` §3 | Gepetto | retire external_2 recipe (AP-10) | ~-15 |

---

## 6. Work Packages

**Definition of done (per AP):** no dead code — replaced code deleted in the same commit; comments per root CLAUDE.md / master.md §2 Comment Rule — default none, hard cap 2 lines, no narration or provenance tags; an AP ships with neither.

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-079` from `master` | — |
| **AP-1** | Topology planner | plan/execute split; plan covers every field apply writes (coverage test); loader-identity assertion | `feat(mk): bl-079 topology planner plan-execute split` |
| **AP-2** | Provisioning closure | visible_in_ui into topology + apply; approvals verified (closes IST gap 2.12) / extended in authz if absent; oracle module (tempfile reconstruct) | `feat(mk): bl-079 durable provisioning + reconstruction oracle` |
| **AP-3** | Pre-arming cleanup | implementation-WO part: seed fix + test pins; operator part (ordered): snapshot (= rollback point, not just backup) → schema-enumerated `client_id`-column reference scan → oracle-diff proves 4-state → dry-run → delete 3 rows → live-vs-oracle durable-curated projection equal → baseline regen. Acceptance: live proj == oracle proj == fresh baseline; live full reconstruct-owned state == oracle | `chore(mk): bl-079 live cleanup + seed correction + baseline` |
| **AP-4** | Semantic contract + C1/C2 | Protocol, ctx (subject/operation), GateFault.detail, activation matrix, fail-closed + data_version guard, CLI binding, C1 + C2 live | `feat(persistence): bl-079 semantic export gate with c1 c2` |
| **AP-5** | C3 | roster diff + projection field diff vs oracle; single-report rule | `feat(mk): bl-079 c3 drift check` |
| **AP-6** | Slice-1 Live-Smoke | export all 3 DB types green; fault injection via scratch DB copies (copy live → inject violation per subcode → export against copy); ≥1 detection per subcode; zero unexplained false positives | — |
| **AP-7** | Promotion ruling | AP-6 criteria met → operator GO for boot arming | — |
| **AP-8** | Slice-2 boot emission | STARTUP run in classify; 3-class mapping (§3 table) + new policy rule same commit; preflight/recover behavior verified | `feat(persistence): bl-079 boot-gate semantic emission` |
| **AP-9** | Findings collector | triage; small fixes here; large → backlog | `chore(persistence): bl-079 findings cleanup` |
| **AP-10** | Docs + Merge | master.md (§3 recipe retire) + BacklogMaster (BL-094/BL-036/BL-087 cross-links), `--no-ff` + tag | `docs: bl-079 complete` |

---

## 7. Testing
**Golden-Path suite** (per-AP gate): `.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto`.
**Automated:** plan/execute equivalence (pre/post refactor same DB state); planner coverage (plan touches every field apply writes — regression guard); oracle loader-identity (oracle + apply read identical topology/manifest sources); multi-violation accumulation; export validates candidate not live (governance AND registry directions); counterpart/oracle unreadable ⇒ blocking fault; data_version change mid-scan ⇒ blocking fault; missing production binding detected; extra vs missing roster member distinct; field faults carry expected/actual/expected_source in structured detail; transient/projection-excluded fields produce no drift; single-report rule (C1-orphaned row yields no field_drift); `required:true` generic; no baseline written on blocking fault; topology-declared visibility applied incl. internal_0=false; new startup class has a policy rule (`_rule` totality).
**Manual (AP-6):** live exports from ProArt; scratch-copy fault injection per subcode; operator reviews detail payloads for actionability.

---

## 8. Deferred (renegotiable)
- **Boot-gate arming** — until AP-7 GO (trigger: AP-6 green + operator GO).
- **Force/override for semantic faults** — trigger: demonstrated legitimate case (e.g. forensic snapshot before repair); shape if it comes: explicit logged manual-maintenance override, never a default flag.
- **Access-DB semantic checks** — trigger: first owner invariant for access.db.
- **Quiescence enforcement beyond data_version guard** (cross-DB atomic capture) — trigger: automated backups (BL-094 consumption) or multi-operator writes.
- **Stricter unbound-row policy (C1 NULL)** — trigger: a domain rule emerges that unbound registry rows violate.
- **Scan performance work** — trigger: >10k rows in scanned tables.
- **Owner-invariant family (d) beyond C1-C3** — trigger: first concrete rule with a consumer.

---

## 9. Handoff (cold-start contract)
- **Status:** APPROVED — operator GO 2026-07-12. **Progress: AP-0..AP-7 complete.** AP-6 live-smoke 2026-07-13 passed: clean-green on the real system (after the AP-5x description finding), all 7 subcodes injected and detected, single-report rule and multi-fault accumulation confirmed live, zero unexplained false positives, byte-clean restore. AP-7 GO granted 2026-07-13 on that evidence. **Operator policy ruling for Slice 2:** all three startup classes (`cross_db_fk_inconsistency`, `data_drift`, `semantic_validation_unavailable`) → CONDITIONAL boot (degraded, no auto-restore, operator decides); NO hard refusal at introduction — tighten later only on operational evidence.
- **Decided (do not reopen):** §4; flagged: tempfile oracle, stored visible_in_ui, internal_2 non-promotion, non-forceability.
- **Frozen ground truth:** §2 (Phase-A WO 2026-07-12); deliberate re-verify exception: 2.12 apply-coverage (AP-2).
- **Open:** AP-2's approval-coverage verification outcome decides authz extension yes/no.
- **Next:** AP-8 (Slice-2 emission) → AP-9 (findings) → AP-10 (docs + merge). AP-9 collector list: (1) `make_test_governance_db` docstring 7-slot-stale; (2) green export rewrites baseline file on identical row content (exported_at timestamp noise in git) — candidate: write only on content change; (3) AP-5 report's obsolete "real export will block" note — recorded, no action.
- **Sequencing:** APs in order; AP-3 strictly after AP-2 (oracle must exist to prove 4-state); per-AP Golden-Path gate; Mirko runs git/pytest/smoke.
- **Baseline:** tests **2968 (+1 skipped)** (post BL-063); branch `master` → cut `feature/bl-079`.
- **Reference:** this concept; `workspace/master.md` §3; `workspace/BacklogMaster.md` BL-079 card; cross-cards BL-094, BL-036, BL-087, BL-054, BL-062, BL-088.

### Breakout sessions
Per Concept-Master: parent + `x` suffix, own concept, parent branch, closed on integration.

---

## 10. Work Orders
One WO per implementation AP (AP-0 + AP-3 operator-DB steps: chat-direct; AP-3 file changes: implementation WO). ≤5 KiB; reference §-anchors, don't restate; fences mandatory; read-only vs implementation marked; Mirko commits.