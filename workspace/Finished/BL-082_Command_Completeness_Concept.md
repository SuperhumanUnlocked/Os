# BL-082 — Command Completeness (Concept v0.4, APPROVED)

**Type:** `FEAT` | **Module:** `EC` | **Component:** `S1` | **Scope:** `CROSS` | **Size:** `M` | **Status:** APPROVED (Triangle round 2; 4b/4c passed) → persisted
**Depends on:** BL-069 (closed) | **Spins out:** Two-Path File Ops → new BL (proposed BL-084)
**Author:** Claude (Architect) | **Date:** 2026-06-30

**v0.4 changes (AP-0 live IST + gate folds):** worker-whole-read bug resolved to **(a) projection-only** by live IST — one-line catalog change, governance already correct; the hypothesised access_poll-adjacent allowlist **does not exist** (parity guard is catalog-derived and self-enforces after the change); `MAX_DEPTH` already exists in `bounds.py` → reuse (only `BATCH_BYTE_CEILING` + `MAX_SCANNED_ENTRIES` are new); `find` workspace_root confinement made explicit (4c/R2); new commands declared *Productive* (4c/R1.4.4); `file_ops.py` LOC watch added (4b/#7).

---

## 0. Genesis & Framing

Split out of **BL-069** during Concept v0.2 review. BL-069's audit lens is *symmetry* (adapter A ≠ adapter B = drift). A gap that **both** adapters share is symmetric, so it passes the drift grid invisibly. That class — command completeness against AI need — is this BL's home. BL-069 built the contract; BL-082 fills the inventory through it.

**Deliberately a small BL.** The audit found the existing catalog surface nearly symmetric and nearly complete. BL-082 adds a small number of AI-ergonomic commands not yet in the catalog, plus one standing bug — not an inventory rebuild.

---

## 1. The two-layer limit model (architecture invariant)

Every bound is classified by one test — **does the limit differ by who is asking?**

| | Context / policy limit | System protection |
|---|---|---|
| **Test** | Differs by client (worker vs MCP vs operator) | Absolute rail; holds regardless of client |
| **Home** | Governance DB → `ClientLimits` | `bounds.py`, at the `file_ops` cause-site |
| **Guards against** | Context bloat, over-privilege | OOM, timeout, infinite recursion, runaway I/O |
| **Examples (today)** | `max_lines`, `max_bytes`, `allow_full_file` (per client, MK-owned policy) | `DEFAULT_BYTE_CEILING` (system fallback ceiling) |
| **Examples (BL-082 adds)** | *(none new — existing knobs suffice)* | `BATCH_BYTE_CEILING`, `MAX_SCANNED_ENTRIES` (`MAX_DEPTH` already exists) |

**`max_bytes == 0` semantics (explicit):** `0` means *no client-specific cap*, **not** physically unlimited. `file_ops` substitutes `bounds.DEFAULT_BYTE_CEILING` — the **system fallback ceiling** — wherever `max_bytes == 0`, so no read is ever unbounded.

**Corollary (load-bearing):** a worker-specific ceiling is client-differentiated → it belongs in governance, even though it feels like "protection." Never encode a context limit as a `bounds.py` constant (rejects a static `DEFAULT_WORKER_BYTE_CEILING`); never route system protection through governance.

---

## 2. IST Analysis (read-only, verified against live code)

Audited against `tool_catalog.py` (SSoT), `file_ops.py`, `bounds.py`, `access_service.py`, `governance_baseline.json`, `test_adapter_parity.py`.

### 2.1 Native surface — mostly symmetric & covered

12 commands present on both channels with real `file_ops` backing (`access_list`, `read_preview`, `read_tail`, `read_range`, `tree`, `write`, `append`, `edit`, `delete`; `access_poll` = governance op, legitimately mcp-only). Two carry gaps; one carries a bug.

### 2.2 The standing bug — resolved by AP-0 IST: **(a) projection-only**

`access_read` (whole-file read) is present mcp-only, absent from the worker channel. Mirko's ruling: **defect, not intended**. AP-0 live IST resolved the mechanism:

- **Projection is the whole defect.** `access_read.channels = (MCP,)` in `tool_catalog.py`. The worker tool schema is derived from the catalog (`worker_canonical()` → `CANONICAL_TOOLS`), so `access_read` never enters the worker LLM's tool schema — the worker cannot select it. The HTTP transport already exists (`/access_read` route). The gap is purely the catalog channel projection.
- **Governance is already correct.** The worker client (`internal_2`/Spark) has `allow_full_file=1` and `max_bytes=0` → resolves to `DEFAULT_BYTE_CEILING` (32 MiB). The mechanism §1 relies on exists and is correctly provisioned. Governance is not the defect — no governance change.
- **No allowlist exists.** The earlier hypothesis (an access_poll-adjacent asymmetry allowlist) was wrong. Parity-guard membership is derived directly from the catalog `channels` tuple; the mcp-only status is simply the honest catalog value, correct-by-construction. Nothing exempts `access_read`.

**Fix = one catalog entry.** `access_read.channels → (WORKER, MCP)` + populate its currently-None `worker_description`. Everything downstream re-projects automatically. No governance-row change, no new route, no new guard mechanism.

### 2.3 The three known gaps (all confirmed live)

| Gap | Live confirmation |
|---|---|
| `access_stat` | No `file_ops` method returns `mtime`; existence/size checks force a content read. |
| Whole-file multi-read | `access_read_multi` exposes `lines` only (capped by `bounds.LINES`); no whole-file mode. `read_file` already ignores line caps and bounds on `DEFAULT_BYTE_CEILING` — pattern to copy exists. |
| `search_content` total-count | `match_count == max_results` on `truncated: true`; no total computed. |

---

## 3. Scope

| Item | Decision | Hardening |
|---|---|---|
| Worker whole-read (bug) | **IN — AP-1** | One-line catalog channel change (§2.2); safety already enforced by `ClientLimits`. No governance write. |
| `access_stat` | **IN** | TOCTOU-hardened: `realpath` canonicalize → jail-check canonical → stat canonical only; residual parallel-swap risk accepted for the sandbox threat model. Outside root → `denied`; missing inside root → `exists=false`. |
| Whole-file multi-read | **IN** | Fail-fast batch: pre-stat sizes → reject atomically if aggregate exceeds `BATCH_BYTE_CEILING`. Per-client aggregate implicit via per-client `max_bytes` × `PATHS_LEN`. |
| `access_find` | **IN, narrow** | Name/glob only. Iterative `os.scandir` + alphabetical per-directory sort (determinism). Confined to client `workspace_root` (server-side boundary). Bounded via `bounds.py`. Metadata: `truncated_reason`, `scanned_entries`. |
| `search_content` count | **IN, cost-aware** | `has_more` (N+1 pattern) primary; `total_matches` free-only, else `null` + `total_matches_known: false`. `match_count` unchanged. |
| Two-Path ops | **OUT → BL-084** | New governance disease class. |
| `access_mkdir` | **Parked** | `write_file` auto-creates parents. |
| `access_read_media` | **Out of scope** | Binary/encoding/size = different disease. |

**Lifecycle (R1.4.4):** all new/modified commands are *Productive* (immediate consumer: worker + MCP AI clients). The spun-out two-path op is a *Stub* with named owning BL (BL-084).

---

## 4. Design

### 4.1 AP-1 — Worker whole-read parity (the bug)

Per §2.2: set `access_read.channels → (WORKER, MCP)` in `tool_catalog.py` and populate `worker_description`. Downstream `worker_canonical()` → `CANONICAL_TOOLS` re-projection is automatic; the existing parity test (`test_adapter_parity.py`) then requires `access_read` on both channels, so a future re-drop trips the guard by construction. **No new limit code, no governance write, no route** — the governed byte budget already applies via `ClientLimits` (worker: `allow_full_file=1`, `max_bytes=0` → system fallback ceiling).

### 4.2 Whole-file multi-read (on `access_read_multi`)

Extend the existing catalog entry with an optional whole-file mode (`full: bool`, or `lines=0` sentinel). Same catalog entry → both adapters project the optional param. Requires `allow_full_file` (same gate as single whole-file read).

- Per-file bound: per-client `max_bytes` (context) with system fallback ceiling for `0`. File count: `bounds.PATHS_LEN` (1..50).
- **Batch aggregate = fail-fast** (system rail, new `bounds.BATCH_BYTE_CEILING`):
  - Pre-flight: for each requested file, `min(file_size, effective_per_file_cap)`; sum vs `BATCH_BYTE_CEILING`.
  - Fits → deliver all files whole (subject to per-file cap).
  - Exceeds → **reject the whole call** before reading any byte: `reason = batch_byte_ceiling_exceeded`, body carries per-file sizes + `requested_bytes_total` + ceiling, so the AI can re-request a subset. No half-read batch, no mid-file truncation of a whole-file read.
  - Rationale: pre-stat (from AP-2) makes fail-fast cheap; atomic feedback beats a partial rubble field; avoids adapter dialect.
- Partial *access* failure (a requested file missing/denied) still uses BL-069's relational `read_multi` shape (success + per-file `failure_class`) via the neutral renderer — distinct from the batch-ceiling rejection.

### 4.3 `access_stat`

```
access_stat(path) -> {
  exists: bool,
  type: "file" | "directory" | "other" | null,
  size_bytes: int | null,
  modified_at: iso8601 | null
}
```

- **TOCTOU-hardened:** resolve `realpath` first, validate jail bounds against the canonical path, then `stat` only that canonical path. Residual risk (parallel directory swap between validate and the kernel's re-traversal) is **explicitly accepted** for the AI-sandbox threat model; FD enforcement is overkill for a metadata call. Not claimed as absolutely TOCTOU-safe.
- Governance = read-equivalent (full validation before OS touch).
- Boundary: outside root → `denied`; missing inside root → `exists=false`.
- `type="other"` retained: the AI must know a path is a socket/FIFO before a read attempt can block the worker.
- No new bound.

### 4.4 `access_find` (narrow, iterative, deterministic, jailed)

```
access_find(path=".", pattern="*.py", type="any|file|directory", max_results=…)
  -> { matches: [rel_path…], match_count, truncated, truncated_reason, scanned_entries }
```

- **Name/glob only.** Not content search, regex, fuzzy, ranking, ignore-file semantics.
- **Confined to `workspace_root`** (R2.1/R2.4): traversal never escapes the client's server-side `workspace_root`; symlinked directories are not followed (or only after a canonical jail check); a symlink escaping the root → `denied`, never traversed.
- **Iterative generator:** `os.scandir`, `scanned_entries` incremented per directory step, hard `break` on ceiling. A naive `glob.glob()`/`os.walk()` blocks until the whole tree is read before the limit can fire — a timeout vector.
- **Determinism:** entries within each directory are alphabetically sorted before yield/escalate, so a truncated result is stable across OSes.
- **Depth semantics:** `max_depth=0` = root entries only; `max_depth=1` = root + direct children.
- **Bounds (`bounds.py`):** `max_results` (`MAX_RESULTS` = 100), `max_scanned_entries` (new, default 1000), `max_depth` (**existing**, default 10). Ceiling hit → `truncated: true` + single `truncated_reason` by documented priority: `max_depth` > `scan_ceiling` > `max_results`.
- **Shipped signature (AP-3, code-wins):** the public param is `path` (= the search root, default `.`), not `root` — router-generic path extraction + consistency with every other `access_*` tool. `max_depth` stays an internal `bounds.py` ceiling, not a public param (frozen signature = `path`, `pattern`, `type`, `max_results`).

### 4.5 `search_content` count enrichment (additive, cost-aware)

Do not rename `match_count`. Add:

```
match_count: 20            # unchanged — returned count
truncated: true            # unchanged
has_more: bool             # NEW — ≥1 match beyond the returned set (primary AI signal)
total_matches: int | null  # NEW — exact total only if free (search exhausted); null on true truncation
total_matches_known: bool  # NEW — honest signal
```

- **`has_more` via N+1 pattern (anchored):** the internal search is limited to `MAX_RESULTS + 1`. If the (N+1)-th match appears, it is dropped from `matches` and `has_more = true`; if the stream stops at ≤ `MAX_RESULTS`, `has_more = false`. Without N+1 the signal is blind. `has_more` stays a bool; a non-search-limit abort is signalled via `truncated_reason`/diagnostics.
- `total_matches` almost always `null` on true truncation (the engine stops early) — expected; forcing a number would turn a fast search into a full repo walk.

---

## 5. Cross-cutting invariants

1. **Two-layer limit model (§1):** context → governance; system protection → `bounds.py` at the cause-site.
2. **Parity by construction:** one catalog entry → both adapters project → parity test green.
3. **Bounds home = `bounds.py`:** no adapter-local or client-class-specific constants.
4. **Canonical before stat, jail before OS; traversal confined to `workspace_root`.**
5. **Additive contract evolution:** add fields, never rename.
6. **Neutral renderer:** multi-result / partial-failure via BL-069's renderer.

---

## 6. Spun out — Two-Path File Operations → new BL (proposed BL-084)

Removed from BL-082. Named **Governed Two-Path File Operations** (generalizes beyond `move` to `copy`/`rename`/`duplicate`): two boundary checks, overwrite semantics, atomic rename vs copy/delete, same-root vs cross-root, file vs directory, write-approval, rollback. Isolated concept. Workaround (read → write → delete, non-atomic) exists → σ-Pivot supports deferral. Card authored separately; number assigned by Mirko.

---

## 7. Review Questions — RESOLVED (Triangle round 2)

| RQ | Resolution |
|---|---|
| RQ1 ordering | **Bug-first** (thin per §2.2), then `stat` → `find` → multi-read → `search`. Both partners concur. |
| RQ2 AP-1 sizing | **Resolved by IST** — governance already correct; one-line catalog fix; M holds. |
| RQ3 `stat` type | **`file`\|`directory`\|`other`\|`null`** retained (`other` = socket/FIFO safety signal). |
| RQ4 `find` ceilings | **`max_scanned_entries`=1000 (new), `max_depth`=10 (existing), `max_results`=100.** |
| RQ5 `search` enrichment | **`has_more` primary (N+1), `total_matches` free-only.** |
| RQ6 batch field | **No per-client batch field.** System `BATCH_BYTE_CEILING` suffices; per-client aggregate implicit. |

---

## 8. Affected files

| File | Change |
|---|---|
| `Gepetto/EC/contracts/tool_catalog.py` | `access_read.channels → (WORKER, MCP)` + `worker_description`; new entries (`access_stat`, `access_find`); extended `access_read_multi`; enriched `search_content` body. |
| `Gepetto/EC/file_service/file_ops.py` | `stat` (canonicalize-then-validate); `find` (iterative scandir + sort, jailed); whole-file multi + fail-fast batch pre-flight; `search` N+1 count logic. **LOC watch (4b/#7):** if additions push the file past ~1000 LOC, refactor is a separate WP, not mixed into BL-082. |
| Adapters (MCP + HTTP) | Thin projection of new entries/fields (catalog-driven). |
| `bounds.py` | New `BATCH_BYTE_CEILING`, `MAX_SCANNED_ENTRIES`. Reuse `MAX_DEPTH`, `MAX_RESULTS`, `LINES`, `PATHS_LEN`, `DEFAULT_BYTE_CEILING`. No client-class constants. |
| `file_service/tests` (+ `contracts/tests`) | New op tests, parity, partial-failure, TOCTOU/symlink, batch fail-fast, N+1 count, scan-ceiling, determinism, workspace_root confinement. |
| `Gepetto/MK/policies/worker_policy.yaml` | **Per-client grant** — new worker-facing tools (`access_read`, `access_stat`, `access_find`) added to `tool_permissions.internal_2.allowed_tools`. **Required, separate surface:** the catalog defines a tool + projects it to both channels, but M² offers the worker only its whitelist (`worker_loop.py` `format_openai_tools(tool_names=allowed)`). Missed across AP-1/2/3; caught at branch-end live-smoke (worker recited the 11 pre-BL-082 tools). |

No `access_service.py` / AccessDecision change (AP-0 IST ruled out the governance-DB branch). The only governance-surface touch is the per-client tool-permission grant above (`worker_policy.yaml`).

---

## 9. Dependencies

- **BL-069 (closed, hard):** contract, renderer, parity test, bound-source.
- **BL-077 (cross-link):** the existing per-client byte governance is the near-term worker-context guard; BL-082 relies on it, does not build it.
- **BL-062 (none):** no entanglement.
- **AP-4 → AP-2 (internal):** whole-file multi-read's fail-fast pre-flight uses the metadata capability landed in AP-2 (`stat`). Ordering satisfies this.

---

## 10. Risks & Fallback

| Risk | Mitigation |
|---|---|
| `find` I/O explosion | Iterative `os.scandir`, per-entry ceiling, hard break. |
| `find` non-determinism | Alphabetical per-directory sort before yield. |
| `find` boundary escape | Confined to `workspace_root`; symlink-escape → `denied`. |
| `stat` TOCTOU symlink leak | Canonicalize → validate → stat canonical; residual risk accepted (documented). |
| Batch multi-read OOM | Fail-fast pre-flight vs `BATCH_BYTE_CEILING`. |
| `has_more` blind signal | N+1 internal limit. |
| `search` total forces expensive scan | `has_more` primary; `total_matches` free-only. |
| `file_ops.py` crosses ~1000 LOC | Refactor as separate WP (4b/#7), not mixed into BL-082. |
| Scope creep | Explicit OUT list; `find` frozen to name/glob v1. |

**Fallback:** each AP is an independent command/field; any one can drop without destabilising the rest. AP-1 (bug) is a one-line catalog change and the only one with standalone urgency.

---

## 11. Implementation Order (locked — RQ1)

| AP | Content |
|---|---|
| AP-0 | Branch + live IST — **done** (bug = projection-only; see §2.2) |
| AP-1 | Worker whole-read parity (`access_read.channels → (WORKER, MCP)` + `worker_description`) |
| AP-2 | `access_stat` (canonicalize-then-validate) |
| AP-3 | `access_find` (narrow, iterative, sorted, jailed, bounded) — bundle **Fund-3**: tighten `access_read` `worker_description` (drop the "ignores line limits" phrasing that invited a spurious `lines` arg) |
| AP-4 | Whole-file multi-read (fail-fast batch, relational shape) |
| AP-5 | `search_content` count enrichment (N+1) |
| AP-6 Closeout | Orphan-fix grab-bag (master.md §2 Closeout AP). **Fund-2:** whole-file `access_read` truncation emits the range-only continuation hint ("read a smaller line range") — nonsensical for a rangeless op; make the hint op-aware (success-path affordance, near BL-077 result-envelope, not BL-083 denial-reason). **Option-B (AP-4 asymmetry):** remove the `allow_full_file` gate from batch whole-read → both whole-read paths gate on the byte-ceiling only (matches the ungated single-read reality); the enforce-uniformly-vs-retire decision for `allow_full_file` is andocked to BL-062 Sub-Goal III (inert flag, twin of `ollama_authorized`). |
| AP-last | Docs (master.md §6, factsheet) + `--no-ff` merge |

Full Golden-Path suite green is the commit gate for **every** AP.

---

## 12. Testing checklist

- Parity test green after every new command/field.
- AP-1: worker whole-read succeeds under governance budget; `max_bytes==0` worker capped at the system fallback ceiling; parity guard flags a re-introduced asymmetry.
- Multi-read: aggregate within ceiling → all whole; aggregate over → atomic `batch_byte_ceiling_exceeded` with per-file sizes, zero bytes read; missing/denied file → success + per-file `failure_class`.
- `stat`: existence/size/mtime correct; outside-root → `denied`; missing-inside-root → `exists=false`; symlink-escape leaks nothing.
- `find`: glob matches; deterministic order across runs; ceiling → correct `truncated_reason` + `scanned_entries`; `max_depth` semantics; symlink-escape → `denied`; circular symlink bounded.
- `search`: `has_more` correct via N+1 on truncation; `total_matches` free-only; `match_count` unchanged.

---

## 13. Handoff info

- Contract of record: `workspace/Finished/BL-069_Adapter_Contract_and_Drift_Guard_Concept.md`.
- Execution: Claude (Architect) authors work-orders + review; Claude Code / Codex implement; Mirko commits.
- Quality gates: Triangle round 2 PASS (both partners); 4b Coding-Invariants + 4c Governance-Process passed (adjustments folded: `find` workspace_root confinement, Productive lifecycle, `file_ops.py` LOC watch).
- Next: cut AP-1 work-order; author the BL-084 (Two-Path Ops) backlog card.
