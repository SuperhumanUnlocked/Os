---
Header_Standard: "V1.4"
Title: "WP-2.4 – Access Service (Gepetto.Services.Access)"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Services.Access"
FilePath: "workspace/WP-2.4-Access-Service.md"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Defines the Access Service as central filesystem governance layer for Gepetto OS,
  including MCP and HTTP interfaces for LLM clients and local components.
DocID: "a1b2c3d4e5f6789012345678901234567890abcd"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
  - "pip:pyyaml@6.0.1"
  - "pip:fastmcp@2.14.0"
---

# WP-2.4 – Access Service

**Version:** 0.5.0  
**Date:** 2025-12-12  
**Status:** ✅ Approved for Implementation

---

## 0. Executive Summary

Der **Access Service** wird die zentrale Governance-Schicht für alle Dateizugriffe auf den konfigurierbaren Workspace (initial `D:\ai`). Statt direktem Filesystem-Zugriff kommunizieren alle Clients – externe KIs (ChatGPT, Claude via MCP) und Spark-LLMs (via HTTP) – ausschließlich mit diesem Service.

**Kernziele:**
- **Variabler Arbeitspfad** (konfigurierbar, später per UI-Ordnerauswahl)
- Pfad-basierte Zugriffskontrolle (Zonen statt Datei-Matrix)
- Drei Client-Typen: `external` (Cloud-KIs), `local_remote` (Spark-LLMs), `admin`
- Harte Output-Limits für externe KIs (Token-Kontext-Schutz)
- **Session-basierte Lesebestätigung** für externe KIs
- **Schreibbestätigung für alle** (bis Gepetto selbst QA übernehmen kann)
- Audit-Log von Anfang an

**Deployment-Architektur:**

```
WINDOWS (Workspace: D:\ai)                SPARK
┌─────────────────────┐                   ┌─────────────────────┐
│ Claude / ChatGPT    │                   │ Lokale LLMs         │
│ (MCP auf Windows)   │                   │ (Ollama auf Spark)  │
└──────────┬──────────┘                   └──────────┬──────────┘
           │ localhost                               │ HTTP/Netzwerk
           │                                         │
           ▼                                         ▼
┌─────────────────────────────────────────────────────────────────┐
│              Access Service (EIN Service auf Windows)           │
│  ┌─────────────┐                      ┌──────────────────────┐  │
│  │ MCP Adapter │                      │ HTTP Adapter         │  │
│  │ (localhost) │                      │ (0.0.0.0:8100)       │  │
│  └─────────────┘                      └──────────────────────┘  │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Config: workspace_root = D:\ai (variabel, UI-ready)     │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

**Einordnung in Roadmap:**

| Phase | Fokus |
|-------|-------|
| 2.3 | ✅ Local LLM UX (Complete) |
| **2.4** | **Access Service (dieses WP)** |
| 2.5 | Git System Service |
| **2.6** | **UI Refactoring (Move + Access Integration)** |
| 3 | Epoptis (nutzt Access-Audit) |

---

## 1. Goals & Non-Goals

### 1.1 Goals

| ID | Goal |
|----|------|
| G1 | Zentraler, kontrollierter Zugriff auf `D:\ai` für alle LLM-Clients |
| G2 | Zonen-basierte Policies (path_prefix), keine Datei-Level-Matrix |
| G3 | Client-Typen: `local` (Router, Worker) vs `external` (ChatGPT, Claude) |
| G4 | Output-Limits für externe KIs (`max_lines`, `max_bytes`) |
| G5 | Bestätigungslogik für Schreibzugriffe (Confirmation Queue) |
| G6 | MCP-Schnittstelle für ChatGPT/Claude |
| G7 | HTTP-Schnittstelle für Router/lokale Dienste |
| G8 | Audit-Log aller Zugriffe |

### 1.2 Non-Goals (explizit ausgeschlossen)

| ID | Non-Goal | Grund |
|----|----------|-------|
| NG1 | Git-Integration | → Phase 2.5 (eigener Service) |
| NG2 | Epoptis-Anbindung | → Phase 3 |
| NG3 | Header-Parsing / DocType-basierte Writes | → Future Improvement |
| NG4 | Remote-Zugriff / Token-Auth | → Future Improvement |
| NG5 | Rate Limits | → Future Improvement |
| NG6 | TUI/GUI für Confirmations | → Future Improvement (CLI reicht für v1) |
| NG7 | Summary-Mode via lokale LLMs | → Future Improvement |

---

## 2. Architecture Overview

### 2.1 Component Identity

- **Component Name:** `Gepetto.Services.Access`
- **System:** Gepetto
- **Layer:** Infrastructure
- **C4 Level:** Component

### 2.2 Directory Structure

```
D:\ai\Gepetto\services\access\
├── access_service.py          # Hauptmodul, Request-Dispatch
├── policy_engine.py           # Policy-Auswertung
├── confirmation_hub.py        # Pending-Queue Management
├── session_manager.py         # Session-Tracking für externe Clients (NEU)
├── adapters/
│   ├── mcp_adapter.py         # MCP Server für ChatGPT/Claude
│   └── http_adapter.py        # REST API für Spark-LLMs
├── config/
│   ├── service.yaml           # Service-Konfiguration (workspace_root, ports) (NEU)
│   ├── clients.yaml           # Client-Definitionen
│   └── zones.yaml             # Zonen-Definitionen
├── data/
│   ├── access_log.jsonl       # Audit Log
│   ├── pending_queue.jsonl    # Pending Confirmations
│   └── sessions.json          # Aktive Sessions (NEU)
└── README.md
```

### 2.3 Module Responsibilities

| Modul | Verantwortung |
|-------|---------------|
| `access_service.py` | Request-Dispatch, Logging, Fehlerbehandlung, Config-Loading |
| `policy_engine.py` | Evaluiert `(client_id, action, path)` → `allow/deny/require_confirmation` |
| `confirmation_hub.py` | Verwaltet Pending-Queue, Approve/Reject-Logik |
| `session_manager.py` | Trackt aktive Sessions, Session-Confirm-Logik |
| `mcp_adapter.py` | MCP Server mit `access_*` Tools (localhost) |
| `http_adapter.py` | FastAPI REST Endpoints (Netzwerk für Spark) |

### 2.4 Service Configuration (NEU)

```yaml
# Gepetto/services/access/config/service.yaml

service:
  name: "Gepetto Access Service"
  version: "0.1.0"            # Matches spec version, will be 1.0.0 after ACCESS-4 complete

workspace:
  root: "D:\\ai"              # Variabler Arbeitspfad (UI kann das später ändern)
  allowed_roots:              # Whitelist für UI-Auswahl (Phase 2.6 ready)
    - "D:\\ai"
    - "D:\\ai\\Gepetto"
    - "D:\\ai\\spark"
  # Relative Pfade in zones.yaml beziehen sich auf diesen Root

http:
  host: "0.0.0.0"             # Erreichbar für Spark
  port: 8100
  allowed_ips:                # IP-Whitelist für Spark-LLMs
    - "127.0.0.1"
    - "192.168.1.100"         # Spark-IP (anpassen!)

mcp:
  enabled: true
  # MCP läuft immer auf localhost, keine extra Config nötig

sessions:
  timeout_minutes: 240        # 4h Inaktivität = Session Ende
  
confirmations:
  default_timeout_minutes: 60 # Pending Requests verfallen nach 60 Min
```

### 2.5 Data Flow

```
┌─────────────────┐     ┌─────────────────┐
│  Claude/ChatGPT │     │  Gepetto Router │
│   (MCP Client)  │     │  (HTTP Client)  │
└────────┬────────┘     └────────┬────────┘
         │                       │
         ▼                       ▼
┌─────────────────────────────────────────┐
│           Access Service                │
│  ┌─────────────┐  ┌──────────────────┐  │
│  │ MCP Adapter │  │  HTTP Adapter    │  │
│  └──────┬──────┘  └────────┬─────────┘  │
│         └─────────┬────────┘            │
│                   ▼                     │
│         ┌─────────────────┐             │
│         │  Policy Engine  │             │
│         └────────┬────────┘             │
│                  │                      │
│    ┌─────────────┼─────────────┐        │
│    ▼             ▼             ▼        │
│ [allow]    [deny]    [require_conf]     │
│    │                       │            │
│    ▼                       ▼            │
│ Execute FS Op      Confirmation Hub     │
│    │                       │            │
│    └───────────┬───────────┘            │
│                ▼                        │
│          Audit Log                      │
└─────────────────────────────────────────┘
```

---

## 3. Policy Model

### 3.1 clients.yaml

Definiert Client-Profile mit Typ, Limits und Confirmation-Policies.

```yaml
# Gepetto/services/access/config/clients.yaml

clients:
  # === External Clients (Cloud LLMs) ===
  
  claude_desktop:
    type: external
    description: "Claude via MCP (Anthropic)"
    limits:
      max_lines: 150          # Primäres Limit für Text
      max_bytes: 15000        # Hard Ceiling
      allow_full_file: false
    confirmation:
      read: auto              # Reads ohne Bestätigung (aber mit Limits)
      write: always           # Writes immer bestätigen
      append: always
    
  chatgpt_desktop:
    type: external
    description: "ChatGPT via MCP (OpenAI)"
    limits:
      max_lines: 180
      max_bytes: 20000
      allow_full_file: false
    confirmation:
      read: auto
      write: always
      append: always

  # === Local Clients ===
  
  gepetto_router:
    type: local
    description: "Gepetto Router auf Spark"
    limits:
      max_lines: 0            # 0 = kein Limit
      max_bytes: 0
      allow_full_file: true
    confirmation:
      read: auto
      write: require          # Writes bestätigen
      append: auto
    
  local_worker:
    type: local
    description: "Lokale Worker/LLMs"
    limits:
      max_lines: 0
      max_bytes: 0
      allow_full_file: true
    confirmation:
      read: auto
      write: require
      append: auto

  access_admin:
    type: local
    description: "Admin CLI Tool"
    limits:
      max_lines: 0
      max_bytes: 0
      allow_full_file: true
    confirmation:
      read: auto
      write: auto             # Admin darf alles
      append: auto
```

**Confirmation-Werte:**
- `auto` – Operation wird direkt ausgeführt
- `always` – Immer Bestätigung erforderlich
- `require` – Bestätigung für bestimmte Zonen (siehe zones.yaml)
- `never` – Operation wird verweigert (deny)

### 3.3 zones.yaml

Definiert Pfad-basierte Zonen. Pfade sind **relativ zum workspace_root** aus `service.yaml`.

```yaml
# Gepetto/services/access/config/zones.yaml

zones:
  # === Workspace (Specs, Status, Docs) ===
  
  - name: workspace_status
    path_prefix: "workspace/Status.md"
    description: "System status file - critical, high protection"
    priority: 100
    fallback_on_service_down: deny
    policies:
      external:
        read: allow           # Nach Session-Confirm lesbar
        write: deny           # Niemand außer Admin schreibt Status direkt
        append: deny
      local_remote:
        read: allow
        write: deny
        append: deny

  - name: workspace_logs
    path_prefix: "workspace/LOG.md"
    description: "Session log - append only"
    priority: 90
    fallback_on_service_down: allow_read_only
    policies:
      external:
        read: allow
        write: deny
        append: require_confirmation
      local_remote:
        read: allow
        write: deny
        append: require_confirmation

  - name: workspace_specs
    path_prefix: "workspace/"
    description: "Specifications and documentation"
    priority: 50
    fallback_on_service_down: allow_read_only
    policies:
      external:
        read: allow
        write: require_confirmation
        append: require_confirmation
      local_remote:
        read: allow
        write: require_confirmation
        append: require_confirmation

  # === Spark Code ===
  
  - name: spark_code
    path_prefix: "spark/router/app/"
    description: "Production router code - highly protected"
    priority: 100
    fallback_on_service_down: deny
    policies:
      external:
        read: allow           # Code-Review erlaubt
        write: deny           # Externe dürfen NIEMALS Code schreiben
        append: deny
      local_remote:
        read: allow
        write: require_confirmation  # Spark-LLMs mit Bestätigung
        append: deny

  - name: spark_ui
    path_prefix: "spark/ui/"
    description: "UI files - DEPRECATED nach Phase 2.6 (Move zu Gepetto/ui/)"
    priority: 90
    fallback_on_service_down: deny
    policies:
      external:
        read: allow
        write: deny
        append: deny
      local_remote:
        read: allow
        write: require_confirmation
        append: deny

  # === Gepetto UI (Phase 2.6 ready) ===
  
  - name: gepetto_ui
    path_prefix: "Gepetto/ui/"
    description: "Gepetto UI Dashboard (nach Phase 2.6 Move)"
    priority: 90
    fallback_on_service_down: deny
    policies:
      external:
        read: allow           # Code-Review erlaubt
        write: deny           # Externe dürfen UI-Code nicht ändern
        append: deny
      local_remote:
        read: allow
        write: require_confirmation
        append: deny

  # === Gepetto Services ===
  
  - name: access_service_config
    path_prefix: "Gepetto/services/access/config/"
    description: "Access Service configuration - admin only"
    priority: 100
    fallback_on_service_down: deny
    policies:
      external:
        read: deny            # Externe sehen Config NICHT
        write: deny
        append: deny
      local_remote:
        read: deny            # Auch Spark-LLMs nicht
        write: deny
        append: deny

  - name: access_service_data
    path_prefix: "Gepetto/services/access/data/"
    description: "Access Service runtime data"
    priority: 100
    fallback_on_service_down: deny
    policies:
      external:
        read: deny
        write: deny
        append: deny
      local_remote:
        read: deny
        write: deny
        append: deny

  # === Default (Catch-All) ===
  
  - name: default
    path_prefix: ""
    description: "Default policy for unlisted paths"
    priority: 0
    fallback_on_service_down: deny
    policies:
      external:
        read: require_confirmation  # Unbekannte Pfade = vorsichtig
        write: deny
        append: deny
      local_remote:
        read: allow
        write: require_confirmation
        append: require_confirmation
```

### 3.4 Session-Management (NEU)

Externe Clients (Claude, ChatGPT) nutzen **Session-basierte Lesebestätigung**.

#### Session-Lifecycle

```
1. Claude startet, ruft access_read_preview("workspace/Status.md")
2. Session Manager: "Keine aktive Session für claude_desktop"
3. Response: { "status": "session_required", "session_id": "sess_abc123" }
4. Pending in access_admin: "claude_desktop möchte Lese-Session starten"
5. Admin: approve sess_abc123
6. Session aktiv für claude_desktop (4h Timeout)
7. Alle weiteren Reads → automatisch OK (mit Limits)
8. Nach 4h Inaktivität → Session endet
9. Nächster Read → wieder Session-Bestätigung nötig
```

#### Session-Daten (`data/sessions.json`)

```json
{
  "sessions": [
    {
      "session_id": "sess_abc123",
      "client_id": "claude_desktop",
      "started_at": "2025-12-11T14:00:00Z",
      "last_activity": "2025-12-11T15:30:00Z",
      "expires_at": "2025-12-11T19:30:00Z",
      "status": "active"
    }
  ]
}
```

#### Session-Scope

- Session gilt für **alle lesbaren Zonen** (keine Pfad-Einschränkung)
- Schreibzugriffe sind **unabhängig von Session** – immer einzeln bestätigen
- Session-Timeout ist konfigurierbar in `service.yaml`

**V1-Vereinfachung:** In v1 gilt eine Lesesession global für alle lesbaren Zonen. Pfad- oder Scope-Einschränkungen sind bewusst Teil von Future Improvements (Session Context, FI-1).

### 3.5 Policy Resolution

1. Client-ID → Client-Typ ermitteln (`external`, `local_remote`, `admin`)
2. Für `external` + `read`: Session-Check
   - Keine Session → `session_required`
   - Session aktiv → weiter zu Schritt 3
3. Pfad gegen Zonen matchen (longest prefix match, höchste priority)
4. Zone-Policy für Client-Typ + Action abrufen
5. Kombination mit Client-Confirmation-Policy:
   - `client.confirmation.write: always` überschreibt `zone.write: allow`
6. Finale Entscheidung: `allow`, `deny`, `require_confirmation`, `session_required`

**Wichtig:** `external.read: allow` in einer Zone bedeutet **nicht** freien Zugriff. Die Session-Prüfung erfolgt **vor** der Zone-Evaluation. Ein externer Client braucht immer zuerst eine aktive Session, bevor Zone-Policies greifen.

### 3.6 Fallback Behavior

Wenn Access Service nicht erreichbar ist:

| `fallback_on_service_down` | Verhalten |
|----------------------------|-----------|
| `deny` | Alle Operationen verweigert |
| `allow_read_only` | Reads erlaubt, Writes verweigert |
| `allow` | Alle Operationen erlaubt (nur für unkritische Zonen) |

---

## 4. Interfaces

### 4.1 MCP Interface (für ChatGPT & Claude)

Läuft auf **localhost** – nur für externe Cloud-KIs auf dem Windows-Rechner.

#### 4.1.1 Tool Definitions

| Tool | Parameter | Beschreibung |
|------|-----------|--------------|
| `access_list` | `path: str` | Verzeichnisinhalt auflisten |
| `access_read_preview` | `path: str, lines: int = 80` | Erste N Zeilen lesen |
| `access_read_tail` | `path: str, lines: int = 80` | Letzte N Zeilen lesen |
| `access_read_range` | `path: str, start: int, end: int` | Zeilenbereich lesen |
| `access_write` | `path: str, content: str` | Datei überschreiben |
| `access_append` | `path: str, content: str` | An Datei anhängen |

#### 4.1.2 Response Format

**Erfolgreiche Read-Response:**
```json
{
  "status": "success",
  "path": "workspace/Status.md",
  "content": "# Gepetto OS – Status Overview\n...",
  "lines_returned": 80,
  "total_lines": 156,
  "truncated": true,
  "truncation_marker": "[... 76 more lines, use access_read_range for continuation]"
}
```

**Session Required (nur für externe Clients):**
```json
{
  "status": "session_required",
  "session_id": "sess_abc123",
  "message": "Lese-Session erforderlich. Warte auf Bestätigung via access_admin.",
  "client_id": "claude_desktop"
}
```

**Pending Confirmation (für Writes):**
```json
{
  "status": "pending_confirmation",
  "request_id": "req_abc123",
  "message": "Write operation requires confirmation. Use access_admin to approve.",
  "path": "workspace/WP-2.4-Access-Service.md",
  "action": "write"
}
```

**Denied:**
```json
{
  "status": "denied",
  "reason": "External clients cannot write to spark/router/app/",
  "path": "spark/router/app/main.py",
  "action": "write"
}
```

#### 4.1.3 MCP Server Configuration

```json
{
  "mcpServers": {
    "gepetto-access": {
      "command": "python",
      "args": ["D:/ai/Gepetto/services/access/adapters/mcp_adapter.py"],
      "env": {
        "ACCESS_CLIENT_ID": "claude_desktop"
      }
    }
  }
}
```

### 4.2 HTTP Interface (für Spark-LLMs)

Läuft auf **0.0.0.0:8100** – erreichbar für Spark-LLMs über Netzwerk.

**Security:** IP-Whitelist in `service.yaml` (nur Spark-IP erlaubt).

#### 4.2.1 Endpoints

| Method | Endpoint | Body | Beschreibung |
|--------|----------|------|--------------|
| POST | `/fs/read` | `{client_id, path, mode, lines}` | Datei lesen |
| POST | `/fs/write` | `{client_id, path, content}` | Datei schreiben |
| POST | `/fs/append` | `{client_id, path, content}` | An Datei anhängen |
| GET | `/fs/list` | `?path=...&client_id=...` | Verzeichnis listen |
| GET | `/health` | - | Health Check |
| GET | `/config/workspace` | - | Aktuellen workspace_root abfragen (UI-ready) |
| PUT | `/config/workspace` | `{root: "D:\\newpath"}` | workspace_root ändern (Admin only, prüft gegen allowed_roots) |

#### 4.2.2 Request/Response Examples

**Read Request (von Spark-LLM):**
```http
POST /fs/read HTTP/1.1
Host: 192.168.1.50:8100
Content-Type: application/json

{
  "client_id": "spark_llm",
  "path": "workspace/Status.md",
  "mode": "full"
}
```

**Read Response (Success) – Keine Limits für local_remote:**
```json
{
  "status": "success",
  "content": "# Gepetto OS – Status Overview\n... [kompletter Inhalt] ...",
  "metadata": {
    "lines_returned": 156,
    "total_lines": 156,
    "truncated": false
  }
}
```

**Write Request (von Spark-LLM):**
```http
POST /fs/write HTTP/1.1
Host: 192.168.1.50:8100
Content-Type: application/json

{
  "client_id": "spark_llm",
  "path": "workspace/test.md",
  "content": "# Test\nInhalt von Spark-LLM"
}
```

**Write Response (Pending) – Auch Spark-LLMs brauchen Write-Bestätigung:**
```json
{
  "status": "pending_confirmation",
  "request_id": "req_xyz789",
  "message": "Write requires confirmation",
  "expires_at": "2025-12-11T15:30:00Z"
}
```

#### 4.2.3 IP-Whitelist Enforcement

```python
# Pseudocode in http_adapter.py
@app.middleware("http")
async def check_ip_whitelist(request, call_next):
    client_ip = request.client.host
    allowed = config.http.allowed_ips
    if client_ip not in allowed:
        return JSONResponse(
            status_code=403,
            content={"status": "denied", "reason": f"IP {client_ip} not whitelisted"}
        )
    return await call_next(request)
```

#### 4.2.4 Admin Endpoints (Phase 2.6 ready)

Diese Endpoints werden für die UI-Integration in Phase 2.6 benötigt. **Nicht Teil des 2.4 DoD**, aber hier spezifiziert für Vollständigkeit.

| Method | Endpoint | Beschreibung | Phase |
|--------|----------|--------------|-------|
| GET | `/admin/sessions` | Aktive Sessions auflisten | 2.6 |
| POST | `/admin/sessions/{id}/approve` | Session genehmigen | 2.6 |
| POST | `/admin/sessions/{id}/end` | Session beenden | 2.6 |
| GET | `/admin/pending` | Pending Requests auflisten | 2.6 |
| POST | `/admin/pending/{id}/approve` | Request genehmigen | 2.6 |
| POST | `/admin/pending/{id}/reject` | Request ablehnen | 2.6 |

**Hinweis:** In Phase 2.4 erfolgt Session/Pending-Management ausschließlich über `access_admin.py` CLI. Die HTTP Admin Endpoints sind die Grundlage für UI-Buttons in Phase 2.6.

---

## 5. Confirmation Flow

### 5.1 Pending Queue Structure

```jsonl
{"request_id": "req_abc123", "client_id": "claude_desktop", "action": "write", "path": "workspace/WP-2.4.md", "content_preview": "# WP-2.4...", "content_hash": "sha256:...", "created_at": "2025-12-11T14:00:00Z", "expires_at": "2025-12-11T15:00:00Z", "status": "pending"}
{"request_id": "req_def456", "client_id": "gepetto_router", "action": "append", "path": "workspace/LOG.md", "content_preview": "## Session 2025-12-11...", "content_hash": "sha256:...", "created_at": "2025-12-11T14:05:00Z", "expires_at": "2025-12-11T15:05:00Z", "status": "pending"}
```

### 5.2 Admin CLI (`access_admin.py`)

```bash
# Pending Requests anzeigen
python access_admin.py list

# Output:
# ID           | Client          | Action | Path                    | Age
# -------------|-----------------|--------|-------------------------|--------
# req_abc123   | claude_desktop  | write  | workspace/WP-2.4.md     | 5m ago
# req_def456   | gepetto_router  | append | workspace/LOG.md        | 2m ago

# Details anzeigen (inkl. Diff bei write)
python access_admin.py show req_abc123

# Genehmigen
python access_admin.py approve req_abc123

# Ablehnen
python access_admin.py reject req_abc123 --reason "Not approved"

# Alle pending für einen Client ablehnen
python access_admin.py reject-all --client claude_desktop
```

### 5.3 Timeout Handling

- Default Timeout: 60 Minuten
- Nach Timeout: Request wird automatisch `rejected`
- Configurable in `clients.yaml`:

```yaml
clients:
  claude_desktop:
    confirmation:
      timeout_minutes: 60
```

---

## 6. Audit Log

### 6.1 Log Format

```jsonl
{"timestamp": "2025-12-11T14:00:00.123Z", "client_id": "claude_desktop", "action": "read_preview", "path": "workspace/Status.md", "result": "success", "lines_returned": 80, "duration_ms": 12}
{"timestamp": "2025-12-11T14:00:05.456Z", "client_id": "claude_desktop", "action": "write", "path": "workspace/WP-2.4.md", "result": "pending", "request_id": "req_abc123"}
{"timestamp": "2025-12-11T14:05:00.789Z", "client_id": "access_admin", "action": "approve", "request_id": "req_abc123", "result": "success"}
{"timestamp": "2025-12-11T14:05:01.000Z", "client_id": "claude_desktop", "action": "write", "path": "workspace/WP-2.4.md", "result": "executed", "request_id": "req_abc123", "bytes_written": 4567}
```

### 6.2 Log Retention

- V1: Keine automatische Rotation (manuell oder via Future Improvement)
- Future: Log-Rotation nach Größe oder Alter

---

## 7. Work Packages

### WP ACCESS-1: Core, Policy Engine & Session Manager

**Scope:** Grundgerüst des Services mit Policy-Evaluation und Session-Management

**Deliverables:**
- `access_service.py` – Request-Dispatch, Config-Loading, Basis-Logging
- `policy_engine.py` – Policy-Auswertung für drei Client-Typen
- `session_manager.py` – Session-Tracking für externe Clients
- `config/service.yaml` v1 (inkl. variabler workspace_root)
- `config/clients.yaml` v1
- `config/zones.yaml` v1
- Unit Tests für Policy Engine und Session Manager

**Definition of Done:**
- [ ] Service startet ohne Fehler
- [ ] `workspace_root` aus `service.yaml` wird korrekt geladen
- [ ] `policy_engine.evaluate(client_id, action, path)` liefert korrektes Ergebnis
- [ ] `session_manager` kann Sessions erstellen, prüfen, timeout
- [ ] Unit Tests:
  - `claude_desktop` + `read` ohne Session → `session_required`
  - `claude_desktop` + `read` mit Session → Policy-Check
  - `spark_llm` + `read` → `allow` (keine Session nötig)
  - `spark_llm` + `write` → `require_confirmation`

**Estimated Effort:** 2 Sessions

---

### WP ACCESS-2: MCP Adapter

**Scope:** MCP Server für externe KIs (Claude, ChatGPT)

**Deliverables:**
- `adapters/mcp_adapter.py`
- Tool-Definitionen: `access_list`, `access_read_preview`, `access_read_tail`, `access_read_range`
- MCP Config Template für Claude Desktop
- Session-Flow Integration

**Definition of Done:**
- [ ] MCP Server startet und registriert Tools
- [ ] Erster Aufruf von Claude → `session_required`
- [ ] Nach Session-Approve: `access_read_preview("workspace/Status.md", lines=50)` funktioniert
- [ ] Response enthält max 50 Zeilen (Limit enforced)
- [ ] Bei längerer Datei: Truncation-Marker in Response
- [ ] `data/access_log.jsonl` enthält Einträge

**Smoke Test:**
```
1. Access Service + MCP Adapter starten
2. Claude: access_read_preview("workspace/Status.md", lines=50)
3. Response: status=session_required
4. Terminal: python access_admin.py approve <session_id>
5. Claude: access_read_preview("workspace/Status.md", lines=50)
6. Verify: Response ≤ 50 Zeilen
7. Verify: Log-Eintrag in access_log.jsonl
```

**Estimated Effort:** 2 Sessions

**Dependencies:** ACCESS-1

---

### WP ACCESS-3: Confirmation Flow

**Scope:** Pending-Queue und Admin CLI

**Deliverables:**
- `confirmation_hub.py`
- `data/pending_queue.jsonl` Struktur
- `access_admin.py` CLI mit: `list`, `show`, `approve`, `reject`, `sessions`
- Write-Tools in MCP Adapter: `access_write`, `access_append`

**Definition of Done:**
- [ ] `access_write` von `claude_desktop` erzeugt Pending-Request
- [ ] `access_write` von `spark_llm` erzeugt ebenfalls Pending-Request
- [ ] Request erscheint in `pending_queue.jsonl`
- [ ] `access_admin.py list` zeigt Pending-Requests
- [ ] `access_admin.py sessions` zeigt aktive Sessions
- [ ] `access_admin.py approve <id>` führt Operation aus
- [ ] `access_admin.py reject <id>` verwirft Operation
- [ ] Timeout nach 60 Min → automatisch rejected

**Smoke Test:**
```
1. Claude: access_write("workspace/test.md", "# Test")
2. Response: status=pending_confirmation, request_id=...
3. Terminal: python access_admin.py list
4. Verify: Request sichtbar
5. Terminal: python access_admin.py approve <id>
6. Verify: Datei workspace/test.md existiert
7. Cleanup: Datei löschen
```

**Estimated Effort:** 2 Sessions

**Dependencies:** ACCESS-1, ACCESS-2

---

### WP ACCESS-4: HTTP Adapter & Spark-Integration

**Scope:** REST API für Spark-LLMs

**Deliverables:**
- `adapters/http_adapter.py` (FastAPI)
- Endpoints: `/fs/read`, `/fs/write`, `/fs/append`, `/fs/list`, `/health`
- Config-Endpoints: `/config/workspace` (GET/PUT) für UI-Readiness
- IP-Whitelist Enforcement
- Smoke Test von Spark aus

**Definition of Done:**
- [ ] HTTP Server startet auf 0.0.0.0:8100
- [ ] IP-Whitelist blockt unbekannte IPs
- [ ] `POST /fs/read` mit `spark_llm` von Spark-IP funktioniert
- [ ] Reads sind sofort erlaubt (keine Session nötig)
- [ ] Writes erzeugen Pending-Request
- [ ] `GET /config/workspace` liefert aktuellen workspace_root
- [ ] `PUT /config/workspace` (mit admin client_id) kann Root ändern

**Smoke Test (von Spark aus):**
```bash
# Auf Spark
curl -X POST http://<windows-ip>:8100/fs/read \
  -H "Content-Type: application/json" \
  -d '{"client_id": "spark_llm", "path": "workspace/Status.md", "mode": "full"}'

# Verify: JSON Response mit komplettem Content
# Verify: Kein Limit (local_remote hat keine Limits)
```

**Estimated Effort:** 2 Sessions

**Dependencies:** ACCESS-1, ACCESS-3

---

## 8. Future Improvements

| ID | Feature | Phase | Beschreibung |
|----|---------|-------|--------------|
| FI-1 | Session Context | 2.4a+ | Temporäre Auto-Allow für aktive WPs |
| FI-2 | Rate Limits | 3+ | `reads_per_minute`, `writes_per_minute` pro Client |
| FI-3 | TUI Confirmation | 3+ | Permanent laufendes TUI statt CLI |
| FI-4 | Desktop Notifications | 3+ | Toast bei Pending Requests |
| FI-5 | DocType-Aware Writes | 3+ | Header-Parsing für feinere Policies |
| FI-6 | Token-based Auth | 3+ | API Keys für Remote-Clients |
| FI-7 | Summary Mode | 3+ | Lokale LLMs summarisieren große Files |
| FI-8 | Log Rotation | 3+ | Automatische Rotation nach Größe/Alter |
| FI-9 | HTTP Admin Endpoints | **2.6** | UI-Integration für Session/Pending Management |

### Phase 2.6 Vorbereitung (bereits in v0.4.0 eingebaut)

Diese Features sind **bereits jetzt vorbereitet**, werden aber erst in Phase 2.6 aktiviert:

| Feature | Vorbereitung in 2.4 | Aktivierung in 2.6 |
|---------|--------------------|--------------------|
| UI als Admin-Client | `gepetto_ui` Client in clients.yaml | UI nutzt Access Service API |
| Workspace-Auswahl | `allowed_roots` in service.yaml | UI-Ordnerauswahl-Dialog |
| UI-Zone | `gepetto_ui` Zone in zones.yaml | Nach UI-Move zu `Gepetto/ui/` |
| Session-Management via UI | HTTP Admin Endpoints | UI-Buttons statt CLI |
| Pending-Requests via UI | HTTP Admin Endpoints | UI-Dashboard mit Approve/Reject |

### FI-1 Detail: Session Context

```yaml
# Temporär aktivierbar via access_admin
active_session:
  name: "WP-2.4 Access Service"
  client: claude_desktop
  auto_allow_paths:
    - "workspace/WP-2.4*"
    - "Gepetto/services/access/*"
  expires: "2025-12-12T00:00:00Z"
```

Reduziert Confirmation-Spam während fokussierter Arbeit.

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Access Service = SPOF | Alle FS-Operationen blockiert | `fallback_on_service_down` Policies |
| Fehlkonfiguration Zonen | Unbeabsichtigte Zugriffe | Strikte Defaults (`deny` für Code) |
| MCP-Kontext-Explosion | Claude-Session unbrauchbar | Harte `max_lines`/`max_bytes` Limits |
| Pending-Queue wächst | Unbearbeitete Requests | 60-Min Timeout + CLI Übersicht |
| Log-Datei wächst unbegrenzt | Disk Space | Future: Log Rotation |

---

## 10. Security Considerations

### 10.1 V1 Security Model

| Aspekt | Implementierung |
|--------|-----------------|
| **MCP (Claude/ChatGPT)** | Nur localhost, keine externe Erreichbarkeit |
| **HTTP (Spark-LLMs)** | IP-Whitelist in `service.yaml` |
| **Client-IDs** | Trusted (keine Authentifizierung in v1) |
| **Session-Confirm** | Verhindert unbemerktes Lesen durch externe KIs |
| **Write-Confirm** | ALLE Writes brauchen manuelle Bestätigung |

### 10.2 Risiko-Akzeptanz (v1)

**Grundannahme:** Dieses Sicherheitsmodell geht von einem **privaten, kontrollierten Netzwerk** aus. Der Access Service ist nicht für den Einsatz in öffentlichen oder geteilten Netzwerken konzipiert.

| Risiko | Mitigation | Akzeptanz |
|--------|------------|-----------|
| Spark-LLM könnte client_id fälschen | IP-Whitelist + nur Spark-IP erlaubt | Für Single-User-Setup akzeptabel |
| Netzwerk-Sniffing | Privates Netzwerk vorausgesetzt | Akzeptabel für Home-Setup |
| Service-Ausfall | Fallback-Policies pro Zone | Akzeptabel |

### 10.3 Future Security (Phase 3+)

```yaml
# Zukünftige Erweiterung in clients.yaml
clients:
  spark_llm:
    auth:
      type: api_key
      key_env: "ACCESS_SPARK_KEY"
      
  remote_client:
    auth:
      type: hmac
      key_env: "ACCESS_REMOTE_KEY"
```

---

## 11. Open Questions (TBD)

| ID | Question | Decision Needed By | Recommendation |
|----|----------|-------------------|----------------|
| TBD-1 | Log-Format: JSONL oder SQLite? | ACCESS-1 Start | **JSONL** (einfacher, jq-queryable) |
| TBD-2 | Session-Timeout: 4h oder konfigurierbar? | ACCESS-1 Start | **Konfigurierbar** in service.yaml |
| TBD-3 | Spark-IP: Statisch oder Discovery? | ACCESS-4 Start | **Statisch** in service.yaml für v1 |

---

## 12. Deployment & Operations

### 12.1 Service starten

```powershell
# Auf Windows
cd D:\ai\Gepetto\services\access
python access_service.py

# Output:
# Access Service v1.0.0 starting...
# Workspace root: D:\ai
# MCP Adapter: localhost (stdio)
# HTTP Adapter: 0.0.0.0:8100
# Allowed IPs: ['127.0.0.1', '192.168.1.100']
# Ready.
```

### 12.2 Admin CLI

```powershell
# Sessions anzeigen
python access_admin.py sessions

# Pending Requests anzeigen
python access_admin.py list

# Session genehmigen
python access_admin.py approve sess_abc123

# Write-Request genehmigen
python access_admin.py approve req_xyz789

# Request ablehnen
python access_admin.py reject req_xyz789 --reason "Not approved"
```

### 12.3 Workspace ändern (UI-ready)

```bash
# Via HTTP API (für spätere UI)
curl -X PUT http://127.0.0.1:8100/config/workspace \
  -H "Content-Type: application/json" \
  -d '{"client_id": "access_admin", "root": "D:\\projects\\other"}'
```

---

## 13. Appendix

### A. Full clients.yaml Template

Siehe Section 3.1

### B. Full zones.yaml Template

Siehe Section 3.2

### C. Git Workflow für Access Service

```powershell
# Nach Änderungen an Access Service Code
cd D:\ai
git add Gepetto/services/access/
git commit --no-verify -m "feat(access): <beschreibung>"
git push origin master
```

Kein Deployment auf Spark in Phase 2.4 – Access Service läuft nur auf Windows.

---

**Version History:**

| Version | Date | Changes |
|---------|------|---------|
| 0.1.0 | 2025-12-11 | Initial draft for review |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-11