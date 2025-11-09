# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Data Models Smoke Test"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Types.Test"
# FilePath: "Gepetto/tests/WorkerBee/test_types_models.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Smoke tests for Worker Bee Pydantic models: instantiation, validation, TZ handling, conlist bounds."
# Version: "1.0.0"
# DocID: "workerbeetypestest000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.WorkerBee.Types"
# DependsOn:
#   - "pip:pytest@7.0+"
#   - "pip:pydantic@2.0+"
# ---
"""
Worker Bee Core - Data Models Smoke Tests

Tests model instantiation, validation rules, and TZ-aware datetime handling.
Validates frozen model behavior and conlist length constraints.
"""

import pytest
from datetime import datetime, timezone
from Gepetto.WorkerBee.types import (
    Intent,
    Mode,
    ResponseMode,
    EscalationReason,
    QueryRequest,
    QueryResponse,
    SourceSnippet,
    ScoredSnippet,
    ResponseMetadata,
    OllamaConfig,
    WorkerConfig,
)


# ============================================================================
# Enum Tests
# ============================================================================

def test_enums_instantiate():
    """Test all enums can be instantiated with valid values."""
    assert Intent.SEARCH == "search"
    assert Mode.RAG_LITE == "rag-lite"
    assert ResponseMode.LOCAL == "LOCAL"
    assert EscalationReason.LOW_CONFIDENCE_STUB == "low_confidence_stub"


# ============================================================================
# QueryRequest Tests
# ============================================================================

def test_query_request_valid():
    """Test QueryRequest with valid data."""
    req = QueryRequest(query="Test query", trust_level=3, mode=Mode.RAG_LITE)
    assert req.query == "Test query"
    assert req.trust_level == 3
    assert req.mode == Mode.RAG_LITE
    assert len(req.request_id) == 36  # UUID format


def test_query_request_defaults():
    """Test QueryRequest uses correct defaults."""
    req = QueryRequest(query="Test")
    assert req.trust_level == 3
    assert req.mode == Mode.RAG_LITE


def test_query_request_frozen():
    """Test QueryRequest is immutable (frozen)."""
    req = QueryRequest(query="Test")
    with pytest.raises(Exception):  # ValidationError or AttributeError depending on Pydantic version
        req.query = "Modified"


def test_query_request_extra_forbid():
    """Test QueryRequest rejects unknown fields."""
    with pytest.raises(Exception):  # ValidationError
        QueryRequest(query="Test", unknown_field="value")


def test_query_request_validation():
    """Test QueryRequest field validations."""
    # Empty query
    with pytest.raises(Exception):
        QueryRequest(query="")
    
    # Invalid trust level
    with pytest.raises(Exception):
        QueryRequest(query="Test", trust_level=6)
    
    # Query too long
    with pytest.raises(Exception):
        QueryRequest(query="x" * 2001)


# ============================================================================
# SourceSnippet Tests (TZ-aware datetime)
# ============================================================================

def test_source_snippet_tz_iso_z():
    """Test mtime_utc with ISO 8601 'Z' suffix."""
    snippet = SourceSnippet(
        file_path="test/file.py",
        excerpt="test excerpt",
        fts_score=5.0,
        mtime_utc="2025-11-09T14:20:31Z"
    )
    assert snippet.mtime_utc.tzinfo == timezone.utc
    assert snippet.mtime_utc.year == 2025


def test_source_snippet_tz_iso_offset():
    """Test mtime_utc with ISO 8601 timezone offset."""
    snippet = SourceSnippet(
        file_path="test/file.py",
        excerpt="test excerpt",
        fts_score=5.0,
        mtime_utc="2025-11-09T14:20:31+01:00"
    )
    assert snippet.mtime_utc.tzinfo is not None
    assert snippet.mtime_utc.year == 2025


def test_source_snippet_tz_naive_datetime():
    """Test mtime_utc with naive datetime (should assume UTC)."""
    naive_dt = datetime(2025, 11, 9, 14, 20, 31)
    snippet = SourceSnippet(
        file_path="test/file.py",
        excerpt="test excerpt",
        fts_score=5.0,
        mtime_utc=naive_dt
    )
    assert snippet.mtime_utc.tzinfo == timezone.utc


def test_source_snippet_tz_aware_datetime():
    """Test mtime_utc with already TZ-aware datetime."""
    aware_dt = datetime(2025, 11, 9, 14, 20, 31, tzinfo=timezone.utc)
    snippet = SourceSnippet(
        file_path="test/file.py",
        excerpt="test excerpt",
        fts_score=5.0,
        mtime_utc=aware_dt
    )
    assert snippet.mtime_utc.tzinfo == timezone.utc


def test_source_snippet_tz_invalid_format():
    """Test mtime_utc rejects malformed ISO strings."""
    with pytest.raises(ValueError, match="valid ISO8601"):
        SourceSnippet(
            file_path="test/file.py",
            excerpt="test excerpt",
            fts_score=5.0,
            mtime_utc="2025/11/09"  # Wrong format
        )


def test_source_snippet_frozen():
    """Test SourceSnippet is immutable."""
    snippet = SourceSnippet(
        file_path="test/file.py",
        excerpt="test",
        fts_score=5.0,
        mtime_utc="2025-11-09T14:20:31Z"
    )
    with pytest.raises(Exception):
        snippet.excerpt = "modified"


def test_source_snippet_repr_no_excerpt():
    """Test repr excludes long excerpt field (repr=False)."""
    snippet = SourceSnippet(
        file_path="test/file.py",
        excerpt="x" * 500,
        fts_score=5.0,
        mtime_utc="2025-11-09T14:20:31Z"
    )
    repr_str = repr(snippet)
    # repr=False should prevent excerpt from appearing in repr
    assert "excerpt" not in repr_str or len(repr_str) < 600


# ============================================================================
# ScoredSnippet Tests
# ============================================================================

def test_scored_snippet_valid():
    """Test ScoredSnippet with confidence score."""
    scored = ScoredSnippet(
        file_path="test/file.py",
        excerpt="test",
        fts_score=5.0,
        mtime_utc="2025-11-09T14:20:31Z",
        confidence=0.85
    )
    assert scored.confidence == 0.85
    assert scored.fts_score == 5.0


def test_scored_snippet_confidence_bounds():
    """Test confidence score validation (0-1 range)."""
    with pytest.raises(Exception):
        ScoredSnippet(
            file_path="test/file.py",
            excerpt="test",
            fts_score=5.0,
            mtime_utc="2025-11-09T14:20:31Z",
            confidence=1.5  # Invalid
        )


# ============================================================================
# QueryResponse Tests (conlist validation)
# ============================================================================

def test_query_response_valid():
    """Test QueryResponse with valid data."""
    metadata = ResponseMetadata(
        request_id="test-123",
        duration_ms=1000,
        snippet_count=3
    )
    response = QueryResponse(
        answer="Test answer",
        mode=ResponseMode.LOCAL,
        confidence=0.85,
        sources=[
            SourceSnippet(
                file_path="test.py",
                excerpt="test",
                fts_score=5.0,
                mtime_utc="2025-11-09T14:20:31Z"
            )
        ],
        metadata=metadata
    )
    assert response.answer == "Test answer"
    assert response.mode == ResponseMode.LOCAL
    assert len(response.sources) == 1


def test_query_response_sources_max_length():
    """Test sources list enforces max length (10)."""
    metadata = ResponseMetadata(
        request_id="test-123",
        duration_ms=1000,
        snippet_count=11
    )
    
    # Create 11 snippets (over limit)
    snippets = [
        SourceSnippet(
            file_path=f"test{i}.py",
            excerpt="test",
            fts_score=5.0,
            mtime_utc="2025-11-09T14:20:31Z"
        )
        for i in range(11)
    ]
    
    with pytest.raises(Exception):  # ValidationError
        QueryResponse(
            answer="Test",
            mode=ResponseMode.LOCAL,
            confidence=0.8,
            sources=snippets,
            metadata=metadata
        )


def test_query_response_frozen():
    """Test QueryResponse is immutable."""
    metadata = ResponseMetadata(
        request_id="test-123",
        duration_ms=1000,
        snippet_count=0
    )
    response = QueryResponse(
        answer="Test",
        mode=ResponseMode.LOCAL,
        confidence=0.8,
        sources=[],
        metadata=metadata
    )
    with pytest.raises(Exception):
        response.answer = "Modified"


# ============================================================================
# Config Tests
# ============================================================================

def test_ollama_config_valid():
    """Test OllamaConfig with valid data."""
    config = OllamaConfig(
        primary="qwen2.5:32b",
        fallback=["llama3.1:8b"],
        timeout_ms=30000,
        temperature=0.7
    )
    assert config.primary == "qwen2.5:32b"
    assert len(config.fallback) == 1


def test_worker_config_valid():
    """Test WorkerConfig with valid OllamaConfig."""
    ollama_cfg = OllamaConfig(
        primary="qwen2.5:32b",
        fallback=[]
    )
    worker_cfg = WorkerConfig(
        cordis_url="http://localhost:8081",
        ollama=ollama_cfg,
        confidence_threshold=0.7
    )
    assert worker_cfg.confidence_threshold == 0.7
    assert worker_cfg.ollama.primary == "qwen2.5:32b"


def test_worker_config_defaults():
    """Test WorkerConfig uses correct defaults."""
    ollama_cfg = OllamaConfig(primary="test")
    worker_cfg = WorkerConfig(ollama=ollama_cfg)
    assert worker_cfg.cordis_url == "http://localhost:8081"
    assert worker_cfg.confidence_threshold == 0.7


# ============================================================================
# Metadata Tests
# ============================================================================

def test_response_metadata_escalation_reason_enum():
    """Test ResponseMetadata with typed escalation_reason enum."""
    metadata = ResponseMetadata(
        request_id="test-123",
        duration_ms=1000,
        snippet_count=0,
        escalation_reason=EscalationReason.LOW_CONFIDENCE_STUB
    )
    assert metadata.escalation_reason == EscalationReason.LOW_CONFIDENCE_STUB
    assert metadata.escalation_reason.value == "low_confidence_stub"


def test_response_metadata_escalation_reason_none():
    """Test ResponseMetadata with no escalation_reason."""
    metadata = ResponseMetadata(
        request_id="test-123",
        duration_ms=1000,
        snippet_count=3
    )
    assert metadata.escalation_reason is None
