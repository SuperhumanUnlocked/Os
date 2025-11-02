"""
CORDIS Phase 2 - Summarizer Adapter
Wraps ollama_client with standardized interface
"""
import sys
import os
import time

# Import the adapter contract
from contracts import SummaryResult

# Import existing Ollama client
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'models'))
from ollama_client import gen_summary, DEFAULT_MODEL

class OllamaSummarizer:
    """
    Adapter for Ollama summarization
    
    Wraps the existing ollama_client.gen_summary() function
    and returns standardized SummaryResult
    """
    
    def __init__(self, model: str = DEFAULT_MODEL):
        """
        Initialize summarizer
        
        Args:
            model: Ollama model to use (default: qwen2.5:7b-instruct)
        """
        self.model = model
    
    def summarize(self, text: str, query: str = "") -> SummaryResult:
        """
        Generate summary from text using Ollama
        
        Args:
            text: Source text to summarize
            query: Optional context query (not used in Phase 2, for Phase 3)
        
        Returns:
            SummaryResult with summary, tokens_used, latency_ms, model
        
        Raises:
            RuntimeError: If Ollama request fails
        """
        # Measure latency
        start_time = time.time()
        
        # Call existing Ollama client
        summary = gen_summary(text, model=self.model, max_tokens=200)
        
        # Calculate latency
        latency_ms = (time.time() - start_time) * 1000
        
        # Estimate tokens (rough approximation: 1 token ≈ 4 chars)
        tokens_used = len(summary) // 4
        
        # Convert to SummaryResult
        return SummaryResult(
            summary=summary,
            tokens_used=tokens_used,
            latency_ms=round(latency_ms, 2),
            model=self.model
        )

def get_summarizer(model: str = DEFAULT_MODEL) -> OllamaSummarizer:
    """
    Factory function to get summarizer instance
    
    In Phase 3, this can return different summarizers based on config:
    - OllamaSummarizer (Phase 2)
    - GPT4Summarizer (Phase 3)
    - ClaudeSummarizer (Phase 4)
    
    Args:
        model: Model identifier
    
    Returns:
        Summarizer instance implementing summarize() -> SummaryResult
    """
    return OllamaSummarizer(model=model)



# ---
# Header_Standard: "V1.3"
# Title: "summarizer"
# DocType: "Code"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Adapters.Summarizer"
# FilePath: "Gepetto/CORDIS/adapters/summarizer.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "b153f10bcfe2d567283012b67065ce47"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---