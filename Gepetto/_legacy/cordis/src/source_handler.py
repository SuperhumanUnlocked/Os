"""
CORDIS Source Handler
Manages source documents (raw material)
"""
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List
from urllib.parse import urlparse

from config import SOURCES_DIR, SOURCE_STATUS
from database import CordisDB

class SourceHandler:
    """Handles source document storage and retrieval"""
    
    def __init__(self, db: CordisDB):
        self.db = db
        
    @staticmethod
    def generate_source_id(url: str) -> str:
        """Generate 8-character hash from URL"""
        hash_obj = hashlib.sha256(url.encode())
        return hash_obj.hexdigest()[:8]
    
    @staticmethod
    def extract_domain(url: str) -> str:
        """Extract domain from URL"""
        parsed = urlparse(url)
        return parsed.netloc
    
    @staticmethod
    def hash_content(content: str) -> str:
        """Generate SHA256 hash of content"""
        return hashlib.sha256(content.encode()).hexdigest()
    
    def save_source(
        self,
        url: str,
        content: str,
        title: Optional[str] = None,
        status: str = "valid",
        content_type: str = "text/html"
    ) -> str:
        """
        Save a source document
        
        Args:
            url: Source URL
            content: Raw content (HTML, text, etc.)
            title: Optional page title
            status: valid|invalid|pending
            content_type: MIME type
            
        Returns:
            source_id
        """
        # Generate IDs and hashes
        source_id = self.generate_source_id(url)
        domain = self.extract_domain(url)
        content_hash = self.hash_content(content)
        fetched_at = datetime.now().isoformat()
        
        # Validate status
        if status not in SOURCE_STATUS:
            raise ValueError(f"Invalid status: {status}")
        
        # Save raw content to file
        content_file = SOURCES_DIR / f"{source_id}.txt"
        with open(content_file, 'w', encoding='utf-8') as f:
            f.write(content)
        
        # Save metadata to database
        self.db.execute("""
            INSERT OR REPLACE INTO sources 
            (source_id, url, domain, title, content_hash, fetched_at, status, content_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (source_id, url, domain, title, content_hash, fetched_at, status, content_type))
        
        self.db.commit()
        
        print(f"✅ Source saved: {source_id} ({domain})")
        return source_id
    
    def get_source(self, source_id: str) -> Optional[Dict]:
        """
        Retrieve source metadata
        
        Args:
            source_id: Source identifier
            
        Returns:
            Dict with source metadata or None
        """
        cursor = self.db.execute(
            "SELECT * FROM sources WHERE source_id = ?",
            (source_id,)
        )
        row = cursor.fetchone()
        
        if row:
            return dict(row)
        return None
    
    def get_source_content(self, source_id: str) -> Optional[str]:
        """
        Retrieve source raw content from file
        
        Args:
            source_id: Source identifier
            
        Returns:
            Content string or None
        """
        content_file = SOURCES_DIR / f"{source_id}.txt"
        
        if content_file.exists():
            with open(content_file, 'r', encoding='utf-8') as f:
                return f.read()
        return None
    
    def search_sources(self, domain: Optional[str] = None) -> List[Dict]:
        """
        Search sources by domain
        
        Args:
            domain: Optional domain filter
            
        Returns:
            List of source metadata dicts
        """
        if domain:
            cursor = self.db.execute(
                "SELECT * FROM sources WHERE domain = ? ORDER BY fetched_at DESC",
                (domain,)
            )
        else:
            cursor = self.db.execute(
                "SELECT * FROM sources ORDER BY fetched_at DESC"
            )
        
        return [dict(row) for row in cursor.fetchall()]
    
    def delete_source(self, source_id: str) -> bool:
        """
        Delete a source (metadata + file)
        
        Args:
            source_id: Source identifier
            
        Returns:
            True if deleted, False if not found
        """
        # Check if exists
        if not self.get_source(source_id):
            return False
        
        # Delete file
        content_file = SOURCES_DIR / f"{source_id}.txt"
        if content_file.exists():
            content_file.unlink()
        
        # Delete from database
        self.db.execute("DELETE FROM sources WHERE source_id = ?", (source_id,))
        self.db.commit()
        
        print(f"✅ Source deleted: {source_id}")
        return True



# ---
# Header_Standard: "V1.3"
# Title: "source_handler"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.Storage.SourceHandler"
# FilePath: "Gepetto/CORDIS/src/source_handler.py"
# Layer: "Storage"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "8f61abf5cfbcf832876a848037f2ac0e"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---