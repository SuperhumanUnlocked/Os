# BL-111 — Spark (World-2) Interpreter Bump to 3.14.6 + full uv Migration — Concept

**Version:** v1.1 (**CLOSED 2026-07-14** — executed, live on spark-509a as agent 1.0.2 / Python 3.14.6 / uv; tag `bl-111-spark-interpreter-uv`) · Triangle-approved & persisted 2026-07-13 · supersedes review drafts v0.1–v0.4

> Executed & closed 2026-07-14 (AP-0…AP-6 all green; live-smoke on spark-509a passed); archived to `Finished/` as the governance record. Superseded BacklogMaster BL-111 card D2/Goal/Acceptance (the "3.13, both devices" framing was void). **Changelogs** at the end of §4; outcome in master.md Last-Completed.

## Premises (read first)
- **AI-for-AI.** Written by AI for AI (implementer = Claude Code). Token-efficient, extremely precise, every claim actionable/verifiable.
- **Delegation model.** Chat = PM/architect/reviewer; implementation APs delegated to Claude Code via Work Orders (§10). Chat authors WO, reviews returned diff, gates commit. Mirko commits.
- **Artifact lifecycle.** Editable chat artifact until final Triangle approval, then persisted to `workspace/`. WOs are chat-only.
- **Cold-start contract.** A zero-memory chat implements from this doc alone. Frozen IST §2; closed decisions §4; resume state §9. AP-local live verification still required where it guards correctness (exact uv 0.11.28 flag syntax, `UV_PROJECT_ENVIRONMENT` behavior, systemd ExecStart shape).
- **Operating constraints.** The Spark device-agent **may be down** during a deploy cycle (activate.sh stops→swaps→health-gates→rolls back). No dual-source/bridge code. Commit gate holds: full suite green per AP. World-1 (Windows) production is untouched by this BL and stays green throughout.
- **Single-system dev-lab (operator scoping, 2026-07-13).** This is a solo development lab, not a multi-user production fleet. We verify only where BL-111 makes it necessary (the `uv sync` go/no-go and the debug bar); the rest is left to reveal itself in operation. The **residual uvloop-on-3.14.6 non-debug risk is operator-accepted** because the blast radius is one agent and recovery is trivial: a one-line loop flip (`GEPETTO_LOOP=asyncio` + restart, D5) or a previous-bundle redeploy — no further damage possible. **No extended canary** (no multi-hour window, no start/stop cycle count, no upstream reproducer). A cold-start chat must NOT re-introduce production-grade canary ceremony here — its absence is a deliberate, documented decision, not an omission.
- **Scope is renegotiable.** §8 deferrals reopen on new info.
- **Dependency direction.** This BL *sets up* BL-036 (deterministic cross-device installs): the full uv migration here is the foundation BL-036 consumes (D3). Decided here: World-2 interpreter + dep mechanism. Consumed elsewhere: BL-036, BL-114 (Granian loop data).

**Glossary:** World-1 = main Gepetto on Windows (ProArt, control host). World-2 = Spark device-agent (`spark-509a`, 192.168.50.151, aarch64/Linux). Loop = asyncio event loop; uvloop = optional libuv drop-in loop (POSIX-only). uv = the Rust package/interpreter tool (≠ uvloop). Reviewers = ChatGPT + Gemini/DeepSeek.

---

## 1. Context
World-1 (Windows) is on Python **3.14.6** under uv, green (BL-109/110). World-2 (Spark device-agent) still runs a pip/venv install on Python **3.12.3** — two minors behind, interpreter undeclared, dep-management diverged. BL-111 bumps World-2 to **exactly 3.14.6** (interpreter parity) and migrates its device-agent pip → uv (`pyproject.toml` + `uv.lock`, `uv sync --locked`), mirroring BL-109. Closes the toolchain sweep's Spark-side gap, retires the never-tested first-aarch64-`uv sync` risk from BL-109, and lays the deterministic-install foundation BL-036 needs.

The card goal ("bump both devices to 3.13") is void: World-1 needs no bump (regression); 3.13 was only an uvloop-crash dodge that fresh research (§2.6) makes unnecessary.

**In scope:** World-2 device-agent interpreter 3.12.3→3.14.6 (exact pin); pip→uv migration incl. the UV_BIN deploy wiring; interim uvloop retention with a correct debug-guard + one-line asyncio fallback; interpreter/uv declaration in the target contract; first real aarch64 `uv sync` verification via a slimmed live smoke on spark-509a (dev-lab scope).

---

## 2. IST — frozen ground truth (live-verified 2026-07-13; do not re-scan)

**2.1 World-1 (Windows) — do NOT touch.** `pyproject.toml requires-python=">=3.14,<3.15"`; `.python-version=3.14.6`; `[tool.uv] required-version="==0.11.28"`, `package=false`. Live 3.14.6, suite 3066+1 green. uvloop win32-excluded (`uv.lock:705` marker `… and sys_platform != 'win32'`); uvloop cannot run on Windows (POSIX-only). ⇒ no interpreter *and* no loop move available on World-1.

**2.2 World-2 (Spark) live state — ssh to spark-509a 2026-07-13:**
- venv interpreter `/opt/gepetto/device-agent/current/venv/bin/python --version` → **Python 3.12.3**; system `python3`=`/usr/bin/python3`→3.12.3.
- `.../venv/bin/python -c "import uvloop; print(uvloop.__version__)"` → **0.22.1** (loaded live).
- `pip freeze` == `requirements.lock.txt` exactly (fastapi 0.139.0, uvicorn 0.51.0, starlette 1.3.1, pydantic 2.13.4, uvloop 0.22.1, …). Lock header: "resolved on linux/aarch64, Python 3.12.3, 2026-07-11". Dep floors already at BL-110 level.
- `systemctl cat` → `ExecStart=…/current/venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000` — **no `--loop`, no `--reload`**. `systemctl show -p Environment` → **no `PYTHONASYNCIODEBUG`** (debug off by default; nothing enforces it).
- `/info` → `agent_version 1.0.1`, `release_id agent-1.0.1_profiles-2026.07.11.5`, `client_id internal_2`, `device_id spark-509a-d001`.
- **uv present + functional:** `~/.local/bin/uv --version` → `uv 0.11.28 (aarch64-unknown-linux-gnu)` (Jul 7). **Not on non-login-ssh PATH.** Agent deploy path doesn't use it.

**2.3 World-2 deploy machinery (repo, file:line):**
- `deploy/remote/activate.sh` Step 5: `"$PYTHON_BIN" -m venv "$STAGED_AGENT/venv"` then `"$STAGED_AGENT/venv/bin/pip" install -r "$STAGED_AGENT/requirements.lock.txt"`. Injectables today = **only** `SYSTEMCTL_CMD`, `PYTHON_BIN`, `HEALTH_TIMEOUT` (no uv). Args parsed = `--bundle/--agent-root/--profiles-root/--release-id/--bundle-id/--service/--port`. venv at `$STAGED_AGENT/venv`. Deploy-lock, idempotency short-circuit, verify, stage, atomic dual-symlink flip, health-gated activation + rollback MUST be preserved. No hardcoded `/venv/` outside Step 5; venv is not in the bundle manifest (created after staging).
- `deploy/ops.py`: `_activate_remote_cmd(bundle_name, layout, agent, release_id, bundle_id)` (ops.py:93) assembles the `bash activate.sh …` invocation — **no uv path passed**. `_push_and_activate(…)` calls it. `bootstrap()` (ops.py) is the ONLY unit installer (Step 4, ops.py:209: `render_unit` → `_provision_file` → `/etc/systemd/system/…` with `extra_after="sudo systemctl daemon-reload && sudo systemctl enable …"`). The regular `deploy` path never re-renders the unit — it stages + flips `current`. ⇒ **a template change reaches the live device only via an explicit on-device unit update** (verified today).
- `deploy/binding.py`: `Binding` dataclass + `load_binding()`; `_MANDATORY=("target_type","host","ssh_user","client_id","agent_id","device_id","device_name")`; service_user/group default to ssh_user. Device-specific values live in `deployment_targets.local.yaml` (gitignored, present on ProArt); `deployment_targets.local.yaml.template` (committed) documents the schema. Class-level facts live in `targets/<type>/manifest.yaml`.
- `deploy/build.py`: bundle `agent/` ships `app/` + `requirements.txt` + `requirements.lock.txt`; no pyproject/uv.lock/interpreter.
- `deploy/templates/…service.template` + `deploy/unit.py`: `ExecStart={agent_root}/current/venv/bin/uvicorn …`.
- `targets/dgx_spark/manifest.yaml`: `platform:linux`, `arch:aarch64`, layout roots `/opt/gepetto/device-agent` + `/opt/gepetto/profiles`; prerequisites for docker/ollama/secrets — **no Python + no uv key**.
- `app/main.py`: FastAPI; **no** `uvicorn.run(loop=…)` (loop chosen at ExecStart). Lifespan `@asynccontextmanager async def … yield` **IS an async generator** (contextlib), entered/closed deterministically by the ASGI server (not the GC-early-break pattern of #715). Framework/deps may create other async generators. ⇒ safety rests on excluding the debug path + testing shutdown, NOT on "no async generators".
- `app/__init__.py __version__="1.0.1"` (agent-version SoT; consumed by build to pair bundles).

**2.4 uv.lock scope (BL-109):** root `uv.lock` is universal (carries cp314 aarch64 wheels) — but the device-agent has its **own** dep set + lock; it needs its **own** `pyproject.toml`+`uv.lock`+`.python-version`, generated with plain `uv lock` (universal/cross-platform by default in uv 0.11.28 — there is **no** `--universal` flag on `uv lock`; `--universal` belongs to `uv pip compile`). Verify the resulting lock carries linux-aarch64 wheels (AP-1 confirmed: all compiled deps ship cp314 manylinux+musllinux aarch64 wheels, zero sdist-only).

**2.5 AP-local IST still required (NOT verified here):** `deploy/remote/bundle_verify.py` (asserts on `requirements*` file list?); tests pinning bundle contents / render_unit (`test_build.py`, `test_deploy_ops.py`, `test_platform_linux.py`, `test_binding.py`); exact uv 0.11.28 flag syntax (`--universal`, `--no-build`, `--no-cache`, `--python`, `--managed-python`) + `UV_PROJECT_ENVIRONMENT`/`UV_CACHE_DIR` behavior. Verify live in the owning AP before editing.

**2.6 Research verdict (3 briefs, operator-run 2026-07-13 — facts settled; verdict is a risk call):**
- uvloop crash (GitHub #715, 2026-01-14): async-generator finalization under uvloop on Python 3.14 → `traceback.walk_stack` hits a non-frame object → AttributeError/segfault. **The forbidden state is `loop.get_debug() is True`** (`PYTHONASYNCIODEBUG` set to any non-empty value / `uvloop.run(debug=True)` / `loop.set_debug(True)`). **Unfixed** in any release (latest uvloop 0.22.1; fix PR #716 open/unmerged). cp314 aarch64 wheels exist (build ≠ crash-free).
- No primary source clears Linux aarch64 in non-debug (nor documents a non-debug crash there). ⇒ 3.14.6+uvloop non-debug is an **operator-accepted risk**, mitigated by full debug-exclusion + the local Spark smoke + the asyncio fallback (D2/D4/D5).
- CPython GC: incremental GC (3.14.0–3.14.4) → 2.7–5× RSS → **reverted in 3.14.5** (2026-05-10), stays reverted through **3.14.6** (2026-06-10) and the 3.14/3.15 lifecycle. ⇒ 3.14.6 GC-safe; 3.14.0–3.14.4 NOT (→ exact pin).

---

## 3. Design

**Target = exactly CPython 3.14.6, full uv migration.** Device-agent gets its own `pyproject.toml` (`requires-python=">=3.14,<3.15"`, the 6 direct deps, `[tool.uv] required-version="==0.11.28"`, `package=false`), its own `uv.lock` (plain **`uv lock`** — universal by default; §2.4), and its own **`.python-version=3.14.6`** (exact pin; `requires-python` alone admits 3.14.7+). Bundle ships pyproject + uv.lock + .python-version instead of requirements*.

**Three-layer interpreter contract (the D7 split):**
- **Host prerequisite:** uv (pinned 0.11.28) at a deterministic, explicitly-passed path (the binding's `uv_bin`). System `python3` stays 3.12.3 (pre-venv stdlib steps: bundle_verify json/urllib). Manifest declares the expected uv **version**, NOT a system-python floor.
- **Release input:** `.python-version=3.14.6`, shipped in the bundle.
- **Release output:** `venv/bin/python --version` == exactly 3.14.6 (AP-4 assertion).

**UV_BIN is wired end-to-end (the D6 gap closed):**
- `manifest.yaml` (class): expected uv version `0.11.28`.
- binding (device, `deployment_targets.local.yaml` + `.template`): `uv_bin: /home/gepetto/.local/bin/uv` (absolute — NOT `$HOME`-derived; `$HOME` varies by exec user). `binding.py` adds `uv_bin` to the model + `_MANDATORY`.
- `ops.py`: `_activate_remote_cmd` + `_push_and_activate` thread `binding.uv_bin` → append `--uv-bin <path>` to the activate.sh invocation.
- `activate.sh`: parse `--uv-bin` into `UV_BIN` (required arg, validated before any mutation: absolute path, file exists, executable, `"$UV_BIN" --version` starts with `uv 0.11.28`). Fail with the VALIDATION exit code otherwise.

**activate.sh Step 5 → uv (contract; exact flags AP-local against 0.11.28):**
```
"$UV_BIN" python install 3.14.6                       # ensure the managed interpreter
UV_PROJECT_ENVIRONMENT=venv \                          # keep dirname "venv" (D9)
UV_CACHE_DIR="$AGENT_ROOT/cache/uv-deploy" \           # device-scoped cache (D10)
  "$UV_BIN" sync --project "$STAGED_AGENT" \
  --locked --python 3.14.6 --managed-python --no-build --no-dev
```
- **`UV_PROJECT_ENVIRONMENT=venv`** → uv builds the env at `$STAGED_AGENT/venv`, keeping the dirname the bootstrapped unit already points at. No `.venv` migration → cross-release rollback stays valid (D9).
- **`--no-build` + device-scoped `UV_CACHE_DIR`** (D10): `--no-build` forbids source builds; a dedicated cache isolates the device-agent deploy. **For the first aarch64 proof (AP-4) the cache is emptied first (or `--no-cache`)** — otherwise a wheel previously built-from-sdist and cached could mask a genuinely missing upstream aarch64 wheel. Only a clean-cache success proves "every required distribution has a usable linux-aarch64 wheel".

**Interim loop = keep uvloop (already installed), guarded (D4):**
1. **Env layer (strong):** `PYTHONASYNCIODEBUG` is **never set** (setting `=0` would ENABLE debug: `bool("0")` is True). The unit carries `UnsetEnvironment=PYTHONASYNCIODEBUG` (strips it from all inherited environment sources). `--reload` stays forbidden in production (for its own reasons); note uvicorn has no `--debug` flag, and `--reload` is not a documented uvloop-#715 trigger — the actual forbidden state is `loop.get_debug() is True`.
2. **Runtime guard (initial-state verification only):** at agent startup, after logging is configured and the loop is running (in the lifespan startup, before `yield`), verify the *resolved initial* loop is not in debug:
```
loop = asyncio.get_running_loop()
if type(loop).__module__.startswith("uvloop") and loop.get_debug():
    raise RuntimeError("uvloop+debug on 3.14 forbidden (uvloop#715)")   # clean ASGI startup failure
```
This is a `RuntimeError` (clean ASGI startup error → health-gate/systemd handle it), NOT `SystemExit`. It confirms the initial state only; a *later* programmatic `loop.set_debug(True)` is forbidden by coding rule + test, not made impossible by this guard.

**Fallback = optional persistent EnvironmentFile, one flip (D5):** the unit sets `Environment=GEPETTO_LOOP=auto` (versioned default) and `EnvironmentFile=-{agent_root}/config/agent.env` (the leading `-` = **optional**: a missing/unreadable file does NOT brick the service; systemd re-reads it each start; a present file overrides the in-unit default). ExecStart = `… --loop $GEPETTO_LOOP` (systemd expands the env var; **unbraced deliberately** — `unit.py:render_unit` runs the template through `str.format_map` + a leftover-`{`/`}` check, so a braced `${…}` would KeyError/ValueError at render; the value is a single token (`auto`/`asyncio`) so `$VAR` == `${VAR}` behaviorally). Fallback = set `GEPETTO_LOOP=asyncio` in `agent.env` + `systemctl restart` (no daemon-reload, no rebuild, no redeploy). Bootstrap creates `agent.env` with `GEPETTO_LOOP=auto` **only if absent** (a re-bootstrap must not clobber an active asyncio fallback).

**Unit rollout to the live device (bootstrap-only install → explicit update).** AP-4 performs a one-time on-device unit update BEFORE the interpreter migration, and validates it against the *old* release first (see AP-4).

**Declare uv in the target contract.** Add the expected-uv-version prerequisite to `manifest.yaml`, bootstrap/deploy-verified — curing the undeclared-tooling fragility and giving BL-036 a real prerequisite, not "reuse what happens to be installed".

**Preserve activate.sh's contract.** Only Step 5 (venv/deps mechanism) + the new `--uv-bin` arg change; venv dirname, deploy-lock, idempotency, verify, stage, atomic flip, health-gated activation + rollback untouched.

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| **D1. World-1 stays 3.14.6 — no bump, no touch.** | Already past the card's 3.13; down-migration = regression. |
| **D2. World-2 target = exactly 3.14.6 (operator-accepted uvloop risk).** | 3.13 was only an uvloop dodge; §2.6: crash is debug-only + 3.14.6 GC-safe. No explicit Linux-aarch64 #715 clearance → operator risk-acceptance, mitigated by debug-exclusion (D4) + smoke (AP-4) + fallback (D5). Old card-D2 **void**. |
| **D3. Full uv migration (Form a) now.** | BL-036 is the named consumer. Retires the first-aarch64-`uv sync` risk from BL-109; prevents BL-036 bloat. Deliberate σ-override. |
| **D4. Keep uvloop (already installed); guard = (a) never set PYTHONASYNCIODEBUG + `UnsetEnvironment`, (b) a runtime `RuntimeError`-before-yield check of the resolved initial loop.** | Pragmatic retention, not a monitored test (the canary is out per dev-lab scoping): uvloop is already in the dep set, the one dangerous mode (debug) is barred cheaply, and reversal is one line (D5). v0.1's `=0` would have ENABLED debug. The runtime check verifies initial state only; later `set_debug(True)` is barred by coding rule + test. **Alternative noted:** P2 (drop uvloop → asyncio) would be *less* machinery (no guard, no fallback, no accepted risk); operator chose retention for the installed-perf option + one-line reversibility. |
| **D5. asyncio fallback via OPTIONAL EnvironmentFile (`-agent.env`, `GEPETTO_LOOP`), in-unit default `auto`.** | Reversible without rebuild/redeploy/daemon-reload. `-` prefix = missing file never bricks the service. Bootstrap writes `auto` only if absent (no clobber of an active fallback). |
| **D6. uv wired end-to-end: manifest = expected version; binding `uv_bin` (mandatory, absolute); ops.py `--uv-bin`; activate.sh validates.** | v0.2 decided UV_BIN but left it unwired; activate.sh/ops.py had no uv path. `$HOME`-derived is fragile. Absolute path lives in the device binding, never the class manifest. |
| **D7. Manifest = HOST prerequisite (uv version), NOT the runtime interpreter.** Interpreter pin in `.python-version`; output verified on-device. System `python3` stays 3.12.3. | Separates host-prereq / release-input / release-output. |
| **D8. DROPPED from BL-111** (`setup.ps1` untouched). | World-1 untouched per D1; editing it = scope drift. |
| **D9. Keep venv dirname `venv` (via `UV_PROJECT_ENVIRONMENT`), no `.venv`.** | Bootstrapped live unit points at `current/venv/…`, shared across releases; a `.venv` switch breaks the first rollback (previous pip release has only `venv/`). |
| **D10. `--no-build` + device-scoped `UV_CACHE_DIR`; AP-4 first proof on an empty cache.** | `--no-build` alone can reuse a cached-from-sdist wheel and mask a missing upstream aarch64 wheel; a clean cache makes the first sync a real wheel-availability proof. |
| **D11. `__version__`→1.0.2 is a MUST, committed with the payload cutover (AP-2).** | Golden-Path rule: agent-payload change requires a version bump; it pairs with the AP-2 payload change. |

**Most likely reopened in error:** D1/D2 (card still says "3.13/both" — superseded; AP-6 rewrites it); D3 (σ-Pivot might suggest interpreter-only — override deliberate, BL-036 named); D9 (someone mirrors World-1's `.venv` — World-2 rollback forbids it).

**v0.2 changelog (round 1):** debug-guard corrected (never set the var); keep `venv`; exact `.python-version`; AP-1/AP-2 re-cut; async-generator classification fixed; unit-rollout specified; `--no-build`; uv as verified prereq; AP-4 canary; setup.ps1 dropped; version bump mandatory; D2 reframed.
**v0.3 changelog (round 2):** UV_BIN wired through binding→ops.py→activate.sh with validation (D6); EnvironmentFile made optional + bootstrap agent.env contract, no-clobber (D5); controlled uv cache for the wheel proof (D10); `uv lock --universal` mandated (§2.4/AP-1); debug-guard scoped to initial-state + `RuntimeError`-not-`SystemExit` + placed after logging (D4); `--reload`/`--debug` de-labeled as #715 triggers (§2.6/D4); AP-4 decoupled (unit-migration validated on the old release first) + concrete canary criteria; `uv python install 3.14.6` aarch64 availability = AP-4 pre-check + named risk; `uv tree` wheel-availability check (AP-1); `__version__` moved to AP-2; guard-placement-after-logging noted.
**v0.4 changelog (operator dev-lab scoping):** single-system dev-lab premise + operator-accepted residual uvloop risk (recovery = one-line loop flip / previous-bundle redeploy); AP-4 canary → slimmed smoke (dropped: 24 h window, start/stop cycle count, #715 reproducer, coredump counter; kept: managed-Python pre-check, decoupled unit-first, `uv sync` go/no-go, debug-off + fallback proof); D4 rationale reworded (pragmatic retention, not monitored test; P2-drop noted as the lower-machinery alternative the operator declined); **per-WO `Target:` env markers added (Win-CC vs Spark) + Env column in §6** (operator requirement). No new mechanism vs v0.3 — v0.4 only narrows scope + labels execution environments.

---

## 5. Affected Files

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| `Gepetto/EC/device_agents/pyproject.toml` | Gepetto | **NEW** — uv project (deps, requires-python 3.14, uv pin, package=false) | ~25 |
| `Gepetto/EC/device_agents/uv.lock` | Gepetto | **NEW** — `uv lock --universal`; verified on-device | generated |
| `Gepetto/EC/device_agents/.python-version` | Gepetto | **NEW** — `3.14.6` (shipped in bundle) | 1 |
| `Gepetto/EC/device_agents/requirements.txt` + `requirements.lock.txt` | Gepetto | **DELETE in AP-2** (live inputs until build.py cuts over) | −42 |
| `Gepetto/EC/device_agents/deploy/build.py` | Gepetto | ship pyproject+uv.lock+.python-version; drop requirements* copy | ~7 |
| `Gepetto/EC/device_agents/deploy/remote/activate.sh` | Gepetto | Step 5 → uv sync (`--no-build`, `--python 3.14.6`, `--managed-python`, `UV_PROJECT_ENVIRONMENT=venv`, `UV_CACHE_DIR`); new `--uv-bin` arg + validation | ~28 |
| `Gepetto/EC/device_agents/deploy/binding.py` | Gepetto | add `uv_bin` field + `_MANDATORY` | ~4 |
| `Gepetto/EC/device_agents/deploy/deployment_targets.local.yaml.template` | Gepetto | document `uv_bin:` (Mirko adds the value to his gitignored `.local.yaml`) | ~1 |
| `Gepetto/EC/device_agents/deploy/ops.py` | Gepetto | `_activate_remote_cmd`/`_push_and_activate` thread `--uv-bin`; bootstrap writes optional `agent.env` (auto, if absent) | ~10 |
| `Gepetto/EC/device_agents/deploy/templates/…service.template` | Gepetto | `Environment=GEPETTO_LOOP=auto`; `EnvironmentFile=-…/config/agent.env`; `--loop $GEPETTO_LOOP` (unbraced — unit.py format_map); `UnsetEnvironment=PYTHONASYNCIODEBUG` (venv path unchanged) | ~4 |
| `Gepetto/EC/device_agents/app/…` (startup guard) | Gepetto | fail-closed initial-loop-state check (after logging setup, in lifespan) | ~8 |
| `Gepetto/EC/device_agents/targets/dgx_spark/manifest.yaml` | Gepetto | add expected-uv-version prerequisite (0.11.28) | ~3 |
| `Gepetto/EC/device_agents/app/__init__.py` | Gepetto | `__version__`→1.0.2 (AP-2, MUST) | 1 |
| `Gepetto/EC/device_agents/deploy/remote/bundle_verify.py` | Gepetto | AP-local: adjust if it asserts requirements* list | ? |
| `…/tests/{test_build,test_deploy_ops,test_platform_linux,test_binding}.py` + new guard test | Gepetto | bundle carries pyproject/uv.lock/.python-version; `--uv-bin` in command; `uv_bin` mandatory; unit EnvironmentFile/loop; guard raises | ~45 |
| `workspace/master.md` §3, §6 | Gepetto | uv-based deploy path; World-2 on 3.14.6 | ~6 |
| `workspace/BacklogMaster.md` | Gepetto | close BL-111; rewrite void D2/Goal/Acceptance; BL-036 andock | ~4 |

(`setup.ps1` absent — D8.)

---

## 6. Work Packages

**Definition of done (per AP→BL):** no dead code (requirements* deleted in the same commit that stops consuming them — AP-2); comments AI-optimized; full Golden-Path suite green before each commit. Single-line Conventional Commits.

**Env legend:** **Win-CC** = Claude Code on Windows/ProArt, editing the repo at `D:\Lab` (no device access). **Spark** = on-device work on `spark-509a` (Linux/aarch64), driven from ProArt via ssh — Mirko manual or a Spark-side executor. **Win-git** = Mirko runs git/pytest on Windows.

| AP | Env | Title | Content | Commit |
|----|-----|-------|---------|--------|
| **AP-0** | Win-git | Branch | `feature/bl-111` from `master` | — |
| **AP-1** | **Win-CC** | Declarative foundation | NEW `pyproject.toml` + `uv.lock` (plain **`uv lock`**, universal by default) + `.python-version=3.14.6`; version-identity check (patch-drift of a transitive dep is acceptable — AP-4 gates the synced env); `uv tree` proves all resolved packages have a linux-aarch64 wheel. **requirements\* stay** (green — nothing consumes the new files yet) | `feat(device-agents): uv project (pyproject + universal lock + python-version)` |
| **AP-2** | **Win-CC** | Atomic deploy-channel cutover | `build.py` ships new artifacts; `activate.sh` → uv sync (`--no-build`, `UV_PROJECT_ENVIRONMENT=venv`, `UV_CACHE_DIR`, `--uv-bin` validation); `binding.py` `uv_bin`; `ops.py` `--uv-bin`; `.template` documents `uv_bin`; `__version__`→1.0.2; `bundle_verify` adjust; **DELETE requirements\***; update all affected tests — one atomic commit | `feat(device-agents): cut deploy channel over to uv sync` |
| **AP-3** | **Win-CC** | Runtime guard + unit + agent.env bootstrap | app startup fail-closed initial-state guard (after logging); service template EnvironmentFile(-optional) + `--loop $GEPETTO_LOOP` (unbraced) + `Environment=GEPETTO_LOOP=auto` + `UnsetEnvironment=PYTHONASYNCIODEBUG`; `ops.py` bootstrap writes `agent.env` (auto, if absent); manifest uv-version prerequisite; tests | `feat(device-agents): 3.14 debug guard + loop fallback + uv prereq` |
| **AP-4** | **Spark** | Live-Smoke (Spark, slimmed) | decoupled unit-then-interpreter smoke (below) — go/no-go + debug-bar + fallback proof only, no canary | — (manual gate) |
| **AP-5** | **Win-CC** | Findings collector | triage; small fixes here; large → backlog | `chore(device-agents): bl-111 findings cleanup` |
| **AP-6** | Win-CC + Win-git | Docs + Merge | master.md §3/§6; BacklogMaster BL-111 close + void-D2 rewrite + BL-036 andock; **device_agents FACT_SHEET refresh (Version→1.0.2, Step-5→uv sync, Dependency-lock section, Device-state — coherent post-AP-4-deploy; the deploy-cmd BL-109 residue was already fixed mid-AP-2)**; archive concept to `Finished/`; `--no-ff` merge + tag `bl-111-spark-interpreter-uv` | `docs: bl-111 complete` |

**AP-1 detail:** plain `uv lock` in `device_agents/` (universal by default; no `--universal` flag on `uv lock` — verify aarch64 wheels are present in the lock). Resolved versions should match the live set (§2.2) — mechanism swap, not a lib bump; benign transitive patch-drift (e.g. anyio 4.14.1→4.14.2) is accepted, a real lib bump is not. `uv tree` (or a dry sync) confirms every resolved distribution has a linux-aarch64 wheel. requirements* untouched here.

**AP-4 detail — slimmed smoke (dev-lab scope, §Premises). Env: Spark, driven from ProArt via ssh; `sudo` over ssh needs `-t`.** No canary window, no cycle count, no #715 reproducer, no coredump counter — residual risk operator-accepted, recovery is one line.
1. **Managed-Python pre-check (READ-ONLY — do NOT pre-install):** `test -x "$UV_BIN"`, `"$UV_BIN" --version`, `"$UV_BIN" python list` shows **3.14.6 available for aarch64**. Do NOT run `uv python install` by hand — the Windows-driven deploy's `activate.sh` must do the install, so the deploy actually *proves* interpreter provisioning (a manual install would mask it). Fail (uv missing / 3.14.6 not listed) → STOP (managed-Python fallback decision needed).
2. **Unit migration, validated on the OLD release first** (decouples unit vs uv faults — kept for debugging speed, not ceremony): **back up the live unit**; `mkdir -p {agent_root}/config`; write `agent.env` (`GEPETTO_LOOP=auto`, if absent); render the unit on Windows + **scp** it over (not copy-paste); atomically replace it in `/etc/systemd/system/`; `sudo systemctl daemon-reload` (validates the unit on load — no separate `systemd-analyze verify`, which rejects a `.new` suffix); restart the existing 3.12/pip agent under the new unit; verify health + `/info` == old release + active ExecStart. On failure: restore the backed-up unit, daemon-reload, restart, confirm health.
3. **Interpreter migration (the hard go/no-go — NOT waived by dev-lab scope):** build bundle → deploy → `uv sync` on a **freshly-emptied cache** completes with **no source build** (missing wheel = clean fail = STOP; the agent won't start otherwise).
4. **Assertions:** `.../current/venv/bin/python --version` == **3.14.6**; runtime reports uvloop active ∧ `loop.get_debug() is False`; `/health` green; `/info` == new release.
5. **Recovery proven (the basis of the accepted risk):** fallback flip — `GEPETTO_LOOP=asyncio` in `agent.env` + restart → healthy on stdlib loop → restore `auto`; and one rollback check — force a failed activation → rollback to the prior pip release starts on `venv/`.

That is the whole gate. Anything uvloop-specific beyond "debug is off and the fallback flips" is left to operation.

---

## 7. Testing
**Golden-Path suite** (commit gate per AP, from `D:\Lab`): `uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto` (Admin or pre-delete basetemp; WinError-5). Baseline 3066+1 holds (World-1 untouched).
**Automated:** `test_build.py` (bundle carries pyproject/uv.lock/.python-version, not requirements*); `test_deploy_ops.py` (activate command includes `--uv-bin`; uv sync stubbed via injectable); `test_binding.py` (`uv_bin` mandatory + validation); `test_platform_linux.py`; `test_binding.py::test_render_unit_full` (EnvironmentFile + `--loop`); new guard unit test (uvloop∧get_debug → RuntimeError at startup).
**Manual (AP-4):** the decoupled smoke above, from ProArt against spark-509a.

---

## 8. Deferred (renegotiable)
- **Granian server swap (BL-114):** fleet-wide; research-pending + σ-gated. This BL's interim uvloop operation informs it (observational, no formal canary — dev-lab scope).
- **Drop uvloop on the Spark (P2):** if the AP-4 smoke or later operation shows instability, flip via D5 then permanently drop `[standard]`/uvloop. Trigger: observed instability.
- **Unit re-render on every deploy:** today bootstrap-only; add to the deploy path if manual unit updates become frequent.
- **World-1 winloop:** only Windows libuv path; separate BL on a demonstrated Windows throughput bottleneck.
- **BL-036 (deterministic cross-device installs):** the consumer this uv foundation sets up.

---

## 9. Handoff (cold-start contract)
- **Status:** v1.0, Triangle-approved + operator dev-lab scoping (AP-4 slimmed to a smoke; residual uvloop risk operator-accepted; no canary — see §Premises). Persisted 2026-07-13. Blockers for AP-0: none; no open operator questions.
- **Decided (do not reopen — §4):** D1/D2 (Windows 3.14.6 stays; Spark→exactly 3.14.6, old card-D2 void, operator-accepted uvloop risk); D3 (full uv now, σ-override); D6 (UV_BIN wired via binding); D9 (keep `venv`); D10 (clean-cache wheel proof).
- **Frozen (do not re-scan — §2):** World-2 live state (ssh 2026-07-13); deploy machinery incl. `_activate_remote_cmd` (ops.py:93), unit bootstrap-only-installed (ops.py:209), binding model (binding.py `_MANDATORY`); research verdict. Read-only IST run: ssh probe set + repo reads of activate.sh/build.py/unit.py/ops.py/binding.py/manifest/service-template/main.py.
- **Open (AP-local, non-blocking):** exact uv 0.11.28 flag syntax (`--universal`/`--no-build`/`--no-cache`/`--python`/`--managed-python`) + `UV_PROJECT_ENVIRONMENT`/`UV_CACHE_DIR`; `bundle_verify.py` assertions; managed-Python 3.14.6 aarch64 availability (AP-4 pre-check).
- **Next:** AP-0 branch → AP-1 declarative. Careful AP = **AP-4** (managed-Python pre-check → decoupled unit migration → clean-cache `uv sync` go/no-go → assertions → fallback proof). Merge gate = the `uv sync` go/no-go + debug-off + fallback flip; no observation window (dev-lab scope).
- **Sequencing:** AP-0→6; per-AP full-suite green; Mirko runs git/pytest/Spark smoke.
- **Baseline:** suite 3066+1 (after BL-110); branch `master` → cut `feature/bl-111`.
- **Reference files:** this concept; `master.md` §3/§6; `BacklogMaster.md` BL-111 card (Andock note = real scope; D2/Goal/Acceptance void — rewrite AP-6) + BL-114 (Granian IDEA, carded); `Finished/BL-109_Concept_uv_Migration.md`; downstream BL-036.

---

## 10. Work Orders (chat → Claude Code)
One implementation WO per AP-1..3 at execution time. AP-0/AP-4/AP-6 need no WO (git / on-device / docs). Each ≤5 KiB, references this concept by §-anchor.

**Mandatory WO header — `Target:` env (operator requirement).** Every WO states its execution environment on line 1, so the executor and reviewer never confuse a repo edit with an on-device action:
- **AP-1 → `Target: Win-CC`** (Claude Code on Windows/ProArt, repo `D:\Lab`, no device access). Gotchas: plain `uv lock` (universal by default; `--universal` is NOT a `uv lock` flag — verify aarch64 wheels in the lock); do NOT delete requirements*; no deliberate lib bumps (benign transitive patch-drift is fine).
- **AP-2 → `Target: Win-CC`.** Gotchas: `UV_BIN` explicit absolute via `--uv-bin` (uv not on non-login-ssh PATH), validated (version==0.11.28) before mutation; `UV_PROJECT_ENVIRONMENT=venv` (never `.venv`); `--no-build` + device-scoped `UV_CACHE_DIR`; delete requirements* + `__version__`→1.0.2 same commit; verify uv flag syntax live first. (This edits bash/systemd files that RUN on the Spark, but the *editing* is Win-CC; their execution is proven in AP-4.)
- **AP-3 → `Target: Win-CC`.** Gotchas: never set `PYTHONASYNCIODEBUG` (`=0` enables debug); guard placed AFTER `logging` setup, in lifespan, raises `RuntimeError` before `yield`; `EnvironmentFile=-…` optional; bootstrap writes `agent.env` only if absent.
- **AP-4 → `Target: Spark`** (on-device via ssh from ProArt; Mirko manual or a Spark-side executor — NOT Win-CC). Gotchas: `uv python install 3.14.6` pre-check first; migrate the unit and validate on the OLD release before the interpreter deploy; empty the cache for the wheel proof; `sudo` over ssh needs `-t`. No WO if Mirko drives it manually; if delegated, it is the only Spark-targeted unit of work in this BL.
