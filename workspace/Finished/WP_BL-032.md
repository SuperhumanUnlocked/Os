# WP 4.1.1x — BL-032 Profile/Model Source of Truth

**Version:** v1.1.0
**Datum:** 2026-04-17
**Parent WP:** 4.1.1 Assessment Center (Breakout)
**Naming:** Phase 4.1.1x (x-Suffix per Master.md §6 Breakout-Konvention)
**Status:** Approved — persisted, awaiting AP-a0 start
**Branch:** `feature/bl-032-source-of-truth` (zu öffnen mit AP-a0)
**Vorgänger-Dokumente:**
- BL-032 Anlage (Chat 5 — 14-Layer-Inventar)
- BL-032 Brainstorm v0.1.0 (Options A/B/C/D)
- BL-032 Konzept-Entwurf v0.2.0 (konsolidierte Architektur)
- Triangle Round 2 → v0.3.0-Korrekturen
- Triangle Round 3 → v1.1.0-Härtungen (dieses Dokument)

---

## Changelog v1.0.0 → v1.1.0 (Triangle Round 3 Härtungen)

| # | Änderung | Quelle |
|---|----------|--------|
| 1 | `profile_alias` erlaubt optionale 4. Ebene für Quantisierung (`local2.vllm.qwen8b.fp8`) — erzwungen bei Duplikat durch Unique-Constraint | Mirkos Vorschlag |
| 2 | `spark_llm` bleibt unverändert, nur `worker_authorized` dazu — kein Rename | ChatGPT Pt. 1 |
| 3 | `worker_capable` Kommentar → "authored technical assessment" (Epoptis existiert heute nicht in der Rolle) | ChatGPT Pt. 2 |
| 4 | Bridge-Regel explizit: alte Identifier **lesbar bis AP-c3 grün**, **nicht schreibbar nach AP-a2** | ChatGPT Pt. 3 |
| 5 | Duplikat-Regel: Unique-Constraint auf `profile_alias` erzwingt Quant-Suffix bei Namens-Kollision | ChatGPT Pt. 4 + Mirko |
| 6 | AP-c1 DoD dreifach gesplittet: Worker-Pfad, Chat-Pfad, Audit-Felder separat geprüft | ChatGPT Pt. 5 |
| 7 | Sync-Quelle für MVP: lokales `D:\Lab\Spark\profiles\` (kein SSH-Pull in diesem WP) | Gemini |
| 8 | Display-Name-Fallback aus Alias-Formatierung definiert | Gemini |
| 9 | Parser MODEL=-Regel strikt: Zeilenanfang, kein `export`, kein Funktions-Scope | Gemini |

---

## 1. Ist-Analyse aus der Codebasis

### 1.1 S0 Registry (bereits gut aufgestellt)

`D:\Lab\Gepetto\EC\registry\` — Production-Ready v0.1.0, 262 Tests.

| Datei | Inhalt | Rolle für dieses WP |
|-------|--------|---------------------|
| `models.py` | Dataclasses `Model`, `RuntimeInstance`, `InstanceWithModel` | Muss um `Device`, `Profile`-Felder erweitert werden |
| `store.py` | RegistryStore mit CRUD + Invarianten | Neue Methoden + Migration |
| `admin.py` | CLI: list, show, add-instance, export, import, generate-specs | **Fehlt: update-instance, delete-instance als CLI** (Store-Methoden existieren) |
| `migrate.py` | Bootstrap aus YAMLs | Muss für Schema-Migration erweitert werden |
| `spec_generator.py` | Agent-YAML-Generierung aus Registry | Update auf neue Identifier |

**DB-Stand:** 18 models + 22 runtime_instances. Alle `device="spark"`. `runtime_profile_id` als PK (z.B. `vllm-qwen32b-fp4`). FK `model_id` (z.B. `nvidia/Qwen3-32B-NVFP4`).

### 1.2 MK Policies (4 Files, teils schon auf Client-Ebene)

`D:\Lab\Gepetto\MK\policies\`:

| Datei | Keyed by | Status |
|-------|----------|--------|
| `clients.yaml` | `client_id` (4 Einträge: claude_desktop, chatgpt_desktop, spark_llm, gepetto_ui) | ✅ Richtige Achse, bleibt unverändert, nur `worker_authorized` als neues Feld |
| `worker_governance.yaml` | `model_id` (6 Einträge) | ❌ Wird **aufgelöst** — Felder wandern auf Profile-Ebene |
| `worker_policy.yaml` | `client_id` in `tool_permissions.spark_llm` | ✅ Bereits Client-keyed, bleibt |
| `zones.yaml` | `client_type` (external/local_remote/admin) | ✅ Orthogonal, bleibt unverändert |

**Wichtige Einsicht:** clients.yaml und worker_policy.yaml sind schon auf der richtigen Abstraktionsebene. Nur worker_governance.yaml kracht gegen das Modell-keying.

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

Das Script schreibt bereits ein JSON-Manifest nach `/tmp/gepetto_run_*.json` beim Container-Start. **Wir haben also schon Kultur für strukturierte Metadaten — muss nur formalisiert werden.**

### 1.5 Consumer-Code (Reichweite der Migration)

**Router (`D:\Lab\Gepetto\EC\router\`):** nutzt `profile_id` intensiv in `api/heavy.py`, `config/runtimes_loader.py`, `config/runtimes_schema.py`, `core/_agent_helpers.py`, `core/runtime_manager.py`.

**M² (`D:\Lab\Gepetto\M2\service.py`):** nutzt `model_id` als primären Join-Key (~15 Stellen), inkl. governance-Lookup `worker_governance[model_id]`.

**UI (`D:\Lab\Gepetto\EC\ui\js\`):** `model_id` + `runtime_profile_id` beide in Benutzung (panels/chat-view.js, panels/runtime-launch-panel.js, services/m2-client.js). Kommentar aus Code: "Resolve runtime_profile_id → canonical model_id via cached unified profiles".

**Audit Logger (`D:\Lab\Gepetto\M2\audit_logger.py`):** loggt `model_id` für Audit-Trail.

**Größenordnung:** ca. 40–60 Call-Sites zu migrieren. Nicht trivial, aber auch nicht chaotisch.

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
│  S0 RUNTIME_INSTANCES   (BLEIBT — Laufzeitstatus)          │
├────────────────────────────────────────────────────────────┤
│  Heutiger Schema-Umfang, nur FK-Update:                    │
│  profile_id: FK          → profiles.profile_id (INTEGER)   │
│  endpoint, health_url    Live                              │
│  runtime_status          idle | loading | running | error  │
│  Exclusive-Slot-Invariante bleibt                          │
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
| Genau eine Quant-Variante pro (device, runtime, model) | 3 Ebenen: `local2.vllm.qwen32b` | Konvention |
| Zwei oder mehr Quant-Varianten | 4 Ebenen, **beide müssen Suffix tragen**: `local2.vllm.qwen8b.nvfp4` + `local2.vllm.qwen8b.fp8` | Unique-Constraint auf `profile_alias` in DB |
| Kein Quant-Konzept (z.B. Ollama) | 3 Ebenen genügt | Konvention |

**Prinzip:** DB erzwingt, Operator entscheidet. Wenn zwei Profile denselben 3-Ebenen-Alias erzeugen würden, kracht der Unique-Index bei der Migration oder beim Sync — der Operator muss dann explizit Quant-Suffix in den Script-Headern setzen.

**Heute betroffen (aus Ist-Analyse):** `nvidia/Qwen3-8B-NVFP4` + `nvidia/Qwen3-8B-FP8` laufen beide auf Spark via vLLM. Migration in AP-a2 muss für diese beiden Suffixe generieren.

### 2.2 Was verschwindet

| Artefakt | Grund |
|----------|-------|
| `worker_governance.yaml` | Felder (max_tokens, context_limit) sind technische Attribute → Profiles. worker_authorized → clients.yaml. |
| `execution_profiles.yaml` | Alle Felder technisch → Profiles. Loader durch S0-Aufruf ersetzt. |
| `execution_profiles.py` | Obsolet. |
| `models`-Tabelle | Wird in `profiles` konsolidiert (Identity + Technik in einer Zeile). |

### 2.3 Was bleibt unverändert

- Shell-Scripts auf Spark/ProArt (hand-editierbar, nur Header formalisiert)
- `runtime_instances`-Tabelle (Laufzeitstatus)
- `clients.yaml`-Grundstruktur — **`spark_llm` bleibt als client_id** (kein Rename in diesem WP, bekommt nur neues Feld `worker_authorized`)
- `worker_policy.yaml` (ist bereits client-keyed)
- `zones.yaml` (orthogonal)
- `runtime_specs.v0.json` (UI-Runtime-Templates, nicht in Scope)

### 2.4 Bridge-Regel für Legacy-Identifier

**Zentrale Regel, keine Ausnahmen:**

> Alte Identifier (`model_id` als Join-Key, `runtime_profile_id` als String-PK) bleiben **lesbar bis AP-c3 grün ist**. Sie sind **nicht schreibbar nach AP-a2**.

**Phasen:**

| Phase | Alte Form | Neue Form |
|-------|-----------|-----------|
| Vor AP-a2 | Read + Write (aktueller Zustand) | existiert nicht |
| Nach AP-a2, vor AP-c3 | **Read only** (Bridge) | Read + Write (primär) |
| Nach AP-c3 | existiert nicht mehr | Read + Write (alleinig) |

**Konsequenz:** Alle neuen Writes nach AP-a2 gehen durch neue Identifier. Alte Identifier dienen nur noch zur Auflösung historischer Referenzen während der Consumer-Migration. Nach AP-c3 werden die Bridge-Spalten und Legacy-Pfade entfernt.

---

## 3. Unterphase a — Datenmodell & Schema-Migration

**Ziel:** Neues S0-Schema steht und ist backfilled. Alte Tabellen parallel verfügbar für Übergangsphase.

### AP-a0 — Branch + Design-Doc

| Punkt | Detail |
|-------|--------|
| Branch | `feature/bl-032-source-of-truth` auf `D:\Lab` (master) |
| Design-Doc | `Workspace/WP_BL-032_Design.md` — Schema-DDL, Migration-Strategie, Alias-Generierungsregeln |
| Git | `git checkout -b feature/bl-032-source-of-truth` |
| DoD | Branch existiert, Design-Doc committed, Triangle-signoff auf Schema |

### AP-a1 — Schema-Erweiterung + Dataclasses

| Punkt | Detail |
|-------|--------|
| Neue Tabelle | `devices (device_id PK, display_name, host, port, type, registered_at)` |
| Neue Tabelle | `profiles (profile_id INTEGER PK, profile_alias UNIQUE, device_id FK, ...)` |
| Schema-Änderung | `runtime_instances.runtime_profile_id (TEXT)` → `runtime_instances.profile_id (INTEGER FK)` |
| Dataclasses | `Device`, `Profile`, `ProfileWithDevice` in `models.py` |
| Store-Methoden | `add_device`, `list_devices`, `add_profile`, `get_profile_by_alias`, `list_profiles`, `update_profile`, `delete_profile` |
| Invarianten | `profile_alias` unique, Format-Validation (Regex aus §2.1a) |
| Bootstrap | `bootstrap.py` erweitern um neue Tabellen |
| Tests | ~30 neue Tests in `tests/test_store.py` |
| DoD | Alle Tests grün, Store-API vollständig für neue Tabellen |

### AP-a2 — Backfill-Migration bestehender Daten

| Punkt | Detail |
|-------|--------|
| Script | `Gepetto/EC/registry/migrate_bl032.py` (einmalige Migration, nicht in Build-Chain) |
| Schritt 1 | Backup der aktuellen `registry.db` als `registry.db.pre-bl032.bak` |
| Schritt 2 | `devices`-Tabelle füllen: `local2` = Spark (aus bestehendem `device="spark"`) |
| Schritt 3 | `profiles`-Tabelle füllen: für jede runtime_instance eine Zeile, profile_alias nach §2.1a Regel |
| Alias-Regel | `<device_id>.<runtime>.<model_alias>` — Quant-Suffix **nur** bei Kollision (vgl. Qwen3-8B NVFP4 + FP8) |
| Schritt 4 | `model_alias`-Ableitung: Whitespace + Quant-Suffix entfernen (`nvidia/Qwen3-32B-NVFP4` → `qwen32b`) |
| Schritt 5 | Execution-Fields aus `execution_profiles.yaml` in `profiles`-Zeilen übernehmen (fc_parser, vllm_flags_json, quirks_json, etc.) |
| Schritt 6 | Governance-Fields aus `worker_governance.yaml` nach `profiles.max_tokens_default`, `profiles.context_allowed_json` |
| Schritt 7 | `runtime_instances.profile_id`-FK setzen, alte Spalte `runtime_profile_id` noch als Bridge behalten (nullable, ab hier nur noch read-only) |
| Kollisions-Handling | Unique-Constraint erzeugt Fehler bei Duplikat → Operator muss Script-Header anpassen (Quant-Suffix setzen) und Migration neu starten |
| Rollback | Backup-Datei wiederherstellbar, Git-Revert auf Schema-Migration |
| DoD | Alle 22 Instances haben gültige `profile_alias`, `worker_governance.yaml` + `execution_profiles.yaml` vollständig aufgelöst, Migration idempotent, Bridge-Regel §2.4 aktiv |

### AP-a3 — MK Clients erweitern

| Punkt | Detail |
|-------|--------|
| Datei | `Gepetto/MK/policies/clients.yaml` |
| Änderung | **KEIN Rename bestehender client_ids.** `spark_llm` bleibt `spark_llm`. |
| Neues Feld | `worker_authorized: true` für `spark_llm` |
| Zukunft | Wenn ProArt-Node dazukommt: separater Client `proart_llm` (oder äquivalent) mit eigenem `worker_authorized` |
| Migration-Logik | M² liest beim Start `spark_llm` aus clients.yaml, prüft `worker_authorized` |
| Nicht hier | Token-Limits, Context-Limits (die sind Technik, bleiben weg) |
| Tests | Governance-Bundle-Tests in `Gepetto/M2/tests/` aktualisieren |
| DoD | clients.yaml validiert, M² liest erfolgreich |

### AP-a4 — Unit-Tests für Schema

| Punkt | Detail |
|-------|--------|
| Umfang | CRUD für Devices + Profiles, Alias-Validation (inkl. 3- und 4-Ebenen-Form), FK-Kaskaden, Invarianten, Unique-Constraint-Violation bei Duplikat |
| Regression | Alle 262 bestehenden Registry-Tests müssen grün bleiben (Bridge-Kompatibilität) |
| DoD | Testlauf: `pytest Gepetto/EC/registry/tests/ -v` → 290+ passed |

---

## 4. Unterphase b — Sync-Mechanismus & Integration

**Ziel:** Shell-Scripts sind Quelle für scraped fields, Sync-Command pflegt die Brücke.

### AP-b1 — Kanonischer Metadaten-Block in Scripts

| Punkt | Detail |
|-------|--------|
| Spec-Dokument | `Workspace/PROFILE_METADATA_SPEC.md` — Format, Feldliste, Regex |
| Format | YAML-in-Kommentar-Block, begrenzt durch `# ┌─ GEPETTO PROFILE METADATA ─` / `# └──` |
| Pflichtfelder | `profile_alias`, `device_id`, `model_alias`, `model_handle`, `runtime`, `container_image`, `port` |
| Optionale Felder | `notes`, `last_updated`, `generated_from_s0` |
| Migration | Alle 16 Profile-Scripts (10 vLLM + 6 TRT) mit Block versehen |
| Beispiel | `Spark/profiles/vllm_qwen32b_start.sh` → Header-Block vor `source ~/.config/gepetto/secrets.env` |
| **MODEL=-Strikt-Regel** | `MODEL=` muss auf eigener Zeile am Zeilenanfang stehen. **Kein** `export MODEL=...`. **Kein** Funktions-Scope. **Kein** mehrzeiliges Expand. Abweichung = Sync-Fail für dieses Script. Spec explizit, Parser validiert |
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
| DoD | Parser robust, alle Testcases grün, Fehlermeldungen sind eindeutig |

### AP-b3 — `admin sync-profiles` Command

| Punkt | Detail |
|-------|--------|
| Erweiterung | `Gepetto/EC/registry/admin.py` — neues Sub-Command `sync-profiles` |
| Flags | `--device <id>`, `--all`, `--dry-run`, `--apply`, `--verify-all` |
| **Quell-Pfad MVP** | **Lokaler Windows-Pfad `D:\Lab\Spark\profiles\`** — Scripts sind via Git-Clone ohnehin lokal verfügbar. Kein SSH-Pull in diesem WP. |
| Pfad-Konfiguration | Pfad pro Device konfigurierbar (für spätere ProArt-Integration: `D:\Lab\ProArt\profiles\`) |
| Dry-Run-Output | Diff pro Profil: was ist neu, was ändert sich, was fehlt |
| Apply-Logic | Nur scraped fields aktualisieren, authored fields unangetastet, Transaktion per Device |
| Konflikt-Handling | Hard-Fail bei Header/Body-Mismatch (pro Profil, nicht global) |
| Verify-All | Liest alle Scripts, vergleicht mit DB, liefert Drift-Report (Read-Only) |
| Tests | ~20 Tests inkl. Integration mit Mock-Scripts |
| DoD | Sync idempotent, dry-run zeigt Diff korrekt, apply aktualisiert nur scraped fields |

### AP-b4 — Admin CLI Update/Delete (war 32a)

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
| Output | Unverändert (Agent-Specs für Spark-Agent) — Dateinamen aus `profile_alias` |
| Backward-Compat | Alte `runtime_profile_id`-basierte Filenames bleiben bis AP-c3 mitgeschrieben (Bridge-Regel §2.4) |
| Tests | `test_spec_generator.py` anpassen |
| DoD | `admin generate-specs` produziert identische YAMLs wie vorher (Content-Diff leer) |

---

## 5. Unterphase c — Consumer-Migration & Cleanup

**Ziel:** Alle Consumer nutzen `profile_alias` statt HF-Handle-Strings. Legacy-Artefakte gelöscht.

### AP-c1 — S5 + M² auf profile_alias ⚠️ **Kritischer AP**

| Punkt | Detail |
|-------|--------|
| M² (`M2/service.py`) | `worker_governance[model_id]` → `profile.worker_capable AND client.worker_authorized` |
| M² Routing-Funktion | `_check_worker_eligibility(profile_alias, client_id)` neu |
| M² Profile-Endpoint | `/api/profiles` liefert jetzt `profile_alias` als Primärkey |
| S5 (`EC/workerbee/`) | `execution_profiles.load_execution_profiles()` ersetzt durch `RegistryStore.get_profile_by_alias()` |
| S5 In-Memory-Cache | S5-Startup lädt alle Profile einmalig in Dict für Performance |
| S5 Preflight (`preflight.py`) | Validiert gegen `profile.context_allowed`, nicht mehr gegen `max_seq_len` |
| Audit-Logger | loggt `profile_alias` statt `model_id` (HF-Handle bleibt als Kontext-Feld) |
| Tests | M²-Tests + S5-Tests aktualisieren, Routing-Regressionen durch alle Pfade |
| Risiko | Bridge-Regel §2.4 aktiv — alte Identifier read-only, neue schreibbar |
| **DoD 1** | **Worker-Pfad funktioniert:** End-to-End-Test — Client `spark_llm` sendet Worker-Request mit neuem `profile_alias`, M² routet zu S5, S5 resolved Profile, Worker führt aus. Green-Path und Deny-Path (worker_authorized=false) beide geprüft. |
| **DoD 2** | **Chat-Pfad funktioniert:** Client sendet Chat-Request, M² routet zu S2, S2 resolved LLM-Endpoint aus runtime_instances, Antwort kommt zurück. Ollama- und Heavy-Profile beide geprüft. |
| **DoD 3** | **Audit-Felder korrekt:** audit_logger-Entries enthalten `profile_alias` + optional `model_handle` als Kontext. Spot-Check von 5 Audit-Zeilen nach Multi-Request-Smoke-Test. |
| DoD Gesamt | 82+55 MK-Tests + 195 S5-Tests grün + alle 3 DoDs oben explizit verifiziert |

### AP-c2 — UI auf profile_alias

| Punkt | Detail |
|-------|--------|
| `services/m2-client.js` | `runModel(modelId)` → `runProfile(profileAlias)`, API-Calls auf neuen Identifier |
| `panels/chat-view.js` | `getWorkerInfo(runtime_profile_id)` → `getWorkerInfo(profile_alias)`, Resolver-Code simplifiziert |
| `panels/chat-view-worker.js` | `result.model_id` → `result.profile_alias` für Chat-Darstellung |
| `panels/runtime-launch-panel.js` | Profile-Dropdown nutzt `profile_alias`, UI-Beschriftung mit `display_name` aus Profile |
| UI-Status-Badges | Runtime-Badges lesen `profile.runtime`, nicht mehr aus Profile-ID-Suffix |
| **Display-Name-Fallback** | Wenn `profile.display_name` leer: generieren aus Alias. Regel: `local2.vllm.qwen32b` → `Qwen32b (vLLM, Local2)`. Bei 4-Ebenen-Alias `local2.vllm.qwen8b.fp8` → `Qwen8b FP8 (vLLM, Local2)`. Client-seitige Utility-Function. |
| Backward-Compat | Kurz-Bridge: UI akzeptiert beide Identifier, zeigt neuen an |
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
| Bridge-Ende | **Nach diesem AP:** alte Identifier nicht mehr lesbar. Bridge-Spalten entfernen, Legacy-Code-Pfade löschen. |
| Tests | 51 Router-Tests grün, Admin-Tests grün |
| DoD | End-to-End Heavy-Profile-Start erfolgreich mit neuem Identifier, alte Identifier nirgends mehr verwendet |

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
    │                │                ├── c3 (Router)  ← parallel zu c1 möglich, beendet Bridge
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
    ├── a0 (Branch, Design)
    ├── a1 (Schema)
    ├── a2 (Backfill)    ← Ab hier Bridge-Regel §2.4 aktiv
    ├── a3 (MK Clients)
    └── a4 (Tests)
```

**Critical Path:** a1 → a2 → b2 → b3 → c1 → c3 → c7.

**Bridge-Fenster:** Nach AP-a2 bis nach AP-c3 grün. Schreibrichtung: nur neue Form. Leserichtung: beide zur Safety.

**Kombinierbar pro Chat:**
- Chat 1: a0 + a1 + a4
- Chat 2: a2 + a3
- Chat 3: b1 (kann lange dauern — 16 Scripts)
- Chat 4: b2 + b3 + b4 + b5
- Chat 5: c1 (der kritische, mit dreifachem DoD)
- Chat 6: c2 + c3 (c3 beendet Bridge-Fenster)
- Chat 7: c4 + c5 + c6 + c7

Insgesamt ~7 Chats, mit gesunder Redundanz gegen Token-Limits.

---

## 7. Risiken & Fallbacks

| # | Risiko | Wahrsch. | Impact | Fallback |
|---|--------|----------|--------|----------|
| 1 | AP-c1 bricht Routing subtil (Heisenbug) | M | Hoch | Dreifacher DoD (Worker/Chat/Audit) erzwingt explizite Prüfung jedes Pfads |
| 2 | Metadata-Block in Scripts wird vom Operator vergessen | M | Mittel | Hard-Fail im Sync, aber Operator kann immer noch Body editieren ohne Sync bis nächste Gelegenheit |
| 3 | FK-Breakage bei Migration (alte runtime_profile_id noch referenziert) | L | Hoch | Bridge-Regel §2.4 — alte Spalten lesbar bis c3, dual-FK für Instances |
| 4 | UI-Migration übersieht JS-Callsite | M | Niedrig | Grep-Sweep in AP-c2, browser-basierter Smoke-Test |
| 5 | Spec-Generator produziert inkompatible YAMLs für Spark-Agent | L | Hoch | AP-b5 mit Content-Diff-Verify, Byte-identische Ausgabe bis Dateinamen-Wechsel in c3 |
| 6 | Test-Baseline bricht irreversibel | L | Hoch | Feature-Branch, PR erst nach 100% grün, keine Merge ohne Signoff |
| 7 | Unique-Constraint-Violation bei Migration (Qwen3-8B NVFP4 + FP8) | H | Niedrig | Erwarteter Fall — Operator setzt Quant-Suffix in Script-Header, Migration neu starten |

---

## 8. Offene Fragen → gelöst in Triangle Round 3

| # | Frage | Entscheidung |
|---|-------|--------------|
| 1 | Alias-Kollisionen | Quant-Suffix als 4. Ebene erlaubt; bei Duplikat durch DB-Unique-Constraint erzwungen. Operator setzt im Script-Header. Regel §2.1a. |
| 2 | Bridge-Period vs. Big-Bang | Bridge-Regel §2.4: alt lesbar bis c3, nicht schreibbar nach a2. Kein Big-Bang, aber klar abgegrenztes Bridge-Fenster. |
| 3 | Sync-Quelle | MVP: lokales `D:\Lab\Spark\profiles\`. SSH-Pull später (eigenes Backlog-Item). |
| 4 | Test-Baseline | 1100+ realistisch, jedes Parser-Edge-Case + CRUD braucht Test. |
| 5 | UI-Display-Name-Fallback | Generiert aus Alias-Formatierung (Regel in AP-c2). |
| 6 | AP-c1 DoD-Schärfe | Dreifach gesplittet: Worker-Pfad, Chat-Pfad, Audit-Felder. |

**Keine offenen Fragen mehr für Triangle.** Dokument ist approval-ready.

---

## 9. Explizit außerhalb des Scope (für Klarheit)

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
- [ ] Bridge-Regel §2.4 eingehalten: nach c3 keine Legacy-Identifier mehr lesbar
- [ ] Test-Baseline: 1100+ passed, 0 failed
- [ ] Fact-Sheets aktuell
- [ ] Triangle-Review signoff auf finale Implementation

---

## 11. Prozess zum Go-Live

1. ✅ Triangle Round 3 signoff eingeholt (ChatGPT PASS mit 4 Härtungen, Gemini PASS ohne Einschränkungen) — Härtungen in v1.1.0 eingearbeitet
2. ✅ Dokument persistiert als `Workspace/WP_BL-032.md`
3. Feature-Branch `feature/bl-032-source-of-truth` öffnen, AP-Chain gemäß §6 starten
4. Pro AP: Code → Tests → Commit (alle mit `--no-verify` per Master.md-Konvention)
5. Nach AP-c7: Merge, Tag `v4.1.1x.0`, Handoff für nächsten Chat

---

## Anhang — Wichtige Code-Referenzen (für Implementierer)

| Konzept | Primär-Datei(en) | LOC-Schätzung |
|---------|------------------|---------------|
| S0 Schema-Änderung | `Gepetto/EC/registry/{bootstrap.py, models.py, store.py, migrate.py}` | ~400 LOC new, ~100 changed |
| Sync-Parser | `Gepetto/EC/registry/sync_parser.py` (neu) | ~150 LOC |
| Admin CLI-Erweiterung | `Gepetto/EC/registry/admin.py` | ~200 LOC added |
| M² Migration | `Gepetto/M2/service.py` | ~50 LOC changed |
| S5 Migration | `Gepetto/EC/workerbee/{http_adapter.py, preflight.py}` | ~30 LOC changed |
| Router Migration | `Gepetto/EC/router/{api/heavy.py, config/*, core/*}` | ~80 LOC changed |
| UI Migration | `Gepetto/EC/ui/js/{services/m2-client.js, panels/*.js}` | ~60 LOC changed |
| Script-Headers | `Spark/profiles/*.sh` × 16 | ~15 LOC pro Script |

**Gesamt:** ~1000 LOC new + ~400 LOC changed. Nicht trivial, aber überschaubar für einen klar geschnittenen Refactor.
