# BL-062 — Identity, Trust & Client Topology — Concept

**Version:** v0.7 · **Date:** 2026-07-02

## Premises (read first)
- **AI-for-AI.** This concept + handoff are written by AI for AI (implementer = Claude Code). Token-efficient, but **extremely precise**: no prose for human auditors, no hedging, every claim actionable or verifiable.
- **Delegation model.** The Desktop chat is PM / architect / reviewer and does **not** implement APs itself (except trivial edits). Every implementation AP is delegated to **Claude Code** via a **Work Order** (≤ 5 KiB, references this concept by §-anchor; form per `DevelopmentconceptMaster.md` §10). AP-0 and pure git/doc steps: chat does them directly, no WO.
- **Cold-start contract.** A fresh chat with **zero memory** of prior analysis/reviews implements this BL from this document alone: do **not** redo broad/conceptual IST or re-litigate §2/§4. **AP-local verification remains required** before edits when it directly guards implementation correctness (e.g. AP-2 live capture, AP-4 target-function shape) — implement against live code, never against concept text. Frozen ground truth in §2; closed decisions in §4; resumption state in §9.
- **Gepetto may be fully down for the entire BL.** No liveness requirement; an AP may break an operational path and a later AP repair it → **no bridge/dual-source/graceful-cutover code**. The commit gate is unaffected: Golden-Path suite green per AP (coherent change, not half a bridge).
- **Scope is renegotiable.** Deferred items (§8) are not hard exclusions — reopen any of them if new information surfaces that the original decision didn't have.
- **Dependency direction (2026-07-01 inversion):** identity/topology premises are decided **here**; BL-036 consumes them → build order BL-062 first.

**Glossary:** S1 = file service (EC). M² = flow/governance router. MK = governance DB/policy. SoT = source of truth. Reviewers = ChatGPT + Gemini.

---

## 1. Context
Trigger: BL-051 AP-12 code survey found two trust gaps (S-10, S-11). Live IST (§2) shows the original "unsigned header = full access" framing was incomplete — the real posture is two-layer, two binding modes. This BL turns a frozen, partly-decorative, scattered identity/topology surface into a data-driven, honest, single-sourced one, and unblocks BL-079 + BL-036.

Four sub-goals, one code region (`MK/governance/` + `clients` table + adapter identity path), concepted together because they co-shape the schema:
I. Identity/trust contract · II. Topology flexibilization · III. Schema hygiene · IV. Read-cap coordination (**parked**, evidence-gated — §8).

---

## 2. IST — frozen ground truth (live-verified 2026-07-01; do not re-scan)

**2.1 Two binding modes.** HTTP (internal/UI): header `X-Access-Client-Id`/`X-Client-Id` (`http_common.py:54-56`) + **IP-allowlist** `validate_client_id_for_ip` (`http_common.py:78-86`), allowlist source = `service.yaml http.ip_client_binding` (YAML today). MCP (external): `ACCESS_CLIENT_ID` env var read once at process spawn (`mcp_adapter.py:162`) → M² OperationRouter. **No crypto either path.**

**2.2 Topology frozen.** 7 slots hardcoded `slots.py:32-34`, gate `is_valid_slot():37`; no `client_id` CHECK by design (`migrations/001:3-6` — SQLite can't ALTER-in a CHECK → Python-side validity); CLI edit-only (`cli.py:391-525`), `clear` never removes a row. Add-client = code change today.

**2.3 Schema hygiene.** 4 authz flags lack `CHECK IN (0,1)` (`migrations/001:28-31`) while 4 policy flags have it. `ollama_authorized`: 0 enforcement reads (only glyph `cli.py:154`). `allow_full_file`: 0 enforcement reads (`operation_router.py:344` says so); whole-read gates on the byte ceiling only.

**2.4 Governance DB.** Single SoT: `D:\Lab\Gepetto\MK\governance\data\governance.db` (schema v5). All actors resolve it by absolute `Path(__file__).resolve()` (S1 `access_service.py:234`, router `service.py:207`, gov CLI `cli.py:94`) — CWD-independent, no divergence (historical "empty clients" = transient rebuild/seed window; DELETE journaling, no WAL). **Three tables:** `_schema_version`, `_sys_metadata` (framework, re-stamped on rebuild), `clients`. **No runtime-accumulated table** (no audit/history/counters/tokens). Sole runtime writes = column UPDATEs on `clients` (`tooling.py`).

**2.5 Live client state (as of 2026-07-01; the AP-2 capture re-reads live — this is the sanity oracle).**
- 7 fixed rows. `internal_0` = **sole** `governance_authorized ∧ registry_authorized` (bootstrap singleton; visible=0; loopback). `internal_2` = worker, **two IP bindings** `127.0.0.1` + `192.168.50.197` (Spark-LAN) → binding is 1:N. `external_1` = read/write auto-approve, visible.
- Capturable deltas (not reproduced by seed/baseline): `clients.workspace_root` (3 values, incl. `external_1='d:\Lab'` lowercase) + `service.yaml` IP bindings. Authz/display/descriptions == `governance_baseline.json`.
- Audit columns `created_at/updated_at/updated_by`: no authorization weight (read surface drops them, `store.py:113-120`); **reset on rebuild — preserve via snapshot, do not replay into seed.**

---

## 3. Design

**3.0 Four axes (never conflated).** Identity = *who claims* (`client_id`). Binding = *anchored to what* (`client_bindings`). Authorization = *may do what* (authz flags/limits). Lifecycle = *active?* (`status`). Rule: every field maps to one axis + has an active enforcement consumer; no-consumer field = decoration = removed. Applied to our own additions.

**3.1 Schema hygiene (III).** Drop `ollama_authorized`; drop `allow_full_file`; add `CHECK IN (0,1)` to the 4 authz flags. Carried by the AP-2 rebuild.

**3.2 Topology (II).**
- Validation: `slots.py` frozenset → `client_id` format rule `^(internal|external)_[a-z0-9_]+$` + DB existence (Python-side).
- `client_kind` explicit column; prefix consistency by **row-level CHECK** on both columns (manual-edit-proof).
- New `client_bindings` (1:N, live-confirmed):
```
clients                                   client_bindings
- client_id PK                            - client_id FK → clients
- client_kind CHECK(internal|external)    - binding_kind CHECK(ip_allowlist|process_anchor)  ← reserved kinds NOT permitted
- status      CHECK(active|inactive)      - binding_value TEXT (store-validated)
- display_name/visible/authz/limits(+CHECK)  - status CHECK(active|inactive)
- workspace_root                          PK(client_id, binding_kind, binding_value)
```
- `binding_value` store validation (AP-1 contract / AP-3 enforce): `ip_allowlist` must parse as IP/CIDR via stdlib `ipaddress`; `process_anchor` must be non-empty ASCII-safe id; `binding_kind` inconsistent with `client_kind` rejected pre-insert.
- Lifecycle: soft-delete only (`status` flip; `registry.runtime_instances.client_id` FK, BL-079).
- Atomic create — invariant **in the STORE, not the CLI**: `create_client()` writes the row + ≥1 valid active binding in one transaction or rejects (future REST/gRPC callers hit it too).

**3.3 Identity/trust contract (I).**
```
IdentityResolution: client_id · client_kind · binding_kind · binding_status(bound|unbound|mismatch)
                  · resolved_from(header_ip|process_env) · outcome(resolved|failed) · failure(IdentityFailure|None)
IdentityFailure: UNKNOWN_CLIENT · INACTIVE_CLIENT · KIND_MISMATCH · MISSING_BINDING · BINDING_MISMATCH
               · INVALID_CLIENT_ID_FORMAT · BOOTSTRAP_PROTECTED
```
- `process_anchor` de-tautologized: binding_value ≠ client_id. External clients present a **separate** `ACCESS_ADAPTER_ANCHOR` env var; resolver checks `binding_value == ACCESS_ADAPTER_ANCHOR`. Honest label (security doc): *instance binding, not authentication proof* — no defense vs. local-host config compromise.
- Reserved `BindingKind` hard-blocked: `signed_token`/`hmac` = documented seam only; migration CHECK permits only the 2 active kinds; `create-client` rejects reserved; resolver fails hard. Crypto later = lift CHECK + add resolver branch.
- **Resolver: NO cache.** Resolve bindings directly from governance.db per request. Rationale: `create-client`/`deactivate` run in the CLI process, S1 runs separately → an S1 in-memory cache goes stale on operator mutation (write-invalidation is intra-process only) = the shadow-state this BL removes. 7 clients + local SQLite = cheap. **Fail-closed.** Cache only later, on measured need, cross-process-safe.
- Bootstrap `internal_0` (locked): hidden sole gov+reg singleton; loopback binding; **not deactivatable/renamable** (`BOOTSTRAP_PROTECTED`, self-lockout guard); a LAN governance operator is a separate internal client; 2nd gov operator = `create-client --kind internal` + `set-authz` + binding.
- 1:N binding semantics (security doc): multiple bindings = multiple network routes of the **same actor** (internal_2 loopback + Spark-LAN), **not** multiple machines on one identity; a new machine = new `client_id` unless operator-approved as the same actor. (Prevents S-10 in table form.)

**3.4 GovernanceWrapper DTO (BL-069 AP-11 andock, in scope).** Typed DTO whose fields *are* the governance-diagnostic set (`client_id`, `client_workspace_root`, `requested_path_kind`, `approval_mode`, `approval_outcome`); retires the AP-11 stringly-typed frozensets + truth-anchor (`EC/contracts/governance_diagnostics.py`). Built last (AP-5), after resolver semantics exist.

**3.5 Config-Value Durability & Restore Contract (AP-3.5 — pointer, not design).** This section is a frozen trigger only; AP-3.5's actual concept is authored in its own chat (its IST → concept → Triangle → implementation on this branch). **Concept (persisted, Triangle-final + all gates passed):** `workspace/BL-062_Identity_Trust_and_Client_Topo_AP3.5.md` (v0.4). Implementation APs 3.5a–e pending; this row stays open until they merge. **Trigger (measured, 2026-07-02):** deployment-local auth values live only in gitignored files with no durable restore channel. `service.yaml`'s example/template withhold the Spark-LAN IP `192.168.50.197` → a from-example / git-only reconstruct removes it from both gates (`allowed_ips` Layer-1 403 + `ip_client_binding` Layer-2), locking out the live `internal_2` Spark worker path (loopback + `internal_0` survive — scoped, not total). `_load_yaml` has no fallback/provisioner (`access_service.py:308-312`). After AP-4 the same gap hits `client_bindings` (B2). Contrast: `runtime.local.json` does it right (auto-provisioned `setup.ps1`, merge-loader full fallback). **Scope (broad):** all gitignored secret/value configs vs. their tracked examples + the `192.168.50.151` hardcode andock. **Conflict to resolve:** durability (survive reconstruct) vs. no-deployment-values-in-git — the form/values split (form git-durable, values gitignored-with-provisioner) is the candidate resolution. **No structural drift found** (examples are key-faithful today); the risk is value-level restore. **AP-4 blocks on this.**

---

## 4. Decisions (closed — do not reopen absent new info)

| Decision | Rationale |
|---|---|
| `allow_full_file` → retire | 0 enforcement reads; byte-ceiling suffices |
| `ollama_authorized` → drop | 0 enforcement reads |
| Topology Option A (format+existence) | minimal; meets "new client, no code change" |
| Lifecycle soft-delete only | registry FK (BL-079) → hard-delete orphans |
| `client_kind` explicit column | no truth hidden in string prefix |
| Crypto deferred, seam reserved | σ-Pivot: no consumer today; resolver is the consumer, crypto is a later binding_kind |
| Resolver NO cache | cross-process staleness = shadow-state |
| Path X (drop + rebuild) | no runtime-accumulated table (scan); deltas capturable |
| Bootstrap `internal_0` protected/loopback/singleton | live-confirmed sole gov+reg; self-lockout guard |
| DTO in scope (AP-5) | same files as AP-4; avoids a second pass |
| Review = ChatGPT + Gemini | prior rounds approved the direction; v0.7 incorporates the final required edits |
| CIDR strictness: `strict=True` | allowlist must not silent-widen; host-bit CIDR (`192.168.50.197/24`) rejected with a clear message; bare IP via `ip_address`, clean network via `ip_network(strict=True)`; no store normalization (AP-1 review) |
| `LifecycleStatus {active,inactive}` shared enum | `clients.status` + `client_bindings.status` share one value set; code enum + DB CHECK = two layers, not duplication; `BindingSpec.status = ACTIVE` replaces the AP-1 `active: bool` (AP-2) |
| Malformed `binding_value` → clear store rejection | store rejects via `is_valid_binding_value` before the invariant; not folded into `MISSING_BINDING` (AP-3) |
| Single validation source across both write faces | AP-2 capture/rebuild MUST call the same `is_valid_binding_value` before writing to `client_bindings` / seed / baseline / manifest — the migration path is not a back door around AP-3's store validation ("store guards, seed poisons" — same grant-gap class) |

---

## 5. Affected Files
- `MK/governance/migrations/00X_*.sql` (new DDL) + **extend reconstruction sources**: `seeds/*`, `governance_baseline.json` export, `classification_manifest.yaml` (B2, load-bearing).
- `MK/governance/slots.py` (format rule, AP-3), `models.py`/`store.py` (schema mirror, `IdentityResolution`, enums, atomic `create_client`, `binding_value` validation, **no cache**), `cli.py` (`create-client`+binding, `deactivate` — AP-3).
- **Dead-field removal (AP-2, same commit as the DROP per DoD — verified blast radius):** `ollama_authorized` + `allow_full_file` readers/writers/mappers in `MK/governance/models.py` `store.py` `tooling.py` `cli.py`, **and** EC `file_service/access_service.py` + `file_ops.py` (`ClientLimits.allow_full_file`) + the `EC/router` Client DTO factory + their tests. (Corrects the earlier grouping that parked the `cli.py` `ollama_authorized` drop in AP-3.)
- `EC/file_service/adapters/http_common.py` + `EC/file_service/config/service.yaml` (IP-binding YAML→DB, AP-4), `mcp_adapter.py` (`ACCESS_ADAPTER_ANCHOR`).
- `EC/contracts/governance_diagnostics.py` + `EC/file_service/access_service.py` + `routed_results.py` (DTO, AP-5).
- AP-2 capture script (Python). Security doc (AP-7).
- **BL-05V watch:** if `tooling.py` client methods exceed >10 methods / >600 lines with the lifecycle additions, split `ClientGovernanceStore` — decide in-BL, not a follow-up.

---

## 6. Work Packages

Each implementation AP (AP-1..5, 7) is delegated to Claude Code via one ≤ 5 KiB Work Order derived from its row + the referenced §2/§3 anchors. AP-0 (branch), AP-6 (smoke), AP-8 (docs/merge): chat-direct, no WO. **AP-3.5** is a Triangle-pflichtig sub-package with its own concept, run in its own chat on this same branch (§3.5).

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-062` from `master` | — |
| **AP-0b** | Authority IST + Reproducibility Scan | **DONE** (§2.4–2.5 frozen) | — |
| **AP-1** | Contract skeleton | `ClientKind`, `BindingKind` (reserved comment-only), `IdentityResolution`, `IdentityFailure`; store atomic-create invariant + `binding_value` validation; no DB writes; tests | `feat(mk): identity contract skeleton` |
| **AP-2** | Schema rebuild (Path X) | see below | `feat(mk): rebuild clients schema + client_bindings` |
| **AP-3** | Store/CLI topology | `create-client`(+atomic binding), `deactivate`, active/inactive filtering, format+existence validation; retire `slots.py` frozenset | `feat(mk): dynamic client topology` |
| **AP-3.5** | **Config-Value Durability & Restore Contract** (own concept `..._AP3.5.md` v0.4, Triangle-passed) — **DONE, merged on `feature/bl-062`** | Built the durable machine-local restore channel: `client_topology.local.json` (gitignored per-machine values, `setup.ps1` copy-if-absent) + git-durable `authz_manifest.json` (role map, not roster) + `replace_active_client_bindings` writer (existing-client, strict, snapshot-hooked; `apply_delta` routed through it, raw INSERT retired) + `apply-topology` CLI (seed→topology→authz→registry) + canonical from-scratch recovery in `master.md §3`. Form/values split resolves durability vs. no-values-in-git. `192.168.50.151` andock split out (→ AP-7 / BL-052). | `feat(mk): config-value durability + restore contract` |
| **AP-4** | Resolver enforcement | **UNBLOCKED** (AP-3.5 delivered the durable `client_bindings` SoT; the service.yaml→DB cutover no longer cements silent lockout). repoint `validate_client_id_for_ip` YAML→`client_bindings` (per-request), then **remove `service.yaml` binding** (sharp cut, no dual-source); MCP `ACCESS_ADAPTER_ANCHOR` **+ operator step to set it in the Desktop MCP config**; `client_kind`-driven mode; emit `IdentityResolution`/failures; bootstrap-protection; fail-closed. **`client_kind`↔`binding_kind` consistency is AP-4's job** (writer is deliberately kind-agnostic; migration 006 has no such CHECK — do not add one to the writer). **External IP→anchor transition:** live `external_1`/`external_2` are `ip_allowlist` rows (`::1`), carried lossless — AP-4 decides the move to `ACCESS_ADAPTER_ANCHOR` (`process_anchor`) + migrates those rows. Cross-DB FK: registry `runtime_instances.client_id`→`clients` (`internal_2`); treat `client_bindings` as live SoT post-cut. | `feat(ec): identity resolver` |
| **AP-5** | GovernanceWrapper DTO | define DTO; migrate `access_service`/`routed_results` off frozensets; retire truth-anchor | `refactor(ec): typed governance wrapper` |
| **AP-6** | Live-Smoke + anchor cutover | **DONE (live 2026-07-03).** externals migrated `ip_allowlist`→`process_anchor` (external_1=`claude-desktop-01`, external_2=`chatgpt-01`); `apply-topology` run live against governance.db (v6, snapshotted); `external_1` (Claude Desktop) reconnected through the new gate = end-to-end proof; internal_0/internal_2 unaffected; fail-closed proven (a stale `ip_allowlist` row produced KIND_MISMATCH until the live apply). Runbook: `ANCHOR_RUNBOOK.md`. **Lessons:** `apply-topology --check` writes nothing (a `--check`-only run left the DB stale → self-lockout); a crashed-at-init adapter needs a re-spawn (the per-request no-cache read only helps a *live* adapter). | `feat(mk): BL-062 AP-6 anchor cutover rehearsal + runbook + desktop template` |
| **AP-7** | Findings collector | triage finds from AP-1..6. **Fix here only if** (a) directly caused by BL-062, or (b) in a BL-062-touched file and < one AP. Anything needing new design / cross-domain contract / > one AP → backlog (existing item or new BL, scope-estimated). | `chore(mk): bl-062 findings cleanup` |

**AP-7 collected finds (from AP-3.5 implementation):**
1. **Seed reduction + internal_2 authz row.** Reduce `001_all_slots.sql` from the 7 legacy slots to `internal_0` bootstrap singleton (non-bootstrap clients come from the topology file + manifest; safe per AP-3.5 IST — external_3/internal_1/internal_3 zero refs, external_1/2 config+baseline only, internal_2 via topology). ~~Also fix the dormant `001:37` internal_2 authz inversion~~ — **AP-7 verified STALE:** `001_all_slots.sql:37` already seeds internal_2 as `worker=1, gov=0, reg=0` (correct per R2.3, matches live DB + `test_seed_internal_2_has_worker_authorized`); the §11 "governance=1" claim does not hold against the current seed, nothing to fix. **Seed reduction itself → BL-088** (AP-7 grep: 33 files build on the 7-slot seed via `make_test_governance_db`; > one AP, needs a test-fabric change first). See AP-3.5 concept §11.
2. **`apply_delta` test coverage gap.** The `apply_delta` → `replace_active_client_bindings` route has no unit test that calls `apply_delta` (the AP-3.5a kind-check bug would have stayed pytest-green; only the rehearse path caught it live). Add a unit test on the route so it can't silently break. Directly BL-062-caused, likely < one AP → fix here.
3. **Empty-string ENV loader inconsistency (pre-existing, config domain).** `config/loader.py` merge treats `GEPETTO_SPARK_ENDPOINT=""` as an override setting the endpoint to `""` (`env_value is not None`), while the AP-3.5d-warn detection treats empty-string ENV as *no* override (truthiness). Harmless to the warning, but the two layers interpret empty-string ENV differently — latent. Pre-existing, not BL-062-caused; if > trivial, andock to a config BL rather than fixing here.
| **AP-8** | Docs + Merge | master.md + BacklogMaster, `--no-ff` merge, tag | `docs: BL-062 complete` |

**AP-2 detail (Path X — no coordinator/PRAGMA-toggle/expand-contract; all were liveness machinery):**
```
1. CAPTURE live delta via a small deterministic Python script → JSON, byte-exact (incl. lowercase 'd:\Lab', no normalization):
   clients.workspace_root (3 values) + service.yaml http.ip_client_binding (→ client_bindings)
2. EXTEND reconstruction sources (B2 — acceptance criterion): new migration DDL (drop dead fields, authz CHECKs,
   client_kind + row-CHECK, status, client_bindings) + seeds/* + governance_baseline.json export + classification_manifest.yaml
   carry the new shape AND the captured delta
2.5 REHEARSE before any drop: build a TEMP governance.db from migration + extended seed/baseline + captured delta;
   PRAGMA integrity_check + foreign_key_check + data-reconciliation vs. live capture; proceed only on green (test on a copy)
3. REBUILD authoritative DB: pre-drop snapshot (BL-054, --db governance) → drop → migrate up → seed/baseline import
4. VERIFY: integrity_check + foreign_key_check + reconciliation; internal_2 keeps both IPs; every client's authz/workspace_root/bindings present
```
B2 is load-bearing: the rebuild *is* the migration path → the reconstruction sources must carry the new shape or the next routine reconstruct silently reverts AP-2.

---

## 7. Testing

**Golden-Path suite** (commit gate per AP):
`.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto` (delete `C:\Temp\pytest-gepetto` if stale).

**Simulated smoke (AP-6, pytest; patch `os.environ` for MCP anchor sim):** internal_0 loopback ok; internal_2 resolves from **both** live IPs; `internal_proart` correct IP ok / wrong IP → `BINDING_MISMATCH`; `external_claude_desktop` correct `ACCESS_ADAPTER_ANCHOR` ok / wrong → `BINDING_MISMATCH`; deactivated → `INACTIVE_CLIENT`; internal client + process_anchor binding → `KIND_MISMATCH`; prefix≠kind → rejected/`INVALID_CLIENT_ID_FORMAT`; bad `binding_value` (IP/CIDR/empty anchor) → store-rejected; reserved `binding_kind` → `MISSING_BINDING`/create rejects; concurrent create+resolve → atomic; registry ref to deactivated client → not auto-orphaned, operationally blocked.

**Manual verification (from ProArt P16, which controls Spark):** after AP-4, drive a real worker op from the Spark `internal_2` path → confirm it resolves via the DB binding at the Spark-LAN IP (cross-host, the live 1:N case). Optionally issue a direct call from the Spark to inspect the router's identity response when a resolution edge needs confirming.

---

## 8. Deferred (renegotiable, not hard exclusions)
- **Sub-Goal IV (read-cap coordination):** parked unless the BL-026-close-smoke Stage-2 truncated-read failure fires (no evidence it did). AP-2 adds no `max_bytes` coordination column but must not preclude one.
- **Crypto build:** seam defined (reserved `BindingKind`), not built — reopen on a real untrusted-network / multi-external-adapter driver.
- Out of scope now: wire TLS, audit-log format.

---

## 9. Handoff (cold-start contract — the next chat resumes from here)

**Status:** concept APPROVED by ChatGPT + Gemini (v0.4→v0.5). Ready to implement. No open blockers for AP-1.

**What is decided (do not reopen):** the §4 table. Most-likely-to-be-reopened-in-error: (a) the resolver has **no cache** — this is deliberate (cross-process staleness), not an oversight; (b) AP-2 is **drop-and-rebuild** (Path X), safe because governance.db has no runtime-accumulated table (§2.4); (c) crypto is **deferred with a defined seam**, not forgotten.

**What is frozen ground truth (do not re-scan broadly):** §2 (SoT path, three-table structure, 7-client state, the two capturable deltas, the two binding modes). Two read-only IST work orders (Authority + Reproducibility) already produced this; re-running the broad scan is waste. AP-local checks still apply: AP-2 captures live before drop; AP-4 confirms the target function shape before editing.

**What is open:** (1) AP-0–AP-6 **all DONE** (incl. the live anchor cutover — `apply-topology` ran live, external_1 reconnected). (2) **Remaining pre-merge operator step (before AP-8 close):** confirm the UI empty-`workspace_root` warning badge (the `apply-topology` live run is now done). (3) **AP-7 finds:** from AP-3.5 — seed reduction to the `internal_0` bootstrap singleton (incl. the dormant `001:37` `internal_2` authz inversion), `apply_delta`→`replace_active_client_bindings` unit-test gap; from AP-5 — value-set enumization deferred to **BL-086** (not AP-7); the `192.168.50.151` andock → **BL-052**.

**What comes next:** **AP-7** (findings collector) — triage the AP-3.5 finds above (fix in-scope ones per the (a)/(b) rule; anything > one AP → backlog, already routed to BL-086/BL-052). Then **AP-8** (docs + `--no-ff` merge + tag), preceded by the UI-badge check.

**Sequencing note:** AP-1→AP-3 build in order (contract → migration → logic). **AP-3.5 (Config-Value Durability, own chat/concept, Triangle) runs before AP-4 and blocks it.** Then AP-4 → AP-5 → AP-6 smoke → AP-7 collector → AP-8 close. Each AP: Golden-Path green before commit; Mirko runs git/pytest/smoke.

**Baseline:** tests 2508 (post-BL-083); branch `master` → cut `feature/bl-062`.

**Reference files:** this concept; `workspace/master.md` §3 (Golden Paths) §6 (Current Ops); `workspace/BacklogMaster.md` BL-062 card (+ the 2026-07-01 IST-correction on S-10/S-11); downstream cards BL-079, BL-036.