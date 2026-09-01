#!/bin/bash
# ---
# Header_Standard: "V1.4"
# Title: "dgx_spark runtime script: trt_stop"
# DocType: "Code"
# CodeType: "Script"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/targets/dgx_spark/scripts/trt_stop.sh"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "4 - Mature"
# Status: "Active"
# Summary: "Container-runtime teardown script for the dgx_spark target; executes on the Linux device. Copied verbatim from the Spark profiles source."
# DocID: "da-script-trt-stop-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["service:Docker"]
# ---
# ============================================================================
# trt_stop.sh
# Stop any TensorRT-LLM container
# ============================================================================
# Usage: bash trt_stop.sh [container_name]
# Default: stops trt_* containers
# ============================================================================

CONTAINER_NAME="${1:?container_name argv is required}"

if [ -z "$CONTAINER_NAME" ]; then
  echo "Stopping all TRT containers..."
  docker ps -a --format '{{.Names}}' | grep "^trt_" | while read -r name; do
    echo "  Stopping: $name"
    docker stop "$name" 2>/dev/null || true
    docker rm -f "$name" 2>/dev/null || true
  done
else
  echo "Stopping container: $CONTAINER_NAME"
  docker stop "$CONTAINER_NAME" 2>/dev/null || true
  docker rm -f "$CONTAINER_NAME" 2>/dev/null || true
fi

echo "✓ TRT container(s) stopped"
