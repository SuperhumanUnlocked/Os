# D:\Lab\Spike\config.py
# ============================================================================
# Spike Gate 3.0b — Configuration
# ============================================================================
# All infrastructure targets, model configs, and spike parameters.
# Switch ACTIVE_RUNTIME for Pass 2/3. No runner code changes needed.
# ============================================================================

# --- Access Service (Windows Localhost) ---
ACCESS_SERVICE_URL = "http://127.0.0.1:8100"
ACCESS_CLIENT_ID = "spark_llm"
ACCESS_HEALTH_ENDPOINT = "/health"

# --- LLM Runtimes (DGX Spark @ 192.168.50.151) ---
RUNTIMES = {
    "vllm": {
        "base_url": "http://192.168.50.151:8001/v1",
        "model_id": "nvidia/Llama-3.1-8B-Instruct-FP8",
        "api_format": "openai",
        "fc_parser": "hermes",
        "fc_flags": ["--enable-auto-tool-choice", "--tool-call-parser", "hermes"],
    },
    "trt": {
        "base_url": "http://192.168.50.151:8002/v1",
        "model_id": "nvidia/Qwen3-30B-A3B-FP4",
        "api_format": "openai",
        "fc_parser": None,  # TRT FC capability is part of what we're testing
        "fc_flags": [],
    },
    "ollama": {
        "base_url": "http://192.168.50.151:11434/v1",
        "model_id": "qwen2.5:32b",  # Original Pass 3 model
        "api_format": "openai",  # Ollama's OpenAI-compat endpoint
        "fc_parser": None,  # Server-side parsed
        "fc_flags": [],
    },
}

# --- Active Configuration ---
ACTIVE_RUNTIME = "vllm"  # Pass 4: Nemotron-Nano + Qwen3-14B speed tests

# --- Spike Parameters (§8 of Spike Plan) ---
MAX_TURNS = 10          # Safety net against infinite loops
TEMPERATURE = 0         # Default=0 per plan. 0.1 only as documented exception (§8).
MAX_TOKENS = 2048
RUNS_PER_TEST = 3       # Minimum repetitions per model/test

# --- Logging ---
LOG_DIR = "logs"
RESULTS_DIR = "results"
LOG_THINK_BLOCKS = True  # Log <think> content and token cost separately

# --- Timeouts (seconds) ---
LLM_REQUEST_TIMEOUT = 120
TOOL_REQUEST_TIMEOUT = 15
PREFLIGHT_TIMEOUT = 10
