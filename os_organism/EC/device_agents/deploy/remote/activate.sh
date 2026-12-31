#!/usr/bin/env bash
# Exit codes:
#   0  OK | UNCHANGED        (stdout token distinguishes success vs no-op)
#   10 VALIDATION_FAILED
#   11 INTEGRITY_CONFLICT
#   12 DEPLOYMENT_BUSY
#   13 FIRST_ACTIVATION_FAILED
#   14 ACTIVATION_FAILED_ROLLED_BACK
#   15 ROLLBACK_FAILED
#   16 ACTIVATION_UNVERIFIED
#
# Modes:
#   --mode full      (default) agent + profiles, as ever. Requires --release-id.
#   --mode profiles  profiles part only. Requires --bundle-id, forbids
#                    --release-id. Touches NOTHING under agent_current, runs no
#                    uv sync and no service control: the agent reads its Specs through
#                    profiles/current, so the flip alone publishes them.
#
# Injectables (env, defaults shown): SYSTEMCTL_CMD="sudo systemctl", PYTHON_BIN="python3", HEALTH_TIMEOUT=60.
# INFO_URL / RESOLVE_URL default to 127.0.0.1:$PORT/info and /resolve.
# Tests / AP-6 override these with stubs to exercise the flow off-target.

set -euo pipefail

E_VALIDATION=10
E_INTEGRITY=11
E_BUSY=12
E_FIRST_FAIL=13
E_ROLLED_BACK=14
E_ROLLBACK_FAIL=15
E_UNVERIFIED=16

SYSTEMCTL_CMD="${SYSTEMCTL_CMD:-sudo systemctl}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

MODE="full"
TARGET="" OUTER=""
BUNDLE="" AGENT_ROOT="" PROFILES_ROOT="" RELEASE_ID="" BUNDLE_ID="" SERVICE="" PORT="" UV_BIN=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)        TARGET="$2"; shift 2 ;;
    --outer)         OUTER="$2"; shift 2 ;;
    --mode)          MODE="$2"; shift 2 ;;
    --bundle)        BUNDLE="$2"; shift 2 ;;
    --agent-root)    AGENT_ROOT="$2"; shift 2 ;;
    --profiles-root) PROFILES_ROOT="$2"; shift 2 ;;
    --release-id)    RELEASE_ID="$2"; shift 2 ;;
    --bundle-id)     BUNDLE_ID="$2"; shift 2 ;;
    --service)       SERVICE="$2"; shift 2 ;;
    --port)          PORT="$2"; shift 2 ;;
    --uv-bin)        UV_BIN="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit "$E_VALIDATION" ;;
  esac
done

WINDOW=0
case "$MODE" in
  full|profiles) ;;
  window-stage|window-current|window-previous)
    # Private phases of the supervised bridge. No service control here.
    WINDOW=1
    [[ "$AGENT_ROOT" == /opt/os_organism-dev/device-agent &&
       "$PROFILES_ROOT" == /opt/os_organism-dev/profiles &&
       "$SERVICE" == os-device-agent-dev && "$PORT" == 8001 &&
       "$BUNDLE" =~ ^/opt/os_organism-dev/transfers/[0-9a-f]{64}$ &&
       "$RELEASE_ID" =~ ^agent-[0-9]+\.[0-9]+\.[0-9]+-[0-9a-f]{12}$ &&
       "$BUNDLE_ID" =~ ^[0-9a-f]{64}$ ]] || exit "$E_VALIDATION"
    ;;
  *) echo "unknown --mode: $MODE (expected full|profiles)" >&2; exit "$E_VALIDATION" ;;
esac

# The required set differs by mode. A profiles activation names no agent
# release, so accepting --release-id there would let a caller believe an agent
# id had any effect on what this run does.
if [[ "$MODE" == "profiles" ]]; then
  REQUIRED=(BUNDLE AGENT_ROOT PROFILES_ROOT BUNDLE_ID PORT)
  if [[ -n "$RELEASE_ID" ]]; then
    echo "--release-id is not accepted in --mode profiles" >&2
    exit "$E_VALIDATION"
  fi
else
  REQUIRED=(BUNDLE AGENT_ROOT PROFILES_ROOT RELEASE_ID BUNDLE_ID SERVICE PORT UV_BIN)
fi

for req in "${REQUIRED[@]}"; do
  if [[ -z "${!req}" ]]; then
    echo "missing required argument: --${req,,}" >&2
    exit "$E_VALIDATION"
  fi
done

VERIFY="$BUNDLE/bundle_verify.py"          # verifier shipped at bundle root

# uv interpreter fully vetted BEFORE any mutation of the managed agent/profile
# release roots (Step 1): absolute, present, executable, and satisfying the
# dependency policy. A bad uv must never leave a half-staged tree. (The caller
# has already extracted this bundle into staging by the time we run; nothing
# under AGENT_ROOT / PROFILES_ROOT has been touched yet.)
#
# In profiles mode the policy comes from the INSTALLED agent's pyproject: the
# bundle carries none, and the uv that matters is the one that built the venv
# this release will run under. UV_BIN is optional there -- nothing runs uv --
# and the gate is skipped entirely when it is absent.
uv_gate() {
  local pyproject="$1"
  if [[ "$UV_BIN" != /* ]]; then
    echo "uv-bin must be an absolute path: $UV_BIN" >&2
    exit "$E_VALIDATION"
  fi
  if [[ ! -f "$UV_BIN" || ! -x "$UV_BIN" ]]; then
    echo "uv-bin not an executable file: $UV_BIN" >&2
    exit "$E_VALIDATION"
  fi
  # The floor is read from a real pyproject -- never a literal here, so the
  # policy has exactly one home. The verifier names the cause on stderr; let it
  # through instead of swallowing it.
  if ! "$PYTHON_BIN" "$VERIFY" check-uv-version \
        --pyproject "$pyproject" --uv-bin "$UV_BIN"; then
    exit "$E_VALIDATION"
  fi
}

if [[ "$MODE" == "full" || "$MODE" == "window-stage" ]]; then
  uv_gate "$BUNDLE/agent/pyproject.toml"
fi

if [[ "$WINDOW" == 0 ]]; then
  exec "$PYTHON_BIN" -B "$VERIFY" transition "$MODE" "$BUNDLE" "$AGENT_ROOT" "$PROFILES_ROOT" \
    "$RELEASE_ID" "$BUNDLE_ID" "$SERVICE" "$PORT" "$UV_BIN" "$TARGET" "$OUTER" \
    "$SYSTEMCTL_CMD" "${HEALTH_TIMEOUT:-60}" "${RESOLVE_URL:-http://127.0.0.1:$PORT/resolve}"
fi

AGENT_RELEASES="$AGENT_ROOT/releases"
PROFILES_RELEASES="$PROFILES_ROOT/releases"
AGENT_CURRENT="$AGENT_ROOT/current"
PROFILES_CURRENT="$PROFILES_ROOT/current"
STAGED_AGENT="$AGENT_RELEASES/$RELEASE_ID"
STAGED_PROFILES="$PROFILES_RELEASES/$BUNDLE_ID"

log() { echo "activate: $*" >&2; }

# Atomic symlink flip: create temp link then rename over the target.
atomic_symlink() {
  local target="$1" link="$2" tmp
  tmp="$(dirname "$link")/.tmp.$(basename "$link").$$"
  ln -sfn "$target" "$tmp"
  mv -Tf "$tmp" "$link"
}

select_pair() {
  atomic_symlink "$AGENT_RELEASES/$1" "$AGENT_ROOT/$3" &&
    atomic_symlink "$PROFILES_RELEASES/$2" "$PROFILES_ROOT/$3"
}

# Stage one part: reuse if the hashes match, refuse if the id was reused with
# different content. `exact` adds membership checking on the reuse path, so a
# staged directory that gained a stray file is a conflict rather than a reuse.
stage_part() {
  local src="$1" dst="$2" manifest="$3" exact="${4:-}"
  local -a verify_args=(verify-part --dir "$dst" --manifest "$manifest")
  [[ -n "$exact" ]] && verify_args+=(--exact)
  if [[ -d "$dst" ]]; then
    if "$PYTHON_BIN" "$VERIFY" "${verify_args[@]}" >/dev/null 2>&1; then
      log "reusing staged $(basename "$dst")"
      return 0
    fi
    echo "INTEGRITY_CONFLICT"
    exit "$E_INTEGRITY"
  fi
  cp -a "$src" "$dst"
}

# --- Step 1: deployment lock (process-bound fd, non-blocking) ---
# Both roots belong to bootstrap, which creates them with sudo and hands them to
# the service user; this script runs unprivileged and only creates their
# subdirectories. A missing or foreign-owned root is a layout fault, named here
# instead of surfacing as a bare mkdir failure outside the exit-code contract.
for root in "$AGENT_ROOT" "$PROFILES_ROOT"; do
  if [[ ! -d "$root" || ! -w "$root" ]]; then
    echo "layout root missing or not writable: $root (run bootstrap)" >&2
    exit "$E_VALIDATION"
  fi
done
mkdir -p "$AGENT_RELEASES" "$PROFILES_RELEASES"
exec 9>>"$AGENT_ROOT/.deploy.lock"
if ! flock -n 9; then
  echo "DEPLOYMENT_BUSY"
  exit "$E_BUSY"
fi

if [[ "$MODE" == "window-current" || "$MODE" == "window-previous" ]]; then
  select_pair "$RELEASE_ID" "$BUNDLE_ID" "${MODE#window-}"
  exit 0
fi

# --- Step 3: validate the incoming bundle (nothing on disk touched yet) ---
if ! "$PYTHON_BIN" "$VERIFY" verify --bundle "$BUNDLE" >/dev/null 2>&1; then
  echo "VALIDATION_FAILED"
  exit "$E_VALIDATION"
fi
AGENT_VERSION="$("$PYTHON_BIN" -c \
  'import json,sys; print(json.load(open(sys.argv[1]))["agent"]["version"])' \
  "$BUNDLE/agent/release-manifest.json")"
if ! "$PYTHON_BIN" "$VERIFY" check-version --bundle "$BUNDLE" \
      --agent-version "$AGENT_VERSION" >/dev/null 2>&1; then
  echo "VALIDATION_FAILED"
  exit "$E_VALIDATION"
fi

# --- Step 4: stage each part (reuse if hashes match; conflict if id reused with different content) ---
stage_part "$BUNDLE/agent"    "$STAGED_AGENT"    "$BUNDLE/agent/release-manifest.json"
stage_part "$BUNDLE/profiles" "$STAGED_PROFILES" "$BUNDLE/profiles/profile-manifest.json"

# --- Step 5: uv sync into the staged release (dirname stays "venv" via
# UV_PROJECT_ENVIRONMENT; --locked = uv.lock is authoritative) + chmod scripts ---
# No Python version literal here (BL-132 AP-4). uv discovers the staged
# project and provisions the interpreter its own .python-version pins; the
# bundle carries that pin, so the patch has exactly one truth and this
# script cannot override it.
"$UV_BIN" python install --project "$STAGED_AGENT"
UV_PROJECT_ENVIRONMENT=venv UV_CACHE_DIR="$AGENT_ROOT/cache/uv-deploy" \
  "$UV_BIN" sync --project "$STAGED_AGENT" \
  --locked --managed-python --no-build --no-dev
mkdir -p "$STAGED_PROFILES"/{specs,scripts}
