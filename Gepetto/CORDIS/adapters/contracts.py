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



# ---
# Header_Standard: "V1.3"
# Title: "contracts"
# DocType: "Code"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Adapters.Contracts"
# FilePath: "Gepetto/CORDIS/adapters/contracts.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "c0b63d031186738552357f7f340ffce7"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---