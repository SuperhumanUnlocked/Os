# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Intent Classification"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Intents"
# FilePath: "Gepetto/WorkerBee/intents.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Deterministic keyword-based intent classification: maps query to Intent enum and top_k value."
# Version: "1.0.0"
# DocID: "workerintents000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Types"
# DependsOn: []
# ---
"""
Worker Bee - Intent Classification

Deterministic keyword-based intent classification.
No ML, no regex complexity, just simple lowercase matching.

Rules:
- SEARCH: "search", "find", "show me", "lookup"
- EXPLAIN: "explain", "what is", "how does"
- LIST: "list ", "enumerate", "show all" (tightened to avoid false positives)
- DESIGN: "design", "architecture", "build"
- GENERAL: default fallback

Includes minimal German aliases for common patterns.

API:
    intent = classify_intent("search for files")
    top_k = topk_for_intent(intent)
"""

from Gepetto.WorkerBee.types import Intent


# Intent → top_k mapping (frozen, deterministic)
INTENT_TOPK_MAP: dict[Intent, int] = {
    Intent.SEARCH: 5,
    Intent.EXPLAIN: 3,
    Intent.LIST: 10,
    Intent.DESIGN: 3,
    Intent.GENERAL: 3,
}


# Tightened LIST patterns to avoid "all" false positives
LIST_PATTERNS = [
    "list ", "list:", "enumerate", "list all", 
    "show all", "show me all", "list of "
]
LIST_PATTERNS_DE = [
    "liste ", "auflisten", "zeige alle", 
    "alle dateien", "liste alle"
]


def _contains_any(haystack: str, needles: list[str]) -> bool:
    """Check if haystack contains any needle."""
    return any(n in haystack for n in needles)


def classify_intent(query: str) -> Intent:
    """
    Classify query intent using deterministic keyword matching.
    
    Args:
        query: Natural language query string
    
    Returns:
        Intent enum (SEARCH, EXPLAIN, LIST, DESIGN, or GENERAL)
    
    Rules:
        - Lowercase match only
        - First match wins (order: SEARCH → EXPLAIN → LIST → DESIGN → GENERAL)
        - Tightened LIST patterns to avoid "all" false positives
        - Minimal German aliases for common patterns
        - No fuzzy matching, no ML
    
    Examples:
        - "search for files" → SEARCH
        - "show all modules" → LIST
        - "all right, explain X" → EXPLAIN (not LIST)
    """
    q = query.lower()
    
    # SEARCH: broad retrieval
    if _contains_any(q, ["search", "find", "show me", "lookup", "suche", "finden", "zeige mir"]):
        return Intent.SEARCH
    
    # EXPLAIN: detailed context
    if _contains_any(q, ["explain", "what is", "how does", "erkläre", "erklaere", "was ist", "wie funktioniert"]):
        return Intent.EXPLAIN
    
    # LIST: comprehensive enumeration (tightened patterns)
    if _contains_any(q, LIST_PATTERNS + LIST_PATTERNS_DE):
        return Intent.LIST
    
    # DESIGN: architectural/complex (likely escalation candidate)
    if _contains_any(q, ["design", "architecture", "build", "entwerfen", "architektur", "bauen"]):
        return Intent.DESIGN
    
    # Default fallback
    return Intent.GENERAL


def topk_for_intent(intent: Intent) -> int:
    """
    Get top_k value for a given intent.
    
    Args:
        intent: Intent enum
    
    Returns:
        top_k value for CORDIS retrieval
    """
    return INTENT_TOPK_MAP.get(intent, 3)  # Default 3 if unknown
