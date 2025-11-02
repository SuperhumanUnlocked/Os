"""
CORDIS Phase 2 - Provenance & Content Addressing
URL normalization and content-addressable source IDs
"""
import hashlib
import unicodedata
from urllib.parse import urlparse, parse_qs, urlencode

# Allowed query parameters (empty for Holofeeling, extend in Phase 3)
ALLOWED_QUERY_PARAMS = set()

def canonical_url(url: str) -> str:
    """
    Normalize URL for consistent hashing and deduplication
    
    Normalization Rules:
    1. Unicode NFKC normalization
    2. Force https scheme
    3. Lowercase host
    4. Strip 'www.' prefix
    5. Remove trailing slash (except root /)
    6. Replace 'index.html' with /
    7. Whitelist query parameters (drop all others)
    8. Remove fragment (#)
    
    Args:
        url: Raw URL string
    
    Returns:
        Canonical URL string
    
    Examples:
        >>> canonical_url("https://www.holofeeling.online/gematrie/")
        'https://holofeeling.online/gematrie'
        
        >>> canonical_url("http://Holofeeling.Online/index.html")
        'https://holofeeling.online/'
        
        >>> canonical_url("https://holofeeling.online/page?utm_source=fb&id=123#section")
        'https://holofeeling.online/page'
    """
    if not url:
        raise ValueError("URL cannot be empty")
    
    # Unicode normalization
    url = unicodedata.normalize('NFKC', url)
    
    # Parse URL
    try:
        parsed = urlparse(url)
    except Exception as e:
        raise ValueError(f"Invalid URL: {e}")
    
    if not parsed.netloc:
        raise ValueError("URL must have a domain")
    
    # Normalize host: lowercase, strip www.
    host = parsed.netloc.lower()
    if host.startswith('www.'):
        host = host[4:]
    
    # Normalize path
    path = parsed.path or '/'
    
    # Remove index.html
    if path.endswith('index.html'):
        path = path[:-10] or '/'
    elif path.endswith('index.htm'):
        path = path[:-9] or '/'
    
    # Remove trailing slash (except root)
    if len(path) > 1 and path.endswith('/'):
        path = path[:-1]
    
    # Filter query parameters (whitelist only)
    if parsed.query and ALLOWED_QUERY_PARAMS:
        query_dict = parse_qs(parsed.query)
        filtered_query = {k: v for k, v in query_dict.items() if k in ALLOWED_QUERY_PARAMS}
        sorted_query = urlencode(sorted(filtered_query.items()))
    else:
        sorted_query = ""
    
    # Reconstruct URL (force https, no fragment)
    canonical = f"https://{host}{path}"
    if sorted_query:
        canonical += f"?{sorted_query}"
    
    return canonical

def generate_source_id(url: str, content: str) -> str:
    """
    Generate content-addressable source ID
    
    Formula: sha256(canonical_url + "|" + sha256(content))[:8]
    
    This ensures:
    - Same URL + same content → same ID (idempotent)
    - Same URL + different content → different ID
    - Different URL + same content → different ID
    
    Args:
        url: Source URL
        content: Source text content
    
    Returns:
        8-character hex source ID
    
    Examples:
        >>> generate_source_id("https://example.com/page", "Hello world")
        'a3b2c1d4'  # Deterministic hash
    """
    if not url or not content:
        raise ValueError("URL and content cannot be empty")
    
    # Canonicalize URL
    try:
        canon = canonical_url(url)
    except ValueError as e:
        raise ValueError(f"Cannot generate source_id: {e}")
    
    # Hash content
    content_hash = hashlib.sha256(content.encode('utf-8')).hexdigest()
    
    # Combine and hash
    combined = f"{canon}|{content_hash}"
    source_id = hashlib.sha256(combined.encode('utf-8')).hexdigest()[:8]
    
    return source_id

def content_hash(content: str) -> str:
    """
    Generate SHA256 hash of content
    
    Used for:
    - Deduplication
    - Change detection
    - Metadata storage
    
    Args:
        content: Text content
    
    Returns:
        Full SHA256 hex digest
    """
    if not content:
        raise ValueError("Content cannot be empty")
    
    return hashlib.sha256(content.encode('utf-8')).hexdigest()



# ---
# Header_Standard: "V1.3"
# Title: "provenance"
# DocType: "Code"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Data.Provenance"
# FilePath: "Gepetto/CORDIS/adapters/provenance.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "b19d03bcc8bd2c5a8f323f1adbb76a2e"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---