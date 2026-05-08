# BL-051 Pre-Concept Analysis

**Status:** Pre-Concept Working Document
**Date:** 2026-04-30
**Author:** Claude (Code-verified) + Mirko (operator review)
**Scope:** IST-Aufnahme der Governance + Workspace-Root-Architektur und erster Planungsvorschlag für BL-051 Concept-Phase
**Source:** Operator process review session 2026-04-30, verified against `master` HEAD (post-`v1.53.0`, BL-046 Slice 2 Compact merged)

---

## 0. Zweck dieses Dokuments

Während der Scope-Diskussion zu BL-048 wurde der gesamte Governance- + Workspace-Root-Workflow auseinandergenommen, im Code verifiziert und gegen das Mental Model des Operators abgeglichen. Die dabei entstandene IST-Aufnahme ist Teil der Vorarbeit für BL-051 (Governance UI Consumer Boundary Rebuild) und darf nicht verloren gehen.

Dieses Dokument ist **kein Concept** — es ist die Faktenbasis und der erste Planungsvorschlag, auf dem die BL-051 Concept-Phase aufsetzt. Die Concept-Phase wird dieses Dokument konsumieren, gegen `Target_Architecture.md` validieren, durch Triangle Review schicken und in das eigentliche `BL-051_Concept.md` überführen.

---

## 1. Mental Model des Operators

Der Operator hat zwei orthogonale Achsen formuliert, die das Governance-Modell tragen:

| Achse | Was sie ausdrückt | Wer entscheidet |
|---|---|---|
| **Client-Trust** | „Diesem Client vertraue ich, dass er ohne meine Einzelbestätigung handeln darf" — pro Client je eine Read- und eine Write-Flag | UI-User (Mirko) über das Governance-Panel |
| **Workspace-Boundary** | „Wo darf dieser Client überhaupt zugreifen" — der erlaubte Pfad-Root pro Client | UI-User (Mirko) über die Workspace-Einstellung |

Quer dazu liegt eine dritte, **path-basierte** Achse:

| Achse | Was sie ausdrückt | Wer entscheidet |
|---|---|---|
| **Zone-Policy** | „In **diesem** Verzeichnis ist diese Aktion **inhaltlich/strukturell** erlaubt/verboten/confirmation-pflichtig" — gilt für alle Clients gleich | Code-Pflege durch Architekt (`zones.yaml`) |

Die Zone-Policy ist **fix** (Code-Änderung). Client-Trust und Workspace-Boundary sind **variable Parameter** (UI-änderbar).

---

## 2. IST-Stand (Code-verifiziert, 2026-04-30, post-`v1.53.0`)

### 2.1 Client-Trust — sauber in DB, sauber verkabelt

**Quelle der Wahrheit:** `MK/governance/data/governance.db`, Tabelle `clients`.

```sql
-- aus 001_initial_schema.sql
read_auto_approve   INTEGER NOT NULL DEFAULT 0 CHECK (read_auto_approve IN (0, 1)),
write_auto_approve  INTEGER NOT NULL DEFAULT 0 CHECK (write_auto_approve IN (0, 1)),
```

**Daten-Fluss:**

```
UI Governance-Panel
   │ User klickt Häkchen
   ↓
PUT /ops/clients/{slot_id}/settings    [http_endpoints_ops_clients.py]
   ↓
GovernanceTooling.set_approval(slot, read=…, write=…, actor=…)
   ↓
governance.db.clients.{read_auto_approve, write_auto_approve}
   ↑ pro Request frisch gelesen
MKStore.get_client(slot_id)
   ↑
AccessService.check_access (consumes client.read_auto_approve / write_auto_approve)
```

**Verdict:** Single Source of Truth ist etabliert. UI ist Schreiber, MKStore ist Leser. Diese Achse ist seit BL-046 Slice 1 C-2/C-3 stabil. **Kein Handlungsbedarf in BL-051.**

### 2.2 Workspace-Boundary — heute global in YAML, nicht per Client

**Quelle der Wahrheit (heute):**

| Ort | Was | Mutator |
|---|---|---|
| `Gepetto/EC/file_service/config/service.yaml` → `workspace.root` | Ein einziger globaler Root-Pfad | UI über `/ops/workspace/set` schreibt YAML zurück |
| ENV `GEPETTO_WORKSPACE_ROOT` | Optionaler Override beim Start | Start-Skript |
| `claude_desktop_config.json` (außerhalb Repo) | Hardcoded `D:\Lab` als MCP-Adapter-Argument | User pflegt manuell |

**Drei IST-Probleme:**

1. **Globaler Root für alle Clients gemeinsam.** Der `external_1=Claude` und der `internal_2=Spark` haben heute zwingend denselben Root. Das deckt das Mental Model „pro Client ein erlaubtes Verzeichnis" nicht ab.
2. **Nicht in DB.** Inkonsistent mit dem Rest der Client-Konfiguration (Flags sind in DB, Root ist in YAML). Single Source of Truth nicht durchgehalten.
3. **Drift-Risiko mit MCP-Config.** `claude_desktop_config.json` hat `D:\Lab` hardcoded. Wenn die UI den Root in der `service.yaml` ändert, weiß die MCP-Config nichts davon. Heute zufällig konsistent, weil beide `D:\Lab` sagen.

**Verdict:** Diese Achse ist **architektonisch unsauber** und Hauptthema von BL-051 G5/G6.

### 2.3 Zone-Policy — sauber, mit aktiven `require_confirmation`-Zellen

**Quelle der Wahrheit:** `Gepetto/MK/policies/zones.yaml`. Path-prefix-Match, role-basiert.

Aktiv genutzte Confirmation-Zellen (verifiziert per grep): mindestens 10 Stellen, sowohl für `write` als auch `append`, in mehreren Zonen — kein toter Code.

**Verdict:** Korrekt gepflegt. Wird konsumiert von `PolicyEngine.evaluate()`.

### 2.4 PolicyEngine — bereits korrekte Konflikt-Resolution

`Gepetto/M2/policy/policy_engine.py` v2.0.0 (BL-046 Slice 1 C-1) implementiert die Konflikt-Auflösung **innerhalb** der Engine:

```
zone_decision == "allow"                          → allow
zone_decision == "deny"                           → deny
zone_decision == "require_confirmation"
   + relevantes auto_approve-Flag = True          → allow            (Gemini-Lock)
zone_decision == "require_confirmation"
   + relevantes auto_approve-Flag = False         → require_confirmation
```

Ergebnis: PolicyEngine kombiniert Zone und Client-Flag zu **einer** Entscheidung. Diese Entscheidung ist 3-wertig: `allow` | `deny` | `require_confirmation`. Sie ist die korrekte Antwort auf „Darf dieser Client diese Aktion in diesem Pfad ausführen?"

**Verdict:** Engine selbst ist sauber. Das Konsumieren des Returns durch `AccessService.check_access` ist die offene Stelle (siehe §3 — BL-048-Scope, nicht BL-051).

### 2.5 Workflow-Karte — Read- und Write-Pfad heute

**Read-Pfad (z.B. Claude liest `Status.md`):**

```
Claude Desktop
  └→ MCP-Call: read_text_file("workspace/Status.md")
mcp_adapter.py  →  http_adapter.py (S1, Port 8100)
  └→ http_endpoints_fileops.py: read_preview()
       └→ AccessService.check_access(client_id="external_1",
                                     action="read_preview",
                                     path="workspace/Status.md")
            ├ Schritt 0:   Workspace-Boundary    [service.yaml workspace.root]
            ├ Schritt 0.5: File-Existence        [Filesystem]
            ├ Schritt 1:   Client-Lookup         [MKStore → governance.db.clients]
            ├ Schritt 2:   Read-Gate
            │     └ client.read_auto_approve     [governance.db]
            │            True   → durchfallen
            │            False + external → SessionStore + SessionManager
            │            False + internal → denied
            ├ Schritt 3:   PolicyEngine.evaluate(client, action, path)
            │     ├ Zone-Lookup                   [zones.yaml]
            │     ├ Role-Lookup                   [governance.db.clients.policy_role]
            │     ├ Zone-Decision                 [zones.yaml[zone][role][action]]
            │     └ Elevation                     [governance.db.clients.read_auto_approve]
            │           heute:  nur "deny" wird terminal verarbeitet
            │           "allow" und "require_confirmation" fallen beide durch
            └ Schritt 5:   Read allowed → AccessDecision(allow)
```

**Write-Pfad (z.B. Claude schreibt):**

```
... gleicher Anfang bis check_access ...
  ├ Schritte 0, 0.5, 1: wie oben
  ├ Schritt 2: Read-Gate übersprungen (Action ist "write")
  ├ Schritt 3: PolicyEngine.evaluate → "allow" | "deny" | "require_confirmation"
  │            Heute wird nur "deny" terminal verarbeitet — alles andere fällt durch
  └ Schritt 4: Write-Gate
        └ client.write_auto_approve    [governance.db]
               True   → AccessDecision(allow)              ← überstimmt Policy bei require_confirmation!
               False  → AccessDecision(pending_confirmation)
                         └→ ConfirmationHub
                              └→ UI Pending-Panel
                                   └→ /ops/pending/approve
                                        └→ WriteExecutor
                                             └→ Filesystem
```

### 2.6 Beteiligte Module

| Modul | Datei(en) | Rolle |
|---|---|---|
| MCP-Layer | `EC/file_service/adapters/mcp_adapter.py` | Claude-Eingang über MCP |
| HTTP-Adapter | `adapters/http_adapter.py`, `http_endpoints_fileops.py`, `http_common.py` | Request-Dispatch, Status-Mapping |
| Core | `EC/file_service/access_service.py` | `check_access` Orchestrator |
| MK Identity | `MK/governance/store.py`, `migrations/001_initial_schema.sql` | clients-Tabelle + Flags |
| MK Policy | `M2/policy/policy_engine.py` | Zone-Auswertung + Elevation |
| MK Config | `MK/policies/zones.yaml` | Zone-Definitionen |
| Sessions | `M2/identity/session_manager.py`, `session_store.py`, `session_request_store.py` | Read-Session-Workflow |
| Confirmation | `M2/flow/confirmation_hub.py` | Write-Pending-Workflow |
| Execution | `EC/file_service/write_executor.py` | Echte Filesystem-Aktion |
| Audit | `M2/audit_logger.py` | Logging |
| UI Governance | `EC/ui/js/panels/governance-panel.js` | Client-Flags-Steuerung |
| UI Pending | (UI-Pending-Panel-Datei, in Code lokalisierbar) | Approve-Workflow für Writes |
| UI Sessions | (UI-Sessions-Panel-Datei, in Code lokalisierbar) | Active-Sessions für Reads |
| UI Workspace | (UI-Workspace-Editor) | Root-Pfad-Steuerung |

---

## 3. Drei Achsen, sauber getrennt — was gehört in welches BL?

Während der Analyse vermischten sich drei Achsen wiederholt. Diese Trennung ist die wichtigste Erkenntnis dieses Dokuments:

### Achse A — Verkabelung (BL-048-Material)

**Was:** `AccessService.check_access` konsumiert PolicyEngines 3-wertigen Return nicht ehrlich. Heute wird nur `"deny"` terminal verarbeitet. `"allow"` und `"require_confirmation"` fallen beide in den Write-Gate / Read-Allow durch.

**Verifizierte Diskrepanzen:**

| ID | Heute | Sauber | Schwere |
|---|---|---|---|
| **D1** | Policy=`allow` + write_auto_approve=False → pending_confirmation | Policy=`allow` → allow (Policy ist autoritativ, hat Flag schon berücksichtigt) | übervorsichtig |
| **D2** | Policy=`require_confirmation` + write_auto_approve=True → allow | Policy=`require_confirmation` → pending_confirmation | **Sicherheits-Regression** |
| **D3** | Policy=`require_confirmation` + read_auto_approve=True → allow | Policy=`require_confirmation` → pending_confirmation oder denied (Designfrage) | dead path heute, wird live wenn neue Zonen kommen |

**Wichtig:** Die Konfliktregel zwischen Zone und Client-Flag ist **nicht offen**. Sie ist seit BL-046 Slice 1 C-1 in `PolicyEngine._apply_elevation` implementiert (Gemini-Lock: strenger gewinnt). BL-048 ist nur die ehrliche Konsumption dieses Returns — keine neue semantische Entscheidung.

**Scope:** ~40 Zeilen in einer Methode. **`LOCAL`, `S`**. Triangle-Review-würdig wegen D3-Designfrage (read+require_confirmation: pending oder denied?).

### Achse B — Daten-Modell (BL-051-Material)

**Was:** Variable Parameter, die heute nicht oder nicht sauber in DB liegen.

| ID | Parameter | Heute | Morgen |
|---|---|---|---|
| **G3** | KV-Cache DType | in `runtime_instances.cli_flags` JSON oder Script-Template | eigene Spalte `kv_cache_dtype_ui_value` + DTO + UI |
| **G4** | Worker Context | nirgends UI-stable | eigene Spalte `worker_context_ui_value` (nur Worker-Profile) + DTO + UI |
| **G5** | Workspace-Root pro Client | global in `service.yaml` | Spalte `clients.workspace_root` + DTO + UI |
| **G6** | MCP-Config-Authority | hardcoded in `claude_desktop_config.json` | Architekturentscheidung: DB-authoritativ vs. MCP-authoritativ |

### Achse C — Workflow-Regel (BL-051-Material)

**Was:** Vertragsregeln, die heute teils implementiert, teils undokumentiert sind.

| ID | Regel | Heute | Morgen |
|---|---|---|---|
| **G5b** | Workspace-Root-Wechsel invalidiert Sessions | implementiert in `apply_workspace_root_change`, aber nicht als Vertragsregel dokumentiert | Vertragsregel in DTO-Layer, surface als `would_invalidate_active_session` im Change-Preview |
| (offen) | UI-Display-Names statt Slot-IDs | rohe Slot-IDs werden gerendert | DTO mit `display_name` + `client_type` (G1) |
| (offen) | Active-vs-inactive-Filter | alle 7 Slots werden gerendert | UX-Entscheidung: filtern oder ausgrauen (G2) |

---

## 4. Erster Planungsvorschlag für BL-051

Dies ist **kein finaler Konzeptentwurf** — es ist die Strukturierung, mit der die BL-051 Concept-Phase beginnen sollte.

### 4.1 DTO-First (Process Doc v1.0 §10 Path γ)

Bevor irgendeine Schema-Migration oder UI-Änderung passiert: stabile DTO-Layer in `Gepetto/M2/dtos/ui/` und `Gepetto/EC/router/dtos/ui/`. Die Contract-Surface zwischen S1/S2/M² und UI wird zuerst spezifiziert.

**Begründung:** Wenn DTOs zuletzt kommen, werden sie aus dem implementierten Code zurück-engineered und tragen zufällige Backend-Strukturen in die UI. DTO-First erzwingt, dass UI-Bedürfnisse den Contract diktieren — nicht die Backend-Tabellen-Form.

### 4.2 Schema-Migrationen (in einem Block)

Eine MK- und eine Registry-Migration, die alle neuen UI-stable Felder in einem Schritt einziehen:

**MK-Governance-DB:**
- `clients.workspace_root TEXT` (Default: aktueller globaler Root, ENV-Wert beim Migrate-Zeitpunkt)
- `clients.active_runtime_profile_id TEXT` (BL-051 Hauptscope)
- `clients.active_runtime_status TEXT` (BL-051 Hauptscope, OD-1 Resolution)
- `clients.active_runtime_since TEXT` (BL-051 Hauptscope)

**EC-Registry-DB:**
- `runtime_instances.kv_cache_budget_ui_value INTEGER` (BL-051 Hauptscope)
- `runtime_instances.kv_cache_dtype_ui_value TEXT` (G3)
- `runtime_instances.max_context_ui_value INTEGER` (BL-051 Hauptscope)
- `runtime_instances.worker_context_ui_value INTEGER NULLABLE` (G4, nur Worker)

### 4.3 Migration der Workspace-Root-Authority

**Architekturentscheidung G6 — drei Optionen:**

| Option | MCP-Config-Rolle | Implikation | Empfehlung |
|---|---|---|---|
| **(a)** Bootstrap-only | MCP-Config nur zum Service-Finden, S1 validiert jeden Read/Write gegen `clients.workspace_root` | Saubere DB-Authority, MCP-Drift wird harmlos | **bevorzugt** |
| **(b)** MCP-authoritativ | UI-Setting nur informativ | Heutiges De-facto-Verhalten, aber widerspricht Mental Model | nicht bevorzugt |
| **(c)** UI override MCP | Per-Request workspace-validation in S1 | Komplex, gleicher Effekt wie (a) bei mehr Code | nicht bevorzugt |

**Falls (a) gewählt wird:** `AccessService.check_access` Schritt 0 erweitert sich um eine zweite Boundary — workspace-global (Filesystem-Sandbox) **und** workspace-per-client (Mental Model). Das wäre eine kohärente Erweiterung des in BL-048 angefassten Schritts.

**Wichtig:** Diese Entscheidung muss **vor** Beginn der Implementierung getroffen sein, weil sie die DTO-Form des Workspace-Root-Editors mitbestimmt.

### 4.4 Backend-Writer

- S2 Router schreibt `clients.active_runtime_status` auf Lifecycle-Transitionen (OD-1).
- S1 Access nutzt per-client `clients.workspace_root` (G5/G6 falls Option a).
- S1 Access invalidiert Sessions auf Workspace-Root-Wechsel (G5b — bereits implementiert, jetzt vertraglich).

### 4.5 Neue Endpoints

| Endpoint | Service | Zweck |
|---|---|---|
| `GET /router/api/clients/{slot_id}/status` | S2 | Per-Client Runtime-Status (OD-1) |
| `PUT /router/api/profiles/{profile_id}` | S2 | KV-Cache + DType + Max-Context + Worker-Context Update (G3, G4) |
| `PUT /access/clients/{slot_id}/workspace_root` | S1 | Workspace-Root pro Client setzen, mit Session-Invalidation-Preview (G5, G5b) |

### 4.6 UI-Migration panel-by-panel

**Reihenfolge nach Größe:** Runtime-Launch zuerst (größter Umbau, G3+G4), dann Chat, dann Governance (G1+G2+Workspace-Root-Editor).

Jedes Panel ist ein Checkpoint. Smoke-Test nach jedem Panel.

### 4.7 Phase-4.3-Befunde in ihren natürlichen Heimaten

Die deferred Befunde aus BL-046 Phase 4.3 wandern jetzt dorthin, wo sie hingehören:

- **D = Health-endpoint cleanup** → S2-DTO-Scope (4.4 / 4.5).
- **E = `runtime_status` state-path** → unter neuen Client-Status-Writer (OD-1 Resolution, 4.4).
- **F = M² bundle observability** → DTO-Layer M² (4.1).

### 4.8 S1 Access Archeologie

OD-2 (Sessions/Pending Schema — eine Tabelle oder zwei?) erfordert Code-Lesung in S1, bevor entschieden wird. Nicht vorab in §4 ausgegliedert.

### 4.9 Smoke + Pytest-Baseline-Wiederherstellung

Vor `Charter v0.9.0` und Merge: 1040+ Tests grün auf Full-Suite-Pfad, plus Live-Smoke der drei Panels.

---

## 5. Was BL-051 explizit NICHT ist

- **BL-048-Verkabelung:** `AccessService.check_access` 3-Wege-Konsumption gehört **nicht** in BL-051. Wird vorher als BL-048 erledigt. BL-051 baut auf einem ehrlich-konsumierenden `check_access` auf.
- **Profile Generator:** BL-050-Material. BL-051 endet bei DB-Truth + UI-Konsumption; die Generator-Round-trip-Verifikation ist BL-050.
- **Streaming:** BL-041, transport-layer-orthogonal.
- **Multi-Device-Productive:** ProArt-Rollout, separates BL.
- **MCP-Adapter-Trust-Model im Detail:** Ggf. eigenes BL, falls G6-Option (a) weitere Detail-Klärung braucht.

---

## 6. Offene Designfragen (für BL-051 Concept-Phase Triangle Review)

Diese Fragen sind **nicht** in diesem Dokument zu beantworten — sie sind die Tagesordnung der Concept-Phase:

1. **G6-Option:** (a), (b) oder (c)? Empfehlung dieser Analyse: (a). Triangle Review entscheidet.
2. **G3-Validierung:** KV-Cache-DType-Wertemenge pro Runtime — vLLM und TRT haben unterschiedliche DType-Sets. Wo wird validiert (DB-CHECK, Pydantic-DTO, UI-Dropdown)?
3. **G4-Form:** `worker_context_ui_value` als nullable Spalte in `runtime_instances` (NULL für non-Worker) oder separate Join-Tabelle? Verhältnis zu `max_context_ui_value` (one-of vs. additive)?
4. **G5b-DTO:** Wie surface'd der Change-Preview die Session-Invalidation? `would_invalidate_active_session: true` als Bool, oder Liste der betroffenen Sessions?
5. **OD-2:** Sessions/Pending Schema — eine Tabelle mit Type-Diskriminator oder zwei separate? Erst nach S1-Code-Archeologie entscheidbar.
6. **OD-3:** External Client async result delivery (polling vs. webhook) — niedrige Priorität, deferred-fähig.
7. **OD-6:** Status-Writer-Ownership — S2 Router als Single Writer, oder Spark Agent direct DB-write?

---

## 7. Übergabe an Concept-Phase

Wenn BL-051 als WP geöffnet wird (nach BL-048 + BL-049 Merge), startet die Concept-Phase mit:

1. Diesem Dokument als IST-Aufnahme.
2. `workspace/Finished/BL-046_Governance_Process_v1.0.md` als autoritativem Spec.
3. `workspace/BL-046_Charter.md` v0.8.0 als Architecture Charter.
4. `workspace/Target_Architecture.md` v1.1 — gelesen erst beim Quality Gate (Step 4b).

Die Concept-Phase produziert dann `workspace/BL-051_Concept.md`, durchläuft Triangle Review, Coding Invariants Check (4b), und mündet in `feature/bl-051-ui-consumer-rebuild` Branch + Implementation.

---

**Ende des Pre-Concept-Dokuments.**