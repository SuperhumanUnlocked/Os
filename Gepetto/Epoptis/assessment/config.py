# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/config.py
# Calls: (none — config only)
# DependsOn: (none)
# ============================================================================
# Assessment Center — Device-Aware Configuration
# ============================================================================
# Two-layer design:
#   Layer 1: Device profiles (hardware, network, available runtimes)
#   Layer 2: Assessment parameters (timeouts, limits, logging)
#
# CLI flags (--device, --runtime, --model) override defaults at runtime.
# No hardcoded IPs outside of device profiles.
# ============================================================================

from pathlib import Path

# ============================================================================
# Layer 1: Device Profiles
# ============================================================================
# Each device defines its network address, available runtimes with ports,
# and the local Access Service URL for tool-call execution.
#
# Runtime entries:
#   port        — OpenAI-compatible API port
#   api_format  — "openai" (all current runtimes speak this)
#   fc_parser   — vLLM tool-call parser (hermes, qwen3_xml, mistral, None)
#   fc_flags    — vLLM server flags needed for FC (logged in traces)
# ============================================================================

DEVICES = {
    "spark": {
        "host": "192.168.50.151",
        "runtimes": {
            "vllm": {
                "port": 8001,
                "api_format": "openai",
                "fc_parser": "hermes",
                "fc_flags": [
                    "--enable-auto-tool-choice",
                    "--tool-call-parser", "hermes",
                ],
            },
            "trt": {
                "port": 8002,
                "api_format": "openai",
                "fc_parser": None,
                "fc_flags": [],
            },
            "ollama": {
                "port": 11434,
                "api_format": "openai",
                "fc_parser": None,
                "fc_flags": [],
            },
        },
        "access_service": "http://127.0.0.1:8100",
    },
    "proart": {
        "host": "localhost",  # WSL2 Mirrored Networking → localhost
        "runtimes": {
            "vllm": {
                "port": 8001,
                "api_format": "openai",
                "fc_parser": "hermes",  # Spike B: qwen3_xml broken in vLLM 0.15.1, hermes works
                "fc_flags": [
                    "--enable-auto-tool-choice",
                    "--tool-call-parser", "hermes",
                ],
            },
            "ollama": {
                "port": 11434,
                "api_format": "openai",
                "fc_parser": None,
                "fc_flags": [],
            },
        },
        "access_service": "http://127.0.0.1:8100",
    },
}


# ============================================================================
# Layer 2: Assessment Parameters
# ============================================================================

# --- Multi-Turn Loop ---
MAX_TURNS = 10          # Safety net against infinite loops
TEMPERATURE = 0         # Deterministic by default
MAX_TOKENS = 2048       # Per LLM response

# --- Tool Results ---
TOOL_RESULT_MAX_CHARS = 12000  # ~3000 tokens, prevents context overflow

# --- Timeouts (seconds) ---
LLM_REQUEST_TIMEOUT = 120      # LLM chat/completions call
TOOL_REQUEST_TIMEOUT = 15       # Access Service tool execution
PREFLIGHT_TIMEOUT = 10          # Preflight health checks

# --- Access Service ---
# BL-046 Slice 1 C-4a: was "spark_llm" (legacy ID), now slot ID per canonical mapping
ACCESS_CLIENT_ID = "internal_2"  # X-Access-Client-Id header (Spark slot in MK governance)
ACCESS_HEALTH_ENDPOINT = "/health"

# --- Logging ---
LOG_THINK_BLOCKS = True  # Log <think> content separately in traces

# --- Paths ---
ASSESSMENT_DIR = Path(__file__).parent
RESULTS_DIR = ASSESSMENT_DIR / "results"
SUMMARIES_DIR = ASSESSMENT_DIR / "summaries"
PROMPTS_DIR = ASSESSMENT_DIR / "prompts"


# ============================================================================
# Helper: Resolve Runtime Config
# ============================================================================

def get_runtime_config(device: str, runtime: str, model: str) -> dict:
    """
    Build a complete runtime config dict from device profile + CLI args.

    Returns:
        {
            "device": "proart",
            "runtime": "vllm",
            "model_id": "RedHatAI/Qwen3-14B-NVFP4",
            "base_url": "http://localhost:8001/v1",
            "api_format": "openai",
            "fc_parser": "qwen3_xml",
            "fc_flags": [...],
            "access_service": "http://127.0.0.1:8100",
        }

    Raises:
        ValueError: If device or runtime is unknown.
    """
    if device not in DEVICES:
        raise ValueError(
            f"Unknown device: '{device}'. "
            f"Available: {list(DEVICES.keys())}"
        )

    dev = DEVICES[device]

    if runtime not in dev["runtimes"]:
        raise ValueError(
            f"Unknown runtime '{runtime}' for device '{device}'. "
            f"Available: {list(dev['runtimes'].keys())}"
        )

    rt = dev["runtimes"][runtime]
    host = dev["host"]
    port = rt["port"]

    # Ollama uses /v1 path for OpenAI-compat endpoint
    base_url = f"http://{host}:{port}/v1"

    return {
        "device": device,
        "runtime": runtime,
        "model_id": model,
        "base_url": base_url,
        "api_format": rt["api_format"],
        "fc_parser": rt.get("fc_parser"),
        "fc_flags": rt.get("fc_flags", []),
        "access_service": dev["access_service"],
    }
