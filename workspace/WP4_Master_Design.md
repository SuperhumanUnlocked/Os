Klar. Hier ist die **kompakte, token-sparsame** Fassung von Claudes WP-4-Design, ohne Informationsverlust, nur verdichtet.

# WP-4 Master Design — Kurzfassung

```yaml
---
Header_Standard: "V1.4"
Title: "WP-4 Master Design — Gateway Trust & Orchestration"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Security.Gateway"
FilePath: "workspace/WP4_Master_Design.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Gateway 8082: Auth (HMAC+Replay), Policy, Routing, Observability, CORDIS trust_log."
DocID: "wp4-master-20251110"
Visibility: "Visible"
Calls: ["Gepetto.WorkerBee.Core", "Gepetto.CORDIS.API"]
DependsOn: ["trust_policy.json", "redaction_patterns.json"]
---
```

## 1) Ziel & Nutzen

* **Ziel:** Produktionsreifer Gateway (8082) zwischen externen Clients und lokalem WorkerBee (8083) mit Auth, Policy, Routing, Metriken, Audit.
* **Wert:** Sicherheit (HMAC/Replay/Allowlist), Observability (health/stats), Governance (Trust-Level, Budgets, Modell-Allowlist), Audit (CORDIS `trust_log`).

## 2) Architektur (Überblick)

```
Clients → HTTPS+HMAC → [Gateway :8082] → (HMAC) → [WorkerBee :8083]
                                   ↘ passthrough → [CORDIS :8081]
```

* Endpunkte (Gateway): `POST /v1/external/generate` (Stub), `POST /v1/local/query`, `POST /v1/local/cordis/search`, `GET /health`, `GET /stats`.

## 3) Module (7)

* `api/server.py` Routing (FastAPI)
* `auth/hmac.py` Signaturprüfung
* `auth/replay.py` Nonce-Cache (TTL 5 min)
* `auth/allowlist.py` Client-ID/API-Key
* `policy/router.py` Trust-Level, Token-Budget, Modell-Allowlist, Redaction
* `adapters/workerbee_client.py` signierter Call → 8083
* `observability/{health,stats}.py` Aggregiertes Health, Prom-Stats

## 4) Security

**Pflicht-Header (alle POST):**
`X-Client-Id`, `X-Trust-Level(1-5)`, `X-Request-Id`, `X-Timestamp(±60s)`, `X-Nonce`, `X-Signature=base64(hmac_sha256(secret, body))`.

**Prüfungen:**

* HMAC gültig → sonst 401 `INVALID_SIGNATURE`
* Nonce einmalig/TTL → sonst 401 `REPLAY_DETECTED`
* Timestamp-Drift ≤ 60 s → sonst 401 `STALE_REQUEST`
* Client-ID in `trust_policy.json` → sonst 403 `FORBIDDEN`

## 5) Policy (MVP)

* **Trust-Level:** 1..5 steuern Limits.
* **Token-Budgets:** simple per-client window (z. B. stündlich) → 429 `RATE_LIMIT`.
* **Modell-Allowlist:** blockiert verbotene Modelle → 403 `MODEL_BLOCKED`.
* **Redaction:** regex aus `redaction_patterns.json` vor Forward/Persist/Response (Trust<5).

## 6) API Spezifik (essentiell)

* `POST /v1/local/query`
  Req: `{task_id, prompt, model, params}` → Resp: `{task_id, result, mode, duration_ms, worker}`
  Fehler: 401/403/408/429/500/503 (standardisierte Codes wie oben).
* `GET /health` → `{gateway, cordis, workerbee}`
* `GET /stats` → Prometheus-Text (requests_total, latency_p95_ms, errors_total)

## 7) CORDIS Schema (neu)

```sql
CREATE TABLE IF NOT EXISTS trust_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT, request_id TEXT, client_id TEXT,
  trust_level INTEGER, worker TEXT,
  status TEXT, duration_ms INTEGER, error_code TEXT,
  created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_trust_log_task ON trust_log(task_id);
```

Nur Metadaten, niemals Prompt/Antwort.

## 8) Tests (minimal aber ausreichend)

* **Auth:** gültig/ungültig HMAC; Duplicate Nonce; Drift >60 s; unbekannter Client.
* **Policy:** Modell blockiert; Budget überschritten.
* **Health/Worker down:** 503 mit `"workerbee":"down"`.
* **Audit:** trust_log-Eintrag pro Request.
* **Stats:** Prom-Export vorhanden.

## 9) Performance-Ziele (p95)

* Local Query ≤ 3 s; Escalation ≤ 5 s; Gateway-Overhead ≤ 50 ms; Health ≤ 200 ms.
* Ressource: Gateway RAM < 200 MB, Nonce-Cache < 10 MB.

## 10) Umsetzung (Roadmap)

* **Sprint 1 (Routing+Auth):** `server`, `hmac`, `replay`, `allowlist`; Endpoints `/v1/local/query`, `/health`.
* **Sprint 2 (Policy+Worker):** `router`, `workerbee_client`; Budgets, Allowlist, Redaction.
* **Sprint 3 (Obs+Audit):** `health`, `stats`; `trust_log`; E2E-Tests & p95-Messung.

## 11) DoD

* 5 Endpoints aktiv; Auth/Replay/Allowlist scharf.
* Policy enforced (Trust, Budget, Modell).
* `trust_log` schreibt 100 % Requests.
* `/health` und `/stats` korrekt.
* p95-Ziele erfüllt.
* Builder sauber, keine Duplicates.

Fertig. Keine Romane, keine Lücken. Wenn du willst, gieße ich das jetzt direkt in `workspace/WP4_Master_Design.md` und lege die 7 Modul-Skeletons mit V1.4-Headern an.
