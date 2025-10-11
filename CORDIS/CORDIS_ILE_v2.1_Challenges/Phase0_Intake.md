# Phase 0: Input Reception - Challenges & Defense

**Module:** Input Reception & Pre-Validation  
**Challenges:** 3 | **Solved:** 2 | **Open:** 1

---

## Challenge 0.1: Spam & Garbage Filtering ✅

### Problem
What prevents malicious actors from flooding the system with garbage?

### Issues
- No quality pre-filter before Evidence Gate
- System resources wasted on obvious spam  
- Rate limiting alone insufficient

### Defense: ✅ SOLVED via P1 - Spam/Flooding Mitigation

**Mitigations Implemented:**

1. **Submitter Roles (T1-T5)**
   - T1 (Public): Read-only, no submissions
   - T2+ (Verified): Can submit to pipeline intake
   - Higher tiers get elevated quotas

2. **Intake Queue**
   - Per-identity rate limits (not just IP)
   - CAPTCHA for suspicious patterns
   - Proof-of-Work for burst violations

3. **Pre-Gate Heuristics**
   - URL/MIME allowlist
   - Size caps (max file size)
   - MIME sniffing for mislabeled content

### Design Philosophy
CORDIS is **curated**, not "everything goes in"

### Implementation Notes
```yaml
# See Implementation/intake_policy.yml
roles:
  T1: { quota: 0, description: "Public - read only" }
  T2: { quota: 10/day }
  T3: { quota: 100/day }
  T4: { quota: 1000/day }
  T5: { quota: unlimited, description: "Steward" }

rate_limits:
  type: token_based
  per_identity: true
  burst_allowance: 3x
  refill_rate: hourly
```

---

## Challenge 0.2: Input Intent Classification ⏸️

### Problem
Different inputs require different handling.

### Issues
- Learning query ("What is X?") vs Knowledge contribution ("X is defined as...")
- No differentiation between consumption and contribution
- Same pipeline for fundamentally different intents

### Defense: ⚠️ PARTIALLY ADDRESSED - Design Decision Needed

**Current Status:** Not explicitly handled in P1-P16

**Proposed Solution:**
- Input type tagging: QUERY | CONTRIBUTION | CHALLENGE | META
- Different processing paths per type
- Queries bypass some validation layers

**Trade-off:**
Initial version treats all inputs as contributions. Intent classification adds complexity that may not be worth it at v1.0.

**Decision Required:**
- Worth the added complexity?
- Or acceptable to handle all as contributions?
- Defer to v2.0?

### Implementation Notes
```python
# Potential Phase 0.5 addition
class InputIntent(Enum):
    QUERY = "query"              # User asking question
    CONTRIBUTION = "contribution" # Adding knowledge
    CHALLENGE = "challenge"       # Disputing existing
    META = "meta"                # System feedback

# Routing logic
if intent == InputIntent.QUERY:
    route_to_retrieval()  # Skip Evidence Gate
else:
    route_to_evidence_gate()
```

**Status:** ⏸️ OPEN - Deferred to post-v1.0

---

## Challenge 0.3: Source Authority Bootstrapping ✅

### Problem
New high-quality sources can't enter the system.

### Issues
- Cold start: First-time sources have no reputation
- Whitelist curation is bottleneck
- Breakthrough research from unknown institution gets rejected

### Defense: ✅ SOLVED via P3 - Domain-Whitelist Stagnation Mitigation

**Mitigations Implemented:**

1. **Two-List Regime**
   - **Core Allowlist:** Stable, trusted domains (arxiv.org, .gov, peer-reviewed journals)
   - **Discovery List:** Probation domains with stricter limits & monitoring

2. **Promotion Policy**
   Domains graduate from Discovery → Core based on:
   - False positive/negative rates
   - Uptime & TLS security
   - Provenance verification
   - Content quality over time

3. **Sunset Mechanism**
   - Inactive domains automatically degrade
   - Suspicious patterns trigger review
   - Performance-based, not manual curation

### Benefits
- Allows new sources to enter
- Data-driven promotion prevents bias
- Language-agnostic metrics
- Automatic quality control

### Implementation Notes
```yaml
# See Implementation/domain_management.yml
core_allowlist:
  - arxiv.org
  - doi.org
  - "*.edu" # with additional filters
  - "*.gov"
  
discovery_list:
  - medium.com:
      status: probation
      rate_limit: 5/day
      promotion_threshold: 
        quality_score: 0.75
        duration: 90_days
  - substack.com:
      status: probation
      rate_limit: 10/day

promotion_criteria:
  false_positive_rate: < 0.05
  false_negative_rate: < 0.10
  uptime: > 0.95
  tls_grade: A
  probation_duration: 90_days
```

---

## Phase 0 Summary

| Challenge | Status | Mitigation | Priority |
|-----------|--------|------------|----------|
| 0.1 Spam Filtering | ✅ SOLVED | P1 Multi-layer | HIGH |
| 0.2 Intent Classification | ⏸️ OPEN | Deferred v2.0 | LOW |
| 0.3 Source Bootstrapping | ✅ SOLVED | P3 Two-list | HIGH |

**Implementation Priority:** HIGH  
**Dependencies:** None (foundational phase)  
**Estimated Effort:** 2-3 weeks

---

**Next Module:** [Phase 1: Evidence Gate](Phase1_EvidenceGate.md)  
**Back to:** [Overview](00_Overview.md)
