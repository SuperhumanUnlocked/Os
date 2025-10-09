"""
CORDIS Phase 2 - Crawler Adapter
Wraps holofeeling_crawler with standardized interface
"""
import sys
import os
from datetime import datetime

# Import the adapter contract
from contracts import CrawlerResult

# Import existing crawler
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'crawler'))
from holofeeling_crawler import ingest_url

# Import DB access
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from database import CordisDB
from source_handler import SourceHandler

class HolofeelingCrawler:
    """
    Adapter for Holofeeling crawler
    
    Wraps the existing holofeeling_crawler.ingest_url() function
    and returns standardized CrawlerResult
    """
    
    def fetch(self, url: str) -> CrawlerResult:
        """
        Fetch and ingest content from URL
        
        Args:
            url: URL to crawl (must be holofeeling.online)
        
        Returns:
            CrawlerResult with text, title, url, fetched_at
        
        Raises:
            ValueError: If URL invalid or domain not allowed
            RuntimeError: If fetch fails
        """
        # Call existing crawler (saves to DB, returns source_id)
        source_id = ingest_url(url)
        
        # Retrieve saved source from DB
        with CordisDB() as db:
            handler = SourceHandler(db)
            source = handler.get_source(source_id)
        
        if not source:
            raise RuntimeError(f"Source {source_id} not found in database")
        
        # Convert to CrawlerResult
        return CrawlerResult(
            text=source['content'],
            title=source['title'],
            url=source['url'],
            fetched_at=datetime.fromisoformat(source['fetched_at'])
        )

def get_crawler() -> HolofeelingCrawler:
    """
    Factory function to get crawler instance
    
    In Phase 3, this can return different crawlers based on config:
    - HolofeelingCrawler (Phase 2)
    - WikipediaCrawler (Phase 3)
    - GoogleSearchCrawler (Phase 4)
    
    Returns:
        Crawler instance implementing fetch() -> CrawlerResult
    """
    return HolofeelingCrawler()