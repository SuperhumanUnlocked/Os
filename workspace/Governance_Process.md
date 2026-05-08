# Gepetto Governance Process

**Version:** v2.0
**Status:** IST-Snapshot nach BL-051 (AP-1 bis AP-11d abgeschlossen, AP-12 = Erstellung dieses Dokuments)
**Date:** 2026-05-08
**Supersedes:** `workspace/Finished/BL-046_Governance_Process_v1.0.md`
**Peer documents:** `workspace/Target_Architecture.md`, `workspace/Coding_Invariants.md`

---

## 0. Purpose

Authoritative IST-Snapshot des Gepetto Governance-Prozesses nach Abschluss von BL-051 Phase 2. Beschreibt, **was heute im Code steht** — nicht, was als Soll-Architektur gewünscht ist.

**Aufgabenteilung:**

| Aspekt | Heimat |
|---|---|
| IST-Zustand | dieses Dokument |
| Soll-Architektur | `workspace/Target_Architecture.md` |
| Plan für Folge-Änderungen | jeweilige BL-Concepts in `workspace/BL-XXX_*.md` |
| Code-level Invarianten | `workspace/Coding_Invariants.md` |

**Nicht im Scope:** Architekturvorschläge, Soll-Zustand, Patches. Das Dokument bleibt deskriptiv. Schwachstellen-Inventar in §10 ist beobachtend, nicht präskriptiv — es listet die bei BL-051-Closure erkannten offenen Punkte als Eingabe für nachgelagerte BLs.

**Lebenszyklus:** Kein Triangle-Review im Rahmen von BL-051 — das Schwachstellen-Inventar speist sich in den BacklogMaster (§11). Eine v3.0-Analyse mit Triangle-Review ist sinnvoll, sobald die in §11 gelisteten BLs substantiellen Fortschritt gemacht haben (insbesondere BL-036, BL-050, BL-052, BL-060), weil dann Stand und Schwachstellen-Bild substantiell anders aussehen werden.

---

## 1. Leitprinzipien (Soll, gemäss Target Architecture)

Diese Prinzipien sind in `Target_Architecture.md` v1.3 verankert und gelten als Bewertungsmaßstab für den IST-Zustand. Verletzungen sind in §10 als Schwachstelle aufgeführt.

| # | Prinzip | Architektur-Term | Operative Konsequenz |
|---|---|---|---|
| 1 | UI ist read-only Konsument von Governance-State | Encapsulation, Information Hiding | UI besitzt keinen State, mutiert keine DB. UI sendet Intent über Service-Endpoints |
| 2 | Jedes Governance-Attribut hat genau eine kanonische Heimat | Single Source of Truth | Wenn zwei Orte abweichen, ist einer per Definition falsch. Caches sind beratend |
| 3 | Zwei UI-Panels mit minimaler Kreuz-Kopplung | Separation of Concerns | Runtime-Launch und Governance leben getrennt. Chat liest nur per-Client-Status |
| 4 | Workflow-Reihenfolge nach Client-Typ | — | Internal: Runtime zuerst, Governance darüber. External: Governance zuerst, kein eigenes Runtime-Ownership |
| 5 | Abhängigkeitsrichtung: DB → Service → UI-stable DTO → UI-Konsument | Dependency Inversion via DTO | UI greift nicht abwärts durch (kein SQL, keine Pydantic-Introspection) |
| 6 | Repository-Surface gehört zum Vertrag | — | Aktive Prozess-Dokumente liegen im `workspace/`-Wurzelverzeichnis, abgelegt in `Finished/` nur bei Ablösung |
| 7 | Per-Client `workspace_root` ist die einzige operative Authority Boundary | — | `clients.workspace_root` ist authoritativ für Lese- und Schreibzugriff |

**Five Prohibitions** (`Target_Architecture.md` §8): M² definiert keine Policy · MK routet keinen Verkehr · Epoptis observiert nur · CORDIS regiert nicht · EC selbstgoverniert nicht.

---

## 2. Module & Player

```mermaid
flowchart LR
    UI[Workbench UI<br/>S3]
    M2[M² Service<br/>Port 8200]
    S1[S1 Access Service<br/>Port 8100]
    S2[S2 Router<br/>Port 8000]
    S5[S5 Worker Bee<br/>Port 8300]
    Caddy[Caddy Proxy<br/>Port 8080]
    Agent[Spark Agent<br/>Port 8000 on Spark]
    MKDB[(governance.db<br/>MK)]
    ECDB[(registry.db<br/>EC)]
    AccessDB[(access.db<br/>S1+M²-shared)]
    JSONL[(pending_queue.jsonl<br/>+ payload_dir)]
    MCP[MCP Adapter]

    UI --> Caddy
    Caddy --> S1
    Caddy --> S2
    Caddy --> M2
    MCP --> S1
    M2 -->|read| MKDB
    M2 -->|read| ECDB
    M2 -->|dispatch| S5
    M2 -.->|live discovery| Agent
    S1 -->|read+write| MKDB
    S1 -->|read+write| AccessDB
    S1 -->|read+write| JSONL
    S2 -->|read+write| ECDB
    S2 -->|lifecycle| Agent
    Agent -.->|status events| S2
```

**Player-Rollen:**

| Player | Rolle | Owns | Schreibt | Liest |
|---|---|---|---|---|
| UI (S3) | Konsument + Intent-Sender | nur Display-State | nichts direkt — nur Intent über Endpoints | UI-stable DTOs |
| M² | Unified Entry Point, Flow + Policy | `/execute` Routing-Entscheidungen, Governance-Bundle-Assembly | nichts in MK; assembliert pro Request | `clients` (MK), `runtime_instances` (EC) |
| S1 Access | Access/Governance-Operations | `clients.workspace_root`, `clients.{read,write}_auto_approve`, Sessions, Pending-Requests, AccessDecisions | clients-Spalten der eigenen Domäne, `access.db`, `pending_queue.jsonl` | `clients` (MK) |
| S2 Router | Runtime Lifecycle Orchestrator | Container-Lifecycle, Runtime Start/Stop | `runtime_instances.runtime_status`, `runtime_status_since`, `*_ui_value`-Spalten | `runtime_instances` (EC), `clients` (MK), Spark Agent |
| S5 Worker Bee | Worker-Execution | Worker-Request-Ausführung | nichts in Governance-Stores | Governance-Bundle (im Request-Body) |
| Spark Agent | Lokaler Runtime-Executor auf Spark | Container-Runtime-Details | nichts in DB (meldet an S2) | — |
| MCP Adapter | External-Client-Transport | — | — | leitet `X-Client-Id` an S1 weiter |
| Caddy | Reverse Proxy | — | — | UI → Service-Routing über `/access/*`, `/router/*`, `/m2/*` |

**IST-Beobachtung:** S1 mountet Endpoints, deren Logik in **M²-Modulen** lebt (`Gepetto/M2/flow/http_endpoints_ops_pending.py`, `Gepetto/M2/identity/http_endpoints_ops_sessions.py`). Der HTTP-Listener auf Port 8100 bedient damit sowohl S1- als auch M²-Funktionalität — siehe §10 Befund S-3.

---

## 3. Entitäten

### 3.1 Client

Registrierter Konsument von Gepetto-Diensten, identifiziert per `client_id`.

**Storage:** `governance.db.clients` (MK).

**Schema (19 Spalten, Live-DB-Stand 2026-05-08):**

| Spalte | Typ | NOT NULL | Default | Inhalt |
|---|---|---|---|---|
| `client_id` | TEXT | – | – | PK, z.B. `internal_2` |
| `display_name` | TEXT | – | – | Human-readable, kann NULL sein |
| `client_type` | TEXT | ✓ | – | `internal` oder `external` |
| `visible_in_ui` | INTEGER | ✓ | 1 | 0/1 — UI-Render-Filter |
| `active_profile_id` | TEXT | – | – | Pointer auf aktuell laufendes Profil (1:1) |
| `max_lines` | INTEGER | ✓ | 0 | Read-Limit (Zeilen) |
| `max_bytes` | INTEGER | ✓ | 0 | Read-Limit (Bytes) |
| `allow_full_file` | INTEGER | ✓ | 0 | 0/1 — Read ohne Limit erlaubt |
| `read_auto_approve` | INTEGER | ✓ | 0 | 0/1 — Read ohne Workflow |
| `write_auto_approve` | INTEGER | ✓ | 0 | 0/1 — Write ohne Workflow |
| `ollama_authorized` | INTEGER | ✓ | 0 | 0/1 — Ollama-Endpoint-Zugriff |
| `worker_authorized` | INTEGER | ✓ | 0 | 0/1 — Worker-Dispatch erlaubt |
| `governance_authorized` | INTEGER | ✓ | 0 | 0/1 — Ops-Endpoint-Zugriff |
| `registry_authorized` | INTEGER | ✓ | 0 | 0/1 — Registry-Read-Zugriff |
| `description` | TEXT | – | – | Freitext |
| `created_at`, `updated_at`, `updated_by` | TEXT | ✓ | – | Provenance |
| `workspace_root` | TEXT | – | – | Per-Client-Filesystem-Boundary (operativ) |

**Slot-Inventar (Live-DB 2026-05-08):**

| `client_id` | `display_name` | `client_type` | `visible_in_ui` | gov | wkr | reg | oll | r-auto | w-auto | `workspace_root` |
|---|---|---|---|---|---|---|---|---|---|---|
| `internal_0` | Gepetto_UI | internal | 0 | 1 | 1 | 1 | 0 | 1 | 0 | `D:\Lab` |
| `internal_1` | NULL | internal | 1 | 0 | 0 | 0 | 0 | 0 | 0 | NULL |
| `internal_2` | Spark | internal | 1 | 0 | 1 | 0 | 0 | 1 | 0 | `D:\Lab` |
| `internal_3` | NULL | internal | 0 | 0 | 0 | 0 | 0 | 0 | 0 | NULL |
| `external_1` | Claude | external | 1 | 0 | 0 | 0 | 0 | 1 | 1 | `d:\Lab` |
| `external_2` | ChatGPT | external | 0 | 0 | 0 | 0 | 0 | 0 | 0 | `D:\Lab` |
| `external_3` | NULL | external | 0 | 0 | 0 | 0 | 0 | 0 | 0 | NULL |

**Vier-Achsen-Authorization:** `governance_authorized`, `worker_authorized`, `registry_authorized`, `ollama_authorized`. Die `policy_role`-Achse aus v1.0 wurde in BL-051 AP-11c retired.

`internal_0` (Gepetto_UI) trägt alle vier Authz-Flags — Bootstrap-Admin-Identität.

### 3.2 Profile (Runtime Profile)

Startbare LLM-Konfiguration, owned by einen Client.

**Storage:** `registry.db.runtime_instances` (EC).

**Schema (55 Spalten, Live-DB 2026-05-08, gruppiert):**

| Gruppe | Spalten |
|---|---|
| Identity | `runtime_profile_id` (PK), `model_id` (NN), `runtime` (NN), `device` (NN), `client_id` (NN), `last_updated` (NN), `registered_at` (NN) |
| Container/Endpoint | `container_image`, `container_name`, `runtime_version`, `endpoint`, `health_url`, `port`, `start_script`, `stop_script` |
| Capacity (technical) | `max_seq_len`, `context_max_technical`, `kv_cache_budget_max_technical`, `worker_context_limit` |
| Capacity (UI bounds + values) | `context_ui_max`, `kv_cache_budget_ui_max`, `kv_cache_budget_ui_min`, `kv_cache_budget_ui_value`, `max_context_ui_value`, `max_context_ui_min`, `kv_cache_dtype`, `kv_cache_dtype_allowed` (JSON), `kv_cache_dtype_ui_value`, `worker_context_ui_value` |
| Warmup | `warmup_prompt` (default `'Hi'`), `warmup_max_tokens` (default 8), `warmup_timeout_sec` (default 30) |
| Capability + Worker | `capabilities` (JSON, default `'{}'`), `worker_capable` (default 0), `worker_status`, `fc_parser`, `default_max_tokens`, `default_temperature` |
| Lifecycle | `runtime_status` (default `'idle'`), `runtime_status_since` |
| Runtime extras | `cli_flags` (JSON, default `'{}'`), `quirks` (JSON, default `'{}'`) |
| Sedcard (denormalisiert) | `model_display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg` |
| Provenance | `created_via` (NN, default `'migration'`), `created_by`, `created_at` |

**Per-Client-Semantik:** Jede Profile-Row hat genau einen `client_id`-Owner. Profile sind nicht über Catalog-Overrides shared.

**Live-Verteilung (registry.db 2026-05-08):**

| | `tensorrt` | `vllm` | `ollama` |
|---|---|---|---|
| Rows | 6 | 10 | 0 (in AP-11c entfernt) |
| Alle `client_id` | `internal_2` | `internal_2` | – |
| Alle `runtime_status` | `OFF` | `OFF` | – |

**Status-Wertebereich (BL-051 AP-2 Migration 007):** `OFF`, `LOADING`, `RUNNING`, `ERROR`. Bestandsdaten korrekt migriert. **Schema-Default ist weiterhin `'idle'`** — Doku-Drift, siehe §10 Befund S-4.

### 3.3 Worker Capability

`runtime_instances.worker_capable` markiert Profile als worker-fähig.

**Setter heute:** Operator-set per Phase-1.4-Pump aus `worker_governance.yaml` (Legacy-YAML-Migration).
**Setter Soll:** Assessment Center (Epoptis-nah, BL-XXX, Forward-Looking).

**Bindung:** 1:1 zum besitzenden Client. Keine Cross-Client-Worker-Delegation.

### 3.4 Runtime Lifecycle

**IST-Stand nach BL-051:**

- Lifecycle-Status liegt **per-Profile** in `runtime_instances.runtime_status` (mit Zeitstempel `runtime_status_since`)
- `clients.active_profile_id` ist 1:1-Pointer vom Slot auf das aktive Profil
- `ClientRuntimeStatusDTO.active_profiles` ist eine **Liste** — Code-Kommentar: "may carry zero, one, or many entries — the single-active invariant is a UI state-machine concern, not a backend constraint"

```mermaid
stateDiagram-v2
    [*] --> OFF
    OFF --> LOADING: /heavy/load
    LOADING --> RUNNING: health check OK
    LOADING --> ERROR: timeout / failure
    RUNNING --> OFF: /heavy/stop
    RUNNING --> ERROR: container exit
    ERROR --> OFF: operator reset
```

**Writer:** S2 Router auf allen Übergängen (für die HTTP-bedienten Profile). Der Schreib-Pfad für Spark-Agent-getriggerte Übergänge ist im Survey nicht abschließend kartiert, siehe §10 Befund S-9.

**Diskrepanz Schema vs. DTO:** `clients.active_profile_id` (single) vs. `ClientRuntimeStatusDTO.active_profiles` (list) — siehe §10 Befund S-7.

### 3.5 Session (Read-Approval-Session)

Zeitlich begrenzte Lese-Permission.

**Storage:** `access.db` via `SQLiteSessionStore` (Klasse importiert aus `Gepetto.M2.identity.stores.sqlite_session_store`, instantiiert von S1 `AccessService`).

**Lebenszyklus:** Active bis `now >= expires_at`, Operator-Revoke, oder `clients.workspace_root`-Mutation (Auto-Revoke, siehe §6.5).

### 3.6 Session Request (Read-Pending)

Wartende Lese-Genehmigungs-Anfrage.

**Storage:** `access.db` via `SQLiteSessionRequestStore` (gleicher Mechanismus wie Sessions, gleiche DB-Datei).

**Auto-approve-Bypass:** `clients.read_auto_approve = 1` lässt Sessions ohne Pending entstehen.

### 3.7 Pending Write (Confirmation Hub)

Wartende Schreib-Operation, payload bis zur Approval gepuffert.

**Storage:** **JSONL-Eventlog** (`pending_queue.jsonl`) plus `payload_dir/` für die Write-Payloads. **Nicht** in einer SQLite-DB.

**Implementierung:** `Gepetto.M2.flow.confirmation_hub.ConfirmationHub`, von S1 `AccessService` instantiiert.

**Auto-approve-Bypass:** `clients.write_auto_approve = 1` führt zu sofortiger Ausführung.

### 3.8 Workspace Root (per-Client)

**Storage:** `clients.workspace_root` (TEXT, nullable).

**Operative Authority:** Einzige Boundary für Read/Write-Resolution. Server-side Authority gewinnt immer; MCP-Adapter-Bootstrap-Pfade sind nur client-seitige Anker.

**Bootstrap-Anker (separat):** `service.yaml workspace.root` plus `GEPETTO_WORKSPACE_ROOT` Env. Bootstrap-Anker für I/O-Komponenten (FileOperations, WriteExecutor, ConfirmationHub). Keine Sicherheitsgrenze. **BL-060 (PathResolver)** wird diesen Anker auflösen, indem I/O-Komponenten workspace-stateless werden.

**Mutations-Effekt:** Operator-Wechsel über Governance Panel triggert Preview-Apply-Zyklus mit Auto-Revoke aller Sessions des Clients und Reject aller Pending-Writes außerhalb der neuen Root.

### 3.9 AccessDecision

Ergebnis jedes Access-Checks in S1, an alle Adapter (HTTP, MCP) symmetrisch zurückgegeben.

**Dataclass `Gepetto.EC.file_service.access_service.AccessDecision`, 13 Felder:**

| Feld | Typ | Inhalt |
|---|---|---|
| `status` | `DecisionStatus` (Enum) | Finaler Verdict |
| `client_id` | str | Geprüfter Client |
| `client_type` | str | `internal` / `external` |
| `action` | str | Verb (`read`, `write`, `edit`, …) |
| `path` | str | Eingabe-Pfad |
| `reason` | Optional[str] | Stable Code (`auto_approved`, `session_active`, `workflow_required`, `client_not_authorized`, `unknown_action`, …) |
| `request_id` | Optional[str] | Korrelation für Workflow-Pfade |
| `expires_at` | Optional[str] | Bei Session-Pfad |
| `meta` | Optional[Dict] | Adapter-spezifisch |
| `resolved_path` | Optional[str] | Absoluter, kanonisierter Pfad |
| `client_workspace_root` | Optional[str] | Effektive Root zum Decision-Zeitpunkt |
| `requested_path_kind` | Optional[str] | `'relative'` oder `'absolute'` |
| `approval_mode` | Optional[str] | `'auto'` / `'session'` / `'workflow'` / `'none'` |
| `approval_outcome` | Optional[str] | `'approved'` / `'denied'` / `'rejected'` / `'pending'` |

**Regel:** AccessDecision ist Single Source of Truth für `mode` und `outcome`. Adapter interpretieren keine `reason`-Strings.

`'rejected'` ist ConfirmationHub-spezifisch (Operator hat aktiv eine Schreib-Confirmation rejected). `'pending'` ist gesetzt, wenn `session_required` oder `pending_confirmation` zurückkommt.

---

## 4. UI-Stable Wire Contracts

### 4.1 S1 Access Service DTOs

**Modul:** `Gepetto.EC.file_service.dtos.ui` (Pydantic v2)

| DTO | Verwendet in | Inhalt |
|---|---|---|
| `GovernanceClientDTO` | `GET /ops/clients` | Slot-Liste mit allen 4 Authz-Achsen, auto-approve-Flags, `workspace_root`, `is_bound`, `visible_in_ui`, `display_name`, `client_type` |
| `WorkspaceRootChangePreviewDTO` | `POST /ops/clients/{slot_id}/workspace_root/preview` | Pre-Commit-Impact: betroffene Sessions, zu invalidierende Pending-Reads, zu rejectende Pending-Writes, No-Op-Flag |
| `ActiveSessionDTO` | `GET /ops/sessions/list` | Session-Detail für UI |
| `PendingRequestDTO` | `GET /ops/pending` | Pending-Detail für UI |

### 4.2 S2 Router DTOs

**Modul:** `Gepetto.EC.router.dtos.ui` (Pydantic v2)

| DTO | Verwendet in | Inhalt |
|---|---|---|
| `RuntimeProfileDTO` | `GET /api/profiles`, `PUT /api/profiles/{profile_id}` | Pro-Profil-UI-Projektion: identity, capacity (UI-bound mit `_value`/`_min`/`_max`/`_step`), `worker_capable`, `runtime_status`, `runtime_status_since` |
| `ClientRuntimeStatusDTO` | `GET /api/clients/{slot_id}/status` | `client_id`, `display_name`, `active_profiles: List[ActiveProfileDTO]` |
| `ActiveProfileDTO` | Sub-DTO in `ClientRuntimeStatusDTO` | `profile_id`, `runtime_status`, `runtime_status_since` |
| `RuntimeStatusUiDTO` | `GET /api/heavy/status` | Mediator zu Legacy `HeavyStatusResponse`. **Keine Map auf neuen Status-Wertebereich** — Lower-case-Legacy-State-Machine bleibt. |

### 4.3 M² Service Wire Contract

**Modul:** keiner — M² hat **keinen** UI-stable DTO-Layer.

| Endpoint | Wire-Format | Inhalt |
|---|---|---|
| `GET /api/profiles` | hand-built `list[dict]` | 12 Felder pro Eintrag: `model_id`, `display_name`, `runtime`, `device`, `runtime_profile_id`, `runtime_status`, `max_seq_len`, `capabilities` (semantic: `["chat"]` oder `["chat","worker"]`), `governance_status`, `context_limit`, `max_tokens`, `worker_ready` |
| `POST /execute` | dict | Routing-Response (chat oder worker) |
| `GET /api/worker/models` | dict | Worker-Discovery |

Code-Kommentar: *"DTO fields kept stable for UI compatibility"*. Stabilität durch Disziplin, nicht durch Typsystem. Siehe §10 Befund S-1.

---

## 5. Endpoint-Inventar

### 5.1 S1 Access Service (Port 8100)

**File-Operations (Router ohne Prefix, in `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py`):**

`POST /access_list`, `/access_read_preview`, `/access_read_tail`, `/access_read_range`, `/access_read_multi`, `/access_tree`, `/access_search_content`, `/access_write`, `/access_append`, `/access_edit`, `/access_delete`, `GET /health`.

**Ops Clients (Prefix `/ops/clients`, in `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py`):**

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `` | Liste `GovernanceClientDTO` |
| PUT | `/{slot_id}` | Update auto-approve und andere Settings |
| PUT | `/{slot_id}/workspace_root` | Per-Client-Root setzen |
| POST | `/{slot_id}/workspace_root/preview` | Preview vor Apply |

**Ops Pending (Prefix `/ops/pending`, in `Gepetto/M2/flow/http_endpoints_ops_pending.py` — Code in M², gemounted in S1):**

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `` | Liste pending Write-Requests |
| GET | `/{request_id}` | Detail |
| POST | `/{request_id}/approve` | Operator approve |
| POST | `/{request_id}/reject` | Operator reject |

**Ops Sessions (Prefix `/ops/sessions`, in `Gepetto/M2/identity/http_endpoints_ops_sessions.py` — Code in M², gemounted in S1):**

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/list` | Aktive Sessions |
| POST | `/revoke` | Session revoken |
| GET | `/requests` | Pending Read-Approval-Anfragen |
| POST | `/requests/approve` | Approve Read-Pending |
| POST | `/requests/deny` | Deny Read-Pending |

### 5.2 S2 Router (Port 8000)

| Prefix | Endpoints |
|---|---|
| `/api/heavy` | GET `/profiles` (legacy `HeavyProfilesResponse`), GET `/status` (`RuntimeStatusUiDTO`), POST `/load`, POST `/stop`, POST `/resolve-preview`, POST `/chat` |
| `/api/ollama` | GET `/models`, POST `/chat`, POST `/start`, POST `/stop`, GET `/status` |
| `/api` | GET `/profiles` (`List[RuntimeProfileDTO]`), PUT `/profiles/{profile_id}`, GET `/clients/{slot_id}/status`, GET `/models`, GET `/health`, POST `/chat` |

### 5.3 M² Service (Port 8200)

| Methode | Pfad | Zweck |
|---|---|---|
| GET | `/health` | Health |
| POST | `/execute` | Routing zu S5 (worker) oder S2 (chat) |
| GET | `/api/worker/models` | Worker-Discovery |
| GET | `/api/profiles` | Unified-Profile-Liste (DB + Live-Ollama) |

---

## 6. Workflows

### 6.1 Internal Client — Runtime Start

```mermaid
sequenceDiagram
    participant Op as Operator
    participant UI as Runtime-Launch UI
    participant S2 as S2 Router
    participant Agent as Spark Agent
    participant ECDB as registry.db

    Op->>UI: select profile, adjust sliders
    UI->>S2: PUT /api/profiles/{id} (debounced)
    S2->>ECDB: write *_ui_value spalten
    Op->>UI: click Start
    UI->>S2: POST /api/heavy/load {profile_id}
    S2->>ECDB: runtime_status=LOADING, runtime_status_since=now
    S2->>Agent: start container
    Agent-->>S2: health check OK
    S2->>ECDB: runtime_status=RUNNING, runtime_status_since=now
    UI->>S2: GET /api/clients/{slot_id}/status (polling)
    S2-->>UI: ClientRuntimeStatusDTO {active_profiles: [...]}
    UI-->>Op: chat input enabled
```

### 6.2 Internal Client — Chat

```mermaid
sequenceDiagram
    participant Op as Operator
    participant UI as Chat UI
    participant M2 as M² Service
    participant S5 as S5 Worker Bee
    participant S2 as S2 Router

    Op->>UI: type message, send
    UI->>M2: POST /execute {message, model_id, runtime, mode}
    M2->>M2: read clients (MK), runtime_instances (EC), assemble bundle
    alt worker mode
        M2->>S5: dispatch with bundle
        S5-->>M2: result
    else chat mode
        M2->>S2: forward chat
        S2-->>M2: result
    end
    M2-->>UI: response
```

**Pre-condition (UI-Gate):** `ClientRuntimeStatusDTO.active_profiles` enthält mindestens ein Profil im `RUNNING`-Status. Polling-basiert.

### 6.3 External Client — Read Session

```mermaid
sequenceDiagram
    participant Ext as External Client
    participant MCP as MCP Adapter
    participant S1 as S1 Access
    participant Op as Operator (via UI)

    Ext->>MCP: read request (e.g. access_read_preview)
    MCP->>S1: forward + X-Client-Id
    S1->>S1: check_access → AccessDecision
    alt read_auto_approve == 1
        S1->>S1: create session in access.db
        S1-->>MCP: AccessDecision {status=allow, mode=auto, outcome=approved}
        MCP-->>Ext: result
    else session aktiv (in access.db)
        S1-->>MCP: AccessDecision {status=allow, mode=session, outcome=approved}
        MCP-->>Ext: result
    else workflow erforderlich
        S1->>S1: SQLiteSessionRequestStore.create pending
        S1-->>MCP: AccessDecision {status=deny, mode=workflow, outcome=pending}
        MCP-->>Ext: 202 Pending
        Op->>S1: POST /ops/sessions/requests/approve
        S1->>S1: create session, execute
        Ext->>MCP: retry / poll
        MCP-->>Ext: result
    end
```

### 6.4 External Client — Write Operation

```mermaid
sequenceDiagram
    participant Ext as External Client
    participant MCP as MCP Adapter
    participant S1 as S1 Access
    participant Hub as ConfirmationHub
    participant Op as Operator

    Ext->>MCP: write request
    MCP->>S1: forward
    alt write_auto_approve == 1
        S1->>S1: execute immediately
        S1-->>MCP: AccessDecision {status=allow, mode=auto, outcome=approved}
    else workflow erforderlich
        S1->>Hub: queue pending write (jsonl + payload file)
        S1-->>MCP: 202 Pending
        Op->>S1: POST /ops/pending/{id}/approve
        S1->>Hub: dequeue, write_executor runs
        Op->>S1: POST /ops/pending/{id}/reject
        S1->>Hub: mark rejected, no execution
        Ext->>MCP: poll
        MCP-->>Ext: result or rejection
    end
```

### 6.5 Workspace-Root-Wechsel

```mermaid
sequenceDiagram
    participant Op as Operator
    participant UI as Governance Panel
    participant S1 as S1 Access
    participant MK as governance.db
    participant Sess as access.db
    participant Hub as ConfirmationHub

    Op->>UI: open Change-Workspace-Root modal
    Op->>UI: type new path
    UI->>S1: POST /ops/clients/{slot_id}/workspace_root/preview
    S1->>S1: validate path; enumerate impact
    S1-->>UI: WorkspaceRootChangePreviewDTO
    UI-->>Op: render preview banner
    Op->>UI: click Apply
    UI->>S1: PUT /ops/clients/{slot_id}/workspace_root
    S1->>MK: UPDATE clients.workspace_root
    S1->>Sess: revoke active sessions for slot
    S1->>Sess: invalidate pending session_requests
    S1->>Hub: reject pending writes outside new root
    S1-->>UI: 200 OK
    UI->>UI: refresh sessions + pending
```

**Validation-Failures** (path nicht da, kein directory, invalid) returnen 400 mit strukturiertem `reason` (`workspace_root_not_found`, `_not_directory`, `_invalid`). UI zeigt Inline am Pfad-Feld; Modal bleibt offen.

---

## 7. Single Source of Truth — Inventar

Pro Attribut: kanonische Heimat, Schreiber, Leser zur Laufzeit.

| Attribut | Heimat | Schreiber | Laufzeit-Leser |
|---|---|---|---|
| Slot-Identität, Trust-Achsen, Auto-Approve | `governance.db.clients` | Operator via S1 (Governance Panel), Bootstrap (CLI) | M² (Bundle-Assembly), S1 (`check_access`), UI (DTOs) |
| Per-Client-Workspace-Boundary | `clients.workspace_root` | Operator via S1 | S1 `check_access` |
| Aktiv-Pointer pro Slot | `clients.active_profile_id` | (Survey unklar — siehe S-9) | UI, M² |
| Profile-Definition + Capacity | `runtime_instances` (alle Spalten außer Lifecycle) | Registry CLI, Migration, Operator (UI bound values via S2) | M², S2, UI |
| Profile-Lifecycle | `runtime_instances.runtime_status`, `runtime_status_since` | S2 Router (für HTTP-bediente Übergänge) | UI, M² |
| Read-Sessions | `access.db` (`SQLiteSessionStore`) | S1 `AccessService` | S1, MCP-Adapter |
| Read-Pendings | `access.db` (`SQLiteSessionRequestStore`) | S1 `AccessService` | S1, M²/identity-Endpoints, UI |
| Write-Pendings | `pending_queue.jsonl` + `payload_dir/` | S1 via `ConfirmationHub` | S1, M²/flow-Endpoints, UI |
| Worker-Capability (heute) | `runtime_instances.worker_capable` | Operator-set per Phase-1.4-Pump aus YAML | M² (Bundle), S5 |
| Worker-Capability (Soll) | `runtime_instances.worker_capable` | Assessment Center (Forward-Looking) | M², S5 |

---

## 8. Encapsulation Boundary Map (IST)

Jeder Boundary mit aktuellem Mediations-Stand.

| Boundary | Hinter der Linie | Über der Linie | UI-stable DTO | IST |
|---|---|---|---|---|
| M² ↔ UI | Inferenz-Logik, Bundle-Assembly, Cross-DB-Queries | `/m2/api/profiles`, `/m2/execute` | erforderlich | **hand-built dict, nicht Pydantic** |
| S1 ↔ UI | Session-Storage-Internals, Pending-Queue, Approval-Policy-Code | `/access/ops/*` | erforderlich | Pydantic-DTOs (4 Stück) |
| S2 ↔ UI | Container-Lifecycle, Spark-Agent-IPC, interne Pydantic-Modelle | `/router/api/*` | erforderlich | Pydantic-DTOs (4 Stück); `RuntimeStatusUiDTO` ist Mediator zu Legacy `HeavyStatusResponse` |
| S2 ↔ M² | Container-Lifecycle, Agent-IPC | interne HTTP-API für Runtime-Facts | nicht erforderlich (server-internal) | nicht systematisch dokumentiert |
| EC DB ↔ M²/S2 | Schemas, Migrationen | Result-Rows zu internen Modellen | nicht erforderlich | direkt mapped |
| MK DB ↔ S1/M² | Schemas, Approval-Storage | Result-Rows | nicht erforderlich | direkt mapped |
| Spark Agent ↔ S2 | Container-Runtime-Details, GPU-State | Lifecycle-Events | nicht erforderlich | nicht abschließend kartiert (S-9) |
| MCP-Adapter ↔ S1 | External-Client-Transport | leitet `X-Client-Id` weiter; AccessDecision symmetrisch propagiert | erforderlich | AccessDecision direkt; `X-Client-Id`-Trust ungeprüft (S-11) |

**Cross-Domain-Mounting:** S1 mountet M²-Code-Endpoints (`/ops/pending/*`, `/ops/sessions/*`). Boundary verschwimmt, siehe §10 Befund S-3.

---

## 9. Five Prohibitions Compliance (Audit)

`Target_Architecture.md` §8 Audit gegen IST-Code:

| Prohibition | IST | Status |
|---|---|---|
| 1. M² definiert keine Policy | M² liest `clients` für Auto-Approve und Bundle-Assembly; schreibt `clients` nicht | ✅ |
| 2. MK routet keinen Verkehr | Keine MK-RPC-Endpoints | ✅ |
| 3. Epoptis observiert nur | Epoptis-Hooks nicht im BL-051-Scope | n/a (nicht aktiviert) |
| 4. CORDIS regiert nicht | Keine CORDIS-Interaktion in Governance-Pfaden | ✅ |
| 5. EC selbstgoverniert nicht | UI ist Status-Reader (Polling, kein Owner); S1/S2 Schreib-Pfade gehen über Service-Layer | ✅ mit Einschränkung — die Cross-Domain-Mounting-Konstruktion (S-3) verschiebt M²-Endpoints physisch in S1, was die Trennung verwischt |

---

## 10. Schwachstellen-Inventar (bei BL-051-Closure erkannt)

Befunde aus dem Code-Survey 2026-05-08, gruppiert nach Risiko-Achse. Zuordnung zu Folge-BLs in §11.

**Risiko-Achsen:** **C** = wechselnde Clients · **M** = wechselnde LLM-Modelle · **K** = Konsistenz/Encapsulation · **R** = Resilience/Reconstructability.

| ID | Befund | Achse |
|---|---|---|
| **S-1** | M² `/api/profiles` liefert hand-built `list[dict]` mit 12 Feldern, kein Pydantic-DTO. Stabilität durch Disziplin, kein Typsystem-Schutz. Bei weiteren `_ui_value`-Spalten in `runtime_instances` oder Spalten-Renames droht stille Drift, die Pytest nicht fängt. | K, M |
| **S-2** | Drei separate Pending-Storages mit unterschiedlichen Mechanismen: `SQLiteSessionStore` (Read-Sessions), `SQLiteSessionRequestStore` (Read-Pendings), `ConfirmationHub` (Write-Pendings als JSONL+Files). v1.0 OD-2 hatte Vereinheitlichung gefordert; in BL-051 nicht angegangen. Drei Code-Pfade für was logisch ein Konzept ist (Operator-Approval-Queue). | K, R |
| **S-3** | Cross-Domain Endpoint-Mounting: `/ops/pending/*` und `/ops/sessions/*` werden im S1-FastAPI-App auf Port 8100 gemountet, der Code lebt in `Gepetto/M2/flow/` bzw. `Gepetto/M2/identity/`. M²-Module importieren in S1-Adapter. Encapsulation-Boundary M²↔S1 ist physisch verwischt. | K |
| **S-4** | `runtime_instances.runtime_status` Default ist im Schema weiterhin `'idle'` (lower-case). Migration 007 hat nur Bestandsdaten migriert (`OFF/LOADING/RUNNING/ERROR`), nicht den Spalten-Default. Neue Inserts ohne expliziten Status-Wert würden den Legacy-Wert `'idle'` bekommen. | M, R |
| **S-5** | UI-bound-Values in `runtime_instances` (10 Spalten: `*_ui_value`, `*_ui_min`, `*_ui_max`, `kv_cache_dtype_allowed`) wurden in AP-10.5c per σ-Pivot pauschal-seeded aus `runtime_specs.v0.json`-Defaults. Profilspezifische Werte und echte `kv_cache_dtype_allowed`-Listen pro Modell fehlen. Bei jedem neuen LLM-Modell muss heute manuell pauschal nachgepflegt werden. BL-050 Profile Generator ist als Folge benannt, der Zustand ist heute akut. | M |
| **S-6** | Worker-Capability (`worker_capable`, `worker_status`, `worker_context_limit`, `fc_parser`, `default_max_tokens`, `default_temperature`) wird heute Operator-set per Phase-1.4-Pump aus `worker_governance.yaml`. Assessment-Center-Automation ist Forward-Looking (BL-XXX). Bei jedem neuen LLM-Modell entscheidet heute der Operator manuell über Worker-Eignung und Parameter — kein automatischer Test. | M |
| **S-7** | Diskrepanz Schema vs. DTO: `clients.active_profile_id` ist 1:1-Pointer (single), `ClientRuntimeStatusDTO.active_profiles` ist Liste (multi). Code-Kommentar sagt explizit, dass mehrere aktive Profile pro Slot erlaubt sind. Welcher Aspekt ist authoritative? Welcher Aspekt hat Vorrang in Ableitungen wie Chat-Gate? | C, K |
| **S-8** | Neue Clients (External oder Internal) onboarden heißt: DB-Insert via CLI plus YAML-Files (Spark-Agent), plus ggf. `claude_desktop_config.json` (für MCP-External). Es gibt keinen einheitlichen Onboarding-Flow als atomare Operation. Die vier `external_*`-Slots sind als reservierte Plätze in der DB belegt; bei einem fünften External (z.B. weitere MCP-Variante) ist Schema-Migration nötig. | C |
| **S-9** | Spark-Agent-Lifecycle-Schreiber-Pfad: `runtime_status` wird von S2 für HTTP-bediente Übergänge geschrieben. Wer schreibt bei Container-Exit-Events vom Agent her? Cross-DB-Schreiben aus dem Spark-Host? S2-Polling? Im Survey nicht final geklärt. v1.0 OD-6 ist offen. | C, M |
| **S-10** | `internal_0` (Gepetto_UI) trägt alle vier Authz-Flags. Wer `X-Client-Id: internal_0` an Ops-Endpoints sendet, hat Vollzugriff. Trust-Modell: Header-basiert, ohne Signatur. Bei Multi-Device (BL-036): ProArt schickt `X-Client-Id: internal_0`, ist aber nicht der Original-Bootstrap. Zwei Maschinen, eine Identität. | C |
| **S-11** | MCP-Adapter-Trust-Modell: External-Client-Identität kommt als `X-Client-Id` aus dem MCP-Adapter, ohne Signatur, ohne Replay-Schutz. Implizites Trust auf den Adapter selbst. Bei Hinzunahme weiterer External-Adapter (ChatGPT, Cursor, etc.) skaliert das Modell schlecht. v1.0 §7 Q8 Carry-Over, AP-10.5b Befund F3. | C |
| **S-12** | Doku-Freeze: alle Fact-Sheets (`workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md`) seit BL-046 outdated, Freeze gilt bis BL-051-Closure. Bei jedem Endpoint-Change keine Doku-Pflege-Stelle. BL-053 ist eingeplant; Lücke ist heute akut für jeden Change außerhalb von BL-051. | R |
| **S-13** | UI-Code teilt zwei `toSlotPrefix()`-Helper-Duplikate (ChatPanel, RuntimeLaunchPanel). Symptom für fehlende UI-Domain-Helper-Schicht. Bei drittem Slot-Prefix-Konsumenten droht dritte Kopie. | K |
| **S-14** | UI `unifiedProfiles`-Cache: Polling-Cache, advisory-Charakter. Heute funktioniert mit n=1 (`active_profiles` einelementig in der Praxis). Bei multi-active (Backend erlaubt es explizit) braucht der Cache eine Strategie für gleichzeitige Profile pro Slot. Weder Cache noch UI-State-Maschine sind dafür heute ausgelegt. | C, M, K |
| **S-15** | Correlation-ID-Disziplin: nur S1 setzt durchgängig Correlation-IDs. M² und S2 haben keine durchgängige Propagation. Bei verteilten Workflows (`/execute` → S2 → Spark-Agent → Container) ist Tracing nicht durchgehend. `Target_Architecture.md` §14 fordert es; v1.0 §8.1 hatte es als deferred markiert. | R, K |
| **S-16** | Doku-Drift Pluralismus: zwei Status-State-Machines koexistieren — Per-Profile (`OFF/LOADING/RUNNING/ERROR`, in `runtime_instances.runtime_status`) und Legacy-Heavy-State (`idle/loading/running/...`, in `RuntimeStatusUiDTO`). `RuntimeStatusUiDTO` ist explizit als Mediator zu Legacy belassen, ohne Mapping. UI muss beide State-Maschinen kennen. | K |
| **S-17** | Bootstrap-Anker für Workspace ist doppelt belegt: `clients.workspace_root` (operativ, per-Client) und `service.yaml workspace.root` plus `GEPETTO_WORKSPACE_ROOT` (Bootstrap, I/O-Komponenten). BL-060 (PathResolver) ist als Auflösung benannt und nicht angegangen. Solange beide existieren, ist die Doku in `service.yaml.template` und Code-Kommentaren widersprüchlich; Operator muss zwei Konzepte unterscheiden. | K, R |

---

## 11. Folge-Arbeiten

### 11.1 Bereits geplante BLs (Strategic Sequence aus BacklogMaster)

| BL | Trigger | Scope | Adressiert Schwachstellen |
|---|---|---|---|
| **BL-053** Documentation Refresh Sweep | Nach BL-051-Closure | Fact-Sheets refreshen, Doku-Reste aus Catch-Up-Listen abarbeiten; integriert die Catch-Up-Befunde S-4, S-13 | S-4, S-12, S-13 |
| **BL-057** S1 Ops Endpoint Ownership Realignment | Nach BL-051-Closure | Endpoint-Module `/ops/pending/*` und `/ops/sessions/*` von M²-Code-Lokation nach `Gepetto/EC/file_service/adapters/` verschieben; Backing-Services bleiben in M² | S-3 |
| **BL-058** MCP/HTTP Adapter S1-Routing-Erzwingung | Nach BL-051-Closure | S1 als Single-Point-of-Audit erzwingen; MCP-Adapter über HTTP zu S1, kein in-process-Coupling mehr | (Teil von) S-11 |
| **BL-05X** Storage Consolidation (Pending JSONL → SQLite) | Nach BL-051-Closure | JSONL+filesystem Pending-Storage zu SQLite migrieren, Single Backend | S-2 |
| **BL-05Y** DTO Discipline Hook | Nach BL-051-Closure | Pre-commit static check, dass UI-Endpoints DTOs aus `dtos/ui/`-Paketen verwenden | (Ergänzt S-1, prüft aber nur was als DTO existiert) |
| **BL-060** PathResolver | Nach BL-051-Closure | Bootstrap-Anker für Workspace auflösen — I/O-Komponenten workspace-stateless machen | S-17 |
| **BL-036** Multi-device setup | Nach BL-051-Closure | Backend per-Client-Architektur: RuntimeManager-Singleton → per-Client-Map; `/api/heavy/*` slot-aware; Agent-URL aus DB; Health-Check + last_error in DTO. Absorbiert S-7 (Active-Profile-Reconciliation) und S-8 (Client-Onboarding) als AP-Cluster. Catch-Up: S-14 | S-7, S-8, S-9, S-14 |
| **BL-050** Profile Generator | Gekoppelt mit BL-052 | Profilspezifische UI-bound values aus Assessment Center, statt pauschal-Defaults | S-5 |
| **BL-052** Phase 4.1.1 Reactivation | Mit BL-050 | Assessment Center als produktiver Erst-Use-Case; setzt `worker_capable`, `fc_parser` etc. automatisch | S-6 |
| **BL-054, BL-055, BL-056** Database Resilience Sequence | Nach Catch-Up | Reconstructability → Resilience → Schema Generator | – |

### 11.2 Neue BLs aus BL-051-Closure-Befunden

Bei BL-051 AP-12 Code-Survey als nicht-trivial erkannt und in BacklogMaster eingetragen:

| BL | Größe | Adressiert | Triangle-Review |
|---|---|---|---|
| **BL-061** M² UI-DTO Layer | S | S-1 | optional |
| **BL-062** Identity & Trust Model | M | S-10, S-11 (über BL-058 hinaus) | erforderlich |
| **BL-063** Correlation ID Discipline | M | S-15 | optional |

### 11.3 Akzeptierte Schulden mit Auflösungs-Bedingung

| Schwachstelle | Bedingung | Erwartete Auflösung |
|---|---|---|
| S-16 (zwei Status-State-Maschinen) | wenn Legacy `HeavyStatusResponse` retired wird | wahrscheinlich mit BL-036 oder einem späteren UI-Cleanup-BL |

---

## 12. Repository-Surface

| Dokument | Lokation aktiv | Lokation nach Ablösung |
|---|---|---|
| Aktive Prozess-Dokumente (dieses Dokument, `Target_Architecture.md`, `Coding_Invariants.md`) | `workspace/` Wurzel | `Finished/` nur bei Ablösung durch Nachfolger an der Wurzel |
| BL-Concepts | `workspace/BL-XXX_*.md` | `workspace/Finished/` nach BL-Closure |
| Backlog-Tracking (`master.md`, `BacklogMaster.md`) | `workspace/` Wurzel | bleibt |
| Fact-Sheets | `workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md` | bleibt — Refresh per dedizierten BLs |
| Charters | `workspace/BL-XXX_Charter.md` aktiv | `Finished/` nach Closure |

**Regel:** Ein Dokument unter `Finished/` ist Archiv. Aktive Prozess-Dokumente leben an der Wurzel.

---

## 13. Document History

| Version | Datum | Zusammenfassung |
|---|---|---|
| v1.0 | 2026-04-28 | Initiale Process-Spec unter BL-046; identifizierte UI-Consumer-Boundary-Lücke; sieben von acht Open Decisions resolved; UI-Consumer-Rebuild zu BL-051 verschoben. Persistiert als `BL-046_Governance_Process_v1.0.md`. |
| v2.0 | 2026-05-08 | Promoted unter BL-051 AP-12. IST-Snapshot nach BL-051 Phase 2 (AP-1 bis AP-11d). Reflektiert: per-Client-Workspace-Root als operative Boundary, vier-Achsen-Authorization (`policy_role` retired AP-11c), AccessDecision Diagnostic-Felder, Pydantic-DTO-Layer in S1+S2 (M² weiterhin hand-built dict), per-Profile-Runtime-Lifecycle mit per-Slot-Pointer, drei separate Pending-Storage-Mechanismen, `governance_authorized` als Ops-Authz-Single-Source mit YAML-Mirror retired (AP-5). PolicyEngine + zones.yaml retired (AP-11a/b). Globaler `workspace.root` operativ retired (AP-11d), bleibt als Bootstrap-Anker bis BL-060. Schwachstellen-Inventar (§10) als BacklogMaster-Eingabe; kein Triangle-Review im Rahmen von BL-051 — v3.0-Analyse mit Triangle vorgesehen, wenn BL-036 / BL-050 / BL-052 / BL-060 substantiellen Fortschritt gemacht haben. |

---

**End of v2.0.**
