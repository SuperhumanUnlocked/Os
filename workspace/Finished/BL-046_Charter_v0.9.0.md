# Architecture Charter — Profiles, Clients, Execution

**Version:** v0.9.0
**Date:** 2026-05-08
**Status:** CLOSED — superseded by `workspace/Governance_Process.md` v2.0 + `workspace/Target_Architecture.md` v1.3 at BL-051 closure (AP-14, 2026-05-08).
**Scope:** Target architecture for profiles, clients, and the execution layer across devices.
**Validated against:** `Target_Architecture.md` v1.1
**Governance:** Charter for BL-046 (Gepetto Data Architecture Rebuild). UI Consumer Boundary delegated to BL-051 (closed 2026-05-08).

**Closure note (2026-05-08, BL-051 AP-14):** This Charter is preserved as historic context. Active references for current architecture decisions: `Governance_Process.md` v2.0 (IST-Snapshot post-BL-051), `Target_Architecture.md` v1.3 (Soll-Architektur), `Coding_Invariants.md` v1.0 (code-level rules). Process Document referenced in §13 was promoted from `BL-046_Governance_Process_v1.0.md` to `Governance_Process.md` v2.0 at BL-051 AP-12.

---

## 1. Key Requirements (Binding Criteria)

These requirements are **normative and binding**. Every subsequent section of this Charter must respect them. Every future architecture decision, concept, and implementation is measured against these criteria.

### Device and Agent

| KR | Requirement |
|---|---|
| **KR-1** | Each device runs stably through exactly one Agent. |
| **KR-2** | Each Agent executes only locally available profiles per runtime and handles exclusively start/stop operations and lifecycle discovery. Agents are not on the inference path. |

### Ollama Special Treatment

| KR | Requirement |
|---|---|
| **KR-3** | Ollama is treated as a standalone service with its own logic, separate from vLLM / TensorRT / SGLang. Ollama lifecycle runs via service start/stop (systemctl), not container scripts. Ollama is never a target of the M² `/execute` worker path. |

### Profiles as Single Source of Truth

| KR | Requirement |
|---|---|
| **KR-4** | Profiles are the single source of truth for all profile-related data (identity, capabilities, execution configuration, execution binding). |
| **KR-5** | A newly available model first runs through spike tests. No productive profile is created before a successful spike. |
| **KR-6** | The profile is created from the spike results. |
| **KR-7** | The profile defines the model's capabilities: worker eligibility, function-calling parser, allowed context sizes, runtime assignment, warmup configuration, quirks. |

### Registration and System-Wide Visibility

| KR | Requirement |
|---|---|
| **KR-8** | Once a profile exists, it is registered in the central LLM database (`EC/registry.db`). |
| **KR-9** | The entire Gepetto system accesses this database exclusively for profile information. No local profile duplicates in service code. |
| **KR-10** | Only the respective Agent of a device uses the physical profile artifacts (scripts). The profiles themselves are registered in the system database and visible there to all services. |

### Zero-Impact Addition

| KR | Requirement |
|---|---|
| **KR-11** | Adding a new profile triggers no further system adaptations (no code change, no restart, no config migration). |
| **KR-12** | A new client must be explicitly registered in the governance database before use (identity + approvals + active profile binding + policy role). |

### Service-Layer Neutrality

| KR | Requirement |
|---|---|
| **KR-13** | M², Router, UI, S5, and all other service-layer components read exclusively neutral identifiers from the two stores and from `runtime.json`. Slot IDs (`external_1`..`external_3`, `internal_0`..`internal_3`) are permitted hardcodes — they are neutral by construction. Real-world names (`"Claude"`, `"Spark"`, etc.) are never hardcoded. No hardcoded model, device, or script names. |

### Governance Architecture

| KR | Requirement |
|---|---|
| **KR-14** | The database is the master for all persistent profile data, including execution configuration. The shell script on the device and the Spark-Agent spec YAML are derived artifacts, generated from the DB. Data flow is strictly unidirectional: Tooling → DB → Generator → Script + Spec-YAML. **Transitional clause (until BL-050):** During the period between BL-046 Slice 2 completion and BL-050 (Profile Generator Infrastructure) execution, **neither generator is implemented** — both shell scripts on the device and Spark-Agent spec YAMLs are **manually maintained by the operator**. Three layers exist: (1) Spec YAML on Spark, manually maintained; (2) Shell script on device, manually maintained; (3) Registry DB row, single source of truth for reads. **Value-level overrides** from the UI (KV-cache, max-context, dtype) flow through the established pipeline UI → Spark-Agent Resolver → script argv — no script edit required, no spec-YAML edit required. **Structural changes** to a profile (new overridable, new constraint, new argv slot, new default) require the operator to edit script + spec-YAML + DB row in parallel during the transitional period. The DB remains the single source of truth for **reads** (Router, M², UI, Worker-Governance read exclusively from `EC/registry.db`). Drift Script/Spec ↔ DB is operator responsibility for structural changes only, documented in `master.md`. BL-050 unifies both outputs into a single Profile-Generator that produces script + spec-YAML from a DB row in one pass. The full KR-14 norm is satisfied upon BL-050 completion. |
| **KR-15** | Governance data (clients, approvals, active profile binding) and service-state data (profiles, runtime) are held in physically separated stores: `MK/governance.db` (MK-owned) and `EC/registry.db` (S0-owned). One tooling writes only one store. |
| **KR-16** | Public system metadata (profile catalog, runtime status, Ollama models, health) is served directly by EC services and bypasses M². All operations on user workspace data, all commands, and all policy-relevant queries go through M². Discovery endpoints return curated DTOs, never raw store rows. |
| **KR-17** | The UI (S3) is a normal EC service without privileged rights by virtue of being a frontend. Admin rights attach to the authenticated client, not the interface. Admin acts run through domain-specific local tooling (Governance Tooling or Registry Tooling), never via UI frontend or M². |

### Persistence

| KR | Requirement |
|---|---|
| **KR-18** | Persistent databases fall into two categories: **System databases** (system-critical, reconstructible from versioned sources) and **Knowledge databases** (continuously growing, not deterministically reconstructible). Both categories are treated differently. A system database without a secured rebuild path is a latent operational hazard. |

---

## 2. Layer Separation (Core Principle)

*Fulfills: KR-4, KR-9, KR-14, KR-15*

| Layer | Responsibility | Physical location | Master of |
|---|---|---|---|
| **Logical** | All persistent truths of the system | Two stores: **`MK/governance.db`** (Tier-1) and **`EC/registry.db`** (Tier-2) | MK: Clients (identity + authz flags + approvals + active profile binding), Policy. EC: Profile identity, capabilities, execution config, execution binding. |
| **Physical** | Execution + transient runtime state | Device-local (generated scripts + containers + Agent) | **Nothing persistent** — scripts are generated artifacts; container runtime state is ephemeral |
| **Service** | Request routing, governance enforcement, composition | M², Router, UI, S5 | Nothing persistent — only flow/policy execution |

**Central Invariant:** Two persistent master stores, physically separated by governance ownership. Each store has **exactly one dedicated tooling** as writer:

- **`MK/governance.db`** — Writer: **Governance Tooling**. **HTTP exposure of MK data routes through M² exclusively.** In-process library reads via `MKStore` are permitted for any process running on the same host as the DB file, subject to file-system permissions. Cross-host access to MK data must route through M² over HTTP; no other service exposes MK data to the network.
- **`EC/registry.db`** — Writer: **Registry Tooling** (Assessment Center is a variant). Readers: all EC services + UI discovery (§4.1).

**Rule:** Nothing in the "Master of" column may be hardcoded in service code.

**Rule:** No tooling writes cross-domain. M² is the single dual-reader (via HTTP) and writes neither store.

**Invariant "Operator Tooling outside EC Service Mesh":** Governance Tooling and Registry Tooling are **local operator functions** (CLI, in Phase 1 Marionette: the operator at the Windows host). They are **not EC HTTP routes** and **establish no precedent** for other forms of direct access to foreign-domain stores:

- EC services must **not expose `MK/governance.db` data over their own HTTP surface**. In-process library reads via `MKStore` are permitted for EC services co-located on the same host, but any such data must not be forwarded outward through the service's own HTTP responses. M² is the sole public HTTP façade for MK data.
- The existence of local Governance Tooling **does not justify** exposing governance functionality later as an HTTP service to which other EC services bind. Such evolution, if ever desired, requires a separate Charter revision.
- Local tooling is operator-to-DB, not service-to-service. The boundary remains intact.

---

## 3. Entities

### 3.1 Device + Agent

*Fulfills: KR-1, KR-2, KR-10*

A Device is a physical or logical compute node. Exactly **one Agent per device**. Exactly **one script directory per device** (populated by generator output).

Agent responsibilities: script execution (with path validation), container inspection, service lifecycle (Ollama/systemctl). **Not on the inference path** (TA §3a). Not a data owner — the Agent knows scripts only as names, services only as lifecycle targets, has no knowledge of models/clients/capabilities.

### 3.2 Profile (Heavy)

*Fulfills: KR-4, KR-7, KR-14*

A Profile is an **atomic unit** of `(Model × Runtime × Device × Config-Variant)`. Runtime is one of: `vllm`, `trt`, `sglang`. **Ollama is explicitly not a profile** (see §7).

A Profile exists primarily as a **row in `profiles`** (part of **EC/registry.db**, owned by S0 Service Registry). The row contains:

- **Identity:** `profile_alias`, `model_handle`, `model_alias`, `device_id`, `runtime`
- **Provider Binding:** `client_id` (FK → `clients.client_id` in MK/governance.db) — the LLM service-provider slot that hosts this profile. External slots typically bind one profile (their cloud API); internal slots bind N profiles (the LLMs the device serves). The operator slot `internal_0` cannot host profiles. Cross-DB FK is enforced by Registry Tooling at write time, not by SQL.
- **Assessment Capabilities:** `worker_capable`, `fc_parser`, `quirks`
- **Profile-Start Configuration (KV-Cache and runtime parameters):** Each Profile-Start parameter has two columns: `*_max_technical` (hardware/runtime ceiling, observed during spike testing) and `*_ui_max` (the active value, also the ceiling that the UI offers in dropdowns). The UI writes operator selections directly into `*_ui_max` via Registry Tooling — this is persistent configuration, not transient per-request override. Registry Tooling validates `value <= max_technical` at write time. The Spark-Agent-Resolver builds script argv from `*_ui_max` values directly. Concrete fields: `context_max_technical` / `context_ui_max`, `kv_cache_budget_max_technical` / `kv_cache_budget_ui_max`, `kv_cache_dtype` / `kv_cache_dtype_allowed`.
- **Worker Governance (per-request execution defaults):** `worker_status` (recommended/supported/experimental/paused), `default_max_tokens`, `default_temperature`, `worker_context_limit`. These are read at every Worker task and supplied in the M² governance bundle to S5. `worker_context_limit` is independent from `context_ui_max` — the latter is the runtime container's context window, the former is the budget the Worker uses for its prompts (must satisfy `worker_context_limit <= context_ui_max`).
- **Execution Config:** `container_image`, `port`, `cli_flags` (runtime-specific JSON for parameters not represented as columns)
- **Execution Binding:** `start_script` (filename of the generated script)
- **Warmup Config:** `warmup_prompt`, `warmup_max_tokens`, `warmup_timeout_sec`
- **Provenance:** `created_via` ∈ {`assessment`, `admin_bootstrap`, `admin_hotfix`, `migration`}, `created_by`, `created_at`
- **Model Sedcard (denormalized):** `display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg`. These describe the model's identity and quality profile; they are denormalized into each Profile row because all profile-relevant capabilities (worker eligibility, context, KV-cache) actually vary per `(Model × Device × Runtime)` combination, not per model.

The shell script on the device and the Spark-Agent spec YAML are **derived artifacts** in the target state, generated from the DB row by BL-050's Profile-Generator. Hand edits are overwritten at regeneration. **Transitional state (until BL-050):** Both shell script and spec YAML are manually maintained — see KR-14 transitional clause.

### 3.3 Client

*Fulfills: KR-12, KR-17*

A Client is a slot identity in the system's request-flow graph. The name `client_id` is historical — the slot universe spans two distinct roles:

| Role | Slots | Function |
|---|---|---|
| **Operator identity** | `internal_0` | Human via Workbench UI — the only true consumer in the system. Initiates requests, may invoke local tooling. |
| **LLM service provider** | `external_1/2/3`, `internal_1/2/3` | Responds to requests routed by Gepetto. External slots represent cloud LLMs (Claude, ChatGPT, ...); internal slots represent local compute nodes (Spark, ProArt, ...) hosting profiles. |

Providers do not act autonomously — they react to requests originating from the operator slot, optionally calling Gepetto services as support during a response. The naming `client_id` is preserved for code stability across BL-046; a future rename to `slot_id` is plausible but out of scope.

A Client lives as a **row in `clients`** in **MK/governance.db** (Tier-1, MK-owned).

`client_id` is drawn from a **fixed, hardcoded 7-slot universe**:

| Category | Slots |
|---|---|
| External | `external_1`, `external_2`, `external_3` |
| Internal | `internal_0`, `internal_1`, `internal_2`, `internal_3` |

The slot universe is a schema-level invariant — adding or renaming slots requires a migration, not a runtime change. All services reference slots only; real-world names live in the mutable `display_name` field (nullable — NULL means reserved/empty slot).

The `clients` row contains at minimum:

- `client_id` (PK, ∈ 7-slot universe)
- `display_name` (nullable)
- `client_type: 'external' | 'internal'`
- `policy_role: 'external' | 'local_remote' | 'admin'` (nullable — NULL for reserved/empty slots)
- `visible_in_ui: bool`
- `active_profile_id` — pointer to the active profile for this slot (see profile binding below)
- `read_auto_approve: bool`, `write_auto_approve: bool` — two-bool approval model
- `max_lines`, `max_bytes`, `allow_full_file` — output limits
- `ollama_authorized: bool`
- `worker_authorized: bool`
- `governance_authorized: bool` — may invoke Governance Tooling
- `registry_authorized: bool` — may invoke Registry Tooling

Slot `internal_0` is the designated admin identity, bound to the Workbench UI session and to the local operator on the Windows host. Its `governance_authorized` and `registry_authorized` flags are set in the seed.

Current slot occupancy: `external_1=Claude`, `external_2=ChatGPT`, `external_3=reserved` (future Gemini), `internal_0=Gepetto_UI`, `internal_1=reserved` (future ProArt node), `internal_2=Spark`, `internal_3=reserved`.

**Profile binding.** External provider slots bind 1:1 to a profile via `clients.active_profile_id` (their cloud API as a single profile). Internal provider slots host N profiles — the binding direction is reversed: profiles point to their hosting slot via `profiles.client_id` in EC/registry.db. The `active_profile_id` field is therefore meaningful for external slots and the operator slot's default routing; for internal provider slots it represents the currently active heavy-slot profile (runtime state) rather than ownership. The semantics of `active_profile_id` under the provider model is subject to refinement in a separate WP — BL-046 Slice 2 does not modify this field.

**Three orthogonal dimensions.** The client schema separates three independent concerns that were conflated in the pre-BL-046 YAML model:

1. **Origin/locality** — `client_type ∈ {external, internal}`: where the client runs.
2. **Zone-policy classification** — `policy_role ∈ {external, local_remote, admin}`: which policy row is looked up in `zones.yaml` for file/workspace access decisions.
3. **Tooling permissions** — authz flags (`governance_authorized`, `registry_authorized`, `worker_authorized`, `ollama_authorized`): which local operator tooling the client may invoke.

These dimensions correlate for current occupants (e.g. `internal_0` = `internal` + `admin` + `governance/registry-authorized`) but are not logically coupled. A future configuration could legitimately have `client_type='external', policy_role='admin'` (a trusted external operator) or `client_type='internal', policy_role='local_remote', governance_authorized=true` (a policy-bot with no workspace-admin rights). Model each dimension as data, never as inferred logic.

**Tooling Flag Semantics:** The flags `governance_authorized` and `registry_authorized` define **exclusively** whether a client may invoke local tooling of the respective domain. They **do not transfer ownership** over the respective store. That both flags reside in `MK/governance.db` is consistent with TA §6 (Identity + system permissions are MK's domain) — MK does not manage the registry itself, only the permission to execute Registry Tooling.

**Design Intent of the two tooling flags:** Disjoint roles can be represented. Examples:
- Operator client with full ops rights: both `true`
- Future Assessment Service client: only `registry_authorized = true` (writes profiles, no policy)
- Future Policy Admin client: only `governance_authorized = true` (approvals and binding changes, no profile access)
- Regular application clients: both `false`

**Ownership:** Governance Tooling is the sole writer of `MK/governance.db`. M² reads only via HTTP; same-host EC services may read in-process via `MKStore` but may not re-expose MK data over their own HTTP (see §2).

### 3.4 Assessment Center (Variant of Registry Tooling)

*Fulfills: KR-5, KR-6*

Assessment Center is **a variant of Registry Tooling** with additional spike capabilities: it runs spike tests against newly available LLMs and writes the results as `profiles` rows with `created_via = "assessment"` in `EC/registry.db`.

Architecturally, the same write invariants apply as for Registry Tooling: writes exclusively to `EC/registry.db`, never to `MK/governance.db`. The service client under which Assessment Center runs has `registry_authorized = true`, `governance_authorized = false`.

**Domain placement is NOT part of this Charter.** The current implementation resides under `Gepetto/Epoptis/assessment/` (per `master.md` §3), which may create tension with TA §8 Prohibition #3. Resolution is a separate WP. Through the tooling split, the tension is architecturally milder (Assessment ≈ Registry Tooling variant, not Epoptis intervention).

---

## 4. Source of Truth per Data Category

*Fulfills: KR-4, KR-9, KR-14, KR-15*

| Data Category | Master | Physical Store | Derived/Cached | Writer | Reader |
|---|---|---|---|---|---|
| Model Identity (`model_handle`, `model_alias`, `display_name`) | DB | **EC/registry.db** | — | Registry Tooling, Assessment Center | All services (via Discovery §5.1) |
| Assessment Capabilities (`worker_capable`, `fc_parser`, `context_allowed`, `quirks`) | DB | **EC/registry.db** | — | Registry Tooling, Assessment Center (provenance-marked) | M², Router, UI (via Discovery §5.1) |
| **Execution Config** (`container_image`, `port`, `cli_flags`) | DB | **EC/registry.db** | Script (generated) | Registry Tooling, Assessment Center | Generator; Router (UI display) |
| **Execution Binding** (`start_script` filename) | DB | **EC/registry.db** | Script filename on device | Generator | Router, Agent (indirectly) |
| Runtime State (`endpoint`, `runtime_status`) | Agent (live) | — (ephemeral) | EC/registry.db cache (fire-and-forget) | Router (write-back), Agent | M², UI (via Discovery §5.1) |
| **Client Identity** (slot, display_name, client_type, policy_role, visible) + **active_profile_id** + **approvals** + **authz flags** | DB | **MK/governance.db** | — | Governance Tooling (operator) | **M² via HTTP; same-host EC services via in-process `MKStore`. Governance Tooling locally for admin acts.** |
| Ollama Models | Ollama service (live) | — | — | External via `ollama pull` | UI (via Agent shortcut, §5.1) |

**Invariant "Unidirectional Data Flow" (KR-14):**
```
Registry Tooling / Assessment Center → EC/registry.db → Generator → Script (Device) → Agent → Container
Governance Tooling (Operator)        → MK/governance.db
```

Scripts are not synchronized back. Any drift source is architecturally excluded.

---

## 5. Core Processes and Request Flow Invariants

### 5.1 Public-Safe Discovery: System Metadata bypasses M²

*Fulfills: KR-16*

System metadata reads bypass M² and go directly to the respective EC service, **provided** they meet all six Public-Safe Gate Criteria:

1. Return system inventory data (existing profiles, models, services, runtime state), not user content
2. Are read-only and side-effect free
3. Return identical answers for all requesting clients (not client-filtered)
4. Contain no secrets, internal flags, sensitive paths, or template details
5. No policy decision is part of the response
6. Return exclusively curated read models (DTOs), never raw store rows

**Criterion 6 in detail (Leak Prevention by Design):**

Direct discovery endpoints return explicitly declared **public catalog DTOs**, not the dataclasses used internally. A dedicated **projection layer** separates internal schema from public view. New fields on the internal schema never appear automatically in the public endpoint. Leaks become deliberate acts, not schema-evolution side effects.

**Everything else goes through M² — in particular:**

- Any operation on **user workspace data** (file read, file write, directory listing), **regardless of HTTP method**
- Any operation that Worker or UI performs **in the name of a user**
- Any **client-specifically filtered** query
- Any **action** (`/execute`, `/runtime/load`)
- Any query that reflects policy decisions in the response
- Any query on **governance data** (client list, approvals, authz flags)

**Public Catalog Invariant:** Gepetto deliberately accepts that discovery reads return the **unfiltered system catalog**. Policy enforcement applies at actions, not at catalog visibility. Strict-need-to-know is not in scope.

**Concrete Classification (with Read Model):**

| Endpoint / Operation | Type | Via M²? | Read Model (DTO) |
|---|---|---|---|
| `GET /api/profiles` (profile catalog) | System metadata | No | `ProfileCatalogEntry` |
| `GET /runtime/status` (heavy slot state) | System metadata | No | `RuntimeStatusView` |
| `GET /runtime/ollama/models` | System metadata | No | `OllamaModelEntry` |
| `GET /health` (per service) | System metadata | No | `HealthView` |
| `GET /api/devices` (device inventory) | System metadata | No | `DeviceCatalogEntry` |
| File read/write via Worker or UI | **User workspace action** | **Yes** | — |
| Directory listing on user paths | **User workspace action** | **Yes** | — |
| `POST /execute` (chat/worker) | Command | Yes | — |
| `POST /runtime/load` | Command | Yes | — |
| Client-specific session reads | policy-relevant | Yes | — |
| Queries on client list, approvals, authz flags | MK policy | Yes | — |

**Core rule:** The separation is **not GET vs. POST, but system metadata vs. everything else.** Public endpoints speak DTO language, never store language.

### 5.2 UI Role and Tooling Delegation

*Fulfills: KR-17*

The UI (S3) is a normal EC service with no privileged rights by virtue of being a frontend. Rights derive from the `client_id` of the UI user.

| UI Action | Path |
|---|---|
| Chat with LLM, trigger worker task | UI frontend → Caddy → M² → EC service |
| Public-safe discovery | UI frontend → Caddy → EC service directly (§5.1) |
| File access via chat/worker | UI frontend → Caddy → M² → S5 → S1 |
| **Governance act** (create client, change approvals) | **Governance Tooling** local (CLI). NOT via UI frontend, NOT via M². |
| **Registry act** (bootstrap profile, capability hotfix) | **Registry Tooling** local (CLI). NOT via UI frontend, NOT via M². |

**Tooling Execution:** Both toolings run **locally on Windows** as CLI, access their respective DB directly, and use **no HTTP** (no M² routing). Legitimate because Governance Tooling in Phase 1 IS MK, and Registry Tooling IS S0 ops — no regulating layer above. See Invariant "Operator Tooling outside EC Service Mesh" in §2: local tooling's existence establishes no precedent for later HTTP exposition.

**Flag Enforcement:** Minimal `if` check in the tooling CLI:
```
if not client.governance_authorized: raise PermissionError(...)
```
No policy decision engine, no token infrastructure.

**Core rule:** **The UI is not admin. Admin rights attach to the client. Admin acts run through domain-specific tooling** (Governance or Registry).

### 5.3 New Model Onboarding: Spike → EC-DB → Generator → Script

*Fulfills: KR-5, KR-6, KR-7, KR-8, KR-11*

**Normal path (via Assessment Center):**
```
1. Admin / Assessment Center: ollama/hf-pull model onto device
2. Assessment Center: run spike tests
3. Spike results → INSERT `profiles` row in EC/registry.db
   (Provenance = "assessment", via Registry Tooling library)
4. Trigger: profile row creation → Generator
5. Generator deploys script to device
6. Profile is productive — no code change, no restart required (KR-11)

No write access to MK/governance.db in this flow.
```

**Admin paths (all via Registry Tooling, explicitly allowed):**
- **Bootstrap** (`created_via = "admin_bootstrap"`): initial setup
- **Migration** (`created_via = "migration"`): adoption of existing scripts
- **Hotfix** (`created_via = "admin_hotfix"`): capability correction without re-spike

### 5.4 Client Onboarding (via Governance Tooling)

*Fulfills: KR-12*

```
1. Operator: python -m Gepetto.MK.governance.cli client set-name <slot> "<Real Name>"
2. Operator: python -m Gepetto.MK.governance.cli client set-policy-role <slot> external|local_remote|admin
3. Operator: python -m Gepetto.MK.governance.cli client set-profile <slot> <profile_alias>
4. Operator: python -m Gepetto.MK.governance.cli client set-approval <slot> [--read on|off] [--write on|off]
5. No code change, no restart — all consumers read live from MK/governance.db via MKStore.
```

No write access to EC/registry.db in this flow.

### 5.5 Request Routing (Heavy Action)

```
Client → M² (/execute, header X-Client-Id)
  │
  ├─→ MKStore.get_client(client_id)                       [reads MK/governance.db]
  │     ↓ client.active_profile_id, client.worker_authorized, limits
  ├─→ RegistryStore.get_profile(client.active_profile_id) [reads EC/registry.db]
  │     ↓ profile.endpoint, profile.worker_capable, runtime
  └─→ M² routes: S5 (if profile.worker_capable AND client.worker_authorized)
                 OR S2 (chat path)
```

M² is the component with read access to both stores.

### 5.6 Request Routing (Ollama Shortcut)

```
Client → M² (/execute)
  ├─→ MKStore.get_client(client_id) → client.ollama_authorized
  └─→ M² forwards directly to Agent Ollama proxy
```

### 5.7 Discovery Request

```
UI / Client → Caddy → EC service → DTO-serialized catalog view
       (no M², no raw store row leak)
```

---

## 6. Zero-Impact Addition Rule

*Fulfills: KR-11, KR-12*

The system must allow these operations **without code changes**:

| Operation | Store | Via Tooling |
|---|---|---|
| New profile | EC/registry.db | Assessment Center (Registry Tooling variant) |
| Admin correction of profile | EC/registry.db | Registry Tooling |
| Deactivate profile | EC/registry.db | Registry Tooling |
| Activate client slot (set display_name, policy_role, profile, approvals) | MK/governance.db | Governance Tooling |
| Change approval flag | MK/governance.db | Governance Tooling |
| Elevate client to operator (governance/registry flag) | MK/governance.db | Governance Tooling |
| Rebind active profile | MK/governance.db | Governance Tooling |
| New Ollama model | — | Admin at device (`ollama pull`) |

**Not** zero-impact:

| Operation | Reason |
|---|---|
| New runtime type (e.g., SGLang productive) | Runtime strategy handler + generator template |
| New device type behavior | Agent-side implementation + schema entry |
| New governance aspect (e.g., rate limits) | MK schema + M² enforcement |
| New public-safe discovery endpoint | New DTO + projection code (deliberately effortful, leak prevention) |
| Graphical admin interface | New service |
| Adding or renaming a client slot | Migration — slot universe is a schema-level invariant |

---

## 7. Neutrality Rule (Service Layer)

*Fulfills: KR-13*

Code in M², Router, UI, S5 **must not know**:

- Concrete model names — comes from EC/registry.db
- Concrete real-world client names — comes from MK/governance.db `display_name` field
- Concrete device hostnames or IPs — comes from `runtime.json` + EC/registry.db
- Concrete script names — comes from EC/registry.db
- Concrete container images or port numbers — comes from EC/registry.db
- Concrete governance or registry operator identities — comes from client flags

**May** know (because typed, not name-based):

- Runtime types (`vllm`, `trt`, `sglang`, `ollama`) as enum
- **Slot IDs** (`external_1`..`external_3`, `internal_0`..`internal_3`) as hardcoded constants — neutral by construction
- HTTP endpoint schemas
- Strategy pattern dispatch per `runtime`
- Public-safe gate criteria as code rule
- DTO definitions for public-safe endpoints (explicit, versioned)

---

## 8. Ollama Special Rules

*Fulfills: KR-3*

1. Ollama models do **not** appear in the `profiles` table and are **not** assessed via spike tests (Ollama manages model availability itself).
2. Ollama access is governed at **client level** (`client.ollama_authorized`) in MK/governance.db. Not per model.
3. Ollama model discovery occurs **live** via Agent shortcut (`/runtime/ollama/models`) — directly, without M² (§5.1), via `OllamaModelEntry` DTO.
4. Ollama execute requests go **with authorization check** through M² → Agent (no profile_alias resolution needed).
5. **Ollama is never a target of the M² `/execute` worker path** (no tools, no file access, no MK governance bundle). S5-internal Ollama usage (e.g., intent scoring for RAG) remains permitted (TA §11).
6. Ollama lifecycle (`start/stop`) is an Agent service call (`systemctl`), not a container script.

**UX consequence:** New Ollama model = `ollama pull xyz` on device → immediately available in UI. No DB work, no profile creation.

**Long-term consequence (explicit):** Ollama permanently shares no unified audit reporting with Heavy profiles and supports no per-model binding. Re-integration is possible but not planned.

---

## 9. Persistence Gate

*Fulfills: KR-18*

**Binding before Slice 1 and Slice 2:** Before this Charter's changes to `EC/registry.db` or the creation of `MK/governance.db` are implemented, a **persistence concept** must be in place that specifies for system databases:

- Where the canonical seed/migration source lives in Git
- How bootstrap and recovery technically function
- How the start process verifies that the DB is on the expected schema

Rationale: The DB mismatch incident (v1 code against v2 DB file) during the rollback showed that system databases without a secured rebuild path are a latent operational hazard. A new database (`MK/governance.db`) or schema change to an existing one must not be made without this gate being passed.

This gate applies exclusively to system databases (KR-18). Knowledge databases follow their own lifecycle rules, to be specified in a separate WP.

---

## 10. Non-Goals

- No implementation plan, no AP structure
- No backward-compatibility strategy (migration from current state in separate WP)
- No UI specification (follows §5.1 / §5.2)
- No Agent protocol redesign
- No Assessment Center domain placement (§3.4)
- No generator template syntax
- No store schema DDL (only ownership + rough fields)
- No graphical admin interface
- No strict-need-to-know filtering
- No DTO definitions (implementation detail per endpoint)
- No knowledge-database lifecycle specification (separate WP, see §9)

---

## 11. Implementation Slices (non-normative)

**Proposed slice sequence (revised 2026-04-26):**

0. **Slice 0 — Persistence Infrastructure (binding before Slice 1):** Implement system database categorization. Migration runner, seed source directory, bootstrap logic. Blocks Slice 1 and Slice 2.
1. **Slice 1 — MK Governance DB + Client Migration:** New `MK/governance.db` with schema `clients` (7-slot fixed universe, `active_profile_id` for 1:1 profile binding, 4 authz flags, two-bool approval model). New `MKStore` library + `GovernanceTooling` library + governance CLI. S1 rewire and existing `/ops/clients/*` endpoint backed by `GovernanceTooling`.
2. **Slice 2 — EC Registry Schema Consolidation:** `profiles` gets `container_image`, `port`, `cli_flags`, `start_script`, provenance fields, `worker_capable`, `fc_parser`, `context_allowed`, `quirks`. Ollama rows out. Migrate the existing scripts with `created_via = "migration"`. **Registry Tooling** as CLI library separate from Governance Tooling. **Both generators deferred to BL-050** (see KR-14 transitional clause): the script generator was never implemented, and the spec generator (`spec_generator.py`) is retired into a `NotImplementedError` stub during Slice 2 Compact Phase 2.3 — to be resurrected and unified with the script generator in BL-050. Operator manually maintains script + spec-YAML + DB row in parallel during the transitional period.
3. **Slice 3 — (vacated, see BL-050):** Originally "Generator Infrastructure". Deferred to backlog item BL-050 to reduce Slice-2 complexity. The Slice-3 slot is intentionally left vacant; no Charter-numbered Slice 3 will exist. Slice 4 follows directly after Slice 2.
4. **Slice 4 — (vacated, see BL-051):** Originally "Consumer Migration + Read Directness + DTO Layer". Triangle Review 2026-04-28 (ChatGPT, Gemini) determined that the UI Consumer Boundary requires its own end-to-end process specification, persisted as `BL-046_Governance_Process_v1.0.md` (§13 of this Charter). Slice 4 is therefore vacated within BL-046 and lifted into a new backlog item BL-051. Slice 5 closes BL-046 v1 directly after Slice 2.
5. **Slice 5 — BL-046 v1 Closure:** Minimal stabilization patch (Path α′ per Process Doc v1.0 §10): three UI Quick-Fixes (header identity → `internal_0`, runtime field-name reconciliation, profile display-name lookup) sufficient to bring Smoke 3 + 5 to PASS. Phase 4.3 sub-items D, E, F deferred to BL-051. Charter v0.8.0 closes BL-046 with: *"BL-046 closes backend DB-truth migration. UI consumer process contract identified and deferred to BL-051. Known residual debt: UI DTO boundary + runtime lifecycle ownership."*

**Backlog carry-out:**
- **BL-050 — Profile Generator Infrastructure (DB → Script):** Originally Charter Slice 3. Will execute after BL-046 fully merged. Trigger: profile count > ~50 OR Multi-Device productive OR drift incidents recurring. Satisfies KR-14 in full upon completion.
- **BL-051 — Governance UI Consumer Boundary Rebuild:** Originally Charter Slice 4. Lifted into a separate backlog item per Triangle Review 2026-04-28. Authoritative spec: `BL-046_Governance_Process_v1.0.md`. Scope: introduction of UI-stable DTO layers at S2 and M², elimination of parallel profile truth sources, schema migrations for new `clients` and `runtime_instances` columns (per Process Doc §2.1, §2.2), and panel-by-panel UI consumer migration. Naming guidance: avoid "Re-do" framing — BL-046 is not failed work; this is a layer split discovered late.

**Parallel breakouts:**
- Assessment Center domain placement (separate WP)
- Graphical admin interface (if ever desired)

---

## 12. Target-Architecture Compliance

Validated against `Target_Architecture.md` v1.1, §16 Quality Gate.

**Critical invariants preserved:**
- TA §8 Prohibition #1 (M² does not define policy): Governance Tooling writes, M² reads only.
- TA §8 Prohibition #2 (MK does not route): M² routes, MK defines.
- TA §11 Forbidden: EC services never expose MK data over their own HTTP — same-host in-process reads are permitted but must not be re-exposed; only M² reads MK via HTTP externally; Governance Tooling is local CLI.
- TA §5 store ownership: MK store next to MK Synthesis Ledger; EC store as S0 Service Registry state.
- TA §6 governance types: Clients + approvals + active profile binding = System (MK-defined, M²-enforced); profiles = Operational (S0-owned).

**Open tension to resolve in separate WPs:**
- Assessment Center's domain placement (currently under `Epoptis/`, see §3.4) vs. TA §8 Prohibition #3. Mitigated but not resolved by the tooling split.
- MK governance DB's relationship to MK Synthesis Ledger (TA §5). Charter takes no prejudicial position.

---

## 13. Process Documents

This Charter is the architectural constitution for BL-046. End-to-end process specifications that operationalize the Charter are persisted as separate documents and referenced here.

| Document | Version | Status | Scope |
|---|---|---|---|
| `workspace/BL-046_Governance_Process_v1.0.md` | v1.0 | APPROVED (2026-04-28) | UI Consumer Boundary process contract. End-to-end Datenfluss DB → Service → UI with explicit ownership classification (MK Policy vs. EC Operational), seven boundary violations inventoried, eight Open Decisions resolved or deferred. Authoritative spec for BL-051. Validated against `Target_Architecture.md` v1.1 (§8 of Process Doc, CONFORMANT, no conflicts). |

**Read order for new contributors to BL-051:**
1. This Charter (Target State — architectural invariants)
2. `Target_Architecture.md` v1.1 (system constitution above the Charter)
3. `BL-046_Governance_Process_v1.0.md` (UI Consumer Boundary process contract)
4. BL-051 Concept Document (when authored, will reference all three above)

**Open Process Document gaps (deferred per Process Doc §8.1):**
- Telemetry/Epoptis boundary events — BL-051 or Epoptis concept
- Correlation ID discipline at UI boundary — BL-051, per TA §14
- Kalliope integration markers in UI rendering paths — BL-051, forward-looking per TA §2c

---

**Evolution:** v0.1 (initial draft) → v0.2 (DB-as-master) → v0.3 (two stores, TA compliance) → v0.4 (read/write split, UI role) → v0.4.1 (tooling split, curated DTOs) → v0.5 (key requirements consolidation, language hardening) → v0.6 (English, persistence gate, trimmed process ballast) → v0.7 (slot-based client identifiers, 1:1 profile binding via `active_profile_id`, HTTP-reader clause permits same-host in-process reads) → v0.7.1 (separate `policy_role` column for zone-policy classification, orthogonal to `client_type` — minor amendment) → v0.7.2 (KR-14 transitional clause for the period until BL-050; §11 slice sequence revised: Slice 3 vacated, generator infrastructure deferred to backlog item BL-050) → v0.7.3 (KR-14 transitional clause refined: three-layer model spec/script/DB explicit; value-level overrides flow via UI → Resolver → argv without script edits; structural changes only require operator-side dual-edit during transition) → v0.7.4 (Profile.client_id provider binding added in §3.2; §3.3 client roles clarified — operator vs. LLM service provider; active_profile_id semantics flagged as subject to refinement under provider model) → v0.7.5 (Profile schema in §3.2 expanded for BL-046 Slice 2: KV-cache and Profile-start parameters use `*_max_technical`/`*_ui_max` pattern with persistent UI-driven configuration; Worker-Governance fields integrated into Profile (`worker_status`, `default_max_tokens`, `default_temperature`, `worker_context_limit`) — worker_governance.yaml retired; Model Sedcard fields denormalized into Profile row) → v0.7.6 (KR-14 transitional clause simplified: spec-generator delegated to BL-050; both shell script and spec-YAML are manually maintained during the transitional period; BL-050 unifies both outputs in a single generator pass; §3.2 and §11 Slice 2 notes updated; rationale: single-operator reality does not justify reanimating spec_generator.py twice — Phase 2.3 stub stays until BL-050 unified resurrection) → v0.8.0 (Triangle Review 2026-04-28 outcome: §11 Slice 4 vacated and lifted into BL-051; Slice 5 redefined as BL-046 v1 closure with Path α′ minimal stabilization; new §13 Process Documents links Charter to `BL-046_Governance_Process_v1.0.md` as authoritative UI Consumer Boundary spec; closure language honest about residual debt; Schema additions for new `clients` and `runtime_instances` columns referenced from Process Doc, ratified in BL-051 Concept, not in this Charter)