# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/assessments/__init__.py
# Calls: (imports submodules)
# DependsOn: (none)
# ============================================================================
# Assessment Registry — collects all assessments from submodules.
#
# Each submodule (infra.py, fc.py, chat.py, perf.py, resources.py)
# exports an ASSESSMENTS dict:
#   {
#       "FC-1": {
#           "id": "FC-1",
#           "category": "FC",
#           "description": "Basic FC: one tool, one call, correct args",
#           "run": callable(rt_cfg, logger) -> {"status": "pass"|"fail", ...}
#       },
#       ...
#   }
#
# This __init__.py merges them into a single registry.
# ============================================================================


def get_all_assessments() -> dict:
    """
    Import all assessment modules and merge their ASSESSMENTS dicts.
    Gracefully handles missing modules (not yet implemented).
    """
    registry = {}

    modules = [
        "Gepetto.Epoptis.assessment.assessments.infra",
        "Gepetto.Epoptis.assessment.assessments.fc",
        "Gepetto.Epoptis.assessment.assessments.chat",
        "Gepetto.Epoptis.assessment.assessments.perf",
        "Gepetto.Epoptis.assessment.assessments.resources",
    ]

    import importlib
    for mod_name in modules:
        try:
            mod = importlib.import_module(mod_name)
            if hasattr(mod, "ASSESSMENTS"):
                registry.update(mod.ASSESSMENTS)
        except ImportError:
            pass  # Module not yet implemented — skip silently

    return registry
