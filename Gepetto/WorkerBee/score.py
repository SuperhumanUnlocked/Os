# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Snippet Scoring"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Score"
# FilePath: "Gepetto/WorkerBee/score.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Snippet confidence scoring: min-max FTS normalization + freshness bonus. Formula: 0.8*rel + 0.2*fresh."
# Version: "1.0.0"
# DocID: "workerscore000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Types"
# DependsOn: []
# ---
"""
Worker Bee - Snippet Scoring

Converts SourceSnippet → ScoredSnippet with confidence score.
Pure snippet-based scoring (no LLM self-assessment).

Formula (locked):
    rel_norm = min-max normalize FTS score across candidate set
    freshness = max(0, 1 - age_days/365)
    score = 0.8 * rel_norm + 0.2 * freshness
    confidence = mean(top-3 scores)

Hardening:
    - Future timestamps clamped to age=0 (no negative ages)
    - Flat FTS sets treated as neutral (0.5 relevance)

API:
    scored = score_snippets(snippets, query)
    conf = calculate_confidence(scored)
"""

from typing import List
from datetime import datetime, timezone
from Gepetto.WorkerBee.types import SourceSnippet, ScoredSnippet


def score_snippets(
    snippets: List[SourceSnippet],
    query: str
) -> List[ScoredSnippet]:
    """
    Score snippets based on FTS relevance + freshness.
    
    Args:
        snippets: List of SourceSnippet from CORDIS
        query: Original query (for future enhancements, currently unused)
    
    Returns:
        List of ScoredSnippet with confidence scores, sorted descending
    
    Hardening:
        - Future timestamps clamped to age=0 (no negative ages)
        - Flat FTS distributions treated as 0.5 (neutral relevance)
    """
    if not snippets:
        return []
    
    # Min-max normalize FTS scores
    fts_scores = [s.fts_score for s in snippets]
    lo, hi = min(fts_scores), max(fts_scores)
    
    scored: List[ScoredSnippet] = []
    now_utc = datetime.now(timezone.utc)
    
    for snippet in snippets:
        # Relevance: min-max normalized to [0, 1]
        if hi == lo:
            # All snippets equally ranked by FTS; treat as neutral relevance
            rel_norm = 0.5
        else:
            rel_norm = (snippet.fts_score - lo) / (hi - lo)
        
        # Freshness: linear decay over 1 year (robust against future timestamps)
        age_sec = (now_utc - snippet.mtime_utc).total_seconds()
        age_days = max(0.0, age_sec / 86400.0)  # Clamp negative ages to 0
        freshness = max(0.0, 1.0 - (age_days / 365.0))
        
        # Combined score: 80% relevance, 20% freshness
        final_score = 0.8 * rel_norm + 0.2 * freshness
        
        scored.append(
            ScoredSnippet(
                file_path=snippet.file_path,
                line_start=snippet.line_start,
                line_end=snippet.line_end,
                excerpt=snippet.excerpt,
                fts_score=snippet.fts_score,
                mtime_utc=snippet.mtime_utc,
                confidence=final_score
            )
        )
    
    # Sort by confidence descending
    scored.sort(key=lambda s: s.confidence, reverse=True)
    
    return scored


def calculate_confidence(scored_snippets: List[ScoredSnippet]) -> float:
    """
    Calculate overall confidence from scored snippets.
    
    Args:
        scored_snippets: List of ScoredSnippet with confidence scores
    
    Returns:
        Confidence score [0, 1] (mean of top-3 snippet scores)
    
    Rules:
        - Empty list → 0.0
        - Fewer than 3 snippets → mean of available
        - 3+ snippets → mean of top-3
    """
    if not scored_snippets:
        return 0.0
    
    # Take top-3 (or fewer if list is shorter)
    top3 = scored_snippets[:3]
    
    # Mean of confidence scores
    confidence = sum(s.confidence for s in top3) / len(top3)
    
    return min(confidence, 1.0)  # Cap at 1.0 for safety
