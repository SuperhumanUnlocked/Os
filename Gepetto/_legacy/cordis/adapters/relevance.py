"""
CORDIS Phase 2 - Relevance Gate
Minimal but robust relevance checking with multi-language support
"""
import re
import unicodedata
from typing import Set

# Stopwords for German, English, Spanish
STOPWORDS_DE = {"der", "die", "das", "und", "ist", "ein", "eine", "zu", "von", "mit", "den", "des", "dem", "im", "in", "auf", "für", "als", "bei", "durch", "über", "was", "wie", "aber", "oder", "wenn", "weil", "dass", "noch", "nur", "auch", "sich", "nach", "aus", "bei", "seit", "bis", "gegen", "ohne"}
STOPWORDS_EN = {"the", "is", "at", "which", "on", "a", "an", "and", "or", "to", "of", "in", "for", "as", "by", "with", "from", "this", "that", "are", "was", "were", "what", "when", "where", "who", "why", "how", "it", "its", "they", "them", "their", "been", "being", "have", "has", "had", "do", "does", "did", "will", "would", "should", "could", "can", "may", "might", "must"}
STOPWORDS_ES = {"el", "la", "los", "las", "un", "una", "de", "en", "y", "a", "es", "del", "al", "por", "para", "con", "lo", "que", "su", "qué", "cómo", "cuándo", "dónde", "quién", "por qué", "si", "no", "como", "pero", "porque", "cual", "más", "muy", "todo", "toda", "ser", "estar", "haber", "hacer", "poder", "decir"}
STOPWORDS = STOPWORDS_DE | STOPWORDS_EN | STOPWORDS_ES

def normalize_text(text: str) -> str:
    """
    Unicode NFKC normalization and lowercase
    
    Preserves: ä, ü, ö, ß, á, é, etc.
    Does NOT convert to ASCII equivalents (ä ≠ ae)
    """
    text = unicodedata.normalize('NFKC', text)
    return text.lower()

def tokenize(text: str) -> Set[str]:
    """
    Extract tokens: Unicode-safe, stopword-filtered
    
    Rules:
    - Unicode normalization (NFKC)
    - Lowercase
    - Extract word tokens (including Unicode chars)
    - Remove stopwords
    - Keep tokens > 2 chars
    """
    text = normalize_text(text)
    # Match Unicode word characters
    words = re.findall(r'\b\w+\b', text, re.UNICODE)
    return {w for w in words if w not in STOPWORDS and len(w) > 2}

def jaccard_similarity(set_a: Set[str], set_b: Set[str]) -> float:
    """
    Calculate Jaccard index between two sets
    
    Formula: |A ∩ B| / |A ∪ B|
    """
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0

def is_relevant(query: str, summary: str, title: str = "") -> dict:
    """
    Relevance Gate with multi-language support and short-query guard
    
    Pass Conditions:
    1. Normal queries (>2 tokens): Jaccard ≥ 0.18 OR title_hit
    2. Short queries (≤2 tokens): title_hit OR exact head-term in summary
    
    Fail-closed: If gate not passed → no persist
    
    Args:
        query: User question
        summary: Generated summary text
        title: Source title (optional)
    
    Returns:
        {
            "passed": bool,           # Gate passed?
            "jaccard": float,         # Jaccard similarity score
            "title_hit": bool,        # Query keyword in title?
            "short_query_guard": bool # Was short query guard applied?
        }
    
    Examples:
        >>> is_relevant("Gematrie", "Gematrie ist...", "Gematrie System")
        {'passed': True, 'jaccard': 1.0, 'title_hit': True, 'short_query_guard': True}
        
        >>> is_relevant("Kabbalah", "Physics text", "Physics")
        {'passed': False, 'jaccard': 0.0, 'title_hit': False, 'short_query_guard': True}
        
        >>> is_relevant("What is Kabbalah?", "Kabbalah is mystical...", "Guide")
        {'passed': True, 'jaccard': 0.25, 'title_hit': False, 'short_query_guard': False}
    """
    if not query or not summary:
        return {
            "passed": False,
            "jaccard": 0.0,
            "title_hit": False,
            "short_query_guard": False
        }
    
    query_tokens = tokenize(query)
    summary_tokens = tokenize(summary)
    title_tokens = tokenize(title)
    
    if not query_tokens:
        return {
            "passed": False,
            "jaccard": 0.0,
            "title_hit": False,
            "short_query_guard": False
        }
    
    jaccard = jaccard_similarity(query_tokens, summary_tokens)
    title_hit = bool(query_tokens & title_tokens)
    
    # Short query guard (≤2 tokens)
    short_query = len(query_tokens) <= 2
    
    if short_query:
        # Get head term (first token)
        head_term = list(query_tokens)[0]
        head_term_in_summary = head_term in summary_tokens
        
        # Require title hit OR exact head term in summary
        passed = title_hit or head_term_in_summary
    else:
        # Normal: Jaccard threshold or title hit
        passed = jaccard >= 0.18 or title_hit
    
    return {
        "passed": passed,
        "jaccard": round(jaccard, 3),
        "title_hit": title_hit,
        "short_query_guard": short_query
    }



# ---
# Header_Standard: "V1.3"
# Title: "relevance"
# DocType: "Code"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Validation.RelevanceGate"
# FilePath: "Gepetto/CORDIS/adapters/relevance.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "da4fde74fce2e013c76533039af75e88"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---