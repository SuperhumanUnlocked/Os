# WP_BL-032 — Design Document

**Version:** v1.0.0
**Datum:** 2026-04-17
**Parent:** `Workspace/WP_BL-032.md` v1.1.0 (approved)
**Scope:** Implementierungs-konkrete Vorlage für AP-a1 (Schema + Dataclasses + Store) und AP-a2 (Migration). **Keine Konzept-Wiederholung** — das WP-Dokument bleibt maßgeblich für Architektur-Entscheidungen.
**Status:** Draft (for AP-a0)
**Branch:** `feature/bl-032-source-of-truth`

---

## 1. Purpose

Dieses Dokument schärft die noch nicht code-reifen Stellen aus `WP_BL-032.md`. Alle Entscheidungen hier sind durch Execution-Vorbereitung in Chat 1 getroffen; Abweichung = Scope Escalation gemäß master.md §2.

**Reichweite:**
- AP-a1: Schema-Erweiterung + Dataclasses + Store-Methoden (dieser Chat, ausführbar)
- AP-a2: Backfill-Migration (Chat 2, Pseudocode hier als Vorlage)
- Nicht: AP-a3, AP-b*, AP-c* (spätere Chats)

---

## 2. Schema-DDL (exakt)

Neuer `_SCHEMA_SQL`-Block in `store.py`, additiv zum bestehenden Schema. Die bestehenden `models`- und `runtime_instances`-Tabellen bleiben in AP-a1 unverändert bis auf ein ADD COLUMN an `runtime_instances`.

### 2.1 `devices` (neu)

```sql
CREATE TABLE IF NOT EXISTS devices (
    device_id       TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    host            TEXT NOT NULL,
    port            INTEGER NOT NULL,
    type            TEXT NOT NULL CHECK(type IN ('local', 'remote')),
    registered_at   TEXT NOT NULL
);
```

**Begründung pro Feld:**

| Feld | Typ | Pflicht | Kommentar |
|------|-----|---------|-----------|
| `device_id` | TEXT PK | ✅ | Konvention `local1`, `local2`, …; stabil über Hardware-Wechsel |
| `display_name` | TEXT NOT NULL | ✅ | Für UI. Beispiele: "Home ProArt P16", "DGX Spark" |
| `host` | TEXT NOT NULL | ✅ | IP oder Hostname; wird später von M² zur Endpoint-Resolution verwendet |
| `port` | INTEGER NOT NULL | ✅ | Agent-Port (nicht Runtime-Port — der lebt auf `profiles`) |
| `type` | TEXT NOT NULL + CHECK | ✅ | Nur `local` oder `remote`. CHECK auf DB-Ebene weil Enum-Wert, nicht Regex |
| `registered_at` | TEXT NOT NULL | ✅ | ISO-Timestamp, gesetzt durch `add_device` |

**Bewusst nicht enthalten:** Kein `status`-Feld (Live-State gehört zu `runtime_instances`), keine Hardware-Specs (GPU, VRAM — gehört in künftiges Fact-Sheet-System), keine Kapazitäts-Reservierung (out of scope).

### 2.2 `profiles` (neu)

```sql
CREATE TABLE IF NOT EXISTS profiles (
    profile_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_alias           TEXT NOT NULL UNIQUE,
    device_id               TEXT NOT NULL
                            REFERENCES devices(device_id) ON DELETE RESTRICT,
    model_alias             TEXT NOT NULL,

    -- Scraped from script headers (populated by sync-parser, AP-b3)
    model_handle            TEXT NOT NULL,
    runtime                 TEXT NOT NULL,
    container_image         TEXT,
    port                    INTEGER,
    cli_flags_json          TEXT NOT NULL DEFAULT '[]',

    -- Authored via CLI (`admin update-profile`)
    display_name            TEXT,
    fc_parser               TEXT,
    max_tokens_default      INTEGER,
    context_allowed_json    TEXT NOT NULL DEFAULT '[]',
    capabilities_json       TEXT NOT NULL DEFAULT '{}',
    worker_capable          INTEGER NOT NULL DEFAULT 0,
    chat_template           TEXT,
    reasoning_parser        TEXT,
    quirks_json             TEXT NOT NULL DEFAULT '{}',

    -- Sync metadata
    last_synced_at          TEXT,
    registered_at           TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_profiles_device_id ON profiles(device_id);
CREATE INDEX IF NOT EXISTS idx_profiles_model_alias ON profiles(model_alias);
```

**Begründung strukturell:**

- `profile_id INTEGER PRIMARY KEY AUTOINCREMENT` — interner Anker, in Consumer-Code nie sichtbar. AUTOINCREMENT verhindert Wiederverwendung gelöschter IDs (verhindert Audit-Log-Verwechslung nach Delete+Re-Add).
- `profile_alias TEXT NOT NULL UNIQUE` — externer Identifier. Unique-Constraint erzwingt Kollisions-Resolution via Quant-Suffix (WP §2.1a).
- `ON DELETE RESTRICT` auf `device_id` — Device-Delete fails wenn Profile existieren (Q2-Entscheidung).
- Alias-Regex **nicht** als CHECK-Constraint — Store-Level-Validierung per Q3-Entscheidung. DDL bleibt portabel.
- Zwei Indizes: auf `device_id` (häufiger List-Filter durch UI), auf `model_alias` (UI-Gruppierung).

**Booleans:** SQLite hat keinen nativen BOOL-Typ. Konvention: `INTEGER NOT NULL DEFAULT 0`, Werte nur `0`/`1`. `worker_capable` folgt dieser Konvention.

**DEFAULT '[]' / '{}' für JSON-Felder:** erlaubt `INSERT` ohne explizites JSON-Angabe; Store liefert immer wohlgeformtes JSON.

### 2.3 `runtime_instances` (ALTER)

```sql
ALTER TABLE runtime_instances
    ADD COLUMN profile_id INTEGER
        REFERENCES profiles(profile_id) ON DELETE RESTRICT;
```

- Spalte ist **nullable** (SQLite ALTER ADD COLUMN ohne DEFAULT produziert nullable Spalte).
- Bestandsdaten bleiben funktional; `profile_id` ist NULL für alle 22 existierenden Zeilen nach AP-a1.
- Wird durch AP-a2-Migration gesetzt.
- Bestehende Spalte `runtime_profile_id TEXT PRIMARY KEY` bleibt unberührt — wird in AP-c3 entfernt.

### 2.4 PRAGMA foreign_keys

SQLite erzwingt FK-Constraints nur bei aktivem `PRAGMA foreign_keys = ON`. Aktueller Stand in `store.py` prüfen (AP-a1-Startstep): ist das Pragma in `RegistryStore.__init__` oder `_connect()` bereits gesetzt? Wenn ja: RESTRICT ist DB-enforced. Wenn nein: entweder aktivieren (empfohlen) oder RESTRICT-Semantik zusätzlich in Store-Methoden prüfen.

**AP-a1-Task:** Verify + aktivieren falls nicht vorhanden. Keine Scope-Expansion — die bestehenden `runtime_instances.model_id → models(model_id)` FK profitiert auch davon.

---

## 3. JSON-Feld-Schemas

Alle JSON-Strings werden in Dataclass-`@property`-Methoden als Dict/List geparst (analog zum bestehenden `.capabilities_dict`-Pattern).

### 3.1 `cli_flags_json`

**Typ:** `list[str]` — flache Argument-Liste im subprocess-Array-Stil.

```json
[
  "--gpu-memory-utilization", "0.90",
  "--tool-call-parser", "hermes",
  "--max-model-len", "32768"
]
```

**Begründung:** Gleiche Form wie `subprocess.run`-args; keine Interpretation durch Registry — Registry speichert nur, der Consumer (Script-Generator oder Spark Agent) verwendet.

### 3.2 `context_allowed_json`

**Typ:** `list[int]` — erlaubte Stufen für `max_tokens` (BL-025-Konzept).

```json
[2048, 4096, 8192, 16384, 32768]
```

**Begründung:** Sortierte Ganzzahl-Liste. UI-Dropdown-Werte. Leere Liste = nicht eingeschränkt (Consumer-Regel, nicht Schema-Regel).

### 3.3 `capabilities_json` (Triple-State per Q5)

**Typ:** `dict[str, bool | null]` — **`null` bedeutet "noch nicht evaluiert"**, nicht "false".

```json
{
  "tools":     true,
  "reasoning": false,
  "streaming": true,
  "vision":    null
}
```

**Begründung:** Trennt "geprüft + negativ" von "unbekannt". Wichtig für Epoptis-Integration (BL-001): automatisierte Evaluation kann `null` → `true`/`false` aktualisieren, bereits geprüfte Werte nicht überschreiben.

**Bekannte Keys (Vertrag):** `tools`, `reasoning`, `streaming`, `vision`. Weitere können ergänzt werden; Consumer behandeln unbekannte Keys als `null`.

### 3.4 `quirks_json` (Contract-Keys snake_case, Values human-readable)

**Typ:** `dict[str, str | int | float | bool]` — Schlüssel sind Maschinen-Vertrag, Werte sind Konfiguration.

```json
{
  "chat_template_required":   "qwen3_nonthinking.jinja",
  "fc_broken_above_context":  16000,
  "slow_response_time_sec":   15
}
```

**Konvention:**

- **Schlüssel**: snake_case, stabil, Code reagiert explizit darauf (z.B. `if "fc_broken_above_context" in quirks: …`).
- **Wert**: was menschlich aussagt, *was* das Quirk ist (Pfad, Zahl-Schwelle, Flag).
- Unbekannte Schlüssel werden still ignoriert — Forward-Compat.

**Katalog bekannter Keys (initial, erweiterbar):** `chat_template_required`, `fc_broken_above_context`, `slow_response_time_sec`, `requires_warmup`, `gpu_memory_override`. Dieser Katalog wandert in einen separaten Doc-String oder Fact-Sheet-Abschnitt beim Parser-Ausbau (AP-b2).

---

## 4. Alias-Format-Regeln

### 4.1 Regex (Ausführung im Store)

```python
PROFILE_ALIAS_REGEX = re.compile(r'^[a-z0-9]+\.[a-z]+\.[a-z0-9]+(\.[a-z0-9]+)?$')
```

**Erlaubt:**
- Ebene 1 (`device_id`): Kleinbuchstaben + Ziffern, 1+ Zeichen
- Ebene 2 (`runtime`): nur Kleinbuchstaben, 1+ Zeichen (Ausschluss von Ziffern verhindert Verwechslung mit Port-Suffixen)
- Ebene 3 (`model_alias`): Kleinbuchstaben + Ziffern
- Ebene 4 (`quant_suffix`, optional): Kleinbuchstaben + Ziffern

**Nicht erlaubt:** Großbuchstaben, Bindestrich, Unterstrich, Umlaute, leere Segmente, mehr als 4 Ebenen.

### 4.2 Kollisions-Handling (AP-a2-Algorithmus)

Gegeben eine Menge von `runtime_instance`-Zeilen mit abgeleiteten `(device_id, runtime, model_alias)`:

```
1. Für jede Zeile Kandidaten-Alias mit 3 Ebenen generieren
2. Kandidaten zählen: wenn (d, r, m) mehrfach → Kollision
3. Bei Kollision: für ALLE kollidierenden Zeilen quant_suffix aus
   models.quantization ableiten (lowercase, z.B. "NVFP4" → "nvfp4")
4. Alias wird 4-Ebenen: {d}.{r}.{m}.{quant_suffix}
5. Wenn auch 4-Ebenen noch kollidiert: hard fail mit Hinweis an Operator
```

**Beispiele aus DB-Ist-Stand:**

| model_id | quantization | Kollision? | Erzeugter profile_alias |
|---|---|---|---|
| `nvidia/Qwen3-32B-NVFP4` | `FP4` | nein | `local2.vllm.qwen32b` |
| `nvidia/Qwen3-8B-NVFP4` | `FP4` | **ja** | `local2.vllm.qwen8b.nvfp4` |
| `nvidia/Qwen3-8B-FP8` | `FP8` | **ja** | `local2.vllm.qwen8b.fp8` |
| `qwen3-14b` (Ollama) | `native` | nein | `local2.ollama.qwen14b` |

### 4.3 `model_alias`-Ableitung aus `model_handle`

Regel: **Organisation + Quantisierungs-Hinweise strippen, lowercase.**

```
nvidia/Qwen3-32B-NVFP4   → qwen32b
nvidia/Qwen3-8B-FP8      → qwen8b
meta-llama/Llama-3.1-70B → llama70b
qwen3-14b                → qwen14b      (Ollama-Stil, kein Vendor-Prefix)
```

Algorithmus (für AP-a2):
1. Split on `/`, letzten Teil nehmen
2. Remove suffix-Pattern `-(NVFP4|FP8|FP4|W8A8|GPTQ|AWQ|Q4_K_M|Q5_K_M|native)$` (case-insensitive)
3. Remove hyphens, dots
4. Lowercase

**Ambiguous case:** `Qwen3-32B` → `qwen32b` (OK) oder `qwen3-32b` → `qwen332b`? Step 3 entfernt Hyphens → `qwen332b` wäre das Ergebnis ohne Sonderbehandlung. Deshalb: Step 2 erweitern um Versionsnummern stripping (`Qwen3` → `Qwen`, `Llama-3.1` → `Llama`). Finale Regel:

```python
# Pseudocode
name = handle.split('/')[-1]             # "Qwen3-32B-NVFP4"
name = re.sub(r'-(NVFP4|FP8|FP4|...)$', '', name, flags=re.I)  # "Qwen3-32B"
name = re.sub(r'^([A-Za-z]+)[0-9.]+', r'\1', name)             # "Qwen-32B"
name = name.replace('-', '').replace('.', '').lower()          # "qwen32b"
```

**Trade-off:** diese Regel ist heuristisch; wenn ein Modell ein unkonventionelles Naming hat, produziert sie Unsinn. AP-a2 muss daher Operator-Override zulassen (Kommandozeilen-Flag `--alias-override model_id=alias_string`).

---

## 5. FK-Kaskaden-Regeln (Matrix)

| Parent | Child | Action | Begründung |
|--------|-------|--------|------------|
| `devices.device_id` | `profiles.device_id` | **ON DELETE RESTRICT** | Device-Löschung darf keine Profile silent verlieren |
| `profiles.profile_id` | `runtime_instances.profile_id` | **ON DELETE RESTRICT** | Konsistent mit heutiger `models`→`instances`-Regel |
| `models.model_id` | `runtime_instances.model_id` | unchanged (NO ACTION) | Bleibt wie bisher bis AP-c3 |

**Semantik RESTRICT:** DELETE auf Parent schlägt fehl (SQLite Error), wenn Child-Zeilen existieren. Kein Silent-CASCADE, kein SET NULL.

**Store-Level-Zusatzprüfung:** `delete_device` und `delete_profile` prüfen zuerst proaktiv auf Referenzen und liefern klare Python-Exception-Messages statt generische SQLite-Errors. Gleiche Pattern wie bestehende `delete_model`.

---

## 6. Store-Methoden-Signaturen (AP-a1-Deliverable)

Alle Methoden in `RegistryStore`-Klasse, konsistent mit bestehendem Stil (Dataclass-In, Dataclass-Out, Partial-Update via `**fields`).

### 6.1 Device CRUD

```python
def add_device(self, device: Device) -> None:
    """Insert device. Raises ValueError on duplicate device_id."""

def get_device(self, device_id: str) -> Optional[Device]:
    """Lookup by PK. Returns None if not found."""

def list_devices(self) -> list[Device]:
    """All devices, ordered by device_id."""

def update_device(self, device_id: str, **fields) -> bool:
    """Partial update. Returns True if row updated, False if not found.
    Forbidden fields: device_id, registered_at (PK/immutable)."""

def delete_device(self, device_id: str) -> bool:
    """Delete. Raises ValueError if profiles reference this device.
    Returns True if deleted, False if not found."""
```

### 6.2 Profile CRUD

```python
def add_profile(self, profile: Profile) -> int:
    """Insert profile. Returns generated profile_id.
    Validates profile_alias against PROFILE_ALIAS_REGEX.
    Raises ValueError on invalid alias or duplicate alias."""

def get_profile_by_id(self, profile_id: int) -> Optional[Profile]:
    """Lookup by internal PK."""

def get_profile_by_alias(self, profile_alias: str) -> Optional[Profile]:
    """Lookup by external identifier — primary read path for M²/S5/UI."""

def list_profiles(self) -> list[Profile]:
    """All profiles, ordered by profile_alias."""

def list_profiles_by_device(self, device_id: str) -> list[Profile]:
    """Filter by device. Ordered by profile_alias."""

def update_profile(self, profile_id: int, **fields) -> bool:
    """Partial update. Validates profile_alias if touched.
    Forbidden fields: profile_id, registered_at."""

def delete_profile(self, profile_id: int) -> bool:
    """Delete. Raises ValueError if runtime_instances reference this profile."""
```

### 6.3 Was NICHT in AP-a1

- Keine neuen `InstanceWithProfile`-Join-Views (AP-c1 entscheidet, was Consumer brauchen)
- Keine Bridge-Enforcement in `add_instance` / `update_instance` (Q4: erst AP-a2)
- Keine Änderungen an `add_instance`-Signatur (`profile_id` als optionales kwarg wird in AP-a2 ergänzt, nicht jetzt)
- Keine `sync_profile_from_script`-Methode (AP-b3)

---

## 7. Dataclass-Änderungen (AP-a1)

### 7.1 Neu in `models.py`

```python
@dataclass(frozen=True)
class Device:
    device_id: str
    display_name: str
    host: str
    port: int
    type: str                   # "local" | "remote"
    registered_at: str

@dataclass(frozen=True)
class Profile:
    profile_id: int
    profile_alias: str
    device_id: str
    model_alias: str
    model_handle: str
    runtime: str
    registered_at: str

    # All remaining fields optional with defaults
    container_image: Optional[str] = None
    port: Optional[int] = None
    cli_flags_json: str = "[]"
    display_name: Optional[str] = None
    fc_parser: Optional[str] = None
    max_tokens_default: Optional[int] = None
    context_allowed_json: str = "[]"
    capabilities_json: str = "{}"
    worker_capable: bool = False
    chat_template: Optional[str] = None
    reasoning_parser: Optional[str] = None
    quirks_json: str = "{}"
    last_synced_at: Optional[str] = None

    @property
    def cli_flags(self) -> list[str]: ...
    @property
    def context_allowed(self) -> list[int]: ...
    @property
    def capabilities(self) -> dict[str, Optional[bool]]: ...
    @property
    def quirks(self) -> dict[str, Any]: ...

@dataclass(frozen=True)
class ProfileWithDevice:
    """Joined view for UI/M²: Profile + Device.host/port resolution."""
    # Profile fields copied + Device fields flattened
    # (exakte Liste in Implementierung — follows InstanceWithModel-Pattern)
```

### 7.2 Erweiterung `RuntimeInstance` (Q1-Entscheidung)

**Additive Ergänzung:**

```python
@dataclass(frozen=True)
class RuntimeInstance:
    # … alle bestehenden Felder unverändert …
    profile_id: Optional[int] = None    # NEU — Bridge-Link zu profiles
```

**Konsequenzen:**
- Alle 262 bestehenden Tests bleiben grün (Default-Value).
- Neue Store-Methoden können `RuntimeInstance` aus DB mit `profile_id` bauen, sobald AP-a2 Migration die Spalte gefüllt hat.
- `InstanceWithModel` erhält dieselbe Ergänzung parallel.

**Rationale für Q1-Umklassifizierung zu Kategorie 2:** Ohne dieses Feld kann die Bridge-Semantik aus §2.4 nicht durchgesetzt werden — Store müsste entweder Raw-Dicts zurückgeben (bricht Dataclass-Konvention) oder parallele `RuntimeInstanceV2` einführen (API-Split). Additive Erweiterung ist das minimale invasive Mittel.

---

## 8. Bridge-Strategie-Details

### 8.1 Phasen-Matrix

| Phase | `runtime_profile_id` | `profile_id` | Legacy-Write | Neu-Write | Enforcement |
|-------|----------------------|--------------|--------------|-----------|-------------|
| Vor AP-a1 | Read + Write | n/a | ✅ | n/a | — |
| Nach AP-a1, vor AP-a2 | Read + Write | Read (alle NULL) | ✅ | Via neue Methoden | — (keine Kollision) |
| Nach AP-a2, vor AP-c3 | **Read only** | Read + Write | **❌** | ✅ | Store-Level (AP-a2) |
| Nach AP-c3 | Spalte entfernt | Sole identifier | n/a | ✅ | Schema-Migration |

### 8.2 Enforcement-Ort: Application-Level (store.py), nicht DB

**Begründung:**
- SQLite-Trigger sind portabel schwach dokumentiert und opak für Debugging.
- View-basierte Read-Only-Spalte verdoppelt Query-Komplexität.
- Store-Level-Guards liefern klare Python-Exceptions mit Call-Stack.

**Mechanik (Vorschau AP-a2, nicht AP-a1):**

```python
# add_instance / update_instance — wird in AP-a2 ergänzt
if not _migration_complete(): 
    pass  # Legacy writes weiter erlaubt
elif "runtime_profile_id" in fields and "profile_id" not in fields:
    raise ValueError(
        "Legacy identifier 'runtime_profile_id' is read-only after AP-a2. "
        "Use profile_id with FK to profiles table."
    )
```

`_migration_complete()` = boolean flag, gesetzt am Ende von `migrate_bl032.py`. Details in AP-a2-Design.

### 8.3 Was AP-a1 **nicht** implementiert

- Keine `_migration_complete()`-Funktion
- Keine Bridge-Guards in bestehenden Methoden
- Keine Write-Restrictions

AP-a1 fügt nur das Gerüst hinzu (Tabellen + neue FK-Spalte + neue Dataclasses + neue Methoden). Der Switch-Flip passiert in AP-a2.

---

## 9. Migration-Pseudocode (AP-a2-Vorlage)

Nicht Scope AP-a1. Hier zur Transparenz, damit Schema-Entscheidungen in AP-a1 migrations-tauglich sind.

```
# migrate_bl032.py — einmalige Migration, nicht in Build-Chain

1. PREFLIGHT
   - Backup: cp registry.db registry.db.pre-bl032.bak
   - Assert Schema hat devices + profiles Tabellen + runtime_instances.profile_id (AP-a1 done)
   - Assert alle 22 runtime_instances haben device="spark"

2. INSERT devices
   - add_device(Device(device_id="local2", display_name="DGX Spark",
                        host=<from runtime.json GEPETTO_SPARK_HOST>,
                        port=8000, type="remote", registered_at=NOW))

3. LOAD Legacy-Config
   - exec_profiles = load_yaml("Gepetto/EC/workerbee/profiles/execution_profiles.yaml")
   - worker_gov = load_yaml("Gepetto/MK/policies/worker_governance.yaml")

4. BUILD profile candidates
   FOR EACH ri IN list_instances():
       m = get_model(ri.model_id)
       candidate = {
           "model_handle":  ri.model_id,
           "runtime":       ri.runtime,
           "device_id":     "local2",           # from device mapping above
           "model_alias":   derive_model_alias(ri.model_id),   # §4.3
           "container_image": ri.container_image,
           "port":          ri.port,
           "cli_flags_json": derive_cli_flags(exec_profiles.get(ri.model_id)),
           "display_name":  m.display_name,
           "fc_parser":     exec_profiles.get(ri.model_id, {}).get("parser"),
           "chat_template": exec_profiles.get(ri.model_id, {}).get("chat_template"),
           "reasoning_parser": exec_profiles.get(ri.model_id, {}).get("reasoning_parser"),
           "max_tokens_default": worker_gov.get(ri.model_id, {}).get("max_tokens"),
           "context_allowed_json": worker_gov.get(ri.model_id, {}).get("context_allowed", []),
           "capabilities_json": merge_capabilities(ri.capabilities, exec_profiles.get(ri.model_id)),
           "worker_capable": bool(worker_gov.get(ri.model_id, {}).get("worker_capable", False)),
           "quirks_json":   derive_quirks(exec_profiles.get(ri.model_id)),
       }
       candidates.append((ri, candidate))

5. ALIAS-GENERIERUNG mit Kollisions-Detektion
   - 3-Ebenen-Aliasse generieren
   - Duplikate identifizieren → alle Duplikate mit 4-Ebenen-Quant-Suffix
   - Final: jede (ri, profile_alias) ist unique

6. INSERT profiles
   FOR EACH (ri, candidate, alias) IN resolved:
       profile_id = add_profile(Profile(profile_alias=alias, ...candidate...))
       ri_to_profile_id[ri.runtime_profile_id] = profile_id

7. LINK runtime_instances
   FOR EACH ri_id, pid IN ri_to_profile_id:
       update_instance(ri_id, profile_id=pid)

8. VERIFY
   - assert list_instances() all have profile_id IS NOT NULL
   - assert count(profiles) == count(runtime_instances)
   - assert no alias duplicates

9. ACTIVATE BRIDGE
   - write marker file or DB metadata row: bl032_migration_complete=1
   - Future Store writes enforce bridge per §8.2

10. LOG SUMMARY
    - Print: devices_inserted, profiles_inserted, aliases_with_quant_suffix
```

**Idempotenz:** Wenn `bl032_migration_complete=1` bereits gesetzt: Skript prüft Konsistenz, modifiziert nichts, Exit 0. Operator kann ohne Angst neu starten.

**Rollback:** `cp registry.db.pre-bl032.bak registry.db` + `git revert`.

---

## 10. Test-Coverage-Outline (AP-a4-Vorlage)

Erweitert `Gepetto/EC/registry/tests/test_store.py`, ~30 neue Tests.

| Cluster | Tests | Abdeckung |
|---------|-------|-----------|
| Device CRUD | 6 | add, get, list, update, delete (ok + FK-block), type-CHECK-violation |
| Profile CRUD | 8 | add, get_by_id, get_by_alias, list, list_by_device, update, delete (ok + FK-block), autoincrement-behavior |
| Alias-Validierung | 6 | 3-Ebenen-valid, 4-Ebenen-valid, Großbuchstaben-invalid, Sonderzeichen-invalid, zu-wenig-Ebenen-invalid, zu-viele-Ebenen-invalid |
| Unique-Constraint | 3 | Duplikat-Alias rejected, verschiedene Quant-Suffixe akzeptiert, Case wird nicht als Unterscheidung behandelt (alles lowercase) |
| FK-Kaskaden | 4 | delete Device mit Profile → RESTRICT, delete Profile mit Instance → RESTRICT, orphan Profile möglich nach Instance-Delete |
| JSON-Property-Parsing | 3 | cli_flags leer/gefüllt, capabilities null-triple-state, quirks unbekannter Key |
| Regressions-Sanity | — | Alle 262 Bestandstests müssen grün bleiben |

**Ziel-Baseline nach AP-a4:** 262 → ~292 passed in registry. Gesamt 1036 → ~1066.

---

## 11. Notes für spätere Revision

Während der Design-Arbeit aufgekommen, bewusst nicht jetzt adressiert:

| Note | Kontext |
|------|---------|
| `model_alias`-Ableitung ist heuristisch | §4.3 — AP-a2 braucht Operator-Override für edge cases |
| Quirks-Key-Katalog separat dokumentieren | §3.4 — gehört in Fact-Sheet oder dedizierten Doc-String bei AP-b2 |
| `capabilities_json` Key-Katalog | §3.3 — wie oben; plus: soll Epoptis später Schema-Validierung durchführen? (BL-001) |
| `devices.host` vs. `runtime.json GEPETTO_SPARK_HOST` | §9 Schritt 2 — Quelle der Wahrheit für host? AP-a2 muss entscheiden, heute wird `local2.host` erst in AP-a2 beim Bootstrap gesetzt |
| Schema-Version-Bump | `SCHEMA_VERSION` in store.py ist aktuell 1 — AP-a1 sollte auf 2 bumpen, Migration-Skript reagiert darauf |

---

## 12. Explizit **nicht** in AP-a1

Zur Vermeidung von Scope Creep — Referenz gegen handoff §6:

- Datenmigration (AP-a2)
- MK clients.yaml erweitern (AP-a3)
- Sync-Parser oder Script-Metadata-Block (Chat 3/4)
- Consumer-Code-Änderungen (M², S5, Router, UI)
- Löschen alter Dateien (`execution_profiles.yaml`, `worker_governance.yaml`)
- Bridge-Enforcement in bestehenden Store-Methoden
- Neue Admin-CLI-Commands (AP-b3/b4)
- Spec-Generator-Update (AP-b5)

---

## 13. Akzeptanzkriterien AP-a0 (dieser Doc)

- [x] Schema-DDL für `devices` + `profiles` + ALTER `runtime_instances` exakt spezifiziert
- [x] FK-Kaskaden-Matrix mit RESTRICT-Begründung
- [x] Alias-Regex + Kollisions-Algorithmus + Beispiele aus DB-Ist-Stand
- [x] JSON-Feld-Schemas für alle vier JSON-Felder inklusive Null-Triple-State
- [x] Store-Methoden-Signaturen (10 neue Methoden) mit Error-Semantik
- [x] Dataclass-Änderungen inklusive Q1-Klärung (Kategorie 2)
- [x] Bridge-Strategie mit Phasen-Matrix und Enforcement-Ort
- [x] Migration-Pseudocode als AP-a2-Vorlage (nicht Scope AP-a1)
- [x] Test-Coverage-Outline für AP-a4
- [x] Notes für spätere Revision gesammelt
- [x] Scope-Guards gegen Over-Engineering in AP-a1

Nächster Schritt: Commit AP-a0 (Design-Doc), dann AP-a1 (Code).
