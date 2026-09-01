#!/bin/bash
# ---
# Header_Standard: "V1.4"
# Title: "dgx_spark runtime script: vllm_stop"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/targets/dgx_spark/scripts/vllm_stop.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: "Container-runtime teardown script for the dgx_spark target; executes on the Linux device. Copied verbatim from the Spark profiles source."
# DocID: "da-script-vllm-stop-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["service:Docker"]
# ---
# ============================================================================
# vllm_stop.sh
# Stop a vLLM container (idempotent - always succeeds)
# ============================================================================
# Usage: vllm_stop.sh <container_name>
# Example: vllm_stop.sh vllm_qwen32b
# ============================================================================

CONTAINER_NAME="${1:?container_name argv is required}"

echo "Stopping $CONTAINER_NAME..."

# Stop and remove (ignore errors - idempotent)
docker stop "$CONTAINER_NAME" 2>/dev/null || true
docker rm -f "$CONTAINER_NAME" 2>/dev/null || true

echo "✓ Stopped $CONTAINER_NAME"

# Always succeed (idempotent)
exit 0
