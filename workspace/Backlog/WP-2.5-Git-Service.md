---
Header_Standard: "V1.4"
Title: "WP-2.5 – Git Service (Gepetto.Services.Git)"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Services.Git"
FilePath: "workspace/WP-2.5-Git-Service.md"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Approved"
Summary: >
  Defines the Git Service as central VCS governance layer for Gepetto OS,
  controlling Git operations on whitelisted repos with MCP and HTTP interfaces.
DocID: "b2c3d4e5f6a7890123456789012345678901bcde"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:fastapi@0.104.1"
  - "pip:uvicorn@0.24.0"
  - "pip:pyyaml@6.0.1"
  - "pip:gitpython@3.1.40"
---

# WP-2.5 – Git Service

**Version:** 0.3.0  
**Date:** 2025-12-12  
**Status:** ✅ Approved for Implementation

---

## 0. Executive Summary

Der **Git Service** wird die zentrale Governance-Schicht für alle Git-Operationen auf den Gepetto-Repositories. Statt direktem Git-Zugriff kommunizieren alle Clients – externe KIs (ChatGPT, Claude via MCP) und Spark-LLMs (via HTTP) – ausschließlich mit diesem Service.

**Kernprinzip:** Git Service ist der Access Service für Versionskontrolle – gleiche Governance-Form, anderer Sprengstoff (Historie statt Dateien).

**Kernziele:**
- **Repo-Whitelist** mit logical IDs (`ai`, `spark`) statt freier Pfade
- **Externe KIs = Read-only** (status, log, diff – keine Schreiboperationen)
- **Riskante Operationen** (push, reset, rebase) nur mit Confirmation
- **Pre-Approve Gates** (Dateigröße, Binaries, Forbidden Paths) als Always-on Sicherheitsnetz
- **Audit-Log** aller Git-Operationen
- MCP + HTTP Interfaces wie bei Access Service

**Deployment-Architektur:**

```
WINDOWS (Repos: D:\ai, D:\ai\spark)       SPARK
┌─────────────────────┐                   ┌─────────────────────┐
│  Claude / ChatGPT   │                   │   Lokale LLMs       │
│   (MCP, READ-ONLY)  │                   │  (HTTP Client)      │
└──────────┬──────────┘                   └──────────┬──────────┘
           │ localhost                               │ Netzwerk
           ▼                                         ▼
┌─────────────────────────────────────────────────────────────────┐
│              Git Service (EIN Service auf Windows)              │
│  ┌─────────────┐                      ┌──────────────────────┐  │
│  │ MCP Adapter │                      │  HTTP Adapter        │  │
│  │ (read-only) │                      │  (policy-controlled) │  │
│  └─────────────┘                      └──────────────────────┘  │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │ Config: allowed_repos = {ai: D:\ai, spark: D:\ai\spark} │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

**Einordnung in Roadmap:**

| Phase | Fokus |
|-------|-------|
| 2.4 | Access Service (Filesystem Governance) |
| **2.5** | **Git Service (VCS Governance)** |
| 2.6 | UI Refactoring (Move + Service Integration) |
| 3 | Epoptis (Observability) |

---

## 1. Goals & Non-Goals

### 1.1 Goals

| ID | Goal |
|----|------|
| G1 | Zentraler, kontrollierter Git-Zugriff auf Whitelist-Repos |
| G2 | **Logical Repo IDs** (`ai`, `spark`) statt freier Pfade |
| G3 | **Drei Client-Typen:** `external` (read-only), `local_remote`, `admin` |
| G4 | **Externe KIs = Read-only** (kein add/commit/push) |
| G5 | Output-Limits für externe KIs (max_log_entries, max_diff_lines) |
| G6 | **Confirmation Queue** für riskante Operationen (push, reset, rebase) |
| G7 | **Pre-Approve Gates** als Sicherheitsnetz (Always-on + Optional) |
| G8 | **Approval Integrity** via staged_diff_hash |
| G9 | MCP-Schnittstelle für ChatGPT/Claude (localhost, read-only) |
| G10 | HTTP-Schnittstelle für Spark-LLMs (Netzwerk) |
| G11 | Audit-Log aller Git-Operationen |
| G12 | **UI-Readiness:** Config-API für spätere UI-Integration |

### 1.2 Non-Goals (explizit ausgeschlossen)

| ID | Non-Goal | Grund |
|----|----------|-------|
| NG1 | Runtime-Kopplung mit Access Service | Getrennte Services, konzeptioneller Contract |
| NG2 | Automatisches Deployment nach Push | Separater Workflow (manuell via SSH) |
| NG3 | Multi-Remote Management | V1: nur origin |
| NG4 | Submodule-Support | Komplexität, später |
| NG5 | Git LFS | Nicht benötigt |
| NG6 | Clone neue Repos | Sicherheitsrisiko – nur bestehende Repos |

---

## 2. Architecture Overview

### 2.1 Component Identity

- **Component Name:** `Gepetto.Services.Git`
- **System:** Gepetto
- **Layer:** Infrastructure
- **C4 Level:** Component

### 2.2 Directory Structure

```
D:\ai\Gepetto\services\git\
├── git_service.py             # Hauptmodul, Request-Dispatch
├── git_executor.py            # Git-Operationen ausführen (Backend-Abstraction)
├── policy_engine.py           # Operation-Policy-Auswertung
├── pre_approve_gates.py       # Always-on + Optional Checks (NEU)
├── confirmation_hub.py        # Pending-Queue Management
├── repo_state.py              # RepoState Ermittlung
├── adapters/
│   ├── mcp_adapter.py         # MCP Server für ChatGPT/Claude (read-only)
│   └── http_adapter.py        # REST API für Spark-LLMs
├── config/
│   ├── service.yaml           # Service-Konfiguration (repos, ports)
│   ├── clients.yaml           # Client-Definitionen
│   ├── policies.yaml          # Operation → Policy Mapping
│   └── gates.yaml             # Pre-Approve Gates Config (NEU)
├── data/
│   ├── git_audit.jsonl        # Audit Log
│   └── pending_queue.jsonl    # Pending Confirmations
└── README.md
```

### 2.3 Module Responsibilities

| Modul | Verantwortung |
|-------|---------------|
| `git_service.py` | Request-Dispatch, Config-Loading, Logging |
| `git_executor.py` | Git-Befehle ausführen (GitPython + subprocess fallback) |
| `repo_state.py` | Ermittelt RepoState für conditional policies |
| `policy_engine.py` | Evaluiert `(client_id, operation, repo, repo_state)` → Policy |
| `pre_approve_gates.py` | Führt Always-on + Optional Checks vor Approval aus |
| `confirmation_hub.py` | Verwaltet Pending-Queue, Approve/Reject-Logik, Hash-Verifikation |
| `mcp_adapter.py` | MCP Server mit `git_*` Tools (read-only für external) |
| `http_adapter.py` | FastAPI REST Endpoints |

### 2.4 Service Configuration

```yaml
# Gepetto/services/git/config/service.yaml

service:
  name: "Gepetto Git Service"
  version: "0.3.0"

repos:
  # Logical ID → Physical Path
  # WICHTIG: Pfad muss .git Verzeichnis enthalten (validiert beim Start)
  # HINWEIS: branch_default ist repo-spezifisch (master vs main)
  ai:
    path: "D:\\ai"
    remote: "origin"
    branch_default: "master"
  spark:
    path: "D:\\ai\\spark"
    remote: "origin"
    branch_default: "main"

http:
  host: "0.0.0.0"
  port: 8101                    # Access Service = 8100, Git Service = 8101
  allowed_ips:                  # Service-level IP whitelist (primärer Gate)
    - "127.0.0.1"
    - "192.168.1.100"           # Spark-IP

mcp:
  enabled: true

confirmations:
  default_timeout_minutes: 60

# Remote-State Contract
remote_state:
  fetch_timeout_seconds: 30
  on_fetch_failure: require_confirmation  # oder: deny
  on_fetch_failure_for_force_push: deny   # force-push ohne Remote-Info = zu riskant

# Commit-Ausführung
commit_execution:
  default_flags: ["--no-verify"]
  rationale: >
    Pre-commit hooks are bypassed because the Git Service provides:
    (1) Pre-Approve Gates (always-on safety checks)
    (2) Confirmation Flow with human review
    (3) Staged-diff-hash verification for approval integrity

# Fallback bei Service-Ausfall
fallback:
  on_service_down: deny_all
  rationale: >
    VCS operations must never run without governance. If Git Service is down,
    all Git operations are blocked until service is restored.
```

### 2.5 Startup Validation

Beim Start validiert der Service alle konfigurierten Repos:

```python
# Pseudocode in git_service.py
def validate_repos():
    for repo_id, config in repos.items():
        git_dir = Path(config.path) / ".git"
        if not git_dir.exists():
            raise StartupError(
                f"Repo '{repo_id}' at '{config.path}' is not a valid Git repository. "
                f"Missing .git directory."
            )
        logger.info(f"Repo '{repo_id}' validated: {config.path}")
```

**Verhalten bei Validation-Fehler:** Service startet NICHT. Fehlerhafte Repo-Konfiguration muss korrigiert werden.

### 2.6 Data Flow

```
┌─────────────────┐     ┌─────────────────┐
│  Claude/ChatGPT │     │   Spark LLMs    │
│  (READ-ONLY)    │     │  (HTTP Client)  │
└────────┬────────┘     └────────┬────────┘
         │ MCP                   │ HTTP
         ▼                       ▼
┌─────────────────────────────────────────┐
│             Git Service                 │
│  ┌─────────────┐  ┌──────────────────┐  │
│  │ MCP Adapter │  │  HTTP Adapter    │  │
│  │ (read-only) │  │  (policy-ctrl)   │  │
│  └──────┬──────┘  └────────┬─────────┘  │
│         └─────────┬────────┘            │
│                   ▼                     │
│         ┌─────────────────┐             │
│         │   Repo State    │             │
│         │   (preflight)   │             │
│         └────────┬────────┘             │
│                  ▼                      │
│         ┌─────────────────┐             │
│         │  Policy Engine  │             │
│         └────────┬────────┘             │
│                  │                      │
│    ┌─────────────┼─────────────┐        │
│    ▼             ▼             ▼        │
│ [allow]    [deny]    [require_conf]     │
│    │                       │            │
│    │                       ▼            │
│    │              Confirmation Hub      │
│    │                       │            │
│    │                       ▼            │
│    │              ┌───────────────┐     │
│    │              │ Pre-Approve   │     │
│    │              │ Gates         │     │
│    │              └───────┬───────┘     │
│    │                      │             │
│    │         ┌────────────┼────────┐    │
│    │         ▼            ▼        ▼    │
│    │      [pass]    [warn+confirm] [deny]│
│    │         │            │             │
│    ▼         ▼            ▼             │
│ Git Executor (--no-verify)              │
│    │                                    │
│    ▼                                    │
│ Audit Log                               │
└─────────────────────────────────────────┘
```

---

## 3. Policy Model

### 3.1 Client-Typen (Übersicht)

| Typ | Clients | Zugriff | Git-Reads | Git-Writes |
|-----|---------|---------|-----------|------------|
| `external` | Claude, ChatGPT | MCP (localhost) | Auto (mit Limits) | **DENY** |
| `local_remote` | Spark-LLMs | HTTP (Netzwerk) | Auto | Confirm für riskant |
| `admin` | CLI, UI | Direkt/HTTP | Auto | Auto (kritische mit Confirm) |

**Wichtig:** Externe KIs können **niemals** Git schreiben. Sie können Vorschläge machen (Commit-Message, Dateien), aber die Ausführung liegt bei `local_remote` oder `admin`.

**IP-Whitelist Precedence:** Service-level `allowed_ips` ist der primäre Gate. Client-level `allowed_ips` ist zusätzliche Einschränkung. Request passiert nur wenn BEIDE erlaubt sind.

### 3.2 clients.yaml

```yaml
# Gepetto/services/git/config/clients.yaml

clients:
  # === External Clients (Cloud-KIs via MCP) – READ-ONLY ===
  
  claude_desktop:
    type: external
    description: "Claude via MCP (Anthropic) – Git read-only"
    limits:
      max_log_entries: 20       # git log -n
      max_diff_lines: 200       # Diff output truncation
      max_show_lines: 150       # git show output
    permissions:
      read: true
      write: false              # NIEMALS
    
  chatgpt_desktop:
    type: external
    description: "ChatGPT via MCP (OpenAI) – Git read-only"
    limits:
      max_log_entries: 25
      max_diff_lines: 250
      max_show_lines: 180
    permissions:
      read: true
      write: false

  # === Local Remote Clients (Spark-LLMs via HTTP) ===
  
  spark_llm:
    type: local_remote
    description: "Lokale LLMs auf DGX Spark"
    limits:
      max_log_entries: 100
      max_diff_lines: 0         # Kein Limit
      max_show_lines: 0
    permissions:
      read: true
      write: true               # Mit Confirmation für riskante Ops
    allowed_ips:                # Zusätzliche Client-Einschränkung
      - "192.168.1.100"

  # === Admin Clients ===
  
  git_admin:
    type: admin
    description: "Admin CLI Tool"
    limits:
      max_log_entries: 0
      max_diff_lines: 0
      max_show_lines: 0
    permissions:
      read: true
      write: true

  gepetto_ui:
    type: admin
    description: "Gepetto UI Dashboard (Phase 2.6)"
    limits:
      max_log_entries: 0
      max_diff_lines: 0
      max_show_lines: 0
    permissions:
      read: true
      write: true
    capabilities:
      - manage_pending
      - view_audit
```

**Kritische Ops mit Confirmation auch für Admin:**

Die folgenden Operationen erfordern Confirmation selbst für Admin-Clients:
- `push_force`
- `reset_hard`
- `rebase`
- `clean`

### 3.3 RepoState

Vor jeder Policy-Evaluation wird der aktuelle Zustand des Repos ermittelt.

```python
# Gepetto/services/git/repo_state.py

@dataclass
class RepoState:
    """Snapshot des Repository-Zustands für Policy-Evaluation."""
    
    branch: str                    # Aktueller Branch
    head: str                      # HEAD commit hash (short)
    head_message: str              # HEAD commit message (first line)
    
    # Working Tree Status
    is_dirty: bool                 # Uncommitted changes in tracked files
    has_staged_changes: bool       # Changes in index
    staged_files: list[str]        # Liste der staged files
    untracked_count: int           # Anzahl untracked files
    
    # Remote Status (nur wenn needs_remote_state=true)
    ahead: int | None              # Commits ahead of remote
    behind: int | None             # Commits behind remote
    remote_fetch_success: bool     # Ob fetch erfolgreich war
    remote_fetch_error: str | None # Fehler wenn fetch fehlschlug
    
    # Diff Summary
    diff_stat: str | None          # z.B. "3 files changed, 45 insertions(+), 12 deletions(-)"
    
    # Für Approval Integrity
    staged_diff_hash: str | None   # sha256(git diff --cached)

def get_repo_state(repo_path: Path, include_remote: bool = False) -> RepoState:
    """
    Ermittelt aktuellen RepoState.
    
    Remote-State Contract:
    - Wenn include_remote=True: führt fetch mit Timeout aus
    - Bei Timeout/Fehler: remote_fetch_success=False, ahead/behind=None
    - Caller entscheidet basierend auf Policy wie zu verfahren
    """
    ...
```

### 3.4 Remote-State Contract

Für Operationen die Remote-Info brauchen (push, pull):

```yaml
# In service.yaml
remote_state:
  fetch_timeout_seconds: 30
  on_fetch_failure: require_confirmation
  on_fetch_failure_for_force_push: deny
```

**Ablauf:**

1. `get_repo_state(include_remote=True)` wird aufgerufen
2. Führt `git fetch --dry-run` oder `git ls-remote` mit Timeout aus
3. Bei Erfolg: `ahead`/`behind` werden berechnet
4. Bei Fehler/Timeout:
   - `remote_fetch_success = False`
   - `remote_fetch_error = "Timeout after 30s"` oder Fehlertext
   - Für normale Ops: `require_confirmation` mit Warnung "Remote state unknown"
   - Für `push_force`: `deny` (zu riskant ohne Remote-Info)

### 3.5 Conditional Policy Definitions

```yaml
# Erklärung der conditional policies

conditional_policies:
  allow_if_clean:
    description: "Allow only if working tree is completely clean"
    condition: >
      repo_state.is_dirty == false AND 
      repo_state.has_staged_changes == false AND
      repo_state.untracked_count == 0
    on_condition_fail: deny
    
  allow_if_clean_tracked:
    description: "Allow if tracked files are clean (untracked OK)"
    condition: >
      repo_state.is_dirty == false AND 
      repo_state.has_staged_changes == false
    on_condition_fail: deny
    
  require_confirmation_if_dirty:
    description: "Auto-allow if clean, require confirmation if dirty"
    condition: >
      repo_state.is_dirty == false AND 
      repo_state.has_staged_changes == false
    on_condition_true: allow
    on_condition_false: require_confirmation
    
  require_confirmation_if_untracked:
    description: "Warn if untracked files present"
    condition: "repo_state.untracked_count == 0"
    on_condition_true: allow
    on_condition_false: require_confirmation
```

### 3.6 Operation Categories & Policies

```yaml
# Gepetto/services/git/config/policies.yaml

operations:
  # === Category A: Read-only (Auto für alle) ===
  
  status:
    category: read
    risk: none
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: allow
      local_remote: allow
      admin: allow
      
  log:
    category: read
    risk: none
    needs_repo_state: false
    needs_remote_state: false
    policy:
      external: allow           # Mit max_log_entries Limit
      local_remote: allow
      admin: allow
      
  diff:
    category: read
    risk: none
    needs_repo_state: true      # Für Truncation-Info
    needs_remote_state: false
    policy:
      external: allow           # Mit max_diff_lines Limit
      local_remote: allow
      admin: allow
      
  show:
    category: read
    risk: none
    needs_repo_state: false
    needs_remote_state: false
    policy:
      external: allow           # Mit max_show_lines Limit
      local_remote: allow
      admin: allow
      
  branch_list:
    category: read
    risk: none
    needs_repo_state: false
    needs_remote_state: false
    policy:
      external: allow
      local_remote: allow
      admin: allow
      
  remote_list:
    category: read
    risk: none
    needs_repo_state: false
    needs_remote_state: false
    policy:
      external: allow
      local_remote: allow
      admin: allow

  # === Category B: Local-safe writes ===
  
  add:
    category: write_local
    risk: low
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: allow       # Staging ist reversibel
      admin: allow
      
  restore_unstaged:
    category: write_local
    risk: low
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: allow
      admin: allow
      
  commit:
    category: write_local
    risk: medium
    needs_repo_state: true
    needs_remote_state: false
    execution_flags: ["--no-verify"]
    pre_approve_gates: ["always_on"]  # Gates laufen vor Approval
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow

  # === Category C: Risky / Network / History-altering ===
  
  push:
    category: write_remote
    risk: high
    needs_repo_state: true
    needs_remote_state: true    # Braucht ahead/behind
    pre_approve_gates: ["always_on", "optional_secret_scan"]
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  push_force:
    category: write_remote
    risk: critical
    needs_repo_state: true
    needs_remote_state: true
    pre_approve_gates: ["always_on", "optional_secret_scan"]
    remote_failure_policy: deny  # Override: kein force-push ohne Remote-Info
    policy:
      external: deny
      local_remote: require_confirmation
      admin: require_confirmation  # Even admin confirms!
      
  pull:
    category: write_remote
    risk: medium
    needs_repo_state: true
    needs_remote_state: true
    policy:
      external: deny
      local_remote: require_confirmation_if_dirty  # Auto wenn clean
      admin: allow
      
  fetch:
    category: read_remote
    risk: low
    needs_repo_state: false
    needs_remote_state: false   # fetch IST die Remote-Operation
    policy:
      external: deny            # Network operation
      local_remote: allow
      admin: allow
      
  reset_soft:
    category: write_local
    risk: medium
    needs_repo_state: true
    needs_remote_state: false
    ref_constraint: "HEAD~n, hash, tag, branch"  # Dokumentiert erlaubte Refs
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  reset_hard:
    category: write_local
    risk: critical
    needs_repo_state: true
    needs_remote_state: false
    ref_constraint: "HEAD~n, hash, tag, branch"
    policy:
      external: deny
      local_remote: require_confirmation
      admin: require_confirmation
      
  rebase:
    category: write_local
    risk: critical
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: require_confirmation
      admin: require_confirmation
      
  branch_create:
    category: write_local
    risk: low
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: allow
      admin: allow
      
  branch_delete:
    category: write_local
    risk: high
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  switch:
    category: write_local
    risk: low
    description: "Safe branch switch - preferred over checkout"
    needs_repo_state: true
    needs_remote_state: false
    branch_constraint: "local_only"  # Nur lokale Branches, remote nach fetch
    policy:
      external: deny
      local_remote: allow_if_clean_tracked  # Untracked OK, dirty nicht
      admin: allow
      
  stash:
    category: write_local
    risk: low
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: allow
      admin: allow
      
  stash_pop:
    category: write_local
    risk: medium
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  tag_create:
    category: write_local
    risk: low
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  tag_push:
    category: write_remote
    risk: medium
    description: "Push tags to remote (separate from tag_create)"
    needs_repo_state: true
    needs_remote_state: true
    pre_approve_gates: ["always_on", "optional_secret_scan"]
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  tag_delete:
    category: write_local
    risk: medium
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: require_confirmation
      admin: allow
      
  clean:
    category: write_local
    risk: critical
    needs_repo_state: true
    needs_remote_state: false
    policy:
      external: deny
      local_remote: require_confirmation
      admin: require_confirmation

  # === Explicitly Denied ===
  
  clone:
    category: forbidden
    risk: critical
    needs_repo_state: false
    needs_remote_state: false
    policy:
      external: deny
      local_remote: deny
      admin: deny             # Use manual clone, not via service
```

**Design-Entscheidung: `switch` statt `checkout`**

- `switch` ist die kanonische Operation für Branch-Wechsel
- `checkout` wird NICHT als separate Operation angeboten
- `switch` erlaubt nur lokale Branches; für Remote-Branches erst `fetch`
- Begründung: `checkout` hat zu viele Modi (branch, file, commit) und ist fehleranfällig

### 3.7 Policy Evaluation Order

```python
# Pseudocode in policy_engine.py

def evaluate(client_id: str, operation: str, repo_id: str) -> PolicyResult:
    """
    Policy Evaluation in 6 Schritten.
    """
    
    # 1. Repo resolve + validate
    repo_config = resolve_repo(repo_id)
    if not repo_config:
        return PolicyResult.deny("Unknown repo")
    
    validate_git_dir(repo_config.path)  # Raises if .git missing
    
    # 2. Client resolve
    client = resolve_client(client_id)
    if not client:
        return PolicyResult.deny("Unknown client")
    
    # 3. Operation lookup
    op_policy = get_operation_policy(operation)
    if not op_policy:
        return PolicyResult.deny("Unknown operation")
    
    # 4. Preflight: RepoState (basierend auf needs_repo_state/needs_remote_state)
    repo_state = None
    if op_policy.needs_repo_state:
        repo_state = get_repo_state(
            repo_config.path,
            include_remote=op_policy.needs_remote_state
        )
        
        # Remote-Failure Handling
        if op_policy.needs_remote_state and not repo_state.remote_fetch_success:
            if op_policy.remote_failure_policy == "deny":
                return PolicyResult.deny(
                    f"Remote state unavailable: {repo_state.remote_fetch_error}"
                )
            # Sonst: weiter mit require_confirmation + Warnung
    
    # 5. Policy evaluation mit RepoState
    raw_policy = op_policy.policy[client.type]
    
    if raw_policy == "allow":
        return PolicyResult.allow()
    elif raw_policy == "deny":
        return PolicyResult.deny(f"{client.type} cannot {operation}")
    elif raw_policy == "require_confirmation":
        return PolicyResult.require_confirmation(repo_state)
    elif raw_policy == "allow_if_clean":
        if repo_state.is_dirty or repo_state.has_staged_changes or repo_state.untracked_count > 0:
            return PolicyResult.deny("Working tree not clean (dirty, staged, or untracked files)")
        return PolicyResult.allow()
    elif raw_policy == "allow_if_clean_tracked":
        if repo_state.is_dirty or repo_state.has_staged_changes:
            return PolicyResult.deny("Working tree not clean (dirty or staged changes)")
        return PolicyResult.allow()
    elif raw_policy == "require_confirmation_if_dirty":
        if repo_state.is_dirty or repo_state.has_staged_changes:
            return PolicyResult.require_confirmation(repo_state)
        return PolicyResult.allow()
    else:
        return PolicyResult.deny(f"Unknown policy: {raw_policy}")
    
    # 6. Pre-Approve Gates werden SPÄTER aufgerufen (bei Approval, nicht bei Request)
```

### 3.8 Fallback Behavior

**Bei Service-Ausfall:** Alle Git-Operationen werden blockiert.

```yaml
# In service.yaml
fallback:
  on_service_down: deny_all
  rationale: >
    VCS operations must never run without governance. If Git Service is down,
    all Git operations are blocked until service is restored.
```

---

## 4. Pre-Approve Gates

### 4.1 Konzept

Pre-Approve Gates sind Sicherheitschecks die **vor dem Approval** einer Confirmation laufen. Sie ersetzen Pre-commit Hooks, sind aber Server-seitig und nicht umgehbar.

**Zwei Kategorien:**
- **Always-on:** Laufen immer, fast keine False Positives
- **Optional:** Konfigurierbar, für spezielle Situationen

### 4.2 gates.yaml

```yaml
# Gepetto/services/git/config/gates.yaml

gates:
  # === ALWAYS-ON GATES (nicht deaktivierbar) ===
  
  always_on:
    file_size:
      enabled: true
      max_bytes: 5242880        # 5 MB
      action: deny
      message: "File exceeds 5MB limit"
      
    binary_files:
      enabled: true
      action: deny
      allowed_paths:            # Whitelist für Binaries
        - "docs/images/"
        - "assets/"
        - "spark/ui/assets/"
      message: "Binary files not allowed except in whitelisted paths"
      
    forbidden_paths:
      enabled: true
      action: deny
      patterns:
        - "Gepetto/services/*/config/"   # Service-Configs
        - "secrets/"
        - ".env*"
        - "*.secret"
        - "config/credentials*"
      message: "Commits to forbidden paths are blocked"
      
    high_risk_extensions:
      enabled: true
      action: deny
      extensions:
        - ".pem"
        - ".p12"
        - ".key"
        - ".kdbx"
        - ".pfx"
        - ".keystore"
      message: "High-risk file types (certificates, keys) are blocked"

  # === OPTIONAL GATES (per operation oder repo aktivierbar) ===
  
  optional:
    secret_scan:
      enabled: false            # Default AUS
      trigger_operations:       # Nur für Remote-Ops
        - "push"
        - "push_force"
        - "tag_push"
      action: require_confirmation  # Nicht deny, sondern Warnung
      patterns:
        # Sehr sichere Treffer
        - name: "AWS Access Key"
          regex: "AKIA[0-9A-Z]{16}"
          action: deny          # Dieses Pattern = harter Block
        - name: "Generic API Key"
          regex: "['\"][a-zA-Z0-9_-]{32,}['\"]"
          action: warn          # Nur Warnung
        - name: "Private Key Header"
          regex: "-----BEGIN (RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"
          action: deny
      message: "Potential secrets detected in staged changes"
```

### 4.3 Gate Evaluation Flow

```python
# Pseudocode in pre_approve_gates.py

@dataclass
class GateResult:
    passed: bool
    gate_name: str
    action: str                  # "allow", "warn", "deny"
    message: str | None
    details: dict | None         # z.B. {"file": "path", "size": 12345678}

def evaluate_gates(
    repo_state: RepoState,
    operation: str,
    staged_files: list[str]
) -> list[GateResult]:
    """
    Führt alle relevanten Gates aus.
    Returns Liste aller Gate-Ergebnisse (auch bestandene).
    """
    results = []
    
    # Always-on Gates
    for file in staged_files:
        # File Size Gate
        if get_file_size(file) > config.gates.always_on.file_size.max_bytes:
            results.append(GateResult(
                passed=False,
                gate_name="file_size",
                action="deny",
                message=f"File {file} exceeds 5MB limit",
                details={"file": file, "size": get_file_size(file)}
            ))
        
        # Binary Gate
        if is_binary(file) and not matches_whitelist(file, config.gates.always_on.binary_files.allowed_paths):
            results.append(GateResult(
                passed=False,
                gate_name="binary_files",
                action="deny",
                message=f"Binary file {file} not in allowed paths"
            ))
        
        # Forbidden Paths Gate
        if matches_pattern(file, config.gates.always_on.forbidden_paths.patterns):
            results.append(GateResult(
                passed=False,
                gate_name="forbidden_paths",
                action="deny",
                message=f"File {file} is in forbidden path"
            ))
        
        # High-Risk Extensions Gate
        if has_extension(file, config.gates.always_on.high_risk_extensions.extensions):
            results.append(GateResult(
                passed=False,
                gate_name="high_risk_extensions",
                action="deny",
                message=f"File {file} has high-risk extension"
            ))
    
    # Optional Secret Scan (nur wenn aktiviert UND operation in trigger_operations)
    if (config.gates.optional.secret_scan.enabled and 
        operation in config.gates.optional.secret_scan.trigger_operations):
        diff_content = get_staged_diff()
        for pattern in config.gates.optional.secret_scan.patterns:
            matches = find_matches(diff_content, pattern.regex)
            if matches:
                results.append(GateResult(
                    passed=False,
                    gate_name="secret_scan",
                    action=pattern.action,  # "deny" oder "warn"
                    message=f"Potential secret detected: {pattern.name}",
                    details={"matches": len(matches)}
                ))
    
    return results

def can_approve(gate_results: list[GateResult]) -> tuple[bool, str | None]:
    """
    Entscheidet ob Approval möglich ist basierend auf Gate-Ergebnissen.
    """
    denies = [r for r in gate_results if r.action == "deny" and not r.passed]
    warns = [r for r in gate_results if r.action == "warn" and not r.passed]
    
    if denies:
        return False, f"Blocked by gates: {', '.join(r.gate_name for r in denies)}"
    
    if warns:
        # Warnings erlauben Approval, aber mit extra Confirmation
        return True, f"Warnings: {', '.join(r.gate_name for r in warns)}"
    
    return True, None
```

### 4.4 Integration mit Confirmation Flow

```
1. Request kommt rein (z.B. commit)
2. Policy Engine: require_confirmation → Pending Request erstellt
3. Admin ruft "approve" auf
4. JETZT laufen Pre-Approve Gates
5. Gates liefern Ergebnisse:
   - Alle pass → Approve durchführen
   - deny → Approve blockiert, Pending bleibt (oder wird rejected)
   - warn → Extra Confirmation nötig ("Sind Sie sicher trotz Warnung?")
6. Bei Erfolg: Git Operation ausführen
```

---

## 5. Confirmation Flow & Approval Integrity

### 5.1 Pending Queue Structure

```jsonl
{"request_id": "git_req_abc123", "client_id": "spark_llm", "operation": "commit", "repo": "ai", "params": {"message": "feat: ..."}, "repo_state": {"branch": "master", "head": "abc1234", "is_dirty": false, "has_staged_changes": true, "staged_files": ["file.py"], "diff_stat": "1 file changed, 10 insertions(+)", "staged_diff_hash": "sha256:a1b2c3d4..."}, "created_at": "2025-12-12T15:00:00Z", "expires_at": "2025-12-12T16:00:00Z", "status": "pending"}
```

### 5.2 Approval Integrity (staged_diff_hash)

**Problem:** Staged content kann sich zwischen Request-Erstellung und Approval ändern.

**Lösung:** Hash-Verifikation bei Approval.

```python
# In confirmation_hub.py

def approve(request_id: str) -> ApprovalResult:
    """
    Approval mit Integrity-Check.
    """
    request = get_pending_request(request_id)
    
    # 1. Recompute staged_diff_hash
    current_hash = compute_staged_diff_hash(request.repo)
    stored_hash = request.repo_state.staged_diff_hash
    
    if current_hash != stored_hash:
        return ApprovalResult(
            success=False,
            reason="staged_content_changed",
            message="Staged content has changed since request was created. "
                    "Please create a new request.",
            stored_hash=stored_hash,
            current_hash=current_hash
        )
    
    # 2. Run Pre-Approve Gates
    gate_results = evaluate_gates(
        request.repo_state,
        request.operation,
        request.repo_state.staged_files
    )
    
    can_proceed, gate_message = can_approve(gate_results)
    if not can_proceed:
        return ApprovalResult(
            success=False,
            reason="gate_blocked",
            message=gate_message,
            gate_results=gate_results
        )
    
    # 3. Execute Operation
    result = execute_git_operation(request)
    
    # 4. Log
    audit_log(request, result, gate_results)
    
    return ApprovalResult(success=True, result=result)

def compute_staged_diff_hash(repo_id: str) -> str:
    """Berechnet SHA256 von `git diff --cached`."""
    diff_output = git_executor.diff(repo_id, cached=True)
    return hashlib.sha256(diff_output.encode()).hexdigest()
```

### 5.3 Admin CLI (`git_admin.py`)

```bash
# Pending Requests anzeigen
python git_admin.py list

# Output:
# ID             | Client     | Op     | Repo  | Branch | Details              | Age
# ---------------|------------|--------|-------|--------|----------------------|--------
# git_req_abc123 | spark_llm  | commit | ai    | master | 2 files, +145/-12    | 5m ago
# git_req_def456 | spark_llm  | push   | spark | main   | 3 ahead, 0 behind    | 2m ago

# Details anzeigen
python git_admin.py show git_req_abc123

# Output:
# Request: git_req_abc123
# Operation: commit
# Repository: ai (D:\ai)
# Branch: master
# Message: "feat(access): implement policy engine"
# 
# Staged Files:
#   - Gepetto/services/access/policy_engine.py
#   - Gepetto/services/access/tests/test_policy.py
# 
# Diff Summary: 2 files changed, 145 insertions(+), 12 deletions(-)
# Staged Hash: sha256:a1b2c3d4...
# 
# Execution: git commit --no-verify -m "feat(access): implement policy engine"
# 
# [approve] [reject] [show-diff]

# Genehmigen (mit Integrity-Check und Gate-Evaluation)
python git_admin.py approve git_req_abc123

# Output bei Erfolg:
# ✓ Integrity check passed (hash match)
# ✓ Pre-approve gates passed
# ✓ Commit created: abc1234
# ✓ Request git_req_abc123 completed

# Output bei Hash-Mismatch:
# ✗ Integrity check FAILED
#   Stored hash: sha256:a1b2c3d4...
#   Current hash: sha256:e5f6g7h8...
#   Staged content has changed. Please create a new request.

# Output bei Gate-Block:
# ✗ Pre-approve gate BLOCKED
#   Gate: file_size
#   Reason: File large_model.bin exceeds 5MB limit (size: 15.2MB)
#   Approval denied.

# Ablehnen
python git_admin.py reject git_req_abc123 --reason "Wrong branch"

# Diff anzeigen
python git_admin.py show-diff git_req_abc123
```

### 5.4 Hook Bypass Policy

**Design-Entscheidung:** Alle Commits via Git Service werden mit `--no-verify` ausgeführt.

**Begründung:**

Der Git Service ersetzt Pre-commit Hooks durch ein dreistufiges Sicherheitsmodell:

| Stufe | Mechanismus | Was wird geprüft |
|-------|-------------|------------------|
| 1 | Pre-Approve Gates (Always-on) | Dateigröße, Binaries, Forbidden Paths, High-Risk Extensions |
| 2 | Pre-Approve Gates (Optional) | Secret-Scan für Remote-Ops |
| 3 | Confirmation Flow | Human Review von staged changes |
| 4 | Approval Integrity | Hash-Verifikation vor Ausführung |

Dies ist **sicherer** als Pre-commit Hooks weil:
- Server-seitig, nicht client-seitig (nicht umgehbar)
- Human Review kennt Kontext (echte Secrets vs. false positives)
- Hash-Verifikation verhindert Time-of-check/Time-of-use Probleme

---

## 6. Interfaces

### 6.1 MCP Interface (für ChatGPT & Claude) – READ-ONLY

#### 6.1.1 Tool Definitions

| Tool | Parameter | Beschreibung |
|------|-----------|--------------|
| `git_status` | `repo: str` | Repository-Status |
| `git_log` | `repo: str, n: int = 10` | Letzte n Commits |
| `git_diff` | `repo: str, cached: bool = false` | Diff anzeigen |
| `git_show` | `repo: str, ref: str` | Commit/Object anzeigen |
| `git_branch_list` | `repo: str` | Branches auflisten |
| `git_remote_list` | `repo: str` | Remotes auflisten |

**Keine Write-Tools für externe Clients!**

#### 6.1.2 Response Format

**Erfolgreiche Response:**
```json
{
  "status": "success",
  "repo": "ai",
  "operation": "log",
  "result": {
    "commits": [
      {"hash": "abc123", "message": "feat: ...", "author": "...", "date": "..."}
    ],
    "total_shown": 10,
    "truncated": true,
    "truncation_message": "[... 45 more commits, use n parameter or git_admin for full history]"
  }
}
```

**Security Note für Diffs:**
MCP read ops sind auf whitelisted Repos beschränkt und unterliegen Output-Truncation. Sensitive Patterns in Diffs werden nicht automatisch redaktiert (v1) – dies ist akzeptabel da nur Read-Zugriff und Repos vertrauenswürdig sind.

### 6.2 HTTP Interface (für Spark-LLMs)

#### 6.2.1 Endpoints

| Method | Endpoint | Body | Beschreibung |
|--------|----------|------|--------------|
| POST | `/git/status` | `{client_id, repo}` | Status |
| POST | `/git/log` | `{client_id, repo, n}` | Log |
| POST | `/git/diff` | `{client_id, repo, cached}` | Diff |
| POST | `/git/add` | `{client_id, repo, files}` | Stage files |
| POST | `/git/commit` | `{client_id, repo, message}` | Commit |
| POST | `/git/push` | `{client_id, repo, force}` | Push |
| POST | `/git/pull` | `{client_id, repo}` | Pull |
| POST | `/git/branch` | `{client_id, repo, action, name}` | Branch ops |
| POST | `/git/switch` | `{client_id, repo, branch}` | Switch branch |
| POST | `/git/reset` | `{client_id, repo, mode, ref}` | Reset |
| POST | `/git/tag` | `{client_id, repo, action, name}` | Tag ops |
| POST | `/git/tag/push` | `{client_id, repo, tag}` | Push tag to remote |
| GET | `/health` | - | Health Check |
| GET | `/config/repos` | - | Liste allowed repos |

#### 6.2.2 Pending Response mit RepoState und Hash

```json
{
  "status": "pending_confirmation",
  "request_id": "git_req_abc123",
  "operation": "commit",
  "repo": "ai",
  "params": {
    "message": "feat(access): implement policy engine"
  },
  "repo_state": {
    "branch": "master",
    "head": "abc1234",
    "head_message": "Previous commit message",
    "is_dirty": false,
    "has_staged_changes": true,
    "staged_files": [
      "Gepetto/services/access/policy_engine.py",
      "Gepetto/services/access/tests/test_policy.py"
    ],
    "untracked_count": 0,
    "diff_stat": "2 files changed, 145 insertions(+), 12 deletions(-)",
    "staged_diff_hash": "sha256:a1b2c3d4e5f6..."
  },
  "execution_note": "Will execute with --no-verify (pre-approve gates active)",
  "expires_at": "2025-12-12T16:00:00Z"
}
```

---

## 7. Audit Log

### 7.1 Log Format

```jsonl
{"timestamp": "2025-12-12T15:00:00.123Z", "client_id": "claude_desktop", "operation": "status", "repo": "ai", "result": "success", "duration_ms": 45}
{"timestamp": "2025-12-12T15:01:00.789Z", "client_id": "spark_llm", "operation": "commit", "repo": "ai", "result": "pending", "request_id": "git_req_abc123", "staged_diff_hash": "sha256:a1b2c3d4..."}
{"timestamp": "2025-12-12T15:05:00.000Z", "client_id": "git_admin", "operation": "approve", "request_id": "git_req_abc123", "result": "success", "integrity_check": "passed", "gates": {"file_size": "pass", "binary_files": "pass", "forbidden_paths": "pass", "high_risk_extensions": "pass"}}
{"timestamp": "2025-12-12T15:05:01.000Z", "client_id": "spark_llm", "operation": "commit", "repo": "ai", "result": "executed", "request_id": "git_req_abc123", "commit_hash": "def5678", "execution_flags": ["--no-verify"]}
```

---

## 8. Work Packages

### WP GIT-1: Core, Policy Engine, RepoState & Gates Config

**Scope:** Grundgerüst des Services mit Policy-Evaluation und Gate-Konfiguration

**Deliverables:**
- `git_service.py` – Request-Dispatch, Config-Loading, Startup Validation
- `git_executor.py` – GitPython Wrapper mit subprocess fallback
- `repo_state.py` – RepoState Ermittlung inkl. Remote-State Contract
- `policy_engine.py` – Operation-Policy-Auswertung mit conditional policies
- `config/service.yaml`, `clients.yaml`, `policies.yaml`, `gates.yaml`
- Unit Tests

**Definition of Done:**
- [ ] Service startet ohne Fehler
- [ ] Service verweigert Start wenn `.git` fehlt
- [ ] `repo_state.get_repo_state()` liefert korrekte Werte inkl. `staged_diff_hash`
- [ ] Remote-State: fetch mit Timeout, Failure-Handling
- [ ] `policy_engine.evaluate()` liefert korrektes Ergebnis inkl. conditionals
- [ ] `gates.yaml` geladen und parseable
- [ ] Unit Tests für Policy + RepoState + Remote-Failure

**Estimated Effort:** 3 Sessions

---

### WP GIT-2: MCP Adapter (Read-Only)

**Scope:** MCP Server für externe KIs – nur Lese-Operationen

**Deliverables:**
- `adapters/mcp_adapter.py`
- Tools: `git_status`, `git_log`, `git_diff`, `git_show`, `git_branch_list`
- Output-Limits enforced mit Truncation-Markers

**Definition of Done:**
- [ ] Claude kann `git_status("ai")` aufrufen
- [ ] `git_log("ai", n=50)` liefert max `max_log_entries` (20)
- [ ] Response enthält `truncated: true` und `truncation_message`
- [ ] Write-Versuche werden sauber denied
- [ ] Audit-Log enthält Einträge

**Estimated Effort:** 2 Sessions

**Dependencies:** GIT-1

---

### WP GIT-3: Pre-Approve Gates & Confirmation Flow

**Scope:** Gates-Implementation und Pending-Queue mit Integrity-Check

**Deliverables:**
- `pre_approve_gates.py` – Always-on + Optional Gates
- `confirmation_hub.py` – Pending-Queue, Approve mit Hash-Verify und Gates
- `data/pending_queue.jsonl`
- `git_admin.py` CLI: `list`, `show`, `show-diff`, `approve`, `reject`

**Definition of Done:**
- [ ] Always-on Gates (size, binary, forbidden, extensions) funktionieren
- [ ] Optional Secret-Scan für push/push_force/tag_push
- [ ] `staged_diff_hash` wird bei Request-Erstellung gespeichert
- [ ] `approve` prüft Hash und blockt bei Mismatch
- [ ] `approve` führt Gates aus und blockt bei Deny
- [ ] Gate-Ergebnisse im Audit-Log

**Estimated Effort:** 3 Sessions

**Dependencies:** GIT-1

---

### WP GIT-4: HTTP Adapter & Spark Integration

**Scope:** REST API für Spark-LLMs

**Deliverables:**
- `adapters/http_adapter.py` (FastAPI)
- Alle Endpoints aus 6.2.1
- IP-Whitelist Enforcement (Service + Client level)

**Definition of Done:**
- [ ] HTTP Server startet auf 0.0.0.0:8101
- [ ] IP-Whitelist blockt unbekannte IPs
- [ ] Spark-LLM kann `POST /git/status` aufrufen
- [ ] Write-Ops erzeugen Pending-Requests mit RepoState + Hash
- [ ] Audit-Log wird geschrieben

**Estimated Effort:** 2 Sessions

**Dependencies:** GIT-1, GIT-3

---

## 9. Future Improvements

| ID | Feature | Phase | Beschreibung |
|----|---------|-------|--------------|
| FI-1 | Multi-Remote Support | 3+ | Mehr als nur `origin` |
| FI-2 | Branch Protection Rules | 3+ | `main`/`master` extra geschützt |
| FI-3 | Automated Commit Messages | 3+ | LLM generiert Message, Admin bestätigt |
| FI-4 | HTTP Admin Endpoints | 2.6 | UI-Integration |
| FI-5 | Diff Viewer in UI | 2.6 | Visueller Diff vor Approval |
| FI-6 | Zentrale Network Config | 3+ | `network.yaml` statt IP-Duplizierung |
| FI-7 | Diff Redaction | 3+ | Automatisches Maskieren von Secret-Patterns in MCP-Diffs |

---

## 10. Security Considerations

### 10.1 V1 Security Model

| Aspekt | Implementierung |
|--------|-----------------|
| **MCP (Claude/ChatGPT)** | READ-ONLY, keine Write-Operationen |
| **HTTP (Spark-LLMs)** | IP-Whitelist (Service + Client level) |
| **Repo-Whitelist** | Nur `ai` und `spark` erlaubt, `.git` validiert beim Start |
| **Pre-Approve Gates** | Always-on für alle Writes, Optional Secret-Scan für Remote-Ops |
| **Approval Integrity** | `staged_diff_hash` Verifikation |
| **Kritische Ops** | Confirmation auch für Admin (push_force, reset_hard, rebase, clean) |
| **Fallback** | `deny_all` wenn Service down |

### 10.2 Risiko-Akzeptanz (v1)

**Grundannahme:** Privates, kontrolliertes Netzwerk.

| Risiko | Mitigation |
|--------|------------|
| Externe führen Write aus | Technisch unmöglich (deny + keine Write-Tools) |
| Spark-LLM macht force-push | Confirmation + Remote-State required |
| Falsches Repo | Logical IDs, `.git` validiert |
| Service down | `deny_all` |
| Staged content ändert sich | Hash-Verifikation bei Approval |
| Große Dateien / Binaries | Always-on Gates blocken |
| Secrets in Commits | Always-on: forbidden paths + extensions; Optional: Secret-Scan |

---

## 11. Relationship to Access Service

**Konzeptioneller Contract, keine Runtime-Kopplung.**

| Aspekt | Regelung |
|--------|----------|
| Repos in `allowed_repos` | Müssen in Access Service `allowed_roots` sein |
| Keine API-Calls | Git Service ruft nicht Access Service |
| Gleiche Client-IDs | `spark_llm`, `claude_desktop` etc. konsistent |
| Gleiche Ports-Range | Access=8100, Git=8101 |
| Gleiche Admin-Patterns | `access_admin.py` / `git_admin.py` CLI |
| Gleiche Approval-Integrity | Beide nutzen Content-Hash-Verifikation |

---

## 12. Git Executor Backend Abstraction

```python
# Gepetto/services/git/git_executor.py

class GitExecutor:
    """
    Abstraction layer for Git operations.
    
    Primary: GitPython (für Reads)
    Preferred: subprocess (für Writes - mehr Kontrolle über Flags)
    """
    
    def __init__(self, repo_path: Path):
        self.repo_path = repo_path
        self._gitpython_repo = None
        
    def commit(self, message: str, no_verify: bool = True) -> str:
        """
        Create a commit.
        
        Args:
            message: Commit message
            no_verify: Bypass pre-commit hooks (default: True)
        
        Returns:
            Commit hash
        """
        cmd = ["git", "commit", "-m", message]
        if no_verify:
            cmd.append("--no-verify")
        return self._run_subprocess(cmd)
```

---

**Version History:**

| Version | Date | Changes |
|---------|------|---------|
| 0.1.0 | 2025-12-12 | Initial draft |
| 0.2.0 | 2025-12-12 | Added: RepoState, Startup Validation, Fallback, Truncation, Conditional Policies, Hook Bypass Policy, tag_push, Git Executor Abstraction |
| 0.3.0 | 2025-12-12 | Added: Pre-Approve Gates (Always-on + Optional), Approval Integrity (staged_diff_hash), Remote-State Contract, needs_repo_state/needs_remote_state in policies.yaml, IP-Whitelist Precedence, Clean definitions for conditionals |

---

**Status:** ✅ Approved for Implementation

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-12
