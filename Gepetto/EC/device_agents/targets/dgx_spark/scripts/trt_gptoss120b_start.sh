#!/bin/bash
# ---
# Header_Standard: "V1.4"
# Title: "dgx_spark runtime script: trt_gptoss120b_start"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/targets/dgx_spark/scripts/trt_gptoss120b_start.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: "Container-runtime bring-up script for the dgx_spark target; executes on the Linux device. Copied verbatim from the Spark profiles source."
# DocID: "da-script-trt-gptoss120b-start-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["service:Docker"]
# ---
# ============================================================================
# trt_gptoss120b_start.sh
# Start TensorRT-LLM server with GPT-OSS 120B (MXFP4)
# ============================================================================
# Container: trt_gptoss120b | Port: 8002
# Model: openai/gpt-oss-120b | Expected VRAM: ~66 GB
# ============================================================================
# Phase 2.9.4F: argv support + run manifest + no --rm (agent needs post-mortem)
# DRIFT GUARD: free_gpu_memory_fraction must be identical in CLI flag AND YAML config.
# Both are fed from $KV_CACHE_BUDGET. Do NOT hardcode either separately.
# SPECIAL: Tiktoken (Rust-based, NOT Python!) — extra env + volume required.
# Usage: ./trt_gptoss120b_start.sh [kv_cache_budget] [max_context] [batch_size]
# Example: ./trt_gptoss120b_start.sh 0.20 32768 2
# ============================================================================

source ~/.config/gepetto/secrets.env

CONTAINER_NAME="trt_gptoss120b"
MODEL="openai/gpt-oss-120b"
PORT=8002
IMAGE="nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc11"

# === Qualified launch argv (all values required) ===
KV_CACHE_BUDGET="${1:?kv_cache_budget argv is required}"
MAX_CONTEXT="${2:?qualified max_context argv is required}"
BATCH_SIZE="${3:?qualified batch_size argv is required}"

echo "Starting $CONTAINER_NAME..."
echo "  Model:              $MODEL"
echo "  Port:               $PORT"
echo "  Image:              $IMAGE"
echo "  KV Cache Budget:    $KV_CACHE_BUDGET"
echo "  Max Context:        $MAX_CONTEXT"
echo "  Batch Size:         $BATCH_SIZE"
echo "  NOTE:               MXFP4 model - Tiktoken required"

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

# === Run Manifest (for Agent post-mortem if container crashes) ===
MANIFEST_PATH="/tmp/gepetto_run_${CONTAINER_NAME}.json"
NOW_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
cat > "$MANIFEST_PATH" <<EOF
{"created_at":"$NOW_UTC","profile_id":"trt_gptoss120b","container_name":"$CONTAINER_NAME","image":"$IMAGE","model":"$MODEL","effective_params":{"free_gpu_memory_fraction":$KV_CACHE_BUDGET,"max_seq_len":$MAX_CONTEXT,"max_batch_size":$BATCH_SIZE,"kv_cache_dtype":"auto"}}
EOF

# === Start container ===
# NOTE: No --rm flag! Agent needs post-mortem access (docker inspect/logs) after crashes.
# SPECIAL: Tiktoken (Rust-based) needs TIKTOKEN_RS_CACHE_DIR env + volume mount.
docker run --name "$CONTAINER_NAME" -d \
  --gpus all \
  --ipc host \
  --ulimit memlock=-1 \
  --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN="$HF_TOKEN" \
  -e TIKTOKEN_RS_CACHE_DIR="/tiktoken-cache" \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
  -v ~/trtllm/tiktoken-cache:/tiktoken-cache \
  "$IMAGE" \
  bash -lc '
cat > /tmp/extra-llm-api-config.yml <<YAMLEOF
print_iter_log: false
kv_cache_config:
  dtype: "auto"
  free_gpu_memory_fraction: '"$KV_CACHE_BUDGET"'
cuda_graph_config:
  enable_padding: true
YAMLEOF

trtllm-serve serve "'"$MODEL"'" \
  --host 0.0.0.0 \
  --max_batch_size '"$BATCH_SIZE"' \
  --max_seq_len '"$MAX_CONTEXT"' \
  --free_gpu_memory_fraction '"$KV_CACHE_BUDGET"' \
  --trust_remote_code \
  --port '"$PORT"' \
  --config /tmp/extra-llm-api-config.yml
'

echo ""
echo "✓ Started $CONTAINER_NAME on port $PORT"
echo "  free_gpu_memory_fraction: $KV_CACHE_BUDGET"
echo "  max_seq_len:              $MAX_CONTEXT"
echo "  max_batch_size:           $BATCH_SIZE"
echo ""
echo "Health check: curl http://localhost:$PORT/v1/models"
echo "Logs:         docker logs -f $CONTAINER_NAME"
echo "Stop:         bash /opt/gepetto/profiles/trt_stop.sh $CONTAINER_NAME"
