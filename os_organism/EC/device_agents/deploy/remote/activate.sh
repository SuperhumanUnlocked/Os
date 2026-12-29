#!/usr/bin/env bash
# Exit codes:
#   0  OK | UNCHANGED        (stdout token distinguishes success vs no-op)
#   10 VALIDATION_FAILED
#   11 INTEGRITY_CONFLICT
#   12 DEPLOYMENT_BUSY
#   13 FIRST_ACTIVATION_FAILED
#   14 ACTIVATION_FAILED_ROLLED_BACK
#   15 ROLLBACK_FAILED
#   16 ACTIVATION_UNVERIFIED   (profiles mode: rolled back, but the agent could
#                               not be asked -- absence of evidence, not evidence
#                               of failure; the operator must look)
#
# Modes:
#   --mode full      (default) agent + profiles, as ever. Requires --release-id.
#   --mode profiles  profiles part only. Requires --bundle-id, forbids
#                    --release-id. Touches NOTHING under agent_current, runs no
#                    uv sync and no systemctl: the agent reads its Specs through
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
BUNDLE="" AGENT_ROOT="" PROFILES_ROOT="" RELEASE_ID="" BUNDLE_ID="" SERVICE="" PORT="" UV_BIN=""
while [[ $# -gt 0 ]]; do
  case "$1" in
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

HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${PORT}/info}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-60}"
# Profiles mode asks the LIVE agent two questions after the flip. Same host and
# port as the health URL; separate variables so a test can point them at a stub
# without disturbing the full path's health gate.
INFO_URL="${INFO_URL:-http://127.0.0.1:${PORT}/info}"
RESOLVE_URL="${RESOLVE_URL:-http://127.0.0.1:${PORT}/resolve}"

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

prune_releases() {  # keep only current + previous under a releases dir
  local releases_dir="$1" current_link="$2" previous_link="$3" keep name
  keep=" $(link_target "$current_link") $(link_target "$previous_link") "
  for path in "$releases_dir"/*; do
    [[ -e "$path" ]] || continue
    name="$(basename "$path")"
    [[ "$keep" == *" $name "* ]] || rm -rf "$path"
  done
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
if [[ "$WINDOW" == 1 ]]; then
  exec 9>>"$AGENT_ROOT/.deploy.lock"
else
  exec 9>"$AGENT_ROOT/.deploy.lock"
fi
if ! flock -n 9; then
  echo "DEPLOYMENT_BUSY"
  exit "$E_BUSY"
fi

# ======================================================================
# PROFILES-ONLY MODE
#
# Reuses the lock above, then the same stage / flip / previous / prune
# machinery over the profiles part alone. It never reads or writes
# AGENT_CURRENT except to ASK the installed agent what version it is, never
# runs uv, and never invokes systemctl: the unit points OS_ORGANISM_SPECS_DIR at
# <profiles_root>/current/specs, so flipping that symlink publishes the new
# Specs to a running agent with no restart.
#
# Verification is therefore not "did the service come back" but "does the live
# agent now report this bundle and still resolve every profile in it".
# ======================================================================
if [[ "$MODE" == "profiles" ]]; then
  PROFILE_MANIFEST="$BUNDLE/profiles/profile-manifest.json"

  # --- P2: idempotency (this part only, exact) ---
  if [[ "$(link_target "$PROFILES_CURRENT")" == "$BUNDLE_ID" ]]; then
    if "$PYTHON_BIN" "$VERIFY" verify-part --dir "$PROFILES_CURRENT" \
          --manifest "$PROFILES_CURRENT/profile-manifest.json" --exact >/dev/null 2>&1; then
      echo "UNCHANGED"
      exit 0
    fi
  fi

  # --- P3: validate the incoming profiles part (nothing on disk touched yet) ---
  if ! "$PYTHON_BIN" "$VERIFY" verify --bundle "$BUNDLE" --profiles >/dev/null 2>&1; then
    echo "VALIDATION_FAILED"
    exit "$E_VALIDATION"
  fi

  # --- P3b: gates read the INSTALLED agent, not the payload ---
  # There is no agent part in this bundle, so the min-agent floor is compared
  # against the agent already running on this device.
  INSTALLED_MANIFEST="$AGENT_CURRENT/release-manifest.json"
  if [[ ! -f "$INSTALLED_MANIFEST" ]]; then
    echo "VALIDATION_FAILED"
    log "no installed agent release manifest at $INSTALLED_MANIFEST"
    exit "$E_VALIDATION"
  fi
  if ! "$PYTHON_BIN" "$VERIFY" check-version --bundle "$BUNDLE" \
        --installed "$INSTALLED_MANIFEST" >/dev/null 2>&1; then
    echo "VALIDATION_FAILED"
    exit "$E_VALIDATION"
  fi
  # uv is not run in this mode; the gate is honoured only when the caller
  # supplied a uv to check, and it checks the INSTALLED policy.
  if [[ -n "$UV_BIN" && -f "$AGENT_CURRENT/pyproject.toml" ]]; then
    uv_gate "$AGENT_CURRENT/pyproject.toml"
  fi

  # --- P4/P5: stage + chmod (no uv sync) ---
  stage_part "$BUNDLE/profiles" "$STAGED_PROFILES" "$PROFILE_MANIFEST" exact
  chmod +x "$STAGED_PROFILES"/scripts/*.sh

  # --- P6: flip profiles_current ONLY ---
  OLD_PROFILES="$(link_target "$PROFILES_CURRENT")"
  atomic_symlink "$STAGED_PROFILES" "$PROFILES_CURRENT"

  # --- P7: verify through the live agent ---
  # Tri-state on purpose. rc 3 from either probe means the agent could not be
  # asked (or is too old to report the field): that is not evidence the release
  # is bad, so it rolls back and says so under its own exit code rather than
  # being filed as a failed activation.
  profiles_rollback() {  # $1 = exit code to report
    if [[ -n "$OLD_PROFILES" ]]; then
      log "rolling profiles back to $OLD_PROFILES"
      atomic_symlink "$PROFILES_RELEASES/$OLD_PROFILES" "$PROFILES_CURRENT"
    else
      rm -f "$PROFILES_CURRENT"
    fi
    exit "$1"
  }

  set +e
  "$PYTHON_BIN" "$VERIFY" wait-info-bundle --url "$INFO_URL" \
    --bundle-id "$BUNDLE_ID" --timeout "$HEALTH_TIMEOUT"
  INFO_RC=$?
  set -e
  if [[ "$INFO_RC" -eq 3 ]]; then
    echo "ACTIVATION_UNVERIFIED"
    profiles_rollback "$E_UNVERIFIED"
  elif [[ "$INFO_RC" -ne 0 ]]; then
    echo "ACTIVATION_FAILED_ROLLED_BACK"
    profiles_rollback "$E_ROLLED_BACK"
  fi

  # Every profile the manifest claims must actually resolve on the live agent.
  # A Spec that parses but cannot resolve would otherwise only be discovered at
  # the next launch, long after this deploy reported success.
  PROFILE_IDS="$("$PYTHON_BIN" -c \
    'import json,sys; print("\n".join(e["profile_id"] for e in json.load(open(sys.argv[1]))["entries"]))' \
    "$STAGED_PROFILES/profile-manifest.json")"
  while IFS= read -r profile_id; do
    [[ -n "$profile_id" ]] || continue
    set +e
    "$PYTHON_BIN" "$VERIFY" resolve-check --url "$RESOLVE_URL" --profile-id "$profile_id"
    RESOLVE_RC=$?
    set -e
    if [[ "$RESOLVE_RC" -eq 3 ]]; then
      echo "ACTIVATION_UNVERIFIED"
      profiles_rollback "$E_UNVERIFIED"
    elif [[ "$RESOLVE_RC" -ne 0 ]]; then
      echo "ACTIVATION_FAILED_ROLLED_BACK"
      profiles_rollback "$E_ROLLED_BACK"
    fi
  done <<< "$PROFILE_IDS"

  # --- P8: success -> previous, prune (profiles root only) ---
  if [[ -n "$OLD_PROFILES" ]]; then
    atomic_symlink "$PROFILES_RELEASES/$OLD_PROFILES" "$PROFILES_PREVIOUS"
  fi
  prune_releases "$PROFILES_RELEASES" "$PROFILES_CURRENT" "$PROFILES_PREVIOUS"

  echo "ACTIVATED bundle=$BUNDLE_ID"
  exit 0
fi

if [[ "$MODE" == "window-current" || "$MODE" == "window-previous" ]]; then
  select_pair "$RELEASE_ID" "$BUNDLE_ID" "${MODE#window-}"
  exit 0
fi

# --- Step 2: idempotency short-circuit BEFORE any stop ---
if [[ "$WINDOW" == 0 && "$(link_target "$AGENT_CURRENT")" == "$RELEASE_ID" \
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
if [[ "$WINDOW" == 1 ]]; then
  # An empty F2 inventory still owns both directories. No switch or prune.
  mkdir -p "$STAGED_PROFILES"/{specs,scripts}
  exit 0
fi
chmod +x "$STAGED_PROFILES"/scripts/*.sh
find "$STAGED_AGENT" -maxdepth 1 -name '*.sh' -exec chmod +x {} +

# --- Steps 6-8: activate with health gate; roll back on failure ---
OLD_AGENT="$(link_target "$AGENT_CURRENT")"
OLD_PROFILES="$(link_target "$PROFILES_CURRENT")"
FIRST_DEPLOY=0
[[ -z "$OLD_AGENT" || -z "$OLD_PROFILES" ]] && FIRST_DEPLOY=1

activate_and_check() {  # flip current -> requested, restart, health + release-id match
  select_pair "$RELEASE_ID" "$BUNDLE_ID" current || return 1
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
    if select_pair "$OLD_AGENT" "$OLD_PROFILES" current \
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
  select_pair "$OLD_AGENT" "$OLD_PROFILES" previous
fi

prune_releases "$AGENT_RELEASES"    "$AGENT_CURRENT"    "$AGENT_PREVIOUS"
prune_releases "$PROFILES_RELEASES" "$PROFILES_CURRENT" "$PROFILES_PREVIOUS"

echo "ACTIVATED release=$RELEASE_ID bundle=$BUNDLE_ID service=$SERVICE port=$PORT"
# lock fd 9 closes on exit
exit 0
