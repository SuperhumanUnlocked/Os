# BL-065 — Ledgers

Operatives Laufprotokoll zu BL-065. Drei Register: Deletion · Canonical Coverage Map · Observation.
Lebensdauer: ephemer — bei BL-Abschluss archivieren oder löschen.

## 1. Deletion Ledger

Pro Drop: Datei · Test · Klasse · Grund · Evidence · Replacement · Layer · Risiko · Operator-OK.

| AP | Datei | Test | Grund | Evidence | Replacement | Layer | Risiko | Operator-OK |
|---|---|---|---|---|---|---|---|---|
| AP-1 | — | — | keine Drops — lebende MCP-Tool-Oberfläche, 0 Dead-Trigger erfüllt | — | — | — | — | — |

## 2. Canonical Coverage Map

Pro WL-Pfad: „Verhalten X kanonisch in Datei Y / Test Z auf Layer N." (Füllung ab P2.)

| WL | Verhalten | Kanonisch in | Layer |
|---|---|---|---|
| — | (P2-Eingang) | — | — |

## 3. Observation Ledger

Befunde außerhalb der laufenden Phase. Notiz, keine Aktion. Aufnahme nur mit Tag + Grund.

| Datei | Test / Ort | Tag | Grund |
|---|---|---|---|
| MCP-Tool-Tests (alle 7) | V1.4-Header `DependsOn` | →BL-05W | `pip:pytest@7.4.3` veraltet; Suite läuft pytest 8.x. Header-Policy, nicht P1. |
| registry/tests/test_cli.py | test_import_missing_source_returns_error | →AP-14 (registry) | ResourceWarning: unclosed sqlite (persistence/runner.py:413) im Baseline-Lauf. |
