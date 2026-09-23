#!/usr/bin/env bash
# ---
# Header_Standard: "V1.4"
# Title: "Activation Test Driver"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.Tests"
# FilePath: "Gepetto/EC/device_agents/tests/device_sim/run_activation.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Runs activate.sh against a fake device layout with a stub agent and recording stubs, then reports rc, output, symlink state and the systemctl/uv trace as JSON. Runs on Linux (WSL) so symlinks, flock and python3 behave as on the device."
# DocID: "da-run-activation-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "system:flock"
# ---
#
# Usage: run_activation.sh <workdir> <activate.sh> <stub_agent.py>
#
# <workdir> must already contain:
#   spec.json      {mode, bundle_id, extra:[...], timeout, stub:{...},
#                   installed_release: "<dir name under agent/releases>"}
#   agent/         agent root (releases/<id>/release-manifest.json)
#   profiles/      profiles root
#   bundle/        the extracted bundle
#
# Writes <workdir>/result.json. The driver -- not the caller -- reports symlink
# state, because only this side of the boundary can read a Linux symlink.

set -uo pipefail

WORK="$1"; ACTIVATE="$2"; STUB="$3"
SPEC="$WORK/spec.json"

jq_get() {  # read one field from spec.json without needing jq on the box
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); v=d
for k in sys.argv[2].split("."):
    v = v.get(k) if isinstance(v, dict) else None
print("" if v is None else v)' "$SPEC" "$1"
}

MODE="$(jq_get mode)"
BUNDLE_ID="$(jq_get bundle_id)"
TIMEOUT="$(jq_get timeout)"
INSTALLED="$(jq_get installed_release)"
USE_STUB="$(jq_get use_stub)"
RELEASE_ID="$(jq_get release_id)"
SERVICE="$(jq_get service)"

AGENT_ROOT="$WORK/agent"
PROFILES_ROOT="$WORK/profiles"

# The installed agent symlink must be made here: a Windows-side test process
# cannot create a symlink the device semantics depend on.
if [[ -n "$INSTALLED" ]]; then
  ln -sfn "$AGENT_ROOT/releases/$INSTALLED" "$AGENT_ROOT/current"
fi

# --- recording stubs on PATH -------------------------------------------------
BIN="$WORK/bin"
mkdir -p "$BIN"
TRACE="$WORK/trace.txt"
: > "$TRACE"
cat > "$BIN/systemctl" <<EOF
#!/usr/bin/env bash
echo "systemctl \$*" >> "$TRACE"
EOF
# The uv stub must answer --version: activate.sh's uv gate reads it through
# bundle_verify's parser before anything else runs, so a stub that only records
# would make every full-mode run fail the gate instead of exercising the path.
cat > "$BIN/uv" <<EOF
#!/usr/bin/env bash
echo "uv \$*" >> "$TRACE"
if [[ "\$1" == "--version" ]]; then echo "uv 0.12.17 (stub)"; fi
EOF
chmod +x "$BIN/systemctl" "$BIN/uv"
export PATH="$BIN:$PATH"

# --- stub agent --------------------------------------------------------------
PORT_FILE="$WORK/port"; CALLS_FILE="$WORK/resolve_calls.txt"
# Both must be cleared per run: a port left from a previous run would be read
# as "the stub is up" and every probe would then talk to a dead socket.
rm -f "$PORT_FILE"
: > "$CALLS_FILE"
STUB_PID=""
if [[ "$USE_STUB" == "1" ]]; then
  python3 -c 'import json,sys; json.dump(json.load(open(sys.argv[1]))["stub"], open(sys.argv[2],"w"))' \
    "$SPEC" "$WORK/stub.json"
  python3 "$STUB" "$WORK/stub.json" "$PORT_FILE" "$CALLS_FILE" &
  STUB_PID=$!
  for _ in $(seq 1 100); do
    [[ -s "$PORT_FILE" ]] && break
    sleep 0.1
  done
  PORT="$(cat "$PORT_FILE" 2>/dev/null || echo 0)"
  export INFO_URL="http://127.0.0.1:${PORT}/info"
  export RESOLVE_URL="http://127.0.0.1:${PORT}/resolve"
  export HEALTH_URL="$INFO_URL"     # full mode polls the same /info
else
  # Deliberately point at a port nothing listens on: models an unreachable agent.
  export INFO_URL="http://127.0.0.1:1/info"
  export RESOLVE_URL="http://127.0.0.1:1/resolve"
  export HEALTH_URL="$INFO_URL"
fi

# --- run ---------------------------------------------------------------------
export SYSTEMCTL_CMD="$BIN/systemctl"
export PYTHON_BIN="python3"
export HEALTH_TIMEOUT="$TIMEOUT"

mapfile -t EXTRA < <(python3 -c 'import json,sys; [print(a) for a in json.load(open(sys.argv[1])).get("extra") or []]' "$SPEC")

# Full mode carries the agent-side arguments; profiles mode must not receive
# them at all (--release-id is refused there by contract).
MODE_ARGS=()
if [[ "$MODE" == "full" ]]; then
  MODE_ARGS=(--release-id "$RELEASE_ID" --service "$SERVICE" --uv-bin "$BIN/uv")
fi

set +e
bash "$ACTIVATE" \
  --mode "$MODE" \
  --bundle "$WORK/bundle" \
  --agent-root "$AGENT_ROOT" \
  --profiles-root "$PROFILES_ROOT" \
  --bundle-id "$BUNDLE_ID" \
  --port 8000 \
  "${MODE_ARGS[@]}" \
  "${EXTRA[@]}" \
  > "$WORK/stdout.txt" 2> "$WORK/stderr.txt"
RC=$?
set -e

[[ -n "$STUB_PID" ]] && kill "$STUB_PID" 2>/dev/null

link_of() { [[ -L "$1" ]] && basename "$(readlink -f "$1")" || echo ""; }

python3 - "$WORK" "$RC" \
  "$(link_of "$AGENT_ROOT/current")" \
  "$(link_of "$AGENT_ROOT/previous")" \
  "$(link_of "$PROFILES_ROOT/current")" \
  "$(link_of "$PROFILES_ROOT/previous")" <<'PY'
import json, os, sys
work, rc, ac, ap, pc, pp = sys.argv[1:7]
read = lambda n: open(os.path.join(work, n), encoding="utf-8", errors="replace").read() if os.path.exists(os.path.join(work, n)) else ""
releases = os.path.join(work, "profiles", "releases")
json.dump({
    "rc": int(rc),
    "stdout": read("stdout.txt"),
    "stderr": read("stderr.txt"),
    "trace": [l for l in read("trace.txt").splitlines() if l],
    "resolve_calls": [l for l in read("resolve_calls.txt").splitlines() if l],
    "links": {"agent_current": ac, "agent_previous": ap,
              "profiles_current": pc, "profiles_previous": pp},
    "profile_releases": sorted(os.listdir(releases)) if os.path.isdir(releases) else [],
}, open(os.path.join(work, "result.json"), "w", encoding="utf-8"))
PY
