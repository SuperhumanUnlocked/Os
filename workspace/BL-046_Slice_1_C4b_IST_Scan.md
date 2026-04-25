# C-4b IST-Scan Memo

**Stand:** 2026-04-24, post-C-4c (HEAD `d74d3fb`, 1438/71/16, 87 Failures C-4a/b/d)
**Zweck:** Pattern-Memo für die Umsetzung von C-4b (abgeschaffte AccessService-APIs in Tests umschreiben). Dieses Memo kann ein neuer Chat als IST-Scan-Eingabe nutzen — der Scan ist hier bereits gemacht.

---

## Grep-Audit Ergebnisse

| Methode | Aufrufe gesamt | In Tests | Im Code | Verbleibendes Vorkommen im AccessService |
|---|---|---|---|---|
| `update_client_settings` | 29 | 22 | 7* | nur Comment-Block (Z.554) + S1 HTTP-Endpoint-Funktionsname (Z.175 — kein API-Aufruf) |
| `_get_write_auto_approve` | 7 | 6 | 1 | nur Comment-Block (Z.553) |
| `_get_read_auto_approve` | 6 | 5 | 1 | nur Comment-Block (Z.552) |
| `get_all_client_settings` | 5 | 4 | 1 | nur Comment-Block (Z.553) + Test-Header-String (kein Aufruf) |
| `_init_client_settings` | 1 | 0 | 1 | nur Comment-Block (Z.552) — **vollständig tot** |

(*) Die 7 Code-Vorkommen von `update_client_settings` in `http_endpoints_ops_clients.py` sind die HTTP-Handler-Funktion selbst (`async def update_client_settings`) und ihre `audit_log`-Action-Strings — keine Python-Aufrufe der entfernten AccessService-Methode.

**Befund:** Die abgeschafften Methoden werden ausschließlich in Tests aufgerufen. Im Produktions-Code gibt es null Aufrufe — die Refactor-Arbeit ist test-only.

---

## Test-Cluster (alphabetisch sortiert nach Datei)

### Datei 1: `Gepetto/EC/file_service/tests/test_client_settings.py`

| Klasse | Zeile | Methoden-Aufrufe | C-4-Sub-Scope-Klassifikation | Empfehlung |
|---|---|---|---|---|
| `TestSeedOnce` | 189 | 1× `update_client_settings`, 1× `_get_write_auto_approve` | **C-4b + C-4d** (Fixture-Legacy-IDs `confirm_client`) | **Streichen.** Test verifiziert "DB-wins on reinit" — diese Semantik existiert in MK/governance nicht mehr (kein `re-init`-Pfad, der seedet). Äquivalent in `MK/governance/tests/test_persistence_integration.py::test_seed_refuses_rerun_on_non_empty` (Z.387). |
| `TestApprovalGetters` | 210 | 4× `_get_write_auto_approve`, 2× `_get_read_auto_approve` | **C-4b + C-4d** (Fixture-Legacy-IDs) | **Streichen.** Coverage in `MK/governance/tests/test_store.py::test_returns_client_for_valid_slot` + `test_internal_2_is_worker_slot` etc. (Read/write_auto_approve werden dort als Client-Felder geprüft). |
| `TestCheckAccessStep4` | 232 | 1× `update_client_settings` (im Runtime-Toggle-Test) | **C-4d primär**, C-4b inzidentiell | Umbau auf `SlotActivation` — siehe C-4d. C-4b-Aufruf wird in dem einen Test mit umgeschrieben. |
| `TestZoneDenyOverridesAuto` | 286 | keine | C-4d (nur Fixture-IDs) | Reines C-4d. |
| `TestClientSettingsCRUD` | 313 | 4× `update_client_settings`, 2× `get_all_client_settings`, 2× `_get_*_auto_approve` | **C-4b + C-4c-Echo** (sql query auf entfernte `client_settings`-Tabelle in `test_update_records_updated_by`) | **Streichen.** Direkt-Coverage des dataclass-Modells in `MK/governance/tests/test_store.py` + `test_tooling.py`. |
| `TestOpsClientsAPI` | 354 | 4× HTTP-PUT `/ops/clients` | **C-4d** (Fixture-IDs `gepetto_ui`/`spark_llm`) — kein direkter C-4b-Aufruf, aber die Endpoint-Logik ruft die abgeschafften Methoden indirekt | **Streichen.** Vollständig redundant mit C-3-Tests (`test_ops_authz.py` hat 11 Tests gegen `/ops/clients`). |
| `TestDualPathWriteEndpoints` | 488 | keine | C-4d (nur Fixture-IDs) | Reines C-4d. |
| `TestReadAutoApproveBypass` | 755 | 9× `update_client_settings` (Toggle-Setups) | **C-4b + C-4d** | Tests sind valides Verhaltens-Coverage (read_auto_approve-Toggle). **Umbauen, nicht streichen** — siehe Pattern unten. |

### Datei 2: `Gepetto/EC/file_service/tests/test_mcp_governance.py`

| Klasse | Zeile | Methoden-Aufrufe | Sub-Scope | Empfehlung |
|---|---|---|---|---|
| `TestMCPWriteAutoApprove` | ~257 | 5× `update_client_settings("claude_desktop", ...)` | **C-4b + C-4a** (Legacy-ID `claude_desktop` in Body) | **Umbauen** auf `GovernanceTooling.set_approval(slot, write=True, actor="test")` mit Slot-ID. Tests sind valides MCP-Verhalten-Coverage. |

---

## Streichen vs. Umbauen — Empfehlung

| Kategorie | Klassen | Begründung |
|---|---|---|
| **Streichen** (4 Klassen, ~17 Tests) | `TestSeedOnce`, `TestApprovalGetters`, `TestClientSettingsCRUD`, `TestOpsClientsAPI` | Diese testen Implementierungs-Details der `client_settings`-Tabelle (DB-Schema, CRUD-API, Seed-Mechanik). Das Schema existiert nicht mehr; die Verhaltens-Coverage (auto-approve wirkt, set_approval persistiert, list zeigt 7 Slots) lebt vollständig in `Gepetto/MK/governance/tests/`. Streichen ist ersatzlos im selben Sinn wie C-4c. |
| **Umbauen** (2 Klassen, ~14 Tests) | `TestReadAutoApproveBypass`, `TestMCPWriteAutoApprove` | Diese testen orthogonales Verhalten: dass `check_access` und `handle_*` die Approval-Flags korrekt konsumieren. Das ist nicht in MK/governance abgedeckt — das ist S1/MCP-Integrations-Verhalten. Tests müssen erhalten bleiben, aber auf neue API umgeschrieben werden. |

**Folge:** C-4b-Scope ist kleiner als gedacht. Statt 24 Failures × Umbau-Pattern → 4 Klassen streichen + 2 Klassen umbauen.

---

## Umbau-Pattern (für die zwei Klassen, die bleiben)

### Vorher → Nachher (canonical)

| Vorher | Nachher |
|---|---|
| `svc.update_client_settings(cid, write_auto_approve=True)` | `GovernanceTooling(svc.mk_db_path).set_approval(slot, write=True, actor="test")` |
| `svc.update_client_settings(cid, read_auto_approve=False)` | `GovernanceTooling(svc.mk_db_path).set_approval(slot, read=False, actor="test")` |
| `svc._get_write_auto_approve(cid)` | `svc.mk_store.get_client(slot).write_auto_approve` |
| `svc._get_read_auto_approve(cid)` | `svc.mk_store.get_client(slot).read_auto_approve` |
| `svc.get_all_client_settings()` | `svc.mk_store.list_clients()` (returns `list[Client]` statt `list[dict]`) |

### Wichtige Änderungen pro Pattern

1. **Slot-ID statt Legacy-ID**: `cid` wie `claude_desktop`, `auto_client` muss durch eine Slot-ID ersetzt werden. Mapping siehe Tracker §"Canonical Legacy-ID → Slot-Mapping". Beispiel `claude_desktop` → `external_1` (oder `internal_2` je nach Test-Kontext).

2. **GovernanceTooling-Instanziierung**: Pro Aufruf neu instanziieren (`GovernanceTooling(svc.mk_db_path)`). Alternativ einmal pro Test als Setup-Variable.

3. **`actor`-Parameter**: Erforderlich (Tooling validiert `actor.strip()`). In Tests typisch `actor="test"` oder `actor="test_user"`.

4. **`update_nonexistent_returns_false`-Pattern entfällt**: `set_approval` wirft `ValueError("unknown slot")` für unbekannte Slot-IDs, gibt nichts zurück. Tests, die auf `False` prüfen, müssen auf `pytest.raises(ValueError)` umgestellt werden.

5. **`get_all_client_settings()` Return-Format**: list von dicts → list von `Client`-Dataclass. Felder zugreifen via `.write_auto_approve` statt `["write_auto_approve"]`.

---

## Konkrete Umbau-Pläne

### `TestReadAutoApproveBypass` (test_client_settings.py Z.755)

Tests sind 6 Stück, alle lesen ein File und prüfen, dass `read_auto_approve=False` Reads korrekt blockiert. Aktuell Fixture-Client-ID `auto_client` / `ext_client` / `confirm_client`.

**Umbau-Schritte:**

1. Fixture `svc` umbauen auf `make_test_governance_db` mit `SlotActivation` für drei Test-Slots:
   - `auto_client` → `internal_2` mit `policy_role="local_remote"`, `read_auto_approve=True`, `write_auto_approve=True`
   - `ext_client` → `external_1` mit `policy_role="external"`, `read_auto_approve=True`
   - `confirm_client` → noch ein Slot — **HIER kommt der Slot-Universum-Konflikt zum Tragen** (siehe Watch-Item C-4d). Da im selben Test mehrere `local_remote`-Clients gleichzeitig gebraucht werden.
2. `update_client_settings` → `GovernanceTooling.set_approval`
3. `check_access(cid, ...)` → `check_access(slot, ...)` (Slot-IDs durchgehend)

**Konflikt-Hinweis:** Diese Klasse trifft den C-4d-Slot-Universum-Konflikt direkt. Das spricht dafür, sie als **C-4d-Bestandteil** zu behandeln, nicht als C-4b. Empfehlung an den Umsetzungs-Chat: TestReadAutoApproveBypass aus C-4b in C-4d verschieben.

### `TestMCPWriteAutoApprove` (test_mcp_governance.py Z.~257)

Tests sind 6 Stück, je `write/append/edit/delete`-Auto-Approve plus pending + audit. Alle nutzen `claude_desktop` als Client-ID.

**Umbau-Schritte:**

1. Fixture `mcp_adapter` (existiert vermutlich, war sicherlich in C-2 angepasst) — verifizieren, dass MKStore vorhanden und `claude_desktop` durch eine Slot-ID ersetzt ist. Kanonisches Mapping: `claude_desktop` → `external_1`.
2. `mcp_adapter.access_service.update_client_settings("claude_desktop", write_auto_approve=True)` → `GovernanceTooling(mcp_adapter.access_service.mk_db_path).set_approval("external_1", write=True, actor="test")`
3. `handle_write/append/edit/delete`-Aufrufe — wenn die MCP-Adapter intern `claude_desktop` als Header verwenden, muss vermutlich auch das Body/Header-Mapping angepasst werden (das ist C-4a-Anteil).

**Konflikt-Hinweis:** Diese Klasse hat C-4a-Anteile (Legacy-ID im Body/Header). Wenn der Umsetzungs-Chat die Reihenfolge c → b → a → d strikt einhält, müssen die `claude_desktop`-Header-Anpassungen evtl. zweimal angefasst werden (einmal in C-4b, einmal in C-4a). **Alternative:** TestMCPWriteAutoApprove komplett in C-4a verschieben.

---

## Revidierter Sub-Scope-Vorschlag

Nach diesem IST-Scan würde ich **C-4b stark verschlanken**:

| Sub | Was bleibt | Failures-Reduktion (Schätzung) |
|---|---|---|
| **C-4b (verschlankt)** | 4 Klassen ersatzlos streichen: `TestSeedOnce`, `TestApprovalGetters`, `TestClientSettingsCRUD`, `TestOpsClientsAPI` | ~17 Tests → 0; Code: nur Deletion |
| **C-4a (erweitert)** | + `TestMCPWriteAutoApprove`-Umbau (war ohnehin C-4b+C-4a-Mix) | ~6 Tests umzubauen statt zu streichen |
| **C-4d (erweitert)** | + `TestReadAutoApproveBypass`-Umbau (Slot-Universum-Konflikt) | ~6 Tests mit Fixture-Refactor |

**Vorteil:** C-4b wird zu einer reinen Streichungs-Aktion (analog C-4c), keine Slot-Universum-Probleme, kein API-Umbau. Risiko-frei und schnell.

**Nachteil:** Failures-Reduktion durch C-4b allein wäre kleiner als ursprünglich (im Tracker mit ~24 angegeben). Der Failure-Korridor verschiebt sich zu C-4a + C-4d.

**Cross-Review-Nutzen:** Diese Verschlankung ist ein Scope-Re-Cut, nicht nur ein Umbau-Pattern. Hier wäre ein **kurzer Cross-Review-Touch (ChatGPT)** sinnvoll, um die Streichung der 4 Klassen als "ersatzlos" gegenzuprüfen — analog zu C-4c.

---

## Streichungs-Begründung pro Klasse (für Commit-Message des Umsetzungs-Chats)

### `TestSeedOnce` (1 Test)
Testet "DB-wins on AccessService re-init" — diese Semantik existiert nicht mehr. AccessService liest in v2.0.0 aus MKStore, seedet nicht mehr. MK-Governance hat eigene Seed-Once-Garantie über `apply_seeds`-Guard (`MK/governance/tests/test_persistence_integration.py::test_seed_refuses_rerun_on_non_empty`).

### `TestApprovalGetters` (3 Tests)
Testet `_get_write_auto_approve` / `_get_read_auto_approve` als private Helper mit Fallback-Logik. Diese Helper existieren nicht mehr; Auto-Approve-Flags sind direkte `Client`-Dataclass-Felder, getestet in `MK/governance/tests/test_store.py::test_internal_0_carries_bootstrap_admin_identity` u.a.

### `TestClientSettingsCRUD` (5 Tests)
Testet `get_all_client_settings()` + `update_client_settings()` als CRUD-API. Beide Methoden entfernt; Ersatz ist `MKStore.list_clients()` + `GovernanceTooling.set_approval()`, getestet in `MK/governance/tests/test_store.py::TestListClients` (5 Tests) + `test_tooling.py::TestSetApproval` (4 Tests).

### `TestOpsClientsAPI` (4 Tests)
Testet HTTP `/ops/clients` GET + PUT. Vollständig redundant mit C-3-`test_ops_authz.py` (11 Tests, davon 4 direkt für `/ops/clients` GET/PUT mit aktuellem Authz-Modell). Außerdem nutzt `gepetto_ui`/`spark_llm`-Legacy-IDs in Fixture-Configs, die nicht mehr in MKStore existieren.

---

## Was der Umsetzungs-Chat als erstes tun sollte

1. Dieses Memo lesen + Tracker §"C-4 Sub-Scopes" + DR-6
2. Entscheiden: C-4b verschlanken auf reine Streichung? (Empfehlung: ja)
3. Falls verschlankt: kurzer ChatGPT-Cross-Review der Streichungs-Begründung (analog C-4c-Logik)
4. Edit: 4 Klassen aus `test_client_settings.py` streichen (`TestSeedOnce`, `TestApprovalGetters`, `TestClientSettingsCRUD`, `TestOpsClientsAPI`)
5. Drift-Vorhersage formulieren: erwartete Failures-Reduktion = ~17 (NICHT 24, weil 6 Tests aus `TestMCPWriteAutoApprove` und 6 aus `TestReadAutoApproveBypass` zu C-4a/d wandern)
6. Test-Run + Commit `test(BL-046 C-4b): drop obsolete TestSeedOnce / TestApprovalGetters / TestClientSettingsCRUD / TestOpsClientsAPI`
7. Tracker-Update: Sub-Scope-Tabelle nachziehen (TestReadAutoApproveBypass → C-4d, TestMCPWriteAutoApprove → C-4a)

---

## Bootstrap-Verifikation für den Umsetzungs-Chat

```powershell
cd D:\Lab
git log --oneline -3
# Erwartet: HEAD = d74d3fb docs(BL-046): tracker post-C-4c, lock C-4 sub-scope order (DR-6)

.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto/ --basetemp=C:\Temp\pytest-gepetto --tb=no -q 2>&1 | Select-Object -Last 5
# Erwartet: 1438 passed / 71 failed / 16 errors
```

Falls Drift: Tracker ist authoritativ.

---

## Offene Fragen für den Umsetzungs-Chat

| # | Frage | Meine Empfehlung |
|---|---|---|
| Q1 | C-4b verschlanken (4 Klassen streichen, 2 in andere Sub-Scopes verschieben)? | Ja. Entlastet C-4b, fokussiert ihn auf risikofreie Deletion. |
| Q2 | Cross-Review für die Streichungs-Logik (analog C-4c)? | Kurz, einseitig, pro Klasse je 2 Sätze. ChatGPT reicht. |
| Q3 | `TestReadAutoApproveBypass` Slot-Universum-Konflikt: Fixture-Strategie? | Beim C-4d-IST-Scan klären, nicht jetzt. |
| Q4 | `TestMCPWriteAutoApprove` `claude_desktop` → `external_1` mapping bestätigen? | Tracker §"Canonical Legacy-ID → Slot-Mapping" sagt: `claude_desktop` → `external_1` (kanonisch) oder `internal_2` (T3.2-Variante). Für MCP-Tests: `external_1` weil der Test wirklich Desktop-Client-Semantik prüft. |

---

## Outcome (post-execution, 2026-04-24)

**Status:** Empfehlung umgesetzt. C-4b ✅ als reine Streichung committed (`3d7c513`).

**Cross-Review:** ChatGPT hat die Verschlankung approved, mit harter Bedingung: Streichung von `TestOpsClientsAPI` nur wenn `test_ops_authz.py` GET+PUT für `/ops/clients` inklusive Authz-Pfade abdeckt. Bedingung verifiziert (4 dedizierte Tests bei Z.197/214/235/263 in `test_ops_authz.py`).

**Q1–Q4-Auflösung:**
- Q1: ja, verschlankt
- Q2: nein, ChatGPT-Review reicht (Doppel-Review wäre Ritualpflege)
- Q3: vertagt nach C-4d wie empfohlen
- Q4: `claude_desktop` → `external_1` bestätigt (Desktop-Client-Semantik)

**Drift gegen Vorhersage:**

| Metrik | Vor C-4b | Vorhergesagt | Tatsächlich |
|---|---|---|---|
| Passed | 1438 | 1438 | 1438 ✅ |
| Failed | 71 | 53–58 | 58 ✅ |
| Errors | 16 | 16 | 16 ✅ |
| Δ Failed | — | −13 bis −17 | **−13** |

Memo's "~17"-Schätzung war zu optimistisch; klassen-genaue Zählung (1+3+5+4) hat exakt getroffen. Pass-Count unverändert — reine Streichung, null Kollateralschaden.

**Sub-Scope-Verschiebung gelockt (DR-7):**
- `TestReadAutoApproveBypass` → C-4d (Slot-Universum-Konflikt)
- `TestMCPWriteAutoApprove` → C-4a (Legacy-ID-Sub mehr als API-Sub)

**Datei-Änderungen:** `test_client_settings.py` −224/+3 Zeilen. TOC im Datei-Header bereinigt (gestrichene Sektionen #1/#2/#3/#6/#7 entfernt).

**Memo-Wert für C-4a/d:** Test-Cluster-Tabelle bleibt cross-cutting nützlich — die Klassifikation pro Klasse + Slot-Mapping-Spalte ist Eingabe für C-4a-IST-Scan.
