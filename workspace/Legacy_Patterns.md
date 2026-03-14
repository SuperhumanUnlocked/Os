# Legacy Patterns — Deferred Governance & Anti-Patterns

**Version:** v1.0.0  
**Date:** 2026-03-14  
**Source:** Phase 2.21 — Legacy Substance Check (WPs 2.21.1–2.21.3)  
**Purpose:** Preserve architectural lessons from legacy modules for future design phases. No near-term implementation planned.  
**Rule:** Each pattern has an explicit **trigger** — the condition under which it becomes relevant. Do not implement before trigger fires.

---

## Deferred Governance Patterns (from Gateway)

### Pattern 1: Reserve-Confirm-Rollback (Token Budget)

**Source:** `_legacy/gateway/policy/budget.py` (13.9 KB)  
**Target:** M² Policy Enforcement  
**Trigger:** External API providers, autonomous multi-step workers, parallel worker execution, or real cost accounting

**Problem:** Token budget management for LLM calls where actual usage is unknown at request time.

**Solution:** Two-phase commit:
1. **Reserve** max_tokens before LLM call → creates reservation with TTL
2. **Confirm** with actual_tokens after call → releases reserved amount, books actual (delta returned to pool)
3. **Rollback** on error → full reservation returned to pool

**Key design details:**
- Windowed counters: hourly (`client:YYYYMMDDHH`) and daily (`client:YYYYMMDD`)
- Lazy cleanup on next `reserve()` call — removes old windows + expired reservations, reclaims budget
- 120s reservation TTL (configurable)
- `asyncio.Lock` for race safety
- Metadata includes remaining budget + reset times (for X-RateLimit response headers)
- Confirm caps actual at reserved amount (prevents overcount)

**Edge cases to test when reimplementing:**
- Window boundary crossing (reserve in hour H, confirm in hour H+1)
- Concurrent reservations from same client
- Reservation expiry during LLM call
- Confirm with 0 actual tokens (free response)

**IST-Active link:** ConfirmationHub uses a similar two-phase pattern for file writes (create → approve → execute).

---

### Pattern 2: Field-Selective Redaction with Soft-Cap

**Source:** `_legacy/gateway/policy/redaction.py` (7.4 KB)  
**Target:** M² Policy Enforcement (MK defines patterns, M² applies)  
**Trigger:** External LLM API integration where prompts/responses transit untrusted boundaries

**Problem:** PII/secret masking in LLM payloads of varying size.

**Solution:**
- Regex patterns applied only to **whitelisted fields** (not entire payload)
- **Soft-cap** (64KB default): payloads below cap get full redaction; above cap only critical fields (prompt, response) are redacted
- UTF-8-safe truncation (backtrack to avoid splitting code points)
- Handles nested structures (e.g., `sources[].excerpt`)
- Metadata tracking: status (full/partial/none), redacted_fields, truncated_bytes

**MK asset needed:** Redaction patterns config. Starter content from `_legacy/gateway/config/redaction_patterns.json` — 9 categories: env var secrets (SECRET=, TOKEN=, API_KEY=, PASSWORD=), local paths (Windows/Unix), email, phone, RFC 1918 private IPs.

---

### Pattern 3: Nonce Cache with TTL + LRU

**Source:** `_legacy/gateway/auth/replay.py` (2.3 KB)  
**Target:** M² Identity & Trust  
**Trigger:** Network-facing M² services (Worker Bees calling File Service across network, not localhost)

**Problem:** Replay attack prevention with bounded memory.

**Solution:** `OrderedDict`-based LRU cache:
- Insertion order enables O(1) expiry scan (iterate from oldest, break on first non-expired)
- Configurable TTL (default 300s) and max-items (default 5000)
- Atomic `check_and_add(nonce)` → returns True if new, False if duplicate
- Self-cleaning on every check

---

### Pattern 4: Immutable Policy Snapshot

**Source:** `_legacy/gateway/policy/schema.py` (12.3 KB)  
**Target:** Cross-cutting M² design practice  
**Trigger:** MK config expansion beyond `clients.yaml`/`zones.yaml`

**Problem:** Runtime policy access that's safe from mutation and supports hot-reload.

**Solution:**
- Frozen dataclasses (`@dataclass(frozen=True)`) for all policy objects
- Regex patterns pre-compiled at load time (not on every evaluation)
- Backward compatibility via deprecated field tracking (list of deprecated keys used)
- Comprehensive validation: SemVer version, trust level range, budget key whitelist, model allowlist type safety

**Architectural note:** Validation of MK-owned policy assets should live at the MK↔M² boundary, not inside M² enforcement logic.

---

## Anti-Patterns for S5 (from WorkerBee)

### Anti-Pattern 1: Linear Execution Pipeline

**Source:** `_legacy/workerbee/core.py` (9 KB)  
**Context:** The WorkerBee used a RETRIEVE → SCORE → DECIDE → RESPOND single-pass pipeline.

**Why wrong for S5:** S5 requires an **agentic, cyclic loop** capable of arbitrary tool invocation (ReAct pattern: Observe → Think → Act/Tool → Evaluate → Loop). A tool-calling LLM reads a file tree, decides to open a specific file, reads content, writes code, then validates — each step informed by the previous. The linear pipeline cannot "decide to read another file" mid-execution.

**S5 design direction:** Cyclic observe-think-act-evaluate loop. Multi-step with checkpointing. Context acquired iteratively as needed, not upfront in a single retrieve step.

---

### Anti-Pattern 2: Probabilistic Scoring for Tool Workers

**Source:** `_legacy/workerbee/score.py` (4 KB)  
**Context:** The WorkerBee used a weighted confidence formula (0.8 × relevance + 0.2 × freshness) to decide local vs. escalation.

**Why wrong for S5:** Autonomous code workers produce **deterministic, verifiable output**. Linter errors, test failures, and schema validation are binary signals. "The code is 73% correct" is meaningless — either the tests pass or they don't. Probabilistic confidence scores create false ambiguity where deterministic tool feedback provides clear signal.

**S5 design direction:** Deterministic tool validation loops. Binary pass/fail from linters, test runners, schema validators. Escalation triggered by hard failures (tool errors, repeated retries exhausted), not soft confidence thresholds.

---

## Deferred Epoptis Seed (from Legacy "CORDIS")

### Pattern 5: System Knowledge Store Schema

**Source:** `_legacy/cordis/schema_v2_1.sql` (6 KB)  
**Target:** Epoptis (N5) — system self-knowledge  
**Trigger:** Epoptis design phase (when workers need component graphs, dependency tracking, historical telemetry)

**Problem:** System needs a structured self-inventory of its own components, relationships, and observable evidence.

**Solution:** Three-table schema with FTS5:
- `nodes` — system components (id, kind, system, component, title, summary, tags, status)
- `sources` — evidence linked to nodes (file_path, sha1, mtime_utc, excerpt, metadata_json). FK to nodes with CASCADE delete.
- `edges` — component relationships (src_node → dst_node, rel_type, weight). Enables who-calls-what graphs.
- `fts_docs` — FTS5 virtual table over title, summary, excerpt with BM25 ranking
- 4 triggers keeping FTS in sync on insert/update/delete of sources and node title/summary changes

**Key design decisions:**
- UUID (TEXT) for logical IDs — future-proof for distributed ingestion
- INTEGER autoincrement (`sdoc`) for FTS5 rowid — SQLite requirement
- Content-addressable deduplication via SHA1
- WAL mode + synchronous=NORMAL for concurrent reads
- metadata_json on sources for flexible audit trail without schema changes
- UNIQUE(node_id, file_path) for primary identity + INDEX(node_id, sha1) for rename detection

**What transfers to Epoptis:** The **static self-inventory** side — components linked to evidence with full-text search. A mature Epoptis will also need a **dynamic observation** layer (audit events, health probes, telemetry) — likely as additional tables in the same schema, not a replacement.

**Note on Worker Bees:** Workers need system self-knowledge at three levels:
1. **Curated bootstrap knowledge** (architecture, policies, conventions, templates, fact sheets) — pre-loaded into worker context before task execution. This is a near-term requirement for the worker execution contract, not deferred.
2. **Dynamic file access** at runtime via MCP tools (`access_tree`, `access_search_content`) — already exists.
3. **Structural system graph** (component dependencies, call chains, historical telemetry) — this is where the Epoptis schema pattern becomes relevant, and this level is deferred.

The schema pattern here serves level 3. Levels 1 and 2 are addressed by other mechanisms.

---

## Quality Standard (from WorkerBee types.py)

Not a pattern, but a discipline worth preserving in future S5 API design:
- Frozen Pydantic models (`model_config = ConfigDict(frozen=True, extra='forbid')`)
- Field validators for type safety (e.g., TZ-aware datetime enforcement)
- Typed enums for all state transitions (Intent, Mode, ResponseMode, EscalationReason)
- Strict boundary modeling: request and response types as immutable value objects

---

## Document History

| Version | Date | Summary |
|---------|------|---------|
| v1.0.0 | 2026-03-14 | Initial. 4 deferred patterns, 2 anti-patterns, 1 Epoptis seed, 1 quality standard. From Phase 2.21 WPs 2.21.1–2.21.3. |
