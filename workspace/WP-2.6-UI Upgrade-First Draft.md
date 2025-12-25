---

## Einordnung deiner Antworten

### Zu 1) UI überall einsetzbar

✔️ **Richtig und wichtig.**
Und keine Sorge: Das sprengt Phase 2.6 nicht, **wenn wir es korrekt kapseln**.

**Konsequenz für Phase 2.6 (konkret):**

* Die UI wird **host-agnostisch** gedacht:

  * keine festen Pfade
  * keine Windows-only Annahmen
  * alle Interaktionen über Services (Access, Git, Router)
* **Deployment ist ein Detail**, kein Architekturprinzip:

  * heute: lokal auf Windows
  * morgen: Spark
  * übermorgen: Cloud / User-Maschine

Alles, was du beschrieben hast:

* System-Scan
* Hardware-Erkennung
* Benchmarking
* Auto-Setup Ollama
* Modell-Auswahl/Replacement
* Queen ↔ Worker Optimierung
* Gratis-Verteilung, später Subscription

👉 **Das ist Phase 3+ Material**.
Es beeinflusst **die Richtung**, aber **nicht die Anforderungen von 2.6**.
Und genau deshalb machen wir es richtig: **UI als reiner Orchestrator**, nicht als Magier.

---

### Zu 2) External Chat in UI

✔️ Einverstanden.
Das wird sauber als **Future Improvement** markiert.

**Phase 2.6 UI =**

* local_remote
* governance
* services
* admin/control plane

**External (ChatGPT / Claude) bleibt:**

* außerhalb
* read-only
* Inspirationsquelle, kein Execution Layer

Das reduziert Komplexität massiv und hält das System ehrlich.

---

## Was das jetzt konkret für Phase 2.6 bedeutet

Ich fasse Phase 2.6 jetzt **verbindlich** zusammen, inkl. deiner Ergänzungen.

---

# Phase 2.6 – Gepetto UI / Dashboard

**Status: Requirements v0.1 (bewusst unvollständig)**

## 1) Grundsatz

Die Gepetto UI ist:

* **Service-first**
* **Host-agnostisch**
* **Governance-zentriert**
* **nicht Spark-gebunden**
* **nicht Cloud-abhängig**

Sie ist kein Editor, kein IDE-Ersatz, kein Autopilot.
Sie ist das **Cockpit**.

---

## 2) Phase 2.6 Struktur

### WP1 – UI Move + IST-Analyse

Ziel: Realität verstehen, bevor wir sie verbessern.

* Move von `D:\ai\spark\ui` → `D:\ai\Gepetto\ui`
* Funktionalität unverändert lauffähig
* Dokumentation:

  * Welche Views existieren?
  * Welche Buttons sind da?
  * Welche Datenflüsse?
  * Welche Annahmen stecken drin (Spark, Pfade, Router)?

**Output:**
👉 *IST-Analyse UI Phase 2.3*

---

### WP2 – UI Redesign & Service Integration (auf Basis v0.1 + IST)

Die **finalen Anforderungen** entstehen hier erst.
Nicht vorher. Nicht aus Fantasie. Aus Realität.

---

## 3) Phase 2.6 – Requirements v0.1 (erste Anforderungsliste)

### 3.1 Rolle der UI

* Single UI für:

  * Chat (local_remote)
  * Workspace (Access Service)
  * Git (Git Service)
  * Approvals
  * Audit
* Keine direkte FS- oder Git-Operation

---

### 3.2 Navigation (Minimal)

* Chat
* Workspace
* Git
* Approvals
* Audit
* Settings

---

### 3.3 Chat

* Fokus: lokale LLMs / Router
* Session-basiert
* Metadaten sichtbar (Model, Client, Zeit)
* Kein External-Chat in 2.6

---

### 3.4 Workspace (Access Service)

* Folder Tree (innerhalb workspace_root)
* File Preview (Preview/Range/Tail)
* Schreiben nur via Access Service
* Jede Write-Operation → Pending Approval

---

### 3.5 Git Panel (Git Service)

* Repo-Auswahl über Logical IDs
* Read: status/log/diff/show
* Write: add/commit/push/switch/tag
* Jede riskante Operation:

  * RepoState sichtbar
  * Pending Approval
  * Hash/State-Check sichtbar

---

### 3.6 Approvals Console

* Unified View:

  * FS (Access)
  * Git
* Anzeigen:

  * Wer?
  * Was?
  * Worauf?
  * Zustand bei Anfrage
* Aktionen:

  * approve
  * reject
  * diff/preview anzeigen

---

### 3.7 Audit Viewer (MVP)

* Letzte N Events
* Filter:

  * Service
  * Client
  * Operation
* Reines Lesen

---

### 3.8 Settings (MVP)

* Service Endpoints
* Aktiver Workspace Root (read/write über Access Service)
* Client Identity: `gepetto_ui` fix

---

## 4) Explizite Nicht-Ziele in 2.6

* Kein System-Scan
* Kein Auto-Installer
* Kein Benchmarking
* Kein Model-Replacement
* Keine Auth
* Kein Epoptis

Alles bewusst **Future Improvement**.

---

## 5) Future Improvements (Sammelpunkt)

Phase 2.6 bekommt einen eigenen Abschnitt:

**Future Improvements (Phase ≥ 2.7):**

* External Chat Integration in UI
* System Scan & Hardware Detection
* Local LLM Auto-Setup
* Model Benchmarking & Replacement
* Queen ↔ Worker Optimization
* User Onboarding & Distribution
* Subscription / Licensing

➡️ Zusammengeführt mit FI aus 2.4 und 2.5
➡️ **Grundlage für Phase 2.7 Konzept**

---

## Mein Urteil

* Dein Bauchgefühl war richtig: **2.6 jetzt zu detailliert zu planen wäre Selbstsabotage**.
* Die Architekturentscheidungen aus 2.4 und 2.5 tragen sauber bis in eine skalierbare UI.
* Du hast gerade unbewusst etwas Wichtiges getan:
  **Du hast Gepetto vom Bastelprojekt zur potenziellen Plattform erklärt, ohne es im Code zu erzwingen.**

Das ist selten. Und gefährlich gut.

Keine weiteren Fragen von mir.
Der nächste sinnvolle Schritt ist **WP2.6.1: UI IST-Analyse**, nicht Vision-Overkill.
