# FACT SHEET RULES (READ FIRST)

**Audience:** LLMs (Claude, ChatGPT, Local Models), NOT humans  
**Purpose:** Fast context recovery, copy-paste execution, dependency awareness  
**Max Length:** 500 lines TOTAL (strict)

### ❌ FORBIDDEN
- Future tense / roadmap hints / "why we chose"
- Tutorials / edge case novels / design discussions
- Prose / narrative / pedagogical explanations
- Examples that are NOT copy-paste runnable
- Any sentence that is NOT machine-actionable

### ✅ REQUIRED
- Tables > Prose (always)
- Flat structure (max 2 heading levels: ## and ###)
- Every example = valid, runnable code
- Every endpoint = request + response
- Every config = actual value, not "configure this"

### 🚫 NON-GOALS
- Teaching
- Justification
- Completeness

### 🔧 MACHINE-ACTIONABLE MEANS
Can the LLM use this sentence to:
- Call something?
- Configure something?
- Reason about dependencies?
- Avoid breaking something?

**If NO → DELETE IT.**

---

# [Component Name] - Fact Sheet

**Component:** Gepetto.[Component.Path]  
**Fact Sheet Version:** vX.Y.Z  
**Describes Code Version:** vX.Y.Z  
**Last Updated:** YYYY-MM-DD  
**Maintainer:** Name  
**Status:** Production-Ready | Draft | Deprecated

---

## Interface

### Endpoints / Functions
| Endpoint | Method | Auth | Purpose | Request | Response |
|----------|--------|------|---------|---------|----------|
| `/api/foo` | POST | HMAC | Does X | `{"param": "val"}` | `{"status": "ok"}` |

### Quick Example
```bash
curl -X POST http://localhost:8082/api/foo -H "Authorization: Bearer TOKEN" -d '{"param": "val"}'
```

---

## State

**DB:** `path/to/db.sqlite` (Schema v1.2)  
**Tables:** `table_1 (id, col1, col2)`, `table_2 (id, col3)`  
**Config:** `config.yaml` → `key: value, key2: value2`

---

## Dependencies

**Requires:** Component A (for X), Component B (for Y)  
**Used By:** Component C, Component D

---

## Key Concepts (Nouns only)

- **Session:** Short-lived auth context (TTL=30m)
- **Pending Write:** Write request awaiting approval

---

## Gotchas

- **Issue 1:** Symptom → Workaround
- **Issue 2:** Limitation → Behavior

---

## Invariants (optional)

**Rules:**
- Max 10 lines
- Start with MUST or MUST NOT
- Must be testable / observable / auditable
- No "because" - contracts, not explanations

**Example:**
- Policy evaluation MUST be deterministic given inputs
- Writes MUST result in pending_confirmation

---

## Test/Smoke

```bash
pytest path/to/tests  # Unit tests
curl http://localhost:8082/health  # Smoke test
```
