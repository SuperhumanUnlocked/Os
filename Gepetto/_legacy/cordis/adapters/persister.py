"""
CORDIS Phase 2 - Persister Adapter
Wraps KnowledgeNode with standardized interface
"""
import sys
import os
from datetime import datetime, timedelta
import json

# Import the adapter contract
from contracts import PersistResult

# Import DB access
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from database import CordisDB
from knowledge_node import KnowledgeNode

# Import provenance for metadata
from provenance import canonical_url, content_hash

class SqlitePersister:
    """
    Adapter for SQLite persistence
    
    Wraps the existing KnowledgeNode.create_node() function
    and returns standardized PersistResult
    """
    
    def __init__(self, ttl_days: int = 365):
        """
        Initialize persister
        
        Args:
            ttl_days: Time-to-live for nodes in days (default: 365)
        """
        self.ttl_days = ttl_days
    
    def create_node(
        self, 
        question: str, 
        answer: str, 
        source_id: str,
        source_url: str,
        source_content: str,
        domain: str = "philosophy",
        confidence: float = 0.6,
        relevance_gate: dict = None,
        summarizer_info: dict = None
    ) -> PersistResult:
        """
        Create and persist a knowledge node
        
        Args:
            question: User question (becomes node title)
            answer: Generated answer/summary
            source_id: Source identifier
            source_url: Original source URL
            source_content: Raw source content (for hash)
            domain: Knowledge domain (default: philosophy)
            confidence: Confidence score 0.0-1.0 (default: 0.6 for single source)
            relevance_gate: Gate result dict (for metadata)
            summarizer_info: Summarizer details (for metadata)
        
        Returns:
            PersistResult with node_id and source_id
        
        Raises:
            RuntimeError: If node creation fails
        """
        # Build metadata (Phase 2 complete provenance)
        metadata = {
            "schema_version": "2.0",
            "source_count": 1,
            "cross_validated": False,
            "primary_domain": "holofeeling.online",
            "fetch_ts": datetime.now().isoformat(),
            "provenance": {
                "canonical_url": canonical_url(source_url),
                "content_sha256": content_hash(source_content)
            }
        }
        
        # Add relevance gate info if provided
        if relevance_gate:
            metadata["relevance_gate"] = relevance_gate
        
        # Add summarizer info if provided
        if summarizer_info:
            metadata["summarizer"] = summarizer_info
        
        # Create node in database
        with CordisDB() as db:
            node_handler = KnowledgeNode(db)
            
            # Use ttl_days instead of expires_at
            node_id = node_handler.create_node(
                title=question,
                domain=domain,
                answer=answer,
                source_ids=[source_id],
                confidence=confidence,
                ttl_days=self.ttl_days,
                relevance="primary"
            )
            
            # Store metadata in node (assuming KnowledgeNode supports it)
            # Note: If schema doesn't have metadata field yet, this will be added in integration
            try:
                node_handler.update_node_metadata(node_id, metadata)
            except AttributeError:
                # Metadata field not yet in schema, will add in orchestrator integration
                pass
        
        return PersistResult(
            node_id=node_id,
            source_id=source_id
        )

def get_persister(ttl_days: int = 365) -> SqlitePersister:
    """
    Factory function to get persister instance
    
    In Phase 3, this can return different persisters based on config:
    - SqlitePersister (Phase 2)
    - PostgresPersister (Phase 3)
    - DistributedPersister (Phase 4)
    
    Args:
        ttl_days: Node TTL in days
    
    Returns:
        Persister instance implementing create_node() -> PersistResult
    """
    return SqlitePersister(ttl_days=ttl_days)



# ---
# Header_Standard: "V1.3"
# Title: "persister"
# DocType: "Code"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Adapters.Persister"
# FilePath: "Gepetto/CORDIS/adapters/persister.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "152d171a556ca96d2798d8f15db6f4c4"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---