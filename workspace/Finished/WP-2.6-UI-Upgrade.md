# WP-2.6 — UI Upgrade + Access Integration

**Version:** v0.2.2  
**Status:** Approved for Implementation  
**Author:** Claude (Technical), ChatGPT (Strategic), Mirko (Product Owner)  
**Date:** 2025-12-14

---

## 1. Executive Summary

Phase 2.6.1 (Tranche A) transformiert die existierende Spark-UI in eine **Service-orientierte Arbeitsumgebung** für Gepetto OS mit einem **zentralen Approval Point** für Schreiboperationen.

**Fokus Tranche A (2.6.1):**

1. **UI Migration** von `D:\ai\spark\ui` nach `D:\ai\Gepetto\ui`
2. **Same-Origin UI Deployment** über den Access Service (keine CORS-Komplexität)
3. **Access Service Integration** (List/Read/Write/Append)
4. **Approval Panel in der UI** (Approve/Reject) für Pending Writes
5. **MCP Validation** für Claude Desktop (ChatGPT Desktop optional)
6. **Lokale LLM-Unterstützung** via existierendem Router

**Explizit nicht in Scope Tranche A:**

- External LLM API Integration (OpenAI/Anthropic via API)
- LLM-zu-LLM Orchestration
- Runtime Policy Editing (Zonen/Scopes per Klick)
- Git Service Integration (erst nach Phase 2.5)
- Payload Preview im Pending Center (Security-Risiko, nicht benötigt)

---

## 2. Architektur-Entscheidungen

### 2.1 Tranche-Strategie

Phase 2.6 wird in drei Tranchen geliefert:

| Tranche | Scope | Abhängigkeiten |
|---------|-------|----------------|
| **A (2.6.1)** | Foundation + Access Integration | Access Service (✅ done) |
| B (2.6.2) | Multi-Model + External LLM Relay | Tranche A |
| C (2.6.3) | Orchestration + Sandbox Pattern | Tranche B, Git Service |

**Dieses Dokument spezifiziert Tranche A (2.6.1).**

### 2.2 UI-Deployment

**Entscheidung:** Same-Origin (UI wird über Access Service ausgeliefert)

| Aspekt | Entscheidung | Begründung |
|--------|--------------|------------|
| Host | Windows (192.168.50.5) | Access Service läuft dort |
| Zugriff | Browser via LAN | Spark und Windows können UI öffnen |
| Tech Stack | Static HTML + JS | Kein Build-System |
| Serving | Access Service liefert `/ui/*` aus | Keine CORS-Probleme, weniger Prozesse |

**Ziel-URL:** `http://192.168.50.5:8100/ui/`

**UI Path Configuration:**
```yaml
# service.yaml
http:
  enabled: true
  ui:
    enabled: true
    path: "D:/ai/Gepetto/ui"  # Absoluter Pfad, robust
```

### 2.3 Client Identity

**Entscheidung:** Feste `client_id = "gepetto_ui"` mit Typ `local_remote`

- Writes sind immer pending (Governance bleibt aktiv)
- IP-Allowlist: `127.0.0.1`, `192.168.50.5`, `192.168.50.197`
- Keine Runtime-Policy-Änderungen in Tranche A

**MCP Client-ID Mapping (kritisch!):**
- MCP Adapter mappt jeden Desktop-Client auf eine stabile `client_id`
- `claude_desktop` für Claude Desktop Tool-Calls
- `chatgpt_desktop` für ChatGPT Desktop Tool-Calls
- Diese IDs müssen in `ops.visible_client_ids` enthalten sein, sonst erscheinen MCP-Pending nicht im UI

### 2.4 Approval-Mechanismus

**Entscheidung:** Approve/Reject in der UI (CLI bleibt Fallback)

- UI zeigt Pending Requests und erlaubt **Approve/Reject per Button**
- Access Service stellt dafür **Ops-API Endpoints** bereit (kein Policy-Editing)
- CLI (`access_admin`) bleibt als Fallback und Debug-Werkzeug

**Security-Regel:** Nur `gepetto_ui` darf approven/rejecten. Andere Clients (MCP, lokale LLMs) können Write-Requests erstellen, aber nicht finalisieren.

**Begründung:**
- Two-Phase-Commit bleibt echt (Request ≠ Approval Channel)
- Workflow ohne Brüche (keine Terminal-Wechsel)
- Pending aus UI + MCP laufen im Approval Panel zusammen

### 2.5 UI Runtime Config

**Entscheidung:** `Gepetto/ui/config.js` als Single Source für UI-Konfiguration

```javascript
window.GEPETTO_CONFIG = {
  clientId: "gepetto_ui",
  services: {
    access: { baseUrl: "http://192.168.50.5:8100" },
    router: { baseUrl: "http://192.168.50.197:8000" }
  }
  // Keine visibleClientIds hier! Filterung ist serverseitig.
};
```

**Architektur-Regel:** UI-Config enthält nur Verbindungsdaten. Alle Security-relevanten Filterungen (welche Clients sichtbar, wer darf approven) sind **serverseitig** in `service.yaml`.

**Known Limitation:** Neue Clients müssen in `service.yaml` (`ops.visible_client_ids`) hinzugefügt werden. Dynamischer Endpoint (`GET /ops/config`) für Tranche B geplant.

### 2.6 Correlation-ID Policy

- UI generiert pro User-Aktion eine `correlation_id` (UUID)
- UI sendet Header `X-Correlation-Id`
- Wenn Client keine ID liefert (z.B. MCP), erzeugt Access Service eine
- Alle Ops-Responses geben `correlation_id` zurück
- Audit Viewer kann nach Correlation-ID filtern

---

## 3. Work Packages

### WP-2.6.1-A: UI Migration + IST-Analyse

**Ziel:** Realität verstehen, bevor wir sie ändern.

#### Scope

1. **Move UI-Codebase**
   - Von: `D:\ai\spark\ui/`
   - Nach: `D:\ai\Gepetto\ui/`
   - Git: Neuer Ordner im Architecture Repo

2. **Lauffähigkeit sicherstellen**
   - UI startet ohne Spark-Deployment
   - Router-Kommunikation funktioniert (via Netzwerk)
   - Keine Funktionsänderungen

3. **IST-Dokumentation erstellen**
   ```
   Gepetto/ui/docs/IST-Analysis.md
   ```
   Inhalt:
   - Dateistruktur und Verantwortlichkeiten
   - Existierende Views/Panels
   - API-Aufrufe (Router Endpoints)
   - Hardcoded Annahmen (URLs, Pfade)
   - CSS/Styling-Struktur
   - Event-Handling-Patterns

#### Deliverables

- [ ] UI-Code in `Gepetto/ui/`
- [ ] UI erreichbar via `http://192.168.50.5:8100/ui/`
- [ ] Chat mit Spark-LLMs funktioniert
- [ ] `docs/IST-Analysis.md` vollständig

---

### WP-2.6.1-B: Service-Plugin-Architektur

**Ziel:** Modulare Basis für alle System Services.

#### Scope

1. **Shared API Client Layer**
   ```javascript
   // Gepetto/ui/js/services/api-client.js
   class GepettoApiClient {
     constructor(baseUrl, clientId)
     async request(method, path, body, options)
     // Einheitliches Error-Handling
     // Correlation-ID Tracking
     // Response-Normalisierung
   }
   ```

2. **Service Registry**
   ```javascript
   // Gepetto/ui/js/services/service-registry.js
   // URLs kommen aus config.js, KEINE Hardcodes!
   const services = {
     router: { 
       name: 'Router', 
       baseUrl: window.GEPETTO_CONFIG.services.router.baseUrl, 
       status: 'unknown' 
     },
     access: { 
       name: 'Access', 
       baseUrl: window.GEPETTO_CONFIG.services.access.baseUrl, 
       status: 'unknown' 
     }
   };
   ```

3. **Service Hub (Navigation)**
   ```
   ┌─────────────────────────────────────────────────────────┐
   │  [Chat]  [Workspace]  [Git*]  [Pending]  [Audit]  [⚙]  │
   ├─────────────────────────────────────────────────────────┤
   │                                                         │
   │                   Active Panel                          │
   │                                                         │
   └─────────────────────────────────────────────────────────┘
   * Git = Placeholder (disabled bis Phase 2.5)
   ```

4. **Shared Components**

   **Status Badge:**
   ```html
   <span class="service-status online|offline|pending">●</span>
   ```

   **Response Handler:**
   ```javascript
   // Mapping: API Response → UI State
   function handleServiceResponse(response) {
     switch(response.status) {
       case 'success': return showSuccess(response);
       case 'pending_confirmation': return showPending(response);
       case 'denied': return showWarning(response);
       case 'error': return showError(response);
     }
   }
   ```

5. **Panel Interface**
   ```javascript
   // Jedes Panel implementiert:
   class Panel {
     id;           // 'chat', 'workspace', 'pending', etc.
     title;        // Display name
     icon;         // Optional
     init();       // Called once on load
     activate();   // Called when panel becomes visible
     deactivate(); // Called when panel becomes hidden
     render();     // Returns HTML string or DOM element
   }
   ```

#### Deliverables

- [ ] `js/services/api-client.js` mit Error-Handling
- [ ] `js/services/service-registry.js` mit Health-Checks
- [ ] `js/ui/service-hub.js` mit Tab-Navigation
- [ ] `js/ui/components/status-badge.js`
- [ ] `js/ui/components/response-handler.js`
- [ ] Panel-Interface dokumentiert
- [ ] Chat-Panel als erstes Plugin migriert

---

### WP-2.6.1-C: Access Service Integration

**Ziel:** Vollständige Read/Write-Integration mit Governance und UI-Approvals.

#### Pending Model (Definition)

Ein Write/Append erzeugt im Access Service immer einen **Pending Confirmation Request** (Two-Phase-Commit):

1. Request wird angenommen und persistiert (Status: `pending_confirmation`)
2. Ausführung erfolgt erst nach Approve (oder Verwerfen nach Reject)

**Governance-Invariante:** Requesting Actor ≠ Approving Actor. 
- **Request:** Diverse Clients (UI, Router, MCP Desktops)
- **Approve:** Nur Clients in `ops.approve_client_ids` (Tranche A: nur `gepetto_ui`)

Technisch läuft beides über denselben HTTP Adapter, aber das Gate trennt die Rollen.

#### Scope

1. **Access Service Client**
   ```javascript
   // Gepetto/ui/js/services/access-client.js
   class AccessClient extends GepettoApiClient {
     constructor() {
       super(window.GEPETTO_CONFIG.services.access.baseUrl, 
             window.GEPETTO_CONFIG.clientId);
     }
     
     // Health & Config
     async health()
     async getWorkspaceConfig()
     
     // Read Operations
     async list(path, options)
     async readPreview(path, lines)
     async readTail(path, lines)
     async readRange(path, startLine, endLine)
     
     // Write Operations (always return pending)
     async write(path, content, reason)
     async append(path, content, reason)
     
     // Ops Operations (Approvals)
     async listPending(limit)
     async getPending(requestId)
     async approvePending(requestId)
     async rejectPending(requestId)
     async getAudit(limit, filters)
   }
   ```

2. **Workspace Panel**

   **Workspace Root Regel:**
   - UI fragt beim Start `GET /config/workspace` ab
   - Alle Browse/Read/Write-Operationen sind auf diesen Root beschränkt
   - **Keine freien Pfadeingaben außerhalb des Roots erlaubt**
   - Path-Traversal wird vom Access Service geblockt (Defense in Depth)

   **Layout:**
   ```
   ┌──────────────────┬────────────────────────────────────┐
   │ Folder Tree      │ File Viewer                        │
   │                  │                                    │
   │ 📁 workspace/    │ ┌──────────────────────────────┐   │
   │   📁 docs/       │ │ [Preview] [Tail] [Range]     │   │
   │   📄 Status.md   │ ├──────────────────────────────┤   │
   │   📄 readme.md   │ │                              │   │
   │                  │ │  File content here...        │   │
   │                  │ │                              │   │
   │                  │ └──────────────────────────────┘   │
   │                  │                                    │
   │                  │ [Append] [Write (Overwrite)]       │
   └──────────────────┴────────────────────────────────────┘
   ```

   **Write Guards:**
   - **Append = Default** (sicherer)
   - **Write = Confirmation Dialog** ("Datei existiert, wirklich überschreiben?")
   - **Reason = Pflichtfeld**

3. **Pending Center**

   **Layout:**
   ```
   ┌─────────────────────────────────────────────────────────┐
   │ Pending Requests                              [Refresh] │
   ├─────────────────────────────────────────────────────────┤
   │ ┌─────────────────────────────────────────────────────┐ │
   │ │ 🟡 REQ-abc123                    [Approve] [Reject] │ │
   │ │ Action: write                                       │ │
   │ │ Path: workspace/test.md                             │ │
   │ │ Client: claude_desktop                              │ │
   │ │ Reason: "Adding new section for Phase 2.6"          │ │
   │ │ Created: 2025-12-14 10:30:15                        │ │
   │ │ Correlation: 550e8400-e29b-41d4-a716-446655440000   │ │
   │ └─────────────────────────────────────────────────────┘ │
   │                                                         │
   │ CLI Fallback: python -m ... approve REQ-abc123          │
   └─────────────────────────────────────────────────────────┘
   ```

   **Filterung:** Server liefert nur Requests von Clients in `ops.visible_client_ids`. UI zeigt alles, was sie bekommt.

4. **Audit Viewer**

   **Layout:**
   ```
   ┌─────────────────────────────────────────────────────────┐
   │ Audit Log                                    [Refresh]  │
   ├─────────────────────────────────────────────────────────┤
   │ Filter: [All Actions ▼] [All Clients ▼] [Last 50 ▼]    │
   ├─────────────────────────────────────────────────────────┤
   │ Time       │ Client     │ Action │ Path      │ Result   │
   │────────────┼────────────┼────────┼───────────┼──────────│
   │ 10:30:15   │ claude_desktop │ write │ /test.md │ pending │
   │ 10:31:02   │ gepetto_ui │ approve│ REQ-abc123│ executed │
   │ 10:29:42   │ gepetto_ui │ read   │ /Status.md│ success  │
   └─────────────────────────────────────────────────────────┘
   ```

#### Access Service Erweiterungen (Ops Endpoints)

```yaml
# Ops Endpoints (Operator-Level, kein Policy-Editing)

GET /ops/pending:
  description: List pending requests (filtered by ops.visible_client_ids server-side)
  params:
    limit: int (default 50)
  response:
    - request_id: string
    - action: write|append
    - path: string
    - client_id: string
    - reason: string (optional)
    - created_at: datetime
    - expires_at: datetime (optional)
    - correlation_id: string

GET /ops/pending/{request_id}:
  description: Get details for one pending request
  response: (same fields as list item)

POST /ops/pending/{request_id}/approve:
  description: Approve and execute pending request
  auth: 
    - client_id in ops.approve_client_ids (z.B. gepetto_ui)
    - request.ip in http.allowed_ips
    - optional: ip_client_binding muss matchen (falls aktiv)
  response:
    - status: executed|error
    - request_id: string
    - correlation_id: string

POST /ops/pending/{request_id}/reject:
  description: Reject and cleanup pending request
  auth: 
    - client_id in ops.approve_client_ids
    - request.ip in http.allowed_ips
  response:
    - status: rejected|error
    - request_id: string
    - correlation_id: string

GET /ops/audit:
  description: Get recent audit log entries
  implementation: Liest aus bestehendem Audit Log (JSONL append-only)
  note: Tranche A = simple "last N" + filter, keine Query-Engine
  params:
    limit: int (default 50)
    action: string (optional)
    client_id: string (optional)
  response:
    - timestamp: datetime
    - client_id: string
    - client_ip: string (if HTTP)
    - action: string
    - path: string
    - result: string
    - correlation_id: string
    - request_id: string (if applicable)
```

#### Deliverables

- [ ] `js/services/access-client.js` mit Ops-Methoden
- [ ] Workspace Panel mit Folder Tree + File Viewer
- [ ] Read-Tools: Preview, Tail, Range
- [ ] Write-Tools: Write, Append (mit Guards)
- [ ] Pending Center mit Approve/Reject Buttons
- [ ] Audit Viewer Panel
- [ ] Access Service: `/ops/pending` Endpoints (list, get, approve, reject)
- [ ] Access Service: `/ops/audit` Endpoint
- [ ] Access Service: Approve-Gate (nur gepetto_ui)
- [ ] Integration Tests für Ops Endpoints

---

### WP-2.6.1-D: Chat Panel Refactoring

**Ziel:** Chat als Service-Plugin, nicht als Sonderfall.

#### Scope

1. **Router Client**
   ```javascript
   // Gepetto/ui/js/services/router-client.js
   class RouterClient extends GepettoApiClient {
     constructor() {
       super(window.GEPETTO_CONFIG.services.router.baseUrl, 
             window.GEPETTO_CONFIG.clientId);
     }
     
     async listModels()
     async chat(model, messages, options)
     async streamChat(model, messages, options, onChunk)
   }
   ```

2. **Chat Panel als Plugin**
   - Implementiert Panel-Interface
   - Nutzt RouterClient statt direkter fetch-Calls
   - Model-Selector aus Service Registry

3. **Bestehendes Feature-Set erhalten**
   - Engine-Auswahl
   - Token/Zeit-Anzeige
   - Copy-Button
   - Enter=Send, Shift+Enter=Newline

#### Deliverables

- [ ] `js/services/router-client.js`
- [ ] Chat Panel implementiert Panel-Interface
- [ ] Alle bestehenden Features funktionieren
- [ ] Code-Duplikation eliminiert

---

### WP-2.6.1-E: MCP Validation

**Ziel:** Claude Desktop greift per MCP auf Access Service zu, Pending Requests erscheinen im UI Approval Panel.

#### Scope

**F1: Claude Desktop MCP (Required)**

1. MCP Server Config für Access Service prüfen/aktualisieren
2. Tool-Call Tests:
   - Read: `list`, `read_preview` funktionieren
   - Write: `write`, `append` erzeugen Pending
3. End-to-End Validation:
   - Claude schreibt via MCP → Pending im UI → Approve im UI → Audit zeigt `executed`

**F2: ChatGPT Desktop MCP (Optional)**

- Analog zu Claude, falls Setup verfügbar
- Nicht blockierend für Tranche A Done

#### Deliverables

- [ ] Claude Desktop: MCP Access Tools funktionieren
- [ ] Claude Write → Pending erscheint im UI
- [ ] UI Approve → Claude Request wird executed
- [ ] Audit zeigt korrelierte Events
- [ ] (Optional) ChatGPT Desktop analog

---

### WP-2.6.1-F: Integration + Validation

**Ziel:** Alles funktioniert zusammen.

#### Acceptance Criteria

| # | Kriterium | Validierung |
|---|-----------|-------------|
| 1 | UI erreichbar via Access Service | `http://192.168.50.5:8100/ui/` |
| 2 | Service Hub zeigt alle Tabs | Visuell prüfen |
| 3 | Health-Status für Router + Access | Grüne Badges bei laufenden Services |
| 4 | Chat funktioniert | Nachricht an Qwen senden + Antwort |
| 5 | Workspace: List funktioniert | Ordnerstruktur navigierbar |
| 6 | Workspace: Read funktioniert | Datei anzeigen (Preview/Tail/Range) |
| 7 | Workspace: Write erzeugt Pending | Write-Request → 202 → Pending Center |
| 8 | Pending Center zeigt Request | Mit allen Details + Approve/Reject Buttons |
| 9 | UI Approve funktioniert | Request wird executed, Audit-Eintrag |
| 10 | UI Reject funktioniert | Request wird rejected, Audit-Eintrag |
| 11 | Audit zeigt Ereignisse | Write + Approve/Reject sichtbar |
| 12 | MCP Claude Read funktioniert | Preview einer Datei via Claude Tool |
| 13 | MCP Claude Write erzeugt Pending | Pending erscheint im UI |
| 14 | UI Approve wirkt auf MCP Pending | executed + Audit Entry |

#### Smoke Test

```bash
# 1. Access Service starten (inkl. UI serving)
cd D:\ai\Gepetto\services\access
python adapters/http_adapter.py

# 2. Browser öffnen
start http://192.168.50.5:8100/ui/

# 3. Checklist durcharbeiten (oben)

# 4. Claude Desktop: MCP Tool-Call testen
# (in Claude Desktop Chat)
```

#### Deliverables

- [ ] Alle 14 Acceptance Criteria bestanden
- [ ] Smoke Test dokumentiert
- [ ] Known Issues dokumentiert

---

## 4. Technische Spezifikationen

### 4.1 Dateistruktur (Ziel)

```
Gepetto/ui/
├── index.html              # Entry point
├── config.js               # Runtime config (URLs, clientId)
├── css/
│   ├── main.css            # Global styles
│   ├── service-hub.css     # Navigation
│   ├── panels/
│   │   ├── chat.css
│   │   ├── workspace.css
│   │   ├── pending.css
│   │   └── audit.css
│   └── components/
│       ├── status-badge.css
│       ├── folder-tree.css
│       └── file-viewer.css
├── js/
│   ├── main.js             # Bootstrap
│   ├── services/
│   │   ├── api-client.js   # Base client
│   │   ├── service-registry.js
│   │   ├── router-client.js
│   │   └── access-client.js
│   ├── ui/
│   │   ├── service-hub.js  # Tab navigation
│   │   └── components/
│   │       ├── status-badge.js
│   │       ├── response-handler.js
│   │       ├── folder-tree.js
│   │       └── file-viewer.js
│   └── panels/
│       ├── chat-panel.js
│       ├── workspace-panel.js
│       ├── pending-panel.js
│       ├── audit-panel.js
│       └── settings-panel.js
├── docs/
│   ├── IST-Analysis.md
│   └── Panel-Interface.md
└── README.md
```

### 4.2 Service Configuration (service.yaml Erweiterungen)

```yaml
# Gepetto/services/access/config/service.yaml

http:
  enabled: true
  host: "0.0.0.0"
  port: 8100
  allowed_ips:
    - "127.0.0.1"
    - "192.168.50.5"
    - "192.168.50.197"
  
  # UI Serving (Same-Origin)
  ui:
    enabled: true
    path: "D:/ai/Gepetto/ui"
  
  # Ops Endpoints (serverseitige Filterung!)
  ops:
    enabled: true
    # Welche Clients im Pending Center sichtbar sind
    visible_client_ids:
      - "gepetto_ui"
      - "claude_desktop"
      - "chatgpt_desktop"
    # Welche Clients approve/reject dürfen
    approve_client_ids:
      - "gepetto_ui"
```

**Architektur-Regel:** Alle Security-relevanten Filterungen sind serverseitig. UI zeigt, was der Service liefert.

### 4.3 Known Limitations (Tranche A)

| Limitation | Beschreibung | Geplante Lösung |
|------------|--------------|-----------------|
| Keine dynamische Config | UI kann `visible_client_ids` nicht zur Laufzeit abfragen | Tranche B: `GET /ops/config` Endpoint |
| Keine Payload Preview | Pending zeigt nur Metadaten, nicht den Content | Tranche C: Optional mit Redaction |
| Approve nur per client_id | Keine dedizierte Operator-Rolle, nur Gate per `gepetto_ui` | Tranche C: `operator` Client-Typ |
| Single-Origin | UI nur über Access Service erreichbar | Future: Separate Deployment-Option mit CORS |
| Config Restart nötig | Änderungen an `service.yaml` brauchen Service-Restart | Tranche C: Optional Hot-Reload |

---

## 5. Risiken und Mitigationen

| Risiko | Impact | Mitigation |
|--------|--------|------------|
| Access Service Ops Endpoints verzögern sich | Hoch | Endpoints sind minimal, können parallel zur UI entwickelt werden |
| UI-Komplexität unterschätzt | Mittel | IST-Analyse zuerst, dann inkrementell |
| StaticFiles Mount funktioniert nicht | Mittel | Fallback: separater HTTP Server (dann CORS konfigurieren) |
| MCP Config-Drift (Desktop App Updates) | Niedrig | Minimaler Smoke Test + Dokumentation |
| Approve-Gate zu restriktiv | Niedrig | Policy kann nachträglich erweitert werden |

---

## 6. Definition of Done (Tranche A)

- [ ] UI liegt in `Gepetto/ui/`
- [ ] UI wird von Access Service ausgeliefert (Same-Origin)
- [ ] Service-Plugin-Architektur etabliert (Service Hub, Shared API Client)
- [ ] Chat Panel funktioniert wie bisher
- [ ] Workspace Panel: List + Read + Write (pending) + Guards
- [ ] Pending Center mit **Approve/Reject Buttons** (nicht nur CLI)
- [ ] Audit Viewer zeigt Events mit Correlation-IDs
- [ ] Access Service: `/ops/pending` + `/ops/audit` + `approve/reject` Endpoints
- [ ] Approve-Gate: nur `gepetto_ui` darf finalisieren
- [ ] MCP Claude Desktop: Read + Write → Pending → UI Approve funktioniert
- [ ] Alle 14 Acceptance Criteria bestanden
- [ ] Dokumentation aktualisiert (Status.md)
- [ ] Git-Tag `v2.6.1`

---

## 7. Nicht in Scope (Tranche A)

| Feature | Geplant für |
|---------|-------------|
| External LLMs (OpenAI/Anthropic API) | Tranche B (2.6.2) |
| LLM-zu-LLM-Orchestration | Tranche C (2.6.3) |
| Per-Model Permission Scopes | Tranche C (2.6.3) |
| Runtime Policy-Änderungen via UI | Tranche C (2.6.3) |
| Sandbox-Pattern | Tranche C (2.6.3) |
| Git Service Integration | Nach Phase 2.5 |
| Payload Preview im Pending Center | Future (Security-Risiko) |
| ChatGPT Desktop MCP (optional) | Nice-to-have, nicht blockierend |
| Remote UI Access (separates Deployment) | Future |

---

## 8. Nächste Schritte

1. **Start WP-2.6.1-A** (UI Migration + IST-Analyse)
2. Iterativ durch die Work Packages
3. Nach Tranche A: Review und Planung Tranche B

---

## 9. Tranche B (2.6.2) Backlog

| Item | Beschreibung |
|------|--------------|
| **Dynamic Ops Config Endpoint** | `GET /ops/config` liefert `visible_client_ids`, `approve_client_ids` — UI braucht keine eigene Liste |
| **External LLM Relay** | Thin Relay Service für OpenAI/Anthropic API (API-Keys serverseitig, Audit) |
| **ChatGPT Desktop MCP** | Validation + Troubleshooting Guide (falls in Tranche A nicht geschafft) |
| **Cross-Origin Option** | UI kann auf separatem Host laufen (CORS-Config, Auth-Story) |

---

## 10. Tranche C (2.6.3) Backlog

| Item | Beschreibung |
|------|--------------|
| **Per-Model Permission Scopes** | Read/Write Zonen pro Modell konfigurierbar |
| **Operator Client-Typ** | Dedizierte Rolle für Approvals (stärker als client_id Gate) |
| **Sandbox-Pattern** | Modelle schreiben nur in `sandbox/<model_id>/`, Promotion als separater Akt |
| **LLM-zu-LLM Orchestration** | Explizite Adressierung (@model), Context-Routing via UI |
| **Payload Preview mit Redaction** | Pending Content anzeigen mit Size-Limit + Sensitive-Data-Redaction |
| **Config Hot-Reload** | Service-Config ohne Restart ändern (oder Watch-Mode für Dev) |

---

## 11. Appendix: Future Improvements (Phase 2.7+)

| Thema | Beschreibung |
|-------|--------------|
| Git UI Plugin (Full Integration) | Komplette Git-Operationen im UI (nach Phase 2.5 Git Service) |
| System Scan & Hardware Detection | Auto-Erkennung verfügbarer GPUs/Backends |
| Auto-Installer für Ollama | One-Click Setup für neue Systeme |
| Model Benchmarking | Performance-Vergleich verschiedener Modelle |
| User Onboarding & Distribution | Multi-User Setup, Subscription |

**Hinweis:** Git Service selbst ist Phase 2.5. Die UI-Integration nutzt die Plugin-Architektur aus 2.6.

---

**Version History:**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| v0.1.0 | 2025-12-14 | Claude | Initial draft |
| v0.2.0 | 2025-12-14 | Claude + ChatGPT + Mirko | Same-Origin, UI Approvals, Ops Endpoints, MCP Validation, Security-Gates |
| v0.2.1 | 2025-12-14 | Claude | Fixes: Service Registry aus Config, serverseitige Filterung, Tranche B/C Backlogs |
| v0.2.2 | 2025-12-14 | Claude | Fixes: MCP Client-ID Mapping, Auth explizit (IP+client_id), Actor≠Actor, Workspace Root Regel, Audit Log Quelle, Git UI Platzierung |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-14
