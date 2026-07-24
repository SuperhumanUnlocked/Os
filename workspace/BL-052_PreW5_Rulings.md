# BL-052 — Pre-W5 Rulings Ledger (Step 4)

**Status:** INTERIM SSOT for closed pre-W5 rulings. Superseded and archived by the Framework v1.1 consolidation (step-4 exit); until then, this file is the authoritative record of ruling wordings.
**Language note (deliberate exception):** Ruling wordings are recorded VERBATIM in German as decided (operator + Triangle), to prevent dilution. The English rendering happens once, reviewed, at the v1.1 consolidation.
**Process:** Each closed ruling is appended here and committed before the next ruling discussion starts. Amendments to a closed ruling = dated marker, never silent edit.
**Open:** 4b (device hash) · 4c (anchor set). Closed: 4d, 4a.

---

## Ruling 4d — Catalog-before-Execution (CLOSED 2026-07-25; ChatGPT wording + operator amendments)

> Catalog-before-Execution ist für alle Qualification-Runs bindend. Jeder konkrete Qualification-Task und jeder task-spezifische Evaluator benötigt vor Implementierung und Ausführung einen versionierten, nach Nutzung unveränderlichen Katalogeintrag. Autorisierung erfolgt pro Katalogversion: **Triangle-approved (ChatGPT + Gemini) + Operator-Approval**, danach Version + Digest eingefroren. Der Qualification-Run-Spec bindet technisch an Katalog, Task und Evaluator einschließlich Versionen und Digests; fehlende, nicht autorisierte oder abweichende Bindungen werden **vor dem Runtime-Start** verweigert. PRPs sind ausgenommen, dürfen aber niemals als Qualification-Evidence übernommen werden. S2 baut Mechanismus und L0/L1-Einträge, S3 autoriert die L2–L5-Einträge jeweils vor deren Implementierung und Ausführung.

**Amendment (aus 4a §5, 2026-07-25):** Jeder Katalogeintrag verweist auf ein autorisiertes, versioniertes Ergebnis-Schema (inline oder geteilt referenziert): bewertungsrelevante KPIs, Typen, Einheiten, Dimensionen, erlaubte Aggregationen — autorisiert gemäß Ruling 4d. Ein nicht deklarierter Scoring-KPI ist unzulässig; diagnostische Telemetrie läuft über ein separates Harness-Telemetrieschema und ist nicht automatisch bewertungsrelevant.

---

## Ruling 4a — E³ Database (LLMAC): Source of Truth, Record Model, Schema Skeleton, KPIs, Retention, Backup (CLOSED 2026-07-25; v3 nach Triangle-Review, operator: SEALED=B, Ownership=S2)

**Scope:** Gilt für den E³-Bewohner LLMAC; nicht automatisch für künftige E³-Anwendungsfälle. Bewusste TA-Präzisierung: E³ besitzt die semantische Wahrheit („what works"); ihre autoritative Persistenz sind unveränderliche File-Records; die SQLite-DB ist die rekonstruierbare Abfrageprojektion.

**1. Record-Modell (dauerhafte Wahrheit, drei Klassen):**
- **Specification Records:** autorisierte Katalogeinträge + Ergebnis-Schemata, Snapshots, Run-Specs, Campaign-/Suite-Freeze-Records. (Spezifikation = erwartet/geplant.)
- **Observation Records:** terminale Run-Manifeste, kanonische Result Records inkl. Validator-/Judge-Kanonik (Version, Kriterium, Ergebnis, Disagreement/Review-Outcome). (Beobachtung = bestätigt/gemessen; Declared/Expected ≠ Observed bleibt scharf.)
- **Interpretation Records:** Reklassifikationen, Identity-Migrationen, Retention-/Purge-Records, Qualification Summaries.

Diese Record-Schicht wird nie gelöscht und ist die alleinige originäre Wahrheit. **Raw Captures** (Init-/Full-Logs, Device-Captures, Roh-Dialoge) sind unterstützende Herkunftsevidenz, semantisch klassifiziert (nicht nach Dateigröße): temporäre Extraktionsquelle, löschbar per §6.

**2. E³-DB = abgeleitete Projektion:** Vollständig rekonstruierbar über alle drei Record-Klassen; enthält nie originäre Wahrheit; jede Zeile referenziert ihre Quelle über Source Records. Abweichung DB ↔ Records ⇒ Records gewinnen, deterministischer vollständiger Rebuild (Laufzeit ist operative Eigenschaft, kein Vertragsbestandteil). Persistence-Framework `--db e3` mit Standard-Snapshots als Beschleunigung; nach jedem Restore folgt zwingend ein File-Reconciliation-Lauf; keine export-baseline (die Record-Schicht ist die Baseline).

**3. Identität:** Die DB verwendet die bestehenden fachlichen Identitäten und -achsen (`subject_id`, `artifact_identity`, Image-Tag+Digest inkl. TRT-Dual-Identität, `startup_profile_hash`, `run_event_id`, `campaign_id`, `device_id`); sie führt keine neue extern sichtbare Surrogatidentität ein (interne Rowids = Implementierungsdetail, nie extern referenziert). Kanonischer Descriptor-Blob + Schema-Version werden dauerhaft gespeichert, häufig benötigte Felder als indexierte Projektionen — neue Identitätsachsen (z.B. Future `content_digest`) erzwingen keine Tabellenneukonstruktion.

**4. Schema-Gerüst (bindendes Minimum; Detailschema = S2-Konzept):**
- **Subjects** (technische Identität, `subject_id`) getrennt von **SubjectSnapshots** (versionierte/deskriptorgebundene Records; Runs referenzieren den tatsächlich verwendeten Snapshot-Record/Digest, nie nur `subject_id`).
- **Campaigns/Qualifications** (`campaign_id`/`qualification_id`, Katalog-/Suite-Freeze, State, opened/closed, decision_ref).
- **Runs** (`run_event_id`; FKs subject-snapshot + campaign; run_kind, layer, Katalog-Bindung entry@version+Digest per 4d, Basis-Validity/Outcome aus dem unveränderten Manifest, Zeitstempel, assessment_code_version).
- **Run Observations** (Long-Format: run_event_id, metric_schema_id@version, kpi_id, Dimensionen [dimension_key/dimensions_json], value_type, value, unit) — getrennt von **Aggregates** (kampagnen-/run-übergreifend: pass^k, Raten, Wilson-CI; Views oder materialisierte Caches, nie Run-Wahrheit).
- **Overlay Records** (aus Reklassifikationsdateien; können Verdict, Validity, Invalid Reason, Outcome, Failure Class ändern). `effective_*` = abgeleitete View/materialisierter Cache über Basis + gültige Overlay-Reihenfolge, niemals mutierbare Wahrheit.
- **SourceArtifacts** (source path/locator, sha256, Schema/Version, Record-Locator z.B. JSON Pointer, Indexer-Version, indexed_at).
- **Devices** (`device_id`, assessmentrelevante HW-Felder; Umfang + Descriptor-Hash = Ruling 4b; Spalte reserviert).
- Views sind Abfragen über diese Entitäten. Sie ersetzen die **empirischen** Kampagnentabellen; Forschungsanteile der W2-Matrix (Guidance, Konflikte, Hypothesen) sind nicht run-regenerierbar und bleiben Dokumentinhalt.

**5. KPI-Struktur:** siehe Amendment zu Ruling 4d (oben).

**6. Retention (Raw-Löschung) — alle Bedingungen kumulativ:** (1) Run terminal + strukturell valide; (2) Raw + kanonischer Record gehasht; (3) Parser/Extractor + Ergebnis-Schema versioniert; (4) **Extraction-Replay**: erneute Extraktion aus dem Raw erzeugt identische Strukturwerte; (5) keine offene Reklassifikation/Untersuchung/OPERATOR_REVIEW_REQUIRED; (6) Campaign-/Qualification-Retention-State erlaubt Löschung (Kampagnen-Raw nicht vor W10; PRP-Raw: „bis W5 absorbiert + S2 closed" bleibt); (7) Löschrecord atomar geschrieben, Abwesenheit verifiziert; (8) Record-Schicht unabhängig gesichert (§8). **SEALED-Ruling: Variante B** — SEALED schützt ausschließlich die kanonischen Specification-/Observation-/Interpretation-Records; Raw ist ausdrücklich temporäre Extraktionsquelle; Integration Requirements §4 wird bei der v1.1-Konsolidierung entsprechend geändert.

**7. Views statt Handpflege:** Handgepflegte empirische Parallel-Views werden durch generierte Views ersetzt (E³-Persistence-Slice, S2).

**8. Backup-Contract (bindend vor Kampagnenstart):** Die Record-Schicht wird auf ein unabhängiges Ziel gesichert (Hash-Manifest mitgesichert, append-only/versioniert, Restore getestet, Backup-Stand im Evidence Store dokumentiert). Explizit: Verlust der Record-Schicht vernichtet die historische Wahrheit irreversibel — ein neuer Run erzeugt neue Evidence und rekonstruiert die alte nicht (Re-Run = Neumessung; akzeptierte letzte Katastrophenstufe). Damit ist der alte Vor-Kampagne-Punkt „Evidence-Root-Versionierung" geschlossen.

**9. Ownership & Abgrenzung:** E³-Persistence-Slice (DB-Schema, Indexer, Reconciliation, Views) = **BL-052A-S2** (eigener Konzept-/Triangle-Zyklus); W6 bleibt ausschließlich Profile Contract → ausführbare Artefakte. Operator-Entscheidungsdaten (Anchor, Rollen-Approvals per I2) sind keine Mess-Wahrheit dieser DB; Heim = Ruling 4b/4c. Keine Implementierung vor dem S2-Konzept.

---

## Consolidation duties collected for Framework v1.1 (step-4 exit)

- Ruling 4d → new invariant (Catalog-before-Execution) + S2/S3 staging note.
- Ruling 4a → invariant/section amendments per above; **Integration Requirements §4: SEALED = Variante B**.
- W3 provenance reference into the Framework (never into frozen ML v1.1).
- Framework prose naming consolidation GATE → LLMAC (proper noun).
- Pending: 4b, 4c wordings.
