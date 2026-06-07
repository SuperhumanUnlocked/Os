# BL-065 — Ledgers

Operatives Laufprotokoll zu BL-065. Drei Register: Deletion · Canonical Coverage Map · Observation.
Lebensdauer: ephemer — bei BL-Abschluss archivieren oder löschen.

## 1. Deletion Ledger

Pro Drop: Datei · Test · Klasse · Grund · Evidence · Replacement · Layer · Risiko · Operator-OK.

| AP | Datei | Test | Grund | Evidence | Replacement | Layer | Risiko | Operator-OK |
|---|---|---|---|---|---|---|---|---|
| AP-1 | — | — | keine Drops — lebende MCP-Tool-Oberfläche, 0 Dead-Trigger erfüllt | — | — | — | — | — |
| AP-2 | — | — | keine Drops — JIT-freshness-Verdacht gegenstandslos (reload/JIT-Tests bereits in BL-05X entfernt) | `freshness`/`reload` nur im Header, nicht im Body | — | — | — | — |
| AP-3 | — | — | keine Drops — 4 DTO-Contract-Files import-rein; Hygiene: 21 redundante Banner raus, 5 orientierungstragende behalten | — | — | L2 | — | — |

## 2. Canonical Coverage Map

Pro WL-Pfad: „Verhalten X kanonisch in Datei Y / Test Z auf Layer N." (Ernte ab P1, Entscheidung in P2.)

| WL | Verhalten | Kanonisch in | Layer |
|---|---|---|---|
| — | (P1-Ernte / P2-Entscheidung) | — | — |

## 3. Observation Ledger

Befunde außerhalb der laufenden Phase. Notiz, keine Aktion. Aufnahme nur mit Tag + Grund.

| Datei | Test / Ort | Tag | Grund |
|---|---|---|---|
| MCP-Tool-Tests (alle 7) | V1.4-Header `DependsOn` | →BL-05W | `pip:pytest@7.4.3` veraltet; Suite läuft pytest 8.x. Header-Policy, nicht P1. |
| registry/tests/test_cli.py | test_import_missing_source_returns_error | →AP-14 (registry) | ResourceWarning: unclosed sqlite (persistence/runner.py:413) im Baseline-Lauf. |
| test_mcp_governance.py | V1.4-Header Summary (Z. 15) | →BL-05W | Listet „JIT config freshness" + „polling T1-T10" — beides nicht mehr im Body (JIT/reload-Tests in BL-05X entfernt). Header-exempt; Doku-Drift. |
| DTO-Test-Files (4) | V1.4-Header-Titles + behaltene Banner | →BL-05W | Literaler String `\u2014` statt Em-Dash (Header-Tooling-Artefakt) durchgängig. Kosmetisch, nicht P1. |
