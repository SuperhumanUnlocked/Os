#!/bin/bash
# ---
# Header_Standard: "V1.4"
# Title: "dgx_spark runtime script: trt_llama4scout_start"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/targets/dgx_spark/scripts/trt_llama4scout_start.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: "Container-runtime bring-up script for the dgx_spark target; executes on the Linux device. Copied verbatim from the Spark profiles source."
# DocID: "da-script-trt-llama4scout-start-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["service:Docker"]
# ---
# ============================================================================
# trt_llama4scout_start.sh
# Start TensorRT-LLM server with Llama-4 Scout 17B MoE (NVIDIA FP4)
# ============================================================================
# Container: trt_llama4scout | Port: 8002
# Model: nvidia/Llama-4-Scout-17B-16E-Instruct-FP4 | Expected VRAM: ~71 GB
# ============================================================================
# Phase 2.9.4F: argv support + run manifest + no --rm (agent needs post-mortem)
# DRIFT GUARD: free_gpu_memory_fraction must be identical in CLI flag AND YAML config.
# Both are fed from $KV_CACHE_BUDGET. Do NOT hardcode either separately.
# NOTE: 17B×16E MoE loads ALL 16 experts into VRAM (~71 GB).
#       This is the most VRAM-hungry TRT profile. No concurrent use possible.
# Usage: ./trt_llama4scout_start.sh [kv_cache_budget] [max_context] [batch_size]
# Example: ./trt_llama4scout_start.sh 0.20 32768 2
# ============================================================================

source ~/.config/gepetto/secrets.env

CONTAINER_NAME="trt_llama4scout"
MODEL="nvidia/Llama-4-Scout-17B-16E-Instruct-FP4"
PORT=8002
IMAGE="nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc2"

# === argv with defaults ===
KV_CACHE_BUDGET="${1:-0.15}"
MAX_CONTEXT="${2:-32768}"
BATCH_SIZE="${3:-1}"

echo "Starting $CONTAINER_NAME..."
echo "  Model:              $MODEL"
echo "  Port:               $PORT"
echo "  Image:              $IMAGE"
echo "  KV Cache Budget:    $KV_CACHE_BUDGET"
echo "  Max Context:        $MAX_CONTEXT"
echo "  Batch Size:         $BATCH_SIZE"
echo "  WARNING:            ~71 GB VRAM (MoE, all 16 experts loaded)"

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
{"created_at":"$NOW_UTC","profile_id":"trt_llama4scout","container_name":"$CONTAINER_NAME","image":"$IMAGE","model":"$MODEL","effective_params":{"free_gpu_memory_fraction":$KV_CACHE_BUDGET,"max_seq_len":$MAX_CONTEXT,"max_batch_size":$BATCH_SIZE,"kv_cache_dtype":"auto"}}
EOF

# === Start container ===
# NOTE: No --rm flag! Agent needs post-mortem access (docker inspect/logs) after crashes.
docker run --name "$CONTAINER_NAME" -d \
  --gpus all \
  --ipc host \
  --ulimit memlock=-1 \
  --ulimit stack=67108864 \
  --network host \
  -e HF_TOKEN="$HF_TOKEN" \
  -v ~/trtllm/hf-cache:/root/.cache/huggingface \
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
