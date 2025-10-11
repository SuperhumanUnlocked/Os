# Knowledge Governance (Local)

**How Knowledge is Protected and Controlled within a Single CORDIS Instance**

> **Document Type:** Architecture - Local Security & Control  
> **Status:** Draft v1.1  
> **Date:** 2025-10-11  
> **Scope:** Single instance governance (non-federated)  
> **See Also:** [Federation Architecture](03_Federation_Architecture.md) for multi-instance deployments

---

## 🎯 Purpose

This document describes how a **single CORDIS instance** handles:
1. **Private vs. Publishable Knowledge** - Two-graph architecture
2. **Trust Levels & Access Control** - Hierarchical security
3. **Visibility & Sensitivity Control** - Who can see what
4. **Publishing Process** - How knowledge becomes shareable  
5. **Governance Cycles** - Maintenance & quality assurance
6. **Fail States & Recovery** - Handling governance issues
7. **Health Metrics** - Measuring governance quality

**Note:** For connecting multiple instances, see [Federation Architecture](03_Federation_Architecture.md).

---

## 🏗️ Two-Graph Architecture (Local)

Both graphs exist **locally within one instance**. Hive Graph is "ready to share" but actual sharing across instances is covered in the Federation document.

### Private Graph (PG)
- **All knowledge starts here**
- **Encrypted**, full content
- **Never auto-shared**
- Default destination for all ingestion

### Hive Graph (HG)  
- **Curated, redacted subset** of PG
- **Publication-ready**
- Can be shared (if federation enabled)
- Requires steward approval

```
┌──────────────────┐         ┌─────────────┐
│  PRIVATE GRAPH   │ Publish │ HIVE GRAPH  │
│  (Everything)    │────────>│ (Curated)   │
│  • Encrypted     │ Review  │ • Redacted  │
│  • Full content  │         │ • Ready to  │
│  • Never shared  │         │   share     │
└──────────────────┘         └─────────────┘
```

---

## 🔐 Trust Levels (1-5 Hierarchy)

CORDIS uses a **numerical trust hierarchy** to manage access and permissions:

### Trust Level 1 (Highest) - Steward
```
Access: Full governance control
Permissions:
  ✅ Publish to Hive
  ✅ Revoke published nodes
  ✅ Edit redaction rules
  ✅ Approve publishing
  ✅ All lower-level permissions
Security: Requires 2FA
```

### Trust Level 2 - Curator
```
Access: Data provisioning & classification
Permissions:
  ✅ Create nodes
  ✅ Edit nodes
  ✅ First classification
  ❌ Cannot publish
Use Case: Data entry, initial curation
```

### Trust Level 3 - Interpreter
```
Access: Contextualization & analysis
Permissions:
  ✅ Edit nodes
  ✅ Contextualize knowledge
  ✅ Add interpretations
  ❌ Cannot publish
Use Case: Domain experts adding context
```

### Trust Level 4 - Challenger
```
Access: Dialectic participation
Permissions:
  ✅ Challenge existing nodes
  ✅ Create antitheses
  ✅ Stress-test knowledge
  ❌ Cannot publish
Use Case: Critical review, dialectics
```

### Trust Level 5 (Lowest) - Observer
```
Access: Read-only monitoring
Permissions:
  ✅ Read published nodes
  ❌ Cannot edit
  ❌ Cannot create
  ❌ Cannot publish
Use Case: Passive consumption, monitoring
```

---

## 🔐 Visibility & Sensitivity

### Visibility Layers

| Layer | Label      | Description                          | Who Can Access |
|-------|------------|--------------------------------------|----------------|
| 1     | **private** | Only owner                          | Owner only     |
| 2     | **team**    | Project team members                | Team + T1-T2   |
| 3     | **org**     | Entire organization                 | Org + T1-T3    |
| 4     | **hive**    | Ready for external sharing          | All (if published) |

### Sensitivity Labels

| Label | Description | Publishing | Example |
|-------|-------------|------------|---------|
| **low** | Public information | ✅ Allowed | Standards, papers |
| **medium** | Internal use | ⚠️ Review required | Procedures, notes |
| **high** | Confidential | ⚠️ Approval + redaction | Strategies, research |
| **secret** | Never publish | ❌ NEVER to hive | Trade secrets, PII |

**Critical Rule:** `sensitivity: secret` = NEVER publish to hive, regardless of visibility!

---

## 📝 Publishing Process (6 Steps)

### Step 1: Selection
Steward (T1) selects node from Private Graph for publishing.

### Step 2: Pre-Check
```python
def can_publish(node):
    return (
        node.sensitivity != "secret" and
        node.rki_score >= 0.70 and
        node.has_sources and
        node.has_scope and
        not node.published_to_hive
    )
```

### Step 3: Redaction
Automatic detection & removal:
- **PII:** Emails, phones, addresses, names
- **Secrets:** API keys, passwords, tokens
- **Custom patterns:** Internal IDs, project codes

### Step 4: Publishing Contract
```yaml
publishing_contract:
  scope: "Emergency approval procedures Q4 2025"
  uncertainty: "Budget limits may have changed"
  citations: [hash1, hash2]
  dialectic_status: "thesis"  # or antithesis/synthesis
  next_review: "2025-11-11"
  redaction_log:
    pii_removed: 3
    secrets_removed: 1
```

### Step 5: Human Review
Steward reviews:
- ✓ Redaction complete?
- ✓ Quality sufficient (RKI ≥ 0.70)?
- ✓ No sensitive leaks?
- ✓ License appropriate?

**Decision:**
- **APPROVE** → Publish to HG
- **REJECT** → Back to PG with feedback

### Step 6: Publish
```python
def publish_to_hive(contract):
    hive_node = create_hive_node(contract)
    hive_node.signature = sign(hive_node, ORG_KEY)
    hive_graph.add(hive_node)
    
    private_node.published_to_hive = True
    private_node.hive_id = hive_node.id
    
    audit_log.record("PUBLISH_LOCAL", contract)
```

---

## ⏰ Governance Cycles

CORDIS maintains knowledge quality through regular cycles:

### 🌅 Daily (03:00)
```
Tasks:
  - TTL decay application
  - Node cleanup (expired)
  - Reindex knowledge graph
  - Prune quarantine entries

Purpose: Basic hygiene
Duration: ~5-10 minutes
```

### 📅 Weekly (04:00 Sunday)
```
Tasks:
  - Weight rebalancing (ILE)
  - Resonance recalibration
  - Entropy detection
  - Broken source detection

Purpose: Quality maintenance
Duration: ~20-30 minutes
Alert if: entropy_trigger > 1.5x baseline
```

### 📊 Monthly (05:00 1st of month)
```
Tasks:
  - RKI distribution audit
  - Bias detection analysis
  - Orphaned nodes review
  - Usage pattern analysis

Purpose: Deep quality check
Duration: ~1-2 hours
Report to: stewards@company.com
```

### 🗓️ Quarterly (Scheduled)
```
Tasks:
  - Hive synchronization review
  - Federation health check
  - Cross-instance conflicts
  - Governance policy review

Purpose: Federation maintenance
Duration: Manual review
Applies when: federation.enabled = true
```

### 📅 Yearly (Scheduled)
```
Tasks:
  - Constitution update
  - System learning review
  - Major policy changes
  - Architecture evolution

Purpose: Strategic governance
Duration: Team workshop
Outcome: Updated policies & thresholds
```

---

## 🚨 Fail States & Recovery

CORDIS automatically detects and flags governance failures:

### Fail State 1: Integrity Loss
```yaml
trigger: Hash mismatch in ledger
severity: CRITICAL
action:
  - Halt affected node
  - Notify stewards immediately
  - Forensic audit
  - Rollback to last valid state
```

### Fail State 2: Bias Detected
```yaml
trigger: RKI polarization > threshold
severity: WARNING
action:
  - Flag affected nodes
  - Review for echo chamber
  - Seek opposing views
  - Rebalance dialectics
```

### Fail State 3: Stale Contract
```yaml
trigger: next_review date passed
severity: MEDIUM
action:
  - Mark node as "review overdue"
  - Reduce RKI by 0.05
  - Notify responsible steward
  - Auto-escalate if >30 days
```

### Fail State 4: Orphan Node
```yaml
trigger: No parent/child connections
severity: LOW
action:
  - Flag for contextualization
  - Assign to interpreter (T3)
  - Integrate or archive
  - Auto-archive if >90 days orphaned
```

### Configuration
```yaml
governance:
  fail_states:
    integrity_loss:
      auto_halt: true
      notify: ["stewards", "security"]
    
    bias_detected:
      polarization_threshold: 0.85
      auto_flag: true
    
    stale_contract:
      rki_penalty: 0.05
      escalate_after_days: 30
    
    orphan_node:
      grace_period_days: 90
      auto_archive: true
```

---

## 📊 Health Metrics & Targets

CORDIS tracks governance health with specific targets:

### Temporal Health
```
Metric: % Nodes within valid TTL window
Target: ≥ 85%
Current: [monitored]
Action if below: Increase refresh frequency
```

### Transparency Health
```
Metric: % Nodes with complete Publishing Contract
Target: ≥ 90%
Current: [monitored]
Action if below: Enforce contract requirements
```

### Integrity Health
```
Metric: Ledger hash mismatch rate
Target: < 0.1%
Current: [monitored]
Action if above: Security audit
```

### Dialectical Diversity
```
Metric: Avg opposing views per topic
Target: ≥ 1.3 antitheses per thesis
Current: [monitored]
Action if below: Encourage challenger participation
```

### Federation Stability
```
Metric: Hive sync error rate
Target: < 2%
Current: [monitored]
Action if above: Review federation endpoints
Applies when: federation.enabled = true
```

### Dashboard Example
```
┌─────────────────────────────────────────┐
│ CORDIS Governance Health Dashboard      │
├─────────────────────────────────────────┤
│ Temporal:          87% ✅ (target 85%)  │
│ Transparency:      92% ✅ (target 90%)  │
│ Integrity:       0.05% ✅ (target <0.1%)│
│ Dialectics:       1.4  ✅ (target 1.3)  │
│ Federation:       N/A     (disabled)    │
├─────────────────────────────────────────┤
│ Overall Status: HEALTHY ✅              │
└─────────────────────────────────────────┘
```

---

## 🛡️ Security Measures

### Encryption
- **Algorithm:** AES-256-GCM
- **Key rotation:** 90 days (PG), 180 days (HG)
- **Key storage:** Environment variables / HSM
- **Separate keys:** PG ≠ HG

### Access Control Lists (ACL)
```python
class ACL:
    owner: str
    trust_level: int  # 1-5
    readers: list
    editors: list
    stewards: list
```

### Audit Logging
- **Every action logged**
- **Hash chain integrity**
- **Cryptographic signatures**
- **7-year retention**
- **Immutable**

### PII/Secrets Detection
```python
detectors = [
    'email_addresses',
    'phone_numbers',
    'ssn',
    'credit_card',
    'api_keys',
    'passwords',
    'tokens'
]
```

---

## 🗑️ Local Revocation

### Why Revoke?
- Information incorrect
- Security concern
- Legal requirement (GDPR)
- Superseded by better version

### Process
```python
def revoke_hive_node(node_id, reason):
    hive_node = hive_graph.get(node_id)
    hive_node.revoked = True
    hive_node.revoked_at = now()
    hive_node.revoke_reason = reason
    
    private_node = private_graph.get_by_hive_id(node_id)
    private_node.published_to_hive = False
    
    audit_log.record("REVOKE_LOCAL", node_id, reason)
```

**Note:** For cross-instance revocation, see [Federation Architecture](03_Federation_Architecture.md).

---

## 📈 Governance Metrics (Summary)

| Category | Metric | Target | Alert If |
|----------|--------|--------|----------|
| Temporal | TTL compliance | ≥ 85% | < 80% |
| Transparency | Contract completeness | ≥ 90% | < 85% |
| Integrity | Hash mismatch | < 0.1% | > 0.2% |
| Dialectics | Opposing views | ≥ 1.3 | < 1.0 |
| Federation | Sync errors | < 2% | > 5% |

---

## 🔗 Related Documents

- **[Knowledge Discovery Flow](01_Knowledge_Discovery_Flow.md)** - How knowledge enters
- **[Federation Architecture](03_Federation_Architecture.md)** - Multi-instance
- **[Architecture Map](../overview/Architecture_Map.md)** - System overview
- **[Config Reference](../config/cordis_config.yaml)** - All parameters

---

## 🎯 Summary

**Local Governance ensures:**
- ✅ Default private, explicit publishing
- ✅ Trust-based access (5 levels)
- ✅ Two-graph separation (PG → HG)
- ✅ Rigorous redaction (PII, secrets)
- ✅ Regular quality cycles (Daily → Yearly)
- ✅ Fail state detection & recovery
- ✅ Health metrics with targets
- ✅ Complete audit trail

**For multi-instance scenarios:**
See [Federation Architecture](03_Federation_Architecture.md).

---

**Document Status:** Draft v1.1  
**Scope:** Single instance (local)  
**Next Review:** After Phase 1 implementation  
**Maintainer:** Architecture Team
