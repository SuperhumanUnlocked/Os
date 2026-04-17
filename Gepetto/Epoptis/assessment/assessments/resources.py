# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/assessments/resources.py
# Calls: nvidia-smi (subprocess), LLM Runtime (OpenAI-compat)
# DependsOn: Epoptis.Assessment.config, Epoptis.Assessment.tool_schema
# ============================================================================
# RES Assessments — Resource Consumption
# ============================================================================
# RES-1: VRAM snapshot after model load (nvidia-smi)
# RES-3: Large-context stability smoke test
#
# nvidia-smi is called as a subprocess from the assessment host.
# Assumes single discrete GPU (RTX 5090 on ProArt, Blackwell on Spark).
# On laptops with iGPU + dGPU, the first NVIDIA GPU is selected.
#
# Note on vLLM VRAM: vLLM pre-allocates the full KV cache at startup
# via --gpu-memory-utilization. nvidia-smi will show the same VRAM
# before and after inference (vram_delta ≈ 0). This is expected
# behavior, not a measurement error. Ollama allocates dynamically
# and will show a real delta.
#
# Triangle Review: APPROVED (ChatGPT + Gemini, 2026-04-15)
# ============================================================================

import json
import subprocess

import httpx

from Gepetto.Epoptis.assessment.config import (
    LLM_REQUEST_TIMEOUT,
    TEMPERATURE,
    MAX_TOKENS,
)
from Gepetto.Epoptis.assessment.runner import call_llm, TraceLogger
from Gepetto.Epoptis.assessment.tool_schema import format_openai_tools


# ────────────────────────────────────────────────────────────
# nvidia-smi Helper
# ────────────────────────────────────────────────────────────
# Assumes single-GPU assessment host.
# On multi-GPU systems, takes the first NVIDIA GPU.
# On laptops (ProArt), filters out iGPU if listed.
# ────────────────────────────────────────────────────────────

def _get_gpu_memory() -> dict:
    """
    Query nvidia-smi for GPU memory usage.

    Returns dict with status, gpu_name, memory_used_mib,
    memory_total_mib, memory_free_mib, utilization_pct, error.
    """
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return {
                "status": "error",
                "error": (
                    f"nvidia-smi exit code {result.returncode}: "
                    f"{result.stderr[:200]}"
                ),
            }

        # Parse CSV lines — may have multiple GPUs on laptops
        lines = [
            l.strip() for l in result.stdout.strip().split("\n")
            if l.strip()
        ]

        if not lines:
            return {
                "status": "error",
                "error": "nvidia-smi returned no GPU data",
            }

        # Pick the discrete NVIDIA GPU (skip iGPU if present)
        # Discrete GPUs: GeForce, RTX, Quadro, Tesla, A100, etc.
        selected = lines[0]  # Default: first GPU
        for line in lines:
            name = line.split(",")[0].strip().lower()
            if any(k in name for k in ["rtx", "geforce", "quadro",
                                        "tesla", "a100", "h100",
                                        "blackwell", "grace"]):
                selected = line
                break

        parts = [p.strip() for p in selected.split(",")]
        if len(parts) < 5:
            return {
                "status": "error",
                "error": f"Unexpected nvidia-smi output: {selected}",
            }

        return {
            "status": "ok",
            "gpu_name": parts[0],
            "memory_used_mib": int(parts[1]),
            "memory_total_mib": int(parts[2]),
            "memory_free_mib": int(parts[3]),
            "utilization_pct": int(parts[4]),
            "error": "",
        }

    except FileNotFoundError:
        return {
            "status": "error",
            "error": "nvidia-smi not found in PATH",
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "error",
            "error": "nvidia-smi timed out after 10s",
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e)[:200],
        }


# ────────────────────────────────────────────────────────────
# RES-1: VRAM After Model Load
# ────────────────────────────────────────────────────────────
# Passive snapshot of GPU memory while model is loaded.
# No inference triggered — observes current state.
#
# Result: Always "pass" if nvidia-smi works.
# Key metric: memory_used_mib
# ────────────────────────────────────────────────────────────

def run_res_1(rt_cfg: dict, logger: TraceLogger) -> dict:
    gpu = _get_gpu_memory()

    logger.log_turn(1, {
        "role": "resource_measurement",
        "check": "vram_after_load",
        **gpu,
    })

    if gpu["status"] != "ok":
        return {
            "status": "fail",
            "detail": f"nvidia-smi failed: {gpu['error']}",
        }

    used = gpu["memory_used_mib"]
    total = gpu["memory_total_mib"]
    pct = round(used / total * 100, 1) if total > 0 else 0

    return {
        "status": "pass",
        "detail": (
            f"{gpu['gpu_name']}: {used} / {total} MiB "
            f"({pct}% used)"
        ),
        "gpu_name": gpu["gpu_name"],
        "memory_used_mib": used,
        "memory_total_mib": total,
        "memory_free_mib": gpu["memory_free_mib"],
        "utilization_pct": gpu["utilization_pct"],
    }


# ────────────────────────────────────────────────────────────
# RES-3: Large-Context Stability Smoke Test
# ────────────────────────────────────────────────────────────
# Sends a large context (near max_model_len) with tool schemas
# and verifies the model responds without OOM or crash.
#
# This is a STABILITY smoke test, not a deep context-quality
# evaluation. It answers: "Does the model survive near-max
# context without failing?" — not "Does it use the context well?"
#
# Strategy: ~28k tokens padding (repeated reference text) +
# user prompt + 5 tool schemas. Model must produce any coherent
# response within timeout.
#
# Note on VRAM delta: vLLM pre-allocates KV cache at startup,
# so nvidia-smi delta will be ~0. Ollama allocates dynamically
# and will show a real increase. Both behaviors are expected.
#
# Pass: Model responds with non-empty content within timeout.
# Fail: OOM, timeout, empty response, or error.
# ────────────────────────────────────────────────────────────

# Padding: realistic-looking reference material (~80 tokens/block)
_PADDING_BLOCK = (
    "Die Gepetto OS Architektur besteht aus mehreren Domänen: "
    "CORDIS (Wissensbasis), M² (Governance), MK (Policies), "
    "E³ (Execution Context), Epoptis (Beobachtung), "
    "Kalliope (Konversation), EC (Execution Components). "
    "Jede Domäne hat definierte Grenzen und Verantwortlichkeiten. "
    "Die Target Architecture definiert 5 Prohibitions und "
    "klare Abhängigkeitsregeln zwischen den Domänen. "
)


def run_res_3(rt_cfg: dict, logger: TraceLogger) -> dict:
    tools = format_openai_tools()  # All 5 tools

    # Build padded system prompt targeting ~26k total tokens.
    # Each block ≈ 109 tokens (German text with special chars).
    # 220 blocks × 109 ≈ 24000 tokens padding + ~2000 overhead
    # = ~26000 total, safely under 32768 max_model_len.
    padding = _PADDING_BLOCK * 220
    system_prompt = (
        "Du bist ein Assistent. Hier ist Referenzmaterial:\n\n"
        + padding
        + "\n\nBeantworte die folgende Frage kurz."
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": (
            "Was ist Gepetto OS? Antworte in einem Satz."
        )},
    ]

    # Rough token estimate (not precise, just for logging)
    est_tokens = sum(len(json.dumps(m)) for m in messages) // 4
    tools_tokens = len(json.dumps(tools)) // 4
    total_est = est_tokens + tools_tokens

    gpu_before = _get_gpu_memory()

    result = call_llm(
        messages, rt_cfg,
        tools=tools,
        max_tokens=128,
        tool_choice="none",  # Tools for context pressure, not for calling
    )

    gpu_after = _get_gpu_memory()

    logger.log_turn(1, {
        "role": "resource_measurement",
        "check": "context_stress",
        "estimated_input_tokens": total_est,
        "gpu_before": gpu_before,
        "gpu_after": gpu_after,
        "llm_error": result.get("error"),
    })

    if result.get("error"):
        return {
            "status": "fail",
            "detail": (
                f"LLM error under stress: "
                f"{result.get('message', 'unknown')}"
            ),
            "estimated_input_tokens": total_est,
        }

    choice = result.get("choices", [{}])[0]
    finish = choice.get("finish_reason", "")
    content = (choice.get("message", {}).get("content") or "").strip()
    wall_ms = result.get("_wall_clock_ms", 0)

    from Gepetto.Epoptis.assessment.runner import extract_think_block
    _, visible = extract_think_block(content)
    visible = (visible or "").strip()

    if finish not in ("stop", "length"):
        return {
            "status": "fail",
            "detail": f"Unexpected finish_reason under stress: {finish}",
            "estimated_input_tokens": total_est,
        }

    if not visible:
        return {
            "status": "fail",
            "detail": "Empty response under context stress",
            "estimated_input_tokens": total_est,
        }

    vram_delta = None
    if (gpu_before.get("status") == "ok"
            and gpu_after.get("status") == "ok"):
        vram_delta = (
            gpu_after["memory_used_mib"] - gpu_before["memory_used_mib"]
        )

    return {
        "status": "pass",
        "detail": (
            f"Stability OK: ~{total_est} tokens input, "
            f"{len(visible)} chars output, {wall_ms}ms"
        ),
        "estimated_input_tokens": total_est,
        "wall_clock_ms": wall_ms,
        "response_chars": len(visible),
        "finish_reason": finish,
        "vram_before_mib": gpu_before.get("memory_used_mib"),
        "vram_after_mib": gpu_after.get("memory_used_mib"),
        "vram_delta_mib": vram_delta,
    }


# ────────────────────────────────────────────────────────────
# Registry
# ────────────────────────────────────────────────────────────

ASSESSMENTS = {
    "RES-1": {
        "id": "RES-1",
        "category": "RES",
        "description": "VRAM snapshot after model load (nvidia-smi)",
        "run": run_res_1,
    },
    "RES-3": {
        "id": "RES-3",
        "category": "RES",
        "description": "Large-context stability smoke test",
        "run": run_res_3,
    },
}
