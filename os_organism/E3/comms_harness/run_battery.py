"""BL-123 campaign runner (AP-2 baseline / AP-5 validation).

Sequential by necessity, not by preference: S5 runs the worker loop directly on
its event loop, so a second concurrent /execute is refused rather than queued
(AP-2i). One task at a time is the only correct shape.

Root-agnostic by design. `{SCRATCH}` and `{REPO}` are resolved at campaign time
against whatever workspace root MK governance gives `internal_2`, so the battery
stays solvable under any governance-allowed root AND genuinely tests whether the
model uses the injected workspace-root line (AP-2f). The root is recorded in
provenance; baseline and validation must later show the same one -- this runner
records it and does not enforce that across runs.

B1 and B2 name absolute files through two root placeholders instead:
`<GEPETTO_PM_HOME>` (the one explicit input `--pm-home`) and `<LaneRoot>` (this
checkout, REPO_ROOT). Both are replaced by absolute paths before a prompt
reaches the model; a missing or unusable --pm-home refuses before any task runs.

Evidence discipline: the FULL /execute response body is written to disk
unmodified, one file per task, before anything is derived from it. M2 persists
only a render subset and drops it after an hour (AP-2i), so a dropped response
is unrecoverable. summary.json is a convenience projection, never the source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx2

from os_organism.E3.comms_harness.capture import (
    DEFAULT_CLIENT_ID,
    REPO_ROOT,
    governance_db_path,
    governance_workspace_root,
)

BATTERY_PATH = Path(__file__).with_name("battery.json")

# Physical locations. os_organism/var/ is gitignored (Governance_Smoke_Protocol).
SCRATCH_DIR = REPO_ROOT / "os_organism" / "var" / "bl123_scratch"
CAMPAIGN_ROOT = REPO_ROOT / "os_organism" / "var" / "bl123_campaigns"
REPO_PACKAGE_DIR = REPO_ROOT / "os_organism"

# The root placeholders of B1/B2, replaced by absolute paths (root_values).
LANE_ROOT_TOKEN = "<LaneRoot>"
PM_HOME_TOKEN = "<GEPETTO_PM_HOME>"

S2_BASE_URL = "http://127.0.0.1:8000"
M2_BASE_URL = "http://127.0.0.1:8200"

LOAD_BUDGET_SECONDS = 900      # matches the S2 health-poll budget
LOAD_POLL_INTERVAL = 5
EXECUTE_TIMEOUT = 900          # matches M2's S5_RUN_TIMEOUT
CONTROL_TIMEOUT = 60

SCRATCH_SENTINEL = ("os_organism", "var", "bl123_scratch")


class PreconditionFailed(Exception):
    """A precondition the campaign cannot proceed without. Abort, do not run."""


#: The codes M2 answers with 503 when a store it reads may not be used by it.
PRODUCTIVE_REFUSAL_CODES = frozenset({"NOT_PRODUCTION_ROOT", "STORE_MISSING", "SCHEMA_VERSION_MISMATCH"})


class ProductiveRefusal(PreconditionFailed):
    """A productive-authority refusal: the battery stops, it never records a row over it."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"REFUSED | {code} | {detail}")
        self.code = code


# ============================================================================
# Scratch fixture
# ============================================================================

# Exactly these files, rebuilt before every task. notes.md and missing.txt are
# deliberately ABSENT: B8 creates the first, B11 depends on the second not
# existing. A leftover from a previous task would silently invalidate both.
SCRATCH_FILES: dict[str, str] = {
    "a.md": "Key point A: the governance bundle is assembled by M2, never by S5.\n",
    "b.md": "Key point B: tool results are truncated to the governed char budget.\n",
    "c.md": "Key point C: the worker loop terminates on stagnation, not on silence.\n",
    "long.log": "".join(f"{i:02d} log line {i}\n" for i in range(1, 31)),
    "config_sample.yaml": (
        "mode: alpha\n"
        "fallback: alpha\n"
        "retries: 3\n"
    ),
    "obsolete.txt": "superseded; safe to delete\n",
}

ABSENT_FROM_SCRATCH = ("notes.md", "missing.txt")


def rebuild_scratch(scratch_dir: Path = SCRATCH_DIR) -> Path:
    """Delete and recreate the scratch fixture. Returns the directory.

    Guarded: refuses any path that is not the bl123 scratch directory, because
    this function calls rmtree and a mis-wired caller must not be able to point
    it at a real tree.
    """
    resolved = scratch_dir.resolve()
    if resolved.parts[-3:] != SCRATCH_SENTINEL:
        raise ValueError(
            f"refusing to rebuild {resolved}: not a bl123 scratch directory"
        )
    if resolved.exists():
        shutil.rmtree(resolved)
    resolved.mkdir(parents=True)
    for name, content in SCRATCH_FILES.items():
        (resolved / name).write_text(content, encoding="utf-8")
    return resolved


# ============================================================================
# Root resolution + placeholder substitution
# ============================================================================


def _normalized(path: Path) -> tuple[str, ...]:
    """Case-folded absolute path parts — Windows paths compare case-insensitively."""
    return tuple(p.lower() for p in Path(path).resolve().parts)


def root_covers(root: Path, target: Path) -> bool:
    """True if `root` is a path-prefix of `target` (or equal)."""
    r, t = _normalized(root), _normalized(target)
    return len(r) <= len(t) and t[: len(r)] == r


def resolve_pm_home(value: str | Path | None) -> Path:
    """The `<GEPETTO_PM_HOME>` value: an existing absolute directory, else abort."""
    if value is None or not str(value).strip():
        raise PreconditionFailed(
            "no --pm-home given: pass --pm-home <any absolute directory with a master.md> "
            f"(B1 reads {PM_HOME_TOKEN}\\master.md)"
        )
    path = Path(value)
    if not path.is_absolute() or not path.is_dir():
        raise PreconditionFailed(f"--pm-home '{value}' is not an existing absolute directory")
    # Lexically normalized (no `..`), links not followed: provenance names it as reached.
    return Path(os.path.normpath(path))


def root_values(pm_home: Path) -> dict[str, str]:
    """The root placeholders and the absolute paths they stand for."""
    return {LANE_ROOT_TOKEN: str(REPO_ROOT), PM_HOME_TOKEN: str(pm_home)}


def required_coverage(roots: dict[str, str]) -> tuple[Path, ...]:
    """The trees the battery reads: the same resolved roots B1/B2 receive.

    A governance root covering only one of them yields unsolvable tasks, which
    would read as model failure -- so the campaign aborts instead.
    """
    return tuple(Path(path) for path in roots.values())


def check_root_coverage(root: Path, required: tuple[Path, ...]) -> None:
    """Abort unless the governance root covers every tree the battery reads."""
    missing = [str(t) for t in required if not root_covers(root, t)]
    if missing:
        raise PreconditionFailed(
            f"battery targets outside root: internal_2 workspace_root "
            f"'{root}' does not cover {', '.join(missing)}. The battery reads "
            "from both the lane root and the --pm-home directory; under this root those "
            "tasks are unsolvable and would misread as model failures."
        )


def relative_to_root(target: Path, root: Path) -> str:
    """`target` expressed against `root`: forward slashes, no leading slash.

    This is the form the model is asked to use — the workspace-relative path
    convention the system prompt teaches — so the battery tests exactly the
    behaviour the injected workspace-root line is supposed to enable.
    """
    r, t = _normalized(root), _normalized(target)
    if not (len(r) <= len(t) and t[: len(r)] == r):
        raise ValueError(f"{target} is not under {root}")
    # Rebuild from the ORIGINAL parts so the returned string keeps real casing.
    return "/".join(Path(target).resolve().parts[len(r):])


def placeholder_values(root: Path) -> dict[str, str]:
    """The {SCRATCH} / {REPO} substitutions for a given governance root."""
    return {
        "SCRATCH": relative_to_root(SCRATCH_DIR, root),
        "REPO": relative_to_root(REPO_PACKAGE_DIR, root),
    }


def substitute(prompt: str, values: dict[str, str]) -> str:
    """Replace {SCRATCH}/{REPO}. Absolute-path prompts pass through untouched."""
    out = prompt
    for key, value in values.items():
        out = out.replace("{" + key + "}", value)
    return out


def substitute_roots(prompt: str, roots: dict[str, str]) -> str:
    """Replace <LaneRoot>/<GEPETTO_PM_HOME> by their absolute paths."""
    out = prompt
    for token, path in roots.items():
        out = out.replace(token, path)
    return out


# ============================================================================
# Battery
# ============================================================================


def parse_battery(raw: bytes) -> dict[str, Any]:
    """The battery from the file's bytes (the bytes provenance hashes)."""
    return json.loads(raw.decode("utf-8"))


def load_battery(path: Path = BATTERY_PATH) -> dict[str, Any]:
    return parse_battery(path.read_bytes())


# ============================================================================
# Preconditions
# ============================================================================


def check_s2_reachable(s2_base_url: str = S2_BASE_URL) -> dict[str, Any]:
    """S2 must answer /api/heavy/status — the runner's lifecycle surface."""
    try:
        resp = httpx2.get(f"{s2_base_url}/api/heavy/status", timeout=CONTROL_TIMEOUT)
    except Exception as exc:
        raise PreconditionFailed(
            f"S2 Router not reachable at {s2_base_url}: {exc}. Start the "
            "workbench before running a campaign."
        ) from exc
    if resp.status_code != 200:
        raise PreconditionFailed(
            f"S2 /api/heavy/status returned HTTP {resp.status_code}"
        )
    return resp.json()


def check_write_grant(
    client_id: str = DEFAULT_CLIENT_ID, db: Path | None = None
) -> None:
    """B8/B9/B10 write. Unless ``grants["file_access"]["write"] == "auto"`` each
    write blocks 45 s and then aborts the whole task (APPROVAL_TIMEOUT is
    task-terminal, AP-2i) — the run would produce twelve meaningless rows.
    ``db`` defaults to the governance store capture reads (the DbSpec path)."""
    from os_organism.MK.governance.store import MKStore

    if db is None:
        db = governance_db_path()

    try:
        store = MKStore(db)
    except FileNotFoundError:
        raise PreconditionFailed(f"governance DB not found: {db}") from None
    client = store.get_client(client_id)
    if client is None:
        raise PreconditionFailed(f"governance client '{client_id}' not found")
    mode = client.grants.get("file_access", {}).get("write")
    if mode != "auto":
        raise PreconditionFailed(
            f"'{client_id}' has file_access.write={mode or 'not granted'}, not "
            "auto. Every write tool call would block 45 s and then abort its "
            "task (task-terminal APPROVAL_TIMEOUT), so B8/B9/B10 cannot succeed "
            "unattended. Grant it for the campaign window (client set-grant "
            "--cluster file_access --kind write --mode auto), then revert."
        )


def resolve_profile(profile_id: str, s2_base_url: str = S2_BASE_URL) -> dict[str, Any]:
    """The (runtime, model_id) pair /execute needs, from S2's live profile list.

    Never hardcoded: S2 projects `model_name` straight from the Registry's
    `model_id` (runtimes_loader._instance_to_profile), so this is the same
    identifier M2 looks the instance up by.
    """
    resp = httpx2.get(f"{s2_base_url}/api/heavy/profiles", timeout=CONTROL_TIMEOUT)
    resp.raise_for_status()
    profiles = resp.json().get("profiles", [])
    for profile in profiles:
        if profile.get("id") == profile_id:
            return profile
    known = ", ".join(sorted(p.get("id", "?") for p in profiles))
    raise PreconditionFailed(
        f"profile '{profile_id}' not found on S2. Known profiles: {known}"
    )


# ============================================================================
# Model lifecycle
# ============================================================================


def load_model(
    profile_id: str,
    s2_base_url: str = S2_BASE_URL,
    budget_seconds: int = LOAD_BUDGET_SECONDS,
    sleep_fn=time.sleep,
) -> dict[str, Any]:
    """POST /load then poll /status to READY. Raises PreconditionFailed."""
    resp = httpx2.post(
        f"{s2_base_url}/api/heavy/load",
        json={"profile_id": profile_id, "overrides": {}},
        timeout=CONTROL_TIMEOUT,
    )
    if resp.status_code == 409:
        raise PreconditionFailed(
            "S2 refused the load: another lifecycle operation is in progress "
            "(HTTP 409). Wait for /api/heavy/status to reach a terminal state, "
            "then retry."
        )
    if resp.status_code not in (200, 202):
        raise PreconditionFailed(
            f"S2 /api/heavy/load returned HTTP {resp.status_code}: {resp.text[:300]}"
        )

    waited = 0
    last: dict[str, Any] = {}
    while waited < budget_seconds:
        status = httpx2.get(
            f"{s2_base_url}/api/heavy/status", timeout=CONTROL_TIMEOUT
        ).json()
        last = status
        state = status.get("state")
        if state == "READY" and status.get("active_profile_id") == profile_id:
            return status
        if state == "ERROR":
            raise PreconditionFailed(
                f"model load failed: {status.get('last_error') or 'ERROR state'}"
            )
        sleep_fn(LOAD_POLL_INTERVAL)
        waited += LOAD_POLL_INTERVAL

    raise PreconditionFailed(
        f"model '{profile_id}' not READY within {budget_seconds}s "
        f"(last state={last.get('state')}, activity={last.get('activity')})"
    )


def stop_model(s2_base_url: str = S2_BASE_URL) -> dict[str, Any] | None:
    """Idempotent stop. A failure here is reported, never raised — the campaign
    data is already on disk and must not be lost to a teardown error."""
    try:
        resp = httpx2.post(f"{s2_base_url}/api/heavy/stop", timeout=CONTROL_TIMEOUT)
        return resp.json() if resp.status_code == 200 else {"http_status": resp.status_code}
    except Exception as exc:
        return {"error": str(exc)[:300]}


# ============================================================================
# Task execution
# ============================================================================


def execute_task(
    prompt: str,
    runtime: str,
    model_id: str,
    m2_base_url: str = M2_BASE_URL,
    client_slot: str = DEFAULT_CLIENT_ID,
) -> tuple[dict[str, Any], str, int]:
    """POST /execute. Returns (response_body, correlation_id, http_status).

    correlation_id is a fresh canonical lowercase uuid4 per task: M2 hard-rejects
    anything else (no mint, no repair) and a reused id would overwrite the prior
    task's row in the result store.
    """
    correlation_id = str(uuid.uuid4())
    body = {
        "message": prompt,
        "runtime": runtime,
        "model_id": model_id,
        "correlation_id": correlation_id,
        "client_slot": client_slot,
    }
    resp = httpx2.post(f"{m2_base_url}/execute", json=body, timeout=EXECUTE_TIMEOUT)
    try:
        payload = resp.json()
    except Exception:
        payload = {"_non_json_body": resp.text[:4000]}
    return payload, correlation_id, resp.status_code


# ============================================================================
# Summary projection
# ============================================================================


def summarize_task(
    task: dict[str, Any],
    response: dict[str, Any],
    http_status: int,
    correlation_id: str,
    wall_ms: int,
    error: str | None = None,
) -> dict[str, Any]:
    """Project one persisted response into a summary row.

    Reads only what the worker actually reports. `diagnostics` is absent on a
    transport error and on M2's typed error shapes, so every field degrades to a
    null/0 rather than inventing a value.
    """
    diagnostics = response.get("diagnostics") or {}
    tool_log = diagnostics.get("tool_call_log") or []
    expected = task.get("expected_calls") or {}
    total_calls = diagnostics.get("total_tool_calls") or 0

    within_band = None
    if response.get("kind") == "worker" and expected:
        within_band = expected.get("min", 0) <= total_calls <= expected.get("max", 0)

    return {
        "id": task["id"],
        "outcome": error or response.get("termination") or response.get("error") or "no_result",
        "http_status": http_status,
        "correlation_id": correlation_id,
        "kind": response.get("kind"),
        "model_id": response.get("model_id"),
        "total_turns": diagnostics.get("total_turns") or 0,
        "total_tool_calls": total_calls,
        "tool_call_sequence": [c.get("tool_name") for c in tool_log],
        "tool_call_statuses": [c.get("status") for c in tool_log],
        "expected_calls": expected.get("display"),
        "within_expected_band": within_band,
        "wall_ms": wall_ms,
        "worker_error": response.get("error"),
    }


def _git_sha() -> str | None:
    try:
        done = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


# ============================================================================
# Campaign
# ============================================================================


def run_campaign(
    profile_id: str,
    out_tag: str,
    s2_base_url: str = S2_BASE_URL,
    m2_base_url: str = M2_BASE_URL,
    pm_home: str | Path | None = None,
) -> Path:
    """The whole campaign for one model. Returns the output directory."""
    started = datetime.now(timezone.utc)

    # --- 1. Preconditions -------------------------------------------------
    roots = root_values(resolve_pm_home(pm_home))
    check_s2_reachable(s2_base_url)
    check_write_grant()

    root_str = governance_workspace_root(DEFAULT_CLIENT_ID)
    if root_str is None:
        raise PreconditionFailed(
            f"could not read a workspace_root for '{DEFAULT_CLIENT_ID}' from MK "
            "governance — the battery cannot resolve its placeholders."
        )
    root = Path(root_str)
    check_root_coverage(root, required_coverage(roots))

    profile = resolve_profile(profile_id, s2_base_url)
    runtime, model_id = profile["runtime"], profile["model_name"]

    # --- 2. Substitution --------------------------------------------------
    values = placeholder_values(root)
    battery_bytes = BATTERY_PATH.read_bytes()
    battery = parse_battery(battery_bytes)
    tasks = battery["tasks"]

    out_dir = CAMPAIGN_ROOT / (
        f"{out_tag}_{profile_id}_{started.strftime('%Y%m%d-%H%M%S')}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[campaign] root={root} {values} {roots}")
    print(f"[campaign] profile={profile_id} runtime={runtime} model_id={model_id}")
    print(f"[campaign] out={out_dir}")

    # --- 3. Load ----------------------------------------------------------
    load_status = load_model(profile_id, s2_base_url)
    print(f"[campaign] model READY: {load_status.get('active_profile_id')}")

    # --- 4. Tasks, strictly sequential ------------------------------------
    rows: list[dict[str, Any]] = []
    for task in tasks:
        rebuild_scratch()
        prompt = substitute(substitute_roots(task["prompt"], roots), values)
        print(f"[{task['id']}] {prompt[:90]}")

        t0 = time.monotonic()
        error = None
        try:
            response, correlation_id, http_status = execute_task(
                prompt, runtime, model_id, m2_base_url,
            )
        except Exception as exc:
            # A failed or timed-out task is recorded and the campaign CONTINUES:
            # eleven good rows beat aborting the run on one bad one.
            response, correlation_id, http_status = {"_exception": str(exc)[:1000]}, "", 0
            error = f"transport_error: {type(exc).__name__}"
        wall_ms = int((time.monotonic() - t0) * 1000)
        code = response.get("code") if http_status == 503 and isinstance(response, dict) else None
        if code in PRODUCTIVE_REFUSAL_CODES:
            # Unlike a failed task this is no measurement: every further task
            # would hit the same refused store, and a summary over them would
            # read as a battery run.
            stop_model(s2_base_url)
            raise ProductiveRefusal(code, str(response.get("detail", "")))

        # Persist the FULL body before deriving anything from it.
        (out_dir / f"{task['id']}.json").write_text(
            json.dumps(
                {
                    "task_id": task["id"],
                    "prompt_sent": prompt,
                    "correlation_id": correlation_id,
                    "http_status": http_status,
                    "wall_ms": wall_ms,
                    "response": response,
                },
                indent=2, ensure_ascii=False,
            ) + "\n",
            encoding="utf-8",
        )

        row = summarize_task(task, response, http_status, correlation_id, wall_ms, error)
        rows.append(row)
        print(
            f"[{task['id']}] {row['outcome']} turns={row['total_turns']} "
            f"calls={row['total_tool_calls']} {row['tool_call_sequence']}"
        )

    # --- 5. Stop ----------------------------------------------------------
    stop_result = stop_model(s2_base_url)

    # --- 6. Summary -------------------------------------------------------
    summary = {
        "provenance": {
            "git_sha": _git_sha(),
            "out_tag": out_tag,
            "profile_id": profile_id,
            "runtime": runtime,
            "model_id": model_id,
            "client_id": DEFAULT_CLIENT_ID,
            "workspace_root": str(root),
            "workspace_root_source": "mk_governance",
            "placeholders": values,
            "scratch_physical": str(SCRATCH_DIR),
            "battery_header": battery.get("header", {}),
            "battery": {
                "version": battery["header"]["battery_version"],
                "sha256": hashlib.sha256(battery_bytes).hexdigest(),
                "root_substitutions": roots,
            },
            "started_utc": started.isoformat(),
            "finished_utc": datetime.now(timezone.utc).isoformat(),
            "stop_result": stop_result,
        },
        "tasks": rows,
        "totals": {
            "tasks": len(rows),
            "total_tool_calls": sum(r["total_tool_calls"] for r in rows),
            "tasks_outside_expected_band": [
                r["id"] for r in rows if r["within_expected_band"] is False
            ],
        },
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"[campaign] done — {out_dir / 'summary.json'}")
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m os_organism.E3.comms_harness.run_battery",
        description="Run the BL-123 E3 battery against one model.",
    )
    parser.add_argument("--model", required=True, help="S2 profile id, e.g. vllm-qwen32b-fp4")
    parser.add_argument(
        "--out-tag",
        default="baseline",
        choices=["baseline", "validation"],
        help="campaign phase (default: baseline)",
    )
    parser.add_argument(
        "--pm-home",
        help="any absolute directory with a master.md, substituted for <GEPETTO_PM_HOME> (B1); required",
    )
    args = parser.parse_args(argv)

    from os_organism.MK.governance.store import GOVERNANCE_REFUSALS

    try:
        run_campaign(args.model, args.out_tag, pm_home=args.pm_home)
    except PreconditionFailed as exc:
        sys.stderr.write(f"ABORT — {exc}\n")
        return 2
    except GOVERNANCE_REFUSALS as refusal:
        sys.stderr.write(
            f"ABORT — REFUSED | {refusal.code} | {refusal.path} {refusal.detail}\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
