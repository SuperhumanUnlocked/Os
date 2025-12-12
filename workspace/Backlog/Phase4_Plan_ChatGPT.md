---

# 📘 **PHASE 3 — MASTER DESIGN (Draft 0.3, Expanded & Complete)**

**File:** `workspace/Phase3_Master_Design.md`
**Status:** Backlog / Future Work
**Purpose:** Fundament für die „Zwei-Kerne-Intelligenz“ in Gepetto Phase 3

---

# 0. Executive Summary

Phase-3 entwickelt Gepetto von einem „Governance-Gateway“ zu einem **hybriden, autonomen, zweikernigen Intelligenzsystem**, bestehend aus:

* **Lokaler Kern (LCC):**
  Voll-autonomes lokales Reasoning, Code-Verarbeitung, Analyse, Ausführung.

* **Externer Kern (CRC):**
  Strategisches Denken, abstrakte Mustererkennung, Review-Intelligenz.

* **Gateway:**
  Grenzorgan, Übersetzer, Audit-Orchestrator, Sicherheitsventil.

Die zentrale Innovation von Phase-3 ist der **„Cognitive Review Loop“**:
ein kontrollierter Wechsel von lokaler Analyse zu externer Beratung, ohne preiszugeben, was nicht preisgegeben werden darf.

---

# 1. High-Level Vision

Phase-3 führt erstmals:

* autonomes lokales Denken
* abstrahiertes externes Review
* kontrollierte Feedback-Loops
* Wissensintegration über CORDIS v3
* Meta-Sensorik über Epoptis v2

zu einem kohärenten System zusammen.

Das Ziel ist eine semi-autonome „Doppel-Intelligenz“, die gemeinsam Entscheidungen trifft, ohne die Sicherheit, Kontrolle oder Identität von Gepetto zu gefährden.

---

# 2. Rollen & Domänen

## 2.1 Local Cognitive Core (LCC)

### Bestandteile

* Ollama / Qwen / Mistral Modelle
* WorkerBee-Logik (extrahiert und erweitert)
* CORDIS v3 Knowledge Engine
* Epoptis v2 Meta-Sensors
* Local Reasoning Heuristics
* Retry-Tracking (Phase 3)

### Verantwortlichkeiten

* Vollständige Bearbeitung aller Raw-Zonen
* Codeanalyse, Refactoring, Interpretation
* Autonomes Entscheidungstreffen (≥ 0.7 Confidence)
* Cloud Review Trigger bei Unsicherheit
* Feedback-Einbindung
* Selbstkorrektur
* Knowledge Delta Tracking

---

## 2.2 Cloud Reviewer Core (CRC)

### Bestandteile

* ChatGPT
* Claude
* Weitere Reviewer-Modelle (optional)

### Verantwortlichkeiten

* High-level Struktur
* Architektur-Analyse
* Pattern-Erkennung
* Meta-Optimierung
* Richtungsbestimmung in unklaren Problemräumen
* Kein Zugriff auf raw data
* Kein Zugriff auf Code
* Keine ausführenden Operationen

### Sicherheitsgrenzen

CRC darf niemals:

* Code sehen
* Pfade sehen
* Logs sehen
* Configs sehen
* AST sehen
* DB-Daten sehen
* Userdaten sehen

CRC sieht ausschließlich **ReviewCards**.

---

## 2.3 Gateway (Cognitive Orchestrator)

### Funktionen

* Outbound Redaction (irreversibel)
* Inbound Redaction
* Prompt Abstraction
* ReviewCard Engine
* ActionPlan Synthesis
* Budget / Policy Enforcement
* Loop Memory
* Audit unter Nutzung von Epoptis
* Retry-Koordination
* Deadloop Protection

### Sicherheitsverantwortung

Gateway ist:

* Firewall
* Subtext-Konverter
* Fehlerabsorbierer
* Kontext-Filtrierer
* Loop-Regulator

Er bleibt der *einzige* Punkt, der LCC und CRC verbinden darf.

---

# 3. Data Zones (Detailierter)

| Zone                 | Inhalt                                                | Zugriff | Phase     |
| -------------------- | ----------------------------------------------------- | ------- | --------- |
| **Raw Zone**         | Code, Logs, Backtraces, AST Trees, Config, FS         | Nur LCC | Phase 2→3 |
| **Abstraction Zone** | ReviewCards, Pattern-Summaries, anonymisierte Graphen | Gateway | Phase 3   |
| **Cloud Zone**       | Generalisierte Fragen, abstrakte Pläne                | CRC     | Phase 3   |

### Erweiterte Regeln

* Raw Zone darf *niemals geleakt werden*.
* Redaction ist nicht invertierbar.
* Abstraction Zone wird zum „Übersetzungsorgan“.
* Cloud Zone darf nur abstrahiertes Material empfangen.

---

# 4. Cognitive Workflows

## 4.1 Local Execution Loop (Primär)

```
User → Gateway → LCC → Epoptis → (Confidence ≥ 0.7) → User
                        ↓
                 (Confidence < 0.7)
                       |
                       ▼
           Cloud Review Loop (CRC)
```

### Schritte

1. Problem kommt rein
2. Gateway interpretiert Kontext
3. LCC verarbeitet Raw
4. LCC berechnet Confidence
5. Wenn hoch → lokale Lösung
6. Wenn mittel → CRC Review
7. Wenn niedrig → User-Eskalation
8. Epoptis dokumentiert alles
9. CORDIS aktualisiert Knowledge State

---

## 4.2 Cloud Review Loop (Sekundär)

```
LCC → Gateway → CRC → Gateway → LCC → Result
```

### Details

1. LCC generiert Problem-Summary + Flags
2. Gateway erzeugt ReviewCard
3. Redaction → Abstraction
4. CRC gibt abstrakte Antworten
5. Gateway produziert ActionPlan
6. LCC führt aus
7. Epoptis schreibt Loop-Metadaten
8. CORDIS erzeugt knowledge_delta

---

# 5. Abstraction & ReviewCards (Erweitert)

Ein Gateway-Modul erzeugt aus rohesten Informationen:

* AST-Extraktion
* Komplexitätsmetrik
* Pattern-Identifikation
* Anonymisierte Abhängigkeiten
* Semantic Compression (Reduktion auf Kernfragen)

Dann entsteht eine ReviewCard.

Beispiel wurde im Draft 0.2 schon gezeigt.
Jetzt erweitern wir um:

### ReviewCard zusätzliche Felder

```json
{
  "review_id": "uuid",
  "trigger": "low_confidence | epoptis_alert | user_request",
  "context": "...",
  "patterns_detected": [...],
  "complexity_score": 0.0,
  "confidence_before": 0.53,
  "knowledge_conflicts": ["..."],
  "questions": [...],
  "policy_context": {
    "allowed_operations": [...],
    "budget_level": "...",
    "trust": 3
  }
}
```

---

# 6. Loop-Control (Vertieft)

LCC entscheidet durch:

* Confidence model
* Retry-Signale
* Epoptis Alerts
* CORDIS Empfehlungen
* Policy Constraints

### Deadloop Protection

Gateway beendet Loops wenn:

* > 3 CRC Reviews ohne Fortschritt
* Wiederholt widersprüchliche Antworten
* Kostengrenze überschritten
* Timeout > Threshold
* Confidence sinkt statt steigt
* Epoptis markiert „Instability“

---

# 7. Confidence Model (Detailiert)

Wir erweitern Claudes Modell um:

* Retry-Count Penalty
* CORDIS-Knowledge-Divergence Factor
* Epoptis Historical Stability
* Complexity Penalty (aus AST Cyclomatic)
* Policy Weighting (z.B. „critical bug“ → höhere Schwelle)

### Finales Modell

```
confidence =
  0.3 * cordis_match_quality +
  0.2 * generation_certainty +
  0.2 * epoptis_historical_success +
  0.1 * retry_penalty +
  0.1 * complexity_factor +
  0.1 * policy_importance
```

---

# 8. Subsystem Requirements (Detailiert)

## 8.1 Epoptis v2

* Loop-ID Tracking
* Retry Analysis
* Confidence Trajectory
* Stability Heatmaps
* Knowledge-Conflicts Charts
* Reviewer Impact Analysis
* Suggestion Acceptance Rate

---

## 8.2 CORDIS v3

* review_loops Table
* thought_traces Table
* knowledge_deltas Table
* Knowledge Reconciliation Engine
* Pattern Digest
* Cross-Reasoning Integration

---

## 8.3 Gateway v3

* Abstraction Engine
* Redaction v2 (Adaptive)
* Reviewer Profiling
* Loop Memory
* Error Recovery Strategies
* Retry-Tracking im Audit
* Cloud Budget Policies

---

# 9. WorkerBee → LCC Migration Plan (Detailierter)

### Phase 3 Sprints

1. **Extraction**

   * Entscheidunglogik isolieren
   * WorkerBee Reasoning extrahieren
   * Adapter entfernen

2. **Migration**

   * LCC übernimmt tüm Reasoning
   * Policy-Integration
   * Code-Execution-Layer

3. **Integration**

   * CORDIS v3 aktiv
   * Epoptis v2 aktiv
   * Loop-Control integriert

4. **Fusion**

   * WorkerBee außer Betrieb
   * LCC ersetzt alle WorkerBee-Routen

5. **Release**

   * Gateway v3 aktiviert
   * Prüfsummen, Telemetrie, Safety

---

# 10. TS-6: External Retry Tracking (Neu)

Dieser Block kommt jetzt verbindlich rein:

```markdown
### TS-6: External Retry Tracking (Phase 3 Requirement)

Phase 3 erweitert das External LLM Interface um ein vollständiges Retry-Tracking.

#### Ziele:
- Loop-Control verbessern
- Confidence-Modell erweitern
- Wiederholungsinstabilitäten erkennen
- Budget/Billing-Bewertung
- Epoptis v2 Auswertung

#### Änderungen:
1. ExternalLLMResponse erhält
   "retry_count": <int>
2. Gateway Audit übernimmt das Feld
3. Error-Class nutzt retry-sensitive Heuristik
4. LCC Confidence berücksichtigt retry_penalty
```

---

# 11. Deliverables (Erweitert)

* Phase3_Master_Design.md
* ReviewCard Engine Spec
* Abstraction Engine Spec
* Epoptis v2 Spec
* CORDIS v3 Spec
* LCC Confidence Pipeline
* WorkerBee Sunset Plan
* Retry Tracking Spec
* Loop Memory / Deadloop Spec
* Reviewer Profiling
* Gateway v3

---

# 12. Constraints

Phase 3 darf NICHT starten bevor:

* Phase 2 vollständig grün ist
* Gateway stabil
* CORDIS v2 stabil
* Epoptis v1 stabil
* WP-5 vollständig
* Kein Datenleckrisiko besteht

---