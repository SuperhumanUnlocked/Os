# WP_BL-032 — Design Document

**Version:** v1.2.1
**Datum:** 2026-04-18
**Parent:** `Workspace/WP_BL-032.md` v1.2.1 (approved)
**Scope:** Implementierungs-konkrete Vorlage für AP-a1 (Schema + Dataclasses + Store) und AP-a2 (Big-Bang-Migration).
**Status:** Ready for AP-a2 execution
**Branch:** `feature/bl-032-source-of-truth`

---

## Changelog v1.2.0 → v1.2.1 (AP-a2 Pre-Flight Review)

Fünf Entscheidungen nach Chat-2-Inspektion der Live-DB (22 Profile) und Triangle-Review (ChatGPT + Gemini):

- **§4.3 Override-Map statt Heuristik** — Für die 22 bestehenden Profile wird eine explizite Kurator-Map verwendet. Die Regex-Heuristik aus v1.2.0 funktioniert für saubere HF-Namen (Qwen3-*, gpt-oss-*), versagt aber bei historisch gewachsenem Namens-Chaos (`NVIDIA-Nemotron-3-Nano-30B-A3B-FP8`, `qwen2.5:72b-instruct`, `Llama-4-Scout-17B-16E-Instruct`). Override-Map ist deterministisch, review-fähig, und macht jede Alias-Entscheidung explizit. Siehe neue Anlage A.
- **Generations-Marker im `model_alias` erhalten** — Qwen 2.5 und Qwen 3 dürfen NICHT denselben `model_alias=qwen32b` bekommen. Gleiches gilt für Llama 3.1 vs 3.3 vs 4. Regel: Major-(oder Major.Minor-)Version bleibt Teil des Alias (`qwen2532b`, `qwen332b`, `llama318b`, `llama3370b`, `llama4scout17b`). Bewusste Entscheidung: „ugly is better than wrong".
- **§9 Schritt 3: `--device-host` als Pflicht-CLI-Flag** — Kein stiller Fallback auf `127.0.0.1`. Migration-Skript bricht ohne `--device-host` ab. Spark-IP wird bewusst vom Operator gesetzt, nicht aus `runtime.json` geraten.
- **`sync_ollama_instances` in AP-a2 umbauen** — Bestehende Methode keyed Ollama-Instances als `f"ollama-{model_id}"`. Nach AP-a2 muss das auf `local2.ollama.<model_alias>` umgestellt werden. Nicht separater AP, weil Tests sonst rot werden.
- **Admin-CLI minimal portieren** — Nur `list` und `show` auf neues Schema. `add-instance`, `generate-specs`, `export`, `import` bleiben `xfail(strict=True)` mit explizitem AP-Verweis (AP-b3/b4/b5). Verhindert Scope-Creep in AP-a2.

Kein Struktur-Bruch, keine API-Änderung — nur Schärfung der Migrations-Inputs und der Consumer-Grenzen.

---

## Changelog v1.1.0 → v1.2.0 (AP-a1 Pre-Flight Cross-Review)

Zwei Härtungen durch Cross-Review (ChatGPT + Gemini) vor AP-a1-Start:

- **`Device.port` nullable** statt `NOT NULL` — Dummy-Ports sind semantischer Dreck. Port wird erst dort validiert, wo er wirklich gebraucht wird (Connect-Time). Gilt für Schema (§2.1) und Dataclass (§7.1).
- **Schema-Version-Bump in AP-a1 entfernt** — AP-a1 ist rein additives Bootstrap (`CREATE TABLE IF NOT EXISTS`). Schema-Version `1→2` ist echter Daten-Modell-Bump und gehört in die explizite Migration (AP-a2). Saubere Trennung Bootstrap vs. Migration. Gilt für §2.3, §9 Schritt 10, §11.

## Changelog v1.0.0 → v1.1.0

- Bridge-Strategie (§8 ehemals) gelöscht — ersetzt durch Branch-Disziplin (WP §2.4 v1.2.0)
- `RuntimeInstance.profile_id: Optional[int]`-Ergänzung entfernt — in AP-a2 wird das gesamte Dataclass ersetzt/umgebaut
- Migration-Pseudocode (§9) auf Big-Bang umgestellt: Schema-Ersatz von `runtime_instances` und Drop von `models`-Tabelle in einem Zug

---

## 1. Purpose

Dieses Dokument schärft die noch nicht code-reifen Stellen aus `WP_BL-032.md` v1.2.0. Alle Entscheidungen hier sind durch Execution-Vorbereitung in Chat 1 getroffen; Abweichung = Scope Escalation gemäß master.md §2.

**Reichweite:**
- AP-a1: Schema-Erweiterung (additiv) + Dataclasses + Store-Methoden (dieser Chat, ausführbar)
- AP-a2: Big-Bang-Migration (Chat 2, Pseudocode hier als Vorlage)
- Nicht: AP-a3, AP-b*, AP-c* (spätere Chats)

---

## 2. Schema-DDL (exakt)

Erweiterung von `_SCHEMA_SQL`-Block in `store.py`, **additiv zum bestehenden Schema in AP-a1**. Die bestehenden Tabellen (`models`, `runtime_instances`) bleiben in AP-a1 komplett unverändert. Big-Bang-Ablösung passiert in AP-a2.

### 2.1 `devices` (neu, AP-a1)

```sql
CREATE TABLE IF NOT EXISTS devices (
    device_id       TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    host            TEXT NOT NULL,
    port            INTEGER,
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
| `port` | INTEGER | — | Agent-Port (nicht Runtime-Port — der lebt auf `profiles`). **Nullable:** wenn Agent-Port noch nicht bekannt (z.B. ProArt pre-onboarding), bleibt das Feld NULL. Validierung erst am Connect-Time, nicht im Schema. Keine Dummy-Werte |
| `type` | TEXT NOT NULL + CHECK | ✅ | Nur `local` oder `remote`. CHECK auf DB-Ebene weil Enum-Wert, nicht Regex |
| `registered_at` | TEXT NOT NULL | ✅ | ISO-Timestamp, gesetzt durch `add_device` |

**Bewusst nicht enthalten:** Kein `status`-Feld (Live-State gehört zu `runtime_instances`), keine Hardware-Specs (GPU, VRAM — gehört in künftiges Fact-Sheet-System), keine Kapazitäts-Reservierung (out of scope).

### 2.2 `profiles` (neu, AP-a1)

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

### 2.3 `runtime_instances` (Big-Bang in AP-a2)

**In AP-a1:** Keine Änderung. Die Tabelle bleibt vollständig wie bisher.

**In AP-a2:** Schema wird ersetzt. Neue Struktur (für Transparenz hier spezifiziert, damit AP-a1-Design kompatibel ist):

```sql
-- Wird in AP-a2 durch migrate_bl032.py gebaut
CREATE TABLE IF NOT EXISTS runtime_instances_new (
    profile_id          INTEGER PRIMARY KEY
                        REFERENCES profiles(profile_id) ON DELETE RESTRICT,
    last_updated        TEXT NOT NULL,
    registered_at       TEXT NOT NULL,

    -- Container runtime state
    container_name      TEXT,
    runtime_version     TEXT,

    -- Network
    endpoint            TEXT,
    health_url          TEXT,

    -- Warmup config (technische Runtime-Parameter, die nicht pro Profil variieren)
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,

    -- Agent Spec (C3 resolver config, nullable)
    agent_spec          TEXT,

    -- Runtime state (mutable, updated by S2)
    runtime_status      TEXT DEFAULT 'idle'
);

-- Nach Data-Copy:
DROP TABLE runtime_instances;
ALTER TABLE runtime_instances_new RENAME TO runtime_instances;

-- `models` wird komplett weggelassen — Identität ist in profiles.
DROP TABLE models;
```

**Felder, die aus alter `runtime_instances` nach `profiles` wandern** (nicht mehr in `runtime_instances`):
- `model_id` → ersetzt durch `profile_id`-FK, Handle in `profiles.model_handle`
- `runtime` → `profiles.runtime`
- `device` → `profiles.device_id` (via FK)
- `container_image` → `profiles.container_image`
- `port` → `profiles.port`
- `start_script`, `stop_script` → `profiles.cli_flags_json` + Profile-Metadata (AP-b1/b3)
- `max_seq_len` → `profiles.max_tokens_default`
- `capabilities` → `profiles.capabilities_json`

**Exclusive-Slot-Invariante:** Bleibt erhalten, wird aber neu keyed: `max 1 running Heavy per device` → `max 1 running Heavy per (profile → device_id)`. Enforcement-Code in `store.update_status()` wird in AP-a2 entsprechend umgebaut.

### 2.4 PRAGMA foreign_keys

SQLite erzwingt FK-Constraints nur bei aktivem `PRAGMA foreign_keys = ON`. Aktueller Stand in `store.py` prüfen (AP-a1-Startstep): ist das Pragma in `RegistryStore.__init__` oder `_connect()` bereits gesetzt? Wenn ja: RESTRICT ist DB-enforced. Wenn nein: aktivieren.

**AP-a1-Task:** Verify + aktivieren falls nicht vorhanden. Keine Scope-Expansion — die bestehende `runtime_instances.model_id → models(model_id)` FK profitiert auch davon (bis AP-a2 das Schema ablöst).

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

**Beispiele aus DB-Ist-Stand (Live-Inspektion Chat 2, 22 Zeilen insgesamt):**

Von 22 Instances ist **genau ein** Kollisions-Paar vorhanden: `Qwen3-8B-NVFP4` + `Qwen3-8B-FP8`, beide auf `local2.vllm`. Alle anderen Instances laufen sauber mit 3-Ebenen-Aliassen — Cross-Runtime-Varianten (z.B. `openai/gpt-oss-120b` auf TRT + vLLM) sind durch Ebene 2 separiert.

| model_handle | quantization | Kollision? | Erzeugter profile_alias |
|---|---|---|---|
| `nvidia/Qwen3-32B-NVFP4` | `NVFP4` | nein | `local2.vllm.qwen332b` |
| `nvidia/Qwen3-32B-FP4` (TRT) | `FP4` | nein (via Runtime) | `local2.trt.qwen332b` |
| `nvidia/Qwen3-8B-NVFP4` | `NVFP4` | **ja** | `local2.vllm.qwen38b.nvfp4` |
| `nvidia/Qwen3-8B-FP8` | `FP8` | **ja** | `local2.vllm.qwen38b.fp8` |
| `qwen2.5:32b` (Ollama) | `native` | nein | `local2.ollama.qwen2532b` |
| `nvidia/Qwen3-14B-NVFP4` | `NVFP4` | nein | `local2.vllm.qwen314b` |

Vollständige Alias-Map aller 22 Profile: siehe **Anlage A**.

### 4.3 `model_alias`-Ableitung aus `model_handle`

**Zwei-Pfad-Strategie seit v1.2.1:**

1. **Primär: Kurator-Override-Map** (für alle 22 Bestands-Profile). Jeder `model_handle` → expliziter `model_alias` in einer versionierten Konstante im Migration-Skript. Siehe Anlage A.
2. **Fallback: Heuristik** (für zukünftige Einträge, die sauber dem HF-Standard folgen). Nur wenn kein Override-Eintrag existiert.

**Warum Override-Map primär:** Die Heuristik v1.2.0 funktioniert nur für saubere HF-Namen (`Qwen3-32B-NVFP4` → `qwen332b`, OK). Sie versagt bei:
- `NVIDIA-Nemotron-3-Nano-30B-A3B-FP8` (vier Variant-Marker, keine Regex liefert sinnvolles Ergebnis)
- `qwen2.5:72b-instruct` (Ollama-Stil mit `:`-Trenner und Instruct-Suffix)
- `Llama-4-Scout-17B-16E-Instruct-FP4` (`16E`-Marker aus MoE-Architektur, `Scout`-Variant)

**Kern-Konvention:** Major-Version (oder Major.Minor) bleibt Teil des `model_alias`, damit verschiedene Modellgenerationen NICHT denselben Alias bekommen. Kritisch für Qwen 2.5 vs Qwen 3 und Llama 3.1 vs 3.3 vs 4 — ansonsten droht semantische Vermischung in UI und Routing.

**Fallback-Heuristik (nur für zukünftige Einträge):**

```python
# Pseudocode — nur anwenden, wenn model_handle NICHT in Override-Map
name = handle.split('/')[-1]             # "Qwen3-32B-NVFP4"
# Quant-Suffix am Namensende entfernen (case-insensitive, \Z = end-of-string)
name = re.sub(r'-(NVFP4|FP8|FP4|W8A8|GPTQ|AWQ|Q[0-9]_K_M|native)\Z', '', name, flags=re.I)
name = name.replace('-', '').replace('.', '').replace(':', '').lower()
# Major-Version wird NICHT gestrippt (Generations-Marker erhalten)
```

**Konsequenz:** Die Override-Map ist Teil des versionierten Migrations-Artefakts. Bei zukünftigem Modell-Zuwachs: entweder sauber über Heuristik, oder Override-Map erweitern. Keine Silent-Rewrites.

---

## 5. FK-Kaskaden-Regeln (Matrix)

| Parent | Child | Action | Begründung |
|--------|-------|--------|------------|
| `devices.device_id` | `profiles.device_id` | **ON DELETE RESTRICT** | Device-Löschung darf keine Profile silent verlieren |
| `profiles.profile_id` | `runtime_instances.profile_id` (nach AP-a2) | **ON DELETE RESTRICT** | Konsistent mit heutiger `models`→`instances`-Regel |
| `models.model_id` | `runtime_instances.model_id` | unchanged (NO ACTION) in AP-a1; **weg in AP-a2** | Alte FK verschwindet mit `models`-Drop |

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
    """Delete. Raises ValueError if runtime_instances reference this profile
    (AP-a2+; in AP-a1 keine FK, aber Methode existiert schon)."""
```

### 6.3 Was NICHT in AP-a1

- Keine Änderungen an bestehenden `Model`/`RuntimeInstance`-Methoden
- Keine neuen `InstanceWithProfile`-Join-Views (AP-c1 entscheidet, was Consumer brauchen)
- Keine Änderungen an `add_instance`-Signatur
- Keine `sync_profile_from_script`-Methode (AP-b3)

---

## 7. Dataclass-Änderungen (AP-a1)

### 7.1 Neu in `models.py` (additiv)

```python
@dataclass(frozen=True)
class Device:
    device_id: str
    display_name: str
    host: str
    type: str                   # "local" | "remote"
    registered_at: str
    port: Optional[int] = None  # Agent-Port, nullable (siehe §2.1)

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

### 7.2 Bestehende Dataclasses: unverändert in AP-a1

`Model`, `RuntimeInstance`, `InstanceWithModel` bleiben in AP-a1 **byte-identisch**. Alle 262 bestehenden Tests müssen weiter grün sein.

In AP-a2 wird `Model` gelöscht, `RuntimeInstance` umgebaut (neue PK `profile_id`, Felder migriert gemäß §2.3), `InstanceWithModel` durch `InstanceWithProfile` ersetzt. Details: AP-a2-Design.

---

## 8. Branch-Disziplin (ersetzt ehemalige Bridge-Strategie)

Zentrale Regel aus WP §2.4 v1.2.0:

> Der Feature-Branch wird erst nach AP-c7 auf `master` gemergt. Zwischenzustände müssen nicht parallel-lauffähig sein. Pro AP gilt: DoD = Tests grün. Rollback: `git checkout master`.

**Konsequenzen für Store-Code in AP-a1:**

- Keine `_migration_complete()`-Flag-Infrastruktur
- Keine Bridge-Guards in bestehenden Methoden
- Keine Write-Restrictions auf alte Identifier
- Neue Methoden (`add_device`, `add_profile`, etc.) stehen frisch neben alten (`add_model`, `add_instance`). In AP-a2 verschwinden die alten hart.

**Konsequenzen für Store-Code in AP-a2:**

- `add_model`, `get_model`, `list_models`, `update_model`, `delete_model` werden gelöscht
- `add_instance`-Signatur wird umgebaut: `RuntimeInstance(profile_id=..., ...)` statt `RuntimeInstance(runtime_profile_id=..., model_id=..., ...)`
- Bestehende Tests, die auf alte Signaturen bauen, werden angepasst oder gelöscht
- Exclusive-Slot-Enforcement wird neu keyed auf `profile → device_id`

Das ist intentional hart. Kein paralleler Code-Pfad, kein "beide Welten lesbar".

---

## 9. Migration-Pseudocode (AP-a2-Vorlage)

Big-Bang: Schema-Ersetzung + Daten-Kopie + Drop der alten Tabellen in einer Transaktion.

```
# migrate_bl032.py — einmalige Migration, nicht in Build-Chain

1. PREFLIGHT
   - Backup: cp registry.db registry.db.pre-bl032.bak
   - Assert Schema hat devices + profiles Tabellen (AP-a1 done)
   - Assert alle 22 runtime_instances haben device="spark"
   - Assert PRAGMA foreign_keys = ON

2. BEGIN TRANSACTION

3. INSERT devices
   - host: Pflicht-CLI-Flag `--device-host <IP>` — Skript bricht ab, wenn
     nicht gesetzt. Kein Default, kein Fallback aus runtime.json.
     Operator setzt bewusst die Spark-IP (z.B. 192.168.50.151).
   - add_device(Device(device_id="local2", display_name="DGX Spark",
                        host=<args.device_host>,
                        port=8000, type="remote", registered_at=NOW))

4. LOAD Legacy-Config
   - exec_profiles = load_yaml("Gepetto/EC/workerbee/profiles/execution_profiles.yaml")
   - worker_gov = load_yaml("Gepetto/MK/policies/worker_governance.yaml")

5. BUILD profile candidates
   FOR EACH ri IN list_instances():
       m = get_model(ri.model_id)   # letzte Chance, models-Tabelle zu lesen
       candidate = {
           "model_handle":    ri.model_id,
           "runtime":         ri.runtime,
           "device_id":       "local2",
           "model_alias":     MODEL_ALIAS_OVERRIDES.get(ri.model_id) \
                                or derive_model_alias(ri.model_id),  # §4.3
           "container_image": ri.container_image,
           "port":            ri.port,
           "cli_flags_json":  derive_cli_flags(exec_profiles.get(ri.model_id)),
           "display_name":    m.display_name,
           "fc_parser":       exec_profiles.get(ri.model_id, {}).get("parser"),
           "chat_template":   exec_profiles.get(ri.model_id, {}).get("chat_template"),
           "reasoning_parser": exec_profiles.get(ri.model_id, {}).get("reasoning_parser"),
           "max_tokens_default":   worker_gov.get(ri.model_id, {}).get("max_tokens"),
           "context_allowed_json": worker_gov.get(ri.model_id, {}).get("context_allowed", []),
           "capabilities_json": merge_capabilities(ri.capabilities, exec_profiles.get(ri.model_id)),
           "worker_capable":    bool(worker_gov.get(ri.model_id, {}).get("worker_capable", False)),
           "quirks_json":     derive_quirks(exec_profiles.get(ri.model_id)),
       }
       candidates.append((ri, candidate))

6. ALIAS-GENERIERUNG mit Kollisions-Detektion
   - 3-Ebenen-Aliasse generieren
   - Duplikate identifizieren → alle Duplikate mit 4-Ebenen-Quant-Suffix
   - Final: jede (ri, profile_alias) ist unique

7. INSERT profiles
   FOR EACH (ri, candidate, alias) IN resolved:
       profile_id = add_profile(Profile(profile_alias=alias, ...candidate...))
       ri_to_profile_id[ri.runtime_profile_id] = profile_id

8. CREATE new runtime_instances schema
   - CREATE TABLE runtime_instances_new per §2.3 DDL
   - FOR EACH ri IN list_instances():
       pid = ri_to_profile_id[ri.runtime_profile_id]
       INSERT INTO runtime_instances_new (profile_id, last_updated, ..., runtime_status)
       VALUES (pid, ri.last_updated, ..., ri.runtime_status)

9. SWAP TABLES
   - DROP TABLE runtime_instances
   - ALTER TABLE runtime_instances_new RENAME TO runtime_instances
   - DROP TABLE models   # Inhalte sind in profiles.model_handle + display_name mitgezogen

10. BUMP schema version (exklusiv AP-a2)
    - SCHEMA_VERSION in store.py: 1 → 2 (Code-Change, im selben Commit wie Migration)
    - UPDATE _schema_meta SET value='2' WHERE key='schema_version'
      (Tabelle existiert bereits seit Schema v1)
    - Der Bump ist semantisch: Version 2 = neues Daten-Modell (profiles + runtime_instances mit profile_id-PK).
      Nicht Struktur-Inventar. AP-a1 lässt Version bei 1, obwohl devices/profiles-Tabellen existieren —
      solange sie leer sind und das alte Modell aktiv ist, ist 1 korrekt.

11. COMMIT TRANSACTION

12. VERIFY
    - assert list_profiles() == 22 Zeilen
    - assert list_instances() == 22 Zeilen, alle mit profile_id
    - assert no alias duplicates
    - Quick smoke: get_profile_by_alias("local2.vllm.qwen32b") returns valid row

13. LOG SUMMARY
    - Print: devices_inserted, profiles_inserted, aliases_with_quant_suffix
```

**Idempotenz:** Wenn `_schema_meta.schema_version` in DB bereits `2` ist: Skript prüft Konsistenz, modifiziert nichts, Exit 0.

**Rollback bei Transaktions-Fehler:** SQLite rollback der Transaction macht Schritte 3–10 atomar. Die DB-Datei bleibt unverändert. Operator kann danach aus dem Backup wiederherstellen oder Skript-Bug fixen und neu starten.

**Rollback nach erfolgreichem Abschluss (aber Desaster später):** `cp registry.db.pre-bl032.bak registry.db` + `git checkout master`. Gepetto im Speicher läuft eh entkoppelt.

---

## 10. Test-Coverage-Outline (AP-a4-Vorlage)

Erweitert `Gepetto/EC/registry/tests/test_store.py`, ~30 neue Tests in AP-a1.

| Cluster | Tests | Abdeckung |
|---------|-------|-----------|
| Device CRUD | 6 | add, get, list, update, delete (ok + FK-block), type-CHECK-violation |
| Profile CRUD | 8 | add, get_by_id, get_by_alias, list, list_by_device, update, delete, autoincrement-behavior |
| Alias-Validierung | 6 | 3-Ebenen-valid, 4-Ebenen-valid, Großbuchstaben-invalid, Sonderzeichen-invalid, zu-wenig-Ebenen-invalid, zu-viele-Ebenen-invalid |
| Unique-Constraint | 3 | Duplikat-Alias rejected, verschiedene Quant-Suffixe akzeptiert, Case wird nicht als Unterscheidung behandelt (alles lowercase) |
| FK-Kaskaden | 2 | delete Device mit Profile → RESTRICT; delete Profile mit Instance-Referenz → kommt in AP-a2 (in AP-a1 gibt es noch keine FK) |
| JSON-Property-Parsing | 3 | cli_flags leer/gefüllt, capabilities null-triple-state, quirks unbekannter Key |
| Regressions-Sanity | — | Alle 262 Bestandstests müssen grün bleiben (AP-a1 ist rein additiv) |

**Ziel-Baseline nach AP-a4:** 262 → ~290 passed in registry. Gesamt 1036 → ~1064.

**Nach AP-a2:** Test-Baseline ändert sich, weil `Model`/`RuntimeInstance`-Tests angepasst/entfernt werden. AP-a2 liefert eigenes Test-Delta (Net-Zahl in WP §10 final 1100+).

---

## 11. Notes für spätere Revision

Während der Design-Arbeit aufgekommen, bewusst nicht jetzt adressiert:

| Note | Kontext |
|------|---------|
| ~~`model_alias`-Ableitung heuristisch~~ ✅ gelöst in v1.2.1 | §4.3 — Kurator-Map für 22 Bestands-Profile (Anlage A), Heuristik als Fallback für zukünftige Einträge |
| Quirks-Key-Katalog separat dokumentieren | §3.4 — gehört in Fact-Sheet oder dedizierten Doc-String bei AP-b2 |
| `capabilities_json` Key-Katalog | §3.3 — plus: soll Epoptis später Schema-Validierung durchführen? (BL-001) |
| `devices.host` vs. `runtime.json GEPETTO_SPARK_HOST` | §9 Schritt 3 — Quelle der Wahrheit für host? AP-a2 muss entscheiden |
| Bootstrap vs. Migration trennen | `_SCHEMA_SQL` in store.py bleibt reiner Bootstrap-Code (`CREATE TABLE IF NOT EXISTS`). Jede echte Daten-Modell-Änderung (inkl. Schema-Version-Bump) gehört in ein dediziertes Migrations-Script. AP-a1 folgt dieser Regel strikt |

---

## 12. Explizit **nicht** in AP-a1

Zur Vermeidung von Scope Creep — Referenz gegen handoff §6:

- Datenmigration, Schema-Ersetzung (AP-a2)
- Drop von `models`-Tabelle (AP-a2)
- Drop der alten `runtime_instances.runtime_profile_id`-Spalte (AP-a2)
- MK clients.yaml erweitern (AP-a3)
- Sync-Parser oder Script-Metadata-Block (Chat 3/4)
- Consumer-Code-Änderungen (M², S5, Router, UI)
- Löschen alter Dateien (`execution_profiles.yaml`, `worker_governance.yaml`)
- Neue Admin-CLI-Commands (AP-b3/b4)
- Spec-Generator-Update (AP-b5)

---

## 13. Akzeptanzkriterien AP-a0 (dieser Doc)

- [x] Schema-DDL für `devices` + `profiles` (AP-a1) exakt spezifiziert
- [x] Schema-Ersatz-DDL für `runtime_instances` (AP-a2) skizziert
- [x] FK-Kaskaden-Matrix mit RESTRICT-Begründung
- [x] Alias-Regex + Kollisions-Algorithmus + Beispiele aus DB-Ist-Stand
- [x] JSON-Feld-Schemas für alle vier JSON-Felder inklusive Null-Triple-State
- [x] Store-Methoden-Signaturen (10 neue Methoden) mit Error-Semantik
- [x] Dataclass-Änderungen inklusive Klarstellung: `RuntimeInstance` in AP-a1 unverändert, Big-Bang erst in AP-a2
- [x] Branch-Disziplin (ersetzt Bridge-Strategie) mit Konsequenzen für AP-a1 und AP-a2
- [x] Bootstrap/Migration-Trennung: AP-a1 rein additiv, Schema-Version-Bump exklusiv in AP-a2
- [x] Migration-Pseudocode als AP-a2-Vorlage (Big-Bang, transaktional, idempotent)
- [x] Test-Coverage-Outline für AP-a4
- [x] Notes für spätere Revision gesammelt
- [x] Scope-Guards gegen Over-Engineering in AP-a1

Nächster Schritt: AP-a2 (Migration-Skript + Store-Refactor).

---

## Anlage A — Alias-Map für die 22 Bestands-Profile (AP-a2 Input)

Diese Map ist normativ für AP-a2 und muss als Konstante `MODEL_ALIAS_OVERRIDES` im Migrations-Skript erscheinen. Sie entspricht dem Live-DB-Inhalt zum Zeitpunkt der Migration (Chat-2-Inspektion, 2026-04-18).

**Konvention:** Major-Version bleibt im `model_alias` (Generations-Marker), damit Qwen 2.5 ≠ Qwen 3 und Llama 3.1 ≠ 3.3 ≠ 4. `profile_alias` setzt sich zusammen aus `local2.<runtime>.<model_alias>[.<quant_suffix>]`.

| # | runtime_profile_id (alt) | model_handle | model_alias | profile_alias (neu) |
|---|---|---|---|---|
| 1 | `ollama-deepseek-coder-v2:16b` | `deepseek-coder-v2:16b` | `dscoderv216b` | `local2.ollama.dscoderv216b` |
| 2 | `ollama-deepseek-r1:32b` | `deepseek-r1:32b` | `dsr132b` | `local2.ollama.dsr132b` |
| 3 | `ollama-deepseek-r1:70b` | `deepseek-r1:70b` | `dsr170b` | `local2.ollama.dsr170b` |
| 4 | `ollama-qwen2.5:32b` | `qwen2.5:32b` | `qwen2532b` | `local2.ollama.qwen2532b` |
| 5 | `ollama-qwen2.5:72b-instruct` | `qwen2.5:72b-instruct` | `qwen2572b` | `local2.ollama.qwen2572b` |
| 6 | `ollama-qwen3-coder:30b` | `qwen3-coder:30b` | `qwen3coder30b` | `local2.ollama.qwen3coder30b` |
| 7 | `trt-gptoss120b` | `openai/gpt-oss-120b` | `gptoss120b` | `local2.trt.gptoss120b` |
| 8 | `trt-llama4scout-fp4` | `nvidia/Llama-4-Scout-17B-16E-Instruct-FP4` | `llama4scout17b` | `local2.trt.llama4scout17b` |
| 9 | `trt-llama70b-fp4` | `nvidia/Llama-3.3-70B-Instruct-FP4` | `llama3370b` | `local2.trt.llama3370b` |
| 10 | `trt-phi4-fp4` | `nvidia/Phi-4-reasoning-plus-FP4` | `phi4reasoning` | `local2.trt.phi4reasoning` |
| 11 | `trt-qwen30b-moe-fp4` | `nvidia/Qwen3-30B-A3B-FP4` | `qwen330ba3b` | `local2.trt.qwen330ba3b` |
| 12 | `trt-qwen32b-fp4` | `nvidia/Qwen3-32B-FP4` | `qwen332b` | `local2.trt.qwen332b` |
| 13 | `vllm-gptoss120b` | `openai/gpt-oss-120b` | `gptoss120b` | `local2.vllm.gptoss120b` |
| 14 | `vllm-gptoss20b` | `openai/gpt-oss-20b` | `gptoss20b` | `local2.vllm.gptoss20b` |
| 15 | `vllm-llama70b-fp4` | `nvidia/Llama-3.3-70B-Instruct-NVFP4` | `llama3370b` | `local2.vllm.llama3370b` |
| 16 | `vllm-llama8b-fp4` | `nvidia/Llama-3.1-8B-Instruct-NVFP4` | `llama318b` | `local2.vllm.llama318b` |
| 17 | `vllm-nemotron-nano30b` | `nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8` | `nemotron3nano30b` | `local2.vllm.nemotron3nano30b` |
| 18 | `vllm-phi4-fp4` | `nvidia/Phi-4-reasoning-plus-NVFP4` | `phi4reasoning` | `local2.vllm.phi4reasoning` |
| 19 | `vllm-qwen14b-fp4` | `nvidia/Qwen3-14B-NVFP4` | `qwen314b` | `local2.vllm.qwen314b` |
| 20 | `vllm-qwen32b-fp4` | `nvidia/Qwen3-32B-NVFP4` | `qwen332b` | `local2.vllm.qwen332b` |
| 21 | `vllm-qwen8b-fp4` | `nvidia/Qwen3-8B-NVFP4` | `qwen38b` | `local2.vllm.qwen38b.nvfp4` ⚠ |
| 22 | `vllm-qwen8b-fp8` | `nvidia/Qwen3-8B-FP8` | `qwen38b` | `local2.vllm.qwen38b.fp8` ⚠ |

⚠ = Kollisions-Paar (Qwen3-8B in NVFP4 + FP8 auf vLLM). Quant-Suffix wird automatisch aus `models.quantization` abgeleitet (lowercase).

**Konventionen der Map:**

| Familie | Regel | Beispiel |
|---|---|---|
| Qwen | Major-Version erhalten: `qwen25*`, `qwen3*` | `qwen2532b` vs `qwen332b` |
| Llama | Major.Minor kompakt: `llama318*`, `llama33*`, `llama4*` | `llama318b`, `llama3370b`, `llama4scout17b` |
| Deepseek | Variant + Version: `r1`, `coderv2` | `dsr132b`, `dscoderv216b` |
| Phi | Major + Variant-Suffix | `phi4reasoning` |
| Nemotron | Vollständige Variant-Kette | `nemotron3nano30b` |
| gpt-oss | Nur Größe (eine Generation aktuell) | `gptoss120b`, `gptoss20b` |

**Kollisions-Check:** Keine unerwarteten Duplikate. `gptoss120b` (TRT+vLLM), `llama3370b` (TRT+vLLM), `phi4reasoning` (TRT+vLLM), `qwen332b` (TRT+vLLM) sind Cross-Runtime-Paare — durch Ebene 2 (runtime) disambiguiert. Einziges Quant-Paar: `qwen38b`.

Regex-Check: alle 22 `profile_alias`-Einträge matchen das `PROFILE_ALIAS_REGEX` aus §4.1.
