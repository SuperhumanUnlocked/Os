# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Nemotron Recipe Disposition"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.RecipeDisposition"
# FilePath: "tests/e3/recipe_disposition.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The one disposition table for the recorded Nemotron vendor recipe: every load-bearing
#   input and the single contract home that carries it. Neutral owner so the completeness
#   test and the render-back test can share it without importing each other.
# Version: "0.1.0"
# DocID: "028f542a6926934599ab34264de523a02414fa03ede365f502e40c26332805cb"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Two questions are asked of this table and they stay separate tests: does every input have
a home (completeness), and where does each home land in a rendered command (fidelity).
"""

FIRST_CLASS = "FIRST_CLASS"
PARSER_CONFIG = "PARSER_CONFIG"
PARAMETER = "PARAMETER"
RAW_ENVIRONMENT = "RAW_ENVIRONMENT"
ARTIFACT_BINDING = "ARTIFACT_BINDING"
DEPLOYMENT_LOCAL = "DEPLOYMENT_LOCAL"

# Every load-bearing input of the recipe and the single home that carries it. Container
# fields (launch_params, environment_names, mounts) are expanded, never disposed whole.
DISPOSITION = {
    # --- descriptor envelope -------------------------------------------------
    "runtime_image_tag": (DEPLOYMENT_LOCAL, "runtime_identity.image_tag"),
    "runtime_image_digest": (FIRST_CLASS, "runtime.image_digest"),
    "model_path": (FIRST_CLASS, "model_binding.artifact_identity"),
    "model_revision": (FIRST_CLASS, "model_binding.artifact_identity"),
    "parser": (PARSER_CONFIG, "parser_config.tool_call_parser.parser_id"),
    "backend": (FIRST_CLASS, "backend"),
    "context_cap": (FIRST_CLASS, "context_cap"),
    "endpoint_reference": (DEPLOYMENT_LOCAL, "endpoint"),
    "device_id": (DEPLOYMENT_LOCAL, "device_binding.device_id"),
    # --- launch_params -------------------------------------------------------
    "launch_params.served_model_name": (DEPLOYMENT_LOCAL, "derived_api_identity.served_model_name"),
    "launch_params.host": (DEPLOYMENT_LOCAL, "endpoint"),
    "launch_params.port": (DEPLOYMENT_LOCAL, "endpoint"),
    "launch_params.async_scheduling": (PARAMETER, "vllm.async_scheduling"),
    "launch_params.dtype": (PARAMETER, "vllm.dtype"),
    "launch_params.kv_cache_dtype": (PARAMETER, "vllm.kv_cache_dtype"),
    "launch_params.tensor_parallel_size": (FIRST_CLASS, "parallelism.tensor_parallel_size"),
    "launch_params.pipeline_parallel_size": (FIRST_CLASS, "parallelism.pipeline_parallel_size"),
    "launch_params.data_parallel_size": (FIRST_CLASS, "parallelism.data_parallel_size"),
    "launch_params.trust_remote_code": (PARAMETER, "vllm.trust_remote_code"),
    "launch_params.gpu_memory_utilization": (PARAMETER, "vllm.gpu_memory_utilization"),
    "launch_params.max_model_len": (FIRST_CLASS, "context_cap"),
    "launch_params.max_num_seqs": (PARAMETER, "vllm.max_num_seqs"),
    "launch_params.enable_chunked_prefill": (PARAMETER, "vllm.enable_chunked_prefill"),
    "launch_params.moe_backend": (FIRST_CLASS, "backend"),
    "launch_params.mamba_ssm_cache_dtype": (PARAMETER, "vllm.mamba_ssm_cache_dtype"),
    "launch_params.quantization": (PARAMETER, "vllm.quantization"),
    "launch_params.reasoning_parser_plugin": (ARTIFACT_BINDING, "artifact_bindings"),
    "launch_params.reasoning_parser": (PARSER_CONFIG, "parser_config.reasoning_parser.parser_id"),
    "launch_params.enable_auto_tool_choice": (
        PARSER_CONFIG,
        "parser_config.tool_call_parser.automatic_tool_choice",
    ),
    "launch_params.tool_call_parser": (PARSER_CONFIG, "parser_config.tool_call_parser.parser_id"),
    # --- environment_names ---------------------------------------------------
    "environment_names.HF_HUB_OFFLINE": (RAW_ENVIRONMENT, "literal_values"),
    "environment_names.HF_TOKEN": (RAW_ENVIRONMENT, "secret_refs"),
    "environment_names.VLLM_ALLOW_LONG_MAX_MODEL_LEN": (PARAMETER, "vllm.allow_long_max_model_len"),
    "environment_names.VLLM_FLASHINFER_ALLREDUCE_BACKEND": (
        PARAMETER,
        "vllm.flashinfer_allreduce_backend",
    ),
    "environment_names.VLLM_NVFP4_GEMM_BACKEND": (PARAMETER, "vllm.nvfp4_gemm_backend"),
    "environment_names.VLLM_USE_FLASHINFER_MOE_FP4": (PARAMETER, "vllm.use_flashinfer_moe_fp4"),
    # --- mounts --------------------------------------------------------------
    "mounts./app/super_v3_reasoning_parser.py": (ARTIFACT_BINDING, "artifact_bindings"),
    "mounts./root/.cache/huggingface": (FIRST_CLASS, "mounts"),
}
