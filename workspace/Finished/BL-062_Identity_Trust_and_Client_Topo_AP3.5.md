# BL-062 AP-3.5 — Config-Value Durability & Restore Contract — Concept v0.4 (final)

Status: v0.4 FINAL (chat artifact, not committed). Branch `feature/bl-062`. Blocks AP-4.
Triangle-converged + final-round approved (Gemini clean; ChatGPT approve-after-one-rework,
folded); six read-only IST passes grounded. 4b/4c mental checks verified against **live
code** (§14). Target-Architecture check pending (Lifecycle Step 4 final validation).

---

## 1. Problem (the disease)

Deployment-local **auth values** (LAN IPs, anchors) and the **client roster** live only
in gitignored state (governance.db) with **no git-durable restore channel**. A git-only
reconstruct (`migrate up` + seed) rebuilds the *form* (schema) but not the *values* →
`client_bindings` empty, `workspace_root` NULL, non-bootstrap authz lost.

Result: not total self-lockout — `internal_0` loopback survives, operator keeps recovery
access — but a **scoped lockout** of the Spark-LAN worker path and every non-bootstrap
client, silent until first access. Measured, reproducible (IST 2026-07-02).

Two tiers, one disease:
- **Config tier** — `service.yaml ip_client_binding` withholds `192.168.50.197` in its
  tracked example → from-example restore locks out `internal_2` at Layer-1. Transient:
  AP-4 removes `service.yaml` as an auth source.
- **DB tier** — `client_bindings` (governance.db, gitignored) is the post-AP-4 SoT.
  From-git reconstruct yields empty bindings → fail-closed. This is the durable target.

Separately in scope (operator decision, kept in AP-3.5, strictly decoupled): the
`192.168.50.151` Spark-endpoint hardcode in tracked `runtime.json` — a *different,
smaller* illness (already has a values channel, fails degraded not closed).

---

## 2. Resolution — form/values split (G1, Triangle-confirmed)

The conflict is **durability** (values survive a reconstruct) vs. **no-secrets-in-git**
(LAN IPs / anchors never enter shared sources). Resolution, modeled exactly on the
existing `runtime.json` + `runtime.local.json` pattern:

**Git-durable (the form):**
- Schema (migration 006) — the shape of `clients` / `client_bindings`.
- `internal_0` bootstrap seed — the protected recovery singleton only.
- **authz manifest** (new, git-durable) — a role map, NOT a roster (§4).
- Template + apply mechanism + validation rules.

**Machine-local (the values), gitignored, auto-provisioned, full-fallback:**
- `client_topology.local.json` — the per-machine active roster + values:
  `{active clients: client_id, client_kind, bindings, workspace_root}`.

**Rejected alternatives (with reason):**
- *Snapshot as hard precondition* — the status-quo governance recovery is snapshot-only;
  snapshots are local/gitignored, so a fresh clone has none. It is the gap this AP fixes,
  not a competing resolution.
- *Encrypted values in git (SOPS/git-crypt)* — key-management overhead; local key ⇒ fresh
  clone still broken; travelling key ⇒ encryption is theatre. Toxic for a solo-operator
  file-reconstruct model.
- *OS keystore / DPAPI* — destroys simple file-based reconstruct, platform-dependent.
- *LAN IP committed as "not really secret"* — discipline erosion (Coding-Invariant #7);
  today an IP, tomorrow an anchor.

**Naming rationale:** the file carries roster *and* values, so `client_bindings.local.json`
would be a lie. `client_topology.local.json` is honest — it declares which clients exist
and how they bind.

---

## 3. The machine-local file

**Path (F1-decided):** `Gepetto/MK/governance/config/client_topology.local.json`
(gitignored) + `client_topology.local.template.json` (git-tracked, bootstrap-only).

- **Ownership (IST F1.4, Coding-Inv #2):** placed under `MK/governance/` because it
  provisions governance.db state (`clients`, `client_bindings`, `workspace_root`) and is
  read only by `GovernanceTooling` / the MK CLI at provision time — never by
  `EC/file_service` at runtime (which consumes only `governance.db`). Placing it under
  `EC/file_service/config` would invite exactly the coupling the §9 fence forbids.
  `config/` (new dir) not `data/`, to keep the git-tracked template out of the
  `*.db`-scoped runtime data dir.
- **Gitignore (IST F1.3):** needs a NEW exact-path entry (no `*.local.*` glob exists;
  the MK ignores at `.gitignore:142-143` are `*.db`-only). Mirror the `runtime.local.json`
  precedent (`.gitignore:97`). The paired `*.template.json` stays tracked.
- **setup.ps1 seam (IST F1.2):** copy-if-absent block inserted in step [10/11],
  immediately after the `runtime.local.json` block (`setup.ps1:~673`). ASCII-only, no BOM.

```json
{
  "version": 1,
  "clients": [
    {
      "client_id": "internal_0",
      "client_kind": "internal",
      "workspace_root": null,
      "bindings": [
        { "binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active" }
      ]
    }
  ]
}
```

- `version` field — forward-compat, mirrors `runtime.local.json`.
- Template = **bootstrap-only** (`internal_0` loopback). No LAN IP, no external anchors,
  no `internal_2`. A fresh clone is governance-reachable, not falsely complete.
- Live deployment file declares the real active roster:
  `internal_0` + `internal_2` (Spark) + `external_1` (Claude/MCP); planned
  `internal_1` (ProArt) + `external_2` (ChatGPT) drop in with no channel change —
  roster-agnostic by construction.
- Load semantics: missing live file = non-fatal → template fallback. **Fallback shape (AP-3.5b, refined vs. `config/loader.py`):** loader.py has a *required base* (`runtime.json`, raises if missing) + *optional override*; topology has no required base of that kind — the **tracked template plays the base/floor role**. So: live file absent → non-fatal template fallback with `template_only=True` + `source_path` (the signal AP-3.5c reads for the `LOCAL_TOPOLOGY_TEMPLATE_ONLY` marker — the loader is the only place that knows the fallback fired); template itself missing → raise (broken repo, not a normal clone); present-but-corrupt (either file) → raise, distinct from absence. UTF-8, `json.load`.
- **Field scope (Decision B):** only per-machine data lives here — `bindings`,
  `workspace_root`, and client existence (`id`/`kind`). Universal fields (authz, kind
  policy, `visible_in_ui`) do NOT live here; they come from seed/schema/manifest. Keeps the
  local file honest and small ("AP-scope follows the disease").
- **Active-only (E5):** the file declares **only active clients**. There is NO `status`
  field. Deactivation is managed via `GovernanceTooling`/CLI, not by removing entries. A
  client absent from the file is not provisioned — it is *absent*, not deactivated.
- `workspace_root` is carried at **provision time only** (E7) — it seeds the bootstrap
  value on reconstruct. Runtime changes are NOT written back here (§7).
- **Lifecycle (R1.4.4):** Productive — active consumer is the apply step (§6), same commit.

---

## 4. The authz manifest (git-durable) — a role map, NOT a roster

`Gepetto/MK/governance/authz_manifest.json` (committed) — the "baseline-import arm" that
governance lacks today (RUNBOOK:17). It maps existing clients to their universal authz role.

```json
{
  "version": 1,
  "roles": {
    "internal_0": { "required": true,  "worker": false, "governance": true,  "registry": true },
    "internal_2": { "required": false, "worker": true,  "governance": false, "registry": false }
  }
}
```

**Source-of-truth boundary (R1.1.1 — Befund 2):** the **canonical runtime owner** of authz
is the DB column (`clients.{worker,governance,registry}_authorized`) — that is what the gate
reads at request time (`http_common.py:351`, IST Fact 2). The manifest is a git-durable
**provisioning/repair input**, applied only at reconstruct/provision time via `set_authz_flag`
(MK-authorized tooling, R1.1.3). It is **not** a parallel runtime truth source; the gate
never reads it. This keeps a single runtime owner (avoids the R1.1 two-source trap that bit
`worker_capable`).

**Semantics (E1 — it is not a second roster):**
- The manifest NEVER creates clients. It only applies authz roles to clients that already
  exist after seed + topology apply.
- Per-entry `required` flag: a manifest entry whose client is **missing** at apply time is
  **fatal** if `required: true` (the bootstrap singleton must exist), a **warning** if
  `required: false` (an optional client this deployment doesn't provision).
- **Context-dependent requiredness (must be explicit in the WO):** `required: false` means
  *not required by the governance topology itself*. The full-system restore pipeline may
  still hard-require the client downstream — e.g. `internal_2` is manifest-optional but the
  registry baseline import (§6 step 4) FK-fails without it. So a missing `internal_2` is a
  manifest **warning** at step 3 and a **fatal** at step 4. That is intended fail-loud, not
  a contradiction; the WO states both so an implementer doesn't "fix" the warning-then-fatal.

**Precedence (E2):** for authz roles the **manifest is authoritative at reconstruct** — it
repairs/re-asserts the universal roles. Seed establishes only the bootstrap minimum for
`internal_0`. If seed and manifest disagree, the manifest wins — **except** bootstrap-
protection invariants (`internal_0` governance/registry may never be stripped).

**Enforces R2.3 (Befund 3):** `Governance_Process` R2.3 mandates `governance_authorized` /
`registry_authorized` default-denied, granted only to the operator slot. The manifest IS the
reconstruct-time enforcement of R2.3: `create_client` sets all authz to 0 (default-denied),
then the manifest grants explicitly and only per R2.3. `governance: true` restricted to
`internal_0` matches the enforced `/ops/*` gate (IST Fact 2). Consequence: the dormant seed
bug (`001:37` gives `internal_2 governance=1`) is **an R2.3 violation, not cosmetic** — the
manifest neutralizes it on any from-scratch reseed. Live DB confirmed clean
(`worker=1, gov=0, reg=0`), so this is a durability guarantee, not an active live fix.

**`internal_0` worker flag (AP-3.5c IST, verified vs. live code):** the shipped manifest sets
`internal_0 worker:false`, but the live `internal_0` currently carries `worker_authorized=1`.
The first live `apply-topology` run strips it to `0` (gov/reg preserved) — the intended R2.3
correction (operator/bootstrap slot ≠ worker), idempotent thereafter. Verified NOT load-bearing:
the `worker_authorized` gate is capability-based with no hardcoded id (`http_common.py:367`);
the worker-self routes (`/ops/pending/{id}`, `/ops/sessions/self/poll`) are served by the
worker bee = `internal_2`, not `internal_0`; the UI never calls `self/poll` and reads pending
via the governance path (which `internal_0` holds). Safe to apply live; a UI smoke after the
first run is the belt-and-suspenders check for an authz change on the operator slot.

**Lifecycle (R1.4.4):** Productive — consumed by the apply step.

---

## 5. The writer — `replace_active_client_bindings` (Writer-Sanity, Triangle-confirmed)

New method on `GovernanceTooling` (the single SQL writer, KR-15), placed after
`deactivate_client` (~`tooling.py:491`). Closes the gap: today `create_client` writes
bindings only at creation, and AP-2's `apply_delta` writes `client_bindings` via
un-encapsulated raw INSERT (validated but no tooling method, no snapshot hook).

Signature (shape):
```
replace_active_client_bindings(client_id, bindings: Sequence[BindingSpec], *, actor) -> None
```

**Role boundary (E3 — no create creep):** this method is NOT a provisioning writer for new
clients. `create_client` remains the ONLY path for client creation. The topology apply step
(§6) orchestrates both; the writer itself is existing-client-only. An executor must not make
`replace` create-capable.

**Hard rules:**
- `_require_existing_client` — no implicit client creation.
- `is_valid_binding_value(strict=True)` on every value — no host-bit CIDR via restore
  (live gate confirmed at `capture_delta.py:181-183`).
- **NO `client_kind` ↔ `binding_kind` consistency check** — kind↔binding is a **resolver concern (AP-4)** per the frozen §4 decision + migration 006 (which deliberately has no such CHECK). AP-2's delta legitimately carries external clients bound by `ip_allowlist` (`external_1`/`external_2` → `::1`) until AP-4 migrates them to `process_anchor`. The writer validates the *value* (via `is_valid_binding_value`), not the role–binding *combination*. Enforcing kind-consistency here would reject those externals and break the AP-2 rebuild path — and the full-suite would stay green (no test calls `apply_delta`), i.e. green tests / broken live. Consistency is enforced at the resolver in AP-4, not on this write face.
- **All-or-nothing transaction (this is the in-flight safety net)** — the mutation runs
  inside a transaction with ROLLBACK on any failure; a half-replaced binding set is
  impossible. This — not a pre-snapshot — protects the risky change.
- **`internal_0` loopback unremovable** — pre-check before the delete; restore path may not
  strip recovery access.
- **Reject `replace(active_client, [])`** — refuses to leave an *active* client with zero
  bindings (self-lockout guard). Writer guard, NOT a global system invariant.
- Idempotent — re-applying the same local file produces no drift.

**Snapshot semantics (Befund 1 — corrected against live code):** Gepetto's snapshot hook
`_fire_snapshot_hook` (`tooling.py:135-148`) is **post-success, best-effort, never-raises**
(BL-054 B3: "a snapshot failure must not fail the governance write"). `create_client` fires
it *after* the successful commit (`tooling.py:491`). The new method follows the **same
established pattern**: fire `_fire_snapshot_hook("replace_active_client_bindings")` on the
success path, after commit. There is **no pre-mutation snapshot** — that would diverge from
the live convention and add infrastructure with no consumer (σ-pivot). The transaction is the
in-flight safety; the post-success snapshot curates the new good state for binary-snapshot
recovery. *(This overrides ChatGPT's "snapshot before mutation" advice — IST wins: the codebase
has one snapshot convention and it is post-success.)*

**Status handling (E6 — delete+insert):** the topology file declares the absolute desired
state. Within the atomic transaction, **delete all existing bindings for the client, insert
exactly what the file declares** — all as `active`. A binding has no inbound FK, so soft-
delete (status-flip to `inactive`) would only accumulate ghost rows (a latent surface — an
old IP flipped back to active). Delete+insert gives true idempotence without ghost state.
(Contrast: the *client* axis keeps soft-delete — `deactivate_client` — because 16 registry
rows FK to the client. The flip belongs on the client axis, not the binding axis.)

`apply_delta` (AP-2) then routes through this method instead of the inline INSERT —
retires the AP-2 encapsulation debt in the same commit (σ-consumer: the real consumer is
the apply step). **Lifecycle (R1.4.5):** the raw INSERT is Deprecated-with-replacement,
retired in the same commit its replacement lands.

---

## 6. The apply step + ordering (FK-critical)

New post-seed provisioning step, structurally like the `runtime.local.json` merge but for
governance. Reads `client_topology.local.json`, and per declared client:
- client missing → `create_client(id, kind, bindings)` + `set_workspace_root` when the file's value is non-null (AP-3.5c correctness: a from-scratch-created client with `workspace_root=NULL` is rejected by S1, defeating the reconstruct; null = leave runtime SoT untouched, E7);
- client exists → `replace_active_client_bindings` + `set_workspace_root`;
- then apply the authz manifest via `set_authz_flag`; never raw INSERT.

**Ordering constraint (IST-forced; R1.1.8 cross-DB FK at tooling layer):** registry
`runtime_instances.client_id` is a cross-DB FK to `clients` — all 16 registry baseline rows
bind to `internal_2`. A registry import against an `internal_0`-only governance DB fails 16
FK validations. Therefore:

```
1. governance seed        → internal_0 (bootstrap)
2. topology apply         → internal_2 (+ bindings, workspace_root), external_1, …
3. authz manifest apply   → internal_2→worker, internal_0→gov/reg
4. registry baseline import  (FK to internal_2 now satisfied)
```

This keeps `internal_2` out of the git seed (roster-agnostic) while guaranteeing it exists
before the registry needs it.

**Sequence idempotency (Coding-Inv #8):** the whole sequence is re-runnable — seed is
insert-or-ignore, topology apply is delete+insert per client (§5) + idempotent authz flags,
registry import is FK-checked. Re-running against the same inputs produces no drift. No
correlation-ID path is introduced (provision-time, not a live cross-service call).

**authz at create (repeat for AP-3.5c — do not shortcut):** `create_client` creates clients
**authz-default-denied** (all flags 0; IST B1). The manifest is the **only** grant step. An
implementer must NOT create `internal_2` directly as `worker` "because we know it is one" —
that reintroduces a special path and defeats the single-grant model.

**Apply trigger — explicit CLI command, NOT setup.ps1 automation (decided):**
- The command lives in the **governance CLI** (`MK/governance/cli.py`, new top-level group
  beside `inspect-schema` — e.g. `apply-topology`), because it provisions governance state
  and writes through `GovernanceTooling` (Semantic Ownership #2, KR-15). `seed` lives on the
  **persistence CLI** (`python -m Gepetto.persistence seed --db governance`; IST D3) — each
  domain keeps its own command; the recovery sequence chains them.
- No `setup.ps1` auto-apply: `setup.ps1` does NOT bootstrap the governance DB today (IST
  F1.2), and auto-apply would (a) introduce a governance-DB automation paradigm that doesn't
  exist, (b) mutate auth state without a conscious operator trigger (G2 "explicit > implicit"
  for an auth surface), and (c) *hide* the discoverability gap below rather than close it.
  `setup.ps1` stays responsible only for the **copy-if-absent of the template** (pure file
  provisioning, no DB mutation); *applying* is the CLI step.
- (Provision-time apply runs before any sessions exist, so R2.4 session-revocation on
  `set_workspace_root` is moot here.)

**Discoverability — the canonical recovery sequence (IST D1/D2 finding → AP-3.5c deliverable):**
IST found **no canonical from-scratch recovery path exists today** — the knowledge is
scattered and uncross-linked: `master.md §3` has only a resilience command table (no
`migrate`/`seed`; `master.md:264` even states "governance snapshot-only"), `CLAUDE.md` has
one-liners, and `REBUILD_RUNBOOK.md` is an **orphan** (nothing references it) documenting the
*in-place* rebuild, not from-scratch. A from-scratch `migrate → seed → apply-topology →
registry-import` sequence is written nowhere live. An `apply-topology` command nobody can
find is a stub. Therefore AP-3.5c **authors the canonical from-scratch recovery sequence** in
`master.md §3` — the full chain, as a discoverable numbered list, linked from where the
operator already looks (the §3 Database Resilience block). This is not scope creep: the
`apply-topology` step is meaningless in isolation (it is step 3 of a chain whose steps 1/2/4
stand nowhere together), and AP-3.5 is the moment the chain first becomes constructible
(the manifest is the missing seed-arm). Registry baseline import (step 4) also has no
documented operator home today (only `persistence/cli.py:731 _registry_seed_restore`
internal) — the sequence gives it one.

---

## 7. Recovery contract (G2, Triangle-confirmed: A + loud warning)

Fresh clone with no `client_topology.local.json`:
- `setup.ps1` provisions from the **bootstrap-only template** → system boots
  degraded-but-reachable; `internal_0` loopback works, everything else awaits provisioning.
- Non-fatal. Never silent lockout; loopback/`internal_0` always survives.

**The warning must be multi-surface (not a one-shot setup echo):**
- `setup.ps1` emits a clear warning when template-fallback fires.
- the apply step emits a clear warning.
- `apply-topology --check` (read-only) shows a `LOCAL_TOPOLOGY_TEMPLATE_ONLY` marker; the mutating run shows it too. (AP-3.5c: there is no standalone `governance status` verb — `status` lives on the persistence CLI, a fenced domain — so the passive `--check` flag realizes the third surface without a cross-domain edit.)
- *(Deferred, `NEEDS-EPOPTIS-CONTRACT`:* a health/status degraded flag — crosses into the S1
  health surface, different component. Andock note, not built here.)*

**active-but-unbound = defined degraded state (E4 — bootstrap-only framing):**
- With the bootstrap-only seed, after seed there are NO non-bootstrap clients — only
  `internal_0`, which has its loopback binding.
- A missing topology file means non-bootstrap clients are **absent**, not active-but-unbound.
- Active-but-unbound is allowed only as a **transient** state during apply, or while the
  legacy 7-row seed still exists before the AP-7 seed reduction. Not a standing target state.
  We do NOT reopen AP-2's committed seed status semantics.

**workspace_root runtime truth (E7; satisfies R1.2.2/R1.2.3/R1.1.6):** governance.db is the
SoT for runtime `workspace_root` changes; the topology file carries only the provision-time
value. The UI shows the DB value honestly, including empty, and warns on empty (§10,
AP-3.5e) — so a lost/empty root after a snapshot-less reconstruct is *visible*, never
silently wrong. No UI→file write-back (that would turn a config-as-code artifact into a
transactional store and blur the SoT boundary — and violate R1.2.2).

**Durability boundary — honest scope of the guarantee (required rework, folded):**
`workspace_root` is **provision-time durable only**, NOT runtime-edit durable. The topology
file restores the *provisioned baseline* value, not necessarily the latest runtime edit.
governance.db remains the runtime SoT. A snapshot-less reconstruct after a runtime-only
`workspace_root` edit may restore an older/null provision-time value; AP-3.5 makes that loss
**visible** via UI/CLI warning but does **not** claim last-edit durability, and the warning
does not restore the last runtime value. Last-edit durability would require a separate
governed export/write-through mechanism (own BL) and is deliberately out of scope — AP-3.5
does not create a bidirectional config store. (`client_bindings` are fully durable via the
topology file; only `workspace_root` carries this provision-time-only caveat, because it has
a runtime UI-edit path that bindings do not.)

---

## 8. G3 — the `192.168.50.151` andock (operator: kept in AP-3.5, decoupled)

Distinct, smaller illness. The value has an existing **override channel** (`runtime.local.json`
+ `GEPETTO_SPARK_HOST`/`_ENDPOINT` ENV) — but that channel is local + gitignored; it is an
override channel, **NOT a git-durable value store** (correction: v0.1–v0.3 loosely called this
"already has a values channel", which conflated override with durability — Mirko flagged the gap).

**Durability boundary (honest, parallels E7 `workspace_root`):** the real Spark IP is
**operator-local durable only while `runtime.local.json` (or an operator backup) survives**.
After a snapshot-less reconstruct with no local file, Gepetto starts **degraded without Spark**.
This is accepted — unlike bindings, the failure is **degraded + visible**, not **auth-closed +
silent**. That difference (visible-degraded vs. silent-lockout) is exactly why the Spark IP does
NOT get the durable governance channel and bindings do. Full runtime-endpoint durability, if ever
needed, belongs to BL-036 / a deployment-config BL — not this auth-restore AP.

**Decision (A+, not C):** keep the no-machine-values-in-git rule (already written in `master.md`:
no machine-specific IPs/hostnames in git-committed config; safe default `127.0.0.1` degraded).
The committed config must NOT carry the real Spark LAN IP — only a safe degraded default /
placeholder; the real value lives in `runtime.local.json` / ENV. C (leave the IP in committed
`runtime.json` because "it's not a secret") is rejected: it's not about secrecy but
**deployment portability** — a fresh clone would inherit this machine's LAN address — and it
would violate the existing `master.md` rule.

This is a **Coding-Inv #9 fix** (no hardcoded machine IP/endpoint in tracked config).
AP-3.5d is purely mechanical: scrub the committed IP → safe placeholder; the real value comes
from `runtime.local.json`/ENV. **No new runtime-config architecture**, no coupling to the
bindings channel (hard fence). **But the fallback must not be silent:** when the endpoint
resolves from the committed default/placeholder rather than local/ENV, setup/start emits a clear
warning (a runtime-status degraded-config marker is a deferred `NEEDS-EPOPTIS-CONTRACT` item, not
built here). Own small sub-AP, blocks nothing.

---

## 9. Scope fence (elevated)

**Restore channel yes, second identity source no.** AP-3.5 builds the durable restore
channel for `client_bindings` (the DB SoT). It must NOT stabilize `service.yaml` as a
productive IP-allowlist mechanism — AP-4 removes that. No dual-operation. This protects the
AP-3.5 / AP-4 boundary and matches BL-062's no-bridge-code premise.

---

## 10. AP breakdown (implementation APs, one Work Order each)

- **AP-3.5a** — authz manifest (role-map, `required` flag, manifest-wins precedence,
  R2.3-conformant) + `replace_active_client_bindings` writer (hard rules, delete+insert,
  post-success snapshot); route `apply_delta` through it (retire raw INSERT).
- **AP-3.5b** — `client_topology.local.json` schema + template (bootstrap-only) under
  `MK/governance/config/` + new gitignore entry + loader/merge (missing = non-fatal) +
  `setup.ps1` copy-if-absent (ASCII/no-BOM).
- **AP-3.5c** — post-seed apply step + ordering (seed→topology→authz→registry) as a new
  `apply-topology` command on the **governance CLI** (not setup.ps1 auto-apply) + multi-
  surface warning + `LOCAL_TOPOLOGY_TEMPLATE_ONLY` marker + **authors the canonical
  from-scratch recovery sequence in `master.md §3`** (the full chain, discoverable + linked;
  the path that does not exist today per IST D1/D2).
- **AP-3.5d** — `192.168.50.151` scrub (decoupled, mechanical; #9 fix).
- **AP-3.5e** — UI empty-`workspace_root` warning (F2-sized SMALL: client-side JS in
  `governance-panel.js`, reuse `el-badge-degraded` CSS; data already in the DTO). Must test
  `workspace_root` emptiness explicitly — NOT the existing `is_bound` (which derives from
  `display_name`, IST F2.3). No backend/DTO change.

Each: Golden-Path green (commit gate) → Mirko commits (PowerShell-safe block) → branch-end
Live Smoke. Order 3.5a → 3.5b → 3.5c; 3.5d and 3.5e independent.

---

## 11. Andock notes (into target cards, not a collector)

- **AP-7 (BL-062 collector):** seed reduction — remove the 6 legacy rows from
  `001_all_slots.sql` (external_1/2/3, internal_1/2/3), reduce git seed to `internal_0`
  bootstrap singleton. Safe per IST: external_3/internal_1/internal_3 = zero references;
  external_1/2 = config+baseline data only; internal_2 = provisioned via topology file.
  **Also correct the `001:37` internal_2 authz inversion — it is an R2.3 violation**
  (governance granted to a non-operator slot), not cosmetic; defused by the manifest, but the
  seed row itself should be fixed at reduction. Roster then comes from topology file + manifest.
- **AP-4 seam:** external→`process_anchor` move touches
  `http_common.validate_client_id_for_ip` + `service.yaml.ip_client_binding` for external
  ids; no seeded-external presupposition beyond current config/baseline. Seed reduction of
  external_1/2 changes their denial reason (reserved→unknown_client) until AP-4 lands.

---

## 12. Guardrails (recap)

- Never put deployment IPs/anchors into git.
- Loopback / `internal_0` recovery access intact under every restore path.
- Golden-Path green per AP (commit gate); Mirko commits (PowerShell-safe blocks).
- Work Orders to Claude Code ≤ 5 KiB, referencing this concept by §-anchor.
- On completion: return handoff to the BL-062 chat so AP-4 can proceed.

---

## 13. Decision log (v0.1 → v0.2)

- **E1** authz manifest is a role map, never a roster; `required` flag; missing+required=fatal,
  missing+optional=warning. (§4)
- **E2** manifest authoritative for authz on reconstruct; seed = bootstrap minimum; manifest
  wins on conflict except `internal_0` bootstrap-protection. (§4)
- **E3** `replace_active_client_bindings` is existing-client-only; `create_client` sole
  creation path; apply orchestrates both. (§5)
- **E4** active-but-unbound reframed to bootstrap-only model; absent≠unbound; unbound only
  transient / pre-AP-7. (§7)
- **E5** topology file declares active clients only; no `status` field; deactivation via
  tooling. (§3)
- **E6** writer status handling = **delete+insert** for bindings (no inbound FK → no ghost
  state); soft-delete stays on the client axis. (§5)
- **E7** `workspace_root` = provision-time only; governance.db is runtime SoT; no UI→file
  write-back; UI shows DB truth incl. empty + warns on empty. (§7, §10 AP-3.5e)
- **F1** path = `MK/governance/config/` (MK-owned; new dir; new exact-path gitignore entry;
  setup.ps1 seam after runtime.local.json block). (§3)
- **F2** UI warning = SMALL, pulled in as AP-3.5e (client-side only). (§10)

---

## 14. Quality-gate findings log (4b/4c, v0.2 → v0.3 — verified vs. live code)

- **Befund 1 (correction):** §5 snapshot rule was "before mutation" (ChatGPT's advice).
  Live `_fire_snapshot_hook` (`tooling.py:135-148`) is post-success/best-effort/never-raises;
  `create_client` fires it post-commit (`:491`). Corrected: new method fires post-success,
  same pattern; the transaction is the in-flight safety. Overrides Triangle advice — IST wins.
- **Befund 2 (R1.1 precision):** DB column is the canonical *runtime* owner of authz; manifest
  is a git-durable provisioning/repair input applied via `set_authz_flag`, not a parallel
  runtime truth. (§4)
- **Befund 3 (R2.3 elevation):** the manifest enforces R2.3 (governance/registry default-denied,
  operator-only); the `001:37` internal_2 authz inversion is therefore an R2.3 violation, not
  cosmetic. (§4, §11)
- **Befund 4 (hardenings):** #8 whole-sequence idempotency stated (§6); #9 framing of the andock
  scrub (§8); #3 deferred health flag marked `NEEDS-EPOPTIS-CONTRACT` (§7); R1.4 lifecycle
  declared for manifest/topology-file (Productive) and raw INSERT (Deprecated-with-replacement).
- **PASS as-is:** Q2/Q3 (E7 satisfies R1.2.2/R1.2.3/R1.1.6; AP-3.5e uses S1↔UI DTO R1.3.3),
  Coding-Inv #2 (file under MK), #7, #10.

---

## 15. Final-round Triangle findings (v0.3 → v0.4)

Both partners approved v0.3. Gemini clean. ChatGPT: approve after one required rework +
three nice-to-haves — all folded:

- **REQUIRED (folded):** `workspace_root` durability honesty — the guarantee is
  provision-time-durable, not runtime-edit-durable; the UI warning makes loss visible but
  does not restore the last runtime value; full last-edit durability is a separate BL,
  explicitly out of scope. (§7 durability boundary)
- **NTH-1 (folded):** marker rename `LOCAL_BINDINGS_TEMPLATE_ONLY` →
  `LOCAL_TOPOLOGY_TEMPLATE_ONLY` (file is roster+values, not bindings-only). (§7, §10)
- **NTH-2 (folded):** context-dependent `internal_2` requiredness — manifest-optional but
  registry-import-required; stated so an implementer doesn't "fix" the warning-then-fatal.
  (§4, §6)
- **NTH-3 (folded):** repeat `create_client` = authz-default-denied, manifest = only grant
  step, at the §6 site where AP-3.5c needs it. (§6)

**Trigger decision (answering both partners' final question):** explicit `apply-topology`
command on the governance CLI, NOT setup.ps1 automation. (§6)

**Discoverability finding (IST D1/D2, elevated to a deliverable):** no canonical from-scratch
recovery path exists today (scattered, uncross-linked; `REBUILD_RUNBOOK.md` is an orphan and
in-place-only). AP-3.5c authors the canonical `migrate→seed→apply-topology→registry` sequence
in `master.md §3`. Without it, `apply-topology` is a stub nobody can find. (§6, §10 AP-3.5c)

**Implementation-time correction (AP-3.5a, IST-caught):** v0.4 §5 originally listed a
`client_kind`↔`binding_kind` consistency check as a writer hard rule (inherited from ChatGPT's
writer table). This contradicts the frozen §4 decision + migration 006: kind↔binding is a
resolver concern (AP-4), and AP-2's delta legitimately carries `external_1`/`external_2` as
`ip_allowlist` until AP-4. The writer would have rejected those and broken the AP-2 rebuild
— while the full-suite stayed green (no test calls `apply_delta`). Corrected in §5: the writer
is kind-agnostic; consistency is enforced at the resolver in AP-4. Flag missed by all reviews
(all focused on durability, not the kind↔binding boundary); surfaced by Claude Code at build.

---

## 16. Target-Architecture validation (Lifecycle Step 4 — final gate) — PASS

Checked against TA v1.3 §16's five questions:

- **Q1 Domain boundaries (§10):** PASS. State + writer + provisioning files are MK-owned
  (§10 N3: "Policy ownership — all config files"), placed under `MK/governance/`. AP-3.5e is
  EC/S3(UI) reading the S1↔UI DTO read-only (§10 EC: "Reads from MK-DB via narrow Repository
  interfaces, no policy decisions"). Andock = S6/config. No boundary crossed.
- **Q2 Five Prohibitions (§8):** PASS. No M²/MK/Epoptis/CORDIS/E³ prohibition touched. The
  load-bearing rule (§11 Forbidden): write access to MK-owned governance state stays with
  MK-authorized tooling — our writer IS `GovernanceTooling`, apply runs via the governance
  CLI, and the UI does NOT write (E7). This is exactly the rule TA v1.3 codified; squarely
  compliant.
- **Q3 Dependencies (§11):** PASS. Apply flow is MK-internal (CLI→GovernanceTooling→
  governance.db). The registry FK (EC registry → MK.clients) is an allowed EC→MK read; UI→S1
  read is the allowed proxy path.
- **Q4 Governance type (§6):** PASS — this is **System** governance (auth/trust/boundaries),
  MK owns/defines, state written only by MK tooling. *Boundary observation (not a FAIL):* the
  runtime auth gate lives today in EC/S1 (`http_common.py`) and reads MK state via the
  narrow store interface (allowed, §10/§11). AP-3.5 only **provisions** that state via MK
  tooling; it does not touch or extend the EC-side gate. The eventual gate→M² move is §13
  Access-Service migration scope, pre-existing and not worsened here.
- **Q5 New state / store (§5):** PASS. No new persistent store. Persistent state (clients,
  client_bindings, authz flags, workspace_root) stays in governance.db, owned by MK (N3). The
  manifest + topology file are provisioning *inputs*, not stores.

**Corroboration:** TA §15 "No pre-allocated slots. No placeholder modules." directly backs
the bootstrap-only seed / roster-agnostic direction (and the AP-7 seed reduction) — the
concept aligns with the TA's explicit stance rather than conserving the legacy 7-slot roster.

No FAIL, no required change. Concept passes the final gate.

---

## 17. Next steps (post-gate)

All gates cleared: IST (6 passes) → Concept → Triangle convergence + final-round approval →
4b/4c (vs. live code) → Target-Architecture. Remaining:

- Persist v0.4 to `workspace/` as the BL-062 AP-3.5 concept (final Triangle + all questions
  closed — the persist precondition is met).
- Write Work Orders AP-3.5a–e (≤5 KiB each, §-anchored to this concept, never restating
  semantics).
- Return handoff to the BL-062 chat so AP-4 (resolver cutover) can proceed.