# BL-046 Slice 2 Compact — Concept

**Version:** v0.3
**Date:** 2026-04-27
**Status:** Approved (operator decision 2026-04-27 — Spec-Generator delegated to BL-050)
**Branch:** `feature/bl-046` (existing)
**Predecessor:** Slice 1 (MK Governance + Client Migration, internally complete on `feature/bl-046`)
**Supersedes:** `BL-046_Slice_2_Concept.md` v1.0.0 (phased plan with separate Slice 4 — moved to `finished/`)
**Review history:** v0.1 reviewed by ChatGPT + Gemini. v0.2 incorporated eight unstrittige Korrekturen + drei Operator-Entscheidungen. v0.3 delegates spec-generator to BL-050 (no Triangle — will be reviewed jointly with Charter v0.8.0 in Phase 5).

---

## 0. Decision Summary

This concept replaces the original five-phase Slice 2 plus separate Slice 4 with a single Big-Bang rebuild on `feature/bl-046`. All consumers are migrated in the same branch. Branch may be broken between phases — `git checkout master` is the rollback path. No bridges, no compat shims, no transitional dataclasses.

| Locked Decision | Value |
|---|---|
| Tabellenname | `runtime_instances` bleibt |
| Klassen-Konsolidierung | `Model` weg, `InstanceWithModel` weg, `RuntimeInstance` bleibt einzige Dataclass mit allen Feldern |
| Store-Methoden-Namen | bleiben (`add_instance`, `get_instance`, `list_instances`, ...). `get_instance_with_model` und `list_instances_with_models` werden zu `get_instance` / `list_instances` zusammengeführt — Aufrufer migrieren auf die einfachen Namen. |
| `get_instances_by_model_id` | weg. Aufrufer (M² Resolver) übernimmt Sortier-Logik. |
| Slice 4 (Konsumenten-Cut) | absorbiert in diesen Slice |
| BL-050 (Generator) | bleibt deferred, unverändert |
| BL-047 (NVFP4-Strings) | absorbiert (Phase 4) |
| Triangle-Review für v0.2 | skipped (v0.1 reviewed, v0.2 nur Korrekturen) |
| Pydantic-Lokation | lokal in `tooling.py`. Kein eigenes Validation-Modul. Bei > 150 Zeilen später aufsplitten. |
| `display_name` Lösung | Spalte heißt `display_name` in DB heute (aus Migration 003 übernommen). Wird in Migration 004 umbenannt zu `model_display_name`. Profil-Anzeige zur Render-Zeit zusammengesetzt aus `model_display_name + device + runtime`. |
| **Spec-Generator (`spec_generator.py`)** | **Delegated to BL-050.** Bleibt `NotImplementedError`-Stub aus Phase 2.3 bis BL-050. BL-050 vereint Spec-YAML- und Script-Generator in einem Pass. Begründung: ein-Operator-Realität rechtfertigt zweimaliges Reanimieren nicht; Phase 3 schrumpft auf reine Konsumenten-Migration. |

---

## 1. Goal

After this slice:

- DB hat **eine** operative Tabelle `runtime_instances` mit allen Profile-Daten (Identity + Sedcard + Capabilities + KV-cache + Worker-Governance + Provenance).
- `models` Tabelle und `agent_spec` JSON-Spalte sind gelöscht — **nach Smoke-Verifikation, nicht vorher**.
- `worker_governance.yaml` ist gelöscht — **nach Smoke-Verifikation**.
- Code hat **eine** Dataclass `RuntimeInstance` mit allen Feldern.
- Alle Konsumenten (M², Router, UI, Spec-Generator) lesen ausschließlich aus dieser einen Klasse.
- Gepetto startet, UI funktioniert, MCP-Zugriff funktioniert.

---

## 2. Scope Boundary

### In Scope

- Schema-Konsolidierung in `runtime_instances`
- Klassen-Konsolidierung (`RuntimeInstance` als einzige Dataclass)
- Store-API-Konsolidierung
- Konsumenten-Cut (M², Router, UI)
- `RegistryTooling` library + CLI mit Pydantic-Validierung für Operator-Writes
- Python Data-Pumps für YAML- und JSON-Backfill
- YAML-Cleanup (`worker_governance.yaml`) **nach Verifikation**
- BL-047 String-Substitutionen (FP4 → NVFP4)
- Live-Smoke + Reparatur bis grün

### Out of Scope

- **Spec-Generator-Refactor (`spec_generator.py`)** — delegated to BL-050. Bleibt `NotImplementedError`-Stub seit Phase 2.3.
- Skript-Generator (DB → Shell-Skripte) — bleibt BL-050
- Tabellenrename `runtime_instances` → `profiles`
- `profile_display_name` als Spalte (Render-Zeit-Composition stattdessen)
- Assessment-Center-Domain-Placement (separater WP)
- `clients.active_profile_id` Semantik unter Provider-Modell (separater WP)
- Knowledge-Database-Lifecycle (separater WP)

---

## 3. Final Schema

### 3.1 Spaltenliste `runtime_instances` (Endzustand nach Cleanup)

**Bestehend (21 Spalten — `agent_spec` wird in Phase 5 gedroppt):**
```
runtime_profile_id (PK), model_id, runtime, device,
last_updated, registered_at,
container_image, container_name, runtime_version,
endpoint, health_url, port,
start_script, stop_script,
max_seq_len, capabilities,
warmup_prompt, warmup_max_tokens, warmup_timeout_sec,
runtime_status
```

**Neu in Migration 003 — Provider-Binding (1, bereits vorhanden):**
```
client_id  TEXT  -- final NOT NULL nach Phase 5 Tabellen-Rebuild
                -- temporär nullable, in Migration 003 bereits angelegt
                -- Cross-DB FK auf clients.client_id, validiert in Tooling
```

**Neu in Migration 003 — Capabilities (2):**
```
worker_capable  BOOLEAN  DEFAULT 0
fc_parser       TEXT
```

**Neu in Migration 003 — KV-cache + Profile-Start (6):**
```
context_max_technical            INTEGER
context_ui_max                   INTEGER
kv_cache_budget_max_technical    REAL
kv_cache_budget_ui_max           REAL
kv_cache_dtype                   TEXT
kv_cache_dtype_allowed           TEXT  DEFAULT '[]'
```

**Neu in Migration 003 — Worker-Governance (4):**
```
worker_status         TEXT  CHECK (worker_status IN ('recommended','supported','experimental','paused'))
default_max_tokens    INTEGER
default_temperature   REAL
worker_context_limit  INTEGER
```

**Neu in Migration 003 — Runtime-Extras (2):**
```
cli_flags  TEXT  DEFAULT '{}'
quirks     TEXT  DEFAULT '{}'
```

**Neu in Migration 003 — Sedcard denormalisiert (10, bereits vorhanden):**
```
display_name          TEXT     -- wird in Migration 004 umbenannt zu model_display_name
model_family          TEXT
parameter_count       TEXT
quantization          TEXT
training_language     TEXT
strengths             TEXT
reasoning_depth       TEXT
notes                 TEXT
work_quality          REAL
response_time_avg     REAL
```

**Neu in Migration 003 — Provenance (3):**
```
created_via  TEXT  NOT NULL  DEFAULT 'migration'
             CHECK (created_via IN ('assessment','admin_bootstrap','admin_hotfix','migration'))
created_by   TEXT
created_at   TEXT
```

**Spaltenzählung:**

| Phase | Anzahl | Notiz |
|---|---|---|
| Vor Phase 1 (heute, Schema v3) | 49 | 22 alte (inkl. `agent_spec`) + 27 neue aus Migration 003 (inkl. `client_id`, inkl. `display_name`) |
| Nach Phase 1 (Migration 004) | 49 | Spalte `display_name` umbenannt zu `model_display_name`, kein Spaltenzuwachs |
| Nach Phase 5 Cleanup | 48 | − `agent_spec` (Tabellen-Rebuild) |

### 3.2 Tabellen-Cleanup-Zeitpunkt

**Wichtige Korrektur gegenüber v0.1:** Drops nicht in Phase 1, sondern in Phase 5 nach Smoke-PASS.

| Struktur | Phase 1 (Backfill) | Phase 5 (Drop) |
|---|---|---|
| `models` Tabelle | bleibt — wird gelesen für Sedcard-Pump | `DROP TABLE` |
| `agent_spec` Spalte | bleibt — wird gelesen für Pump | `DROP COLUMN` via Tabellen-Rebuild |
| `worker_governance.yaml` | bleibt — wird gelesen für Pump | `git rm` |
| `client_id` nullable | nullable (Status quo aus Migration 003) | Tabellen-Rebuild als NOT NULL |
| `display_name` Spaltenname | wird in Migration 004 zu `model_display_name` umbenannt | (bereits in Phase 1 erledigt) |

### 3.3 Indices

Bestehende Indices bleiben. Neue Indices nur falls Performance-Bedarf in Smoke auftaucht — nicht spekulativ.

### 3.4 `model_id` Semantik nach `models`-Drop

Nach Phase 5 ist `model_id` **kein FK mehr**. Es bleibt als denormalisierter Modell-Handle / Grouping-Key. Bedeutung:

- Mehrere `runtime_instances`-Zeilen können denselben `model_id` teilen (z.B. Qwen3-32B auf Spark als vLLM und als TensorRT).
- Tooling-Konvention: Beim Modell-weiten Update muss `UPDATE runtime_instances SET <feld> = ? WHERE model_id = ?` verwendet werden — sonst Drift in den Sedcard-Feldern.
- Kein SQL-FK-Constraint mehr.

Diese Semantik wird im FactSheet S0 nach Phase 5 explizit dokumentiert.

---

## 4. Final Code Structure

### 4.1 `models.py` — eine einzige Dataclass

```python
@dataclass(frozen=True)
class RuntimeInstance:
    # Identity
    runtime_profile_id: str
    model_id: str                          # denormalized handle, no SQL FK
    runtime: str
    device: str
    last_updated: str
    registered_at: str

    # Provider Binding (semantisch verpflichtend, technisch nullable bis Phase 5)
    client_id: Optional[str] = None

    # Container
    container_image: Optional[str] = None
    container_name: Optional[str] = None
    runtime_version: Optional[str] = None

    # Network
    endpoint: Optional[str] = None
    health_url: Optional[str] = None
    port: Optional[int] = None

    # Lifecycle
    start_script: Optional[str] = None
    stop_script: Optional[str] = None

    # Capabilities
    max_seq_len: Optional[int] = None
    capabilities: str = "{}"
    worker_capable: bool = False
    fc_parser: Optional[str] = None

    # KV-cache + Profile-Start
    context_max_technical: Optional[int] = None
    context_ui_max: Optional[int] = None
    kv_cache_budget_max_technical: Optional[float] = None
    kv_cache_budget_ui_max: Optional[float] = None
    kv_cache_dtype: Optional[str] = None
    kv_cache_dtype_allowed: str = "[]"

    # Worker Governance
    worker_status: Optional[str] = None
    default_max_tokens: Optional[int] = None
    default_temperature: Optional[float] = None
    worker_context_limit: Optional[int] = None

    # Runtime extras
    cli_flags: str = "{}"
    quirks: str = "{}"

    # Sedcard (denormalized from former models table)
    model_display_name: Optional[str] = None
    model_family: Optional[str] = None
    parameter_count: Optional[str] = None
    quantization: Optional[str] = None
    training_language: Optional[str] = None
    strengths: Optional[str] = None
    reasoning_depth: Optional[str] = None
    notes: Optional[str] = None
    work_quality: Optional[float] = None
    response_time_avg: Optional[float] = None

    # Warmup
    warmup_prompt: str = "Hi"
    warmup_max_tokens: int = 8
    warmup_timeout_sec: int = 30

    # State
    runtime_status: str = "idle"

    # Provenance
    created_via: str = "migration"
    created_by: Optional[str] = None
    created_at: Optional[str] = None

    @property
    def capabilities_dict(self) -> dict[str, Any]: ...
    @property
    def cli_flags_dict(self) -> dict[str, Any]: ...
    @property
    def quirks_dict(self) -> dict[str, Any]: ...
    @property
    def kv_cache_dtype_allowed_list(self) -> list[str]: ...

    @property
    def profile_display(self) -> str:
        """Composed profile label for logs/debug. UI uses model_display_name in Stage 3."""
        return f"{self.model_display_name} on {self.device} ({self.runtime})"
```

`Model` und `InstanceWithModel` werden ersatzlos gelöscht.
`agent_spec` und das `agent_spec_dict` Property entfallen.

### 4.2 `store.py` — konsolidierte API

**Behalten, erweitert um neue Felder:**
- `add_instance(inst: RuntimeInstance)`
- `get_instance(runtime_profile_id) → RuntimeInstance`
- `list_instances() → list[RuntimeInstance]`
- `list_instances_for_model(model_id)` ← bleibt; `model_id` ist nach Phase 5 ein normaler Filter-Attribut, kein FK
- `list_instances_by_device(device)`
- `update_instance(runtime_profile_id, /, **fields)`
- `delete_instance(runtime_profile_id)`
- `update_status(runtime_profile_id, status)` — Exclusive-Slot-Logik unverändert
- `get_running_heavy_instance(device)` — returnt jetzt `RuntimeInstance` statt `InstanceWithModel`

**Wegfallend:**
- `_JOIN_SQL`, `_row_to_joined`
- `Model`-CRUD: `add_model`, `get_model`, `list_models`, `update_model`, `delete_model`
- `_row_to_model`, `_MODEL_COLUMNS`
- `get_instance_with_model` → ersetzt durch `get_instance`
- `list_instances_with_models` → ersetzt durch `list_instances`
- `list_instances_with_models_for_device` → ersetzt durch `list_instances_by_device`
- `get_instances_by_model_id` → **weg**. M² Resolver übernimmt Sortier-Logik (Running first, vllm > tensorrt > ollama, alphabetisch) als Filter+Sort auf `list_instances_for_model`.

### 4.3 `tooling.py` (NEU) + `cli.py` Refactor

`Gepetto/EC/registry/tooling.py` — neue Library:

- `RegistryTooling` Klasse, schreibt ausschließlich `runtime_instances`.
- Cross-DB FK-Validierung für `client_id` gegen MKStore beim Insert/Update.
- Pydantic-Validatoren **lokal** in `tooling.py`:
  - `value <= max_technical` (für context, kv_cache_budget)
  - `worker_context_limit <= context_ui_max`
  - `cli_flags` als gültiges JSON parseable
  - `quirks` als gültiges JSON parseable
  - `kv_cache_dtype_allowed` als JSON-Array parseable
  - Enum-Echo für `worker_status` und `created_via`
  - **Falls Validatoren > 150 Zeilen werden:** späterer Split nach `validation.py`. Heute YAGNI.

`Gepetto/EC/registry/admin.py` → wird zu `cli.py` umbenannt. `admin.py` bleibt als ein-zeiliger Compat-Wrapper falls Skripte ihn aufrufen.

### 4.4 Data-Pumps (NEU)

`Gepetto/EC/registry/data_pumps/` — separate Verzeichnisstruktur, **nicht** im `migrations/`-Verzeichnis.

| Datei | Zweck |
|---|---|
| `pump_sedcard.py` | Sedcard-Felder aus `models` JOIN in `runtime_instances` |
| `pump_client_id.py` | Device→Slot-Mapping (`spark→internal_2`, `proart→internal_1`) |
| `pump_agent_spec.py` | `agent_spec` JSON parsen → `cli_flags` / `quirks` / KV-cache / `fc_parser` |
| `pump_worker_governance.py` | YAML lesen → `worker_capable` / `worker_status` / `default_*` / `worker_context_limit` |

CLI-Aufrufe:
```bash
python -m Gepetto.EC.registry.cli pump-sedcard --report
python -m Gepetto.EC.registry.cli pump-client-id --report
python -m Gepetto.EC.registry.cli pump-agent-spec --report
python -m Gepetto.EC.registry.cli pump-worker-governance --report
```

Jeder Pump erzeugt einen Markdown-Report unter `Z_Archiv/BL-046_Slice2_Compact_backup/pump_reports/<n>.md` mit:
- Anzahl betroffener Zeilen
- Felder erfolgreich befüllt (Count + Beispiele)
- Felder NULL geblieben (mit Begründung)
- Anomalien (z.B. JSON-Parse-Fehler, fehlende YAML-Einträge)

Reports sind **Voraussetzung** für Phase-5-Drops — kein Drop ohne grünes Pump-Report.

### 4.5 Konsumenten-Migration

| Konsument | Datei | Änderung |
|---|---|---|
| M² Resolver | `Gepetto/M2/...` (`_resolve_llm_endpoint`) | `get_instance_with_model` → `get_instance`. Sedcard-Felder direkt aus `RuntimeInstance` lesen. **Sortier-Logik aus altem `get_instances_by_model_id` hier integrieren** (Running first, vllm > trt > ollama, alphabetisch). |
| M² Governance Bundle | `Gepetto/M2/...` (`assemble_governance_bundle`) | Liest `worker_status`, `default_max_tokens`, `default_temperature`, `worker_context_limit` direkt aus `RuntimeInstance`. `worker_governance.yaml`-Loader entfernt. |
| Router vNext | `Gepetto/EC/router/...` | `list_instances_with_models` → `list_instances`. DTO-Erzeugung passt Feldherkunft an. |
| UI Discovery (`/api/profiles`) | `Gepetto/EC/ui/...` oder Router-Routen | DTO-Felder kommen jetzt aus `RuntimeInstance` direkt, kein JOIN. UI-Stufe-3-Anzeige nutzt `model_display_name`. |

**Spec-Generator delegated to BL-050:** `spec_generator.py` bleibt der `NotImplementedError`-Stub aus Phase 2.3. Nicht Teil des Konsumenten-Cuts. BL-050 vereint Spec-YAML und Script-Generator in einem Pass.

---

## 5. Implementation Phases

### Phase 0 — Sicherung (15 min)

| Schritt | Aktion |
|---|---|
| 0.1 | SQLite WAL-Checkpoint: `python -c "import sqlite3; c=sqlite3.connect(r'D:\Lab\Gepetto\EC\registry\data\registry.db'); c.execute('PRAGMA wal_checkpoint(TRUNCATE)'); c.close()"` |
| 0.2 | Konsistentes Backup via `VACUUM INTO`: `python -c "import sqlite3; c=sqlite3.connect(r'D:\Lab\Gepetto\EC\registry\data\registry.db'); c.execute(\"VACUUM INTO 'D:\Lab\Z_Archiv\BL-046_Slice2_Compact_backup\registry.db.pre-bigbang.bak'\"); c.close()"` (Verzeichnis vorher anlegen) |
| 0.3 | Schema-Dump als zusätzliche Sicherung: `sqlite3 D:\Lab\Gepetto\EC\registry\data\registry.db ".schema" > D:\Lab\Z_Archiv\BL-046_Slice2_Compact_backup\schema.pre-bigbang.sql` |
| 0.4 | Pre-Bigbang Tag: `git tag bl046-slice2-pre-bigbang && git push origin bl046-slice2-pre-bigbang` |
| 0.5 | Test-Baseline notieren: `pytest Gepetto\EC\registry\tests` → 266 grün dokumentieren |

### Phase 1 — Schema + Backfill (1.5–2 Tage)

**Reihenfolge: SQL-Migration für Spalten → Python-Pump für Daten → Pump-Report verifizieren → nächste Spalten.**

| # | Typ | Inhalt | Commit |
|---|---|---|---|
| 003 | (existiert) | 27 neue Spalten bereits angewendet (inkl. `client_id`, inkl. `display_name`) | (kein neuer Commit) |
| 004 | SQL | `ALTER TABLE runtime_instances RENAME COLUMN display_name TO model_display_name` | `feat(registry): rename display_name to model_display_name` |
| 1.1 | Python | `pump_client_id.py` + Report. Validiert gegen MK-Slots. | `feat(registry): client_id backfill pump + report` |
| 1.2 | Python | `pump_sedcard.py` + Report. JOIN aus `models`. | `feat(registry): sedcard backfill pump + report` |
| 1.3 | Python | `pump_agent_spec.py` + Report. JSON entpacken. Bei JSON-Parse-Fehlern: Spec-YAML auf Spark als Fallback. | `feat(registry): agent_spec unpack pump + report` |
| 1.4 | Python | `pump_worker_governance.py` + Report. YAML einlesen. Bei `worker_context_limit > context_ui_max`: auf NULL setzen + Log. | `feat(registry): worker_governance unpack pump + report` |

**Phase 1 Gate (vor Phase 2):**
- Alle vier Pump-Reports liegen vor und sind operatorseitig akzeptiert.
- DB-Integrity: `PRAGMA integrity_check` → `ok`.
- Row-Count `runtime_instances` unverändert (22 Zeilen, kein Daten-Verlust).
- Schema-Introspection bestätigt 49 Spalten mit `model_display_name` statt `display_name`.
- **`models`, `agent_spec`, `worker_governance.yaml` bleiben unangetastet** bis Phase 5.

### Phase 2 — Code final (2–3 Tage)

| Schritt | Inhalt | Commit |
|---|---|---|
| 2.1 | `models.py`: `Model` + `InstanceWithModel` löschen, `RuntimeInstance` um alle neuen Felder erweitern, neue Properties (`cli_flags_dict`, `profile_display` etc.) | `refactor(registry): unified RuntimeInstance dataclass` |
| 2.2 | `store.py`: JOIN-Methoden + Model-CRUD + `get_instances_by_model_id` entfernen. Bestehende `*_instance*`-Methoden um neue Spalten erweitern. `_INSTANCE_COLUMNS` aktualisieren. | `refactor(registry): unified store API` |
| 2.3 | `tooling.py` neu: CRUD + Pydantic-Validatoren + Cross-DB FK-Check. `admin.py` → `cli.py` umbenennen, auf `tooling.py` aufsetzen. | `feat(registry): tooling library + cli` |
| 2.4 | **Test-Reparatur Registry-only:** `Gepetto/EC/registry/tests/` an neue API anpassen. Tests, die nur die alte Trennung prüften: löschen. | `test(registry): align with unified schema` |

**Phase 2 Gate (vor Phase 3):**
- `pytest Gepetto/EC/registry/tests` → grün.
- `python -m Gepetto.EC.registry.cli list` produziert Output (Smoke der CLI).

### Phase 3 — Konsumenten-Cut (1–2 Tage)

| Schritt | Inhalt | Commit |
|---|---|---|
| 3.1 | M² `_resolve_llm_endpoint` + `assemble_governance_bundle` — auf `RuntimeInstance` umgestellt, YAML-Loader weg, Sortier-Logik aus altem `get_instances_by_model_id` integriert | `refactor(m2): read runtime_instance fields directly` |
| 3.2 | M²-Tests anpassen | `test(m2): align with unified schema` |
| 3.3 | Router auf `list_instances` | `refactor(router): instance-native` |
| 3.4 | Router-Tests anpassen | `test(router): align with unified schema` |
| 3.5 | UI-Discovery-DTOs neu definieren | `refactor(ui): instance DTOs` |
| 3.6 | UI-Tests anpassen | `test(ui): align with unified schema` |

**Spec-Generator (alt 3.7+3.8): delegated to BL-050.** `spec_generator.py` bleibt `NotImplementedError`-Stub aus Phase 2.3. Die 3 Sanity-Tests in `test_spec_generator.py` laufen weiter, sind aber kein Phase-3-Gate-Item.

**Phase 3 Gate (vor Phase 4):**
- `pytest Gepetto/M2 Gepetto/EC/router Gepetto/EC/ui Gepetto/EC/registry` → grün.

### Phase 4 — Full Suite + Smoke (1–2 Tage)

| Schritt | Inhalt | Commit |
|---|---|---|
| 4.1 | Full-Suite-Lauf: `pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests` — Tests reparieren bis grün | `test: full suite green against unified schema` |
| 4.2 | BL-047 Substitutionen (FP4 → NVFP4) ~80 Test-Stellen + ~5 Doc-Stellen | `chore: bl-047 absorbed (nvfp4 strings)` |
| 4.3 | **Live-Smoke** (Pflicht-Gate für Phase 5): siehe §6 |
| 4.4 | `sync_ollama_instances` Entscheidung — siehe §7 | `chore(registry): sync_ollama decision` (optional) |

### Phase 5 — Cleanup + Docs + Merge (1 Tag)

**Erst nach Phase-4-Smoke-PASS.**

| Schritt | Inhalt | Commit |
|---|---|---|
| 5.1 | Migration 008 (SQL): Tabellen-Rebuild von `runtime_instances` ohne `agent_spec`-Spalte und mit `client_id NOT NULL`. SQLite-Pattern: `CREATE TABLE new_runtime_instances ... ; INSERT INTO new SELECT ... FROM runtime_instances; DROP TABLE runtime_instances; ALTER TABLE new_runtime_instances RENAME TO runtime_instances;` plus Indices neu. | `feat(registry): drop agent_spec, enforce client_id NOT NULL` |
| 5.2 | Migration 009 (SQL): `DROP TABLE models` | `feat(registry): drop models table` |
| 5.3 | `git rm Gepetto/MK/policies/worker_governance.yaml` | `chore: retire worker_governance.yaml` |
| 5.4 | `master.md` §3/§4 + FactSheet S0 Registry update | `docs: master.md + factsheet for unified schema` |
| 5.5 | Charter v0.7.5 → v0.8.0 (Slice 4 absorbed, BL-050 next milestone) | `docs(charter): v0.8.0` |
| 5.6 | BacklogMaster: BL-046 als done, BL-047 als absorbed, BL-049 reviewen | `docs(backlog): close bl-046+047` |
| 5.7 | Merge `feature/bl-046` → `master`, Tag `v1.53.0` | (Mirko) |

**Geschätzte Gesamtdauer: 7–10 fokussierte Implementierungstage, mit Contingency bis 15 falls Pump-Reports Lücken aufdecken.**

---

## 6. Smoke-Umfang (Phase 4.3, Merge-Gate)

Pflicht-Smoke vor Phase 5. Wenn ein Punkt rot ist: Branch bleibt offen.

| # | Smoke-Punkt | Erwartung |
|---|---|---|
| 1 | `Start_Gepetto_Workbench.ps1 -NoBrowser` | Exit-Code 0, alle Services hochgekommen |
| 2 | `curl http://127.0.0.1:8080/access/health` | 200 OK |
| 3 | UI-Aufruf: Profil-Liste lädt | Mindestens 1 Profil sichtbar mit korrektem `model_display_name` |
| 4 | S2 `/api/profiles` GET | DTO-Liste returnt |
| 5 | Ein normaler S2-Chat-Request über M² | Response kommt zurück |
| 6 | Ein S5/Worker-Request über M² | Response kommt zurück |
| 7 | MCP-Tool-Aufruf über `gepetto-access` | Funktioniert wieder (war Auslöser des Big-Bangs) |
| 8 | Registry CLI `list` / `show <profile>` | Output strukturiert korrekt |
| 9 | Spec-Generator `generate-specs --verify` | **Skipped** — delegated to BL-050. `spec_generator.py` ist `NotImplementedError`-Stub. |
| 10 | M² Governance-Bundle für ein Worker-Profil | `worker_status`, `default_*`, `worker_context_limit` korrekt aus DB |
| 11 | Spark-Profile-Start (optional, falls verfügbar) | `start_script` läuft, Container kommt hoch, Health-Check grün |

---

## 7. `sync_ollama_instances` Entscheidung (Phase 4.4)

**Problem:** Die Funktion schreibt heute Ollama-Modelle als Zeilen in `runtime_instances`. Nach dem Big-Bang würde sie damit die unified Profile-Tabelle "kontaminieren" — Ollama-Zeilen ohne sinnvolle Sedcard, Worker-Governance, KV-cache-Werte.

**Drei mögliche Lösungen, in 4.4 zu wählen:**

| Option | Inhalt | Empfehlung |
|---|---|---|
| **A: Retire** | `sync_ollama_instances` weg, Ollama-Zeilen aus `runtime_instances` löschen. Ollama-Modelle werden ausschließlich live über Agent-Shortcut (`/runtime/ollama/models`) discovert. | Wenn Smoke ohne Ollama-Zeilen in `runtime_instances` durchläuft (insbesondere UI-Profil-Liste): **diese Option nehmen**. |
| **B: Behalten mit Markierung** | `sync_ollama_instances` bleibt, aber alle erzeugten Zeilen werden mit `created_via='migration'`, `worker_capable=False`, leeren KV-cache-Feldern markiert. Konsumenten ignorieren Ollama-Zeilen wo nicht relevant. | Falls A in Smoke bricht — Konsumenten erwarten Ollama-Zeilen in der DB. |
| **C: Eigene Tabelle** | Ollama bekommt eine separate `ollama_runtimes`-Tabelle. `sync_ollama_instances` schreibt dorthin, nicht mehr in `runtime_instances`. | Sauberste Architektur, aber Slice-Scope-Erweiterung. Nur falls A und B beide problematisch sind. |

**Default-Plan:** Option A versuchen. Wenn Smoke 4.3 ohne Ollama-Daten in `runtime_instances` durchläuft, retire `sync_ollama_instances`. Wenn nicht, fallback auf B.

---

## 8. Risks

| Risiko | Mitigation |
|---|---|
| Backfill aus `agent_spec` JSON unvollständig | `pump_agent_spec.py` erzeugt Diff-Report. Bei Lücken: Spec-YAML auf Spark als Fallback-Quelle. Operator entscheidet pro Lücke vor Phase-5-Drop. |
| Cross-DB FK `client_id` schlägt für Bestandsdaten fehl | `pump_client_id.py` validiert gegen MK-Slot-Universum vorab. Bei Lücke: Operator-Entscheidung pro Zeile. |
| `worker_context_limit ≤ context_ui_max` Invariante in Bestandsdaten verletzt | `pump_worker_governance.py` prüft + loggt; verletzte Zeilen werden auf `worker_context_limit = NULL` gesetzt mit Warnung im Report. |
| Konsumenten-Cut bricht Live-System länger als erwartet | Phase-Reihenfolge ist genau so gewählt, dass Schema + Code + Konsumenten in derselben Branch-Sequenz wachsen. Phase-Gates 1/2/3 fangen Drift früh ab. |
| `sync_ollama_instances` bricht in neuer Welt | §7 definiert drei Optionen mit klarer Default-Wahl. |
| Test-Suite-Drift > 50% rot nach Refactor | Erwartet. Phasen 2.4, 3.2/3.4/3.6/3.8 reparieren iterativ. Tests, die nur die alte Trennung Model/Instance prüften, sind obsolet und werden gelöscht. |
| MCP-Zugriff (`gepetto-access`) bleibt nach Smoke kaputt | Smoke-Punkt 7 ist Pflicht-Gate. Wenn das nicht durch Schema-/Code-Änderungen verursacht wurde, ist es ein separater Bug — wird im Branch behoben oder als Folge-WP gelistet. |
| WAL-Backup nicht konsistent | Phase 0.1 (Checkpoint) + 0.2 (`VACUUM INTO`) + 0.3 (Schema-Dump) statt nur `Copy-Item`. |
| Phase-5-Drops löschen Daten, die noch gebraucht werden | Drops erst nach Smoke-PASS. Pre-Drop-Backup aus Phase 0 jederzeit greifbar. |
| `model_id` ohne FK führt zu Drift in Sedcard-Feldern | Tooling-Konvention: model-weite Updates über `WHERE model_id = ?`. Im FactSheet S0 dokumentiert. |

---

## 9. Rollback

| State | Rollback |
|---|---|
| Während Phase 1 | `git reset --hard bl046-slice2-pre-bigbang` + DB-Backup zurückspielen |
| Während Phase 2–4 | `git checkout master` (Code) + DB-Backup zurückspielen falls nötig |
| Phase 5.1–5.3 ausgeführt, vor Merge | DB-Backup zurückspielen, `git reset` auf Pre-Phase-5-Commit |
| Phase 5.7 (gemergt) | Kein automatischer Rollback — neue State ist die Wahrheit |

DB-Backup-Pfad: `D:\Lab\Z_Archiv\BL-046_Slice2_Compact_backup\registry.db.pre-bigbang.bak`

---

## 10. Definition of Done

- Migrationen 003–009 angewendet, Schema-Version v9
- `models`-Tabelle und `agent_spec`-Spalte gelöscht
- `worker_governance.yaml` aus Repo entfernt
- `RuntimeInstance` ist einzige Profile-Dataclass; `Model` + `InstanceWithModel` gelöscht
- `tooling.py` + `cli.py` produktiv
- Alle Konsumenten (M², Router, UI) lesen aus `RuntimeInstance`
- `spec_generator.py` bleibt `NotImplementedError`-Stub (BL-050-Delegation)
- Vier Pump-Reports liegen unter `Z_Archiv/BL-046_Slice2_Compact_backup/pump_reports/` und sind operatorseitig akzeptiert
- Test-Baseline grün (Erwartung ~1500+ Tests)
- Live-Smoke 10 Punkte PASS (Smoke-Punkt 9 Spec-Generator skipped)
- `master.md` + FactSheet aktualisiert, Charter v0.8.0
- Tag `v1.53.0` auf master

---

## 11. Migrations-Wording (Korrektur gegenüber v0.1)

Migrationen sind **nicht** als idempotent ("kann beliebig oft laufen") spezifiziert. Sie sind:

> **Versioniert, deterministisch und transaktional.** Jede Migration wird genau einmal angewendet, kontrolliert durch den `MigrationRunner` aus Slice 0. Destructive Steps verwenden `IF EXISTS`-Guards wo praktisch, aber Rerun-Idempotenz ist nicht Teil des Migration-Contracts.

Python-Data-Pumps hingegen **müssen** rerun-safe sein (Operator soll bei Lücken nachsteuern können):
- Pumps schreiben mit `UPDATE ... WHERE <feld> IS NULL`-Mustern, nicht blind.
- Wiederholter Lauf ohne Datenverlust möglich.
- Report wird bei jedem Lauf neu erzeugt mit Zeitstempel.

---

## 12. Carry-overs from previous APs (alter Slice 2 Plan)

Als die alten APs A-0/A-1/A-2 ausgeführt wurden, sind drei Lessons entstanden, die für den Big-Bang-Plan relevant bleiben:

| Lesson | Quelle | Relevanz für Compact |
|---|---|---|
| SQLite akzeptiert `CHECK`-Constraints in `ALTER TABLE ADD COLUMN`. Sie erscheinen im `CREATE TABLE`-SQL als Tabellen-Constraints, sind aber funktional an die Spalte gebunden. Kein Pydantic-Fallback nötig für Enum-Validierung von `worker_status` und `created_via`. | A-1 | Migration 004 (`client_id`) und Migration 008 (Tabellen-Rebuild) können `CHECK`-Constraints inline definieren. Tooling-Pydantic-Validatoren ergaenzen, ersetzen aber DB-Layer-Schutz nicht. |
| Schema-Migration 003 ist live angewendet, 27 neue Spalten existieren. Code funktioniert weiter trotz neuer Spalten, weil `add_*`/`update_*` explizite Spaltenlisten verwenden und `_row_to_*` Mapper nur auf alte Spalten zugreifen. | A-2 | Phase 0 startet auf Schema v3 als Ausgangspunkt, nicht v2. Migration 004 ist erste neue Migration in Phase 1. |
| FactSheet-Drift wurde bei Live-Test-Lauf entdeckt (262→266). Wert der Verifikation gegen Live-State bestätigt. | A-0 | Phase 0.5 nimmt aktuelle Test-Baseline 266 auf. Phase 4.1 wird neue Baseline gegen unified Schema kalibrieren. |

---

**End of Concept v0.3.**
