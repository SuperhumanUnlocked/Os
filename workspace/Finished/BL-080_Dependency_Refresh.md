# BL-080 — Dependency Refresh & Environment Snapshot Baseline

**Status:** v0.4 — recon (T0.5) complete; tranche order re-sequenced on evidence. fastmcp is a DROP
(keystone), not an upgrade. Persisted as `workspace/BL-080_Dependency_Refresh.md`.
**Type:** `NEW` · **Module:** `Gepetto.Config` (+ mechanical touch in `EC/file_service`) ·
**Scope:** `CROSS` · **Size:** `M` · **Branch:** `feature/deps-refresh`
**Andock-check:** DONE (§0.1) — fenced against BL-069, BL-062.

---

### 0.1 Andock-check (verified against `BacklogMaster.md`)

| BL | Owns | BL-080 boundary |
|---|---|---|
| BL-069 (MCP Tooling Adapter Audit) | `mcp_adapter.py` ergonomics, response shapes, MCP<->HTTP symmetry, tool descriptions | NOT touched |
| BL-062 (Identity, Trust & Client Topology) | identity path in adapters: `X-Client-Id`, signed tokens, topology, authz schema | NOT touched |

If a `mcp` upgrade forces edits in `mcp_adapter.py`: mechanical compatibility only. Anything ergonomic
or identity-related -> STOP, hand to BL-069/BL-062.

### 0.2 Recon results (T0.5, verified live)

**fastmcp is a pure, unused leaf — and the keystone.**
- `import mcp.server.fastmcp` resolves from `...\mcp\server\fastmcp\__init__.py` (the **`mcp` SDK**),
  not standalone `fastmcp`. Repo grep finds no top-level `import fastmcp`.
- `pip show fastmcp` -> `Required-by:` **empty**. Nothing depends on it; it exists only because
  `requirements.txt` declares it.
- Reverse-tree: Authlib, cyclopts, pydocket, croniter, py-key-value-aio, fakeredis, **redis**,
  diskcache, lupa all root **solely** in `fastmcp`.

**Client/server separation (operator question answered):** the venv's `fastmcp`/`mcp` is the MCP
**server** side (Gepetto's Access Service). Claude Desktop is a separate **client** process speaking the
MCP wire protocol; it imports nothing from this venv. Dropping standalone `fastmcp` cannot affect it.

**Consequences:**
- **redis dissolves** — transitive-only via fastmcp; Gepetto has no direct redis use. The §6 usage-gate
  is answered: redis leaves the critical register entirely. No redis upgrade.
- **Both no-fix CVEs dissolve** — `lupa` (CVE-2026-34444) via `fakeredis[lua]<-pydocket<-fastmcp`;
  `diskcache` (CVE-2025-69872) via `py-key-value-aio[disk]<-fastmcp`. Gone with the drop.
- **cryptography stays** via `PyJWT[crypto]<-mcp` (we keep mcp) -> must bump (GHSA needs >=48.0.1).
- **Pygments stays** via `pytest` -> must bump (2.20.0).
- **`mcp` must be declared directly regardless** — the code uses the SDK; today `requirements.txt`
  declares the unused `fastmcp` and omits the used `mcp`. The drop makes the file honest.

**Vulnerability math (pip-audit baseline = 38 vulns / 12 pkgs):** the drop removes **7** outright
(authlib x3, fastmcp x2, diskcache x1, lupa x1), **including both unpatchable ones**. Residual ~31 are
genuinely ours (starlette x6, pyjwt, python-multipart x5, cryptography x4, pydantic-settings, idna,
Pygments, pytest) — all with reachable fixes. The post-drop re-audit is the authoritative residual.

---

## 1. Context & Motivation

`requirements.txt` is a curated top-level list (10 deps, loose ranges). Two problems: **drift** (~60
outdated) and a **declaration gap** — `mcp` (used) is undeclared while `fastmcp` (declared) is dead
weight. The recon (§0.2) shows the gap is also the single highest-leverage fix: dropping `fastmcp`
shrinks the surface massively and removes a vulnerability cluster including both no-fix CVEs.

---

## 2. IST Analysis

### 2.1 Snapshot

Full `outdated` inventory: Appendix A. After the fastmcp drop, the survivor set is far smaller; the
clean rebuild's re-audit (T1) is the ground truth.

### 2.2 Critical register (post-recon — shrunk)

| Package | Jump | Disposition |
|---|---|---|
| cryptography | 46 -> 49 (>=48.0.1 for GHSA) | STAYS via pyjwt[crypto]<-mcp; own tranche (T2), targeted live |
| starlette | 0.52 -> 1.3 | rides FastAPI/mcp up — both require only `>=0.46`/`>=0.27`, no upper bound; 1.3.1 allowed |
| pydantic_core | 2.41 -> 2.47 | rides pydantic; never pin directly |
| pytest / pytest-cov | 8->9 / 6->7 | test harness; late tranche (T3). pytest CVE makes it do-not-skip |
| ~~fastmcp~~ | — | NOT an upgrade: **DROP** (keystone, T1) — see §2.3 |
| ~~redis~~ | — | dissolves with fastmcp (transitive-only) |

### 2.3 fastmcp — DROP, confirmed keystone (T1)

Resolution: remove standalone `fastmcp` from `requirements.txt`, add `mcp` as a direct dep, recreate
the venv clean. The code keeps working because it uses the SDK's `mcp.server.fastmcp.FastMCP`. There is
**no 2->3 migration** — there is a deletion of unused weight. This is the first real action because it
shrinks the surface every later tranche operates on. Verified safe-to-plan in §0.2; the T1 suite + MCP
live-smoke is the empirical confirmation.

---

## 3. Justification Gate

PASS — declaration gap (`mcp` undeclared, `fastmcp` dead) is a reproducibility defect; baseline
pip-audit shows real security debt including two unpatchable CVEs that the drop eliminates.

---

## 4. Design

### 4.1 Two rollback axes

| Axis | Protects | Restore |
|---|---|---|
| A — package state | exact closure | `requirements.lock.baseline.txt` (`pip freeze --all`), committed T0a |
| B — code | forced source edits | branch `feature/deps-refresh`; discard to roll back |

The 2298-green venv is the baseline; T0a's freeze is the restore point. Loose ranges = baseline net,
exact freeze = snapshot net (BL-054 "two nets").

### 4.2 Constraints-ceiling

`constraints-critical-majors.txt` fences the remaining criticals during the bulk rebuild so the
resolver cannot jump them. Post-recon the file is small (cryptography/pytest/pytest-cov; starlette no
longer needs fencing since it rides FastAPI, but kept until T2 for safety). pip constraints bound
versions without triggering installation.

### 4.3 Per-critical triage rule

After each critical + test: **green** -> commit. **red, small** (mechanical, <~30 LOC, one file) -> fix
inline. **red, large** (semantic/multi-file/contract) -> STOP, hard stop, options: rollback that one
critical OR breakout. Never improvise a large migration mid-sweep.

### 4.4 Gates

- Commit gate (every tranche): full suite green (verbatim path).
- Merge gate: expanded live-smoke (§7). Tests green != live green; UI/config are pytest-blind.

---

## 5. Implementation Order (re-sequenced; maps Mirko's 5 steps)

| Tranche | Step | Action | Gate |
|---|---|---|---|
| **T0a** | 1 backup | branch; `pip freeze --all > requirements.lock.baseline.txt`; suite 2298 green; commit. No changes. | suite |
| **T0b** | 1 backup | write `constraints-critical-majors.txt`; rehearse recreate-from-lock. No package changes. | — |
| **T0.5** | recon | pip-audit baseline + fastmcp verify + pipdeptree ownership. **DONE** (§0.2). | read-only |
| **T1** | 4 keystone + 2/3 bulk | edit `requirements.txt`: drop `fastmcp`, add `mcp`. Recreate venv clean: `pip install -r requirements.txt -c constraints-critical-majors.txt` (drops the subtree AND brings survivors to newest-within-range under ceiling). Re-run pip-audit (authoritative residual). | suite + MCP live-smoke |
| **T2** | 4 critical | lift `cryptography` ceiling -> >=48.0.1; triage. | suite + targeted TLS/JWT live |
| **T3** | 4 critical (harness) | lift `pytest<9`/`pytest-cov<7`; verify pytest-asyncio 1.4 supports pytest 9. | suite |
| **T4** | 5 finalize | finalize `requirements.txt` ranges; confirm `mcp` declared + `fastmcp` gone; refresh `requirements.lock.txt`; **delete** ceiling file; re-run pip-audit (expect clean/known-residual); docs (`master.md` §4/§6). | suite + full live-smoke |

**Attribution note (R4):** T1 combines the drop with the survivor bulk-upgrade in one reproducible
rebuild. If T1 goes red, rollback is instant (recreate from baseline lock); then split T1 into
*drop-only rebuild* (survivors pinned to baseline) followed by *bulk upgrade* to isolate the cause.
Combined is the default for speed; strict isolation is the documented fallback. Operator may pick
strict isolation up front if preferred.

starlette / pydantic_core are never lifted directly — they ride T1 within FastAPI/pydantic ranges.

---

## 6. redis usage-surface — RESOLVED by recon

Originally a pre-T3 gate. The pipdeptree reverse-trace shows redis roots solely in fastmcp
(fakeredis/py-key-value/pydocket, all <- fastmcp). **Classification: transitive-only, dead after the
drop.** No direct redis use, no smoke needed, no upgrade. Closed.

---

## 7. Testing & expanded live-smoke

Suite green after EACH tranche. Branch-end live-smoke:

| Area | Minimal smoke |
|---|---|
| S1 / MCP | read preview + ONE write-approval path (not only read); a live tool round-trip from Claude Desktop confirms the server adapter post-drop |
| M2 | `/execute` worker/chat happy path + one expected denied/error path |
| S2 | `/api/health`, profile resolve, degraded-agent path |
| Persistence | BL-054 `preflight` + `status --db registry/governance/access` |
| UI (pytest-blind) | manual hard-reload + chat send + governance panel visible |

Plus: post-drop re-audit (T1); cryptography 46->48+ changelog vs Authlib/PyJWT path (T2); pytest 9 /
pytest-asyncio 1.4 compat (T3).

---

## 8. Rollback (corrected)

- **Primary:** delete broken venv, `python -m venv venv`, `pip install -r requirements.lock.baseline.txt`.
  Cached wheels -> seconds, clean (no stale shebang paths).
- **Optional fast-path:** `venv`<->`venv.bak` swap. CAVEAT: pip bakes absolute paths into `Scripts/`;
  rename-back usually works but can break subtly. Prefer recreate-from-lock if anything looks off.
- **Code:** `git restore` / discard branch. **Full abort:** recreate venv + `git checkout master`.

---

## 9. Risks & Decisions

- **R1** bulk rebuild red is hard to attribute -> instant lock-rollback + bisect.
- **R2** cryptography major may break TLS/JWT only at runtime -> targeted live after T2.
- **R3** starlette 1.x: allowed by FastAPI/mcp (no upper bound) -> rides up, not a blocker.
- **R4** T1 combines drop + bulk (see §5 attribution note); fallback = split.
- **D1 (RESOLVED):** delete `constraints-critical-majors.txt` at T4; critical list survives in
  Appendix A + handoff.
- **D2 (RESOLVED):** loose ranges in `requirements.txt` + exact pins in the lock.
- **D3 (RESOLVED):** pip-audit = T0.5 baseline + T1/T4 re-scan; informational, not a blind blocker.

**Ownership note:** the heavy tail (Authlib, cyclopts, redis, pydocket, croniter, py-key-value, lupa,
diskcache, ...) is entirely fastmcp's and dissolves with the drop. `huggingface_hub`/`typer`/`rich`
survive only if `huggingface_hub` is a genuine (currently undeclared) Gepetto dep — the T1 re-audit /
rebuild reveals the true survivor set; declare any genuine survivor that ends up needed.

---

## 10. Affected Files

- `Gepetto/requirements.txt` (T1: drop `fastmcp`, add `mcp`; T4: range bumps, header version).
- `Gepetto/requirements.lock.baseline.txt` (T0a) + `Gepetto/requirements.lock.txt` (T4).
- `Gepetto/constraints-critical-majors.txt` (T0b, deleted T4).
- `Gepetto/EC/file_service/adapters/mcp_adapter.py` (ONLY if `mcp` bump forces mechanical compat).
- `workspace/master.md` §4/§6 at close.

---

## 11. Definition of Done

- All tranches green + branch-end expanded live-smoke clean.
- `fastmcp` dropped, `mcp` declared, residual vulns at known/accepted state, lock refreshed, ceiling
  deleted, re-audit recorded.
- `master.md` updated. Triangle sign-off; `--no-ff` merge; handoff written.

---

## 12. Deferred follow-up decision (post-BL-080)

- **D4 — tooling maturity (decide AFTER this WP):** adopt `pip-tools` (`pip-compile`/`pip-sync`) or
  `uv` (Astral) to automate the abstract-vs-concrete split instead of hand-maintaining via `pip
  freeze`? Deliberately deferred: once BL-080 is done we will know the real impact of this refresh
  (drift severity, how often we touch deps, whether manual freeze suffices) and can judge on evidence.
  Not part of BL-080.

---

## Appendix A — Complete `outdated` inventory (all ~60)

Buckets: **C** critical · **MX** transitive major / pre-1.0 · **SEC** security/auth · **PLT**
platform/data · **T** test-only · **U** uncritical. **[D]** = dissolves with the fastmcp drop.

### C — Critical (post-recon)

cryptography 46.0.5->49.0.0 (stays) · starlette 0.52.1->1.3.1 (rides FastAPI) ·
pydantic_core 2.41.5->2.47.0 (rides pydantic) · pytest 8.4.2->9.1.1 · pytest-cov 6.3.0->7.1.0 ·
fastmcp 2.14.5 **[D — dropped]** · redis 7.2.1 **[D]**

### MX — Transitive major / pre-1.0

importlib_metadata 8.7.1->9.0.0 · more-itertools 10.8.0->11.1.0 · zipp 3.23.0->4.1.0 ·
rich 14.3.3->15.0.0 (survives only via typer<-huggingface_hub) · rich-rst 1.3.2->2.0.2 **[D]** ·
attrs 25.4.0->26.1.0 · rpds-py 0.30.0->2026.5.1 (CalVer) · py-key-value-aio 0.3.0 **[D]** ·
pydocket 0.18.0 **[D]** · typer 0.24.1->0.26.8 (survives via huggingface_hub) ·
uncalled-for 0.2.0->0.3.2

### SEC — Security / auth-adjacent

Authlib 1.6.9 **[D]** · PyJWT 2.11.0->2.13.0 (stays via mcp) · certifi 2026.2.25->2026.6.17

### PLT — Platform / data

pywin32 311->312 · tzdata 2025.3->2026.2 · pytz 2026.1.post1->2026.2

### T — Test-only

coverage 7.14.1->7.14.3 · fakeredis 2.34.1 **[D]** · pytest-asyncio 1.3.0->1.4.0

### U — Uncritical ride-along

anyio 4.12.1->4.14.1 · cachetools 7.0.2->7.1.4 · click 8.4.1->8.4.2 · croniter 6.0.0 **[D]** ·
cyclopts 4.7.0 **[D]** · docstring_parser 0.17.0->0.18.0 · docutils 0.22.4->0.23 ·
fastapi 0.135.1->0.138.2 · filelock 3.28.0->3.29.4 · fsspec 2026.3.0->2026.6.0 · httptools 0.7.1->0.8.0 ·
huggingface_hub 1.20.1->1.21.0 (ownership TBC) · idna 3.11->3.18 · jaraco.context 6.1.0->6.1.2 ·
jaraco.functools 4.4.0->4.5.0 · jsonschema-path 0.4.5->0.5.0 · lupa 2.6 **[D]** ·
markdown-it-py 4.0.0->4.2.0 · **mcp 1.26.0->1.28.1 (now a direct dep)** · opentelemetry-api 1.40.0->1.43.0 ·
packaging 26.0->26.2 · pathable 0.5.0->0.6.0 · platformdirs 4.9.2->4.10.0 · prometheus_client 0.24.1->0.25.0 ·
pydantic 2.12.5->2.13.4 · pydantic-settings 2.13.1->2.14.2 (stays via mcp) · Pygments 2.19.2->2.20.0
(stays via pytest) · python-json-logger 4.0.0->4.1.0 · python-multipart 0.0.22->0.0.32 (stays) ·
sse-starlette 3.3.2->3.4.5 · tqdm 4.67.3->4.68.3 · uvicorn 0.41.0->0.49.0 · watchfiles 1.1.1->1.2.0

**Note:** [D] entries are confirmed fastmcp-rooted via pipdeptree; some U/MX entries (rich, typer,
huggingface_hub, openapi-pydantic, jsonref, pyperclip, python-dotenv, websockets) also dissolve unless
an independent root exists. The T1 clean-rebuild re-audit is authoritative.

---

## 13. As-built (v1.0 close, 2026-06-29)

Outcome vs the v0.4 plan:

- **pip-audit 38 -> 0.** All vulnerabilities cleared (v0.4 estimated ~11 residual; actual 0 once
  cryptography / starlette / pytest fences were lifted).
- **T1 keystone confirmed:** `fastmcp` was a pure leaf (`Required-by:` empty); the suite stayed green
  after `pip uninstall fastmcp` before any rebuild. The heavy subtree (authlib, redis, lupa, diskcache,
  pydocket, cyclopts, ...) dissolved as predicted; both no-fix CVEs (lupa, diskcache) evaporated with it.
- **T1b (emergent):** FastAPI 0.138 `include_router` no longer flattens routes into `app.routes`
  (wrapper objects expose neither `.path` nor `.routes`). The 2 ops-mount tests were rewritten to
  functional `TestClient` checks (404 = not mounted) instead of structural introspection. Product
  mounting was never broken -- confirmed by the functional probe and by the other (already-functional)
  HTTP tests staying green.
- **T3b (emergent, not in plan):** starlette 1.x routes its TestClient through `httpx2`. Added as a
  test-only dependency in `requirements.txt` -- declared honestly, no warning suppression.
- **Lock cadence:** `requirements.lock.txt` refreshed per critical tranche (not only at the end), so
  every step is a tracked rollback point.
- **Tranche order as executed:** T1 + T1b (keystone drop + clean rebuild) -> T2 (cryptography 49) ->
  T3 (starlette 1.3.1) -> T3b (httpx2 declared) -> T4 (pytest 9.1.1) -> T5 (ceiling removed, master.md
  reconciled, `--no-ff` merge).
- **Final stack:** fastapi 0.138.2, starlette 1.3.1, cryptography 49.0.0, pytest 9.1.1, mcp 1.28.1,
  httpx 0.28.1 (runtime) + httpx2 2.5.0 (test). Suite 2298 throughout; live-smoke (tool-calling + chat
  on the restarted venv) green.
- **No product code changed.** The only source edit in the entire WP was the T1b test-introspection fix.
- **Open:** D4 (pip-tools / uv) deferred to a post-WP decision, now informed by this refresh's low pain.
