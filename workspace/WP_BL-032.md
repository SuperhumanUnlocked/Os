# WP 4.1.1x — BL-032 Profile/Model Source of Truth

**Version:** v1.2.1
**Datum:** 2026-04-18
**Parent WP:** 4.1.1 Assessment Center (Breakout)
**Naming:** Phase 4.1.1x (x-Suffix per Master.md §6 Breakout-Konvention)
**Status:** Approved — AP-a (complete), AP-b (complete), AP-c1a (complete, 2026-04-20), AP-c1b ready for execution
**Branch:** `feature/bl-032-source-of-truth`
**Vorgänger-Dokumente:**
- BL-032 Anlage (Chat 5 — 14-Layer-Inventar)
- BL-032 Brainstorm v0.1.0 (Options A/B/C/D)
- BL-032 Konzept-Entwurf v0.2.0 (konsolidierte Architektur)
- Triangle Round 2 → v0.3.0-Korrekturen
- Triangle Round 3 → v1.1.0-Härtungen
- Mini-Triangle v1.1.0 → v1.2.0 (Bridge-Drop)
- Chat 2 Pre-Migration-Review → v1.2.1 (Live-DB-Härtungen)

---

## Changelog v1.2.0 → v1.2.1 (Chat 2 Pre-Migration-Review)

Fünf Härtungen nach Chat-2-Inspektion der Live-DB (22 Profile) und Triangle-Review (ChatGPT + Gemini). Kein Scope-Bruch, kein Struktur-Wechsel — nur Schärfung der Migrations-Inputs und Consumer-Grenzen:

| # | Änderung | Betroffen |
|---|----------|-----------|
| 1 | `model_alias`-Ableitung: Kurator-Override-Map primär, Heuristik nur Fallback | §2.1a, §3 AP-a2 |
| 2 | Generations-Marker bleiben im `model_alias` (Qwen 2.5 ≠ Qwen 3, Llama 3.1 ≠ 3.3 ≠ 4) | §2.1a |
| 3 | `--device-host <ip>` Pflicht-CLI-Flag für AP-a2, kein Fallback auf runtime.json | §3 AP-a2, §7 Risiko #3 |
| 4 | `sync_ollama_instances` wird in AP-a2 mit umgebaut (Keying `local2.ollama.<model_alias>`) | §3 AP-a2 |
| 5 | Admin-CLI nur `list`+`show` portiert, Rest `@pytest.mark.xfail(strict=True)` mit AP-Referenz | §3 AP-a2 |

Zusätzlich: UI pro-Device-Feld-Konzept (RuntimeLauncher) bestätigt. Konsequenzen für Consumer-APs:

| # | Änderung | Betroffen |
|---|----------|-----------|
| 6 | `GET /api/profiles?device_id=<id>` Query-Parameter für UI-Filterung | §3 AP-c1 |
| 7 | Display-Name-Fallback vereinfacht: `(LocalN)` entfällt, weil Device im UI-Feld-Header steht | §3 AP-c2 |

Vollständige Alias-Map der 22 Bestands-Profile: `WP_BL-032_Design.md` v1.2.1 **Anlage A** (normativ).

---

## Changelog v1.1.0 → v1.2.0 (Bridge-Drop)

**Kernentscheidung:** Bridge-Regel §2.4 entfällt. Der Feature-Branch wird erst nach AP-c7 auf `master` gemergt — zwischenzeitliche Lauffähigkeit der alten Identifier ist unnötig, weil:

- Gepetto läuft aktuell im Speicher, entkoppelt vom Branch-State
- Rollback jederzeit über `git checkout master` verfügbar
- Kein stufenweises Merging, kein produktiver Zwischenzustand

**Konsequenzen:**

| # | Änderung | Betroffen |
|---|----------|-----------|
| 1 | §2.4 (Bridge-Regel) gelöscht, ersetzt durch §2.4 (Branch-Disziplin) | Architektur |
| 2 | AP-a1 wird schlanker: kein `RuntimeInstance.profile_id` als Optional-Feld | AP-a1 |
| 3 | AP-a2 wird Big-Bang: `runtime_instances`-Schema wird in einem Schritt ersetzt (neue PK `profile_id`, alte Spalte `runtime_profile_id` wegfällt) | AP-a2 |
| 4 | AP-c3 verliert Bridge-Ende-Logik, wird reduziert auf "Router + Admin + Agent-Spec-Generator" | AP-c3 |
| 5 | AP-c1 DoD bleibt dreifach, aber ohne Bridge-Halbsatz | AP-c1 |
| 6 | Risiko #3 (FK-Breakage) → Fallback "git checkout master" statt Bridge | §7 |
| 7 | Akzeptanzkriterium "Bridge-Regel §2.4 eingehalten" entfernt | §10 |
| 8 | Offene Frage Q2 "Bridge vs. Big-Bang" final: Big-Bang im Branch | §8 |

**Einsparung (grobe Schätzung):** 20–30 % weniger Code, kein Wegwerf-Bridge-Enforcement, weniger Test-Kopfstände.

---

## Changelog v1.0.0 → v1.1.0 (Triangle Round 3 Härtungen, historisch)

| # | Änderung | Quelle |
|---|----------|--------|
| 1 | `profile_alias` erlaubt optionale 4. Ebene für Quantisierung | Mirkos Vorschlag |
| 2 | `spark_llm` bleibt unverändert, nur `worker_authorized` dazu | ChatGPT Pt. 1 |
| 3 | `worker_capable` Kommentar → "authored technical assessment" | ChatGPT Pt. 2 |
| 4 | ~~Bridge-Regel explizit~~ (in v1.2.0 entfernt) | — |
| 5 | Duplikat-Regel: Unique-Constraint erzwingt Quant-Suffix | ChatGPT Pt. 4 + Mirko |
| 6 | AP-c1 DoD dreifach gesplittet | ChatGPT Pt. 5 |
| 7 | Sync-Quelle MVP: lokales `D:\Lab\Spark\profiles\` | Gemini |
| 8 | Display-Name-Fallback aus Alias-Formatierung | Gemini |
| 9 | Parser MODEL=-Regel strikt | Gemini |

---

## 1. Ist-Analyse aus der Codebasis

### 1.1 S0 Registry (bereits gut aufgestellt)

`D:\Lab\Gepetto\EC\registry\` — Production-Ready v0.1.0, 262 Tests.

| Datei | Inhalt | Rolle für dieses WP |
|-------|--------|---------------------|
| `models.py` | Dataclasses `Model`, `RuntimeInstance`, `InstanceWithModel` | Erweiterung um `Device`, `Profile`; `Model`/`RuntimeInstance` entfallen in AP-a2 |
| `store.py` | RegistryStore mit CRUD + Invarianten | Neue Methoden + Big-Bang-Migration |
| `admin.py` | CLI: list, show, add-instance, export, import, generate-specs | Erweiterung um update/delete-profile + sync-profiles |
| `migrate.py` | Bootstrap aus YAMLs | Ersatz durch `migrate_bl032.py` |
| `spec_generator.py` | Agent-YAML-Generierung aus Registry | Update auf neues Schema |

**DB-Stand:** 18 models + 22 runtime_instances. Alle `device="spark"`. `runtime_profile_id` als PK (z.B. `vllm-qwen32b-fp4`). FK `model_id` (z.B. `nvidia/Qwen3-32B-NVFP4`).

### 1.2 MK Policies (4 Files, teils schon auf Client-Ebene)

`D:\Lab\Gepetto\MK\policies\`:

| Datei | Keyed by | Status |
|-------|----------|--------|
| `clients.yaml` | `client_id` (4 Einträge: claude_desktop, chatgpt_desktop, spark_llm, gepetto_ui) | ✅ Richtige Achse, bleibt unverändert, nur `worker_authorized` als neues Feld |
| `worker_governance.yaml` | `model_id` (6 Einträge) | ❌ Wird **aufgelöst** — Felder wandern auf Profile-Ebene |
| `worker_policy.yaml` | `client_id` in `tool_permissions.spark_llm` | ✅ Bereits Client-keyed, bleibt |
| `zones.yaml` | `client_type` (external/local_remote/admin) | ✅ Orthogonal, bleibt unverändert |

### 1.3 S5 Workerbee Execution Profiles

`D:\Lab\Gepetto\EC\workerbee\`:

- `profiles/execution_profiles.yaml` — keyed by `model_id`, 5 Einträge
- `execution_profiles.py` — Loader (~100 LOC, simple YAML → ExecutionProfile-Dataclass)

**Felder:** `parser`, `reasoning_parser`, `chat_template`, `fc_capability`, `quantization`, `dtype`, `kv_cache_dtype`, `vllm_flags`, `quirks`. **Alle technisch, alle gehören zu S0 Profile-Tabelle.**

### 1.4 Spark Profile Scripts

`D:\Lab\Spark\profiles\` — 19 Files (10 vLLM + 6 TRT + 3 Helper).

**Informelle Struktur existiert bereits:**
```bash
# Container: vllm_qwen32b
# Port: 8001
# Model: nvidia/Qwen3-32B-NVFP4
# Expected VRAM: ~35 GB
# DRIFT GUARD: Fixed CLI flags below must match:
# → UI template: runtime_specs.v0.json → vllm_nvidia_playbook
```

Das Script schreibt bereits ein JSON-Manifest nach `/tmp/gepetto_run_*.json` beim Container-Start. Muss nur formalisiert werden.

### 1.5 Consumer-Code (Reichweite der Migration)

**Router (`D:\Lab\Gepetto\EC\router\`):** nutzt `profile_id` intensiv in `api/heavy.py`, `config/runtimes_loader.py`, `config/runtimes_schema.py`, `core/_agent_helpers.py`, `core/runtime_manager.py`.

**M² (`D:\Lab\Gepetto\M2\service.py`):** nutzt `model_id` als primären Join-Key (~15 Stellen), inkl. governance-Lookup `worker_governance[model_id]`.

**UI (`D:\Lab\Gepetto\EC\ui\js\`):** `model_id` + `runtime_profile_id` beide in Benutzung (panels/chat-view.js, panels/runtime-launch-panel.js, services/m2-client.js).

**Audit Logger (`D:\Lab\Gepetto\M2\audit_logger.py`):** loggt `model_id` für Audit-Trail.

**Größenordnung:** ca. 40–60 Call-Sites zu migrieren.

---

## 2. Ziel-Architektur

### 2.1 Drei Tabellen — Domain-sauber getrennt

```
┌────────────────────────────────────────────────────────────┐
│  S0 DEVICES     (EC-Domain, NEU)                           │
├────────────────────────────────────────────────────────────┤
│  device_id: TEXT PK      "local1", "local2"                │
│  display_name            "Home ProArt P16", "Spark1"       │
│  host, port              Netzwerk-Koordinaten              │
│  type                    local | remote                    │
│  registered_at           ISO-Timestamp                     │
│  KEIN status-Feld        Live-State in runtime_instances   │
└────────────────────────────────────────────────────────────┘
                          │ 1:n
┌─────────────────────────▼──────────────────────────────────┐
│  S0 PROFILES    (EC-Domain, ersetzt models +               │
│                  execution_profiles.yaml)                  │
├────────────────────────────────────────────────────────────┤
│  profile_id: INTEGER PK        Interner Anker (nie sichtbar)│
│  profile_alias: TEXT UNIQUE    3 oder 4 Ebenen:            │
│                                "local2.vllm.qwen32b"       │
│                                "local2.vllm.qwen8b.fp8"    │
│                                (device.runtime.model[.quant])│
│  device_id: FK                 → devices                    │
│  model_alias                   "qwen32b" (UI-Gruppierung)   │
│  ── scraped aus Script-Header: ────────────────────────── │
│  model_handle                  "nvidia/Qwen3-32B-NVFP4"    │
│  runtime                       vllm | trt | ollama | sglang│
│  container_image               "vllm:26.03.post1-py3"       │
│  port                          8001                         │
│  cli_flags_json                JSON                         │
│  ── authored via CLI: ─────────────────────────────────── │
│  display_name                  "Qwen3 32B (NVFP4, Spark)"   │
│  fc_parser                     "hermes" | null              │
│  max_tokens_default            Technisches Modell-Limit     │
│  context_allowed_json          [2048, ..., 32768] (BL-025)  │
│  capabilities_json             {tools: true, reasoning:...} │
│  worker_capable                bool (authored technical     │
│                                 assessment — später durch    │
│                                 Epoptis automatisierbar,    │
│                                 BL-001)                     │
│  chat_template                 string | null                │
│  reasoning_parser              string | null                │
│  quirks_json                   JSON                         │
│  last_synced_at                ISO-Timestamp                │
└────────────────────────────────────────────────────────────┘
                          │ 1:n
┌─────────────────────────▼──────────────────────────────────┐
│  S0 RUNTIME_INSTANCES   (BLEIBT inhaltlich — Schema neu)   │
├────────────────────────────────────────────────────────────┤
│  Big-Bang in AP-a2: neue PK + FK-Struktur                  │
│  profile_id: FK + PK     → profiles.profile_id (INTEGER)   │
│  endpoint, health_url    Live                              │
│  runtime_status          idle | loading | running | error  │
│  Exclusive-Slot-Invariante bleibt (keyed auf device via    │
│  profile → devices statt device-TEXT direkt)               │
└────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────┐
│  MK clients.yaml   (BLEIBT — erweitert)                    │
├────────────────────────────────────────────────────────────┤
│  Bestehende Struktur + neu:                                │
│    worker_authorized: bool    (MK-Policy-Gate)             │
│  KEINE Modell-Referenzen. KEINE Token-Limits.              │
│  KEIN Rename bestehender client_ids                        │
└────────────────────────────────────────────────────────────┘
```

### 2.1a Alias-Schema Regeln

**Format:** `<device_id>.<runtime>.<model_alias>[.<quant>]`

**Regex:** `^[a-z0-9]+\.[a-z]+\.[a-z0-9]+(\.[a-z0-9]+)?$`

| Situation | Alias-Form | Erzwungen durch |
|-----------|------------|-----------------|
| Genau eine Quant-Variante pro (device, runtime, model) | 3 Ebenen: `local2.vllm.qwen332b` | Konvention |
| Zwei oder mehr Quant-Varianten | 4 Ebenen, **beide müssen Suffix tragen**: `local2.vllm.qwen38b.nvfp4` + `local2.vllm.qwen38b.fp8` | Unique-Constraint auf `profile_alias` in DB |
| Kein Quant-Konzept (z.B. Ollama) | 3 Ebenen genügt | Konvention |

**Prinzip:** DB erzwingt, Operator entscheidet. Wenn zwei Profile denselben 3-Ebenen-Alias erzeugen würden, kracht der Unique-Index bei der Migration oder beim Sync.

**Kern-Konvention (v1.2.1):** Der `model_alias` enthält die **Major-Version** als Teil des Namens. Qwen 2.5 und Qwen 3 bekommen NICHT denselben Alias, Llama 3.1 / 3.3 / 4 sind getrennt. Begründung: verhindert semantische Vermischung zwischen Modellgenerationen — gerade dort, wo heuristische Alias-Herleitung aus unkonventionellen Namen (z.B. `NVIDIA-Nemotron-3-Nano-30B-A3B-FP8`) versagt. Umsetzung: Kurator-Override-Map aus `WP_BL-032_Design.md` §Anlage A ist primär, Heuristik nur Fallback für zukünftige saubere Einträge.

**Heute betroffen (Live-DB, Chat-2-Inspektion):** Genau **ein** echtes Kollisions-Paar in 22 Profilen: `nvidia/Qwen3-8B-NVFP4` + `nvidia/Qwen3-8B-FP8` auf Spark via vLLM → Migration in AP-a2 generiert automatisch Quant-Suffix aus `models.quantization`. Alle anderen 20 Profile laufen sauber mit 3-Ebenen-Alias; Cross-Runtime-Varianten (z.B. `openai/gpt-oss-120b` auf TRT + vLLM) sind durch Ebene 2 (Runtime) separiert.

### 2.2 Was verschwindet

| Artefakt | Grund |
|----------|-------|
| `worker_governance.yaml` | Felder technisch → Profiles. worker_authorized → clients.yaml |
| `execution_profiles.yaml` | Alle Felder technisch → Profiles. Loader durch S0-Aufruf ersetzt |
| `execution_profiles.py` | Obsolet |
| `models`-Tabelle | Konsolidiert in `profiles` (Identity + Technik in einer Zeile) |
| `runtime_instances.runtime_profile_id`-Spalte | Ersetzt durch `profile_id`-FK/PK in AP-a2 |

### 2.3 Was bleibt unverändert

- Shell-Scripts auf Spark/ProArt (hand-editierbar, nur Header formalisiert)
- `clients.yaml`-Grundstruktur — **`spark_llm` bleibt als client_id** (kein Rename in diesem WP)
- `worker_policy.yaml` (ist bereits client-keyed)
- `zones.yaml` (orthogonal)
- `runtime_specs.v0.json` (UI-Runtime-Templates, nicht in Scope)

### 2.4 Branch-Disziplin (ersetzt ehemalige Bridge-Regel)

**Zentrale Regel:**

> Der Feature-Branch `feature/bl-032-source-of-truth` wird **erst nach AP-c7 auf `master` gemergt**. Zwischenzustände müssen nicht lauffähig im Sinne von "alte + neue Identifier parallel bedienbar" sein. Tests müssen pro AP grün sein — das ist die Qualitätsschranke.

**Konsequenzen:**

- Ab AP-a2 existiert `runtime_profile_id` als Spalte nicht mehr. Consumer-Code, der in den APs c1/c2/c3 noch auf die alte Form greift, bricht im Test — das ist Absicht, nicht Bug.
- Kein Dual-Read, kein Dual-Write, kein Feature-Flag.
- Rollback-Option: `git checkout master` stellt die alte Welt sofort wieder her. Gepetto läuft speicher-resident ohnehin entkoppelt vom Branch.
- Merge-Konflikte mit `master` während der Laufzeit des Branches sind möglich, aber mit 7 Chats realistisch überschaubar.

**Kein Legacy-Fallback nach AP-a2.** Alle alten Identifier (`model_id` als Join-Key, `runtime_profile_id` als String-PK) sind dann schlicht weg. Consumer-Migration (AP-c1/c2/c3) reagiert auf harte Breaks.

---

## 3. Unterphase a — Datenmodell & Schema-Migration

**Ziel:** Neues S0-Schema steht, bestehende Daten migriert, alte Spalten weg.

### AP-a0 — Design-Doc

| Punkt | Detail |
|-------|--------|
| Design-Doc | `Workspace/WP_BL-032_Design.md` — Schema-DDL, Migration-Strategie, Alias-Generierungsregeln |
| Git | Branch `feature/bl-032-source-of-truth` offen; erster Commit = Design-Doc |
| DoD | Design-Doc committed |

### AP-a1 — Schema-Erweiterung + Dataclasses

| Punkt | Detail |
|-------|--------|
| Neue Tabelle | `devices (device_id PK, display_name, host, port, type, registered_at)` |
| Neue Tabelle | `profiles (profile_id INTEGER PK, profile_alias UNIQUE, device_id FK, ...)` |
| Schema-Änderung `runtime_instances` | **Keine** in AP-a1 — die komplette Ablösung passiert in AP-a2 (Big-Bang) |
| Dataclasses | `Device`, `Profile`, `ProfileWithDevice` in `models.py` (additiv) |
| Store-Methoden | `add_device`, `list_devices`, `get_device`, `update_device`, `delete_device`, `add_profile`, `list_profiles`, `get_profile_by_alias`, `get_profile_by_id`, `update_profile`, `delete_profile`, `list_profiles_by_device` |
| Invarianten | `profile_alias` unique, Format-Validation (Regex aus §2.1a) |
| Bootstrap | `store.py._SCHEMA_SQL` erweitern um neue Tabellen |
| Tests | ~30 neue Tests in `tests/test_store.py` |
| DoD | Alle Tests grün, Store-API vollständig für neue Tabellen, bestehende 262 Tests unverändert grün |

### AP-a2 — Big-Bang-Migration (Daten + Schema)

| Punkt | Detail |
|-------|--------|
| Script | `Gepetto/EC/registry/migrate_bl032.py` (einmalige Migration) |
| Schritt 0 | **Pflicht-CLI-Flag `--device-host <IP>`** — Skript bricht mit klarer Fehlermeldung ab, wenn Flag fehlt. Kein Default, kein Fallback aus `runtime.json`. Operator setzt bewusst die Spark-IP (z.B. `192.168.50.151`) |
| Schritt 1 | Backup der aktuellen `registry.db` als `registry.db.pre-bl032.bak` |
| Schritt 2 | `devices`-Tabelle füllen: `local2` = Spark (aus bestehendem `device="spark"`, host aus `--device-host`) |
| Schritt 3 | `profiles`-Tabelle füllen: für jede runtime_instance eine Zeile, profile_alias nach §2.1a Regel |
| Alias-Regel | `<device_id>.<runtime>.<model_alias>` — Quant-Suffix **nur** bei Kollision (in Live-DB: nur Qwen3-8B NVFP4/FP8) |
| Schritt 4 | `model_alias`-Ableitung: **Kurator-Override-Map primär** (Design §Anlage A, 22 Einträge), Heuristik nur Fallback für zukünftige saubere Einträge |
| Schritt 5 | Execution-Fields aus `execution_profiles.yaml` in `profiles`-Zeilen übernehmen (fc_parser, cli_flags_json, quirks_json, etc.) |
| Schritt 6 | Governance-Fields aus `worker_governance.yaml` nach `profiles.max_tokens_default`, `profiles.context_allowed_json`, `profiles.worker_capable` |
| Schritt 7 | **Schema-Ersetzung `runtime_instances`**: neue Tabelle `runtime_instances_new` mit PK `profile_id INTEGER REFERENCES profiles`, alle Runtime-Felder kopiert, alte Tabelle → rename-drop |
| Schritt 8 | **Data-Copy**: pro Zeile in alter `runtime_instances` → resolve `profile_id` via alias-Map → INSERT in `runtime_instances_new` |
| Schritt 9 | `models`-Tabelle dropen (Inhalte sind in profiles mitgezogen) |
| Schritt 10 | `SCHEMA_VERSION` in store.py auf 2 bumpen |
| `sync_ollama_instances` | In AP-a2 mit umgebaut: Keying von `f"ollama-{model_id}"` auf `local2.ollama.<model_alias>`. Nicht separater AP — Store-Tests würden sonst rot |
| Admin-CLI | Nur `list` + `show` auf neues Schema portiert. `add-instance`, `generate-specs`, `export`, `import` → `@pytest.mark.xfail(strict=True, reason="BL-032 AP-bX: ...")` mit explizitem Ziel-AP |
| Kollisions-Handling | Unique-Constraint erzeugt Fehler bei Duplikat → Operator muss Script-Header anpassen und Migration neu starten |
| Rollback | Backup-Datei wiederherstellbar, Git-Revert auf Schema-Migration, `git checkout master` für Gesamt-Rollback |
| DoD | Alle 22 Instances haben gültige `profile_alias` gemäß Design §Anlage A; `worker_governance.yaml` + `execution_profiles.yaml` vollständig aufgelöst; alte Spalten + `models`-Tabelle weg; Migration idempotent; `sync_ollama_instances` mit neuem Keying; Admin-CLI `list`+`show` grün |

### AP-a3 — MK Clients erweitern

| Punkt | Detail |
|-------|--------|
| Datei | `Gepetto/MK/policies/clients.yaml` |
| Änderung | **KEIN Rename bestehender client_ids.** `spark_llm` bleibt `spark_llm` |
| Neues Feld | `worker_authorized: true` für `spark_llm` |
| Zukunft | Wenn ProArt-Node dazukommt: separater Client (z.B. `proart_llm`) mit eigenem `worker_authorized` |
| Migration-Logik | M² liest beim Start `spark_llm` aus clients.yaml, prüft `worker_authorized` |
| Nicht hier | Token-Limits, Context-Limits (Technik, bleiben weg) |
| Tests | Governance-Bundle-Tests in `Gepetto/M2/tests/` aktualisieren |
| DoD | clients.yaml validiert, M² liest erfolgreich |

### AP-a4 — Unit-Tests für Schema

| Punkt | Detail |
|-------|--------|
| Umfang | CRUD für Devices + Profiles, Alias-Validation (inkl. 3- und 4-Ebenen-Form), FK-Kaskaden, Invarianten, Unique-Constraint-Violation bei Duplikat |
| Regression | Alle 262 bestehenden Registry-Tests müssen grün bleiben in AP-a1. Nach AP-a2 werden Tests angepasst auf neues Schema — kein Parallelbetrieb |
| DoD | Testlauf: `pytest Gepetto/EC/registry/tests/ -v` → 290+ passed |

---

## 4. Unterphase b — Sync-Mechanismus & Integration

**Ziel:** Shell-Scripts sind Quelle für scraped fields, Sync-Command pflegt die Brücke zwischen Script-Realität und DB.

### AP-b1 — Kanonischer Metadaten-Block in Scripts

| Punkt | Detail |
|-------|--------|
| Spec-Dokument | `Workspace/PROFILE_METADATA_SPEC.md` — Format, Feldliste, Regex |
| Format | YAML-in-Kommentar-Block, begrenzt durch `# ┌─ GEPETTO PROFILE METADATA ─` / `# └──` |
| Pflichtfelder | `profile_alias`, `device_id`, `model_alias`, `model_handle`, `runtime`, `container_image`, `port` |
| Optionale Felder | `notes`, `last_updated`, `generated_from_s0` |
| Migration | Alle 16 Profile-Scripts (10 vLLM + 6 TRT) mit Block versehen |
| Beispiel | `Spark/profiles/vllm_qwen32b_start.sh` → Header-Block vor `source ~/.config/gepetto/secrets.env` |
| **MODEL=-Strikt-Regel** | `MODEL=` muss auf eigener Zeile am Zeilenanfang stehen. **Kein** `export MODEL=...`. **Kein** Funktions-Scope. **Kein** mehrzeiliges Expand. Abweichung = Sync-Fail für dieses Script |
| Body-Validation | Regex `^MODEL=["\']?([^"\'\s]+)` muss `model_handle` aus Header matchen — hard fail bei Mismatch |
| DoD | Alle Scripts haben Block, Spec signed-off, Git-commit pro Script |

### AP-b2 — Sync-Parser

| Punkt | Detail |
|-------|--------|
| Neue Datei | `Gepetto/EC/registry/sync_parser.py` |
| Funktion | `parse_profile_script(path: Path) -> ProfileMetadata` |
| Parser | Extract Block per Regex, YAML-Load des Inner-Content, Body-Validation via Regex (MODEL=-Strikt-Regel aus AP-b1) |
| Hard-Fail-Cases | Block fehlt, YAML invalid, Body-Header-Mismatch, Pflichtfeld fehlt, MODEL= nicht am Zeilenanfang |
| Parser-Prinzip | "Hart, dumm und pragmatisch" — kein Bash-Interpreter, keine Variablen-Auflösung, keine Scope-Analyse |
| Return | `ProfileMetadata`-Dataclass oder `SyncError`-Exception |
| Tests | ~15 Tests: valide Blocks, fehlende Felder, YAML-Fehler, Mismatch-Szenarien, MODEL=-Scope-Verletzungen |
| Dependencies | `pyyaml` (bereits vorhanden) |
| DoD | Parser robust, alle Testcases grün, Fehlermeldungen eindeutig |

### AP-b3 — `admin sync-profiles` Command

| Punkt | Detail |
|-------|--------|
| Erweiterung | `Gepetto/EC/registry/admin.py` — neues Sub-Command `sync-profiles` |
| Flags | `--device <id>`, `--all`, `--dry-run`, `--apply`, `--verify-all` |
| **Quell-Pfad MVP** | **Lokaler Windows-Pfad `D:\Lab\Spark\profiles\`** — Scripts via Git-Clone lokal verfügbar. Kein SSH-Pull in diesem WP |
| Pfad-Konfiguration | Pfad pro Device konfigurierbar (für spätere ProArt-Integration: `D:\Lab\ProArt\profiles\`) |
| Dry-Run-Output | Diff pro Profil: was ist neu, was ändert sich, was fehlt |
| Apply-Logic | Nur scraped fields aktualisieren, authored fields unangetastet, Transaktion per Device |
| Konflikt-Handling | Hard-Fail bei Header/Body-Mismatch (pro Profil, nicht global) |
| Verify-All | Liest alle Scripts, vergleicht mit DB, liefert Drift-Report (Read-Only) |
| Tests | ~20 Tests inkl. Integration mit Mock-Scripts |
| DoD | Sync idempotent, dry-run zeigt Diff korrekt, apply aktualisiert nur scraped fields |

### AP-b4 — Admin CLI Update/Delete

| Punkt | Detail |
|-------|--------|
| Erweiterung | `admin.py` — Sub-Commands `update-profile`, `delete-profile` |
| Scope | Nur authored fields via update (fc_parser, capabilities, etc.) |
| Delete | Prüft FK-Constraints (keine aktive runtime_instance) |
| Tests | ~10 Tests |
| DoD | CLI vollständig, Store-Methoden-Wrapper konsistent |

### AP-b5 — Spec-Generator auf neues Schema

| Punkt | Detail |
|-------|--------|
| Datei | `Gepetto/EC/registry/spec_generator.py` |
| Änderung | Liest aus `profiles` statt `runtime_instances`, keyed per `profile_alias` |
| Output | Dateinamen aus `profile_alias` (z.B. `local2.vllm.qwen32b.yaml`) |
| Backward-Compat | **Keine.** Alte YAML-Filenames sind nach AP-c3 weg |
| Tests | `test_spec_generator.py` anpassen |
| DoD | `admin generate-specs` produziert YAMLs mit neuen Identifiern |

---

## 5. Unterphase c — Consumer-Migration & Cleanup

**Ziel:** Alle Consumer nutzen `profile_alias` statt HF-Handle-Strings. Legacy-Artefakte gelöscht.

### AP-c1 — S5 + M² auf profile_alias ⚠️ **Kritischer AP**

| Punkt | Detail |
|-------|--------|
| M² (`M2/service.py`) | `worker_governance[model_id]` → `profile.worker_capable AND client.worker_authorized` |
| M² Routing-Funktion | `_check_worker_eligibility(profile_alias, client_id)` neu |
| M² Profile-Endpoint | `/api/profiles` liefert `profile_alias` als Primärkey |
| M² Device-Filter (v1.2.1) | `/api/profiles?device_id=<id>` — Query-Parameter für RuntimeLauncher pro-Device-Feld |
| S5 (`EC/workerbee/`) | `execution_profiles.load_execution_profiles()` ersetzt durch `RegistryStore.get_profile_by_alias()` |
| S5 In-Memory-Cache | S5-Startup lädt alle Profile einmalig in Dict für Performance |
| S5 Preflight (`preflight.py`) | Validiert gegen `profile.context_allowed`, nicht mehr gegen `max_seq_len` |
| Audit-Logger | loggt `profile_alias` statt `model_id` (HF-Handle bleibt als Kontext-Feld) |
| Tests | M²-Tests + S5-Tests aktualisieren, Routing-Regressionen durch alle Pfade |
| **DoD 1** | **Worker-Pfad funktioniert:** End-to-End-Test — Client `spark_llm` sendet Worker-Request mit neuem `profile_alias`, M² routet zu S5, S5 resolved Profile, Worker führt aus. Green-Path und Deny-Path (worker_authorized=false) beide geprüft |
| **DoD 2** | **Chat-Pfad funktioniert:** Client sendet Chat-Request, M² routet zu S2, S2 resolved LLM-Endpoint aus runtime_instances, Antwort kommt zurück. Ollama- und Heavy-Profile beide geprüft |
| **DoD 3** | **Audit-Felder korrekt:** audit_logger-Entries enthalten `profile_alias` + optional `model_handle` als Kontext. Spot-Check von 5 Audit-Zeilen nach Multi-Request-Smoke-Test |
| DoD Gesamt | 82+55 MK-Tests + 195 S5-Tests grün + alle 3 DoDs oben explizit verifiziert |

### AP-c2 — UI auf profile_alias

| Punkt | Detail |
|-------|--------|
| `services/m2-client.js` | `runModel(modelId)` → `runProfile(profileAlias)`, API-Calls auf neuen Identifier |
| `panels/chat-view.js` | `getWorkerInfo(runtime_profile_id)` → `getWorkerInfo(profile_alias)`, Resolver-Code simplifiziert |
| `panels/chat-view-worker.js` | `result.model_id` → `result.profile_alias` für Chat-Darstellung |
| `panels/runtime-launch-panel.js` | Profile-Dropdown nutzt `profile_alias`, UI-Beschriftung mit `display_name` aus Profile |
| UI-Status-Badges | Runtime-Badges lesen `profile.runtime`, nicht mehr aus Profile-ID-Suffix |
| **Display-Name-Fallback** (v1.2.1 vereinfacht) | Wenn `profile.display_name` leer: generieren aus Alias. Regel: `local2.vllm.qwen332b` → `Qwen3 32B (vLLM)`. Bei 4-Ebenen-Alias `local2.vllm.qwen38b.fp8` → `Qwen3 8B FP8 (vLLM)`. `(LocalN)` entfällt — UI hat pro-Device-Feld (RuntimeLauncher), Device steht bereits im Feld-Header. Client-seitige Utility-Function |
| Backward-Compat | **Keine.** UI akzeptiert nur neue Identifier |
| Tests | JS-Tests aktualisieren, Smoke-Test durch Browser |
| DoD | UI zeigt konsistente Namen durchgängig, keine "FP4"-Legacy-Suffixe mehr |

### AP-c3 — Router + Admin + Agent-Spec-Generator

| Punkt | Detail |
|-------|--------|
| `EC/router/api/heavy.py` | `request.profile_id` (String) → `request.profile_alias` |
| `EC/router/config/runtimes_loader.py` | Liest Profile aus S0 mit neuer Struktur |
| `EC/router/config/runtimes_schema.py` | Pydantic-Modelle aktualisiert |
| `EC/router/core/runtime_manager.py` | `load_profile(profile_alias)`, `try_begin_load(profile_alias)` |
| `EC/router/core/_agent_helpers.py` | Agent-Resolver nutzt `profile_alias` |
| Admin CLI | `list`/`show` Outputs zeigen `profile_alias` primär, HF-Handle als Info |
| Agent-Spec-Filenames | `local2.vllm.qwen32b.yaml` statt `vllm-qwen32b-fp4.yaml` |
| Spark-Agent | Liest neue Filenames (agent-seitig kein Code-Change nötig, nur Dateinamen) |
| Tests | 51 Router-Tests grün, Admin-Tests grün |
| DoD | End-to-End Heavy-Profile-Start erfolgreich mit neuem Identifier |

### AP-c4 — `execution_profiles.yaml` + Loader löschen

| Punkt | Detail |
|-------|--------|
| Löschen | `Gepetto/EC/workerbee/profiles/execution_profiles.yaml` |
| Löschen | `Gepetto/EC/workerbee/execution_profiles.py` |
| S5-Startup | In-memory Cache aus S0-Abfrage (10 Zeilen Code in `http_adapter.py`) |
| Verify | `pytest Gepetto/EC/workerbee/tests/` — alle Tests grün |
| DoD | Kein Verweis mehr auf execution_profiles-Modul im Code |

### AP-c5 — `worker_governance.yaml` löschen

| Punkt | Detail |
|-------|--------|
| Löschen | `Gepetto/MK/policies/worker_governance.yaml` |
| M² Startup | `_load_worker_governance()` entfernt |
| Governance-Bundle | Wird aus `profiles.worker_capable` + `clients[client_id].worker_authorized` konstruiert |
| Tests | MK-Tests aktualisieren, Routing-Test durchlaufen lassen |
| DoD | Kein Code-Pfad liest mehr worker_governance.yaml |

### AP-c6 — Drift-Verify + CLI-Helpers

| Punkt | Detail |
|-------|--------|
| `admin sync-profiles --verify-all` | Read-Only-Check aller Scripts + DB, Exit-Code ungleich null bei Drift |
| CI-Integration | Später optional: Verify in Pre-Commit-Hook |
| Logging | Klare Log-Ausgabe, tabellarisch |
| DoD | Command läuft, findet artifizielle Drifts in Tests |

### AP-c7 — Fact-Sheets, Docs, Merge

| Punkt | Detail |
|-------|--------|
| Fact-Sheet Update | `Gepetto/EC/registry/FACT_SHEET.md` — neues Schema, neue Methoden |
| Fact-Sheet Update | `Gepetto/M2/FACT_SHEET.md` — Routing-Logik |
| Fact-Sheet Update | `Gepetto/EC/workerbee/FACT_SHEET.md` — Execution-Profile-Bezug weg |
| Master.md | Section 6 Phase-4.1.1x als completed markieren, Test-Baseline aktualisieren |
| Backlog-Cleanup | BL-032 aus BacklogMaster.md als promoted zum WP entfernen, BL-025 resolved markieren |
| Migration-Doc | `Workspace/WP_BL-032_Migration_Report.md` mit Vor/Nach-Vergleich |
| Tests | Gesamt-Baseline: 1036 → ca. 1100+ passed |
| Merge | PR nach Triangle-Review-Signoff, Tag `v4.1.1x.0` |
| DoD | Alle Dokumentation aktuell, Branch gemergt, Handoff-Dokument für nächsten Chat |

---

## 6. Dependencies & Sequenzierung

```
Unterphase a ──▶ Unterphase b ──▶ Unterphase c
    │                │                │
    │                │                ├── c1 (S5+M²)   ← Kritisch
    │                │                ├── c2 (UI)      ← parallel zu c1 möglich
    │                │                ├── c3 (Router)  ← parallel zu c1 möglich
    │                │                ├── c4 (exec_profiles löschen)   ← nach c1
    │                │                ├── c5 (worker_gov löschen)      ← nach c1
    │                │                ├── c6 (Drift-Verify)
    │                │                └── c7 (Docs, Merge)
    │                │
    │                ├── b1 (Scripts Header)
    │                ├── b2 (Parser)
    │                ├── b3 (Sync-CLI)
    │                ├── b4 (Update/Delete-CLI)
    │                └── b5 (Spec-Gen Update)
    │
    ├── a0 (Design)
    ├── a1 (Schema additiv)
    ├── a2 (Big-Bang Migration)  ← Ab hier bricht Legacy-Code im Branch
    ├── a3 (MK Clients)
    └── a4 (Tests)
```

**Critical Path:** a1 → a2 → b2 → b3 → c1 → c3 → c7.

**Kein Bridge-Fenster.** Nach AP-a2 ist die alte Welt im Branch weg. Consumer-Code bricht bis c1/c2/c3 greifen — Tests rot im Branch ist erlaubt zwischen APs, final DoD jedes APs ist aber grün.

**Kombinierbar pro Chat:**
- Chat 1: a0 + a1 + a4
- Chat 2: a2 + a3
- Chat 3: b1 (kann lange dauern — 16 Scripts)
- Chat 4: b2 + b3 + b4 + b5
- Chat 5: c1 (der kritische, mit dreifachem DoD)
- Chat 6: c2 + c3
- Chat 7: c4 + c5 + c6 + c7

Insgesamt ~7 Chats, mit gesunder Redundanz gegen Token-Limits.

---

## 7. Risiken & Fallbacks

| # | Risiko | Wahrsch. | Impact | Fallback |
|---|--------|----------|--------|----------|
| 1 | AP-c1 bricht Routing subtil (Heisenbug) | M | Hoch | Dreifacher DoD (Worker/Chat/Audit) erzwingt explizite Prüfung jedes Pfads |
| 2 | Metadata-Block in Scripts wird vom Operator vergessen | M | Mittel | Hard-Fail im Sync; Operator kann Body editieren, Sync greift bei nächster Gelegenheit |
| 3 | FK-Breakage bei Migration | L | Hoch | `git checkout master` für Gesamt-Rollback; Backup-File für DB-only-Rollback; `--device-host` Pflicht-Flag verhindert fehlerhaftes Host-Feld (v1.2.1) |
| 4 | UI-Migration übersieht JS-Callsite | M | Niedrig | Grep-Sweep in AP-c2, browser-basierter Smoke-Test |
| 5 | Spec-Generator produziert inkompatible YAMLs für Spark-Agent | L | Hoch | AP-b5 mit Content-Diff-Verify vor Filename-Wechsel |
| 6 | Test-Baseline bricht irreversibel | L | Hoch | Feature-Branch, PR erst nach 100% grün, keine Merge ohne Signoff |
| 7 | Unique-Constraint-Violation bei Migration (Qwen3-8B NVFP4 + FP8) | H | Niedrig | Erwarteter Fall — Operator setzt Quant-Suffix, Migration neu starten |
| 8 | Merge-Konflikte mit `master` während Branch-Laufzeit | M | Niedrig | 7 Chats realistisch überschaubar; `git rebase` bei Bedarf |

---

## 8. Entschiedene Fragen

| # | Frage | Entscheidung |
|---|-------|--------------|
| 1 | Alias-Kollisionen | Quant-Suffix als 4. Ebene erlaubt; bei Duplikat durch DB-Unique-Constraint erzwungen. Regel §2.1a |
| 2 | Bridge-Period vs. Big-Bang | **Big-Bang im Branch** (v1.2.0) — Branch-Disziplin §2.4 statt Bridge-Regel |
| 3 | Sync-Quelle | MVP: lokales `D:\Lab\Spark\profiles\`. SSH-Pull später (eigenes Backlog-Item) |
| 4 | Test-Baseline | 1100+ realistisch, jedes Parser-Edge-Case + CRUD braucht Test |
| 5 | UI-Display-Name-Fallback | Generiert aus Alias-Formatierung (Regel in AP-c2) |
| 6 | AP-c1 DoD-Schärfe | Dreifach gesplittet: Worker-Pfad, Chat-Pfad, Audit-Felder |
| 7 | `model_alias`-Ableitung (v1.2.1) | Kurator-Override-Map primär (Design §Anlage A), Heuristik nur Fallback. Live-DB-Befund: 12 von 22 Heuristik-Outputs wären semantisch schlecht |
| 8 | `devices.host` Quelle (v1.2.1) | Pflicht-CLI-Flag `--device-host <IP>`. Kein Default, kein runtime.json-Fallback |
| 9 | UI Device-Kontext im Namen (v1.2.1) | Nicht nötig: RuntimeLauncher hat pro-Device-Feld, Device steht bereits im Feld-Header |

---

## 9. Explizit außerhalb des Scope

| Thema | Warum raus |
|-------|-----------|
| UI-Button "Update LLM Database" | Separates kleines WP (4.1.1x.d oder BL-032.5) — CLI-first, UI später |
| SSH-Pull für Remote-Scripts | Später, sobald ProArt-Profile existieren |
| Automatische Container-Update-Erkennung (BL-039) | Eigenes Backlog-Item |
| Multi-Instance-Support (ein Profil mehrfach laufen) | Strukturell nicht im Modell, explizit Non-Goal |
| Governance-Hierarchien (Client-Gruppen, Rollen) | Nicht-Ziel in diesem WP |
| `runtime_specs.v0.json` Refactoring | UI-Runtime-Templates, orthogonal |
| ProArt-seitige Agent-Deployment | BL-036 / Phase 4.1.3 |
| Client-ID-Renaming (spark_llm → llm_local2) | Explizit rausgenommen — bleibt `spark_llm` |
| Variant-Management UI / Scheduling | Nicht-Ziel; 4-Ebenen-Alias ist reine Namens-Syntax |

---

## 10. Akzeptanzkriterien für WP-Abschluss

- [ ] Neues S0-Schema deployed, 22 Profile erfolgreich migriert
- [ ] `worker_governance.yaml` + `execution_profiles.yaml` gelöscht, keine Code-Referenzen
- [ ] clients.yaml um `worker_authorized` erweitert, M² nutzt es — `spark_llm` nicht umbenannt
- [ ] 16 Scripts mit validem Metadata-Block, MODEL=-Strikt-Regel eingehalten
- [ ] `admin sync-profiles --verify-all` auf Baseline ohne Drift
- [ ] Handle-Rename-Test: Scrip-Header-Change + Sync + Consumer-Sicht korrekt (End-to-End)
- [ ] Router-Stack startet Heavy-Profil über neue Identifier
- [ ] AP-c1 dreifacher DoD verifiziert (Worker/Chat/Audit)
- [ ] UI zeigt durchgängige Namen (keine FP4-Legacy mehr), Fallback-Regel für Display-Name aktiv
- [ ] Test-Baseline: 1100+ passed, 0 failed
- [ ] Fact-Sheets aktuell
- [ ] Triangle-Review signoff auf finale Implementation

---

## 11. Prozess zum Go-Live

1. ✅ Triangle Round 3 signoff eingeholt (ChatGPT PASS mit 4 Härtungen, Gemini PASS) — Härtungen in v1.1.0 eingearbeitet
2. ✅ Mini-Triangle v1.1.0 → v1.2.0 (Bridge-Drop): ChatGPT PASS
3. ✅ Dokument persistiert als `Workspace/WP_BL-032.md` v1.2.0
4. Feature-Branch `feature/bl-032-source-of-truth` offen, AP-Chain gemäß §6 starten
5. Pro AP: Code → Tests → Commit (alle mit `--no-verify` per Master.md-Konvention)
6. Nach AP-c7: Merge, Tag `v4.1.1x.0`, Handoff für nächsten Chat

---

## Anhang — Wichtige Code-Referenzen (für Implementierer)

| Konzept | Primär-Datei(en) | LOC-Schätzung |
|---------|------------------|---------------|
| S0 Schema-Änderung | `Gepetto/EC/registry/{store.py, models.py, migrate_bl032.py}` | ~400 LOC new, ~80 changed |
| Sync-Parser | `Gepetto/EC/registry/sync_parser.py` (neu) | ~150 LOC |
| Admin CLI-Erweiterung | `Gepetto/EC/registry/admin.py` | ~200 LOC added |
| M² Migration | `Gepetto/M2/service.py` | ~50 LOC changed |
| S5 Migration | `Gepetto/EC/workerbee/{http_adapter.py, preflight.py}` | ~30 LOC changed |
| Router Migration | `Gepetto/EC/router/{api/heavy.py, config/*, core/*}` | ~80 LOC changed |
| UI Migration | `Gepetto/EC/ui/js/{services/m2-client.js, panels/*.js}` | ~60 LOC changed |
| Script-Headers | `Spark/profiles/*.sh` × 16 | ~15 LOC pro Script |

**Gesamt:** ~800 LOC new + ~300 LOC changed (gegenüber v1.1.0: −200 LOC dank Bridge-Entfall).
