# WP-4 Sprint-4 Übergabeprompt — Phase 1 Complete (NOT TESTED YET)

---

## 📍 Context Summary (Baseline)

**Project:** Gepetto OS  
**Phase:** 2B — Gateway → CORDIS Integration  
**Work Package:** WP-4 — Gateway Governance (Auth + Policy + Observability)  
**Current Sprint:** Sprint-4 (Hot-reload + External LLM Adapters)  
**Session:** Phase 1/4 — Policy Foundation (Schema + PolicyRef + Metrics)  
**Status:** ⚠️ **CODE WRITTEN BUT NOT TESTED**  
**Branch:** `feature/wp4-sprint4-hot-reload` (clean, no commits)  
**Tokens Used:** 136,791 / 190,000 (72%)

---

## ✅ What Was Built (Phase 1 — Foundation)

### 1. `policy/schema.py` (v2.2 Backward-Compatible)
**File:** `D:/ai/Gepetto/System/gateway/policy/schema.py`

**Features:**
- ✅ Validates `trust_policy.json` v2.2
- ✅ Backward-compatible: Accepts `clients` OR `external_clients` (deprecated)
- ✅ Strict validation (8 ChatGPT fixes applied):
  - SemVer version format (`^\d+\.\d+\.\d+$`)
  - model_allowlist: At least 1 enabled model, type-safe (str: bool)
  - Budget: Non-empty, whitelist (daily/hourly)
  - trust_levels: Keys "1"-"5", values must be dicts
  - Redaction patterns: Pre-compiled with re.UNICODE
  - Empty budget forbidden
  - Model names trimmed (no leading/trailing spaces)
  - unknown_keys tracked
- ✅ Returns Policy dataclass with:
  - `deprecated_keys` (list of deprecated fields used)
  - `unknown_keys` (list of unknown top-level keys)
  - All fields frozen (immutable)

**Dependencies:** None (stdlib only)

**ChatGPT Reviews:** All 8 fixes applied (see final version)

---

### 2. `policy/policy_ref.py` (Atomic Reference Container)
**File:** `D:/ai/Gepetto/System/gateway/policy/policy_ref.py`

**Features:**
- ✅ Process-wide singleton (NOT ContextVar!)
- ✅ Thread-safe: Lock-free reads, locked writes
- ✅ Late initialization support:
  - `init_policy_ref(None)` → later `init_policy_ref(policy)` OK
- ✅ Swap callback: `set(policy, on_swap=callback)` for metrics
- ✅ Cold-start guards:
  - `get_required()` raises if policy not loaded
  - `is_ready()` fast boolean check
- ✅ Test helper: `_reset_for_tests()` (not exported)
- ✅ Clean exports: `__all__ = ["init_policy_ref", "get_policy_ref", "is_ready"]`

**Dependencies:** `policy/schema.py`

**ChatGPT Reviews:** All 4 fixes applied (no ContextVar, late-init, swap callback, test reset)

---

### 3. `observability/metrics.py` (Prometheus-Compliant)
**File:** `D:/ai/Gepetto/System/gateway/observability/metrics.py`

**Features:**
- ✅ Prometheus Summary type (not histogram!)
- ✅ Quantiles with `_sum` and `_count` (cumulative)
- ✅ Gauges with labels (for Info metrics like `policy_version_info{version="2.2.0"}`)
- ✅ Label escaping: `\`, `"`, `\n` properly escaped
- ✅ 4 new Policy metrics:
  - `policy_revision` (Gauge)
  - `policy_version_info{version}` (Info metric via Gauge)
  - `policy_reload_total{result}` (Counter, 8 result labels)
  - `policy_deprecations_total{key}` (Counter)
- ✅ Dual export: Prometheus text + JSON

**Dependencies:** None (stdlib only)

**ChatGPT Reviews:** All 8 fixes applied (Header, Summary, Gauges with labels, Escaping, _sum/_count)

---

## ⚠️ CRITICAL: NOT TESTED YET!

**No smoke tests run. No integration validation. DO NOT COMMIT.**

**Why no commit?**
- Mirko correctly pointed out: Commit without tests is reckless
- Code may have syntax errors, import issues, or runtime bugs
- Prometheus export may be malformed
- Policy validation may fail on edge cases

---

## 🧪 Required Tests Before Commit

### Smoke Test 1: `policy/schema.py`
```python
# Test: Valid policy v2.2
from policy.schema import validate_policy

data = {
    "version": "2.2.0",
    "revision": 1,
    "clients": {
        "test": {"trust": 3, "budget": {"daily": 100000}}
    },
    "model_allowlist": {"gpt-4o": True},
    "budgets": {"default_max_tokens": 8192},
    "redaction": {"patterns": ["(?i)password"]}
}

policy = validate_policy(data)
assert policy.version == "2.2.0"
assert policy.revision == 1
assert "test" in policy.clients
assert policy.is_model_allowed("gpt-4o") == True
print("✅ schema.py: Valid policy OK")

# Test: Deprecated key tracking
data_deprecated = {**data, "external_clients": data.pop("clients")}
policy2 = validate_policy(data_deprecated)
assert "external_clients" in policy2.deprecated_keys
print("✅ schema.py: Deprecated key tracking OK")

# Test: Validation errors
try:
    bad_data = {**data, "version": "not-semver"}
    validate_policy(bad_data)
    assert False, "Should have raised PolicyValidationError"
except Exception as e:
    assert "SemVer" in str(e)
    print("✅ schema.py: Validation error OK")
```

### Smoke Test 2: `policy/policy_ref.py`
```python
from policy.policy_ref import init_policy_ref, get_policy_ref, is_ready, _reset_for_tests
from policy.schema import Policy

# Test: Init + get
_reset_for_tests()
assert not is_ready()

ref = init_policy_ref()
assert not is_ready()  # No policy loaded yet

# Test: Late init
policy = Policy(
    version="2.2.0", revision=1, clients={}, model_allowlist={"test": True},
    budgets=None, redaction=None, trust_levels={}, deprecated_keys=[], unknown_keys=[]
)
init_policy_ref(policy)  # Late init should work
assert is_ready()
assert get_policy_ref().get() == policy
print("✅ policy_ref.py: Init + late-init OK")

# Test: Swap callback
called = []
def on_swap(old, new):
    called.append((old, new))

get_policy_ref().set(policy, on_swap=on_swap)
assert len(called) == 1
print("✅ policy_ref.py: Swap callback OK")
```

### Smoke Test 3: `observability/metrics.py`
```python
from observability.metrics import (
    metrics, set_policy_revision, set_policy_version,
    inc_policy_reload, inc_policy_deprecation
)

# Test: Policy metrics
set_policy_revision(42)
set_policy_version("2.2.0")
inc_policy_reload("ok")
inc_policy_deprecation("external_clients")

# Test: Prometheus export format
prom = metrics.export_prometheus()
assert "# TYPE policy_revision gauge" in prom
assert "policy_revision 42" in prom
assert 'policy_version_info{version="2.2.0"} 1.00' in prom
assert "# TYPE policy_reload_total counter" in prom
assert 'policy_reload_total{result="ok"} 1' in prom
assert "# TYPE policy_deprecations_total counter" in prom
assert 'policy_deprecations_total{key="external_clients"} 1' in prom
print("✅ metrics.py: Prometheus export OK")

# Test: JSON export
json_data = metrics.export_json()
assert "counters" in json_data
assert "gauges" in json_data
print("✅ metrics.py: JSON export OK")
```

---

## 🚫 Do NOT Proceed Without

1. ✅ All 3 smoke tests pass
2. ✅ No import errors
3. ✅ Prometheus format validated (paste into validator)
4. ✅ Policy validation handles edge cases

**Then and only then:** Git commit Phase 1.

---

## 📋 Next Steps (Phase 2 — Hot-Reload)

### Module: `config/hot_reload.py`
**Complexity:** HIGH (many edge cases)

**Features to implement:**
- Background watcher (asyncio task, 5s interval)
- mtime + size + SHA-256 content hash tracking
- Swap rules:
  - `hash_changed AND revision > current` → Swap OK
  - `hash_changed AND revision == current` → Warning "revision_not_bumped"
  - `hash_changed AND revision < current` → Error "downgrade_blocked"
  - `hash_unchanged` → Skip
- Structured logging:
  - Success: `revision`, `version`, `clients_count`, `models_list`
  - Errors: `validation_error` (field/value/reason), `json_error` (line/col), `io_error`, `unknown_error`
- Metrics updates:
  - `set_policy_revision(new.revision)`
  - `set_policy_version(new.version)`
  - `inc_policy_reload(result="ok|...")`
  - For each `deprecated_key`: `inc_policy_deprecation(key)`
  - For each `unknown_key`: Log warning
- Startup integration:
  - `@app.on_event("startup")` → `asyncio.create_task(policy_watcher(...))`
  - Shutdown: `stop_event.set()`, await task
- Swap callback:
  - Use `policy_ref.set(new_policy, on_swap=_update_metrics)`

**Design Reference:** `workspace/WP4_Master_Design.md` Section 4

**Estimated tokens:** ~15k (complex logic, many edge cases)

---

## 📋 Next Steps (Phase 3 — Adapters)

### Module: `adapters/base.py`
**LLMClient Protocol + Retry Helper**

**Features:**
- `LLMClient` Protocol: `async def generate(...) -> LLMResult`
- `LLMResult` dataclass: `text`, `input_tokens`, `output_tokens`, `finish_reason`
- Retry helper: `TOTAL_TIMEOUT=12s`, `ATTEMPT_TIMEOUT=4s`, backoffs `[0.5, 1.0]`
- 3 attempts max → 408 TIMEOUT

### Modules: `adapters/claude_client.py` + `adapters/chatgpt_client.py`
**Features:**
- API keys from `.env.gateway` (cached at startup)
- Per-attempt timeout (4s)
- Retry with exponential backoff
- Budget reserve/confirm/rollback
- Redaction outbound + inbound
- Audit every attempt
- Error codes: `TIMEOUT`, `UPSTREAM_ERROR`, `RATE_LIMITED`, `INVALID_MODEL`

**Design Reference:** `workspace/WP4_Master_Design.md` Sections 5-6

**Estimated tokens:** ~20k (2 adapters + retry logic + error handling)

---

## 📋 Next Steps (Phase 4 — External Route)

### Module: `api/server.py` Extension
**Endpoint:** `POST /v1/external/generate`

**Features:**
- HMAC/Auth (reuse existing chain)
- Trust ≥ 3 enforcement
- Model allowlist check → 400 UNSUPPORTED_MODEL
- Budget reserve → 429 BUDGET_EXCEEDED
- Redaction outbound
- Route to adapter (claude-* → Claude, gpt-* → ChatGPT)
- Adapter.generate() with timeout/retry
- Redaction inbound
- Budget confirm/rollback
- Rate-limit headers
- Audit write

**Design Reference:** `workspace/WP4_Master_Design.md` Section 7

**Estimated tokens:** ~8k

---

## 📋 Context Files for Next Chat

### Already Loaded in Claude Project:
- ✅ `Phase2_Detailed_Spec.md` (v0.3.5)
- ✅ `Status.md`
- ✅ `Header_Template.md` (V1.4)
- ✅ `readme.md`
- ✅ **`WP4_Master_Design.md`** — Sprint-4 architecture

### Must Load via MCP (at chat start):
- 🔴 
- 🔴 

### Written in This Session (need to review):
- 🟡 `policy/schema.py`
- 🟡 `policy/policy_ref.py`
- 🟡 `observability/metrics.py`

---

## 🎬 Startup Command for Next Chat

```plaintext
Read Status.md and WP4_Master_Design.md and Header_Template.md in your project files

Read the handover document: workspace/WP4_Sprint4_Handover_Phase1.md

Confirm context loaded:
1. Sprint-4 Phase 1 complete (schema + policy_ref + metrics)
2. Code written but NOT tested yet
3. Branch: feature/wp4-sprint4-hot-reload (clean, no commits)

Next action: Run smoke tests for Phase 1 modules.
If tests pass → Git commit Phase 1.
If tests fail → Fix issues, then commit.

Then proceed to Phase 2: config/hot_reload.py implementation.

Use 6-Eyes Workflow: Discuss → Design → Build → Test → Review → Ship
```

---

## 📊 Session Stats

**Code:**
- 3 modules written (~800 lines)
- 0 tests run (⚠️ CRITICAL GAP)
- 0 commits (waiting for tests)

**Reviews:**
- ChatGPT: 8 + 4 + 8 = 20 fixes applied
- All design decisions documented

**Tokens:**
- Used: 136,791 / 190,000 (72%)
- Remaining: 53,209 (enough for hot_reload OR tests+fixes, not both comfortably)

**Collaboration:**
- ChatGPT: Design + Reviews
- Claude: Implementation
- Mirko: Caught "no tests" issue (critical save!)

---

## ⚠️ Critical Reminder for Next Session

**DO NOT COMMIT without:**
1. ✅ Smoke tests passing
2. ✅ Import validation
3. ✅ Prometheus format check
4. ✅ Edge case handling verified

**Mirko was right:** Code without tests is reckless. Test first, commit second.

---

**End of Phase 1 Handover** 🚀
