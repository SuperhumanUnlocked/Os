# 🧩 Header Standard V1.2.1 — Unified Epoptis Identity Envelope

## ✅ Pflichtfelder

| Feld | Typ | Beschreibung | Beispiel |
|------|-----|--------------|----------|
| **Header_Standard** | `string` | Schema-Version (immer zuerst!) | `V1.2.1` |
| **Title** | `string` | Klarer Name (≤80 Zeichen, keine Emojis) | `"Start Gepetto Secure Gateway"` |
| **DocType** | `enum` | Art des Dokuments | `Code` |
| **System** | `enum` | Hauptsystem | `Gepetto` |
| **Subsystem** | `string` | Modul im System | `Start` |
| **Component** | `string` | Punktnotation (Pattern: `System.Module.Name`) | `Gepetto.Start.Launcher` |
| **Layer** | `enum` | Architektur-Schicht | `Presentation` |
| **Owner** | `string` | Verantwortliche Person | `Mirko Kubin` |
| **Maturity** | `enum` | Reifegrad | `4 - Mature` |
| **Status** | `enum` | Aktueller Status | `Active` |
| **Summary** | `string` | Kurzbeschreibung (1-3 Sätze) | `Primary launcher...` |
| **LastReviewed** | `date` | Letztes Review (YYYY-MM-DD) | `2025-10-26` |
| **C4_Level** | `enum` | C4-Modell Ebene (Pflicht bei Code/Specs) | `Component` |
| **DocID** | `hash` | Eindeutige ID (32-64 Hex-Zeichen) | `9f2c3ad0b3f5...` |
| **Visibility** | `enum` | Sichtbarkeit im System | `Visible` |

---

## ⚙️ Optionale Felder

| Feld | Typ | Beschreibung | Beispiel |
|------|-----|--------------|----------|
| **Author** | `string` | Ursprünglicher Ersteller | `Mirko Kubin` |
| **Created_Date** | `date` | Erstelldatum (wird vom CI gesetzt) | `2025-08-15` |
| **Security_Level** | `enum` | Sicherheitsstufe | `Internal` |
| **Criticality** | `enum` | Kritikalität | `High` |
| **License** | `string` | Lizenz | `Proprietary` |
| **Version** | `string` | Code: SemVer / Docs: Date-based | `2.1.0` |
| **CodeType** | `enum` | Art des Codes (nur bei DocType=Code) | `Script` |
| **FilePath** | `string` | Pfad relativ zum Repo-Root (Unix-Style) | `Gepetto_OS/start.ps1` |
| **Tech_Stack** | `object` | Technologie-Details | siehe unten |
| **Dependencies** | `array` | Abhängigkeiten | siehe unten |
| **Relationships** | `array` | Beziehungen zu anderen Komponenten | siehe unten |
| **Test_Coverage** | `integer` | Testabdeckung (0-100%) | `85` |
| **Observed_By** | `array` | Epoptis-Sensoren | `["Epoptis.Core.Observer"]` |
| **Correlation_ID** | `null` | Muss im Repo `null` sein (Runtime-Wert) | `null` |

**Hinweis:** Alle Pfade repo-relativ, immer Forward-Slash (`/`), keine Backslashes.

---

## 📚 Erlaubte Werte (Enums)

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
*(Pflicht wenn DocType = Code, Specification, Diagram, ADR oder Config)*

### Visibility
```
Visible | Hidden | Shadow | Synthetic
```

### CodeType (optional, nur bei DocType=Code)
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

## 🔧 Komplexe Felder

### Tech_Stack (object)
```yaml
Tech_Stack:
  Language: "PowerShell"           # string (frei)
  Runtime: "PowerShell 7.4"        # string (frei)
  Platform: ["Windows"]            # array: Windows|Linux|macOS|WSL2|Docker|Other
  Framework: null                  # string oder null
  Protocols: ["HTTPS"]             # array: HTTP|HTTPS|gRPC|WebSocket|SSH|SMTP|...
```

### Dependencies (array of objects)

**Package-Refs müssen Schema `<registry>:<name>@<version>` folgen (pip:/npm:/nuget:).**

```yaml
Dependencies:
  - type: "Component"              # Component|Document|ADR|Package|Service|Dataset|ExternalSystem
    ref: "Gepetto.Security.Gateway"
  - type: "Package"
    ref: "pip:requests==2.32.3"    # Format: pip:|npm:|nuget:
  - type: "Service"
    ref: "Windows.PowerShell"
```

### Relationships (array of objects)

**Description ist PFLICHT bei externen Zielen und EMPFOHLEN bei allen Beziehungen (bessere Diagramme!).**

```yaml
Relationships:
  - target: "Gepetto.Security.Gateway"
    type: "uses"                   # uses|depends_on|includes
    description: "Initializes and validates access"
  - target: "Gepetto.Core.Logger"
    type: "depends_on"
    description: "Logs startup events"
```

---

## 🚨 CI Validierungsregeln

1. ✅ **Alle Pflichtfelder** müssen vorhanden sein
2. ✅ **Header_Standard** muss erste Zeile nach `---` sein
3. ✅ **C4_Level** ist Pflicht bei `Code | Specification | Diagram | ADR | Config`
4. ✅ **Relationships.description** ist Pflicht bei externen Zielen und `type: uses/depends_on`
5. ✅ **Correlation_ID** muss im Repo `null` sein
6. ✅ **Maturity** muss exakt dem Pattern `N - Label` folgen
7. ✅ **FilePath** darf keine Backslashes enthalten (nur `/`)
8. ✅ **Component** muss Pattern `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$` folgen
9. ⚠️ **Warning:** wenn `Package` nicht dem Schema `registry:name@version` folgt

---

## 📝 Vollständiges Beispiel

```yaml
---
Header_Standard: "V1.2.1"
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
LastReviewed: "2025-10-26"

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
    ref: "Windows.PowerShell"

Relationships:
  - target: "Gepetto.Security.Gateway"
    type: "uses"
    description: "Initializes and validates access"
  - target: "Windows.PowerShell"
    type: "depends_on"
    description: "Executes startup script"

Test_Coverage: 85
Observed_By: ["Epoptis.Core.Observer"]
DocID: "9f2c3ad0b3f54f2c9a8d2a7e4a1b77a1"
Correlation_ID: null
Visibility: "Visible"
---
```

---

## 🎯 Subsystem-Beispiele nach System

### Gepetto
- `OS` - Operating System Layer
- `Core` - Core Services
- `Security` - Security Components

### CORDIS
- `Knowledge` - Wissensmanagement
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

**Maintainer:** Mirko Kubin  
**Version:** 1.2.1  
**LastUpdated:** 2025-10-26
