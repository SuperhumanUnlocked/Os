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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Server-side UI rendering constants for runtime profile parameters
#   (BL-051 AP-4, v0.8.4 Option D). Defines the discrete UI step for
#   numeric profile parameters (`kv_cache_budget`, `max_context`,
#   `worker_context`). DB persists `value`, `min`, `max`; `step` is a
#   UI rendering convention and lives here, not in the schema.
#   Strictly minimal — no runtime resolution, no DB reads, no
#   Spark-Agent calls. Consumed by `RuntimeProfileDTO` (carries `step`
#   into the UI contract). Not yet wired into endpoints at AP-4.
# Version: "0.1.0"
# DocID: "bl051-ap4-ui-param-schema-001"
# Visibility: "Visible"
# DependsOn: []
# ---

"""Server-side UI rendering constants for runtime profile parameters.

The values in :data:`UI_PARAM_STEPS` are mirrored into
:class:`Gepetto.EC.router.dtos.ui.runtime.RuntimeProfileDTO` via the
``*_step`` fields so the UI can render sliders/inputs without hard-coding
the increments. See BL-051 Concept §2.3 (v0.8.4 Option D) for the
rationale.
"""

from typing import Mapping, Union

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Discrete UI step per numeric profile parameter.
#:
#: Keys MUST match the canonical parameter names used by
#: :class:`RuntimeProfileDTO` field prefixes (see
#: ``test_ui_param_schema.py`` for the reflection test that enforces this).
#:
#: - ``kv_cache_budget``: float, fraction of total VRAM (0.0 - 1.0).
#: - ``max_context``: int, tokens.
#: - ``worker_context``: int, tokens.
UI_PARAM_STEPS: Mapping[str, Union[int, float]] = {
    "kv_cache_budget": 0.05,
    "max_context": 1024,
    "worker_context": 1024,
}


# ---------------------------------------------------------------------------
# Lookup helper
# ---------------------------------------------------------------------------

def get_step(param_name: str) -> Union[int, float]:
    """Return the UI step for a numeric profile parameter.

    Parameters
    ----------
    param_name:
        Canonical parameter name. Must be a key of :data:`UI_PARAM_STEPS`.

    Returns
    -------
    int | float
        Step size for the requested parameter.

    Raises
    ------
    KeyError
        If ``param_name`` is not a recognised UI parameter.
    """
    try:
        return UI_PARAM_STEPS[param_name]
    except KeyError as exc:
        raise KeyError(
            f"Unknown UI parameter {param_name!r}. "
            f"Known parameters: {sorted(UI_PARAM_STEPS)}"
        ) from exc
