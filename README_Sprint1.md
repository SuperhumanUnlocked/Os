# Gateway Sprint-1 Setup Guide

**Status:** WP-4 Sprint-1 (Routing + Auth)  
**Components:** 7 modules + 6 tests + config

---

## 📦 What's Included

### Core Modules
- `api/server.py` - FastAPI server with routing
- `auth/hmac.py` - HMAC-SHA256 signature verification
- `auth/replay.py` - Nonce cache for replay protection
- `auth/allowlist.py` - Client-ID and API-Key validation
- `config/__init__.py` - Configuration loader with validation
- `observability/health.py` - Aggregated health checks
- `adapters/workerbee_client.py` - Worker Bee client (stub)

### Testing & Config
- `tests/test_auth.py` - 6 pytest tests (HMAC, Replay, Allowlist)
- `.env.gateway.example` - Configuration template
- `smoke_test.ps1` - Quick health check script

---

## 🚀 Quick Start

### 1. Install Dependencies

```bash
pip install fastapi uvicorn httpx pytest
```

### 2. Configure Environment

```bash
# Copy example config
cp .env.gateway.example .env.gateway

# Generate secure HMAC secret
python -c "import secrets; print(secrets.token_urlsafe(32))"

# Edit .env.gateway with generated secret
```

**CRITICAL:** `GATEWAY_HMAC_SECRET` must be at least 32 characters!

### 3. Create Trust Policy

Create `Gepetto/System/gateway/config/trust_policy.json`:

```json
{
  "external_clients": {
    "test-client": {
      "api_key_hash": "sha256:your-hash-here"
    },
    "gateway": {}
  }
}
```

### 4. Start Gateway

```bash
# Load environment
set -a; source .env.gateway; set +a

# Start server
uvicorn Gepetto.System.gateway.api.server:app --host 127.0.0.1 --port 8082 --reload
```

### 5. Run Tests

```bash
# Unit tests
pytest Gepetto/System/gateway/tests/test_auth.py -v

# Smoke test (Gateway must be running)
.\smoke_test.ps1
```

---

## 🔍 Testing Endpoints

### Health Check
```bash
curl http://127.0.0.1:8082/health
```

**Expected Response:**
```json
{
  "gateway": "ok",
  "cordis": "down",
  "workerbee": "down"
}
```

### Root Info
```bash
curl http://127.0.0.1:8082/
```

### Authenticated Request

**Note:** Requires Worker Bee running on `:8083` and proper HMAC signature.

See `adapters/workerbee_client.py` for signature generation example.

---

## ✅ Sprint-1 DoD Checklist

- [x] YAML V1.4 headers in all 7 modules
- [x] ENV validation (secret ≥ 32 chars)
- [x] HMAC timing-safe comparison
- [x] Nonce cache with TTL + LRU
- [x] Client allowlist + API key validation
- [x] Health check with logging (no silent fails)
- [x] 6 pytest tests (HMAC, Replay, Allowlist)
- [ ] Builder clean (0 duplicates) - **Run after commit**
- [ ] p95 Gateway overhead ≤ 50ms - **Measure after Worker Bee integration**

---

## 📁 File Structure

```
Gepetto/System/gateway/
├── api/
│   └── server.py              # FastAPI routes + auth
├── auth/
│   ├── hmac.py               # Signature verification
│   ├── replay.py             # Nonce cache
│   └── allowlist.py          # Client validation
├── adapters/
│   └── workerbee_client.py   # Worker Bee HTTP client
├── observability/
│   └── health.py             # Health aggregation
├── config/
│   ├── __init__.py           # Config loader
│   └── trust_policy.json     # Client allowlist (create manually)
└── tests/
    └── test_auth.py          # Auth test suite
```

---

## 🔐 Security Notes

1. **HMAC Secret:** Never commit `.env.gateway` to Git
2. **API Keys:** Store only SHA256 hashes in `trust_policy.json`
3. **Nonce Cache:** Default 5-minute TTL, 5000 max entries
4. **Timestamp Drift:** Requests rejected if >60 seconds old

---

## 🐛 Troubleshooting

### Gateway won't start
- Check `GATEWAY_HMAC_SECRET` length (≥32 chars)
- Verify port 8082 is available
- Check logs for configuration errors

### Health check shows "down"
- Ensure CORDIS running on `:8081`
- Ensure Worker Bee running on `:8083`
- Check firewall/localhost access

### Tests failing
- Run from project root: `D:\ai`
- Ensure pytest installed: `pip install pytest`
- Check Python path includes project root

---

## 📊 Next Steps (Sprint-2)

- Policy router (Trust levels, Token budgets)
- Model allowlist enforcement
- Redaction patterns
- Full Worker Bee integration
- `/stats` endpoint (Prometheus metrics)

---

**Version:** Sprint-1  
**Last Updated:** 2025-11-10  
**Maintainer:** Mirko Kubin
