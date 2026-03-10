# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Core Logic Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Tests.CoreLogic"
# FilePath: "Gepetto/tests/WorkerBee/test_core_logic.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for intents.py, score.py, generate.py: intent classification, confidence scoring, prompt building."
# Version: "1.0.0"
# DocID: "testcorelogic0000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Intents"
#   - "Gepetto.WorkerBee.Score"
#   - "Gepetto.WorkerBee.Generate"
#   - "Gepetto.WorkerBee.Types"
# DependsOn:
#   - "pip:pytest@7.0+"
# ---
"""
Worker Bee Core Logic - Unit Tests

Tests for:
- intents.py: Intent classification and top_k mapping
- score.py: Snippet scoring and confidence calculation
- generate.py: Prompt building (rag-lite and strict modes)
"""

import pytest
from datetime import datetime, timezone, timedelta
from Gepetto.WorkerBee.intents import classify_intent, topk_for_intent, INTENT_TOPK_MAP
from Gepetto.WorkerBee.score import score_snippets, calculate_confidence
from Gepetto.WorkerBee.generate import build_prompt, _truncate, _fingerprint
from Gepetto.WorkerBee.types import Intent, Mode, SourceSnippet, ScoredSnippet


# ============================================================================
# Intent Classification Tests
# ============================================================================

class TestIntentClassification:
    """Test intent classification and top_k mapping."""
    
    def test_search_intent(self):
        assert classify_intent("search for files") == Intent.SEARCH
        assert classify_intent("find all modules") == Intent.SEARCH
        assert classify_intent("show me the code") == Intent.SEARCH
    
    def test_explain_intent(self):
        assert classify_intent("explain how this works") == Intent.EXPLAIN
        assert classify_intent("what is CORDIS?") == Intent.EXPLAIN
        assert classify_intent("how does the worker bee decide?") == Intent.EXPLAIN
    
    def test_list_intent(self):
        assert classify_intent("list all components") == Intent.LIST
        assert classify_intent("enumerate the modules") == Intent.LIST
        assert classify_intent("show all files") == Intent.LIST
    
    def test_design_intent(self):
        assert classify_intent("design a new system") == Intent.DESIGN
        assert classify_intent("architecture for microservices") == Intent.DESIGN
        assert classify_intent("build a gateway") == Intent.DESIGN
    
    def test_general_intent_fallback(self):
        assert classify_intent("hello") == Intent.GENERAL
        assert classify_intent("random question") == Intent.GENERAL
        assert classify_intent("") == Intent.GENERAL
    
    def test_topk_mapping(self):
        assert topk_for_intent(Intent.SEARCH) == 5
        assert topk_for_intent(Intent.EXPLAIN) == 3
        assert topk_for_intent(Intent.LIST) == 10
        assert topk_for_intent(Intent.DESIGN) == 3
        assert topk_for_intent(Intent.GENERAL) == 3
    
    def test_topk_map_frozen(self):
        """Ensure INTENT_TOPK_MAP contains all intents."""
        for intent in Intent:
            assert intent in INTENT_TOPK_MAP


# ============================================================================
# Snippet Scoring Tests
# ============================================================================

class TestSnippetScoring:
    """Test snippet scoring and confidence calculation."""
    
    @pytest.fixture
    def mock_snippets(self):
        """Create mock source snippets with varying FTS scores and ages."""
        now = datetime.now(timezone.utc)
        return [
            SourceSnippet(
                file_path="Gepetto/WorkerBee/types.py",
                line_start=10,
                line_end=20,
                excerpt="Worker Bee data models",
                fts_score=0.9,
                mtime_utc=now - timedelta(days=10)  # Recent
            ),
            SourceSnippet(
                file_path="Gepetto/WorkerBee/core.py",
                line_start=50,
                line_end=60,
                excerpt="State machine orchestrator",
                fts_score=0.5,
                mtime_utc=now - timedelta(days=180)  # 6 months old
            ),
            SourceSnippet(
                file_path="CORDIS/api/search.py",
                line_start=100,
                line_end=120,
                excerpt="FTS5 search implementation",
                fts_score=0.3,
                mtime_utc=now - timedelta(days=400)  # > 1 year old
            ),
        ]
    
    def test_score_snippets_basic(self, mock_snippets):
        """Test basic snippet scoring with relevance + freshness."""
        scored = score_snippets(mock_snippets, "worker bee")
        
        assert len(scored) == 3
        assert all(isinstance(s, ScoredSnippet) for s in scored)
        
        # Check sorting (highest confidence first)
        assert scored[0].confidence >= scored[1].confidence >= scored[2].confidence
        
        # Check confidence bounds
        for s in scored:
            assert 0.0 <= s.confidence <= 1.0
    
    def test_score_snippets_empty_list(self):
        """Test scoring with empty snippet list."""
        scored = score_snippets([], "test query")
        assert scored == []
    
    def test_score_snippets_freshness_bonus(self):
        """Test that recent files get freshness bonus."""
        now = datetime.now(timezone.utc)
        snippets = [
            SourceSnippet(
                file_path="old.py",
                excerpt="old content",
                fts_score=0.5,
                mtime_utc=now - timedelta(days=365)  # 1 year old
            ),
            SourceSnippet(
                file_path="new.py",
                excerpt="new content",
                fts_score=0.5,
                mtime_utc=now - timedelta(days=1)  # Yesterday
            ),
        ]
        
        scored = score_snippets(snippets, "test")
        
        # Same FTS score, but recent file should score higher
        new_score = next(s for s in scored if s.file_path == "new.py")
        old_score = next(s for s in scored if s.file_path == "old.py")
        assert new_score.confidence > old_score.confidence
    
    def test_calculate_confidence_top3(self, mock_snippets):
        """Test confidence calculation uses top-3 mean."""
        scored = score_snippets(mock_snippets, "test")
        confidence = calculate_confidence(scored)
        
        # Confidence = mean of top-3 scores
        top3_mean = sum(s.confidence for s in scored[:3]) / 3
        assert confidence == pytest.approx(top3_mean, abs=0.01)
        assert 0.0 <= confidence <= 1.0
    
    def test_calculate_confidence_empty(self):
        """Test confidence with no snippets returns 0.0."""
        assert calculate_confidence([]) == 0.0
    
    def test_calculate_confidence_fewer_than_3(self):
        """Test confidence with fewer than 3 snippets."""
        now = datetime.now(timezone.utc)
        snippets = [
            SourceSnippet(
                file_path="file.py",
                excerpt="content",
                fts_score=0.8,
                mtime_utc=now
            ),
        ]
        scored = score_snippets(snippets, "test")
        confidence = calculate_confidence(scored)
        
        # Should use mean of available snippets (1 in this case)
        assert confidence == scored[0].confidence


# ============================================================================
# Prompt Building Tests
# ============================================================================

class TestPromptBuilding:
    """Test prompt generation for rag-lite and strict modes."""
    
    @pytest.fixture
    def mock_scored_snippets(self):
        """Create mock scored snippets."""
        now = datetime.now(timezone.utc)
        return [
            ScoredSnippet(
                file_path="Gepetto/WorkerBee/types.py",
                line_start=10,
                line_end=20,
                excerpt="Worker Bee data models for request/response",
                fts_score=0.9,
                mtime_utc=now,
                confidence=0.85
            ),
            ScoredSnippet(
                file_path="Gepetto/WorkerBee/core.py",
                line_start=50,
                line_end=60,
                excerpt="State machine orchestrator with five steps",
                fts_score=0.7,
                mtime_utc=now,
                confidence=0.75
            ),
            ScoredSnippet(
                file_path="CORDIS/api/search.py",
                line_start=100,
                line_end=120,
                excerpt="FTS5 full-text search implementation",
                fts_score=0.5,
                mtime_utc=now,
                confidence=0.65
            ),
        ]
    
    def test_build_prompt_rag_lite_with_context(self, mock_scored_snippets):
        """Test rag-lite prompt building with context."""
        prompt = build_prompt("What is Worker Bee?", mock_scored_snippets, Mode.RAG_LITE)
        
        assert "helpful assistant" in prompt.lower()
        assert "Gepetto project" in prompt
        assert "What is Worker Bee?" in prompt
        assert "Gepetto/WorkerBee/types.py" in prompt
        assert "Worker Bee data models" in prompt
        assert "cite file paths inline" in prompt.lower()
    
    def test_build_prompt_rag_lite_no_context(self):
        """Test rag-lite prompt with no context (fail-open)."""
        prompt = build_prompt("What is quantum computing?", [], Mode.RAG_LITE)
        
        assert "helpful assistant" in prompt.lower()
        assert "What is quantum computing?" in prompt
        assert "No specific context available" in prompt
        assert "general answer" in prompt.lower()
    
    def test_build_prompt_strict_with_evidence(self, mock_scored_snippets):
        """Test strict mode with numbered evidence."""
        prompt = build_prompt("Explain the state machine", mock_scored_snippets, Mode.STRICT)
        
        assert "ONLY answers based on provided evidence" in prompt
        assert "[1]" in prompt
        assert "[2]" in prompt
        assert "[3]" in prompt
        assert "Gepetto/WorkerBee/types.py:10-20" in prompt
        assert "Reference evidence by number" in prompt
    
    def test_build_prompt_strict_no_evidence(self):
        """Test strict mode with no evidence (fail-closed)."""
        prompt = build_prompt("What is the meaning of life?", [], Mode.STRICT)
        
        assert "ONLY answers based on provided evidence" in prompt
        assert "Evidence: None provided" in prompt
        assert "cannot answer this question" in prompt.lower()
    
    def test_truncate_long_excerpt(self):
        """Test excerpt truncation at 350 chars."""
        long_text = "a" * 400
        truncated = _truncate(long_text)
        
        assert len(truncated) == 350
        assert truncated.endswith("...")
    
    def test_truncate_short_excerpt(self):
        """Test short excerpts are not truncated."""
        short_text = "short text"
        assert _truncate(short_text) == short_text
    
    def test_fingerprint_with_lines(self):
        """Test fingerprint with line numbers."""
        snippet = ScoredSnippet(
            file_path="file.py",
            line_start=10,
            line_end=20,
            excerpt="test",
            fts_score=0.5,
            mtime_utc=datetime.now(timezone.utc),
            confidence=0.5
        )
        assert _fingerprint(snippet) == "file.py:10-20"
    
    def test_fingerprint_without_end_line(self):
        """Test fingerprint with only start line."""
        snippet = ScoredSnippet(
            file_path="file.py",
            line_start=10,
            line_end=None,
            excerpt="test",
            fts_score=0.5,
            mtime_utc=datetime.now(timezone.utc),
            confidence=0.5
        )
        assert _fingerprint(snippet) == "file.py:10"
    
    def test_fingerprint_without_lines(self):
        """Test fingerprint without line numbers."""
        snippet = ScoredSnippet(
            file_path="file.py",
            line_start=None,
            line_end=None,
            excerpt="test",
            fts_score=0.5,
            mtime_utc=datetime.now(timezone.utc),
            confidence=0.5
        )
        assert _fingerprint(snippet) == "file.py"
    
    def test_build_prompt_uses_top3_only(self):
        """Test that only top-3 snippets are used in prompts."""
        # Create 5 snippets
        now = datetime.now(timezone.utc)
        many_snippets = [
            ScoredSnippet(
                file_path=f"file{i}.py",
                excerpt=f"content {i}",
                fts_score=0.9 - (i * 0.1),
                mtime_utc=now,
                confidence=0.9 - (i * 0.1)
            )
            for i in range(5)
        ]
        
        prompt = build_prompt("test", many_snippets, Mode.STRICT)
        
        # Only first 3 should appear
        assert "file0.py" in prompt
        assert "file1.py" in prompt
        assert "file2.py" in prompt
        assert "file3.py" not in prompt
        assert "file4.py" not in prompt


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
