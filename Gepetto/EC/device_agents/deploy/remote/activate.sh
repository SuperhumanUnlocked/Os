#!/usr/bin/env bash
# ---
# Header_Standard: "V1.4"
# Title: "On-Target Bundle Activation Script"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/deploy/remote/activate.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "On-target activation (D-4 contract): lock, idempotency short-circuit, validate, stage, venv, atomic dual-symlink flip, health-gated activation with rollback. Runs entirely on the device; AP-5 invokes it via one ssh call."
# DocID: "da-activate-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "system:systemctl"
#   - "system:flock"
# ---
#
# Exit codes:
#   0  OK | UNCHANGED        (stdout token distinguishes success vs no-op)
#   10 VALIDATION_FAILED
#   11 INTEGRITY_CONFLICT
#   12 DEPLOYMENT_BUSY
#   13 FIRST_ACTIVATION_FAILED
#   14 ACTIVATION_FAILED_ROLLED_BACK
#   15 ROLLBACK_FAILED
#
# Injectables (env, defaults shown): SYSTEMCTL_CMD="sudo systemctl", PYTHON_BIN="python3", HEALTH_TIMEOUT=60.
# Tests / AP-6 override these with stubs to exercise the flow off-target.

set -euo pipefail

E_VALIDATION=10
E_INTEGRITY=11
E_BUSY=12
E_FIRST_FAIL=13
E_ROLLED_BACK=14
E_ROLLBACK_FAIL=15

SYSTEMCTL_CMD="${SYSTEMCTL_CMD:-sudo systemctl}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

BUNDLE="" AGENT_ROOT="" PROFILES_ROOT="" RELEASE_ID="" BUNDLE_ID="" SERVICE="" PORT="" UV_BIN=""
while [[ $# -gt 0 ]]; do
  case "$1" in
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

for req in BUNDLE AGENT_ROOT PROFILES_ROOT RELEASE_ID BUNDLE_ID SERVICE PORT UV_BIN; do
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
if [[ "$UV_BIN" != /* ]]; then
  echo "uv-bin must be an absolute path: $UV_BIN" >&2
  exit "$E_VALIDATION"
fi
if [[ ! -f "$UV_BIN" || ! -x "$UV_BIN" ]]; then
  echo "uv-bin not an executable file: $UV_BIN" >&2
  exit "$E_VALIDATION"
fi
# The floor is read from the pyproject THIS bundle carries -- never a literal
# here, so the policy has exactly one home. The verifier names the cause on
# stderr; let it through instead of swallowing it.
if ! "$PYTHON_BIN" "$VERIFY" check-uv-version \
      --pyproject "$BUNDLE/agent/pyproject.toml" --uv-bin "$UV_BIN"; then
  exit "$E_VALIDATION"
fi

HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${PORT}/info}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-60}"

AGENT_RELEASES="$AGENT_ROOT/releases"
PROFILES_RELEASES="$PROFILES_ROOT/releases"
AGENT_CURRENT="$AGENT_ROOT/current"
PROFILES_CURRENT="$PROFILES_ROOT/current"
AGENT_PREVIOUS="$AGENT_ROOT/previous"
PROFILES_PREVIOUS="$PROFILES_ROOT/previous"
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

link_target() {  # resolved basename of a symlink, or "" if absent
  [[ -L "$1" ]] && basename "$(readlink -f "$1")" || true
}

# --- Step 1: deployment lock (process-bound fd, non-blocking) ---
mkdir -p "$AGENT_ROOT" "$PROFILES_ROOT" "$AGENT_RELEASES" "$PROFILES_RELEASES"
exec 9>"$AGENT_ROOT/.deploy.lock"
if ! flock -n 9; then
  echo "DEPLOYMENT_BUSY"
  exit "$E_BUSY"
fi

# --- Step 2: idempotency short-circuit BEFORE any stop ---
if [[ "$(link_target "$AGENT_CURRENT")" == "$RELEASE_ID" \
   && "$(link_target "$PROFILES_CURRENT")" == "$BUNDLE_ID" ]]; then
  if "$PYTHON_BIN" "$VERIFY" verify-part --dir "$AGENT_CURRENT" \
        --manifest "$AGENT_CURRENT/release-manifest.json" >/dev/null 2>&1 \
   && "$PYTHON_BIN" "$VERIFY" verify-part --dir "$PROFILES_CURRENT" \
        --manifest "$PROFILES_CURRENT/profile-manifest.json" >/dev/null 2>&1; then
    echo "UNCHANGED"
    exit 0
  fi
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
stage_part() {
  local src="$1" dst="$2" manifest="$3"
  if [[ -d "$dst" ]]; then
    if "$PYTHON_BIN" "$VERIFY" verify-part --dir "$dst" --manifest "$manifest" >/dev/null 2>&1; then
      log "reusing staged $(basename "$dst")"
      return 0
    fi
    echo "INTEGRITY_CONFLICT"
    exit "$E_INTEGRITY"
  fi
  cp -a "$src" "$dst"
}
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
chmod +x "$STAGED_PROFILES"/scripts/*.sh
find "$STAGED_AGENT" -maxdepth 1 -name '*.sh' -exec chmod +x {} +

# --- Steps 6-8: activate with health gate; roll back on failure ---
OLD_AGENT="$(link_target "$AGENT_CURRENT")"
OLD_PROFILES="$(link_target "$PROFILES_CURRENT")"
FIRST_DEPLOY=0
[[ -z "$OLD_AGENT" || -z "$OLD_PROFILES" ]] && FIRST_DEPLOY=1

activate_and_check() {  # flip current -> requested, restart, health + release-id match
  atomic_symlink "$STAGED_AGENT"    "$AGENT_CURRENT"
  atomic_symlink "$STAGED_PROFILES" "$PROFILES_CURRENT"
  $SYSTEMCTL_CMD start "$SERVICE"
  "$PYTHON_BIN" "$VERIFY" wait-health --url "$HEALTH_URL" --timeout "$HEALTH_TIMEOUT" || return 1
  "$PYTHON_BIN" -c \
    'import json,urllib.request,sys; d=json.load(urllib.request.urlopen(sys.argv[1],timeout=5)); sys.exit(0 if d.get("release_id")==sys.argv[2] else 1)' \
    "$HEALTH_URL" "$RELEASE_ID" || return 1
  return 0
}

$SYSTEMCTL_CMD stop "$SERVICE"

if [[ "$FIRST_DEPLOY" -eq 1 ]]; then
  # Step 8: no prior state -> cannot claim rollback.
  if activate_and_check; then
    :
  else
    $SYSTEMCTL_CMD stop "$SERVICE" || true
    rm -f "$AGENT_CURRENT" "$PROFILES_CURRENT"   # remove both current links
    echo "FIRST_ACTIVATION_FAILED"               # staged dirs kept for diagnosis
    exit "$E_FIRST_FAIL"
  fi
else
  # Step 7: rollback to prior current on failure.
  if ! activate_and_check; then
    log "activation failed; rolling back to $OLD_AGENT / $OLD_PROFILES"
    if atomic_symlink "$AGENT_RELEASES/$OLD_AGENT" "$AGENT_CURRENT" \
       && atomic_symlink "$PROFILES_RELEASES/$OLD_PROFILES" "$PROFILES_CURRENT" \
       && $SYSTEMCTL_CMD start "$SERVICE" \
       && "$PYTHON_BIN" "$VERIFY" wait-health --url "$HEALTH_URL" --timeout "$HEALTH_TIMEOUT"; then
      echo "ACTIVATION_FAILED_ROLLED_BACK"
      exit "$E_ROLLED_BACK"
    fi
    echo "ROLLBACK_FAILED"                        # service left stopped, loud
    exit "$E_ROLLBACK_FAIL"
  fi
fi

# --- Step 9: success -> update previous, prune, summary, release lock ---
if [[ "$FIRST_DEPLOY" -eq 0 ]]; then
  atomic_symlink "$AGENT_RELEASES/$OLD_AGENT"       "$AGENT_PREVIOUS"
  atomic_symlink "$PROFILES_RELEASES/$OLD_PROFILES" "$PROFILES_PREVIOUS"
fi

prune_releases() {  # keep only current + previous under a releases dir
  local releases_dir="$1" current_link="$2" previous_link="$3" keep name
  keep=" $(link_target "$current_link") $(link_target "$previous_link") "
  for path in "$releases_dir"/*; do
    [[ -e "$path" ]] || continue
    name="$(basename "$path")"
    [[ "$keep" == *" $name "* ]] || rm -rf "$path"
  done
}
prune_releases "$AGENT_RELEASES"    "$AGENT_CURRENT"    "$AGENT_PREVIOUS"
prune_releases "$PROFILES_RELEASES" "$PROFILES_CURRENT" "$PROFILES_PREVIOUS"

echo "ACTIVATED release=$RELEASE_ID bundle=$BUNDLE_ID service=$SERVICE port=$PORT"
# lock fd 9 closes on exit
exit 0
