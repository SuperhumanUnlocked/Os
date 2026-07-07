# ---
# Header_Standard: "V1.4"
# Title: "S2 UI Parameter Schema"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.UiParamSchema"
# FilePath: "Gepetto/EC/router/ui_param_schema.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Server-side UI rendering constants for runtime profile parameters.
#   Defines the discrete UI step for numeric profile parameters
#   (`kv_cache_budget`, `max_context`, `worker_context`). DB persists
#   `value`, `min`, `max`; `step` is a UI rendering convention and lives
#   here, not in the schema.
#   Strictly minimal — no runtime resolution, no DB reads, no
#   Spark-Agent calls. Consumed by `RuntimeProfileDTO` (carries `step`
#   into the UI contract).
# Version: "0.1.0"
# DocID: "ui-param-schema-001"
# Visibility: "Visible"
# DependsOn: []
# ---

"""Server-side UI rendering constants for runtime profile parameters.

The values in :data:`UI_PARAM_STEPS` are mirrored into
:class:`Gepetto.EC.router.dtos.ui.runtime.RuntimeProfileDTO` via the
``*_step`` fields so the UI can render sliders/inputs without hard-coding
the increments.
"""

from typing import Mapping, Union

#: UI step per numeric profile param. Keys MUST match RuntimeProfileDTO
#: field prefixes (enforced by test_ui_param_schema.py). kv_cache_budget =
#: VRAM fraction 0.0-1.0; max_context / worker_context = tokens.
UI_PARAM_STEPS: Mapping[str, Union[int, float]] = {
    "kv_cache_budget": 0.05,
    "max_context": 1024,
    "worker_context": 1024,
}


def get_step(param_name: str) -> Union[int, float]:
    """Return the UI step for a canonical param name; raises KeyError (with
    known-keys hint) if unknown.
    """
    try:
        return UI_PARAM_STEPS[param_name]
    except KeyError as exc:
        raise KeyError(
            f"Unknown UI parameter {param_name!r}. "
            f"Known parameters: {sorted(UI_PARAM_STEPS)}"
        ) from exc
