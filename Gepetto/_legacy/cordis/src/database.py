"""
CORDIS Database Layer
SQLite schema and connection management
"""
import sqlite3
from pathlib import Path
from typing import Optional
from config import DB_PATH

class CordisDB:
    """Database connection and schema management"""
    
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or DB_PATH
        self.conn = None
        
    def __enter__(self):
        self.connect()
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        
    def connect(self):
        """Establish database connection"""
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row  # Access columns by name
        return self.conn
        
    def close(self):
        """Close database connection"""
        if self.conn:
            self.conn.close()
            
    def init_schema(self):
        """Create tables if they don't exist"""
        cursor = self.conn.cursor()
        
        # Table 1: sources
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                source_id TEXT PRIMARY KEY,
                url TEXT NOT NULL UNIQUE,
                domain TEXT NOT NULL,
                title TEXT,
                content_hash TEXT NOT NULL,
                fetched_at TIMESTAMP NOT NULL,
                status TEXT DEFAULT 'valid',
                content_type TEXT DEFAULT 'text/html'
            )
        """)
        
        # Table 2: nodes
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS nodes (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                domain TEXT NOT NULL,
                answer TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL,
                expires_at TIMESTAMP,
                confidence REAL DEFAULT 1.0,
                schema_version TEXT DEFAULT '1.0'
            )
        """)
        
        # Table 3: node_sources (many-to-many relationship)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS node_sources (
                node_id TEXT NOT NULL,
                source_id TEXT NOT NULL,
                relevance TEXT DEFAULT 'primary',
                FOREIGN KEY (node_id) REFERENCES nodes(id),
                FOREIGN KEY (source_id) REFERENCES sources(source_id),
                PRIMARY KEY (node_id, source_id)
            )
        """)
        
        # Create indexes for faster queries
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_nodes_domain 
            ON nodes(domain)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_nodes_title 
            ON nodes(title)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_sources_domain 
            ON sources(domain)
        """)
        
        self.conn.commit()
        print(f"✅ Database schema initialized: {self.db_path}")
        
    def execute(self, query: str, params: tuple = ()):
        """Execute a query and return cursor"""
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        return cursor
        
    def commit(self):
        """Commit transaction"""
        self.conn.commit()
        
    def rollback(self):
        """Rollback transaction"""
        self.conn.rollback()

# Convenience function
def get_db() -> CordisDB:
    """Get database connection"""
    db = CordisDB()
    db.connect()
    return db

# Initialize on import
if __name__ == "__main__":
    with CordisDB() as db:
        db.init_schema()



# ---
# Header_Standard: "V1.3"
# Title: "database"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.Storage.Database"
# FilePath: "Gepetto/CORDIS/src/database.py"
# Layer: "Storage"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "ae499b28978fa0d21756f344a6e8f7b8"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---