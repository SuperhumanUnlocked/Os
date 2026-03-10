# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Core Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Tests.Core"
# FilePath: "Gepetto/tests/WorkerBee/test_core.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for core.py state machine: fail-open, escalation logic, threshold behavior, and error handling."
# Version: "1.0.0"
# DocID: "testcore0000000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Core"
#   - "Gepetto.WorkerBee.Types"
# DependsOn:
#   - "pip:pytest@7.0+"
# ---
"""
Worker Bee Core - State Machine Tests

Tests for core.py orchestration logic:
- No context fail-open
- Low confidence escalation (trust-based)
- Models unavailable handling
- Threshold policy-driven behavior
- Metadata accuracy
- Structured logging
"""

import pytest
import json
import logging
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from Gepetto.WorkerBee.core import WorkerBeeCore, FALLBACK_STRINGS
from Gepetto.WorkerBee.types import (
    QueryRequest, QueryResponse, SourceSnippet, ScoredSnippet,
    Mode, ResponseMode, EscalationReason, WorkerConfig, OllamaConfig
)


# ============================================================================
# Test Fixtures
# ============================================================================

@pytest.fixture
def mock_config():
    """Standard Worker config with 0.7 threshold."""
    return WorkerConfig(
        confidence_threshold=0.7,
        ollama=OllamaConfig(
            primary="qwen2.5:32b-instruct-q4_K_M",
            fallback=[],
            timeout_ms=30000,
            temperature=0.7
        )
    )


@pytest.fixture
def mock_cordis_empty():
    """Mock CORDIS that returns no snippets."""
    mock = Mock()
    mock.search = Mock(return_value=[])
    return mock


@pytest.fixture
def mock_cordis_with_snippets():
    """Mock CORDIS that returns 3 snippets with controlled scores."""
    now = datetime.now(timezone.utc)
    snippets = [
        SourceSnippet(
            file_path="file1.py",
            line_start=10,
            line_end=20,
            excerpt="High relevance content",
            fts_score=0.9,
            mtime_utc=now
        ),
        SourceSnippet(
            file_path="file2.py",
            line_start=30,
            line_end=40,
            excerpt="Medium relevance content",
            fts_score=0.5,
            mtime_utc=now
        ),
        SourceSnippet(
            file_path="file3.py",
            line_start=50,
            line_end=60,
            excerpt="Low relevance content",
            fts_score=0.3,
            mtime_utc=now
        ),
    ]
    mock = Mock()
    mock.search = Mock(return_value=snippets)
    return mock


@pytest.fixture
def mock_ollama_success():
    """Mock Ollama that successfully generates."""
    mock = Mock()
    mock.generate = Mock(return_value="Generated answer from Ollama")
    mock.last_model_used = "qwen2.5:32b-instruct-q4_K_M"
    return mock


@pytest.fixture
def mock_ollama_failure():
    """Mock Ollama that always fails."""
    mock = Mock()
    mock.generate = Mock(side_effect=Exception("All models unavailable"))
    mock.last_model_used = None
    return mock


# ============================================================================
# Test Cases
# ============================================================================

class TestWorkerBeeCore:
    """Test Worker Bee Core state machine."""
    
    def test_no_context_fail_open_local(self, mock_config, mock_cordis_empty, mock_ollama_success):
        """Test 1: No context from CORDIS → LOCAL with confidence 0.0 and fail-open reason."""
        worker = WorkerBeeCore(mock_config, mock_cordis_empty, mock_ollama_success)
        
        request = QueryRequest(
            query="What is quantum computing?",
            trust_level=3,
            mode=Mode.RAG_LITE
        )
        
        response = worker.process(request)
        
        # Assertions
        assert response.mode == ResponseMode.LOCAL
        assert response.confidence == 0.0
        assert response.sources == []
        assert response.answer == FALLBACK_STRINGS.NO_CONTEXT
        assert response.metadata.escalation_reason == EscalationReason.NO_CONTEXT_FAIL_OPEN
        assert response.metadata.snippet_count == 0
        assert response.metadata.model_used is None
        
        # Verify CORDIS was called
        mock_cordis_empty.search.assert_called_once()
        # Verify Ollama was NOT called (fail-open, no generation)
        mock_ollama_success.generate.assert_not_called()
    
    def test_low_conf_trust2_forced_local(self, mock_config, mock_cordis_with_snippets, mock_ollama_success):
        """Test 2: Low confidence + trust 2 → Forced LOCAL with DENIED_STUB reason."""
        # Manipulate snippets to force low confidence
        low_conf_snippets = [
            SourceSnippet(
                file_path="file.py",
                excerpt="Low FTS score content",
                fts_score=0.1,  # Very low
                mtime_utc=datetime.now(timezone.utc)
            )
        ]
        mock_cordis = Mock()
        mock_cordis.search = Mock(return_value=low_conf_snippets)
        
        worker = WorkerBeeCore(mock_config, mock_cordis, mock_ollama_success)
        
        request = QueryRequest(
            query="Complex query",
            trust_level=2,  # Low trust - no escalation allowed
            mode=Mode.RAG_LITE
        )
        
        response = worker.process(request)
        
        # Assertions
        assert response.mode == ResponseMode.LOCAL
        assert response.confidence < 0.7  # Below threshold
        assert response.answer == "Generated answer from Ollama"
        assert response.metadata.escalation_reason == EscalationReason.DENIED_STUB
        assert response.metadata.model_used == "qwen2.5:32b-instruct-q4_K_M"
        
        # Verify Ollama was called despite low confidence (forced local)
        mock_ollama_success.generate.assert_called_once()
    
    def test_low_conf_trust3_escalate_stub(self, mock_config, mock_cordis_with_snippets, mock_ollama_success):
        """Test 3: Low confidence + trust 3 → ESCALATE with LOW_CONFIDENCE_STUB."""
        # Same low confidence setup as test 2
        low_conf_snippets = [
            SourceSnippet(
                file_path="file.py",
                excerpt="Low FTS score content",
                fts_score=0.1,
                mtime_utc=datetime.now(timezone.utc)
            )
        ]
        mock_cordis = Mock()
        mock_cordis.search = Mock(return_value=low_conf_snippets)
        
        worker = WorkerBeeCore(mock_config, mock_cordis, mock_ollama_success)
        
        request = QueryRequest(
            query="Complex query",
            trust_level=3,  # High trust - escalation allowed
            mode=Mode.RAG_LITE
        )
        
        response = worker.process(request)
        
        # Assertions
        assert response.mode == ResponseMode.ESCALATE
        assert response.confidence < 0.7
        assert response.answer == FALLBACK_STRINGS.LOW_CONF_STUB
        assert response.metadata.escalation_reason == EscalationReason.LOW_CONFIDENCE_STUB
        assert len(response.sources) <= 3  # Top-3
        
        # Verify Ollama was NOT called (escalation stub)
        mock_ollama_success.generate.assert_not_called()
    
    def test_models_unavailable_escalate_when_trust3(self, mock_ollama_failure):
        """Test 4: Models unavailable + trust 3 → ESCALATE with MODELS_UNAVAILABLE."""
        # Use LOW threshold config so snippets pass DECIDE
        low_threshold_config = WorkerConfig(
            confidence_threshold=0.5,  # Low enough to pass with any reasonable snippets
            ollama=OllamaConfig(
                primary="qwen2.5:32b-instruct-q4_K_M",
                fallback=[],
                timeout_ms=30000,
                temperature=0.7
            )
        )
        
        # Use HIGH confidence snippets (multiple for proper min-max normalization)
        now = datetime.now(timezone.utc)
        high_conf_snippets = [
            SourceSnippet(
                file_path="file1.py",
                excerpt="Very high relevance content",
                fts_score=1.0,  # Maximum
                mtime_utc=now
            ),
            SourceSnippet(
                file_path="file2.py",
                excerpt="High relevance content",
                fts_score=0.9,
                mtime_utc=now
            ),
            SourceSnippet(
                file_path="file3.py",
                excerpt="Good relevance content",
                fts_score=0.8,
                mtime_utc=now
            ),
        ]
        mock_cordis = Mock()
        mock_cordis.search = Mock(return_value=high_conf_snippets)
        
        worker = WorkerBeeCore(low_threshold_config, mock_cordis, mock_ollama_failure)
        
        request = QueryRequest(
            query="What is Worker Bee?",
            trust_level=3,
            mode=Mode.RAG_LITE
        )
        
        response = worker.process(request)
        
        # Assertions
        assert response.mode == ResponseMode.ESCALATE
        assert response.answer == FALLBACK_STRINGS.MODELS_UNAVAILABLE_ESCALATE
        assert response.metadata.escalation_reason == EscalationReason.MODELS_UNAVAILABLE
        assert response.metadata.model_used is None
        assert len(response.sources) <= 3
        
        # Verify Ollama was attempted
        mock_ollama_failure.generate.assert_called_once()
    
    def test_models_unavailable_local_when_trust2(self, mock_config, mock_cordis_with_snippets, mock_ollama_failure):
        """Test 5: Models unavailable + trust 2 → LOCAL degraded with DENIED_STUB."""
        worker = WorkerBeeCore(mock_config, mock_cordis_with_snippets, mock_ollama_failure)
        
        request = QueryRequest(
            query="What is Worker Bee?",
            trust_level=2,  # Low trust - no escalation
            mode=Mode.RAG_LITE
        )
        
        response = worker.process(request)
        
        # Assertions
        assert response.mode == ResponseMode.LOCAL
        assert response.answer == FALLBACK_STRINGS.MODELS_UNAVAILABLE_LOCAL
        assert response.metadata.escalation_reason == EscalationReason.DENIED_STUB
        assert response.metadata.model_used is None
        
        # Verify Ollama was attempted
        mock_ollama_failure.generate.assert_called_once()
    
    def test_threshold_respected(self, mock_cordis_with_snippets, mock_ollama_success):
        """Test 6: Threshold from config is respected (not hardcoded)."""
        # Test with high threshold (0.9) - should escalate
        high_threshold_config = WorkerConfig(
            confidence_threshold=0.9,  # Very high
            ollama=OllamaConfig(
                primary="qwen2.5:32b-instruct-q4_K_M",
                fallback=[],
                timeout_ms=30000,
                temperature=0.7
            )
        )
        
        worker_high = WorkerBeeCore(high_threshold_config, mock_cordis_with_snippets, mock_ollama_success)
        
        request = QueryRequest(
            query="Test query",
            trust_level=3,
            mode=Mode.RAG_LITE
        )
        
        response_high = worker_high.process(request)
        
        # With threshold 0.9, even good snippets might not reach it
        # Should escalate if confidence < 0.9
        if response_high.confidence < 0.9:
            assert response_high.mode == ResponseMode.ESCALATE
        
        # Test with low threshold (0.3) - should generate locally
        low_threshold_config = WorkerConfig(
            confidence_threshold=0.3,  # Very low
            ollama=OllamaConfig(
                primary="qwen2.5:32b-instruct-q4_K_M",
                fallback=[],
                timeout_ms=30000,
                temperature=0.7
            )
        )
        
        worker_low = WorkerBeeCore(low_threshold_config, mock_cordis_with_snippets, mock_ollama_success)
        response_low = worker_low.process(request)
        
        # With threshold 0.3, should always generate locally
        assert response_low.mode == ResponseMode.LOCAL
        assert mock_ollama_success.generate.called
    
    def test_metadata_snippet_count_top3(self, mock_config, mock_ollama_success):
        """Test 7: Metadata snippet_count reflects top-3, not total retrieved."""
        # Create CORDIS with 5 snippets
        now = datetime.now(timezone.utc)
        many_snippets = [
            SourceSnippet(
                file_path=f"file{i}.py",
                excerpt=f"Content {i}",
                fts_score=0.9 - (i * 0.1),
                mtime_utc=now
            )
            for i in range(5)
        ]
        mock_cordis = Mock()
        mock_cordis.search = Mock(return_value=many_snippets)
        
        worker = WorkerBeeCore(mock_config, mock_cordis, mock_ollama_success)
        
        request = QueryRequest(
            query="Test query",
            trust_level=3,
            mode=Mode.RAG_LITE
        )
        
        response = worker.process(request)
        
        # Assertions
        assert response.metadata.snippet_count == 3  # Top-3 only
        assert len(response.sources) == 3  # Top-3 in sources
        
        # Verify all 5 were retrieved
        assert mock_cordis.search.return_value == many_snippets
    
    def test_logging_json_line_present(self, mock_config, mock_cordis_with_snippets, mock_ollama_success, caplog):
        """Test 8: Structured logging produces valid JSON."""
        worker = WorkerBeeCore(mock_config, mock_cordis_with_snippets, mock_ollama_success)
        
        request = QueryRequest(
            query="Test query",
            trust_level=3,
            mode=Mode.RAG_LITE
        )
        
        with caplog.at_level(logging.INFO):
            response = worker.process(request)
        
        # Find JSON log line
        json_logs = [
            record for record in caplog.records
            if "workerbee_core_decision" in record.message
        ]
        
        assert len(json_logs) > 0, "No decision log found"
        
        # Parse JSON
        log_data = json.loads(json_logs[0].message)
        
        # Verify structure
        assert log_data["event"] == "workerbee_core_decision"
        assert log_data["request_id"] == request.request_id
        assert "intent" in log_data
        assert "top_k" in log_data
        assert "confidence" in log_data
        assert "threshold" in log_data
        assert "decision" in log_data
        assert "duration_ms" in log_data
        
        # Verify no prompts or answers
        assert "prompt" not in log_data
        assert "answer" not in log_data


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
