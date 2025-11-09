# ---
# Header_Standard: "V1.4"
# Title: "Worker Bee Core Data Models"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.WorkerBee.Types"
# FilePath: "Gepetto/WorkerBee/types.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created: "2025-11-09"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Pydantic models for Worker Bee Core: QueryRequest, QueryResponse, SourceSnippet, ResponseMetadata, Intent enum."
# Version: "1.0.2"
# DocID: "workerbeetypes0000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pydantic@2.0+"
# ---
"""
Worker Bee Core - Data Models

Pydantic models for request/response types used by Worker Bee Core.
Ensures type safety and validation across the state machine pipeline.

Key Features:
- TZ-aware datetime validation for mtime_utc (enforces UTC)
- conlist() for guaranteed list length validation
- Enums for type safety (Intent, Mode, ResponseMode, EscalationReason)
- Frozen models with extra='forbid' for immutability and typo protection
- Field validators for robust parsing
"""

from pydantic import BaseModel, Field, ConfigDict, field_validator
from pydantic.types import conlist
from typing import Optional, List
from uuid import uuid4
from datetime import datetime, timezone
from enum import Enum


# ============================================================================
# Enums
# ============================================================================

class Intent(str, Enum):
    """Intent classification for query routing."""
    SEARCH = "search"
    EXPLAIN = "explain"
    LIST = "list"
    DESIGN = "design"
    GENERAL = "general"


class Mode(str, Enum):
    """Query processing mode."""
    RAG_LITE = "rag-lite"  # Conversational, sources as context
    STRICT = "strict"       # Formal, bulleted source fingerprints


class ResponseMode(str, Enum):
    """Response type: local or escalation."""
    LOCAL = "LOCAL"
    ESCALATE = "ESCALATE"


class EscalationReason(str, Enum):
    """Reason for query escalation or special handling."""
    LOW_CONFIDENCE_STUB = "low_confidence_stub"      # Confidence < 0.7, trust >= 3
    DENIED_STUB = "denied_stub"                       # Confidence < 0.7, trust < 3 (forced local)
    NO_CONTEXT_FAIL_OPEN = "no_context_fail_open"    # No snippets found, fail-open to local
    MODELS_UNAVAILABLE = "models_unavailable"         # All Ollama models failed


# ============================================================================
# Request Models
# ============================================================================

class QueryRequest(BaseModel):
    """
    Request model for Worker Bee query processing.
    
    Attributes:
        query: Natural language query string
        trust_level: Trust level (1-5), controls escalation policy
        mode: Processing mode (rag-lite or strict)
        request_id: Unique request identifier (auto-generated)
    """
    query: str = Field(..., min_length=1, max_length=2000, description="User query")
    trust_level: int = Field(default=3, ge=1, le=5, description="Trust level (1-5)")
    mode: Mode = Field(default=Mode.RAG_LITE, description="Processing mode")
    request_id: str = Field(
        default_factory=lambda: str(uuid4()),
        description="Unique request ID"
    )
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid',
        json_schema_extra={
            "example": {
                "query": "What is the CORDIS ingestion pipeline?",
                "trust_level": 3,
                "mode": "rag-lite",
                "request_id": "550e8400-e29b-41d4-a716-446655440000"
            }
        }
    )


# ============================================================================
# Source Models
# ============================================================================

class SourceSnippet(BaseModel):
    """
    Snippet from CORDIS knowledge base.
    
    Attributes:
        file_path: Relative path from D:/ai root
        line_start: Starting line number (1-indexed, optional)
        line_end: Ending line number (1-indexed, optional)
        excerpt: Text snippet (max 500 chars, must match ingestion extractor limit)
        fts_score: Full-text search relevance score
        mtime_utc: Last modification timestamp (UTC-aware datetime)
    
    Note:
        mtime_utc is automatically converted to UTC-aware datetime.
        Accepts ISO 8601 strings with 'Z' or timezone offset (e.g., "2025-11-09T14:20:31Z").
        Naive datetimes are assumed UTC and converted automatically.
    """
    file_path: str = Field(..., description="File path relative to D:/ai")
    line_start: Optional[int] = Field(None, ge=1, description="Start line (1-indexed)")
    line_end: Optional[int] = Field(None, ge=1, description="End line (1-indexed)")
    excerpt: str = Field(..., max_length=500, description="Snippet text (max 500 chars)", repr=False)
    fts_score: float = Field(..., ge=0.0, description="FTS relevance score")
    mtime_utc: datetime = Field(..., description="Last modified (UTC-aware)")
    
    @field_validator("mtime_utc", mode="before")
    @classmethod
    def ensure_tz_aware(cls, v):
        """
        Ensure mtime_utc is timezone-aware (UTC).
        
        Handles:
        - ISO 8601 strings with 'Z' or timezone offset
        - Naive datetime objects (assumes UTC)
        - Already timezone-aware datetime objects (passthrough)
        
        Raises:
            ValueError: If ISO string is malformed
            TypeError: If value is not a string or datetime
        """
        if isinstance(v, str):
            try:
                # Parse ISO 8601, handle 'Z' suffix
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except (ValueError, AttributeError) as e:
                raise ValueError(
                    f"mtime_utc must be valid ISO8601 string (e.g., '2025-11-09T14:20:31Z'), got '{v}'"
                ) from e
        
        if isinstance(v, datetime):
            # Naive datetime → assume UTC
            return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        
        raise TypeError(f"mtime_utc must be ISO8601 string or datetime, got {type(v)}")
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid',
        json_schema_extra={
            "example": {
                "file_path": "Gepetto/CORDIS/tools/file_scanner.py",
                "line_start": 42,
                "line_end": 58,
                "excerpt": "def scan_directory(path: str) -> List[str]...",
                "fts_score": 8.5,
                "mtime_utc": "2025-11-09T14:20:31Z"
            }
        }
    )


class ScoredSnippet(SourceSnippet):
    """
    SourceSnippet with calculated confidence score.
    
    Additional Attributes:
        confidence: Combined score (relevance + freshness), range [0, 1]
    """
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score")
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid'
    )


# ============================================================================
# Response Models
# ============================================================================

class ResponseMetadata(BaseModel):
    """
    Metadata for query response.
    
    Attributes:
        request_id: Original request ID (for correlation)
        duration_ms: Processing duration in milliseconds
        model_used: Ollama model used (if LOCAL mode)
        snippet_count: Number of snippets retrieved from CORDIS
        escalation_reason: Reason for escalation (if ESCALATE mode or special handling)
    """
    request_id: str = Field(..., description="Request correlation ID")
    duration_ms: int = Field(..., ge=0, description="Processing time (ms)")
    model_used: Optional[str] = Field(None, description="Ollama model name")
    snippet_count: int = Field(..., ge=0, description="Retrieved snippet count")
    escalation_reason: Optional[EscalationReason] = Field(
        None,
        description="Escalation reason (typed enum)"
    )
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid'
    )


class QueryResponse(BaseModel):
    """
    Response model for Worker Bee query processing.
    
    Attributes:
        answer: Generated answer text
        mode: Response mode (LOCAL or ESCALATE)
        confidence: Confidence score [0, 1]
        sources: List of source snippets used (max 10, typically top 3 displayed)
        metadata: Response metadata
    """
    answer: str = Field(..., min_length=1, description="Generated answer", repr=False)
    mode: ResponseMode = Field(..., description="Response mode")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score")
    sources: conlist(SourceSnippet, min_length=0, max_length=10) = Field(
        default_factory=list,
        description="Source snippets (max 10)"
    )
    metadata: ResponseMetadata = Field(..., description="Response metadata")
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid',
        json_schema_extra={
            "example": {
                "answer": "The CORDIS ingestion pipeline consists of 7 modules...",
                "mode": "LOCAL",
                "confidence": 0.85,
                "sources": [
                    {
                        "file_path": "Gepetto/CORDIS/tools/ingest_gepetto.py",
                        "line_start": 1,
                        "line_end": 50,
                        "excerpt": "Main ingestion orchestrator...",
                        "fts_score": 9.2,
                        "mtime_utc": "2025-11-07T10:15:00Z"
                    }
                ],
                "metadata": {
                    "request_id": "550e8400-e29b-41d4-a716-446655440000",
                    "duration_ms": 1250,
                    "model_used": "qwen2.5:32b-instruct-q4_K_M",
                    "snippet_count": 3,
                    "escalation_reason": None
                }
            }
        }
    )


# ============================================================================
# Config Models
# ============================================================================

class OllamaConfig(BaseModel):
    """
    Ollama client configuration.
    
    Loaded from System/gateway/config/worker_policy.yaml (read-only in WP-3).
    """
    primary: str = Field(..., description="Primary Ollama model")
    fallback: List[str] = Field(default_factory=list, description="Fallback models")
    timeout_ms: int = Field(default=30000, ge=1000, description="Timeout (ms)")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0, description="Temperature")
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid'
    )


class WorkerConfig(BaseModel):
    """
    Worker Bee Core configuration.
    
    Attributes:
        cordis_url: CORDIS API base URL
        ollama: Ollama configuration
        confidence_threshold: Threshold for escalation decision (default: 0.7)
    """
    cordis_url: str = Field(default="http://localhost:8081", description="CORDIS API URL")
    ollama: OllamaConfig = Field(..., description="Ollama configuration")
    confidence_threshold: float = Field(default=0.7, ge=0.0, le=1.0, description="Escalation threshold")
    
    model_config = ConfigDict(
        frozen=True,
        extra='forbid'
    )


# ============================================================================
# Exports
# ============================================================================

__all__ = [
    # Enums
    "Intent",
    "Mode",
    "ResponseMode",
    "EscalationReason",
    # Request/Response
    "QueryRequest",
    "QueryResponse",
    # Sources
    "SourceSnippet",
    "ScoredSnippet",
    # Metadata
    "ResponseMetadata",
    # Config
    "OllamaConfig",
    "WorkerConfig",
]

# Note: INTENT_TOPK_MAP moved to intents.py (where it's used)
