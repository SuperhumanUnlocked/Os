# MCP Adapter Workspace Root Isolation — Hot-Reload Fix

**Phase:** 2.10d | **Date:** 2026-03-04 | **Severity:** Medium  
**Status:** Confirmed via Live Test | **Triangle Review:** Complete (Claude, ChatGPT, Gemini)  
**Version:** v0.1.0

---

## 1. Symptom (Live-Beweis)

Nach Workspace Root Wechsel via Governance Panel (`D:\ai\Gepetto` → `D:\ai`) arbeitet der MCP Adapter weiterhin mit dem alten Root.

| Test | Ergebnis |
|------|----------|
| `curl /ops/workspace/current` (HTTP Adapter) | `"workspace_root": "D:\\ai"` ✅ |
| `access_list(".")` (MCP Adapter) | Zeigt `D:\ai\Gepetto`-Struktur ❌ |
| `access_read_preview("workspace/master.md")` (MCP) | `file_not_found` ❌ |

**Diagnose:** HTTP Adapter hat den neuen Root, MCP Adapter ist stale. Truth-Split bestätigt.

---

## 2. Ursache: Zwei Prozesse, Zwei Realitäten

Der Access Service ist konzeptionell **ein** Authority Service, wird aber in **zwei isolierten Prozessen** betrieben:

```
┌───────────────────────────────────┐     ┌───────────────────────────────────┐
│  HTTP Adapter (Port 8100)         │     │  MCP Adapter (stdio/FastMCP)      │
│  ├── AccessService Instanz A      │     │  ├── AccessService Instanz B      │
│  ├── apply_workspace_root_change  │     │  ├── Kein Reload-Mechanismus      │
│  └── Hot-Reload ✅                │     │  └── Snapshot vom Start ❌        │
└───────────────────────────────────┘     └───────────────────────────────────┘
         ↓ schreibt                                ↑ liest nur beim Start
    service.yaml (persistent)
```

`mcp_adapter.py` Zeile ~47 — Initialisierung ist einmalig:

```python
self.access_service = AccessService(config_path)   # ← Einmalig
self.file_ops = self.access_service.file_ops       # ← Snapshot, nie refreshed
```

Es gibt keinen Mechanismus, der nach der Initialisierung jemals aktualisiert.

---

## 3. Triangle Review — Lösungsoptionen

Drei Architekturpfade wurden evaluiert (Claude, ChatGPT, Gemini):

### Option 1: MCP Adapter als HTTP-Bridge (ChatGPT — "sauberste")

MCP Adapter wird vom eigenständigen AccessService-Prozess zum reinen Transport-Adapter, der via HTTP an den Access Service delegiert.

| Pro | Contra |
|-----|--------|
| Single Source of Truth — eliminiert die gesamte Bug-Klasse | Mittlerer Umbauaufwand |
| Hot-Reload wirkt sofort für alle Clients | MCP tot wenn HTTP down |
| Kein Sync-Mechanismus nötig | Ändert Deployment-Modell |
| Zukunftssicher für Sessions, Policies, Zones | |

### Option 2: Shared State Store / SQLite

Beide Prozesse lesen Runtime State aus gemeinsamer SQLite DB.

| Pro | Contra |
|-----|--------|
| Atomar, robust, testbar | Overengineered für aktuellen Scope |
| Passt zu bestehendem Session Store Pattern | Mehr Code, mehr Failure Modes |
| Skaliert für mehrere Shared-State-Werte | Config vs State Grenze verwässert |

### Option 3: JIT mtime-Check (Gemini-Pattern — "sauber genug")

Synchroner Freshness-Check auf `service.yaml` vor jedem MCP Tool-Call. Kein Background-Thread, kein Polling-Intervall.

| Pro | Contra |
|-----|--------|
| ~20 Zeilen, null Dependencies | Bleibt Pflaster (zwei Instanzen) |
| 100% Thread-safe (synchron im Call-Flow) | Skaliert nicht bei weiterem Shared State |
| Keine Latenz-Lücke (Check direkt vor Execution) | Zwei Realitäten bleiben, nur schneller sync'd |
| Kein Deployment-Modell-Wechsel | |

---

## 4. Entscheidung

**Sofort (dieses WP):** Option 3 — JIT mtime-Check nach Gemini-Pattern  
**Geplant (eigenes WP):** Option 1 — MCP Adapter Umbau zur HTTP-Bridge

### Begründung

- Option 3 fixt den akuten Bug mit minimalem Risk und null Deployment-Änderung
- Option 1 ist die richtige Langfrist-Architektur, aber kein Blocker für Phase 2.11 (Hardware-Migration)
- Option 3 wird durch explizite Kill-Switch-Kriterien zeitlich begrenzt (siehe Abschnitt 6)

---

## 5. Sofort-Fix: JIT mtime-Check — Implementierungsplan

### Prinzip

Kein Background-Thread, kein Polling. Stattdessen: synchroner `os.stat()` Check direkt vor jeder Tool-Execution. Wenn sich `service.yaml` geändert hat, wird `reload_config()` aufgerufen und alle gecachten Referenzen aktualisiert — bevor das Tool weiterarbeitet.

### Implementierung

```python
# Neue Felder in MCPAdapter.__init__:

    self._config_yaml_path = config_path / "service.yaml"
    self._last_config_sig = self._get_config_signature()

def _get_config_signature(self) -> tuple:
    """Get (mtime, size) signature of service.yaml."""
    try:
        st = self._config_yaml_path.stat()
        return (st.st_mtime, st.st_size)
    except FileNotFoundError:
        return (0.0, 0)

def _ensure_config_freshness(self):
    """
    JIT freshness check — called before every tool execution.
    
    Synchronous, thread-safe (runs in same execution flow as tool).
    os.stat() is cheap and OS-cached on local FS; overhead negligible
    compared to file ops.
    
    Uses (mtime, size) tuple for robustness against Windows FS
    mtime resolution edge cases.
    
    Fail-open: on reload error, keeps old config and logs warning.
    """
    current_sig = self._get_config_signature()
    if current_sig != self._last_config_sig:
        old_root = str(self.access_service.workspace_root)
        
        try:
            # Reload config + rebuild all components
            self.access_service.reload_config()
            
            # Refresh ALL cached references.
            # MCPAdapter caches exactly: file_ops, client_limits, client_config.
            # No other AccessService refs are held locally.
            self.file_ops = self.access_service.file_ops
            self.client_limits = self.access_service.get_client_limits(self.client_id)
            self.client_config = self.access_service.config.clients.get(self.client_id)
            
            self._last_config_sig = current_sig
            
            new_root = str(self.access_service.workspace_root)
            if old_root != new_root:
                print(f"MCP Adapter: workspace root changed {old_root} → {new_root}",
                      file=sys.stderr, flush=True)
        except Exception as e:
            # Fail-open: keep old config, log warning, continue serving
            print(f"MCP Adapter: reload_config failed, keeping old config: {e}",
                  file=sys.stderr, flush=True)
```

### Einbau in Tool-Handler

Jeder `handle_*`-Methode bekommt als erste Zeile:

```python
def handle_list(self, path: str) -> dict:
    self._ensure_config_freshness()    # ← JIT Check
    start_time = time.time()
    # ... rest unchanged ...
```

Betrifft: `handle_list`, `handle_read_preview`, `handle_read_tail`, `handle_read_range`, `handle_write`, `handle_append` (6 Methoden).

**Enforcement:** Unit test must verify that every `handle_*` method calls `_ensure_config_freshness()` as its first action. This prevents regression when new handlers are added.

### Betroffene Dateien

| Datei | Änderung |
|-------|----------|
| `services/access/adapters/mcp_adapter.py` | `_get_config_signature()`, `_ensure_config_freshness()`, 6× JIT-Call |
| `services/access/tests/test_mcp_adapter.py` | Test: Config-Änderung → nächster Tool-Call sieht neuen Root |

---

## 6. Geplant: HTTP-Bridge Umbau — Definition & Kill Switch

### Mini-Spec (für späteres WP)

| Aspekt | Definition |
|--------|-----------|
| **Ziel** | MCP Adapter wird stateless HTTP-Bridge, keine eigene AccessService-Instanz |
| **Source of Truth** | HTTP Service auf Port 8100 |
| **Tool-Mapping** | `access_list` → `POST /fs/list`, `access_read_preview` → `POST /fs/read_preview`, etc. |
| **Error-Mapping** | HTTP Status → MCP Error Schema |
| **Auth** | `X-Client-Id` Header (wie heute) |
| **Audit** | Bleibt serverseitig im HTTP Service, MCP liefert nur Correlation-ID |
| **Session-Handling** | MCP Bridge leitet Session-Required Responses 1:1 durch |

### Kill-Switch-Kriterien (Bridge wird Pflicht wenn)

1. MCP Adapter muss mehr als `workspace_root` synchron halten (Sessions, Policies, Zones, Client-Limits zur Laufzeit)
2. Ein zweiter Host oder Remote-MCP-Adapter benötigt wird
3. Hot-Reload "instant and consistent" werden muss (kein mtime-Delay akzeptabel)
4. JIT-Check auf weitere Config-Dateien ausgedehnt werden müsste
5. MCP Adapter Write-Operationen unterstützen soll, die konsistenten State erfordern (zwei Realitäten werden dann gefährlich, nicht nur nervig)

Sobald **eines** dieser Kriterien eintritt, wird der Bridge-Umbau zum Pflicht-WP.

---

## 7. Smoke Test (nach JIT-Fix)

1. Service starten mit Root `D:\ai\Gepetto`
2. `access_list(".")` via MCP → zeigt Gepetto-Struktur ✅
3. Root via Governance Panel auf `D:\ai` setzen (HTTP 200)
4. **Sofort** `access_list(".")` via MCP → zeigt `Gepetto/`, `workspace/`, `spark/` ✅
5. `access_read_preview("workspace/master.md")` → Session anfordern → Content ✅
6. Root zurück auf `D:\ai\Gepetto` setzen
7. `access_list(".")` → zeigt Gepetto-Interna ✅
8. `access_read_preview("workspace/master.md")` → `file_not_found` ✅

---

## 8. Datei-Referenzen

| Datei | Relevanz |
|-------|----------|
| `services/access/adapters/mcp_adapter.py` | JIT-Fix: `_ensure_config_freshness()` + 6 Tool-Handler |
| `services/access/access_service.py` | `reload_config()` — bereits gefixt in 2.10c.3 |
| `services/access/adapters/http_endpoints_ops_workspace.py` | `/ops/workspace/set` — funktioniert korrekt |
| `services/access/config/service.yaml` | Single Source of Truth für Workspace Root |
| `services/access/tests/test_mcp_adapter.py` | Neue Tests für JIT-Reload |
