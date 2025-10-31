# 2.3_Templateinfo_Fileheader.md

---

## 🧩 **Header Standard V1.2.1 – Unified Epoptis Identity Envelope**

### **Mandatory Fields**

| Field | Type | Allowed Values / Description |
| --- | --- | --- |
| **Title** | `string` | ≤ 80 Zeichen, Satzfall, keine Emojis |
| **DocType** | `enum` | `Specification |
| **System** | `enum` | `Gepetto OS |
| **Subsystem** | `string` | Modul innerhalb von System, z. B. `Start |
| **Component** | `string` | Punktnotation `System.Subsystem.Name`, Pattern `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$` |
| **Layer** | `enum` | `Presentation |
| **Owner** | `string` | Verantwortliche Person / Einheit |
| **Maturity** | `enum` | `0 Seed |
| **Status** | `enum` | `Draft |
| **Summary** | `string (block)` | 1–3 Sätze |
| **LastReviewed** | `date` | ISO-Datum `YYYY-MM-DD` |
| **C4_Level** | `enum` | `System |
| **DocID** | `uuid / hash` | Stabile Datei-Identität |
| **Visibility** | `enum` | `Visible |

---

### **Optional Fields**

| Field | Type | Allowed Values / Description |
| --- | --- | --- |
| **Author** | `string` | Ursprünglicher Ersteller |
| **Created_Date** | `date` | Wird vom CI gesetzt |
| **Security_Level** | `enum` | `Public |
| **Criticality** | `enum` | `Low |
| **License** | `enum / string` | `Proprietary |
| **Version** | `string` | Code = SemVer `MAJOR.MINOR.PATCH` · Docs = `YYYY.MM.DD[.n]` |
| **Deprecated_Date** | `date` | Pflicht wenn `Status=Deprecated` |
| **Retired_Date** | `date` | Pflicht wenn `Status=Retired` |
| **CodeType** | `enum` | `Script |
| **FilePath** | `string` | Relativ zum Repo-Root (Unix-Style) |
| **Tech_Stack** | `object` | `{ Language, Runtime, Platform[], Framework, Protocols[] }` |
| **Dependencies** | `array[object]` | `{ type, ref }` mit `type ∈ {Component, Document, ADR, Package, Service, Dataset, ExternalSystem}` |
| **Relates_To** | `array[string]` | Querverweise (Repo-Pfad oder Name) |
| **Relationships** | `array[object]` | `{ target, type, description }` · `type ∈ {uses, depends_on, includes}` · `description` **empfohlen / Pflicht bei externen Zielen** |
| **Test_Coverage** | `integer` | 0 – 100 % |
| **Observed_By** | `array[string]` | Epoptis-Sensoren (z. B. `Epoptis.Core.Observer`) |
| **Correlation_ID** | `string / null` | Per Request/Flow-Trace · muss in Repo `null` sein (CI prüft) |

---

### **Beispiel (komplett konform V1.2)**

```yaml
---
Title: "Start Gepetto Secure Gateway"
DocType: "Code"
CodeType: "Script"
System: "Gepetto OS"
Subsystem: "Start"
Component: "Gepetto.Start.Launcher"
FilePath: "Gepetto_OS/start_gepetto_launcher.bat"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "Mirko Kubin"
Created_Date: "2025-08-15"         # CI-injected
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Primary launcher activating venv and security gateway.
LastReviewed: "2025-10-26"

# --- Optional: Security & Governance ---
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"

# --- Optional: Versioning & Lifecycle ---
Version: "2.1.0"
Deprecated_Date: null
Retired_Date: null

# --- Optional: Technical Context ---
Tech_Stack:
  Language: "Batch"
  Runtime: "Windows CMD"
  Platform: ["Windows"]
  Framework: null
  Protocols: []

# --- Optional: Dependencies & Relations ---
Dependencies:
  - type: "Component"
    ref: "Gepetto.Security.Gateway"
  - type: "Service"
    ref: "Windows.PowerShell"

Relates_To:
  - "Epoptis"
  - "docs/3.1_Gepetto_OS.md"

Relationships:
  - target: "Gepetto.Security.Gateway"
    type: "uses"
    description: "Initializes and validates access"   # required (uses)
  - target: "Windows.PowerShell"
    type: "depends_on"
    description: "Executes startup script"            # required (external)

# --- Optional: Observability & Identity ---
Test_Coverage: 85
Observed_By: ["Epoptis.Core.Observer"]
DocID: "9f2c3ad0b3f54f2c9a8d2a7e4a1b77a1"
Correlation_ID: null
Visibility: "Visible"
---

```

---

### **Kurz-Check CI-Regeln**

1. **Pflichtfelder vollständig und gültig**
2. **C4_Level = Pflicht** für `Code | Specification | Diagram | ADR | Config`
3. **description** in `Relationships` Pflicht, wenn `type ∈ {uses, depends_on}` und Target extern
4. **Correlation_ID = null im Repo** → Runtime füllt wert
5. **Deprecated_Date / Retired_Date** nur falls Status = `Deprecated | Retired`
6. **Version** CI-auto-injiziert (kein manueller Commit)
7. **Created_Date** ebenfalls vom CI gesetzt

---

Dieser Stand bildet die offizielle, erweiterte **V1.2-Basis**, auf der du künftig alle Dateien, Schema-Validatoren und CI-Lint-Checks ausrichten kannst.

---

# Header Standard V1.2 — Felder & Allowed Values

## Mandatory fields

1. **Title**
- Type: `string`
- Allowed: frei
- Regeln: <= 80 Zeichen, Satzfall, keine Emojis
1. **DocType**
- Type: `enum`
- Allowed:
    
    `Specification | Overview | Guide | Policy | Log | Philosophy | Code | Config | Diagram | Data | ADR | Test | CI`
    
1. **System**
- Type: `enum`
- Allowed:
    
    `Gepetto | CORDIS | E3 | M2 | Epoptis | MK | Infrastructure | Meta`
    
1. **Subsystem**
- Type: `string`
- Allowed: frei
- Regeln: Klarer Modulname, kein Dateiname, keine Nummernpräfixe
1. **Component**
- Type: `string`
- Allowed: Punktnotation
- Regex: `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$`
- Beispiel: `Gepetto.Start.Launcher`
1. **Layer**
- Type: `enum`
- Allowed:
    
    `Presentation | Orchestration | Validation | Data | Storage | Infrastructure`
    
1. **Owner**
- Type: `string`
- Allowed: frei (Person oder Einheit)
1. **Maturity**
- Type: `enum`
- Allowed: `0 - Seed | 1 - Concept | 2 - Draft | 3 - Review | 4 - Mature | 5 - Legacy`
- Optionaler Regex-Guard:  ^[0-5]\s-\s(?:Seed|Concept|Draft|Review|Mature|Legacy)$

1. **Status**
- Type: `enum`
- Allowed:
    
    `Draft | Active | Frozen | Deprecated | Retired`
    
1. **Summary**
- Type: `string` (Block `>` erlaubt)
- Allowed: frei, 1–3 Sätze
1. **LastReviewed**
- Type: `date`
- Pattern: `^\d{4}-\d{2}-\d{2}$` (YYYY-MM-DD)
1. **C4_Level**
- Type: `enum`
- Pflicht wenn `DocType ∈ {Code, Specification, Diagram, ADR, Config}`
- Allowed:
    
    `System | Container | Component`
    
1. **DocID**
- Type: `uuid/hash`
- Allowed:
    - Hex-Hash: `^[a-f0-9]{8,64}$`
    - oder UUID v4: `^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$`
1. **Visibility**
- Type: `enum`
- Allowed:
    
    `Visible | Hidden | Shadow | Synthetic`
    

---

## Optional fields

1. **Author**
- Type: `string`
- Allowed: frei
1. **Created_Date**
- Type: `date` (CI setzt)
- Pattern: `^\d{4}-\d{2}-\d{2}$`
1. **Security_Level**
- Type: `enum`
- Allowed:
    
    `Public | Internal | Restricted | Secret`
    
1. **Criticality**
- Type: `enum`
- Allowed:
    
    `Low | Medium | High`
    
1. **License**
- Type: `enum|string`
- Allowed (empfohlen, SPDX-konform):
    
    `Proprietary | MIT | Apache-2.0 | GPL-3.0 | BSD-3-Clause | MPL-2.0 | EPL-2.0 | Unlicense | Other`
    
- Wenn `Other`: freier SPDX-String erlaubt
1. **Version**
- Type: `string`
- Allowed:
    - **Code:** SemVer `^\d+\.\d+\.\d+$`
    - **Docs:** Date-based `^\d{4}\.\d{2}\.\d{2}(\.\d+)?$`
1. **Deprecated_Date**
- Type: `date`
- Allowed: wie `YYYY-MM-DD`
- Pflicht wenn `Status=Deprecated`
1. **Retired_Date**
- Type: `date`
- Allowed: wie `YYYY-MM-DD`
- Pflicht wenn `Status=Retired`
1. **CodeType**
- Type: `enum`
- Allowed:
    
    `Script | Component | Module | Service | Library | API | CLI | Tooling`
    
1. **FilePath**
- Type: `string`
- Allowed: repo-relativ, POSIX
- Regex: ^(?!/)(?!.*//)[a-zA-Z0-9_/.\-]+(?<!/)$
1. **Tech_Stack**
- Type: `object`
- Keys und Allowed:
    - `Language: string` (frei, z. B. Python, TypeScript, Batch)
    - `Runtime: string` (frei, z. B. Python 3.11, Node 20, .NET 8)
    - `Platform: array[enum]`
        
        Allowed: `Windows | Linux | macOS | WSL2 | Docker | Other`
        
    - `Framework: string|null` (frei)
    - `Protocols: array[enum|string]`
        
        Allowed: `HTTP | HTTPS | gRPC | WebSocket | SSH | SMTP | S3 | MQTT | Other`
        
1. **Dependencies**
- Type: `array[object]`
- Item schema:
    - Item schema: `{ type, ref }`, `type ∈ {Component, Document, ADR, Package, Service, Dataset, ExternalSystem}`
    - `ref` für `Package`:
        - `pip:requests==2.32.3`
        - `npm:axios@1.7.4`
        - `nuget:Newtonsoft.Json/13.0.3`
1. **Relates_To**
- Type: `array[string]`
- Allowed: freie, kurze Referenzen oder Repo-Pfade
1. **Relationships**
- Type: `array[object]`
- Item schema:
    - `target: string` (Component-Name oder externer Bezeichner)
    - `type ∈ {uses, depends_on, includes}`
    - `description`: **required**, wenn Target extern oder `type ∈ {uses, depends_on}`; sonst optional (CI-Warnung)
1. **Test_Coverage**
- Type: `integer`
- Range: `0..100`
1. **Observed_By**
- Type: `array[string]`
- Allowed: freie Sensor-/Observer-Namen
    
    Beispiel: `Epoptis.Core.Observer`
    
1. **Correlation_ID**
- Type: `string|null`
- Repo-Regel:  **`null` im Repo**
- Pattern (wenn gesetzt zur Laufzeit): ^[A-Z0-9][A-Z0-9_-]{6,64}$

---

## Beispiel-Header (V1.2.1, konform)

```yaml
---
Title: "Start Gepetto Secure Gateway"
DocType: "Code"
CodeType: "Script"
System: "M2"                               # "Membrane" würde auf M2 normalisiert
Subsystem: "Start"
Component: "M2.Start.Launcher"
FilePath: "M2/start_gepetto_launcher.bat"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Primary launcher activating venv and security gateway.
LastReviewed: "2025-10-26"

Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"
Version: "2.1.0"
Deprecated_Date: null
Retired_Date: null

Tech_Stack:
  Language: "Batch"
  Runtime: "Windows CMD"
  Platform: ["Windows"]
  Framework: null
  Protocols: []

Dependencies:
  - type: "Component"
    ref: "M2.Security.Gateway"
  - type: "Service"
    ref: "Windows.PowerShell"
  - type: "Package"
    ref: "pip:virtualenv==20.26.2"
  - type: "Package"
    ref: "npm:zx@7.2.3"

Relates_To:
  - "docs/3.1_Gepetto_OS.md"
  - "Epoptis"

Relationships:
  - target: "M2.Security.Gateway"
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

## CI-Kürzel ergänzt

- Fail, wenn `Maturity` nicht exakt `"N - Label"`Form hat.
- Warn, wenn `System: Membrane` statt `M2` im Header steht; Auto-Normalisierung aktiv.
- Fail, wenn `FilePath` Regex bricht oder Backslashes enthält.
- Warn, wenn `Package`Ref nicht dem Schema entspricht.
- Fail, wenn `Relationships.description` bei externem Ziel fehlt.

Das ist dein „production-ready“ Header. Wenn jetzt noch Chaos entsteht, liegt’s nicht am Schema, sondern daran, dass jemand heimlich Emojis in Titles schmuggelt.

- Pflichtfelder vollständig; alle Enums exakt; `C4_Level` Pflicht bei `Code | Specification | Diagram | ADR | Config`; `description` Pflicht bei externen oder uses/depends_on-Kanten; `Correlation_ID=null` im Repo; `Deprecated_Date/Retired_Date` nur wenn Status passend; Version/Created_Date bevorzugt CI-injiziert.

Wenn dir jetzt noch jemand ein fantasievolles neues Level wie „Pre-Mature“ reinmogeln will, scheitert er am Validator. Genau so soll es sein.