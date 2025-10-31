# 🧩 Header Standard V1.2.2 — Unified Epoptis Identity Envelope

## ✅ Required Fields

| Field | Type | Description | Example |
|-------|------|-------------|---------|
| **Header_Standard** | `string` | Schema version (always first!) | `V1.2.2` |
| **Title** | `string` | Clear name (≤80 chars, no emojis) | `"Start Gepetto Secure Gateway"` |
| **DocType** | `enum` | Document type | `Code` |
| **System** | `enum` | Primary system | `Gepetto` |
| **Subsystem** | `string` | Module within system | `Start` |
| **Component** | `string` | Dot notation (Pattern: `System.Module.Name`) | `Gepetto.Start.Launcher` |
| **Layer** | `enum` | Architecture layer | `Presentation` |
| **Owner** | `string` | Responsible person (currently accountable) | `Mirko Kubin` |
| **FilePath** | `string` | Repo-relative path (required for Code/Config/Diagram) | `Gepetto_OS/start.ps1` |
| **Maturity** | `enum` | Maturity level | `4 - Mature` |
| **Status** | `enum` | Current status | `Active` |
| **Summary** | `string` | Brief description (1-3 sentences, ≤320 chars) | `Primary launcher...` |
| **LastReviewed** | `date` | Last review date (YYYY-MM-DD) | `2025-10-26` |
| **C4_Level** | `enum` | C4 model level (required for Code/Specification/Diagram/ADR/Config) | `Component` |
| **DocID** | `hash` | Unique ID (lowercase hex, 32-64 chars) | `9f2c3ad0b3f5...` |
| **Visibility** | `enum` | System visibility | `Visible` |

---

## ⚙️ Optional Fields

| Field | Type | Description | Example |
|-------|------|-------------|---------|
| **Author** | `string` | Original creator (historical, optional) | `Mirko Kubin` |
| **Created_Date** | `date` | Creation date (set by CI) | `2025-08-15` |
| **Security_Level** | `enum` | Security classification | `Internal` |
| **Criticality** | `enum` | Criticality level | `High` |
| **License** | `string` | License | `Proprietary` |
| **Version** | `string` | Code: SemVer / Docs: Date-based | `2.1.0` |
| **CodeType** | `enum` | Code type (only for DocType=Code) | `Script` |
| **Tech_Stack** | `object` | Technology details | see below |
| **Dependencies** | `array` | Dependencies | see below |
| **Relationships** | `array` | Relationships to other components | see below |
| **Usage_Context** | `string` | Usage context (who/when/how, 1-2 sentences) | `Invoked by start_system.ps1...` |
| **Test_Coverage** | `integer` | Test coverage (0-100%) | `85` |
| **Observed_By** | `array` | Epoptis sensors | `["Epoptis.Core.Observer"]` |
| **Correlation_ID** | `null` | Must be `null` in repo (runtime value) | `null` |

**Note:** All paths repo-relative, always forward-slash (`/`), no backslashes.

---

## 📚 Allowed Values (Enums)

### DocType
```
Specification | Overview | Guide | Policy | Log | Philosophy |
Code | Config | Diagram | Data | ADR | Test | CI
```

### System
```
Gepetto | CORDIS | E3 | M2 | Epoptis | MK | Infrastructure | Meta
```

### Layer
```
Presentation | Orchestration | Validation | Data | Storage | Infrastructure
```

### Maturity
```
0 - Seed | 1 - Concept | 2 - Draft | 3 - Review | 4 - Mature | 5 - Legacy
```

### Status
```
Draft | Active | Frozen | Deprecated | Retired
```

### C4_Level
```
System | Container | Component
```
*(Required when DocType = Code, Specification, Diagram, ADR, or Config)*

### Visibility
```
Visible | Hidden | Shadow | Synthetic
```

### CodeType (optional, only for DocType=Code)
```
Script | Component | Module | Service | Library | API | CLI | Tooling
```

### Security_Level
```
Public | Internal | Restricted | Secret
```

### Criticality
```
Low | Medium | High
```

---

## 🔧 Complex Fields

### Tech_Stack (object)
```yaml
Tech_Stack:
  Language: "PowerShell"           # string (free text)
  Runtime: "PowerShell 7.4+"       # string (free text)
  Platform: ["Windows"]            # array: Windows|Linux|macOS|WSL2|Docker|Other
  Framework: null                  # string or null
  Protocols: ["HTTPS"]             # array: HTTP|HTTPS|gRPC|WebSocket|SSH|SMTP|...
```

### Dependencies (array of objects)

**Package refs must follow schema `<registry>:<name>@<version>` (pip:/npm:/nuget:).**

```yaml
Dependencies:
  - type: "Component"              # Component|Document|ADR|Package|Service|Dataset|ExternalSystem
    ref: "Gepetto.Security.Gateway"
  - type: "Package"
    ref: "pip:requests@2.32.3"    # Format: pip:|npm:|nuget:
  - type: "Service"
    ref: "Windows.PowerShell"
```

### Relationships (array of objects)

**Description is REQUIRED for external targets and RECOMMENDED for all relationships.**

**Best Practice (appears as label in diagrams):**
- Technically precise: ports, methods, protocols
- Short and concrete (≤80 chars)
- Examples:
  - ✅ "Healthcheck GET /api/tags on 127.0.0.1:11434"
  - ✅ "Exec via pwsh.exe -ExecutionPolicy Bypass"
  - ❌ "Uses component for various operations"

```yaml
Relationships:
  - target: "Gepetto.Security.Gateway"
    type: "uses"                   # uses|depends_on|includes
    description: "Validates access via POST /api/auth/validate with session token"
  - target: "Gepetto.Core.Logger"
    type: "depends_on"
    description: "Logs startup events to logs/startup.log"
```

---

## 🚨 CI Validation Rules

1. ✅ **All required fields** must be present
2. ✅ **Header_Standard** must be first line after `---`
3. ✅ **C4_Level** is required for `Code | Specification | Diagram | ADR | Config`
4. ✅ **Relationships.description** is required for external targets; recommended for `type: uses/depends_on` generally
5. ✅ **Correlation_ID** must be `null` in repo
6. ✅ **Maturity** must exactly follow pattern `N - Label`
7. ✅ **FilePath** must not contain backslashes (only `/`)
8. ✅ **Component** must match pattern `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$`
9. ⚠️ **Warning:** if `Package` does not follow schema `registry:name@version`
10. ✅ **Required for DocType in {Code, Config, Diagram}:** `FilePath` must be set (repo-relative, only `/`)
11. ✅ **DocID** must match regex `^[a-f0-9]{32,64}$` (lowercase hex)
12. ✅ **Owner** is required; **Author** is optional (historical)
13. ⚠️ **Summary** ≤320 characters **or** ≤3 sentences (warning on violation)
14. ⚠️ **Relationships.description** recommended for `uses/depends_on` (in addition to rule 4)

---

## 💬 Inline Documentation (Best Practice)

**Header = machine-readable** (Epoptis, CI, diagrams). **Inline comments = human-readable** (developers).

### PowerShell/Batch
```powershell
# Purpose: Starts Gepetto core services, validates env, hands off to gateway.
# Run: manual or via start_system.ps1 option 5; logs to logs/
# Dependencies: PowerShell 7.4+, Ollama running on 127.0.0.1:11434
# Error handling: Retries 3x with 2s delay, exits with code 1 on failure
```

### Python
```python
"""
Purpose: Security gateway with authentication and request validation.
Run: Called by start_gepetto_launcher.bat after venv activation.
Dependencies: FastAPI, uvicorn, python-jose (see requirements.txt)
Environment: Requires GEPETTO_SECRET_KEY and GEPETTO_PORT env vars
"""
```

### General Guidelines
- ✅ Technical details: ports, protocols, endpoints, timeouts
- ✅ Error handling and retry logic
- ✅ Dependencies and prerequisites
- ❌ Avoid vague descriptions like "does stuff" or "handles things"

---

## 📝 Complete Example

```yaml
---
Header_Standard: "V1.2.2"
Title: "Start Gepetto Secure Gateway"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "OS"
Component: "Gepetto.OS.Launcher"
FilePath: "Gepetto_OS/start_gepetto_launcher.bat"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Primary launcher activating venv and security gateway.
  Ensures controlled system initialization with full validation.
LastReviewed: "2025-10-28"

Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"
Version: "2.1.0"

Tech_Stack:
  Language: "Batch"
  Runtime: "Windows CMD"
  Platform: ["Windows"]
  Framework: null
  Protocols: []

Dependencies:
  - type: "Component"
    ref: "Gepetto.Security.Gateway"
  - type: "Service"
    ref: "PowerShell.7.4+"
  - type: "Package"
    ref: "pip:fastapi@0.104.1"

Relationships:
  - target: "Gepetto.Security.Gateway"
    type: "uses"
    description: "Validates access via POST /api/auth/validate with session token"
  - target: "PowerShell.7.4+"
    type: "depends_on"
    description: "Executes via pwsh.exe (PowerShell 7.4+) with -ExecutionPolicy Bypass"
  - target: "Ollama.Server"
    type: "depends_on"
    description: "Healthcheck GET /api/tags on 127.0.0.1:11434"

Usage_Context: "Startup: System initialization with security validation; triggered by user/scheduled task."
Test_Coverage: 85
Observed_By: ["Epoptis.Core.Observer"]
DocID: "9f2c3ad0b3f54f2c9a8d2a7e4a1b77a1"
Correlation_ID: null
Visibility: "Visible"
---
```

---

## 🎯 Subsystem Examples by System

### Gepetto
- `OS` - Operating System Layer
- `Core` - Core Services
- `Security` - Security Components

### CORDIS
- `Knowledge` - Knowledge management
- `Validation` - Epistemic validation
- `Evolution` - Knowledge evolution

### E3
- `Orchestration` - Multi-AI coordination
- `Review` - Code review automation
- `Testing` - Test automation

### M2
- `Translation` - System boundary translation
- `Filtering` - Knowledge filtering
- `Routing` - Request routing

### Epoptis
- `Observation` - System monitoring
- `Sensors` - Data collection
- `Analysis` - Pattern recognition

### MK
- `Decision` - Decision making
- `Curation` - Knowledge curation
- `Stewardship` - System care

---

## 📋 Migration Notes from V1.2.1

**Breaking Changes:**
1. **FilePath** now required for `DocType` in {Code, Config, Diagram}
2. **Owner** is now explicitly required (was implicit before)
3. **DocID** must match stricter regex `^[a-f0-9]{32,64}$`
4. **Summary** length limit enforced (≤320 chars or ≤3 sentences)

**New Fields:**
- **Usage_Context** (optional) - Provides usage scenarios

**Enhanced Guidance:**
- Relationships.description now has specific technical examples
- Inline documentation best practices added
- PowerShell 7.4+ is now the standard runtime reference

---

## ⚠️ Header-Exempt Files

The following files are **exempt from the Header Standard V1.2.2** and must NOT contain YAML headers:

### Third-Party Generated Files
```
Gepetto/venv/Scripts/activate.bat
Gepetto/venv/Scripts/Activate.ps1
```

**Reason:** Auto-generated by Python's `venv` module. Adding headers would break functionality.

### Configuration Files (Context-Dependent)
```
.gitignore
requirements.txt
requirements.lock
```

**Reason:** Standard format files that should remain in canonical form.

---

## 🛠️ Special Header Formats

### Batch/CMD Files (.bat, .cmd)

**Problem:** Windows CMD interprets YAML as commands, causing execution errors.

**Solution:** Use GOTO-Skip block to isolate header:

```batch
@echo off
setlocal enabledelayedexpansion
title Your Script Title

rem ===== Skip YAML header when executing =====
goto :START

:HEADER_YAML
---
Header_Standard: "V1.2.2"
Title: "Your Title"
[... rest of YAML header ...]
---
goto :EOF
rem ===== End of YAML header =====

:START
echo Starting script...
[... your actual batch code ...]
```

**How it works:**
1. `goto :START` jumps over the entire `:HEADER_YAML` section
2. YAML block is never executed by CMD
3. `goto :EOF` after YAML prevents fallthrough
4. Parsers can extract YAML between `:HEADER_YAML` and first `goto :EOF`

**Parser Regex:**
```regex
:HEADER_YAML\s*\n---(.*?)---\s*\ngoto :EOF
```

**Example:** `Gepetto/start_gepetto_launcher.bat`

---

**Maintainer:** Mirko Kubin  
**Version:** 1.2.2  
**LastUpdated:** 2025-10-31
