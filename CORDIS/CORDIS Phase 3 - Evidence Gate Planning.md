# CORDIS Phase 3 - Evidence Gate Planning

**Status:** 📋 PLANNING  
**Prerequisites:** Phase 2 Complete ✅  
**Goal:** Safe multi-source knowledge expansion  
**Estimated Duration:** 2-3 weeks

---

## Executive Summary

Phase 3 builds the **Evidence Gate** - the quality control system that determines which sources CORDIS can trust and ingest. This is the "heart of CORDIS" that enables safe expansion beyond the single curated source (holofeeling.online).

**Core Question:** *When can new knowledge enter the database?*

**Answer:** When it passes the Evidence Gate checks:
1. ✅ Domain whitelisted
2. ✅ Source tier validated  
3. ✅ Publishing contract honored
4. ✅ Relevance gate passed (Phase 2)

---

## Why Evidence Gate Matters

### The Problem

**Phase 2 Status:**
- Domain-locked to holofeeling.online (safe but limited)
- Cannot expand knowledge base
- 403 blocking prevents even this single source

**Phase 3 Goal:**
- Expand to multiple trusted sources
- Maintain quality (no datamüll)
- Automated but controlled growth

### The Solution: Evidence Gate

**Concept:** Multi-layer validation before ingestion

```
User Query + URL
    ↓
  Is domain whitelisted?
    ↓ YES
  What tier is source?
    ↓
  Publishing contract ok?
    ↓ YES
  Crawl → Summarize
    ↓
  Relevance gate (Phase 2)
    ↓ PASS
  Persist with metadata
```

---

## Phase 3 Goals

### Primary Goals

**1. Domain Whitelist System**
- Config-based domain management
- Tier assignment (1-3)
- Easy addition/removal

**2. Source Tier Validation**
- Tier 1: Original sources (holofeeling.online, author sites)
- Tier 2: Academic/peer-reviewed (arxiv, Nature, Science)
- Tier 3: Aggregators (Wikipedia, news sites)

**3. Publishing Contract**
- robots.txt compliance
- Rate limiting per domain
- User-Agent transparency

**4. Fix 403 Issue**
- Browser-like User-Agent
- Rate limiting between requests
- Cookie/session handling if needed

### Secondary Goals

**5. Metadata Persistence**
- Add `metadata` JSON column to nodes table
- Store complete provenance
- Enable future auditing

**6. Multi-Source Search (Optional)**
- Google Custom Search API
- Perplexity API integration
- Automatic source discovery

**7. Enhanced Search**
- Full-text search (FTS5) OR
- Embeddings-based search
- Better relevance matching

---

## Architecture Design

### Evidence Gate Components

#### **1. Domain Registry** (`config/domains.py`)

```python
DOMAIN_WHITELIST = {
    "holofeeling.online": {
        "tier": 1,
        "rate_limit_seconds": 5,
        "max_requests_per_hour": 100,
        "allowed_paths": ["/"],  # All paths
        "notes": "Original Holofeeling source"
    },
    "en.wikipedia.org": {
        "tier": 3,
        "rate_limit_seconds": 1,
        "max_requests_per_hour": 500,
        "allowed_paths": ["/wiki/"],
        "notes": "General knowledge aggregator"
    },
    "arxiv.org": {
        "tier": 2,
        "rate_limit_seconds": 3,
        "max_requests_per_hour": 200,
        "allowed_paths": ["/abs/", "/pdf/"],
        "notes": "Preprint repository"
    }
}
```

#### **2. Evidence Gate Checker** (`adapters/evidence_gate.py`)

```python
class EvidenceGate:
    def check_domain(self, url: str) -> GateResult:
        """
        Check if domain is whitelisted
        
        Returns:
            GateResult(
                allowed: bool,
                tier: int,
                reason: str,
                rate_limit: int
            )
        """
        pass
    
    def check_publishing_contract(self, url: str) -> bool:
        """Check robots.txt and rate limits"""
        pass
    
    def can_crawl(self, url: str) -> tuple[bool, str]:
        """
        Combined check: domain + contract + rate limit
        
        Returns:
            (allowed: bool, reason: str)
        """
        pass
```

#### **3. Rate Limiter** (`adapters/rate_limiter.py`)

```python
class RateLimiter:
    def __init__(self):
        self.last_request = {}  # domain -> timestamp
    
    def can_request(self, domain: str) -> bool:
        """Check if enough time passed since last request"""
        pass
    
    def record_request(self, domain: str):
        """Record request timestamp"""
        pass
    
    def wait_if_needed(self, domain: str):
        """Sleep if rate limit not satisfied"""
        pass
```

#### **4. Enhanced Crawler** (`crawler/multi_source_crawler.py`)

```python
class MultiSourceCrawler:
    def __init__(self):
        self.gate = EvidenceGate()
        self.limiter = RateLimiter()
    
    def fetch(self, url: str) -> CrawlerResult:
        """
        Fetch with evidence gate + rate limiting
        
        Flow:
        1. Evidence gate check
        2. Rate limiter wait
        3. Fetch with proper User-Agent
        4. Return CrawlerResult
        """
        pass
```

---

## Database Schema Changes

### Add Metadata Column

```sql
ALTER TABLE nodes ADD COLUMN metadata TEXT;  -- JSON string
```

**Metadata Structure:**
```json
{
  "schema_version": "3.0",
  "source_count": 1,
  "cross_validated": false,
  "primary_domain": "holofeeling.online",
  "source_tier": 1,
  "fetch_ts": "2025-10-07T10:00:00Z",
  "provenance": {
    "canonical_url": "https://holofeeling.online/gematrie",
    "content_sha256": "abc123..."
  },
  "evidence_gate": {
    "domain_allowed": true,
    "tier": 1,
    "rate_limited": true,
    "contract_honored": true
  },
  "relevance_gate": {
    "passed": true,
    "jaccard": 0.25,
    "title_hit": true
  },
  "summarizer": {
    "model": "qwen2.5:7b-instruct",
    "tokens_used": 150,
    "latency_ms": 3500
  }
}
```

### Migration Script

```python
# migrations/add_metadata_column.py
def migrate():
    with CordisDB() as db:
        cursor = db.conn.cursor()
        
        # Add column
        cursor.execute("ALTER TABLE nodes ADD COLUMN metadata TEXT")
        
        # Migrate existing nodes (set schema 2.0 metadata)
        cursor.execute("SELECT id FROM nodes WHERE metadata IS NULL")
        for (node_id,) in cursor.fetchall():
            metadata = {
                "schema_version": "2.0",
                "migrated_from": "phase_2",
                "migration_date": datetime.now().isoformat()
            }
            cursor.execute(
                "UPDATE nodes SET metadata = ? WHERE id = ?",
                (json.dumps(metadata), node_id)
            )
        
        db.conn.commit()
```

---

## Implementation Plan

### Week 1: Foundation

**Day 1-2: Fix 403 Issue**
- Change User-Agent in crawler
- Test with holofeeling.online
- Implement basic rate limiting

**Day 3-4: Database Migration**
- Add metadata column
- Implement update_node_metadata()
- Migrate existing nodes

**Day 5: Domain Registry**
- Create config/domains.py
- Add 3-5 initial domains
- Document tier criteria

### Week 2: Evidence Gate
ILE (v2.1) orchestrates Evidence Gate, Rate Limiter, and Metadata modules as part of the logical validation flow.

**Day 1-2: Evidence Gate Core**
- Implement EvidenceGate class
- Domain whitelist check
- Tier validation

**Day 3-4: Rate Limiter**
- Implement RateLimiter class
- Per-domain tracking
- Wait mechanism

**Day 5: Publishing Contract**
- robots.txt parser
- Respect crawl-delay
- Disallow path checking

### Week 3: Integration & Testing

**Day 1-2: Multi-Source Crawler**
- Wrap evidence gate + rate limiter
- Update orchestrator
- Test with multiple domains

**Day 3-4: Testing**
- Unit tests for gate (20+ tests)
- Integration tests (5+ sources)
- E2E test with real crawling

**Day 5: Documentation**
- Update all docs
- Create domain addition guide
- Phase 3 summary

---

## Testing Strategy

### Unit Tests

**Evidence Gate (20 tests):**
- Domain whitelist (allowed/blocked)
- Tier validation
- Rate limit calculation
- robots.txt parsing
- Path matching

**Rate Limiter (10 tests):**
- First request (no wait)
- Second request (wait if needed)
- Multiple domains (isolated)
- Concurrent requests

### Integration Tests

**Multi-Source Crawling (5 tests):**
- holofeeling.online (tier 1)
- Wikipedia (tier 3)
- arxiv (tier 2)
- Rate limiting enforced
- Evidence gate rejection

### E2E Test

**Real Crawl Flow:**
```powershell
# Test 1: Allowed domain
curl -X POST http://127.0.0.1:8081/query \
  -H "Content-Type: application/json" \
  -d '{"question":"Kabbalah mysticism","url":"https://en.wikipedia.org/wiki/Kabbalah"}'

# Expected: fresh node created, tier 3

# Test 2: Blocked domain
curl -X POST http://127.0.0.1:8081/query \
  -H "Content-Type: application/json" \
  -d '{"question":"Random","url":"https://random-site.com/page"}'

# Expected: miss, reason: domain_not_allowed
```

---

## User-Agent Fix
All Evidence Gate checks are now executed through the ILE middleware to ensure deterministic behavior across domains.
### Current Problem

```python
# crawler/holofeeling_crawler.py (Phase 2)
headers = {
    'User-Agent': 'CORDIS/1.0 (Knowledge Bot)'
}
# Result: 403 Forbidden
```

### Phase 3 Solution

```python
# config/crawler_config.py
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 CORDIS/3.0 (+https://cordis-info-url.com)'

# Benefits:
# - Looks like browser (less blocking)
# - Still identifies as CORDIS (transparent)
# - Includes contact URL (ethical)
```

### Test Plan

1. Update User-Agent
2. Test holofeeling.online/gematrie
3. Verify 200 OK
4. Compare with Phase 1 crawled content (should match)

---

## Domain Tier Criteria

### Tier 1: Original Sources
**Definition:** Content created by original author/institution

**Examples:**
- holofeeling.online (Gepetto's site)
- Personal blogs by experts
- Official institution websites

**Characteristics:**
- Highest confidence (0.8-1.0)
- Primary attribution
- Slow update frequency
- Long TTL (365 days)

### Tier 2: Academic/Peer-Reviewed
**Definition:** Scholarly sources with review process

**Examples:**
- arxiv.org
- Nature, Science journals
- University research repositories

**Characteristics:**
- High confidence (0.6-0.8)
- Supporting attribution
- Moderate update frequency
- Medium TTL (180 days)

### Tier 3: Aggregators/Secondary
**Definition:** Curated collections, encyclopedias, news

**Examples:**
- Wikipedia
- News sites (NYT, BBC)
- StackOverflow

**Characteristics:**
- Medium confidence (0.4-0.6)
- Contextual attribution
- High update frequency
- Short TTL (90 days)

**Rule:** Tier 3 requires cross-validation (2+ sources) for critical facts

---

## Rate Limiting Strategy

### Per-Domain Limits

| Domain | Tier | Delay (sec) | Max/hour |
|--------|------|-------------|----------|
| holofeeling.online | 1 | 5 | 100 |
| arxiv.org | 2 | 3 | 200 |
| wikipedia.org | 3 | 1 | 500 |

### Implementation

```python
class RateLimiter:
    def wait_if_needed(self, domain: str):
        config = DOMAIN_WHITELIST.get(domain)
        if not config:
            raise ValueError("Domain not whitelisted")
        
        delay = config["rate_limit_seconds"]
        last = self.last_request.get(domain, 0)
        elapsed = time.time() - last
        
        if elapsed < delay:
            sleep_time = delay - elapsed
            logger.info(f"Rate limiting: waiting {sleep_time:.1f}s for {domain}")
            time.sleep(sleep_time)
        
        self.last_request[domain] = time.time()
```

---

## Publishing Contract

### robots.txt Compliance

```python
def check_robots_txt(url: str) -> bool:
    """
    Check if URL is allowed by robots.txt
    
    Uses: robotparser from urllib
    """
    from urllib.robotparser import RobotFileParser
    
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    
    rp = RobotFileParser()
    rp.set_url(robots_url)
    rp.read()
    
    # Check for our User-Agent
    return rp.can_fetch("CORDIS/3.0", url)
```

### Crawl-Delay Respect

If robots.txt specifies crawl-delay, use that instead of config:

```python
delay_from_robots = rp.crawl_delay("CORDIS/3.0")
if delay_from_robots:
    actual_delay = max(config_delay, delay_from_robots)
```

---

## Orchestrator Integration

### Updated Flow

```python
def handle_query(question: str, url: str = None):
    # ... DB lookup (unchanged) ...
    
    if not results and url:
        # NEW: Evidence Gate Check
        gate = EvidenceGate()
        can_crawl, reason = gate.can_crawl(url)
        
        if not can_crawl:
            return {
                "status": "ok",
                "from": "miss",
                "reason": "evidence_gate_failed",
                "message": reason
            }
        
        # Get tier for confidence scoring
        tier = gate.get_tier(url)
        
        # Crawl with rate limiting (automatic in crawler)
        crawler = get_crawler()  # Returns MultiSourceCrawler
        result = crawler.fetch(url)
        
        # ... Summarize + Relevance Gate (unchanged) ...
        
        # Persist with tier-based confidence
        confidence = calculate_confidence(tier, gate_result)
        persister.create_node(..., confidence=confidence, tier=tier)
```

---

## Confidence Scoring

### Formula

```python
def calculate_confidence(tier: int, relevance_result: dict) -> float:
    """
    Calculate node confidence based on source tier and relevance
    
    Base confidence by tier:
    - Tier 1: 0.8-1.0
    - Tier 2: 0.6-0.8  
    - Tier 3: 0.4-0.6
    
    Adjusted by relevance gate:
    - High Jaccard (>0.3): +0.1
    - Title hit: +0.05
    - Low Jaccard (<0.15): -0.1
    """
    tier_base = {
        1: 0.9,
        2: 0.7,
        3: 0.5
    }
    
    base = tier_base.get(tier, 0.5)
    
    # Relevance adjustments
    jaccard = relevance_result.get("jaccard", 0)
    title_hit = relevance_result.get("title_hit", False)
    
    if jaccard > 0.3:
        base += 0.1
    elif jaccard < 0.15:
        base -= 0.1
    
    if title_hit:
        base += 0.05
    
    # Clamp to 0.0-1.0
    return max(0.0, min(1.0, base))
```

---

## Optional: Multi-Source Search

### Google Custom Search API

```python
def search_google(query: str, num_results: int = 5) -> list[str]:
    """
    Search Google for relevant URLs
    
    Requires: GOOGLE_API_KEY, GOOGLE_CSE_ID
    Returns: List of URLs
    """
    import requests
    
    url = "https://www.googleapis.com/customsearch/v1"
    params = {
        "key": GOOGLE_API_KEY,
        "cx": GOOGLE_CSE_ID,
        "q": query,
        "num": num_results
    }
    
    response = requests.get(url, params=params)
    data = response.json()
    
    return [item["link"] for item in data.get("items", [])]
```

### Integration

```python
def handle_query_with_search(question: str):
    # DB lookup first
    results = search_db(question)
    if results:
        return results[0]
    
    # Search for relevant sources
    urls = search_google(question, num_results=3)
    
    # Filter through evidence gate
    allowed_urls = [url for url in urls if gate.can_crawl(url)[0]]
    
    if not allowed_urls:
        return {"from": "miss", "reason": "no_allowed_sources_found"}
    
    # Try first allowed URL
    return handle_query(question, allowed_urls[0])
```

**Note:** This is optional for Phase 3, can be Phase 4.

---

## Success Criteria

### Phase 3 Complete When:

- [ ] Evidence Gate implemented (domain + tier + contract)
- [ ] Rate limiter working (per-domain delays)
- [ ] 403 issue fixed (real crawling works)
- [ ] Metadata column added + persisted
- [ ] 30+ new unit tests passing
- [ ] E2E test with 3 different domains
- [ ] Documentation updated
- [ ] Can ingest from Wikipedia, arxiv, holofeeling
- [ ] ILE integrated with Evidence Gate to manage validation sequencing

### Quality Gates:

- [ ] No garbage nodes created
- [ ] All sources tracked in metadata
- [ ] Rate limits respected (verified in logs)
- [ ] robots.txt honored
- [ ] Confidence scores calculated correctly

---

## Risks & Mitigation

### Risk 1: robots.txt Blocking
**Impact:** Cannot crawl whitelisted domain  
**Mitigation:** Check robots.txt before adding to whitelist

### Risk 2: Rate Limit Too Aggressive
**Impact:** Slow crawling, poor UX  
**Mitigation:** Make delays configurable per domain

### Risk 3: Tier Criteria Subjective
**Impact:** Inconsistent confidence scores  
**Mitigation:** Document clear criteria, review quarterly

### Risk 4: 403 Still Happens
**Impact:** Cannot test real crawling  
**Mitigation:** Have fallback mock test, contact site owners

---

## Next Steps After Phase 3

**Phase 4 Preview:**
- AI Roundtable (Advocate/Skeptic/Steward)
- Meta Nodes (synthesis)
- Cross-validation (multi-source fact checking)
- Conflict resolution

**Phase 3 Enables:**
- Safe multi-source ingestion
- Quality-controlled growth
- Foundation for Roundtable debates

---

## Commands Reference (Phase 3)

### Run Evidence Gate Tests
```powershell
cd D:\ai\cordis\adapters\tests
python test_evidence_gate.py
python test_rate_limiter.py
```

### Test Real Crawling
```powershell
cd D:\ai\cordis\crawler
python test_multi_source.py
```

### Database Migration
```powershell
cd D:\ai\cordis\migrations
python add_metadata_column.py
```

### Check Domain Config
```python
from config.domains import DOMAIN_WHITELIST
print(DOMAIN_WHITELIST.keys())
```

---

## Conclusion

Phase 3 is the **critical quality control layer** that transforms CORDIS from a single-source system to a multi-source knowledge platform while maintaining integrity.

**The Evidence Gate is CORDIS's immune system** - it determines what gets in and what stays out.

After Phase 3, CORDIS will be ready for the AI Roundtable (Phase 4) where multiple perspectives can debate and synthesize knowledge from the diverse sources we've safely integrated.

---

*Document Version: 1.0*  
*Created: October 7, 2025*  
*Status: Planning Phase*  
*Ready for Implementation: After Phase 2 testing complete*