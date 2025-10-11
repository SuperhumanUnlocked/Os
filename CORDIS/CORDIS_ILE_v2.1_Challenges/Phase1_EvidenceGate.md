# Phase 1: Evidence Gate - Challenges & Defense

**Module:** Source Validation & Tier Classification  
**Challenges:** 5 | **Solved:** 5 | **Open:** 0

---

## Challenge 1.1: Automatic Tier Detection ✅

### Problem
How to classify source tier automatically without gaming?

### Issues
- DOI detection: High-quality papers may lack DOI
- Domain heuristics: .edu includes student blogs
- Metadata often incomplete or misleading
- Malicious actors can fake tier indicators

### Defense: ✅ SOLVED via P2 - Tier Classification

**Mitigations Implemented:**

1. **Hybrid Classification**
   - DOI resolver (Crossref/Handles API)
   - Domain metadata analysis
   - **Manual override** via steward review

2. **Confidence Scoring**
   - Each tier assignment has confidence score [0-1]
   - Low-confidence → **PROVISIONAL** state (not ACTIVE)
   - Explicit uncertainty tracking

3. **Multi-Signal Detection**
   - Not just domain OR DOI alone
   - Combining multiple heuristics reduces gaming
   - Weighted decision tree

### Implementation
```python
def classify_tier(source):
    signals = {
        'doi': check_doi(source.url),
        'domain': analyze_domain(source.domain),
        'metadata': extract_metadata(source),
        'reputation': lookup_reputation(source.domain)
    }
    
    tier, confidence = weighted_classification(signals)
    
    if confidence < 0.7:
        return Tier.PROVISIONAL, confidence
    else:
        return tier, confidence
```

---

## Challenge 1.2: Tier ≠ Quality Mismatch ✅

### Problem
Tier classification doesn't guarantee quality.

### Examples
- Tier 3 blog with deep original research
- Tier 1 "official document" that's propaganda
- Tier 2 peer-reviewed paper with p-hacked results

### Defense: ✅ DESIGN FEATURE - Separation of Concerns

**Key Insight:**

Evidence Gate checks **PROVENANCE**, not **CORRECTNESS**

| What Evidence Gate Does | What ILE Layers Do |
|--------------------------|-------------------|
| Source authority | Content quality |
| Tier classification | Coherence check |
| Domain reputation | Semantic depth |
| Weight assignment | Emergence detection |

**Example Flow:**
```
Tier 1 Propaganda:
  ✅ Passes Evidence Gate (official source)
  ❌ Fails Layer 1 (low coherence)
  ❌ Fails Layer 6 (low transparency)
  → Final RKI: 0.35 → QUARANTINE

Tier 3 Brilliant Blog:
  ✅ Passes Evidence Gate (lower weight)
  ✅ High Semantic Depth
  ✅ High Emergence
  → Final RKI: 0.68 → PROVISIONAL → ACTIVE (after validation)
```

**Resolution:** This is **intentional design** - multi-layer defense

---

## Challenge 1.3: Whitelist Maintenance & Bias ✅

### Problem
Who maintains whitelist and how to prevent bias?

### Issues
- Manual curation doesn't scale
- Automated reputation gameable
- Western/English bias encoded
- Independent researchers excluded
- Non-traditional knowledge sources blocked

### Defense: ✅ SOLVED via P3 - Dynamic Domain Management

**Two-List System:**

1. **Core Allowlist** (Stable, Trusted)
   - arxiv.org, doi.org, .gov domains
   - Peer-reviewed journal domains
   - Established academic institutions
   - High confidence, standard weights

2. **Discovery List** (Probation, Monitored)
   - New domains under evaluation
   - Stricter rate limits
   - Enhanced monitoring
   - Promotion path to Core

**Promotion Criteria:**
```yaml
promotion_to_core:
  required:
    - false_positive_rate: < 0.05
    - false_negative_rate: < 0.10
    - uptime: > 0.95
    - tls_grade: A
    - probation_duration: >= 90_days
  
  scoring:
    content_quality: 0.40
    technical_security: 0.30
    consistency: 0.20
    community_feedback: 0.10
```

**Bias Mitigation:**
- Language-agnostic metrics
- Geographic diversity tracking
- Performance-based (not prestige-based)
- Appeals process for rejected domains

---

## Challenge 1.4: Rate Limit Calibration ✅

### Problem
What is the "right" rate limit?

### Issues
- Too low: Blocks legitimate bulk imports
- Too high: Doesn't prevent spam
- Easily circumvented (VPN, distributed sources)

### Defense: ✅ SOLVED via P4 - Multi-Layered Rate Limiting

**Implementation:**

1. **Token-Based System**
   ```python
   class RateLimiter:
       def __init__(self, identity, role):
           self.quota = ROLE_QUOTAS[role]  # Daily quota
           self.tokens = self.quota
           self.burst_allowance = self.quota * 3
           
       def consume(self, amount=1):
           if self.tokens >= amount:
               self.tokens -= amount
               return True
           return False
           
       def refill(self):
           # Hourly refill: 10% of quota
           self.tokens = min(
               self.tokens + (self.quota * 0.1),
               self.burst_allowance
           )
   ```

2. **Per-Identity + Per-Domain**
   - Identity: user_id + device_fingerprint
   - Domain: rate limit per source domain
   - Prevents both individual and coordinated abuse

3. **Adaptive Backoff**
   ```python
   def apply_backoff(identity, failures):
       delay = min(
           INITIAL_DELAY * (2 ** failures),
           MAX_DELAY
       )
       return delay
   ```

**Anti-Circumvention:**
- Identity-based (not just IP)
- Proof-of-Work for suspicious patterns
- CAPTCHA for burst violations
- Device fingerprinting

---

## Challenge 1.5: Quarantine Transparency ✅

### Problem
What happens to rejected content?

### Issues
- Is quarantine logged and reviewable?
- False negatives: Good content silently blocked
- No feedback loop for improvement
- Users don't know why content was rejected

### Defense: ✅ SOLVED via P5 - Quarantine Management

**Quarantine System:**

1. **Retention + Review Queue**
   ```python
   class QuarantineEntry:
       content_hash: str
       submission_time: datetime
       rejection_reason: str
       evidence_gate_scores: dict
       appeal_status: AppealStatus
       retention_days: int = 90
       
       def can_appeal(self) -> bool:
           return (
               self.appeal_status == AppealStatus.NOT_FILED
               and days_since(self.submission_time) < 30
           )
   ```

2. **Appeal Workflow**
   - User can request review within 30 days
   - Steward reviews with full context
   - Can promote to PROVISIONAL or ACTIVE
   - Rejection reason must be documented

3. **Hashing + Logging**
   - Content hashed, not stored in full (privacy)
   - Metadata logged for analysis
   - Statistical reporting on rejection patterns
   - False negative detection

4. **Feedback Loop**
   ```python
   def analyze_quarantine():
       stats = {
           'total_quarantined': count(),
           'by_reason': group_by('rejection_reason'),
           'appeal_rate': appeals / total,
           'promotion_rate': promoted / appeals,
           'false_negative_estimate': estimate_fn()
       }
       
       if stats['false_negative_estimate'] > 0.10:
           alert_governance_board()
   ```

**Transparency Measures:**
- Gate logs accessible to authorized roles
- Appeal endpoint in API
- Public aggregate statistics
- Quarterly transparency reports

---

## Phase 1 Summary

| Challenge | Status | Key Mitigation | Implementation |
|-----------|--------|----------------|----------------|
| 1.1 Tier Detection | ✅ | Hybrid + confidence | Multi-signal classifier |
| 1.2 Tier ≠ Quality | ✅ | Separation of concerns | ILE handles quality |
| 1.3 Whitelist Bias | ✅ | Two-list + promotion | Dynamic domain mgmt |
| 1.4 Rate Limits | ✅ | Token-based + backoff | Multi-layer limiting |
| 1.5 Quarantine | ✅ | Appeals + logging | Review queue system |

**Config Files:** See `Implementation/domain_management.yml`

---

**Next Module:** [Phase 2: ILE Layers](Phase2_ILE_Layers.md)  
**Back to:** [Overview](00_Overview.md)
