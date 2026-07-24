# BL-052 — Pre-W5 Rulings Ledger (Step 4)

**Status:** INTERIM SSOT for closed pre-W5 rulings. Superseded and archived by the Framework v1.1 consolidation (step-4 exit); until then, this file is the authoritative record of ruling wordings.
**Language note (deliberate exception):** Ruling wordings are recorded VERBATIM in German as decided (operator + Triangle), to prevent dilution. The English rendering happens once, reviewed, at the v1.1 consolidation.
**Process:** Each closed ruling is appended here and committed before the next ruling discussion starts. Amendments to a closed ruling = dated marker, never silent edit.
**Open:** — (alle vier Rulings geschlossen). Closed: 4d, 4a, 4b, 4c. Nächster Schritt: v1.1-Konsolidierung (step-4 exit).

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

## Ruling 4b — Device Identity, Hardware Declaration & Drift Handling (CLOSED 2026-07-25; v2 nach Triangle-Review, alle 6 Änderungen + Minors eingearbeitet)

**Kernprinzip (Triangle):** Physische Geräte-Identität, Hardware-Fähigkeitsprofil, technischer Descriptor und Governance-Autorisierung sind **vier verschiedene Konzepte** und werden nie vermischt.

**1. Vier Konzepte:**
- **`device_id`** = opake, provisionierte Identität der physischen Geräte-*Instanz*. Physischer Tausch erzeugt eine neue `device_id`, auch bei identischem Profil (baugleiches Ersatzgerät); Lineage über `supersedes_device_id`. Bestehende Achsen-Semantik bleibt: `device_id` ist und bleibt die subject_id-Achse.
- **Hardware-Profil** (`hardware_profile_hash`, Fähigkeits-Fingerprint, KEINE Identität): CPU-Modell + Architektur (aarch64/x86_64) · GPU-Modell, Anzahl, Compute Capability, Topologie · Speicher-Pools getrennt (UMA, VRAM, Host-RAM) · relevante Beschleuniger-/Interconnect-Eigenschaften. `device_class` (Spark, Mac Studio, …) = beschreibende Metadaten, keine Hash-Achse.
- **Execution-Platform-Descriptor** (versioniert, `device_descriptor_id@version` + `descriptor_digest`): OS + Kernel · native/WSL2/Virtualisierungs-Modus · GPU-Treiber · Firmware · relevante Container-Runtime · Host-CUDA. Container-CUDA bleibt getrennt — ist bereits Runtime-Image-Identität. Jede Änderung = neue autorisierte Version.
- **Governance-Autorisierung:** MK/governance-Record, der den `descriptor_digest` referenziert. HW-/Plattform-Änderung ist ein governancepflichtiger Prozess (Autorisierungs-Record), aber governance ist NICHT semantischer Owner der technischen Fakten (Coding-Invariants One-Owner; I2-Muster: Technik misst/beschreibt, Governance entscheidet).

**2. Ownership:** Technischer Device-Descriptor → künftige **Device-/EC-Registry** (BL-106). Autorisierung → **MK/governance**. E³-Run-Bindung referenziert beides (Descriptor-Digest + Autorisierungs-Record). BL-106 darf beide Tabellen initial in einer physischen DB implementieren; semantische Ownership bleibt explizit getrennt.

**3. Interim = Cutover, keine Ownership-Migration:** Bis BL-106 landet, lebt der Descriptor als **campaign-lokaler E³ Specification Record** mit `authority=OPERATOR_INTERIM` (kein globales Geräteregister). Nach BL-106 binden NEUE Runs an Registry-Descriptor + Governance-Autorisierung; bestehende E³-Records bleiben unveränderliche historische Records. Keine Rückmigration, kein Rewriting, keine Dual-Write-Phase (AP-13b-Cutover-Muster). BL-106-Entparkung ist NICHT Voraussetzung für die Spark-Kampagne.

**4. Declared vs. Observed (Retention-konsistent mit 4a):**
- **`device-observation.json`**: normalisierter, schema-versionierter, DAUERHAFT erhaltener Observation Record; das Run-Manifest bindet an dessen Digest.
- **Roh-Dumps/Kommando-Outputs**, aus denen er erzeugt wird: Raw-Schicht, purgebar nach 4a §6 (verifizierte Extraktion inkl. Replay).

**5. Durchsetzung (ML v1.1 bleibt eingefroren):** Run-Vorbereitung verweigert bei bekanntem Descriptor-Mismatch bereits VOR dem Runtime-Start; post-launch festgestellter Mismatch ⇒ Run INVALID. Interim-Kodierung ohne ML-Änderung: `run_validity=INVALID`, `invalid_reason=MANIFEST_MISMATCH`, `mismatch_axis=DEVICE_DESCRIPTOR`. Promotion von `DEVICE_MISMATCH` zum First-Class-Reason = **ML-v1.2-Agenda** (gemeinsame Session mit dem Parser-Telemetrie-Ruling).

**6. Drift-Semantik — Gültigkeit ≠ Aktualität:** Historische Runs bleiben gültig für ihren gebundenen Descriptor. Jede Descriptor-Änderung erzeugt eine neue Version; Wirkung auf bestehende Ergebnisse: unbekannter/relevanter Impact ⇒ `STALE`; nachweislich irrelevante Änderung ⇒ `COMPATIBLE` mit autorisiertem Impact-Record; Hardware-Profil-Änderung ⇒ default `STALE`. Status wird aus unveränderlichen **Drift-/Impact-Records** abgeleitet (DB-View), nie als mutierbares Flag. Re-Test-Umfang = Kampagnen-Policy (Richtwert: neuer device_id = volle Neubewertung; Versions-Bump = gezielte L0-Revalidierung + Stichproben) — Detail S2/S3.

**7. Volatiler Zustand (keine Identität, kein Descriptor):** freier Massenspeicher, Auslastung, Prozesse — pro Run/Preflight beobachtet. Freier Speicher für Erstinstallation (Runtime+LLM-Bedarf) = L0-/Installations-Feasibility-Check.

**8. Kardinalität & Subjekte:** Ein Gerät : viele Clients (perspektivisch m:n mit Gültigkeitsintervallen; external_1 + external_2 teilen heute eine Maschine). Keine Re-Migration der 16 Subjekte für die Descriptor-Versions-Bindung; ein künftiger physischer Tausch (neue device_id) erzeugt naturgemäß neue subject_ids — das ist gewollte Semantik, keine Migration.

**9. Umsetzung:** Descriptor-Schema (Feldliste, Kanonisierung, Digest), Observation-Schema, Gate-Prüfung, Drift-/Impact-Records = **S2-Konzept**. Erster Spark-Descriptor: Seed aus vorhandenen Captures NUR wenn schema-konform, sonst frische Capture in S2. ProArt: erster Descriptor bei der I4/WSL2-Verifikation. Devices-Spalte aus 4a §4 = `device_descriptor_id@version` + `descriptor_digest`.

---

## Ruling 4c — GenesisEngine: Bootstrap-Modellset, Auswahl, Ownership, Replacement (CLOSED 2026-07-25; v2 nach Triangle-Review, alle 7 Änderungen + Interim-Cutover-Präzisierung)

**Kernsatz (Triangle):** Die GenesisEngine ist ein **MK-autorisiertes, E³-evidenziertes Set plattformspezifischer, unabhängig qualifizierter Bootstrap-Routen**; Registry und Inventar zeigen Projektionen; Verfügbarkeit, Präsenz und Replacement werden getrennt modelliert.

**1. Begriff & Zweck:** Die GenesisEngine ist das kuratierte, redundante Bootstrap- und Recovery-Set, das darauf ausgelegt ist, **mindestens eine lauffähige Ausführungsroute zu erhalten** („intended to preserve at least one viable execution route“ — bewusst keine Garantie-Formulierung). Die Genesis-Modelle müssen die künftigen Agentenprozesse der Selbstoptimierung (Phase-5-Update-Agent) tragen können. Zwei getrennte Ziele: **Operational Recovery** (mindestens eine bereits präsente Genesis-Route bleibt startfähig) und **Clean Install** (Installer versucht extern beziehbare Genesis-Routen; Resilienz-Ziel, keine Garantie). Phase 1 schafft die Designation, nicht die Clean-Install-Fähigkeit. Default: 3 LLMs pro Runtime pro Plattform als **Planungs-Default, kein Verfügbarkeitsbeweis**. Name ersetzt alle früheren Arbeitstitel („LegacyLLMs“, „Anchor-Set“).

**2. Zulassung & Auswahl — harte Floors, dann Ranking:** Auswahl bei **W10**, evidenzbasiert. Genesis-Zulassung erfordert harte Floors über ALLE Ebenen: **L0** (Load/Start/Ressourcen-Feasibility) · **L1** (Protokoll-, Parser-, Schema-Korrektheit) · **L2** (erforderliche Genesis-Capability-Packs: Dokumentenverständnis/Constraint-Extraktion, Structured Output für Launch-Deskriptoren, Toolcall-Zuverlässigkeit, Instruction Control, vergleichendes Reasoning) · **L3** (wiederholte Full-Chain-Zuverlässigkeit + Recovery). Jede designierte Kombination muss das Genesis-Minimum **eigenständig** erfüllen. Erst nach den Floors: Ranking nach Rollen-Fit, Effizienz, Limits. **W10 bewertet korrelierte Ausfalldomänen** (distinkte Modellfamilien/Artefakte — FP4-Twins zählen als EINE —, distinkte Runtime-Familien/Images, distinkte Bezugsquellen, Lizenz + fortdauernde Beziehbarkeit, Plattform-Kompatibilität). Die Kampagne bleibt plattformoptimiert; das Genesis-Rollenprofil ist Auswahllinse, keine Kampagnen-Umkehr. Rollenprofil = W10-Input; messende Packs = reguläre Katalog-Autorierung per 4d.

**3. Ownership & Autorisierung (TA-konform):** **E³** produziert den evidenzbasierten Auswahlvorschlag → **Triangle-Review** (ChatGPT + Gemini) → **Operator-Approval** → autoritativer Record ist ein **MK-owned Genesis Decision Record** (TA: Entscheidungen gehören ins MK Synthesis Ledger; E³ speichert „what works“). **Interim** bis das MK Synthesis Ledger existiert: file-backed mit `authority=OPERATOR_INTERIM`, semantisch MK-owned; bei Ledger-Landung binden NEUE Entscheidungen dorthin, bestehende Records bleiben unveränderlich — Cutover, keine Rückmigration (4b-§3-Muster). E³-DB und Registry tragen nur **Projektionen mit `decision_ref`**. Nebeneffekt: Die offene Framework-Handoff-Frage „model-role assignment storage target“ ist damit beantwortet (MK Synthesis Ledger, via Interim).

**4. Designation ≠ Präsenz (drei getrennte Wahrheiten):**
1. **Designations-Projektion:** Plattform · qualifizierte `subject_id` · Referenz auf validiertes Profil/Snapshot (Genesis referenziert die VOLLSTÄNDIGE validierte plattformspezifische Subject/Profile-Kombination — „LLM+Runtime“ allein ist zu schwach) · decision_ref@version · Designations-Status + Gültigkeitsintervall.
2. **Beobachtete Artefakt-/Profil-Präsenz:** device_id · Artefakt-/Profil-Digest · Beobachtungszeitpunkt · Beobachtungsquelle.
3. **Abgeleitete Compliance-View:** designated-but-absent · present-but-stale · ready · unavailable. „Muss geladen werden“ ist abgeleiteter Handlungsbedarf, nie gespeicherte Präsenz-Wahrheit. (One-Owner/Cache-Disziplin; Phase 1: Anzeige/manuell.)

**5. Replacement — zwei Pfade:**
- **Upgrade-Replacement:** zeitgleicher Vergleich unter demselben autorisierten Katalog, relevantem Device-Descriptor und äquivalenten Bedingungen; alle Genesis-Floors erhalten; Redundanz-/Ausfalldomänen-Diversität nicht reduziert; Triangle → Operator → neuer MK Decision Record. Katalogwechsel erfordert Bridge-Assessment oder Incumbent-Re-Run („dokumentierte Vergleichbarkeit“ allein genügt nicht).
- **Protective Replacement:** ausgelöst durch Verfügbarkeits-, Kompatibilitäts-, Sicherheits-, Lizenz- oder Reproduzierbarkeits-Ausfall des Incumbents; Nachfolger muss die Genesis-Floors erfüllen, aber den ausgefallenen Incumbent NICHT übertreffen; jedes Downgrade / jede reduzierte Diversität steht explizit im Decision Record. Gleiche Autorisierungskette.
- Taugliche, nicht übertreffende Modelle: reguläre Portfolio-Aufnahme ohne Genesis-Status.

**6. Verfügbarkeitsstrategie (Operator-Ruling):** Keine lokalen Weight-Archive. Verfügbarkeit beruht auf Redundanz + Ausfalldomänen-Diversität (§2) + Präsenz-Sichtbarkeit (§4; Device-zu-Device-Kopie statt Neudownload, solange ein Gepetto-Device die Kombination trägt). **Explizit akzeptiertes Restrisiko:** Clean-Install-Verfügbarkeit ist probabilistisch (externe Beziehbarkeit), nicht absolut.

**7. Phase-5-Zielbild — nur Capability-Anforderungen gebankt (keine Architektur-Vorentscheidung):** Der künftige Update-Agent muss können: Kandidaten entdecken · versionierte Guidance beschaffen und zuordnen · Launch-Hypothesen erzeugen · autorisierte Assessments ausführen · Artefakt-Gleichheit vor Device-zu-Device-Transfer verifizieren (Paket-Manifest + Payload-Digest; ob `content_digest` je subject_id-Achse wird, bleibt separat geparkt) · Genesis-Replacement vorschlagen · menschliche/MK-Autorisierung erhalten. Kadenz, UX-Flow, Transfer-Prozess: NICHT gebunden. Taxonomie-Mapping (bereits deckungsgleich mit der Maschinerie): Source facts = Harvest-Excerpts · Derived constraints = parameter_provenance-Regeln · Launch hypotheses = Snapshots · Validated profiles = W5-Profile. **Bindende Phase-1-Designpflicht daraus (W5/S2): alle Specification-/Observation-Records agent-konsumierbar strukturieren** (maschinenlesbar, quellen- und versionsgebunden). Installer-Download-Automatik bleibt Deferred.

---

## Consolidation duties collected for Framework v1.1 (step-4 exit)

- Ruling 4d → new invariant (Catalog-before-Execution) + S2/S3 staging note.
- Ruling 4a → invariant/section amendments per above; **Integration Requirements §4: SEALED = Variante B**.
- Ruling 4b → device-identity model (four concepts) into the Framework; BL-106 scope note (Devices table + authorization record, semantic owners separate); **ML v1.2 agenda += DEVICE_MISMATCH promotion** (with parser telemetry ruling).
- Ruling 4c → GenesisEngine model into the Framework (W10 selection lens + failure-domain duty, W11 projection/presence split); Framework-Handoff open question „model-role assignment storage target“ → answered (MK Synthesis Ledger via OPERATOR_INTERIM); W5/S2 design duty „agent-consumable records“.
- W3 provenance reference into the Framework (never into frozen ML v1.1).
- Framework prose naming consolidation GATE → LLMAC (proper noun).
- ALLE vier Rulings geschlossen — Konsolidierungs-WO kann geschnitten werden.
