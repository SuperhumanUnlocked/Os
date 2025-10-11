# Knowledge Governance & Sharing

**How Knowledge is Protected, Controlled, and Shared in CORDIS**

> **Document Type:** Architecture - Security & Federation  
> **Status:** Draft v1.0  
> **Date:** 2025-10-11  
> **Source:** ChatGPT + Claude Collaboration

---

## 🎯 Purpose

This document describes how CORDIS handles:
1. **Private vs. Shared Knowledge** - Two-graph architecture
2. **Visibility Control** - Who can see what
3. **Publishing Process** - How knowledge becomes shareable
4. **Federation** - How multiple Gepetto instances connect
5. **Security & Compliance** - Protection mechanisms

---

## 🏗️ Core Architecture: Two Graphs

### Design Principle
**Default Private, Explicit Sharing**

```
┌─────────────────────────────────────────┐
│  CORDIS Instance (Local)                │
│                                         │
│  ┌──────────────────┐  ┌─────────────┐ │
│  │  PRIVATE GRAPH   │  │ HIVE GRAPH  │ │
│  │     (PG)         │  │    (HG)     │ │
│  │                  │  │             │ │
│  │ • All knowledge  │  │ • Published │ │
│  │ • Default target │  │ • Redacted  │ │
│  │ • Encrypted      │  │ • Shareable │ │
│  │ • Never auto-    │  │ • Federation│ │
│  │   shared         │  │   source    │ │
│  └──────────────────┘  └─────────────┘ │
│           │                    │        │
│           └──── Publish ───────┘        │
└─────────────────────────────────────────┘
                 ↓
          Federation Layer
                 ↓
    ┌────────────┴────────────┐
    ↓                         ↓
Other Gepetto              Other Gepetto
Instance A                 Instance B
```

---

## 📊 Private Graph (PG)

### Purpose
**All knowledge lives here first.**

### Characteristics
- **Default destination** for all ingestion
- **Encrypted at rest**
- **Full text + raw data** stored
- **Never automatically shared**
- **Complete provenance chain**

### Contents
```python
class PrivateNode:
    id: str
    content: str              # Full text
    raw_data: bytes          # Original files
    metadata: dict
    visibility: str          # "private" | "team" | "org" | "hive"
    sensitivity: str         # "low" | "medium" | "high" | "secret"
    rki_score: float
    sources: list
    created_at: datetime
    ttl_days: int
    access_control: ACL
```

### Storage
```yaml
private_graph:
  path: "data/private/"
  encryption: true
  encryption_key: "PG_KEY"
  backup: true
  backup_retention_days: 365
```

---

## 🌐 Hive Graph (HG)

### Purpose
**Published knowledge for federation/sharing.**

### Characteristics
- **Curated subset** of PG
- **Redacted/anonymized** content
- **Publishable view only** (no raw data)
- **Federation source**
- **Revocable**

### Contents
```python
class HiveNode:
    id: str
    namespace: str           # "org.company/node_id@version"
    summary: str             # NOT full text
    claims: list            # Key assertions
    rki_score: float
    sources_hashes: list    # Hashes, not originals
    license: str            # "CC-BY-NC-4.0"
    visibility: str         # Always "hive"
    published_at: datetime
    valid_until: datetime
    revoked: bool
    export_signature: str
```

### Storage
```yaml
hive_graph:
  path: "data/hive/"
  encryption: true
  encryption_key: "HG_KEY"  # Different from PG
  export_format: "json"
  signature_required: true
```

---

## 🔐 Visibility & Sensitivity Levels

### Visibility Labels

**private** (Default)
- Only owner can see
- Never leaves local instance
- Highest protection

**team**
- Visible to defined team
- Still local only
- Shared within organization

**org**
- Visible to entire organization
- Still local only
- Prepared for potential publishing

**hive**
- Published to federation
- Visible to connected instances
- Redacted/reviewed

### Sensitivity Labels

**low**
- Public information
- Can be freely shared
- Example: Public standards, published papers

**medium**
- Internal use
- Requires review before publishing
- Example: Internal procedures, team notes

**high**
- Confidential
- Requires approval + redaction
- Example: Business strategies, research findings

**secret**
- Never publish to hive
- Permanent private status
- Example: Trade secrets, personal data

### Configuration
```yaml
default_settings:
  visibility: "private"
  sensitivity: "medium"
  
auto_classification:
  enabled: true
  rules:
    - pattern: "CONFIDENTIAL"
      sensitivity: "high"
    - pattern: "PROJECT.*[0-9]+"
      sensitivity: "medium"
    - contains_pii: true
      sensitivity: "high"
```

---

## 📝 Publishing Process

### Step 1: Selection
```
Steward selects node from Private Graph:
"I want to publish this to Hive"
```

### Step 2: Pre-Check
```python
def can_publish(node):
    checks = {
        'visibility': node.visibility in ['org', 'hive'],
        'sensitivity': node.sensitivity != 'secret',
        'rki': node.rki_score >= 0.70,
        'complete': node.has_sources and node.has_scope,
        'reviewed': node.steward_approved
    }
    
    return all(checks.values())
```

### Step 3: Redaction
```python
def redact_for_publishing(node):
    # PII Detection & Removal
    content = scrub_pii(node.content)
    
    # Secret Detection & Removal
    content = scrub_secrets(content)
    
    # Pattern-based Redaction
    for pattern in redaction_rules:
        content = redact_pattern(content, pattern)
    
    # Optional: Differential Privacy
    if node.contains_statistics:
        content = apply_differential_privacy(content)
    
    return content
```

### Step 4: Create Publishing Contract
```yaml
publishing_contract:
  source_node_id: "PG_12345"
  hive_node_id: "HG_67890"
  namespace: "org.acme/approval_process@v2"
  
  content:
    summary: "Emergency approval procedure Q4 2025"
    claims:
      - "Manager approval within 4h"
      - "Budget limit €10k"
    scope: "Emergency cases only"
    gaps: ["External vendor process unclear"]
  
  provenance:
    sources: ["SHA256_hash_1", "SHA256_hash_2"]
    original_author: "redacted"
    review_date: "2025-10-11"
    approver: "steward@acme.org"
  
  licensing:
    license: "CC-BY-NC-4.0"
    attribution: "ACME Corp Research Team"
  
  validity:
    published_at: "2025-10-11T10:00:00Z"
    valid_until: "2026-01-11T10:00:00Z"
    next_review: "2025-11-11"
  
  redaction_log:
    pii_removed: 3
    secrets_removed: 1
    patterns_redacted: ["PROJECT-X"]
  
  signature: "crypto_signature_here"
```

### Step 5: Human Review
```
Steward reviews:
✓ Redaction complete?
✓ No sensitive info leaked?
✓ License appropriate?
✓ Scope clear?
✓ Quality sufficient (RKI ≥ 0.70)?

→ APPROVE → Publish to HG
→ REJECT → Back to PG with notes
```

### Step 6: Publish to Hive Graph
```python
def publish_to_hive(contract):
    # Create HG node
    hive_node = create_hive_node(contract)
    
    # Sign with org key
    hive_node.signature = sign(hive_node, ORG_PRIVATE_KEY)
    
    # Add to HG
    hive_graph.add(hive_node)
    
    # Update PG node status
    private_node.published = True
    private_node.hive_id = hive_node.id
    
    # Log
    audit_log.record("PUBLISH", contract)
```

### Configuration
```yaml
publishing:
  require_steward_approval: true
  min_rki_for_publish: 0.70
  require_license: true
  require_redaction_log: true
  
  redaction:
    pii_detection: "strict"
    secrets_detection: "strict"
    custom_patterns:
      - "AKT-\\d{6}"
      - "PROJECT\\s+[A-Z]+"
  
  review_sla_hours: 48
```

---

## 🔄 Federation & Sync

### Federation Model
**Pull-free, Push-based**

```
Local Gepetto                Remote Gepetto
     │                            │
     │  1. New HG Node           │
     │     Published             │
     │                            │
     │  2. Push Delta ──────────>│
     │     (HG only)             │
     │                            │
     │                       3. Receive
     │                       4. Evidence Gate
     │                       5. Store as "external"
     │                            │
     │<─── 6. Ack/Reject ────────│
```

### Namespace Convention
```
org.domain/topic@version

Examples:
  org.acme/approval_process@v2
  org.acme.research/quantum_findings@v1.3
  org.university.cs/algorithm_improvement@v5
```

### Push Protocol
```python
def push_to_federation(hive_node, target_instance):
    payload = {
        'namespace': hive_node.namespace,
        'node': serialize(hive_node),
        'signature': hive_node.signature,
        'timestamp': now()
    }
    
    response = requests.post(
        f"{target_instance}/api/federation/receive",
        json=payload,
        headers={'X-Org-ID': ORG_ID}
    )
    
    return response.status_code
```

### Receive Protocol
```python
def receive_from_federation(payload):
    # Verify signature
    if not verify_signature(payload):
        return "REJECT: Invalid signature"
    
    # Check namespace
    if not is_trusted_namespace(payload.namespace):
        return "REJECT: Untrusted source"
    
    # Evidence Gate
    external_node = {
        'content': payload.node,
        'source': 'federation',
        'tier': 2,  # External but trusted
        'origin': payload.namespace
    }
    
    gate_result = evidence_gate(external_node)
    
    if gate_result == "PASS":
        # Store in PG as "external"
        store_as_external_candidate(payload.node)
        
        # Trigger ILE evaluation
        evaluate_external_knowledge(payload.node)
        
        return "ACCEPT"
    else:
        return "REJECT: Failed Evidence Gate"
```

### Conflict Resolution
```python
def handle_remote_knowledge(remote_node):
    local_node = find_similar_node(remote_node)
    
    if not local_node:
        # New knowledge
        create_external_node(remote_node)
    
    elif remote_node.rki > local_node.rki:
        # Better quality
        update_local_with_remote(local_node, remote_node)
    
    elif conflict_detected(local_node, remote_node):
        # Create dialectic pair
        create_thesis_antithesis(local_node, remote_node)
    
    else:
        # Keep local, log remote as alternative
        add_alternative_view(local_node, remote_node)
```

### Configuration
```yaml
federation:
  mode: "disabled"  # disabled | manual | scheduled
  
  # When enabled:
  trusted_namespaces:
    - "org.acme.*"
    - "org.partner.*"
  
  endpoints:
    - url: "https://partner.com/gepetto/federation"
      org_id: "partner"
      trust_level: "high"
  
  push_schedule: "0 3 * * *"  # Daily at 03:00
  
  auto_accept_from:
    - "org.acme.*"  # Own organization
  
  rate_limits:
    max_push_per_day: 100
    max_receive_per_day: 500
```

---

## 🗑️ Revocation

### Why Revoke?
- Information was incorrect
- Security concern discovered
- Legal requirement (GDPR deletion)
- Superseded by better version

### Revocation Process
```python
def revoke_hive_node(hive_node_id, reason):
    # 1. Mark locally
    hive_node = hive_graph.get(hive_node_id)
    hive_node.revoked = True
    hive_node.revoked_at = now()
    hive_node.revoke_reason = reason
    
    # 2. Create tombstone
    tombstone = {
        'node_id': hive_node_id,
        'revoked': True,
        'reason': reason,
        'hash': hive_node.content_hash,
        'signature': sign(tombstone_data)
    }
    
    # 3. Push to federation
    for endpoint in federation_endpoints:
        push_tombstone(endpoint, tombstone)
    
    # 4. Log
    audit_log.record("REVOKE", hive_node_id, reason)
```

### Receiving Revocation
```python
def receive_revocation(tombstone):
    if verify_signature(tombstone):
        local_node = find_by_hash(tombstone.hash)
        
        if local_node:
            local_node.status = "REVOKED_UPSTREAM"
            local_node.revoke_reason = tombstone.reason
            
            # Don't delete, mark as revoked
            # Audit trail preserved
```

---

## 🛡️ Security Measures

### Encryption
```yaml
encryption:
  private_graph:
    algorithm: "AES-256-GCM"
    key_rotation_days: 90
    key_source: "HSM"  # Hardware Security Module
  
  hive_graph:
    algorithm: "AES-256-GCM"
    key_rotation_days: 180
    separate_keys: true  # Different from PG
```

### Access Control
```python
class ACL:
    owner: str
    readers: list
    editors: list
    stewards: list
    
    def can_read(self, user):
        return user in self.readers or user == self.owner
    
    def can_publish(self, user):
        return user in self.stewards
```

### Audit Logging
```yaml
audit:
  enabled: true
  log_path: "data/audit.log"
  
  events:
    - node_created
    - node_updated
    - node_published
    - node_revoked
    - access_granted
    - access_denied
    - federation_push
    - federation_receive
  
  retention_days: 2555  # 7 years
  
  integrity:
    hash_chain: true
    sign_entries: true
```

### PII Protection
```python
pii_detectors = [
    'email_addresses',
    'phone_numbers',
    'ssn',
    'credit_card',
    'ip_addresses',
    'names',  # Context-aware
    'addresses'
]

def scrub_pii(text):
    for detector in pii_detectors:
        text = redact_pattern(text, detector)
    return text
```

---

## 👥 Roles & Responsibilities

### Owner
- Creates knowledge nodes
- Controls visibility
- Can delete own nodes

### Steward
- Reviews publication requests
- Approves/rejects publishing
- Can revoke published nodes
- Manages redaction rules

### Challenger
- Can challenge existing nodes
- Triggers dialectic processes
- Proposes alternative views

### Observer
- Read-only access
- Can see published nodes
- Cannot modify

### Configuration
```yaml
roles:
  steward:
    can_publish: true
    can_revoke: true
    can_edit_redaction_rules: true
    requires_2fa: true
  
  owner:
    can_create: true
    can_edit_own: true
    can_delete_own: true
  
  challenger:
    can_challenge: true
    can_create_antithesis: true
  
  observer:
    can_read: true
```

---

## 📈 Governance Metrics

### Publishing Stats
```python
metrics = {
    'total_pg_nodes': 10000,
    'total_hg_nodes': 250,
    'publish_rate': 0.025,  # 2.5%
    'avg_review_time_hours': 18,
    'rejection_rate': 0.15,  # 15%
    'revocation_rate': 0.02  # 2%
}
```

### Quality Metrics
```python
quality = {
    'avg_rki_pg': 0.68,
    'avg_rki_hg': 0.82,  # Published is higher quality
    'pii_incidents': 0,
    'failed_audits': 0
}
```

---

## 🔗 Related Documents

- [Knowledge Discovery Flow](01_Knowledge_Discovery_Flow.md) - How knowledge enters system
- [Architecture Map](../overview/Architecture_Map.md) - High-level overview
- [Config Reference](../config/cordis_config.yaml) - Full configuration
- [Challenge Documentation](../../CORDIS_ILE_v2.1_Challenges/00_Overview.md) - Design decisions

---

**Document Status:** Draft v1.0  
**Next Review:** After initial implementation  
**Maintainer:** Architecture Team
