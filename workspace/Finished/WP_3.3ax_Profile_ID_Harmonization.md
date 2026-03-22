# WP 3.3ax — Profile-ID Harmonization: Development Concept

**Version:** v0.2 (post-review)  
**Date:** 2026-03-20  
**Author:** Claude (Concept)  
**Review 1:** ChatGPT — ✅ Approve with corrections (8 points, all incorporated)  
**Review 2:** Gemini — ✅ Approved with minor cache clarification (incorporated)  
**Implementation:** Claude  
**Testing:** Mirko (Spark + Windows)

> **Naming convention:** Breakout sessions use the parent WP number + `x` suffix (e.g., `3.3ax` = first breakout from WP 3.3a). Second breakout would be `3.3ay`. Breakouts from other WPs follow the same pattern (`3.4x`, `3.3bx`, etc.).

---

## 1. Context

WP 3.3a (UI Integration for Workers) is APPROVED but **AP-2 (Discovery & Badges) is blocked**. The UI cannot match S2 runtime profiles with M² worker discovery because they use different identifier systems. Mirko's decision: no workaround, no mapping table, no heuristic — architecturally clean solution only.

**Trigger:** During AP-2 implementation, `RuntimeLaunch` shows S2 profiles (`vllm-qwen8b-fp4`) while `M2Client.getWorkerModels()` returns MK keys (`qwen3_8b_fp4`). No shared key exists.

**Strategic context:** A second device with additional LLM instances is planned. The solution must scale to multi-device without structural rework.

**In Scope:**
- Canonical profile identity across UI, M², MK, S2, S5
- Unified profile API for the UI (single source, no merging)
- Migration path for existing configs and code
- Multi-device readiness

**Not in Scope:**
- Runtime lifecycle changes (start/stop scripts, container management)
- S5 execution logic changes
- Worker Write Access (WP 3.3b)
- SSE or streaming changes

---

## 2. Current State (IST Analysis)

### 2.1 Four Identifier Worlds

| System | Example Key | Defined In | Used By |
|--------|------------|------------|---------|
| **S2 Router** | `vllm-qwen8b-fp4` | `EC/router/config/runtimes.yaml` | UI (RuntimeLaunch), Heavy API |
| **MK Governance** | `qwen3_8b_fp4` | `MK/policies/worker_models.yaml` | M² (Discovery, Routing, Bundle) |
| **S5 Execution** | `qwen3_8b_fp4` | `EC/workerbee/profiles/execution_profiles.yaml` | S5 Worker Loop |
| **Spark Agent** | `vllm_qwen8b` | Start scripts, container names | SSH-based runtime management |

All reference the same underlying model: `nvidia/Qwen3-8B-FP4`.

### 2.2 The Hidden Join Key Already Exists

Critical observation: **both** S2 and MK already carry the HuggingFace model ID:

| Config | Field | Example Value |
|--------|-------|---------------|
| `runtimes.yaml` (S2) | `model_name` | `nvidia/Qwen3-8B-FP4` |
| `worker_models.yaml` (MK) | `model_id` | `nvidia/Qwen3-8B-FP4` |
| Ollama (S2) | `id` | `qwen2.5:32b` |
| `worker_models.yaml` (MK, Ollama) | `model_id` | `qwen2.5:32b` |

The canonical join key exists in both systems today — it's just not used as the primary key.

### 2.3 Coverage Asymmetry

| HF Model ID | In S2? | In MK? | In S5? | Notes |
|---|---|---|---|---|
| `nvidia/Qwen3-8B-FP4` | ✅ `vllm-qwen8b-fp4` | ✅ `qwen3_8b_fp4` | ✅ | Full stack |
| `nvidia/Qwen3-8B-FP8` | ✅ `vllm-qwen8b-fp8` | ✅ `qwen3_8b_fp8` | ✅ | Full stack |
| `nvidia/Qwen3-14B-NVFP4` | ✅ `vllm-qwen14b-fp4` | ✅ `qwen3_14b_nvfp4` | ✅ | Full stack |
| `nvidia/Qwen3-32B-FP4` | ✅ `vllm-qwen32b-fp4` | ❌ | ❌ | S2 only (Heavy, no worker) |
| `nvidia/Nemotron-3-Nano-30B` | ❌ | ✅ `nemotron_nano_30b` | ✅ | MK+S5 only (no S2 profile yet) |
| `qwen2.5:32b` (Ollama) | ✅ Ollama path | ✅ `qwen2_5_32b_ollama` | ❌ | Chat-only |
| `nvidia/Llama-3.1-8B-*` | ✅ `vllm-llama8b-fp4` | ❌ | ❌ | S2 only |
| 8 more TRT/vLLM profiles | ✅ | ❌ | ❌ | S2 only (Heavy chat) |

**Key insight:** Not all S2 profiles are MK-governed, and not all MK models have S2 profiles (yet). The solution must handle partial overlap gracefully.

### 2.4 What Works

- ✅ M² `/execute` routes correctly using MK profile keys
- ✅ M² `/api/worker/models` serves MK governance data
- ✅ S2 `/api/heavy/profiles` serves runtime profiles with lifecycle
- ✅ S5 execution profiles linked to MK by shared key (`qwen3_8b_fp4`)
- ✅ Caddy routes exist for both `/router/*` and `/m2/*`
- ✅ AP-1 (M2Client) committed on `feature/wp-3.3a-ui-workers`

### 2.5 What's Broken

- ❌ UI cannot match S2 profiles to MK capabilities (different keys)
- ❌ UI must query two APIs and merge results (violates C-1, C-3)
- ❌ No single source for "all available profiles with capabilities + lifecycle status"
- ❌ M² `/execute` expects MK key, UI only knows S2 key
- ❌ Architecture not multi-device-ready: S2 assumes single Spark

---

## 3. Design

### 3.1 Foundational Insight: What Is Governance vs. Infrastructure?

This is the pivotal architectural question. The answer determines everything.

**Model existence is an infrastructure fact, not a governance decision.** The Agent on each device knows which models are physically available. That is ground truth. MK has never been on the device — it cannot be the source of truth for what exists.

**MK's role is policy overlay:** "Of all discovered models, THIS one may act as a worker, with THESE limits." That is governance. The registry underneath is a discovery/service concern.

This leads to three conceptual layers:

```
┌─────────────────────────────────────────────────┐
│  Layer 3: GOVERNANCE OVERLAY (MK)               │
│  "This model MAY act as worker, with these      │
│   capabilities, limits, and status."             │
│  Owner: MK (worker_models.yaml)                 │
├─────────────────────────────────────────────────┤
│  Layer 2: AGGREGATION + UNIFIED API (M²)        │
│  "Across all devices, these models exist,        │
│   and here is their combined profile."           │
│  Owner: M² (new unified endpoint)               │
├─────────────────────────────────────────────────┤
│  Layer 1: DEVICE RUNTIME REGISTRY               │
│  "I have these models. Here is their status."    │
│  Phase 3.3a: S2 Router (polled by M²)           │
│  Target:     Epoptis (agents push, M² reads)    │
└─────────────────────────────────────────────────┘
```

### 3.2 Canonical Model ID

**Decision: The HuggingFace model ID (or Ollama tag) is the canonical identifier.**

Rationale:
- Already present in both `runtimes.yaml` (`model_name`) and `worker_models.yaml` (`model_id`)
- Device-independent: same model on Device A and Device B has the same HF ID
- Externally defined: not invented by Gepetto, anchored to the model provider
- Unique per model variant: `nvidia/Qwen3-8B-FP4` ≠ `nvidia/Qwen3-8B-FP8`
- Ollama tags (`qwen2.5:32b`) fit the same pattern — provider-defined, unique

**What this means:**
- `model_id` becomes the join key across all systems
- S2 `id` (`vllm-qwen8b-fp4`) remains as internal deployment identifier
- MK `profile_key` (`qwen3_8b_fp4`) remains as internal config key
- S5 continues to link to MK by MK's internal key (unchanged)
- The only NEW thing: M² joins S2 and MK on `model_id`/`model_name`

### 3.3 Unified Profile API (M² as Aggregator)

**Decision: M² serves a new `GET /api/profiles` endpoint — the canonical aggregated runtime/governance profile view.**

This is not a "UI badge API." It is a **systemwide read model endpoint** for any consumer that needs to know what models exist and what they can do. Consumers include: UI, M² internal routing, and future consumers (Workers, E³).

M² fetches S2 runtime data and overlays MK governance on each request. **No startup caching of the profile list** — S2 is localhost, latency is negligible, and stateless proxying ensures M² always reflects current runtime reality (containers started/stopped while M² is running).

```
GET /api/profiles → [
  {
    "model_id": "nvidia/Qwen3-8B-FP4",           // Canonical ID
    "display_name": "Qwen3-8B-FP4 (NVFP4) — Worker Default",
    "runtime": "vllm",
    "device": "spark",

    // --- From S2 (Layer 1: Infrastructure) ---
    "runtime_profile_id": "vllm-qwen8b-fp4",     // Lifecycle-only (see §3.9)
    "runtime_status": "running",                   // idle | loading | running | error | offline
    "max_seq_len": 32768,

    // --- From MK (Layer 3: Governance) ---
    "capabilities": ["chat", "worker"],
    "governance_status": "recommended",            // recommended | supported | experimental | paused
    "context_limit": 32768,
    "max_tokens": 2048,
    "worker_ready": true                           // capabilities includes 'worker' AND S5 online
  },
  {
    "model_id": "nvidia/Qwen3-32B-FP4",
    "display_name": "vLLM | Qwen3 32B | FP4",     // From S2 (no MK entry)
    "runtime": "vllm",
    "device": "spark",

    "runtime_profile_id": "vllm-qwen32b-fp4",
    "runtime_status": "idle",
    "max_seq_len": 32768,

    "capabilities": ["chat"],                      // Default: chat-only (no MK governance)
    "governance_status": null,                     // Not MK-governed
    "context_limit": 32768,
    "max_tokens": null,
    "worker_ready": false
  },
  {
    "model_id": "qwen2.5:32b",                    // Ollama tag as canonical ID
    "display_name": "Qwen2.5-32B (Ollama)",
    "runtime": "ollama",
    "device": "spark",

    "runtime_profile_id": null,                    // No S2 Heavy profile (Ollama always-on)
    "runtime_status": "running",                   // Ollama always-on
    "max_seq_len": null,

    "capabilities": ["chat"],
    "governance_status": "supported",
    "context_limit": 32768,
    "max_tokens": 2048,
    "worker_ready": false
  }
]
```

**Merge logic in M² (pseudocode):**

```
profiles = {}

# Step 1: Fetch S2 profiles (fresh per request, no caching)
for p in s2_profiles_client.get_heavy_profiles():
    profiles[p.model_name] = {
        model_id: p.model_name,
        display_name: p.display,              # S2 display as default
        runtime_profile_id: p.id,
        runtime_status: p.status,
        runtime: p.runtime,
        max_seq_len: p.max_seq_len,
        capabilities: ["chat"],               # Default: no MK = chat-only
        governance_status: null,
        worker_ready: false,
    }

# Step 1b: Fetch Ollama models from S2
for m in s2_profiles_client.get_ollama_models():
    profiles[m.id] = {
        model_id: m.id,                       # Ollama tag (no nvidia/ prefix)
        display_name: m.display,
        runtime_profile_id: null,             # No S2 Heavy profile
        runtime_status: "running",            # always-on
        runtime: "ollama",
        ...
    }

# Step 2: Overlay MK governance
for mk_key, mk in mk_worker_models.items():
    mid = mk.model_id
    if mid in profiles:
        # display_name rule: MK wins when present (see §3.10)
        profiles[mid].display_name = mk.display_name
        profiles[mid].capabilities = mk.capabilities
        profiles[mid].governance_status = mk.status
        profiles[mid].context_limit = mk.context_limit
        profiles[mid].max_tokens = mk.max_tokens
        profiles[mid].worker_ready = "worker" in mk.capabilities and s5_online
    else:
        # MK model without S2 profile (e.g. Nemotron — not yet deployed)
        profiles[mid] = {
            model_id: mid,
            display_name: mk.display_name,
            runtime_profile_id: null,
            runtime_status: "not_deployed",
            capabilities: mk.capabilities,
            governance_status: mk.status,
            worker_ready: false,              # No runtime = not ready
        }

return sorted(profiles.values())
```

### 3.4 Execution Path: model_id Replaces profile_key

**Current:** UI sends `model_profile: "qwen3_8b_fp4"` (MK key) to `POST /execute`.  
**New:** UI sends `model_id: "nvidia/Qwen3-8B-FP4"` (canonical ID) to `POST /execute`.

M² resolves `model_id` → MK governance internally. The UI never sees MK's internal key.

Similarly, when M² forwards to S2 for chat-only, M² resolves `model_id` → `runtime_profile_id` internally. The UI never sees S2's internal `id`.

```
ExecuteRequest (revised):
  message: str
  model_id: str           # Canonical: "nvidia/Qwen3-8B-FP4" or "qwen2.5:32b"
  correlation_id: str
```

**Internal resolution in M²:**

```
model_id → lookup in mk_worker_models (by model_id field)
         → if found with worker capability → MK key → governance bundle → S5
         → if found with chat-only         → runtime_profile_id → S2
         → if not found in MK              → runtime_profile_id → S2 (default: chat)
```

**Routing clarification (AD-3.7):** Absence of MK worker governance for a model means **no worker authorization exists** — not that the worker is unavailable. Routing such a model to S2 for chat is deterministic policy-driven routing, not a silent fallback. AD-3.7 ("no silent S2 fallback") applies only when a worker-authorized model fails to execute because S5 is down — that must remain a hard error.

**Backward compatibility:** `model_profile` (old MK key) is accepted during WP 3.3a implementation as a transition aid. If both fields are present, `model_id` wins. Deprecation warning logged.

> **`model_profile` support is a temporary transition aid for WP 3.3a implementation only and MUST be removed immediately after AP-2/AP-3 validation. Not "next WP" — same branch cleanup.**

### 3.5 RuntimeLaunch: Start/Stop via runtime_profile_id

RuntimeLaunch needs to start/stop containers. This remains an S2 concern — the UI sends the `runtime_profile_id` to S2's existing `/api/heavy/load` and `/api/heavy/stop` endpoints. These are infrastructure operations, not governance.

```
UI knows from /api/profiles:
  model_id: "nvidia/Qwen3-8B-FP4"
  runtime_profile_id: "vllm-qwen8b-fp4"

Start: POST /router/api/heavy/load  { profile_id: "vllm-qwen8b-fp4" }
Stop:  POST /router/api/heavy/stop
Chat:  POST /m2/execute              { model_id: "nvidia/Qwen3-8B-FP4" }
```

The UI uses `model_id` for execution (via M²) and `runtime_profile_id` for lifecycle (via S2). Both come from the same `/api/profiles` response — no merging required.

### 3.6 Multi-Device Readiness

With a second device, the aggregation layer (M²) simply adds a second source:

```
# Phase 3.x (multi-device)
profiles = {}

for device in [spark_a, spark_b]:
    for p in device.agent.get_profiles():
        key = (p.model_id, device.name)    # Same model on 2 devices = 2 entries
        profiles[key] = { ..., device: device.name }

# MK overlay unchanged — model_id is device-independent
for mk_key, mk in mk_worker_models.items():
    for key in profiles where key.model_id == mk.model_id:
        overlay(profiles[key], mk)
```

No structural change needed. The `device` field in `/api/profiles` already exists (hardcoded "spark" today, dynamic tomorrow).

### 3.7 Ollama Handling

Ollama models use provider tags (`qwen2.5:32b`) instead of HuggingFace IDs. This works naturally:

- S2 `runtimes.yaml` Ollama section has `id: "qwen2.5:32b"`
- MK `worker_models.yaml` has `model_id: "qwen2.5:32b"`
- Join key works identically
- Ollama models have **no `nvidia/` prefix** and **no `runtime_profile_id`** — they are always-on and not managed through S2 start/stop scripts
- The M² aggregation logic handles this: `runtime_profile_id: null`, `runtime_status: "running"`

No special case needed. The canonical ID is "whatever the model provider calls it."

### 3.8 Target Architecture vs. Phase 3.3a Stepping Stone

#### The Full Vision: Epoptis as Runtime Registry

The Target Architecture defines Epoptis (N5) as "The Observer — What is happening?" The Phase3 Strategic Plan specifies two strands:

- **Strand 1 (WP 3.4): System Inventory** — file scanner, component registry, dependency facts, minimal query API
- **Strand 2 (WP 3.9+): Nervous System Loop** — signal/event stream, telemetry

The Profile-ID problem reveals that **Strand 1 needs a runtime dimension** beyond static file inventory. The system doesn't just need to know "which source files exist" — it needs to know "which models are running on which devices right now."

#### Target State: Epoptis Runtime Registry (Push-Based)

```
┌──────────────────────────────────────────────────────────────────┐
│                        CONSUMERS                                 │
│   UI ──→ M² /api/profiles ──→ reads Epoptis                     │
│   M² /execute ──→ reads Epoptis + MK overlay ──→ routes         │
│   E³ (future) ──→ reads Epoptis for optimization                │
│   Workers ──→ read Epoptis for system self-knowledge             │
└──────────────────────────────────────────────────────────────────┘
                              ▲ QUERY
┌──────────────────────────────────────────────────────────────────┐
│                    EPOPTIS RUNTIME REGISTRY                       │
│   Table: runtime_models                                          │
│   ┌───────────────────────────────────────────────────────┐      │
│   │ model_id (PK)  │ device    │ status  │ capabilities  │      │
│   │ nvidia/Qwen3…  │ spark-a   │ running │ [chat,worker] │      │
│   │ nvidia/Qwen3…  │ spark-b   │ idle    │ [chat,worker] │      │
│   │ qwen2.5:32b    │ spark-a   │ running │ [chat]        │      │
│   └───────────────────────────────────────────────────────┘      │
│   + MK governance overlay (joined at query time)                 │
│   + Heartbeat tracking (last_seen, health)                       │
│   + History (append-only, per Epoptis §3: immutable)             │
└──────────────────────────────────────────────────────────────────┘
                              ▲ PUSH (register/heartbeat)
┌──────────────────────────────────────────────────────────────────┐
│                      DEVICE AGENTS                                │
│   Spark-A Agent ──→ POST /register {models: [...], status: ...}  │
│   Spark-B Agent ──→ POST /register {models: [...], status: ...}  │
│   (Ollama service ──→ reported by local agent)                   │
└──────────────────────────────────────────────────────────────────┘
```

**Why this is architecturally correct:**

1. **Epoptis observes, doesn't control** (Target Architecture §8, Prohibition 3). A registry that receives heartbeats is pure observation.
2. **Agents push truth, Epoptis stores truth.** No polling, no aggregation latency. The agent knows best what's running.
3. **MK stays governance overlay.** MK doesn't need to know what exists — Epoptis tells it. MK says what's allowed.
4. **M² stays thin router.** M² reads Epoptis + MK, routes. No aggregation responsibility.
5. **Multi-device is native.** A second agent just pushes to the same registry. No structural change.
6. **Consumers multiply without pain.** UI, M², E³, Workers all read the same registry. No God-service bottleneck.

**Data lifecycle:**

| Event | Agent Action | Epoptis Action |
|-------|-------------|----------------|
| Model started | `POST /register` with `status: running` | Upsert `runtime_models` |
| Model stopped | `POST /register` with `status: idle` | Upsert `runtime_models` |
| Heartbeat (periodic) | `POST /heartbeat` with device status | Update `last_seen`, flag stale entries |
| Device offline | Agent stops heartbeating | Epoptis marks entries `status: unreachable` after timeout |
| New device joins | Agent sends full model list | New entries in `runtime_models` |

#### Phase 3.3a Stepping Stone: M² Stateless Proxying

Building Epoptis now would block WP 3.3a further. The pragmatic path:

**Phase 3.3a (now):** M² implements the aggregation logic as stateless per-request proxying of S2 data overlaid with MK policy. No startup cache — always fresh from S2. Simple, fast to build, unblocks AP-2.

**WP 3.4 (next):** Epoptis v0.1 implements the runtime registry table. Agent push-registration is added. M² switches its data source from "poll S2" to "read Epoptis." The `/api/profiles` response schema stays identical — consumers don't notice.

```
Phase 3.3a (Stepping Stone):
  UI → M² /api/profiles → M² fetches S2 (per request) + overlays MK → response

WP 3.4 (Target):
  UI → M² /api/profiles → M² reads Epoptis + overlays MK → response
                                    ↑
                              Epoptis ← Agent push
```

**The API contract is the stable interface.** The backend plumbing changes; the consumer contract doesn't. This is the key architectural guarantee.

#### What This Means for the Concept

The design in Sections 3.2–3.7 remains valid as-is for Phase 3.3a. The `model_id` canonical key, the `/api/profiles` response schema, the MK governance overlay, the UI single-source principle — all survive the transition to Epoptis unchanged.

**The only thing that changes in WP 3.4:**
- M² stops polling S2 for model inventory
- M² starts reading Epoptis `runtime_models` table
- Agents start pushing to Epoptis instead of being polled
- S2 continues to own lifecycle (start/stop) — that never moves

### 3.9 Hard Constraints (Post-Review)

These constraints are non-negotiable and protect the architecture from erosion.

#### Identity Constraints

- `model_id` is the **canonical public identity** across UI, M², and execution entry. It is the only identifier that crosses service boundaries as a primary key.
- `runtime_profile_id` is an **infrastructure-local lifecycle identifier** exposed for start/stop operations only. It is not the canonical execution identity and **must not be used as a cross-service join key**.
- `profile_key` (MK internal) and `id` (S2 internal) remain internal configuration keys within their respective systems. Neither is exposed as a public API identifier.
- UI **must never** join profile sources on its own. `GET /api/profiles` is the **sole** profile source for UI.

#### M² Aggregation Scope Fence

`GET /api/profiles` is a temporary read-model implementation in M², not a permanent runtime registry. M² in its aggregator role **MUST NOT:**

- Own deployment truth (that belongs to device agents / S2 / Epoptis)
- Own runtime lifecycle (start/stop belongs to S2)
- Persist long-term registry state (that belongs to Epoptis)
- Become the authoritative historical store (that belongs to Epoptis)
- Infer capabilities without explicit MK overlay or runtime fact
- Import `EC.workerbee` or `EC.router` code (HTTP clients only, AD-3.8)

#### Governance Routing Clarity

- MK overlays worker capability where governance exists
- Absence of MK worker governance means **no worker authorization** — the model is not a worker
- Chat routing for non-governed models is a permitted infrastructure-level default path, not a silent fallback
- AD-3.7 ("no silent S2 fallback") applies exclusively when a **worker-authorized** model cannot execute because S5 is down — that remains a hard error

### 3.10 Display Name Precedence Rule

| Scenario | display_name Source | Rationale |
|----------|-------------------|-----------|
| MK entry exists | MK `display_name` wins | MK is governance authority, curates user-facing names |
| No MK entry, S2 profile exists | S2 `display` field | Infrastructure default |
| No MK, no S2 (should not happen) | `model_id` as fallback | Last resort, never mix |

Rule: **Never mix sources for the same model's display_name. Never guess.**

### 3.11 UI Rendering Rules for Partial Coverage

| Profile State | Badge | Lifecycle (Start/Stop) | Execute via M² | Visual |
|---|---|---|---|---|
| **Full stack** (S2 + MK + S5) | 🐝 Worker | ✅ via `runtime_profile_id` | ✅ Worker or Chat | Normal card |
| **S2 only** (no MK governance) | — (no badge) | ✅ via `runtime_profile_id` | ✅ Chat only | Normal card |
| **MK only** (not deployed) | 🐝 (greyed) | ❌ no runtime | ❌ not available | Greyed / disabled |

These are explicit rendering rules, not suggestions. The UI implements exactly these three states based on the presence/absence of `runtime_profile_id`, `governance_status`, and `worker_ready` in the `/api/profiles` response.

---

## 4. Key Decisions

| # | Decision | Rationale | Alternative Considered |
|---|----------|-----------|----------------------|
| **D-1** | **model_id (HF ID / Ollama tag) is the canonical identifier** | Device-independent, already in both configs, provider-defined | MK key as canonical (rejected: MK is policy, not identity), S2 key as canonical (rejected: deployment-specific, not stable across devices) |
| **D-2** | **Model existence = infrastructure fact (EC/Agent), not governance** | Agent on device is ground truth. Multi-device makes this obvious. MK cannot know what's physically deployed. | MK as registry owner (rejected: MK has no device access, cannot verify existence) |
| **D-3** | **MK = governance overlay, not model registry** | MK defines what's ALLOWED, not what EXISTS. Clean separation of concerns. | MK as single source (rejected: breaks with multi-device, conflates policy with infrastructure) |
| **D-4** | **M² serves unified `/api/profiles`** — canonical aggregated runtime/governance profile view | Systemwide read model endpoint for UI, M² internal, and future consumers. M² is already the orchestration layer (AD-3.2). | UI merges S2+M² (rejected: C-1, C-3), S2 serves unified (rejected: S2 has no governance data) |
| **D-5** | **`/execute` takes `model_id`, not MK key** | UI should never know internal keys. Canonical ID is the public API contract. | Keep MK key in API (rejected: leaks internal structure to UI) |
| **D-6** | **S2 `id` remains for lifecycle ops only** | Start/stop is an infrastructure concern. S2 owns it. `runtime_profile_id` must not become a cross-service join key. | Remove S2 IDs (rejected: unnecessary disruption, S2 needs them for script mapping) |
| **D-7** | **Target architecture = Epoptis Runtime Registry (push-based)** | Agents push model state to Epoptis. M² and UI consume Epoptis. Aligns with Target Architecture N5 and Phase3 Strategic Plan §4 Strand 1. | M² as permanent aggregator (rejected: becomes God-service at scale, wrong domain ownership) |
| **D-8** | **Phase 3.3a uses M² stateless per-request proxying as stepping stone** | Same API contract as target. M² fetches S2 per request, overlays MK. No caching. Replaced in WP 3.4 when Epoptis exists. ~60 lines throwaway code. | Pull Epoptis forward (rejected: blocks 3.3a further, over-engineers for single device) |

---

## 5. Review Questions

| # | Topic | Question | Author Recommendation |
|---|-------|----------|-----------------------|
| 1 | **Canonical ID** | Is HuggingFace model_id the right canonical key? Could model families evolve (e.g., same HF ID, different quantization served differently)? | **Yes, HF model_id.** Each quant variant has a unique HF ID (`Qwen3-8B-FP4` ≠ `Qwen3-8B-FP8`). If a model exists without HF ID, the Ollama tag or a synthetic `runtime:name` serves the same role. |
| 2 | **M² as aggregator** | Should M² really aggregate S2 data, or should a new dedicated registry service exist? | **M², no new service.** M² is already the unified entry point (AD-3.2). Adding aggregation is a natural extension. A new service adds operational complexity for no architectural benefit at current scale. Scope-fenced per §3.9. |
| 3 | **MK without S2 profile** | Nemotron is in MK but has no S2 profile. Should `/api/profiles` show it? | **Yes, with `runtime_status: "not_deployed"`.** The UI renders it greyed/disabled per §3.11. MK approved it for worker use — the runtime just isn't set up yet. Hiding it loses information. |
| 4 | **S2 without MK entry** | 10+ S2 profiles have no MK governance. Default capabilities? | **Default `["chat"]`, `governance_status: null`.** These are Heavy chat models. No governance = no worker authorization. UI shows them without 🐝 badge per §3.11. |
| 5 | **Execution with non-MK model** | If UI sends `/execute` with a model_id that has no MK entry (pure chat model), should M² accept it? | **Yes, route to S2.** Absence of MK worker governance = no worker authorization exists. Chat routing is a permitted infrastructure-level default, not a silent fallback. See §3.9 Governance Routing Clarity. |
| 6 | **M² fetching S2 per request** | Should M² cache S2 profiles at startup or fetch per request? | **Per request, no caching.** S2 is localhost, latency negligible. Containers start/stop dynamically — caching risks stale data. Keep it stateless. (Gemini review correction incorporated.) |
| 7 | **Multi-device: model_id collision** | Same model on two devices → same `model_id`. How to distinguish? | **Compound key: `(model_id, device)`.** Phase 3.x concern, but the response schema already includes `device`. Two entries for the same model on different devices is correct behavior. |
| 8 | **Epoptis scope expansion** | Should WP 3.4 (Epoptis v0.1) include runtime registry alongside static system inventory, or should runtime registry be a separate WP? | **Include in WP 3.4.** The three-table schema from Legacy_Patterns (nodes, sources, edges) already covers "system components." Runtime models are system components. Adding a `runtime_models` table or extending `nodes` with runtime state is natural scope, not creep. |
| 9 | **Stepping stone risk** | Is the M² proxying approach for Phase 3.3a acceptable, or should we pull Epoptis forward? | **M² proxying is acceptable.** WP 3.4 is next after 3.3a/3.3b. The gap is weeks, not months. The API contract is stable. The proxying code is ~60 lines that get replaced, not refactored. |
| 10 | **Agent push protocol** | Should agent registration be HTTP push, or should Epoptis poll agents? | **Agent pushes.** Agents know when state changes (model started/stopped). Polling adds latency and complexity. Push is simpler and scales to N devices without Epoptis needing to know about devices upfront. |

---

## 6. Affected Files (Inventory)

### 6.1 M² Service (Core Changes)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/M2/service.py` | Main | New `/api/profiles` endpoint, revise `/execute` to accept `model_id`, add S2 client calls | ~80 |
| `Gepetto/M2/flow/execution_router.py` | Main | `decide_route()` accepts `model_id`, resolves to MK key internally | ~30 |
| `Gepetto/M2/clients/__init__.py` | Main | **NEW** — package init | ~2 |
| `Gepetto/M2/clients/s2_profiles_client.py` | Main | **NEW** — httpx client for S2 `/api/heavy/profiles` and `/api/heavy/status` | ~60 |

### 6.2 MK Governance (No Structural Change)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/MK/policies/worker_models.yaml` | Main | No change needed. `model_id` field already exists. | 0 |

### 6.3 S2 Router (Minimal API Surface Extension)

S2 remains unchanged in responsibility. Its heavy profiles API requires a minimal schema extension so that M² can consume canonical runtime facts over HTTP instead of reconstructing them indirectly. No routing, lifecycle, or architectural role changes.

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/EC/router/config/runtimes.yaml` | Main | No change needed. `model_name` field already exists. | 0 |
| `Gepetto/EC/router/config/runtimes_schema.py` | Main | Add `model_name` + `max_seq_len` to `HeavyProfileResponse` | ~2 |
| `Gepetto/EC/router/api/heavy.py` | Main | Pass `model_name` + `max_seq_len` in `get_profiles()` | ~2 |
| `Gepetto/EC/router/FACT_SHEET.md` | Main | Update response schema documentation | ~1 |

### 6.4 S5 Worker Bee (Minimal)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/EC/workerbee/profiles/execution_profiles.yaml` | Main | No change. S5 links to MK by internal key (M² resolves). | 0 |

### 6.5 UI (WP 3.3a Integration)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/EC/ui/js/services/m2-client.js` | Main | Add `getProfiles()` method, revise `execute()` to use `model_id` | ~15 |
| `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` | Main | Replace dual S2+M² polling with single `M2Client.getProfiles()` | ~30 |
| `Gepetto/EC/ui/js/panels/chat-heavy-view.js` | Main | `handleSend()` passes `model_id` instead of S2 profile ID | ~10 |

### 6.6 Tests

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/M2/tests/test_profiles_api.py` | Main | **NEW** — unified profiles endpoint tests | ~120 |
| `Gepetto/M2/tests/test_execution_router.py` | Main | Update tests: model_id input instead of profile_key | ~40 |

---

## 7. Dependencies & Risks

### 7.1 Dependencies

| Dependency | Status | Impact |
|------------|--------|--------|
| M² can reach S2 over HTTP | ✅ Both on localhost | New: M² → S2 is a new service dependency |
| `model_name` present in all S2 profiles | ✅ Verified in runtimes.yaml | All 13 Heavy + 6 Ollama profiles have it |
| `model_id` present in all MK entries | ✅ Verified in worker_models.yaml | All 5 entries have it |
| AP-1 (M2Client) committed | ✅ On feature branch | M2Client exists, needs `getProfiles()` |

### 7.2 Risks

| Risk | Impact | Mitigation |
|------|--------|-----------|
| M² → S2 HTTP call adds latency to `/api/profiles` | Low | S2 is localhost. Per-request fetch is negligible. |
| S2 offline → M² cannot aggregate | Medium | M² returns MK-only profiles with `runtime_status: "unknown"`. Degraded but functional. |
| model_id format diverges across runtimes | Low | HF IDs are standardized. Ollama tags are stable. No custom format. |
| Breaking change to `/execute` contract | Medium | `model_profile` accepted during transition, removed after AP-2/AP-3 validation (same branch). |
| M² aggregation becomes permanent | Medium | Scope fence in §3.9. WP 3.4 replaces with Epoptis. |

### 7.3 Fallback

If the unified `/api/profiles` approach proves too complex during implementation, a minimal fallback is:
- Add `model_id` field to existing M² `/api/worker/models` response (already has `model_id` from MK)
- Add `model_id` field to S2 `/api/heavy/profiles` response (from `model_name`)
- UI joins on `model_id` client-side

This violates C-1 (UI merging) but is mechanically simple. **NOT recommended — listed only as emergency escape.**

---

## 8. Work Packages

Each WP is self-contained — survives chat interruptions, has its own test gate, and produces a commit. Branch: `feature/wp-3.3a-ui-workers` (already exists from AP-1).

### WP 3.3ax-1: M² Unified Profiles API

**Goal:** M² serves `GET /api/profiles` — the single source for all model profiles with infrastructure facts + governance overlay.

**Scope:**
- `M2/clients/__init__.py` — NEW package
- `M2/clients/s2_profiles_client.py` — NEW httpx client fetching S2 `/api/heavy/profiles` + `/api/heavy/status` + Ollama models
- `M2/service.py` — NEW endpoint `GET /api/profiles` with merge logic per §3.3
- `M2/tests/test_profiles_api.py` — NEW tests covering all 3 partial-coverage states (§3.11), display_name precedence (§3.10), S2-offline degradation, Ollama handling

**Test gate:** `pytest M2/tests/test_profiles_api.py` — all pass. Manual: `curl /api/profiles` returns merged result.

**Commits:**
1. `feat(m2): add S2 profiles client`
2. `feat(m2): unified profiles API`
3. `test(m2): profiles API tests`

**Depends on:** Nothing (can start immediately).

---

### WP 3.3ax-2: M² Execute with model_id

**Goal:** `POST /execute` accepts `model_id` (canonical) instead of `model_profile` (MK internal key). M² resolves internally.

**Scope:**
- `M2/service.py` — Revise `ExecuteRequest` model: add `model_id`, keep `model_profile` as deprecated transition field
- `M2/flow/execution_router.py` — `decide_route()` accepts `model_id`, resolves to MK key via `model_id` lookup in `worker_models`
- `M2/tests/test_execution_router.py` — Update existing tests + add: model_id routing, non-MK model→S2, backward compat with `model_profile`, AD-3.7 hard error for worker-authorized + S5-down

**Test gate:** `pytest M2/tests/test_execution_router.py` — all pass. Manual: `POST /execute` with `model_id` routes correctly.

**Commits:**
1. `feat(m2): execute accepts model_id`
2. `test(m2): execution router model_id tests`

**Depends on:** WP 3.3ax-1 (needs S2 profiles client for runtime_profile_id resolution to S2).

---

### WP 3.3ax-3: UI Single-Source Integration

**Goal:** UI queries exclusively `M2Client.getProfiles()` for all profile data. No more dual S2+M² polling. Execution uses `model_id`.

**Scope:**
- `EC/ui/js/services/m2-client.js` — Add `getProfiles()`, revise `execute()` to send `model_id`
- `EC/ui/js/panels/runtime-launch-panel.js` — Replace `HeavyClient.getProfiles()` polling with `M2Client.getProfiles()`. Implement rendering rules per §3.11 (full-stack / S2-only / MK-only).
- `EC/ui/js/panels/runtime-launch-renderer.js` — Worker badge rendering based on `worker_ready` + `capabilities`
- `EC/ui/js/panels/chat-heavy-view.js` — `handleSend()` passes `model_id` from active profile

**Test gate:** Manual on Spark:
- Worker profile shows 🐝 badge, start/stop works, `/execute` routes correctly
- Chat-only profile shows no badge, chat works
- MK-only / not-deployed profile shows greyed state

**Commits:**
1. `feat(ui): M2Client getProfiles and model_id execute`
2. `feat(ui): unified profile source with rendering rules`

**Depends on:** WP 3.3ax-2 (needs `model_id` in `/execute`).

---

### WP 3.3ax-4: Cleanup & E2E Validation

**Goal:** Remove deprecated `model_profile` field. Full E2E smoke test. Docs update.

**Scope:**
- `M2/service.py` — Remove `model_profile` from `ExecuteRequest`, remove backward-compat logic
- `M2/tests/test_execution_router.py` — Remove backward-compat test
- `Workspace/master.md` — Update Section 6 (Current Ops)
- E2E Smoke Tests (manual on Spark):

| Test | Expected |
|------|----------|
| Worker profile: task → WorkerResult | 🐝 badge, M² routes to S5, tools execute |
| Chat-only profile: message → Chat | No badge, M² routes to S2, normal response |
| S5 offline + worker profile → hard error | AD-3.7: error shown, no silent fallback |
| M² offline → error in UI | No silent degradation |
| Ollama profile: message → Chat | Ollama tag as model_id, chat works |
| `pytest` full suite | 506+ tests pass, no regression |

**Commits:**
1. `refactor(m2): remove deprecated model_profile field`
2. `docs: breakout profile harmonization complete`

**Depends on:** WP 3.3ax-3 validated on Spark.

---

### WP Dependency Graph

```
WP 3.3ax-1 (Profiles API)
  │
  ▼
WP 3.3ax-2 (Execute model_id)
  │
  ▼
WP 3.3ax-3 (UI Integration)
  │
  ▼
WP 3.3ax-4 (Cleanup + E2E)
  │
  ▼
→ WP 3.3a AP-2 unblocked (Discovery & Badges proceed)
```

### Estimated Scope

| WP | New Files | Changed Files | Est. Lines | Tests |
|----|-----------|--------------|------------|-------|
| 3.3ax-1 | 3 | 1 | ~170 | ~120 (unit) |
| 3.3ax-2 | 0 | 3 | ~70 | ~40 (unit) |
| 3.3ax-3 | 0 | 4 | ~55 | manual |
| 3.3ax-4 | 0 | 3 | ~-30 (net removal) | E2E manual + regression |
| **Total** | **3** | **8** (some overlap) | **~265 net** | **~160 unit + E2E** |

---

## 9. Testing Checklist

| Test | Method | Validates |
|------|--------|-----------|
| `/api/profiles` returns all S2 profiles + MK overlay | Unit test (mocked S2) | Merge logic |
| MK model without S2 profile shows `not_deployed` | Unit test | Partial coverage: MK-only state |
| S2 profile without MK shows `capabilities: ["chat"]` | Unit test | Partial coverage: S2-only state |
| Full-stack profile shows worker badge + lifecycle | Unit test | Partial coverage: full-stack state |
| `display_name` follows precedence rule (MK wins) | Unit test | §3.10 |
| `/execute` with `model_id` → correct routing | Unit test | New resolution path |
| `/execute` with old `model_profile` → still works (transition) | Unit test | Backward compat |
| `/execute` with non-MK model_id → routes to S2 chat | Unit test | Governance routing clarity |
| S2 offline → `/api/profiles` degrades gracefully | Unit test | Resilience |
| UI shows 🐝 badge on worker-capable profiles | Manual on Spark | E2E integration |
| UI shows greyed state for MK-only / not-deployed | Manual on Spark | §3.11 rendering |
| UI start/stop uses `runtime_profile_id` via S2 | Manual on Spark | Lifecycle unchanged |
| UI `/execute` uses `model_id` via M² | Manual on Spark | Execution path |
| Ollama profile appears correctly (no `runtime_profile_id`) | Manual on Spark | Ollama handling |
| All 506+ existing tests still pass | `pytest` | No regression |

---

## 10. Strategic Alignment

This concept must validate against the Target Architecture and Phase3 Strategic Plan.

| Architectural Principle | This Concept | Status |
|---|---|---|
| **Target Arch §8:** Epoptis observes, doesn't control (Prohibition 3) | Epoptis Registry receives heartbeats, stores facts. No control flow. | ✅ Aligned |
| **Target Arch §3:** Epoptis under `Gepetto/Epoptis/` | WP 3.4 creates `Gepetto/Epoptis/registry/`. Phase 3.3a stepping stone lives in M². | ✅ Aligned (Phase 3.3a is temporary) |
| **Target Arch §8/§11:** EC must not self-govern — Tier 1 governs | S2 provides infrastructure facts only. MK provides governance overlay. M² orchestrates. EC doesn't decide capabilities. | ✅ Aligned |
| **Target Arch §12:** Worker config via M² API, not filesystem | UI reads `/api/profiles` from M². No filesystem access for config. | ✅ Aligned |
| **Phase3 SP §4:** Two Epoptis strands, separately | Runtime Registry extends Strand 1 (System Inventory). No Strand 2 (telemetry) scope creep. | ✅ Aligned |
| **Phase3 SP AD-3.2:** Unified Execution Entry Point = M² | `/execute` stays in M². Profile aggregation is natural extension. | ✅ Aligned |
| **Phase3 SP AD-3.7:** No silent S2 fallback | Non-MK models route to S2 explicitly based on absence of worker authorization. Worker-authorized models that fail on S5 = hard error. | ✅ Aligned (clarified per §3.9) |
| **Phase3 SP AD-3.8:** M² must NOT import EC.workerbee | M² imports S2 client (HTTP), not S2 code. Clean boundary. | ✅ Aligned |
| **Legacy_Patterns Pattern 5:** System Knowledge Store Schema (3 tables) | Epoptis `runtime_models` can be a fourth table in the same schema, or an extension of `nodes` with `kind: runtime_model`. Compatible. | ✅ Compatible |
| **Phase3 SP §6.3 WP 3.8:** Multi-Device | `model_id + device` compound key, agent push model. Multi-device-native. | ✅ Forward-compatible |

---

## 11. Handoff to WP 3.3a

After WP 3.3ax is implemented, WP 3.3a AP-2 (Discovery & Badges) is unblocked:

- RuntimeLaunch polls `M2Client.getProfiles()` instead of dual S2+M² queries
- Each profile carries `capabilities`, `worker_ready`, and `runtime_status` — direct rendering per §3.11
- `handleSend()` passes `model_id` from the active profile to `M2Client.execute()`
- No merging, no mapping, no heuristic in the UI

The WP 3.3a concept (v0.3) remains valid. Only the data source changes (unified `/api/profiles` instead of separate S2 + M² calls). AP-2 through AP-8 proceed as designed.
