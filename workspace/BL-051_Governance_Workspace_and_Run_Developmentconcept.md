# BL-051 — Governance, Workspace and Runtime UI Rebuild

**Concept Version:** v0.1.1 (DRAFT — Erster Vorschlag, Operator-Phasen-Schnitt 2026-04-30, nicht Triangle-Reviewed)
**Date:** 2026-04-30
**Author:** Claude (gestützt auf Operator-Process-Review 2026-04-30 und Code-Verifikation gegen `master` HEAD post-`v1.53.0`)
**Maintainer:** Mirko Kubin
**Branch (geplant):** `feature/bl-051-governance-workspace-runtime`
**Status:** Pre-Triangle-Review-Draft. Nicht persistieren bis nach Concept-Phase-Iteration im Folge-Chat.

---

## 0. Document Status

Dieses Dokument ist ein **erster Concept-Vorschlag**, der die Erkenntnisse der Operator-Process-Review-Session vom 2026-04-30 strukturiert festhält. Es ist **kein** approved concept. Die Concept-Phase im Folge-Chat führt durch:

1. Bootstrap (master.md + dieses Dokument als Pre-Concept)
2. Scope-Bestätigung (Step 2)
3. Justification Gate (Step 2b)
4. IST + Concept-Verfeinerung (Step 3)
5. Triangle Review (ChatGPT + Gemini, Step 4)
6. Coding Invariants Check (Step 4b — post-Triangle, Quality-Gate)
7. Persist in `workspace/BL-051_Concept.md` (Step 5)
8. Branch + Implementation (Step 6)

Open Decisions in §10 bleiben **bewusst offen** — sie sind das Pflichtprogramm der Triangle-Review.

**Versions-Notiz v0.1.1:** Phasen-Schnitt von 8 auf 4 reduziert auf Operator-Wunsch (2026-04-30). Risiko-Achse: Produktivsystem-Auswirkung. Phase 1 + 2 + 4 ohne Auswirkung, Phase 3 explizit als Downtime-Phase mit interner Sub-Struktur.

---

## 1. Context

### 1.1 Genesis

BL-051 entstand ursprünglich als „Governance UI Consumer Boundary Rebuild" aus BL-046 Slice 4. Triangle Review 2026-04-28 (ChatGPT + Gemini) auf Phase-4.3-Live-Smoke-FAIL identifizierte den UI-Consumer-Boundary-Layer als eigenes BL-Material.

Die Operator-Process-Review-Session am 2026-04-30 erweiterte den Scope auf zwei Weisen:

- **Pre-Scope-Ergänzung:** G3 (KV-Cache DType), G4 (Worker Context), G5 (Session-Invalidierung bei Workspace-Root-Wechsel), G6 (MCP-Config-vs-UI-Workspace-Root Authority) wurden als variable Parameter und Workflow-Regeln ergänzt.

- **Architektur-Vereinfachung (2026-04-30, fundamental):** Operator-Entscheidung, die Pfad-Sensitivitäts-Achse (`zones.yaml` + `PolicyEngine` + `clients.policy_role`) vollständig zu retiren. Keine Use Cases im aktuellen oder absehbaren System rechtfertigen ihre Komplexität. Drei Achsen reichen: **Client-Trust (Read), Client-Trust (Write), Workspace-Boundary**, alles UI-änderbar pro Client.

- **Workflow-Konsolidierung (2026-04-30):** BL-048 (Confirmation-Flow Normalisierung) löst sich auf — die Diskrepanzen D1/D2/D3 entstanden aus Zone-vs-Client-Konflikten, die mit dem Retire der Pfad-Sensitivitäts-Achse verschwinden. BL-049 (ops authz cleanup) wird in BL-051 als Sub-Schritt absorbiert, weil Logik und Affected Files überlappen.

- **Phasen-Schnitt-Vereinfachung (2026-04-30):** Operator-Entscheidung, keinen Doppelcode-Übergang zu fahren. Stattdessen vier Phasen mit klarer Risiko-Achse Produktivsystem-Auswirkung: zwei Vorarbeitsphasen ohne Wirkung, eine Downtime-Phase mit dem Umbau, eine Closing-Phase.

### 1.2 Geistige Klammer

Der **eine Workflow** dieses BLs lautet: **Governance-Steuerung von der UI bis ins Filesystem, end-to-end.**

Das umfasst:
- Wer darf was → Client-Trust-Flags
- Wo darf er es → Workspace-Boundary pro Client
- Wie wird das administriert → ops authz, Single-Source-of-Truth
- Wie kommen Runtime-Parameter dazu → KV-Cache, DType, Max-Context, Worker-Context als UI-stable Felder
- Wie wird das alles UI-stabil ausgeliefert → DTO-Layer an jedem Service-Boundary

Operationale Trennungen, die diesen Workflow zerschneiden, sind hier nicht hilfreich. Daher: ein BL, in vier saubere Phasen geschnitten.

### 1.3 Genesis-Tabelle

| Quelle | Beitrag zu BL-051 |
|---|---|
| BL-046 Slice 4 (deferred) | DTO-Layer, Read-Directness, Consumer Migration |
| BL-046 Phase 4.3 (deferred) | D = Health-endpoint cleanup, E = `runtime_status` state-path, F = M² bundle observability |
| BL-046 Closing Smoke 2026-04-28 | G1 (Display Name Drift), G2 (Active-vs-Inactive Filter) |
| Operator-Process-Review 2026-04-30 | G3 (DType), G4 (Worker Context), G5 (Session Invalidation), G6 (MCP Authority) |
| Operator-Architecture-Decision 2026-04-30 | Retire Pfad-Sensitivitäts-Achse (PolicyEngine, zones.yaml, policy_role) |
| BL-049 (carry-out aus BL-046 Slice 1 D-2) | Phase 3 Sub-Schritt 3.2 (ops authz cleanup) |
| Operator-Phasen-Schnitt 2026-04-30 | 4-Phasen-Struktur ohne Doppelcode |

---

## 2. IST-Stand (Code-verifiziert, post-`v1.53.0`)

### 2.1 Drei-plus-eine Achsen heute, drei sauber morgen

**Heute (vier Achsen):**

| Achse | Quelle | Wer ändert | Status |
|---|---|---|---|
| Client-Trust (Read) | `governance.db.clients.read_auto_approve` | UI-User | sauber |
| Client-Trust (Write) | `governance.db.clients.write_auto_approve` | UI-User | sauber |
| Workspace-Boundary | `service.yaml workspace.root` (global) | UI-User über `/ops/workspace/set` | unsauber: in YAML, global |
| **Pfad-Sensitivität** | `zones.yaml` + `clients.policy_role` | Code-Pflege | **retired in Phase 3** |

**Morgen (drei Achsen):**

| Achse | Quelle | Wer ändert |
|---|---|---|
| Client-Trust (Read) | `governance.db.clients.read_auto_approve` | UI-User |
| Client-Trust (Write) | `governance.db.clients.write_auto_approve` | UI-User |
| Workspace-Boundary | `governance.db.clients.workspace_root` (per Client) | UI-User |

### 2.2 Variable Parameter — vorläufige Map (UI-Audit verifiziert in Phase 1)

| Parameter | Heute UI-stable in DB? | Wo heute? | Phase, die fixt |
|---|---|---|---|
| read_auto_approve | ✅ | `clients.read_auto_approve` | — |
| write_auto_approve | ✅ | `clients.write_auto_approve` | — |
| Workspace-Root pro Client | ❌ | global in `service.yaml` | Phase 2 + 3 |
| KV-Cache Budget | ❌ | `runtime_instances.cli_flags` JSON | Phase 2 + 3 |
| KV-Cache DType | ❌ | `runtime_instances.cli_flags` JSON | Phase 2 + 3 |
| Max Context | ❌ | `runtime_instances.cli_flags` JSON | Phase 2 + 3 |
| Worker Context | ❌ | nirgendwo UI-stable | Phase 2 + 3 |
| Active Runtime Profile | ⚠️ teils | `clients.active_profile_id` (ohne Status) | Phase 2 + 3 |
| Active Runtime Status | ❌ | nicht persistiert | Phase 2 + 3 |
| (weitere?) | TBD | TBD | Phase 1 entscheidet |

**Hinweis:** Diese Liste stammt aus der Operator-Process-Review. Phase 1 verifiziert sie systematisch gegen die UI-Implementation.

### 2.3 Workflow heute — Read- und Write-Pfad

**Read-Pfad:**
```
Claude Desktop
  └→ MCP-Call: read_text_file("workspace/Status.md")
mcp_adapter.py (process per ACCESS_CLIENT_ID env)
  └→ http_adapter.py (S1, Port 8100)
       └→ http_endpoints_fileops.py: read_preview()
            └→ AccessService.check_access(...)
                 ├ Schritt 0:   Workspace-Boundary  [globaler service.yaml workspace.root]
                 ├ Schritt 0.5: File-Existence
                 ├ Schritt 1:   Client-Lookup       [MKStore]
                 ├ Schritt 2:   Read-Gate
                 │     └ client.read_auto_approve
                 │           True   → durchfallen
                 │           False + external → SessionStore + SessionManager
                 │           False + internal → denied
                 ├ Schritt 3:   PolicyEngine.evaluate  ← RETIRED (Sub 3.5)
                 └ Schritt 5:   Read allowed → AccessDecision(allow)
```

**Write-Pfad:**
```
... gleicher Anfang ...
  ├ Schritt 3: PolicyEngine.evaluate                ← RETIRED (Sub 3.5)
  └ Schritt 4: Write-Gate
        └ client.write_auto_approve
               True   → AccessDecision(allow)
               False  → AccessDecision(pending_confirmation)
                         └→ ConfirmationHub
                              └→ UI Pending-Panel
                                   └→ /ops/pending/approve
                                        └→ WriteExecutor
                                             └→ Filesystem
```

### 2.4 Authentication-Layer heute (3-Schicht)

| Layer | Was prüft er | Wo |
|---|---|---|
| **Layer 1: Header-Identität** | `X-Access-Client-Id` Header valid | `http_common.py` |
| **Layer 2: IP-Binding** | `service.yaml http.ip_client_binding[client_ip]` enthält `client_id` | `http_common.py` |
| **Layer 3: Governance-Auth** | `MKStore.governance_authorized` (nur `/ops/*`) | `http_common.py` |

**Bewertung:** Für Single-User-Local ausreichend. Layer 2 lebt in YAML — Drift-anfällig, sollte langfristig in DB. **Nicht** Scope von BL-051.

### 2.5 Beteiligte Module (Workflow-Map)

| Modul | Datei(en) | Rolle |
|---|---|---|
| MCP-Layer | `EC/file_service/adapters/mcp_adapter.py` | Claude/ChatGPT-Eingang |
| HTTP-Adapter | `adapters/http_adapter.py`, `http_endpoints_fileops.py`, `http_common.py`, `http_endpoints_ops_clients.py` | Request-Dispatch, Status-Mapping, ops-Endpoints |
| Core | `EC/file_service/access_service.py` | `check_access` Orchestrator |
| MK Identity | `MK/governance/store.py`, `models.py`, `migrations/`, `seeds/001_all_slots.sql` | clients-Tabelle |
| **MK Policy** | `M2/policy/policy_engine.py` + Tests | **RETIRED Sub 3.5** |
| **MK Config** | `MK/policies/zones.yaml` | **RETIRED Sub 3.5** |
| Sessions | `M2/identity/session_manager.py`, Stores | Read-Session-Workflow |
| Confirmation | `M2/flow/confirmation_hub.py` | Write-Pending-Workflow |
| Execution | `EC/file_service/write_executor.py` | Echte Filesystem-Aktion |
| Audit | `M2/audit_logger.py` | Logging |
| UI Governance | `EC/ui/js/panels/governance-panel.js` | Client-Flags + neu: Workspace-Root pro Client |
| UI Pending | `EC/ui/js/panels/pending-panel.js` | Approve-Workflow für Writes |
| UI Sessions | `EC/ui/js/panels/sessions-panel.js` | Active-Sessions für Reads |
| UI Runtime-Launch | `EC/ui/js/panels/runtime-launch-panel.js` | KV-Cache, DType, Max-Context, Worker-Context |
| UI Workspace | (Workspace-Editor — Phase 1 lokalisiert exakt) | Root setzen |
| Router (S2) | `EC/router/*` | Runtime-Lifecycle, Status-Writer, Profile-Update-Endpoints |

---

## 3. Design — Drei-Achsen-Modell

### 3.1 Mental Model

| Achse | Bedeutung | Quelle |
|---|---|---|
| **Client-Trust (Read)** | „Diesem Client vertraue ich, dass er ohne Einzelbestätigung lesen darf" | `clients.read_auto_approve` |
| **Client-Trust (Write)** | „Diesem Client vertraue ich, dass er ohne Einzelbestätigung schreiben darf" | `clients.write_auto_approve` |
| **Workspace-Boundary** | „Wo darf dieser Client überhaupt zugreifen" | `clients.workspace_root` |

Pfad-Sensitivität als eigene Achse existiert nicht mehr. Ein Pfad ist entweder im erlaubten Workspace eines Clients (alles erlaubt nach Trust-Flags) oder nicht (alles deny).

### 3.2 Daten-Modell (Ziel)

**MK Governance DB (`governance.db`):**

```sql
-- Phase 2 additive Migrationen (003_add_workspace_root.sql, 004_add_runtime_state_columns.sql)
ALTER TABLE clients ADD COLUMN workspace_root TEXT;
ALTER TABLE clients ADD COLUMN active_runtime_profile_id TEXT;
ALTER TABLE clients ADD COLUMN active_runtime_status TEXT;
ALTER TABLE clients ADD COLUMN active_runtime_since TEXT;

-- Phase 3 Sub 3.5 destruktive Migration (005_drop_policy_role.sql)
ALTER TABLE clients DROP COLUMN policy_role;
```

**EC Registry DB (`registry.db`):**

```sql
-- Phase 2 additive Migration (007_runtime_ui_values.sql)
ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_ui_value INTEGER;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_dtype_ui_value TEXT;
ALTER TABLE runtime_instances ADD COLUMN max_context_ui_value INTEGER;
ALTER TABLE runtime_instances ADD COLUMN worker_context_ui_value INTEGER;  -- NULL für non-Worker
```

**Migration-Reihenfolge bewusst:** Phase 2 nur additiv (NULL-tolerant, keine Wirkung auf existierenden Code). Destruktive Migration `DROP COLUMN policy_role` erst in Sub 3.5, wenn keine Caller mehr existieren.

### 3.3 DTO-Layer (DTO-First-Prinzip — Sub 3.1)

Jeder UI-konsumierende Service hat einen typisierten DTO-Layer in `dtos/ui/`. Pydantic-basiert, versioniert, contract-stable.

**S1 Access — `EC/file_service/dtos/ui/`:**
- `GovernanceClientDTO` — `client_id`, `display_name`, `client_type`, `is_bound`, `read_auto_approve`, `write_auto_approve`, `workspace_root`
- `WorkspaceRootChangePreviewDTO` — `current_root`, `proposed_root`, `would_invalidate_active_session: bool`, `affected_session_ids: List[str]`
- `PendingRequestDTO` — bestehende Felder, jetzt typisiert
- `ActiveSessionDTO` — bestehende Felder, jetzt typisiert

**S2 Router — `EC/router/dtos/ui/`:**
- `RuntimeProfileDTO` — `profile_id`, `runtime_type`, `model_name`, `kv_cache_budget_ui_value`, `kv_cache_dtype_ui_value`, `kv_cache_dtype_allowed: List[str]`, `max_context_ui_value`, `worker_context_ui_value` (Optional), `is_worker_capable: bool`
- `ClientRuntimeStatusDTO` — `client_id`, `active_profile_id`, `active_runtime_status`, `active_runtime_since`

**M² — `M2/dtos/ui/`:**
- `OpsBundleDTO` — falls M² UI-konsumierende Bundles ausliefert (Phase-4.3-F-Befund klärt)

### 3.4 Endpoints (Ziel-Surface)

**S1 Access:**
| Endpoint | Methode | Sub | Zweck |
|---|---|---|---|
| `/ops/clients` | GET | 3.3 | Liste mit `display_name`, `client_type`, `is_bound`, `workspace_root`, Trust-Flags |
| `/ops/clients/{slot_id}/settings` | PUT | (heute) | Trust-Flags setzen — bestehender Endpoint, nur DTO-Anpassung |
| `/ops/clients/{slot_id}/workspace_root` | PUT | 3.3 | Workspace-Root pro Client setzen, mit Session-Invalidation |
| `/ops/clients/{slot_id}/workspace_root/preview` | GET | 3.3 | Change-Preview (welche Sessions betroffen) |
| ~~`/ops/workspace/set`~~ | — | 3.5 | retired (globaler Root entfällt) |
| `/ops/pending/*` | (heute) | 3.2 | Authz-Cleanup, sonst unverändert |
| `/ops/sessions/*` | (heute) | 3.2 | Authz-Cleanup, sonst unverändert |

**S2 Router:**
| Endpoint | Methode | Sub | Zweck |
|---|---|---|---|
| `/router/api/clients/{slot_id}/status` | GET | 3.3 | Per-Client Runtime-Status (OD-1 Resolution) |
| `/router/api/profiles/{profile_id}` | PUT | 3.3 | KV-Cache, DType, Max-Context, Worker-Context Update |
| `/router/api/profiles` | GET | 3.3 | Liste typisiert via `RuntimeProfileDTO` |

### 3.5 Workflow-Regeln

| Regel | Wo implementiert |
|---|---|
| Workspace-Root-Wechsel invalidiert Sessions des betroffenen Clients | S1 `apply_workspace_root_change_for_client(slot_id, new_root)` (Sub 3.3) |
| Change-Preview liefert `would_invalidate_active_session` und Liste | S1 `preview_workspace_root_change_for_client(slot_id, proposed_root)` (Sub 3.3) |
| MCP-Config ist Bootstrap-only, S1 ist DB-authoritativ für Workspace-Boundary | `check_access` Schritt 0 prüft gegen `client.workspace_root`, nicht gegen globalen Root (Option a aus G6, Sub 3.3) |
| Single-Source-of-Truth für ops-Authz: nur `MKStore.governance_authorized` | `extract_and_validate_ops_client` (heute) — `approve_client_ids`/`visible_client_ids` raus (Sub 3.2) |

---

## 4. Phasen — Implementation Order

### Phasen-Übersicht

| # | Phase | Wirkung Produktivsystem | Größe |
|---|---|---|---|
| **1** | **UI-Audit** | keine — reine Analyse, Dokument-Output | S |
| **2** | **Schema-Migrations + Dataclass-Erweiterung** | keine — additive Migrations, Optional-Felder | S |
| **3** | **Umbau (Downtime)** | System wird teilweise nicht-funktional während Sub-Schritte | XL |
| **4** | **Smoke + Charter v0.9.0 + Merge** | System ist wieder funktional | S |

**Risiko-Achse:** Produktivsystem-Auswirkung. Phase 1 + 2 + 4 sind null-disruptive. Phase 3 ist explizit Downtime mit interner Sub-Struktur.

---

### Phase 1 — UI-Audit

**Ziel:** Systematischer Durchgang aller UI-Panels, jede variable Parameter-Stelle identifiziert, dokumentiert, gegen die Pre-Scope-Liste verifiziert. Ergebnis: vollständige variable-Parameter-Map und Workflow-Map (kein Schätzen mehr).

**Methode:**
- Durchgang aller `Gepetto/EC/ui/js/panels/*.js` Files
- Pro Panel: alle UI-Elemente identifizieren, die Werte zum Backend schicken können (Slider, Dropdowns, Eingabefelder, Toggles, Buttons mit Payload)
- Pro Element: aktueller Backend-Endpoint, aktueller Datenfluss, aktueller Speicherort
- Cross-Reference gegen `runtime-launch-panel.js`, `governance-panel.js`, `pending-panel.js`, `sessions-panel.js`, `chat-panel.js` (oder Äquivalente)
- Workspace-Editor lokalisieren (heute unklar in welchem Panel)
- Output: `workspace/BL-051_UI_Audit.md` mit vollständiger Parameter-Map

**Affected Files (READ-only):**
- alle `Gepetto/EC/ui/js/panels/*.js`
- ggf. UI-CSS und HTML-Templates für Kontext

**Affected Files (NEW):**
- `workspace/BL-051_UI_Audit.md`

**Verification:** Phase 1 ist abgeschlossen, wenn jedes UI-Element einer der drei Achsen (Client-Trust/Workspace/Runtime-Parameter) zugeordnet ist und kein UI-Element ohne identifizierten Backend-Pfad steht.

**Wirkung Produktivsystem:** keine.

**Schätzung:** 1-2 Sessions.

---

### Phase 2 — Schema-Migrations + Dataclass-Erweiterung

**Ziel:** Alle in Phase 1 identifizierten DB-Felder einziehen. Ausschließlich additiv: neue Spalten, NULL-tolerant, keine Wirkung auf existierenden Code-Pfad.

**Affected Files (NEW):**
- `Gepetto/MK/governance/migrations/003_add_workspace_root.sql`
- `Gepetto/MK/governance/migrations/004_add_runtime_state_columns.sql`
- `Gepetto/EC/registry/migrations/007_runtime_ui_values.sql`

**Affected Files (EDIT):**
- `Gepetto/MK/governance/models.py` — `Client`-Dataclass um neue Felder als `Optional[...]`
- `Gepetto/MK/governance/store.py` — SELECT-Liste um neue Felder erweitern
- `Gepetto/EC/registry/models.py` — `RuntimeInstance`-Dataclass um neue Felder als `Optional[...]`
- `Gepetto/EC/registry/store.py` — SELECT-Liste um neue Felder erweitern

**Critical Constraint:**
- Alle neuen Felder MÜSSEN `Optional` sein in den Dataclasses
- Keine Default-Werte in Migrations, die existierende Datensätze verändern
- Keine Renames, keine Drops
- Bootstrap-Check muss nach Migration grün sein

**Verification:**
- Migrations idempotent (zweifaches Ausführen identisches Resultat)
- Bootstrap-Check grün
- Pytest unverändert grün (1040 Tests Baseline)
- Bestehender check_access-Workflow läuft unverändert
- PolicyEngine + zones.yaml + policy_role weiter funktional

**Wirkung Produktivsystem:** keine. Neue Felder existieren in DB und Dataclasses, werden aber von keinem Konsumenten gelesen.

**Schätzung:** 1-2 Sessions.

---

### Phase 3 — Umbau (Downtime)

**Ziel:** Eigentliche Bauarbeit. System ist während dieser Phase teilweise oder vollständig nicht-funktional. Live-Smokes können erst am Ende wieder erwartet werden.

**Phase 3 ist intern strukturiert in fünf Sub-Schritte mit klarer Abhängigkeitskette. Jeder Sub-Schritt ist ein eigener Commit oder eine kurze Commit-Sequenz auf dem Feature-Branch.**

#### Sub 3.1 — DTO Scaffold

**Ziel:** UI-stable DTO-Layer an jedem UI-konsumierenden Service-Boundary etablieren, **bevor** neue Endpoints implementiert werden. Contract-first.

**Affected Files (NEW):**
- `Gepetto/EC/file_service/dtos/__init__.py`
- `Gepetto/EC/file_service/dtos/ui/__init__.py`
- `Gepetto/EC/file_service/dtos/ui/governance.py` — `GovernanceClientDTO`, `WorkspaceRootChangePreviewDTO`
- `Gepetto/EC/file_service/dtos/ui/sessions.py` — `PendingRequestDTO`, `ActiveSessionDTO`
- `Gepetto/EC/router/dtos/__init__.py`
- `Gepetto/EC/router/dtos/ui/__init__.py`
- `Gepetto/EC/router/dtos/ui/runtime.py` — `RuntimeProfileDTO`, `ClientRuntimeStatusDTO`
- `Gepetto/M2/dtos/__init__.py` (falls `OpsBundleDTO` gebraucht)
- `Gepetto/M2/dtos/ui/__init__.py`

**Affected Files (EDIT):**
- bestehende ops-Endpoints: Response-Konstruktion via DTO statt Dict-Bau (Anpassung in Sub 3.3)

**Verification:** Pytest grün. DTOs haben Tests gegen Contract.

**Abhängigkeit nach:** Phase 2 (DB-Felder existieren, Dataclass-Felder existieren).

#### Sub 3.2 — Authz-Cleanup (BL-049-Inhalt)

**Ziel:** Parallele Authz-Layer entfernen. `MKStore.governance_authorized` wird Single-Source.

**Affected Files (EDIT):**
- `Gepetto/EC/file_service/adapters/http_common.py` — `check_ops_visibility` Helper entfernen
- `Gepetto/M2/flow/http_endpoints_ops_pending.py` — Visibility-Filter aus List-Endpoint, Visibility-Check aus approve/reject
- `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` — `approve_client_ids`-Check aus `/ops/workspace/set` (Endpoint wird in Sub 3.5 retired)
- `Gepetto/M2/identity/http_endpoints_ops_sessions.py` — `approve_client_ids`-Check aus 3 Sites
- `Gepetto/EC/file_service/config/service.yaml.example` — `visible_client_ids`/`approve_client_ids` Blöcke raus
- `Gepetto/EC/file_service/config/service.yaml.template` — same
- `Gepetto/EC/file_service/tests/test_ops_authz.py` — 4 Tests rewritten als `governance_authorized`-Tests
- `Gepetto/EC/file_service/tests/test_http_adapter.py` — Fixtures + Asserts cleanup

**Verification:** Pytest grün, ggf. mit reduzierter Test-Anzahl (ehemals visibility-spezifische Tests entfernt).

**Abhängigkeit nach:** Sub 3.1 (DTOs vorhanden).

**Begründung Reihenfolge:** Authz-Cleanup ist mechanisch und berührt dieselben Files, die in Sub 3.3 erweitert werden. Wenn Authz-Cleanup zuerst kommt, sind die Files bei Sub 3.3 schon clean.

#### Sub 3.3 — Backend-Workflows + Endpoints + per-Client-Boundary

**Ziel:** Hauptarbeit Backend. Alle in §3.4 spezifizierten Endpoints implementieren, Backend-Writer für `active_runtime_status` etablieren, Workspace-Root-Per-Client-Logik in `check_access` Schritt 0.

**Affected Files (EDIT):**
- `Gepetto/EC/file_service/access_service.py`
  - Schritt 0: prüft gegen `client.workspace_root` statt globalen Root (G6 Option a)
  - Neue Methoden `apply_workspace_root_change_for_client(slot_id, new_root)`, `preview_workspace_root_change_for_client(slot_id, proposed_root)`
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py`
  - Neue Endpoints `/ops/clients/{slot_id}/workspace_root`, `/ops/clients/{slot_id}/workspace_root/preview`
  - DTO-Konsumption für `GET /ops/clients`
- `Gepetto/EC/router/service.py` (oder relevante Endpoint-Datei)
  - Neue Endpoints `/router/api/clients/{slot_id}/status`, `/router/api/profiles/{profile_id}`, `/router/api/profiles`
- `Gepetto/EC/router/runtime_lifecycle.py` (oder Äquivalent)
  - Schreibt `clients.active_runtime_status` auf Lifecycle-Transitionen (S2 als Single-Writer per OD-6)

**Affected Files (NEW):**
- Tests für jeden neuen Endpoint
- Tests für `check_access` Schritt 0 mit per-Client-Boundary

**Phase-4.3-Befund-Absorption (Sub 3.3 erledigt mit):**
- D = Health-Endpoint cleanup → S2 Health-Endpoints liefern typisiert via DTO
- E = `runtime_status` state-path → Per-Client-Status `clients.active_runtime_status` ist authoritativ (OD-1 Resolution); Per-Profile-Status `runtime_instances.runtime_status` wird diagnostic/historical
- F = M² bundle observability → falls M² Bundles ausliefert, `OpsBundleDTO` + Observability-Logging

**Verification:** Pytest grün. Live-Smokes sind während Phase 3 nicht erwartet (Sub 3.4 baut UI-Konsum noch).

**Abhängigkeit nach:** Sub 3.2 (Authz-Layer clean).

#### Sub 3.4 — UI-Migration panel-by-panel

**Ziel:** UI-Panels migrieren von ad-hoc-Backend-Konsumption auf typisierte DTO-Konsumption.

**Reihenfolge:** Runtime-Launch → Chat → Governance.

**Begründung Reihenfolge:**
- **Runtime-Launch zuerst:** Größter Umbau (G3, G4, neue Profile-PUT-Endpoint), gleichzeitig die klarsten neuen DTO-Strukturen.
- **Chat zweitens:** Mittelschwer (Status-Konsum via `ClientRuntimeStatusDTO`).
- **Governance zuletzt:** Die meisten kleinen Items (G1, G2, G5, G6, Workspace-Root-Editor pro Client). DTO-Patterns sind bis dahin etabliert.

**Affected Files (EDIT):**
- `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` — DTO-Konsumption, neue Slider/Dropdowns für DType, Worker-Context
- `Gepetto/EC/ui/js/panels/chat-panel.js` — Status-Konsumption via `ClientRuntimeStatusDTO`
- `Gepetto/EC/ui/js/panels/governance-panel.js`
  - `display_name` statt Slot-IDs (G1)
  - Active-Filter (G2)
  - Workspace-Root-Editor pro Client (G5/G6)
  - `getClientType()`-Map löschen
- `Gepetto/EC/ui/js/panels/pending-panel.js` — DTO-Konsumption (kleinere Anpassungen)
- `Gepetto/EC/ui/js/panels/sessions-panel.js` — DTO-Konsumption

**Verification:** Pro Panel ein Smoke-Checkpoint: Browser-Test, Live-Klick durch das Panel, Operator-Verifikation. Pytest unverändert grün.

**Abhängigkeit nach:** Sub 3.3 (Backend-Endpoints existieren, DTOs sind populiert).

#### Sub 3.5 — Retire

**Ziel:** Jetzt sind keine Caller mehr da. Alle alten Strukturen entfernen.

**Affected Files (DELETE):**
- `Gepetto/M2/policy/policy_engine.py`
- `Gepetto/M2/policy/tests/test_policy_engine.py`
- `Gepetto/M2/policy/` (Verzeichnis nach Inhalt-Löschung)
- `Gepetto/MK/policies/zones.yaml`

**Affected Files (EDIT):**
- `Gepetto/EC/file_service/access_service.py`
  - Schritt 3 (PolicyEngine-Aufruf) entfernen
  - `zones_config` Loading entfernen (Lines 220, 332, 696-708, 756, 867)
  - „unclassified_slot"-Branch entfernen (kein policy_role mehr)
- `Gepetto/EC/file_service/adapters/http_adapter.py` — PolicyEngine-Import entfernen
- `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` — `policy_role` aus DTO/Response (Lines 76, 107)
- `Gepetto/EC/file_service/tests/conftest.py` — Fixture-Anpassungen
- `Gepetto/EC/file_service/tests/test_client_settings.py` — Fixture-Anpassungen
- `Gepetto/EC/file_service/tests/test_http_adapter.py` — Fixture-Anpassungen
- `Gepetto/M2/boundary/tests/test_workspace_management.py` — PolicyEngine-Asserts raus
- `Gepetto/MK/governance/models.py` — `policy_role` Feld aus `Client`-Dataclass
- `Gepetto/MK/governance/store.py` — `policy_role` aus SELECT/Mapping
- `Gepetto/MK/governance/seeds/001_all_slots.sql` — `policy_role`-Werte aus INSERT
- `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` — `/ops/workspace/set` Endpoint retiren

**Affected Files (NEW):**
- `Gepetto/MK/governance/migrations/005_drop_policy_role.sql`

**Verification:** Pytest grün auf neuer Baseline (ohne `M2/policy/tests/`).

**Abhängigkeit nach:** Sub 3.4 (UI konsumiert nichts mehr von alten Strukturen).

#### Phase 3 Gesamt-Verification

Nach Sub 3.5:
- Pytest grün auf neuer Baseline
- DB-Schema clean (kein `policy_role` mehr)
- Code-Base clean (kein PolicyEngine, kein zones.yaml)
- UI konsumiert ausschließlich DTOs
- per-Client `clients.workspace_root` ist authoritativ

**Phase 3 Gesamt-Schätzung:** 10-15 Sessions.

---

### Phase 4 — Smoke + Governance_Process v2.0 + Charter + Merge

**Ziel:** Live-Smoke der drei UI-Panels, Governance-Process-Spec auf v2.0 heben und an autoritative Stelle promoten, BL-046-Charter retiren, Merge auf master.

#### Sub 4.1 — Governance_Process v2.0 APPROVED + Promotion

**Hintergrund:** Heute liegt die Governance-Process-Specification unter `workspace/Finished/BL-046_Governance_Process_v1.0.md`. Sie ist v1.0 APPROVED, aber:
- Pfad-Ablage im Friedhof inkonsistent mit ihrem systemweiten autoritativen Status
- Name `BL-046_*` fixiert sie an einem BL, das sie nur erzeugt hat
- Inhalt v1.0 beschreibt Pre-BL-051-Zustand (vier Achsen mit Pfad-Sensitivität, PolicyEngine-Konsumption, etc.)

BL-051 Phase 4 hebt das auf v2.0 mit korrektem Inhalt **und** korrektem Pfad — beide Aktionen gehören zusammen, nicht getrennt.

**Aktionen:**
- Inhaltliche Aktualisierung auf v2.0:
  - Drei-Achsen-Modell (Client-Trust Read + Write, Workspace-Boundary)
  - Kein PolicyEngine, kein zones.yaml, kein `clients.policy_role`
  - per-Client `clients.workspace_root` als authoritativ
  - In BL-051 resolved Open Decisions (OD-1, OD-6, OD-9/10/11) als Resolved markiert
  - Open Decisions, die noch deferred sind (OD-2, OD-3), klar als deferred markiert
  - §1.4 Workflow-Order, §3 KV-Cache/DType/Worker-Context als variable Parameter, §5 ops authz Single-Sourcing aktualisiert
- Triangle-Review-Sign-off als v2.0 APPROVED
- `git mv workspace/Finished/BL-046_Governance_Process_v1.0.md workspace/Governance_Process.md`
- Header-Update im Dokument: Titel ohne BL-Prefix, Versions-Block v2.0, Related-Block aktualisieren
- Referenz-Sweep:
  - `workspace/BacklogMaster.md` BL-051 Detail Card
  - `workspace/master.md` §6 falls Verweise drin
  - `workspace/BL-046_Charter.md` v0.9.0 falls Verweise drin
  - `workspace/BL-051_Pre_Concept_Analysis.md`
  - `workspace/BL-051_Governance_Workspace_and_Run_Developmentconcept.md` (dieses Dokument als finale BL-051-Concept-Variante)

**Begründung Pfad:** `workspace/Governance_Process.md` direkt im Wurzelverzeichnis — konsistent mit `workspace/Target_Architecture.md` und `workspace/Coding_Invariants.md`. Drei systemweite autoritative Verträge nebeneinander, gleiche Hierarchie.

#### Sub 4.2 — BL-046 Charter Closure + BL-051 Closure

**Affected Files:**
- `workspace/BL-046_Charter.md` v0.9.0 (Closure-Notiz)
- `workspace/Finished/BL-046_Charter_v0.9.0.md` (Move)
- `workspace/BL-051_Concept.md` v1.0 (final, basierend auf v0.4 APPROVED aus Concept-Phase)
- `master.md` §6 — Last Completed, Backlog-Hinweise
- `workspace/BacklogMaster.md` — BL-051 als DONE markieren, BL-053 als nächstes auto-getriggert
- Tag `v1.55.0` (oder passender Minor-Bump)

#### Sub 4.3 — Live-Smoke + Verification

**Verification:**
- `pytest Gepetto/config/tests Gepetto/EC Gepetto/M2 Gepetto/persistence/tests` grün
- Live-Smoke aller drei UI-Panels (Browser, Operator-Verifikation)
- per-Client Workspace-Root produktiv (verschiedene Roots für `external_1` und `internal_2` testbar)
- KV-Cache + DType + Max-Context + Worker-Context UI-änderbar und persistent
- Workspace-Root-Wechsel invalidiert Sessions des betroffenen Clients
- `workspace/Governance_Process.md` v2.0 lebt an neuer Stelle, alte Pfade entfernt
- BL-053 (Documentation Refresh Sweep) wird durch BL-051-Closure auto-getriggert

**Wirkung Produktivsystem:** System ist wieder voll funktional, mit erweitertem Funktionsumfang. Dokumenten-Hierarchie konsolidiert.

**Schätzung:** 1-2 Sessions (Sub 4.1 ist substantielle Schreib-Arbeit, ~0.5 Session zusätzlich zu Sub 4.2 + 4.3).

---

### Phasen-Zusammenfassung

| Phase | Inhalt | Sub | Sessions |
|---|---|---|---|
| 1 | UI-Audit | — | 1-2 |
| 2 | Schema + Dataclasses | — | 1-2 |
| 3 | Umbau (Downtime) | 3.1 DTO + 3.2 Authz + 3.3 Backend + 3.4 UI + 3.5 Retire | 10-15 |
| 4 | Smoke + Governance_Process v2.0 + Merge | 4.1 Process-Spec Promotion + 4.2 Charter/Closure + 4.3 Smoke | 1-2 |
| **Gesamt** | | | **13-21** |

---

## 5. Review Questions (für Triangle Review)

Diese Fragen sind **nicht** in v0.1.1 zu beantworten — sie sind das Pflichtprogramm der Concept-Phase im Folge-Chat:

1. **Phase 3 Sub-Reihenfolge:** Sub 3.1 DTO vor Sub 3.2 Authz oder umgekehrt? v0.1.1 schlägt DTO zuerst, weil Authz-Cleanup auch DTOs konsumiert. Triangle prüft.
2. **Phase 3 Granularität:** Sub-Schritte als getrennte Commits oder als kleine Commit-Sequenzen? v0.1.1 schlägt: Sub 3.1, 3.2, 3.5 jeweils eigener Commit; Sub 3.3 + 3.4 jeweils eine Commit-Sequenz.
3. **G6 Option (a) vs. (c):** DB-authoritativ ohne MCP-Validation vs. mit zusätzlicher Per-Request-Workspace-Validation in S1. v0.1.1 schlägt (a) vor — Triangle prüft.
4. **G3 Validierung KV-Cache-DType:** vLLM und TRT haben unterschiedliche DType-Sets. Wo wird validiert (DB-CHECK, Pydantic, UI-Dropdown)? v0.1.1 schlägt vor: Pydantic-DTO + UI-Dropdown, DB als TEXT ohne CHECK.
5. **G4 Form Worker Context:** Nullable Spalte (NULL für non-Worker) vs. separate Join-Tabelle? v0.1.1 schlägt Nullable-Spalte vor.
6. **G5 Change-Preview-DTO Form:** Bool `would_invalidate_active_session` vs. Liste der betroffenen Sessions? v0.1.1 schlägt: beides (Bool + Liste).
7. **OD-2:** Sessions/Pending Schema — eine Tabelle vs. zwei? v0.1.1 verschiebt diese Frage in Sub 3.3 (S1-Code-Archeologie inline).
8. **OD-3 (deferred):** External-Client async result delivery (polling vs. webhook). Niedrige Priorität, BL-051 nicht zwingend Scope.
9. **OD-6:** Status-Writer-Ownership — S2 Router als Single Writer vs. Spark Agent direct DB-write? v0.1.1 schlägt S2 vor (Single-Writer-Disziplin).
10. **Branch-Strategie:** Ein einziger `feature/bl-051-...` Branch über alle 4 Phasen? v0.1.1 schlägt: ja, ein Branch, Phasen als Commit-Sequenzen, mit Working-State-Tags zwischen den Sub-Schritten in Phase 3 als Rückfall-Punkte.
11. **Phase 1 Output:** Nur Markdown-Audit-Dokument oder zusätzlich strukturierte Daten (z.B. JSON-Map für Codegen)? v0.1.1 schlägt: nur Markdown.
12. **Coding Invariants Check Step 4b:** Welche Invarianten sind hier besonders gefährdet? Idempotenz der Migrations? Single-Writer-Discipline für `active_runtime_status`? Cross-DB-FK zwischen `clients.active_runtime_profile_id` und `runtime_instances.profile_id` (anwendungsseitig, nicht SQL-enforced)?
13. **Phase 3 Live-Smoke-Strategie:** Während Phase 3 sind keine Smokes erwartet. Aber: erfolgt zwischen Sub 3.3 und Sub 3.4 ein Backend-only-Smoke (curl-Tests ohne UI)? v0.1.1 schlägt vor: ja, als Sub 3.3 Verification.

---

## 6. Affected Files (Gesamt-Index)

Aggregiert aus §4 für schnelle Übersicht. Detailzuordnung siehe §4 pro Phase/Sub.

**DELETE (Sub 3.5):**
- `Gepetto/M2/policy/policy_engine.py`
- `Gepetto/M2/policy/tests/test_policy_engine.py`
- `Gepetto/M2/policy/` (Verzeichnis)
- `Gepetto/MK/policies/zones.yaml`

**NEW:**
- `workspace/BL-051_UI_Audit.md` (Phase 1)
- 3 SQL-Migrations additiv (Phase 2): MK + EC
- 1 SQL-Migration destruktiv (Sub 3.5): MK `policy_role` drop
- `dtos/ui/` Pakete in S1, S2, ggf. M² (Sub 3.1)
- mehrere DTO-Klassen (Sub 3.1)
- mehrere neue Endpoints (Sub 3.3): `/ops/clients/{slot_id}/workspace_root*`, `/router/api/clients/{slot_id}/status`, `/router/api/profiles/{profile_id}`
- Tests für neue Endpoints und für per-Client-Boundary

**EDIT (Hauptbereiche):**
- `EC/file_service/access_service.py` (Sub 3.3 + Sub 3.5)
- `EC/file_service/adapters/*.py` (Sub 3.1, 3.2, 3.3, 3.5)
- `EC/router/*` (Sub 3.3)
- `EC/ui/js/panels/*.js` (Sub 3.4)
- `MK/governance/{models,store,seeds}` (Phase 2 + Sub 3.5)
- `EC/registry/{models,store}` (Phase 2)
- M² ops-Endpoints (Sub 3.2)
- mehrere Test-Dateien (alle Sub-Schritte)

**RETIRE (Sub 3.5):**
- `service.yaml workspace.root` (global) — durch per-Client `clients.workspace_root` ersetzt
- `/ops/workspace/set` Endpoint
- `service.yaml http.ops.approve_client_ids` / `visible_client_ids`
- `clients.policy_role` Spalte

---

## 7. Dependencies

### Vorausgesetzt (alle ✅):
- BL-046 Slice 2 Compact merged + tagged (`v1.53.0`)
- BL-047 Test-Helper Promotion done (`Gepetto/EC/registry/test_support.py`)
- MKStore + governance.db produktiv
- EC/registry.db produktiv mit `cli_flags` JSON-Field

### Aufgelöst durch Konsolidierung:
- BL-048 — WITHDRAWN (Architektur-Vereinfachung dissolves Scope)
- BL-049 — MERGED INTO BL-051 Sub 3.2

### Trigger nach Closure:
- BL-053 (Documentation Refresh Sweep) — wird durch BL-051 Phase 4 auto-aktiviert

### Blockiert (von BL-051):
- BL-050 (Profile Generator) — kann erst starten, wenn `runtime_instances.*_ui_value` Felder produktiv sind
- BL-052 (Phase 4.1.1 Reactivation) — coupled mit BL-050

---

## 8. Risks + Fallback

### Risiko-Matrix

| # | Risiko | Wahrscheinlichkeit | Schwere | Mitigation |
|---|---|---|---|---|
| R1 | Phase 1 UI-Audit übersieht ein variables Feld → Phase 3 muss nachziehen | mittel | mittel | Audit-Dokument als Phase-1-Output, Triangle-Review bestätigt Vollständigkeit |
| R2 | Phase 2 Migration nicht-additiv durch Versehen → Produktivsystem-Disruption während Vorarbeit | niedrig | hoch | Migration-Review per Code-Lesung, Bootstrap-Check als Verification, dry-run-Migration auf Test-DB |
| R3 | Sub 3.3 Test-Sweep destabilisiert die 1040-Test-Baseline während Phase 3 (akzeptiert während Downtime) | hoch | niedrig | Phase 3 ist explizit Downtime — Tests dürfen rot sein, Phase 4 muss sie wieder grün haben |
| R4 | Per-Client-Workspace-Boundary in `check_access` Schritt 0 bricht bestehende External-Client-Smokes | niedrig | hoch | Sub 3.3: `clients.workspace_root` Default = aktueller globaler Root für alle bestehenden Slots → behavioural compatibility |
| R5 | Sub 3.4 UI-Panel-Migration kollidiert mit MCP-Adapter-Vertrag | niedrig | mittel | MCP-Adapter konsumiert `AccessDecision` intern, nicht UI-DTOs → orthogonal |
| R6 | Sub 3.5 Retire bricht Tests, die unbewusst auf PolicyEngine asserten | mittel | mittel | Test-Sweep grep für `policy_role`, `policy_engine`, `zones.yaml` vor Retire-Commit |
| R7 | Triangle Review identifiziert eine Open Decision, die Architektur-fundamental ist und nicht in einer Iteration auflösbar | niedrig | hoch | Concept-Phase erlaubt mehrere Iterations-Runden; Phase-Order kann in v0.2 angepasst werden |
| R8 | BL-053 (Documentation Refresh) wird so groß, dass sie ein eigenes Risiko ist | mittel | niedrig | BL-053 ist explizit deferred, nicht Scope von BL-051 |
| R9 | Governance_Process v2.0-Inhalt wird in Sub 4.1 unter Zeitdruck unsauber geschrieben | mittel | mittel | Sub 4.1 ist explizit als 0.5-Session-Block markiert; Inhalt ist mechanisches Update von v1.0-Text gegen die in BL-051 etablierten Fakten — keine neue Konzeptarbeit |

### Fallback-Strategien

- **Phase 1 incomplete:** Lieber zweite Audit-Iteration als Phase 2 mit unvollständiger Map starten.
- **Phase 2 nicht-additiv:** Sofort revert, Migration neu schreiben.
- **Phase 3 hängt an einem Sub-Schritt:** Working-State-Tag zwischen Sub-Schritten erlaubt Rückfall ohne kompletten Phase-Restart. Sub-Schritt isoliert neu schneiden.
- **Sub 3.4 Panel kollabiert:** Panel-by-Panel-Disziplin erlaubt, einzelnes Panel zurückzustellen ohne den Rest zu blockieren.
- **OD-2 nicht entscheidbar während Sub 3.3:** Phase 7 als Spike herauslösen (Pre-v0.1 Variante hatte das), eigenes BL eröffnen, Rest abschließen.

---

## 9. Testing Checklist

### Pro Phase

| Phase | Pytest | Migrations | Smoke | Notes |
|---|---|---|---|---|
| 1 | grün (unverändert) | — | — | Audit-only, kein Code |
| 2 | grün (unverändert) | additive Migrations | bootstrap.check() | Idempotenz verifiziert |
| 3 | rot/gelb erlaubt während Sub-Schritten | `005_drop_policy_role.sql` (Sub 3.5) | curl-Tests in Sub 3.3, Browser-Smokes in Sub 3.4 | Downtime explizit |
| 4 | grün auf neuer Baseline | — | full e2e Smoke | Charter v0.9.0, Merge, Tag |

### Phase 3 Sub-Verification

| Sub | Pytest-Erwartung | Smoke |
|---|---|---|
| 3.1 DTO | grün | — (DTOs sind transparent) |
| 3.2 Authz | grün ggf. mit reduzierter Test-Anzahl | — |
| 3.3 Backend | grün, ggf. neue Tests | curl-Tests für neue Endpoints |
| 3.4 UI | grün | Browser pro Panel |
| 3.5 Retire | grün auf neuer Baseline | — |

### Live-Smoke-Sequenzen (Skizze für Sub 3.3 + 3.4 + Phase 4)

```bash
# Per-Client Workspace setzen
curl -X PUT http://127.0.0.1:8100/ops/clients/external_1/workspace_root \
     -H "X-Access-Client-Id: internal_0" \
     -d '{"new_root": "D:\\Lab\\workspace"}'

# Preview vor Wechsel
curl http://127.0.0.1:8100/ops/clients/external_1/workspace_root/preview?proposed=D:\\Lab\\Gepetto

# Per-Client Status
curl http://127.0.0.1:8000/router/api/clients/internal_2/status

# Profile-Update mit DType
curl -X PUT http://127.0.0.1:8000/router/api/profiles/vllm-llama-32b \
     -d '{"kv_cache_dtype_ui_value": "fp8", "max_context_ui_value": 16384}'
```

---

## 10. Open Decisions (Tagesordnung Concept-Phase)

| ID | Decision | v0.1.1 Vorschlag | Triangle pflicht |
|---|---|---|---|
| OD-1 | Per-Client `active_runtime_status` als authoritativ | ja, Per-Profile-Status wird historical | nein (in BL-046 schon resolved) |
| OD-2 | Sessions/Pending Schema 1 vs. 2 Tabellen | inline-Entscheidung in Sub 3.3 nach S1-Code-Archeologie | ja |
| OD-3 | External-Client async result delivery | deferred | nein |
| OD-4 | Strict per-client profile rows | ja (in BL-046 schon resolved) | nein |
| OD-6 | Status-Writer-Ownership S2 vs. Spark Agent | S2 | ja |
| OD-7 | UI-stable DTO an jedem UI-konsumierenden Service | ja, alle drei Services | nein (in BL-046 schon resolved) |
| OD-8 | Phase 3 Sub-Reihenfolge: 3.1 DTO vor 3.2 Authz | DTO zuerst | ja |
| OD-9 | G6 Option (a) DB-authoritativ vs. (c) Per-Request-Validation | (a) | ja |
| OD-10 | G3 KV-Cache-DType Validation Location | Pydantic + UI-Dropdown | ja |
| OD-11 | G4 Worker-Context als Nullable-Spalte vs. Join-Tabelle | Nullable-Spalte | ja |
| OD-12 | Phase 1 Output-Format | Markdown-Audit, kein JSON | nein |
| OD-13 | Working-State-Tags zwischen Sub-Schritten in Phase 3 | ja, als Rückfall-Punkte | nein |
| OD-14 | Governance_Process Versions-Bump v1.0 → v2.0 oder Reset auf v1.0 unter neuem Pfad? | v2.0 (Continuity der inhaltlichen Versionierung; Pfadwechsel ist orthogonal zur Inhalts-Version) | nein |

---

## 11. Handoff Info (für Folge-Chat)

### Was der Folge-Chat als Erstes liest

1. `master.md` (Bootstrap)
2. Dieses Concept v0.1.1 — als Pre-Concept-Vorlage
3. `workspace/BL-051_Pre_Concept_Analysis.md` (falls persistiert)
4. `workspace/Finished/BL-046_Governance_Process_v1.0.md` — Process-Doc-Spec, weiter relevant
5. `workspace/BL-046_Charter.md` v0.8.0 — Architecture Charter, weiter relevant

### Erwartete Concept-Phase-Iterationen

- **v0.2:** Triangle Review Iteration 1 — ChatGPT + Gemini Feedback integriert, Open Decisions OD-8/9/10/11 entschieden
- **v0.3:** Triangle Review Iteration 2 falls nötig
- **v0.4 APPROVED:** Coding Invariants Check (Step 4b), final, persistiert in `workspace/BL-051_Concept.md`

### Was ausdrücklich NICHT BL-051 ist

- BL-050 (Profile Generator)
- BL-052 (Phase 4.1.1 Reactivation)
- BL-053 (Documentation Refresh Sweep)
- BL-041 (Streaming)
- Multi-Device-Productive (ProArt-Rollout)
- MCP-Adapter-Trust-Model jenseits von G6
- Layer-2-IP-Binding-Move-to-DB (eigene zukünftige Sicherheits-Iteration)

---

## 12. Genesis Log (für Context-Erhaltung)

| Datum | Ereignis | Outcome |
|---|---|---|
| 2026-04-26 | BL-046 Slice 2 Compact merged | EC-Registry-Schema produktiv |
| 2026-04-28 | Triangle Review Phase 4.3 Live-Smoke FAIL | UI-Consumer-Boundary als eigenes BL identifiziert → BL-051 |
| 2026-04-28 | BL-046 Closing Smoke (Path α′) | G1, G2 Pre-Scope ergänzt |
| 2026-04-29 | Strategic Sequence post-BL-046 entschieden | BL-047 → 048 → 049 → 051 → ... |
| 2026-04-30 | BL-047 closed | 1040 Tests grün, master ready |
| 2026-04-30 | Operator Process Review | G3, G4, G5, G6 Pre-Scope ergänzt |
| 2026-04-30 | Architecture Simplification Decision | Pfad-Sensitivität retired, BL-048 dissolves, BL-049 absorbed |
| 2026-04-30 | Concept v0.1 Draft | 8-Phasen-Struktur |
| 2026-04-30 | Operator Phase-Cut Decision | 4-Phasen-Struktur, Risiko-Achse Produktivsystem-Auswirkung |
| 2026-04-30 | Concept v0.1.1 Draft | dieses Dokument |
| 2026-04-30 | Operator Frage Governance-Process-Promotion | Promotion ist Outcome von BL-051 Phase 4, nicht Vorarbeit — Sub 4.1 hinzugefügt |

---

**Ende des Concept v0.1.1 Draft.**

Status: **Pre-Triangle-Review**, **nicht persistieren** vor Folge-Chat-Concept-Phase.