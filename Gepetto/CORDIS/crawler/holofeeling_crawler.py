"""
CORDIS Holofeeling Crawler
Phase 1: Direct URL ingestion only (no search)
"""
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse
import sys
import os

# Add parent dir to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from database import CordisDB
from source_handler import SourceHandler

ALLOWED_DOMAIN = "holofeeling.online"

def is_valid_url(url: str) -> bool:
    """Check if URL is from allowed domain"""
    try:
        parsed = urlparse(url)
        return parsed.netloc == ALLOWED_DOMAIN
    except:
        return False

def extract_text_from_html(html: str) -> str:
    """Extract clean text from HTML"""
    soup = BeautifulSoup(html, 'html.parser')
    
    # Remove script and style elements
    for script in soup(["script", "style", "nav", "footer"]):
        script.decompose()
    
    # Get text
    text = soup.get_text(separator='\n')
    
    # Clean up whitespace
    lines = (line.strip() for line in text.splitlines())
    chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
    text = '\n'.join(chunk for chunk in chunks if chunk)
    
    return text

def ingest_url(url: str) -> str:
    """
    Ingest content from URL and save as source
    
    Args:
        url: Direct URL to holofeeling.online page
        
    Returns:
        source_id
        
    Raises:
        ValueError: If URL not from allowed domain
        RuntimeError: If fetch fails
    """
    # Validate domain
    if not is_valid_url(url):
        raise ValueError(f"URL not from allowed domain: {ALLOWED_DOMAIN}")
    
    # Fetch content
    try:
        response = requests.get(url, timeout=10, headers={
            'User-Agent': 'CORDIS/1.0 (Knowledge Bot)'
        })
        response.raise_for_status()
        html = response.text
        
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"Failed to fetch URL: {e}")
    
    # Extract text
    text = extract_text_from_html(html)
    
    if not text or len(text) < 50:
        raise ValueError("Extracted text too short or empty")
    
    # Extract title
    soup = BeautifulSoup(html, 'html.parser')
    title = soup.title.string if soup.title else url.split('/')[-1]
    
    # Save to database
    with CordisDB() as db:
        handler = SourceHandler(db)
        source_id = handler.save_source(
            url=url,
            content=text,
            title=title,
            status="valid",
            content_type="text/html"
        )
    
    print(f"✅ Ingested: {url}")
    print(f"   Source ID: {source_id}")
    print(f"   Text length: {len(text)} chars")
    
    return source_id

if __name__ == "__main__":
    # Test with example URL
    test_url = "https://holofeeling.online/gematrie"
    
    try:
        source_id = ingest_url(test_url)
        print(f"\n✅ Test successful: {source_id}")
    except Exception as e:
        print(f"\n❌ Test failed: {e}")



# ---
# Header_Standard: "V1.3"
# Title: "holofeeling_crawler"
# DocType: "Code"
# CodeType: "Service"
# System: "CORDIS"
# Component: "CORDIS.Crawler.Holofeeling"
# FilePath: "Gepetto/CORDIS/crawler/holofeeling_crawler.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "f08c69cb0feb0165812a8a81bb759440"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---