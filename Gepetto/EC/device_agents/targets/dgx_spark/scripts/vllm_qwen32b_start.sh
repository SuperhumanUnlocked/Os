#!/bin/bash
# ---
# Header_Standard: "V1.4"
# Title: "dgx_spark runtime script: vllm_qwen32b_start"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/targets/dgx_spark/scripts/vllm_qwen32b_start.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: "Container-runtime bring-up script for the dgx_spark target; executes on the Linux device. Copied verbatim from the Spark profiles source."
# DocID: "da-script-vllm-qwen32b-start-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["service:Docker"]
# ---
# ============================================================================
# vllm_qwen32b_start.sh
# Start vLLM container with Qwen 32B model
# ============================================================================
# Container: vllm_qwen32b
# Port: 8001
# Model: nvidia/Qwen3-32B-NVFP4
# Expected VRAM: ~35 GB (with NVFP4 quantization)
# ============================================================================
# Phase 2.9.4C3-3b: argv support + run manifest + no --rm (agent needs post-mortem)
# DRIFT GUARD: Fixed CLI flags below must match:
# → UI template: runtime_specs.v0.json → vllm_nvidia_playbook
# If you change flags here, update the UI template too.
# Usage: ./vllm_qwen32b_start.sh [kv_cache_budget] [max_context] [kv_cache_dtype]
# Example: ./vllm_qwen32b_start.sh 0.80 8192 fp16
# ============================================================================

# Load HuggingFace token
source ~/.config/gepetto/secrets.env

CONTAINER_NAME="vllm_qwen32b"
MODEL="nvidia/Qwen3-32B-NVFP4"
PORT=8001
IMAGE="nvcr.io/nvidia/vllm:26.03.post1-py3"

# === Qualified launch argv (all values required) ===
KV_CACHE_BUDGET="${1:?kv_cache_budget argv is required}"
MAX_CONTEXT="${2:?qualified max_context argv is required}"
KV_CACHE_DTYPE="${3:?qualified kv_cache_dtype argv is required}"
DTYPE="bfloat16"  # hardcoded - NVFP4 requires bfloat16 compute dtype

echo "Starting $CONTAINER_NAME..."
echo "  Model:              $MODEL"
echo "  Port:               $PORT"
echo "  Image:              $IMAGE"
echo "  KV Cache Budget:    $KV_CACHE_BUDGET"
echo "  Max Context:        $MAX_CONTEXT"
echo "  KV Cache Dtype:     $KV_CACHE_DTYPE"

# Cleanup (idempotent)
docker rm -f "$CONTAINER_NAME" 2>/dev/null || true

# Race guard: wait until name is really gone (max ~5s)
for i in {1..10}; do
  if ! docker ps -a --format '{{.Names}}' | grep -qx "${CONTAINER_NAME}"; then
    break
  fi
  sleep 0.5
done

if docker ps -a --format '{{.Names}}' | grep -qx "${CONTAINER_NAME}"; then
  echo "!!! CRITICAL: container name still present after rm -f"
  exit 1
fi

set -e

# === C3-3b: Write run manifest (for Agent post-mortem if container crashes) ===
MANIFEST_PATH="/tmp/gepetto_run_${CONTAINER_NAME}.json"
NOW_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
cat > "$MANIFEST_PATH" <<EOF
{"created_at":"$NOW_UTC","profile_id":"vllm_qwen32b","container_name":"$CONTAINER_NAME","image":"$IMAGE","model":"$MODEL","effective_params":{"quantization":"modelopt","dtype":"$DTYPE","gpu_memory_utilization":$KV_CACHE_BUDGET,"max_model_len":$MAX_CONTEXT,"kv_cache_dtype":"$KV_CACHE_DTYPE"}}
EOF

# Start new container
# CRITICAL: --dtype bfloat16 and --quantization modelopt required for NVFP4!
# NOTE: No --rm flag! Agent needs post-mortem access (docker inspect/logs) after crashes.
docker run --name "$CONTAINER_NAME" -d \
  --gpus all --ipc=host --network host \
  --ulimit memlock=-1 --ulimit stack=67108864 \
  -e HF_TOKEN="$HF_TOKEN" \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  "$IMAGE" \
  vllm serve "$MODEL" \
    --host 0.0.0.0 --port $PORT --trust-remote-code \
    --quantization modelopt \
    --dtype "$DTYPE" \
    --gpu-memory-utilization "$KV_CACHE_BUDGET" \
    --max-model-len "$MAX_CONTEXT" \
    --kv-cache-dtype "$KV_CACHE_DTYPE" \
    --enable-auto-tool-choice \
    --tool-call-parser hermes

echo ""
echo "✓ Started $CONTAINER_NAME on port $PORT"
echo "  gpu-memory-utilization: $KV_CACHE_BUDGET"
echo "  max-model-len:          $MAX_CONTEXT"
echo "  kv-cache-dtype:         $KV_CACHE_DTYPE"
echo ""
echo "Health check: curl http://localhost:$PORT/v1/models"
echo "Logs:         docker logs -f $CONTAINER_NAME"
echo "Stop:         bash /opt/gepetto/profiles/vllm_stop.sh $CONTAINER_NAME"
