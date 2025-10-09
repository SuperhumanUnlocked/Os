"""
CORDIS Phase 2 - Adapter Contracts
Typed dataclasses for adapter communication
"""
from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True, slots=True)
class CrawlerResult:
    """Result from crawler adapter"""
    text: str
    title: str
    url: str
    fetched_at: datetime

@dataclass(frozen=True, slots=True)
class SummaryResult:
    """Result from summarizer adapter"""
    summary: str
    tokens_used: int
    latency_ms: float
    model: str

@dataclass(frozen=True, slots=True)
class PersistResult:
    """Result from persister adapter"""
    node_id: str
    source_id: str