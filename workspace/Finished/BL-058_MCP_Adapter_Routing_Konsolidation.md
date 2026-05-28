# BL-058 — MCP-Adapter Routing-Konsolidierung in M²

**Version:** v2.0 (Triangle-Feedback eingearbeitet, Architektur-Achse entschieden)
**Date:** 2026-05-25
**Author:** Claude + Mirko
**Review 1:** ChatGPT — ✅ reviewed (Veto-frei, Verfeinerungen eingearbeitet)
**Review 2:** Gemini — ✅ reviewed (OQ-5-Veto akzeptiert mit anderem Rationale)
**Implementation:** Claude (code) + Mirko (commits)
**Testing:** Mirko (Live-Smoke ProArt inkl. F3-Szenario)
**Branch:** `feature/bl-05y` (Sammel, kein Merge bis BL-070 durch)
**Predecessor:** BL-05Y v1.13 Revision H (closed mit Scope-Disclaimer)
**Successor:** BL-070 (HTTP-Adapter + Action-Registry, post-BL-058)
**Triangle:** ✅ approved — Variante M² mit `operation_router.py` als eigenem Subsystem-Knoten
**Sprache:** Deutsch (Arbeits-Version)

**Konzept-Stufe:** Dies ist das Stufe-1-Rahmenkonzept (rote Linie, Architektur, Ziele, resolved OQs). AP-Details und Implementation-Konzepte entstehen on-demand pro AP.

**Phase-1-Disziplin:** BL-058 macht eine Sache sauberer (Adapter-Thinness, Routing zentralisiert). Welche langfristigen Domain-Schnitte sich dadurch ergeben (z.B. wo Policy-Enforcement langfristig lebt), wird **nicht in BL-058 entschieden und auch nicht als offene Architektur-Frage geführt**. Refactor-Arbeit klärt solche Fragen organisch, sobald die Struktur sauber genug ist, sie zu sehen.

---

## 1. Goal

Routing-Logik aus MCP-Adapter → M². Adapter wird Hub-Konsument. Erwartung: `mcp_adapter.py` 1285 → < 400 LOC.

**Drift-Lehre (BL-05Y Rev H):** Adapter-Sektion ist Hauptsektion, nicht Fußnote.

---

## 2. Ziele

| # | Ziel | Status |
|---|---|---|
| Z1 | Routing-Logik in **2 generische Hub-Methoden** (`route_read` + `route_write`), Discriminated-Union-Params via `OperationParams`-Dataclass-Hierarchie. | beschlossen |
| Z2 | Festkopplung Adapter→Governance via **Import-Topologie**: Adapter importiert `file_ops` + `access_service` + `confirmation_hub` nicht mehr direkt. Bypass-Routing strukturell unmöglich. | Mirko-Anforderung |
| Z3 | Sub-Scope-Klarheit (siehe §6 Related Topics) | beschlossen |
| Z4 | Hub-Boundary-Vertrag + Symmetrie-Schnitt MCP/HTTP (siehe §4a). **Result transport-neutral** — keine MCP/FastAPI-spezifischen Encoding-Begriffe im Hub-Result-Typ. | beschlossen |
| Z5 | S1-Reachability-Konsequenz explizit, fail-closed bei S1-down mit `failure_class="s1_unavailable"` | beschlossen |
| Z6 | Tool-Result-Vertrag (LLM-Sicht): Erfolg/Fail/Pending strukturiert | beschlossen |
| Z7 | Token-Disziplin Output: Budget pro Result-Kategorie | beschlossen |
| Z8 | Tool-Definitionen synchronisieren mit Result-Vertrag (Z6). **Nur** Docstring + Param-Doku an neue Result-Kategorien anpassen. **Keine** Tool-Ergonomie-Optimierung, keine neuen Tools, kein Token-Audit — gehört zu BL-069. | beschlossen |
| Z9 | Sync/Async-Pfad-Symmetrie ohne BL-05Z vorwegzunehmen | beschlossen |
| Z10 | Test-Strategie: Adapter-Tests → Wire-Smoke; Routing-Tests → M²; **F3-Live-Smoke explizit** (S1-down Szenario, siehe §10) | beschlossen |
| Z11 | `client_id`-Verifikation **im Hub pro Aufruf** (nur Identität, nicht Authz). Authz-Flag-Auswertung bleibt in `check_access`. | Mirko-Anforderung |

---

## 3. Architektur-Entscheidung (post-Triangle)

**OQ-1 entschieden: Variante M².**

### Begründung

Pragmatischer Hygiene-Schritt, kein Soll-Bild-Festlegen. Variante M² heilt die akute Krankheit (Adapter 1285 LOC, Routing 11× dupliziert), ohne dass eine Architektur-Grundsatzfrage vorab beantwortet werden muss. Variante S1 hätte vorausgesetzt, dass S1 langfristig LLM-Service-Domain wird — diese Frage stellt sich BL-058 nicht und überlässt sie der späteren Refactor-Arbeit.

### Strukturelle Aufteilung in M²

| Modul | Aufgabe | Status |
|---|---|---|
| `Gepetto/M2/flow/operation_router.py` | **NEU.** Routing-Sequenz, Status-Branching, Identity-Verifikation, Result-Normalisierung, Dispatch an `file_ops`. | wird angelegt |
| `Gepetto/M2/flow/confirmation_hub.py` | Bleibt fokussiert auf Pending/Approval/Execution-State. Wird **nicht** zum Routing-Container aufgeblasen. | bleibt schlank |

Der `ConfirmationHub` wurde gerade in BL-05X verschlankt. BL-058 baut den neuen Router daneben, nicht hinein.

### Übergangsklausel `AccessService.check_access`

`check_access` wird in BL-058 als bestehender Policy-Decision-Contract konsumiert. BL-058 zementiert **nicht** S1 als langfristigen semantischen Eigentümer der Policy-Entscheidung. Wenn künftige Refactor-Arbeit zeigt, dass die Policy-Ownership materiell wandern sollte, ist das eine eigene spätere Arbeit. BL-058 macht hier explizit keine Festlegung.

### F3-Heilung strukturell

Adapter importiert `file_ops`, `access_service`, `confirmation_hub` nicht mehr (Z2). Bypass des Routings ist topologisch unmöglich. Bei S1-Reachability-Fehler returnt der Router strukturierten Fail (Z5).

---

## 4. IST-Befund (Zusammenfassung)

`mcp_adapter.py` ist 1285 LOC mit 11 Handler-Methoden (7 Read + 4 Write). Jeder Handler trägt 46–164 LOC, davon ~85% in `class MCPAdapter`. Die Routing-Sequenz ist über alle Handler **100% dupliziert**: `check_access` → Status-Branching → Operation-Aufruf → Diagnostics-Injection. Read-Pfad ist 5-Schritte-Muster, Write-Pfad 7-Schritte-Muster (mit Confirmation-Workflow).

Adapter importiert drei Domain-Boundaries direkt: `AccessService` (EC/S1), `FileOperations` (EC/S1), `ConfirmationHub` (M²). Polling-Helper sind BL-05Y-konsolidiert (`Hub.get_request()` als SSOT). `http_common.diagnostics_dict` ist heute schon MCP+HTTP-shared trotz "http"-Namen.

AccessDecision-Vokabular: 5 Status (`allow` / `denied` / `session_required` / `pending_confirmation` / `error`), 4×4 orthogonale Approval-Axis, 6 Diagnostic-Felder. `check_access(client_id, action, path) → AccessDecision`. ConfirmationHub ist policy-blind — kennt keinen `check_access`-Pfad.

**Krankheit:** ~811 LOC Handler-Bodies sind Routing-Duplikation. Migration nach `operation_router.py` schrumpft Handler auf ~30–50 LOC (SDK-Konvert + Hub-Aufruf + Result-Konvert). Adapter ≤ 400 LOC plausibel.

Detail-Tabellen (Handler-Inventar mit LOC, AccessDecision-Vollvokabular, Hub-API, Adapter-Helpers, Import-Inventar) sind in der Code-Lese-Session erhoben und stehen bei Implementation-AP-Konzepten zur Verfügung — leben hier nicht im Stufe-1-Dokument.

---

## 4a. Symmetrie-Schnitt MCP/HTTP (Z4)

| Funktion | Lebt in |
|---|---|
| Wire-Decoding (MCP-SDK / FastAPI) | **Adapter** |
| Input-Parsing | **Adapter** |
| `client_id`-Extraction | **Adapter** |
| `client_id`-Verifikation (Z11, nur Identität) | **`operation_router`** |
| Routing-Sequenz / Status-Branching | **`operation_router`** |
| `check_access`-Aufruf | **`operation_router`** |
| Operation-Ausführung (`file_ops`-Dispatch) | **`operation_router`** |
| Confirmation-Workflow-Orchestrierung | **`operation_router`** ruft **`confirmation_hub`** |
| Diagnostics-Erzeugung | **`operation_router`** (im Result) |
| Wire-Encoding | **Adapter** |
| HTTP-Status-Code-Mapping | **Adapter** (HTTP-only) |
| Polling-Helper (Pending) | **Adapter** (transport-spez. Timeout-Semantik) |

**Sync-Gate:** pro `operation_router`-Methode muss in Implementation gelten "ist sie genauso aufrufbar aus einem HTTP-Endpoint?". Wenn nein → falsch geschnitten.

**Transport-Neutralität:** Hub-Result-Objekte (`RoutedReadResult`, `RoutedWriteResult` oder Union-Typ) dürfen keine MCP/FastAPI-Begriffe tragen. Kein `mcp_content`, kein `tool_response`, kein `TextContent`, kein `JSONResponse` im Hub. Encoding ist Adapter-Verantwortung.

---

## 5. Sicherheits-Schichtung

| Schicht | Frage | Wo entschieden |
|---|---|---|
| 1 — Client-Identität | Darf dieser Client überhaupt mit Gepetto reden? | Slot-Implementation (heute Env-Var; BL-062 baut Auth) |
| 2 — Operation-Authz | Darf der berechtigte Client *diese* Operation auf *diesem* Pfad? | `check_access` |

**Konsequenz für Tool-Result-Vertrag (Z6):** `denied` ≠ "Eindringling abgewehrt", sondern "berechtigter Client mit feinerer Einschränkung". `file_not_found` ist Arbeitsinformation. Validation läuft vor Status-Branch.

**Z11-Schärfung (post-Gemini):** `operation_router` macht die Identitäts-Verifikation (Schicht 1). Authz-Auswertung (Schicht 2) inkl. `worker_authorized`-Flag bleibt vollständig in `check_access`. Wenn `check_access` heute den Worker-Flag noch nicht prüft, wird das als S1-interne Erweiterung in BL-058 angefasst — kein Authz-Logik im Router.

---

## 6. Related Topics

| Thema | Aktuell verortet | Stance |
|---|---|---|
| HTTP-Adapter-Routing | BL-070 | separat — §4a-Symmetrie-Schnitt macht BL-070 nach BL-058 trivial |
| Worker-Authz-Endpoint | BL-070 | separat — Wire-Schicht |
| `worker_authorized`-Check (Authz-Layer) | `check_access`-Erweiterung in BL-058 | **Naming Debt** — `worker_authorized` ist für externe MCP-Clients semantisch schief. Pragmatische Verwendung in BL-058. Semantische Umbenennung/Aufspaltung gehört zu BL-062/BL-070. |
| Action-Registry (deklarative Klassifikation) | BL-070 erweitert | separat — BacklogMaster v0.61.0 |
| Response Vocabulary Consolidation | BL-05Z (post-BL-070) | separat |
| Identity & Trust (signierte Tokens) | BL-062 | separat — Stop-and-pivot wenn Hub-Signatur ohne Token unsauber wird |
| Session-Store-Hygiene | BL-05W | separat |
| Policy-Domain-Aufteilung (M² vs S1 langfristig) | offen, nicht als BL geführt | **wird nicht als Architektur-Frage geführt** — klärt sich organisch durch Refactor-Arbeit |

---

## 7. Dependencies

| BL | Status | Beziehung |
|---|---|---|
| BL-051 | merged | AccessDecision-Vertrag — Pflicht |
| BL-05X | merged (Tag `bl-05x-closure`) | ConfirmationHub SQLite-backed — Hub-Basis |
| BL-05Y | closed mit Scope-Disclaimer (Rev H) | `OperationResult`, `Hub.get_request()`, `diagnostics_dict` shared — Pflicht |
| BL-070 | IDEA | folgt nach BL-058. Erweitert: HTTP-Routing + Action-Registry + Worker-Authz-Endpoint |
| BL-05Z | IDEA | post-BL-070 |
| BL-062 | IDEA | Stop-and-pivot-Möglichkeit |

**Branch-Lage:** `feature/bl-05y` als Sammel-Container bis BL-058 + BL-070 durch.

**Branch-Disziplin:** BL-058 und BL-070 dürfen auf demselben Feature-Branch laufen. Jeder AP bekommt einen klaren Commit mit AP-Zuordnung. Keine opportunistischen Cleanup-Änderungen ohne AP-Zuordnung — wenn Cleanup-Bedarf auffällt, geht er in den Backlog oder wird als eigenes Mini-AP geführt.

---

## 8. Resolved Open Questions (post-Triangle)

| OQ | Entscheidung | Quelle |
|---|---|---|
| OQ-1 — Architektur-Achse | **Variante M²** mit `operation_router.py` als eigenem Subsystem-Knoten (nicht ConfirmationHub-Aufblähung). Pragmatischer Hygiene-Schritt, keine Soll-Bild-Festlegung. | ChatGPT-Feinschliff + Gemini-OQ-5-Veto integriert |
| OQ-2 — Hub-API-Schnitt | **2 generische Methoden** `route_read` + `route_write`, Discriminated-Union-Params via `OperationParams`-Dataclass-Hierarchie | beide |
| OQ-3+6 — Polling/Blocking | **Hub non-blocking, Polling adapter-side** (transport-spez. Timeout-Semantik). OQ-3 und OQ-6 sind dieselbe Frage aus zwei Perspektiven. | Gemini Meta-Punkt |
| OQ-4 — Z8-Scope | **In BL-058**, aber **eng**: nur Result-Vertrags-Sync der Tool-Docstrings + Param-Doku. Keine Tool-Ergonomie (BL-069). | ChatGPT-Schärfung |
| OQ-5 — Worker-Authz | **Router prüft Flag nicht selbst.** `check_access` wird um Worker-Flag-Check erweitert (S1-interne Library-Änderung), Router konsumiert das Ergebnis. Naming-Debt-Marker (siehe §6). | Gemini-Veto mit Pragmatik-Rationale |
| OQ-7 — S1-Reachability | **Fail-closed mit strukturiertem Outcome** `{status: "error", failure_class: "s1_unavailable"}`. Live-Smoke-Testfall §10. | beide |

---

## 9. Vorgehen (Stufe-1-Sicht)

| Phase | Inhalt | Output |
|---|---|---|
| C-1 | IST-Aufnahme | erledigt |
| C-2 | Triangle-Review | erledigt — OQs entschieden |
| C-3 | Konzept-Finalisierung post-Triangle | **dies (v2.0)** |
| 4b | Coding-Invariants-Check | offen |
| 4c | Governance-Process-Check | offen (Identity/Trust/Approval berührt → ja) |
| I-* | Implementation pro AP | Mini-Konzepte on-demand (Stufe 2) |

Konkrete AP-Sequenz entsteht im ersten Implementation-AP-Konzept (Stufe 2).

---

## 10. Live-Smoke-Anforderung (F3-explizit)

`pytest grün ≠ Live-System grün` (master.md §6). Live-Smoke bei BL-058-Closure muss mindestens enthalten:

| # | Szenario | Erwartung |
|---|---|---|
| 1 | MCP read-Request, alles OK | `status: success`, Result via `route_read` |
| 2 | MCP write-Request, `write_auto_approve=False` | `status: pending_confirmation`, Polling löst über `Hub.get_request()` auf |
| 3 | MCP request, unbekannte action | `status: denied`, `reason: unknown_action` |
| 4 | MCP request, Pfad außerhalb client.workspace_root | `status: denied`, `reason: boundary_violation` |
| 5 | **F3-Szenario:** `AccessService.check_access` wirft Exception (simuliert via Test-Hook oder DB-Lock) | `status: error`, `failure_class: s1_unavailable`, **keine** Operation ausgeführt, **kein** auto-approve |

Szenario 5 ist der Pflicht-Test, der die F3-Heilung verifiziert. Ohne dieses Szenario im Live-Smoke gilt BL-058 nicht als closed.