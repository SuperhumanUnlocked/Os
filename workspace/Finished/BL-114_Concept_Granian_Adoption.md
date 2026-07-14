# BL-114 — Granian Server Adoption — Concept  [OUTCOME: NOT ADOPTED — pilot measured, benefit not justified 2026-07-14]

**Version:** v1.0 (CLOSED) · **Date:** 2026-07-14 · **Status: WITHDRAWN after pilot.** S1 pilot ran end-to-end on granian (all live-smokes green), AP-5 A/B measured on Windows/file_service, and the operator decided to revert S1 to uvicorn and NOT proceed fleet-wide. Rationale below (§0-Outcome). The reusable artifacts (canonical-cwd launcher fix, server-agnostic bench + compat-smoke instruments) are kept on master; only the granian server swap is reverted.

## 0. OUTCOME — why BL-114 was withdrawn (read this first)

**Decision:** revert S1 to uvicorn; keep the AP-4z launcher cwd fix + the bench/smoke instruments; do NOT migrate the fleet or the Spark. Archive to `workspace/Finished/`.

**What the pilot proved (all positive):** granian 2.7.9 carries S1's real server layer — 13/13 compat assertions, the full internal governance chain (vLLM/Spark→M²→S5→S1 READ-approval), and the external MCP path (Claude Desktop→S1) all green. The #216 middleware risk did NOT bite. So granian is *technically viable* for this stack. It was not a functional failure.

**Why it was still withdrawn — AP-5 A/B (Windows/file_service, 3 configs × 4 routes × c1/4/8/16, 5 runs/cell median, err=0.000 everywhere):**
- **Latency: a wash.** On the real gated SQLite route (`/ops/sessions/list`) p95 uvicorn vs granian-asyncio: c1 6.3/7.5 · c4 20.3/23.8 · c8 31.3/33.6 · c16 109/101. Granian slightly worse at low c, slightly better at c16 — direction flips, differences ~1-3 ms. Formal regression zone (§3: >10% AND >1ms in ≥3/4 levels) NOT breached, but no advantage either.
- **Loop is irrelevant at this concurrency.** The 50 ms `/sleep` route is near-identical across uvicorn / granian-asyncio / granian-winloop (~60 ms p50, ~68-87 ms p95 for all). asyncio vs winloop shows no material separation at c≤16 → **winloop rejected on Windows** (measured, not assumed). winloop also silently flips `--loop auto` fleet-wide if installed — a cost with no benefit here.
- **HTTP-layer edge not visible at this profile.** The 256 KB `/big` route is equal to c8 and slightly worse for granian at c16 — granian's Rust-transfer strength needs c64+ / larger streams, which this deployment does not run.
- **RSS: +~40 MB per service, constant** (uvicorn ~42-68 MB vs granian ~80-106 MB across all cells). Stable under load (no leak), but **over the operator-set ≤32 MB tolerance (§3)** — the one measured disadvantage.

**Net:** on the real Windows profile (c≤16, small payloads, DB-bound routes) granian is performance-neutral and costs ~40 MB/service. The BL's justification was strategic substrate for a future local-inference stack, not a measured bottleneck; with no measured benefit and an over-budget RSS price, the operator judged the strategic bet not firm enough to pay that cost now. A successful pilot: it bought the answer cheaply before a fleet migration.

**Scope of the measurement (do not over-read):** Windows/file_service only. The **Spark (aarch64, uvloop)** was never migrated or measured — its loop lever (uvloop) is real and untested, so a future Spark-specific evaluation could land differently.

**Reactivation triggers (if BL-114 is ever reopened):** the local-inference stack starts serving (a) large/streaming payloads or (b) genuine c64+ concurrency where the Rust HTTP layer / loop separate; or (c) a Spark-side A/B shows uvloop+granian materially beating uvicorn on aarch64. The bench + compat-smoke instruments (kept on master) make a re-run cheap.

**Reusable outputs kept on master:** `Start_Gepetto_Workbench.ps1` canonical cwd = `D:\Lab` (D-114-CWD, Triangle-ruled, independent of granian); `scripts/bench_granian.py` + `scripts/_bench_app.py` (server-agnostic A/B harness); `scripts/smoke_granian_compat.py` (server-agnostic server-layer smoke); psutil dev-dep. Reverted: S1 `http_adapter.py` back to `uvicorn.run`; `granian` removed from deps.

---

**Version (historical):** v0.6 · Triangle rounds 1+2 integrated. Pilot AP-0..4 executed; AP-5 measured; withdrawn at AP-5 decision. Original concept preserved below for the governance record.

## Premises (read first)
- **AI-for-AI**, precise + actionable. Implementer = Claude Code via Work Orders (§10); chat = PM/reviewer.
- **Migration, not spike.** Install Granian, cut over, repair until clean — that work *is* the test. No consumer fired the σ-Pivot; rationale = operator's local-inference-stack substrate program. Discipline is kept by the fallback rule (§3), staged order, and repair fence (§3).
- **Fallback on visible disadvantage:** *functional* (hard revert) vs *performance regression* (soft, operator+Triangle, against a pre-defined zone §3) vs *late burn-in finding* (§8). Bar = **no visible disadvantage**, not a proven win. Constant higher RSS is an **accepted resource price**, not "no disadvantage" (§3).
- **Reversibility via staging:** one service per cutover commit, committed only when green; **uvicorn kept until burn-in exit (BL-114B)** so `git revert` is real. Pre-merge fallback = drop branch.
- **Operating constraint:** services stay operational; cut over only after green. Golden-Path green per AP.
- **Scope renegotiable** (§8).

**Glossary:** S1 = file_service, S5 = workerbee, M² = governance router. Bet A = Granian-ASGI (this BL). Bet B = RSGI (deferred). Reviewers = ChatGPT + Gemini + DeepSeek.

---

## 1. Context
Migrate the HTTP server uvicorn→**Granian 2.7.9** fleet-wide, reversibly; the migration produces the only externally-open answer (real speedup for our profile). Order: **Windows first**, **file_service (S1)** pilot → its green clears the compat class → Router / S5 / M² (each own step) → **Spark device-agent** (non-transferable arch/loop/signal model → own regression check).

**In scope:** real cutover for all services; A/B perf from one commit for S1 + own Spark A/B; per-service functional smoke; repair fence; burn-in with revert criteria (→ BL-114B); Optimizing gate → IDEA card.

---

## 2. IST — frozen ground truth (BL-114 blast-radius IST, live-verified 2026-07-14; each cutover WO re-verifies live)

**External (Triangle-converged, Granian 2.7.9):**
- **Wheels:** cp314 manylinux_2_28 aarch64 + musllinux_1_1 aarch64 + win_amd64 on PyPI. **Spark PROVEN (Gate W, 2026-07-14):** `granian-2.7.9-cp314-cp314-manylinux_2_28_aarch64.whl` resolved via `uv sync --no-build --no-cache` on aarch64 / CPython 3.14.6 / glibc 2.39 — published wheel, zero source builds, zero cache reuse. **Windows win_amd64 still pending** the AP-2 mini-gate (not transferable from Spark).
- **Windows multi-worker:** capped to 1 under standard CPython (`common.py` win32→workers=1) — an intra-process vertical-scaling limit; unrelated to cross-process/machine or async in-process concurrency. Our services are one worker each → KNOWN CONSTRAINT, not a blocker.
- **Granian process model (AP-2/3 finding):** the worker is spawned via a Rust supervisor (multiprocessing) — killing the launcher PID does NOT reap the worker (it holds the port + an mmapped `.pyd`). All teardown (bench, smokes, any ops) must **tree-kill** (psutil `children(recursive=True)` or `taskkill /F /T`). Granian brings its **own exit code** on graceful shutdown (NOT uvicorn's Windows `3`, NOT `0`) — the invariant is *lifespan-shutdown ran + terminated without hang*, not a magic integer.
- **asyncio persists** in both ASGI/RSGI on 3.14; `--task-impl rust` → asyncio on Py≥3.12 (dead axis). Granian replaces uvicorn + HTTP/socket I/O only.
- **Granian import-resolution cwd trap (AP-4x/4z, PROVEN + FIXED):** the normal server resolves the dotted `module:app` target via `os.path.realpath` **relative to the process cwd**, then climbs the `__init__.py` chain. From `cwd=D:\Lab\Gepetto` (a package dir) it doubles the leading package (`Gepetto.Gepetto.EC...`) → worker import crash; from `cwd=D:\Lab` (parent, no `__init__.py`) it resolves correctly. `working_dir=` does NOT fix it (granian never `os.chdir`s). uvicorn was immune (single-process, no string re-import). Fix landed in AP-4z: launcher runs the 4 python services from `$PythonPathParent` (`D:\Lab`); AP-6a/b/c inherit the correct cwd. Caddy stays isolated on `$CaddyDir` (its own cwd-relative Caddyfile contract).
- **`auto` loop order (Granian 2.7.9, ChatGPT-cited source `_loops.py`): `rloop → uvloop → winloop → asyncio`, availability-based.** Operative consequence: **rloop is not installed** → cannot be auto-selected regardless of order. **Gate W measured (2026-07-14): `auto` → `uvloop.Loop`; importable uvloop=True, rloop=False, winloop=False.** → Spark prod pins `GEPETTO_LOOP=uvloop` (asyncio fallback), no surprise case; BL-111 #715 guard stays relevant (uvloop actually runs).
- **Graceful shutdown + client-disconnect:** historical issues RESOLVED (PRs #520/#524, Mar 2025).
- **ASGI/FastAPI compat:** PROVISIONAL — middleware `AssertionError` #216 historical (1.1.0/FastAPI 0.109.2/2024); the biggest technical risk → recurrence not fixable within the fence = hard fallback → S1 is the fleet's fail-fast.
- **RSS:** Rust/Tokio carry a roughly constant higher base RSS vs uvicorn; this figure is **external, not measured on our process model** → AP-5 measures it; treated as accepted resource price (§3), never redefined as "no disadvantage".
- **Perf for our profile:** UNPROVEN.

**Loop policy:** `auto` ONLY in discovery probes (Gate W). **All comparison benchmarks + production-near smokes use an explicit, identical loop.** Prod pins the measured winner: Windows `--loop asyncio` (uvloop is POSIX-only; winloop = Optimizing); Spark `--loop $GEPETTO_LOOP`, `GEPETTO_LOOP=uvloop` w/ asyncio fallback. **BL-111 guard stays in the app lifespan**, active before any uvloop measurement — NOT moved into Granian's registry.

**Spark loop is a two-layer contract (Blocker 2):** the systemd unit sets `Environment=GEPETTO_LOOP=auto` **and** `EnvironmentFile=-.../config/agent.env`; the file **overrides** the unit default, and bootstrap seeds `agent.env` with `GEPETTO_LOOP=auto` (not overwritten on re-bootstrap). → Changing only the template does NOT make an existing agent explicit. AP-7 must migrate the *value* (rule in §3) and change the bootstrap seed in `deploy/ops.py`. **uvloop is currently a hidden transitive of `uvicorn[standard]`** — retiring uvicorn would remove it and break `--loop uvloop`. → World-2 needs `uvloop==0.22.1` as a **direct** dep.

**Internal swap surface:**
- **file_service (S1) — pilot.** `EC/file_service/adapters/http_adapter.py`: `uvicorn.run(app,...)` @ **:262** passes the app object → normal Granian wants `module:app`; module exports global `app` → target `Gepetto.EC.file_service.adapters.http_adapter:app`. Middleware @ **:107**(IP-allowlist)+**:132**(request-id); lifespan @ **:61**; `create_test_app()` @ **:185-232**.
- **Cross-service reality (VERIFIED):** **S5 (workerbee) is S1's caller**, not Router — `workerbee/{tool_executor,approval_polling,preflight}.py` hit `{s1_base_url}/ops/...` + `/health`. Real governed chain: `Caddy → M² → S5 → S1`. Router lives in the LLM-runtime path.
- **Router / S5 / M².** Router prod uvicorn CLI in `Start_Gepetto_Workbench.ps1` @ **:373**+**:483**; Router dev-reload `EC/router/service.py:317` (`reload=True`); `M2/service.py` uvicorn.run @ **:914**; `EC/workerbee/http_adapter.py` @ **:297** (S5 runs a **long worker operation in the HTTP handler** — distinct shutdown profile, NOT proven by an S1 smoke); CORS router **:265**.
- **Device runtime reality (BL-029, verified at Gate W):** the Spark has **NO git repo** — only pushed bundle artifacts. Editable source lives ONLY on Windows (`D:\Lab`); on-device paths are `/home/gepetto/.gepetto-deploy/bundle/agent/` (bundle, non-tracked) + `/opt/gepetto/device-agent/current/` (live release, read-only). → **AP-7 file edits happen on Windows-CC**; only the live-deploy smoke runs on the device. Any on-device WO must NOT assume a checkout (`git rev-parse` fails there).
- **Spark device-agent.** systemd template ExecStart uvicorn `--loop $GEPETTO_LOOP` @ **:16**, `Environment=GEPETTO_LOOP=auto` @ **:13**; `deploy/ops.py:214-215` seeds `agent.env`; `loop_guard.py:27-28`; `main.py:68` `assert_loop_safe(get_running_loop())` (works under Granian); `:62` lifespan, `:81` CORS.
- **Deps (root is `pyproject.toml`, NOT `Gepetto/pyproject.toml`).** W1 `pyproject.toml:7` + W2 `device_agents/pyproject.toml:7` `uvicorn[standard]`. Legacy `requirements.lock.txt:68`, `router/requirements.txt:6` uvicorn pins — status decided **once in AP-3** (§6), not per WO.
- **Tests:** `device_agents/tests/test_binding.py:100,101,104` (uvicorn+`$GEPETTO_LOOP` ExecStart shape); `test_loop_guard.py`; `test_deployed_launch.py:13,30`.
- **Test-suite start method:** verified + documented in AP-3 (TestClient vs real subprocess → determines how representative the suite is for Granian-ASGI; recorded in §9).
- **Untouched:** MCP `mcp_adapter.py:865` `mcp.run()` (separate process); Caddy (proxy; TLS terminates here).

---

## 3. Design

**Launch form (closed).** Normal Granian server, canonical `module:app`; **embed (app-object) server forbidden** (experimental). Explicit prod flags: `--interface asgi`, `--http 1` (Granian HTTP default is `auto`), `--workers 1`, explicit `--loop`.

**Migration approach.** Per service on branch: uvicorn launch → Granian `module:app`; repair within fence; Golden-Path + smokes green; commit. uvicorn kept until BL-114B.

**Fallback rule.**
- **Functional → hard fallback.** Doesn't run cleanly + not fixable within the fence → abort cutover; `git revert` (or drop branch); stays on uvicorn.
- **Performance regression → soft (operator+Triangle, §3 zone).**
- **Late burn-in finding.** A Granian-caused crash/timeout/wrong-answer in burn-in gets **exactly one repair-AP within the fence**; needs a forbidden change or stays red → revert that service.

**Repair fence.** *Allowed:* launcher/server config; Granian-specific logging; tests/smokes; necessary proxy/scope config; **purely mechanical lifespan adjustments with no semantic change — each requires a one-line code comment justifying why it is mechanical** (prevents a `sleep(0)`-style race-fix slipping through as "mechanical"). *Forbidden (→ hard fallback or own BL):* governance-semantic changes; reordering middleware responsibilities; request/response contract changes; Granian-only app abstractions; server-dependent domain paths; experimental Granian APIs.

**Regression zone + bench methodology (fixed now; operator confirms/overrides at approval, before AP-3).**
- Methodology (identical both sides except server, forced-constant in the harness + commented): warm-up discarded; ≥**5 full runs/cell**, decision on the **median**; fixed request count/cell; **randomized uvicorn↔Granian order**; explicit identical loop; `--workers 1`; `--interface asgi`; logging level pinned; capture error/timeout rate, p50+p95, CPU over the whole process tree, **RSS over parent+worker**.
- Routes: health · small-JSON · **real access route hitting `access.db` (SQLite)** — the decisive one.
- Concurrency: c1/2/4/8.
- **Latency regression (default):** Granian p95 on the SQLite route worse in **≥3 of 4 concurrency levels AND relative >10% AND absolute >1 ms**.
- **Errors:** any higher error/timeout rate = regression. **CPU:** >10% higher per completed request = soft decision.
- **RSS:** a roughly constant higher steady-state RSS = **accepted resource price** (default tolerance **≤32 MB/service**, operator-set), reported separately — NOT "no disadvantage". **Monotone RSS growth under sustained load = functional/resource failure** (hard).

**Staged order.** S1 pilot clears compat for Router/S5/M²; Spark own cutover + own uvicorn-vs-Granian A/B.

**Config-axis table:**

| Axis | Granian | For us |
|---|---|---|
| Loop | extras only; `auto`=`rloop→uvloop→winloop→asyncio` | Discovery `auto`+logged; **prod explicit**; rloop **not installed**. |
| Task-impl | rust→asyncio on ≥3.12 | Dead. |
| Threads | ASGI baseline ≈1 runtime+1 blocking/worker | Baseline at migration; forced-constant in bench; Optimizing. |
| Interface | asgi/rsgi/wsgi | Fix asgi. |
| HTTP | default `auto` | Fix `--http 1`; HTTP/2 = Optimizing. |
| Workers | flags | Fix 1/service. |
| TLS | server-side | N/A (Caddy). |
| Reload | `granian[reload]` extra | Router-dev only; **dev-dependency-group, NOT main deps** (keeps `watchfiles`/Rust FS-watcher out of prod/containers). |
| Logging | access log | Keep sink; no multi-process file rotation. |

**Router dev-reload (operator ruling).** Primary Granian via `granian[reload]==2.7.9` in the **dev dependency-group**; a **startup attribution marker** ("Router dev-reload via Granian 2.7.9 [reload]") makes a reload problem attributable; **uvicorn is the conscious fallback** (kept dep) — flip back or fix. Marker = one startup log line, not a global error-handler change (fence).

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| Migration, not spike | Installing+repairing *is* the test. |
| Three-tier fallback (functional/perf/late-burn-in) | Keeps `git revert` real across the whole lifecycle. |
| A/B from ONE commit + synced env, randomized (AP-5) | uvicorn baseline on old commit vs Granian on new = invalid; uvicorn kept → both run from the same state. `auto` never in comparison. |
| Spark loop = value-migration + direct uvloop dep + seed change | Template-only change leaves existing `agent.env=auto` winning; uvloop must not be a hidden uvicorn transitive. |
| rloop not installed; test `auto`+logged; prod explicit | Sidesteps order entirely; measure real choice; pin to avoid drift. |
| Guard stays app-lifespan | No server coupling; already works under Granian. |
| Launch form `module:app`; embed forbidden | Embed experimental; S1 exports global `app`. |
| Explicit `--http 1`/`--interface asgi`/`--workers 1` | Granian HTTP default is `auto`. |
| `granian==2.7.9` hard pin; `[reload]` dev-group only | Repair rests on one version; reload extra must not enter prod deps. |
| Thresholds filled now (Triangle defaults), operator confirms pre-AP-3 | No fitting the bar to the result; RSS = accepted price, not "no disadvantage". |
| Repair fence + mechanical-change comments | Bounds effort; forbidden need → hard fallback/own BL. |
| AP-6 split Router/S5/M² | Per-service revert; S5 long-handler shutdown unproven by S1. |
| Spark own A/B (Variant A) | Windows evidence doesn't transfer. |
| AP-Opt → IDEA card; burn-in → **BL-114B** | "Green" ≠ tuning need; uvicorn retirement must be a visible follow-up, not a buried dep. |
| Cross-service smoke = S5→S1 (verified) | Router→S1 was fictional; testing a non-path = false safety. |
| Bet B (RSGI) deferred | No FastAPI adapter. |
| **D-114-CWD (Triangle-ruled):** python services launch from repo root `D:\Lab`, not the package dir; Caddy stays on `$CaddyDir` | Granian resolves the dotted target cwd-relative (§2); `D:\Lab` is the canonical import root (BL-109); mixed cwds across services not allowed. Own commit (AP-4z), independent of granian — valid even if S1 reverts to uvicorn. |

---

## 5. Affected Files (staged; committed per service when green; root = `pyproject.toml`)

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| `pyproject.toml` | Gepetto | main deps: `granian==2.7.9` (bare); dev-group: `granian[reload]==2.7.9`; keep `uvicorn[standard]` until BL-114B | ~4 |
| `Gepetto/EC/file_service/adapters/http_adapter.py` | Gepetto | `uvicorn.run(app,...)`→Granian `module:app` (pilot) | ~15 |
| `Gepetto/EC/router/service.py` | Gepetto | prod + dev-reload → Granian; attribution marker | ~12 |
| `Gepetto/M2/service.py`, `Gepetto/EC/workerbee/http_adapter.py` | Gepetto | cut over (own APs) | ~10 ea |
| `Start_Gepetto_Workbench.ps1` | Gepetto | Router prod launch → Granian (`:373`,`:483`) | ~6 |
| `device_agents/deploy/templates/gepetto-device-agent.service.template` | Gepetto | ExecStart uvicorn→Granian; explicit `--loop $GEPETTO_LOOP` | ~4 |
| `Gepetto/EC/device_agents/deploy/ops.py` | Gepetto | bootstrap seed `GEPETTO_LOOP=auto`→explicit; value-migration of existing `agent.env` (§3 rule) | ~10 |
| `Gepetto/EC/device_agents/pyproject.toml` | Gepetto | `granian==2.7.9` + `uvloop==0.22.1` (direct) | ~2 |
| `device_agents/tests/test_binding.py` (+ loop_guard/deployed_launch) | Gepetto | rewrite to Granian ExecStart shape | ~20 |
| `requirements.lock.txt` / `router/requirements.txt` | Gepetto | AP-3 one-time decision (§6) | — |
| `scripts/bench_granian.py`, `scripts/smoke_granian_compat.py` | Gepetto | server-agnostic bench (forced-constant) + extended smoke | ~220 |

---

## 6. Work Packages

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-114-granian` from `master` | — |
| **AP-1** | Gate W (Spark) | Disposable worktree + temp `UV_PROJECT_ENVIRONMENT` + empty cache: `uv add "granian==2.7.9" --no-sync`; `uv sync --locked --no-build --no-cache -v`; log `uv pip show granian` + `uv tree` + wheel-tag/python/arch/glibc; start minimal ASGI `--loop auto`; log `type(get_running_loop())` + importable candidates; delete env. rloop NOT installed. | — |
| **AP-2** | Windows mini-gate | Windows box, disposable: install the real prod artifact `granian==2.7.9`, start dummy ASGI ~5 s, confirm no DLL/CRT fault, revert. (Does NOT cover #216 — S1/AP-4 is the fail-fast; deliberate.) | — |
| **AP-3a** ✓ | Bench harness | `scripts/bench_granian.py` — server-agnostic, forced-constant, tree-kill teardown; validated vs uvicorn (no frozen baseline). psutil added to dev-group. Routes: /health, /openapi.json, /ops/sessions/list (access.db, gated via internal_0). | `test(bl-114): bench harness + psutil dev-dep` DONE |
| **AP-3b** ✓ | Compat smoke + audits | `scripts/smoke_granian_compat.py` — server-agnostic extended smoke (13 assertions), imports bench helpers, tree-kill; 13/13 PASS vs uvicorn. Suite-start audit + legacy-dep verdict done (see §9). | `test(bl-114): compat smoke + suite-start audit` DONE |
| **AP-4** ✓ | Pilot cutover + compat | S1 → Granian `module:app` (`feat(access): bl-114 migrate file_service to granian`). Breakouts: **4x** localized the `Gepetto.Gepetto` cwd trap (read-only diagnosis), **4y** CWD compat gate (all 4 services clean under `D:\Lab`, DB paths identical), **4z** launcher cwd fix (`fix(launcher): launch python services from repo root`). Live-smokes ALL GREEN: MCP-adapter restart, launcher→granian boot, internal worker path (vLLM/Spark→M²→S5→S1 READ-approval), external MCP path (Claude Desktop `external_1`→S1). **Pilot CONFIRMED: granian carries S1's real server layer.** | DONE |
| **AP-5** | Pilot A/B + decision | From the **same commit + synced env**, run bench randomized uvicorn↔Granian (both installed); apply §3 zone; decision template (per-route p50/p95/CPU/RSS + harness comment + keep/no/later-with-deadline). Proceed / hard-fallback / soft-decision. | — |
| **AP-6a/b/c** | Router / S5 / M² | Per service: own cutover + own launch-smoke (startup/lifespan/shutdown, child-process end, port release, one real request); S5 smoke exercises long-handler + in-flight shutdown; Golden-Path green. | `feat(<scope>): bl-114 migrate <svc> to granian` (×3) |
| **AP-7** | Spark device-agent | Template + `granian`+`uvloop` direct deps; **value-migrate `agent.env` GEPETTO_LOOP** (missing→uvloop; auto→uvloop post-Gate-W; uvloop→keep; asyncio→keep as operator fallback; other→HARD STOP) + **seed change in `ops.py`**; rewrite `test_binding.py`; **own Spark uvicorn-vs-Granian A/B**; live-deploy smoke on spark-509a (loop class + graceful shutdown). | `feat(agent): bl-114 migrate device-agent to granian` |
| **AP-8** | Findings collector | This-BL-caused / already-touched-file finds only. | `chore: bl-114 findings` |
| **AP-Opt** | Optimizing gate → IDEA card | **Precondition:** every service running under Granian after AP-7 (incl. any reverts) is stable, no open Granian-related issue. Then create an **IDEA card** seeded with §3 axes + measured loop/bench results + triggers (winloop, uvloop-vs-asyncio final, HTTP/2, threads). READY only on observed potential. | (spawns IDEA card) |
| **AP-N** | Docs + Merge + cards | master.md + BL-114 card corrected (model + loop mechanics + outcome); **create BL-114B (Granian Burn-in Exit & Uvicorn Retirement)**; `--no-ff` merge + tag. uvicorn stays until BL-114B closes. | `docs: bl-114 granian migration complete` |

**AP-1 detail:** disposable env is load-bearing — `git checkout` won't remove Granian from a synced env, and `--no-build` may reuse a cached local build; throwaway `UV_PROJECT_ENVIRONMENT` + `--no-cache` proves a *published* wheel resolved. No product change → no commit.
**AP-Opt = gate-to-IDEA-card, not inline tuning** (ceiling rule).

---

## 7. Testing
**Golden-Path suite** (per-AP gate): `cd D:\Lab; uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto` (Admin; baseline 3070+1).
**Extended compat-smoke (AP-4):** allowlist 200/403; request-id; `request.client` non-null; lifespan up/down; exception projection; request-body handling; larger response; client-disconnect (if reproducible); in-flight request during shutdown; child-process termination; port free after stop; correct exit code.
**Cross-service smoke (AP-4):** the compat smoke's gated `/ops/sessions/list` call (header `X-Access-Client-Id: internal_0`) reproduces **S5's request contract** against granian-S1 — that is the automated S5→S1 coverage (no S5 process spun up in the WO). The **full real chain `Caddy→M²→S5→S1` governed call is an operator live-smoke** (operator ruling 2026-07-14), documented, not automated.
**A/B bench (AP-5 S1, AP-7 Spark):** §3 methodology + zone; harness forces Granian config to uvicorn equivalents (commented). **Smoke gap found by pilot (AP-4x):** the compat smoke launched granian via the CLI and missed the `-m` module-entrypoint + spawn path where the cwd trap lived — the smoke/harness must exercise the **real `-m` live-start form** (as the launcher uses), not only CLI, or AP-6a/b/c re-discover spawn-class faults only at live-smoke.
**Spark live-smoke (AP-7):** deploy spark-509a; `/info` + governed call; loop class; graceful shutdown.
**Burn-in (→ BL-114B gate):** 20 clean start/stop cycles/service; ≥10 representative real requests/service; S5 additional in-flight-shutdown attempts; **≥1 multi-day sustained run** of a representative service under Golden-Path background traffic; no child-process/port leaks; no Granian-caused exceptions/lifecycle warnings; no rising RSS trend. (Numbers operator-confirmable at approval.)
**Manual:** Mirko runs Gate-W + mini-gate + Spark smoke on the boxes; bench/compat on ProArt.

---

## 8. Deferred (renegotiable; reopen trigger each)
- **BL-114B — Granian Burn-in Exit & Uvicorn Retirement** (real card, created at AP-N): on burn-in pass (§7), retire `uvicorn[standard]`, loosen pin `~=2.7.9`. Trigger: fleet cutover complete. Keeps uvicorn from lingering as an invisible dep.
- **Granian tuning** (winloop, loop final, HTTP/2, threads) — Trigger: AP-Opt IDEA card → READY on observed potential.
- **Bet B (RSGI)** — Trigger: measured material ASGI-protocol overhead.
- **Permanent live-server test suite** — lift `smoke_granian_compat.py` into an opt-in pytest marker (`-m liveserver`, NOT in the blocking Golden-Path gate — a real server per gate-run risks port/leak instability) that runs server-agnostic (uvicorn + granian), giving the server layer durable regression cover (the Golden-Path suite is in-process TestClient → covers none of it). Trigger: pilot proceeds (AP-5). Owner: BL-114B / AP-Opt. Rationale: don't cement a live-server test rig before the pilot confirms the migration stays (σ-Pivot).

---

## 9. Handoff (cold-start contract)
- **Status:** v0.4, Triangle rounds 1+2 integrated, APPROVED + persisted 2026-07-14. Blocker for AP-1: none.
- **Decided (do not reopen):** §4. Most likely misread: (1) migration not spike; (2) bar = no visible disadvantage; (3) rloop **not installed**; (4) guard **app-lifespan**; (5) `[reload]` **dev-group only**; (6) A/B from **one commit**, `auto` never in comparison; (7) cross-service path is **S5→S1**, not Router.
- **Frozen (do not re-scan):** §2 (incl. verified S5→S1 caller + Spark two-layer loop contract). Cutover WOs re-verify live.
- **Open — close at approval, before AP-3:** confirm/override the §3 defaults (SQLite-p95 zone; ≤32 MB RSS price; burn-in numbers). Document suite start method (AP-3). Spark prod-loop call if Gate W surprises (AP-7).
- **Next:** AP-0/1/2/3a/3b DONE → **AP-4 pilot cutover** → AP-5 A/B.
- **Suite-start method (AP-3b audit — load-bearing):** Golden-Path runs services **in-process via Starlette `TestClient`** — no socket, no server binary, no loop/signal/process model. So a green suite proves the ASGI app is **server-independent-correct** (why "ASGI-drop-in" holds) but **⇏ granian-HTTP-compat**. The subprocess smokes (AP-3b/AP-4) are the ONLY evidence for the server layer — do not read a green suite as "granian works".
- **Legacy deps (AP-3b verdict):** World-1 `requirements.lock.txt` + `router/requirements.txt` = **non-authoritative** (no consumer; setup.ps1 uses `uv sync --locked`) → delete each whole file in **AP-8**. **World-2 `device_agents/requirements*.txt` are STILL LIVE** (Spark build.py/activate.sh, BL-111) — do NOT fold into the AP-8 World-1 cleanup.
- **Sequencing:** AP-1/2 parallel to AP-3; AP-5 A/B from post-AP-4 commit; AP-5 decision gates AP-6a/b/c; AP-7 after Windows fleet; AP-Opt only if all-Granian stable. Per-AP Golden-Path gate; Mirko runs git/pytest/bench/smoke/deploy.
- **Baseline:** 3070+1 (post-BL-111); cut `feature/bl-114-granian`.
- **Reference:** this concept; master.md §Current-Status; BacklogMaster BL-114 (+ new BL-114B); cross-links BL-113, BL-085.

---

## 10. Work Orders (chat → Claude Code)
- **AP-1** — impl WO (disposable Spark probe; loop-class log; delete env; no commit).
- **AP-2** — impl WO (Windows disposable mini-gate; no commit).
- **AP-3** — impl WO (server-agnostic bench + extended smoke; validate vs uvicorn, no frozen baseline; suite-audit; legacy-dep decision).
- **AP-4** — impl WO (S1 cutover `module:app` + fence repair + extended/S5→S1 smoke). IST-first; embed forbidden.
- **AP-6a/b/c** — impl WO per service (own smoke; S5 long-handler + in-flight shutdown).
- **AP-7** — impl WO (device-agent: template, direct deps, agent.env value-migration + ops.py seed, test rewrite, Spark A/B). IST-first on template + agent.env two-layer contract + loop_guard.
- AP-0/5/8/Opt/N = chat/git/docs directly, no WO.
- Each WO ≤ 5 KiB, self-contained, ready-to-run git block (Mirko commits; WO never commits).
