# Federation Architecture

**How Multiple CORDIS Instances Connect and Share Knowledge**

> **Document Type:** Architecture - Multi-Instance Networking  
> **Status:** Draft v1.0  
> **Date:** 2025-10-11  
> **Prerequisites:** [Local Governance](02_Knowledge_Governance_LOCAL.md)  
> **Feature Flag:** `federation.enabled: false` (start disabled)

---

## 🎯 Purpose

This document describes how **multiple CORDIS/Gepetto instances** can:
1. **Share knowledge** from their Hive Graphs
2. **Discover** knowledge from partner instances  
3. **Resolve conflicts** when remote knowledge differs
4. **Revoke** published knowledge across the network
5. **Maintain security** and trust boundaries

**Prerequisites:**
- Local governance working ([see here](02_Knowledge_Governance_LOCAL.md))
- Hive Graph populated with published nodes
- Trust relationships established

---

## 🌐 Federation Model

### Design Principle
**Pull-Free, Push-Based, Namespace-Aware**

```
Local Gepetto                    Remote Gepetto
     │                                 │
     │  New HG Node Published         │
     │                                 │
     │  Push Delta ──────────────────> │
     │  (HG only, signed)              │
     │                                 │
     │                         Evidence Gate
     │                         (validate remote)
     │                                 │
     │                         Store as "external"
     │                                 │
     │  <────── Ack/Reject ────────────│
```

**Key Points:**
- No automatic pulling - instances push their updates
- All remote knowledge goes through Evidence Gate
- Stored as "external" in Private Graph (not directly trusted)

---

## 🏷️ Namespace Convention

### Format
```
org.domain/topic@version

Examples:
  org.acme/approval_process@v2
  org.acme.research/quantum_findings@v1.3
  org.university.cs/algorithm_improvement@v5
```

### Rules
- **Globally unique:** Each organization owns their namespace
- **Hierarchical:** Subdomains allowed (org.acme.research.*)
- **Versioned:** @version suffix for evolution
- **Immutable:** Once published at version, cannot change

---

## 🔄 Push Protocol

### Pushing to Partner Instance

```python
def push_to_federation(hive_node, target_instance):
    payload = {
        'namespace': hive_node.namespace,
        'node': serialize(hive_node),
        'signature': hive_node.signature,
        'timestamp': now(),
        'org_id': LOCAL_ORG_ID
    }
    
    response = requests.post(
        f"{target_instance}/api/federation/receive",
        json=payload,
        headers={
            'X-Org-ID': LOCAL_ORG_ID,
            'X-API-Key': get_federation_key(target_instance)
        },
        timeout=30
    )
    
    if response.status_code == 200:
        audit_log.record("FEDERATION_PUSH_SUCCESS", target_instance)
    else:
        audit_log.record("FEDERATION_PUSH_FAIL", target_instance, response.text)
    
    return response
```

### What Gets Pushed
```python
pushed_data = {
    'namespace': hive_node.namespace,
    'summary': hive_node.summary,         # NOT full text
    'claims': hive_node.claims,
    'rki_score': hive_node.rki_score,
    'sources_hashes': hive_node.sources_hashes,  # Hashes only
    'license': hive_node.license,
    'published_at': hive_node.published_at,
    'valid_until': hive_node.valid_until,
    'signature': hive_node.signature
}

# NOT pushed:
# - Full content from Private Graph
# - Raw data
# - Internal notes
# - PII/secrets
```

---

## 📥 Receive Protocol

### Receiving from Partner Instance

```python
def receive_from_federation(payload):
    # 1. Verify signature
    if not verify_signature(payload, payload['org_id']):
        audit_log.record("FEDERATION_RECEIVE_INVALID_SIG", payload['org_id'])
        return {"status": "REJECT", "reason": "Invalid signature"}
    
    # 2. Check namespace trust
    if not is_trusted_namespace(payload['namespace']):
        audit_log.record("FEDERATION_RECEIVE_UNTRUSTED", payload['namespace'])
        return {"status": "REJECT", "reason": "Untrusted namespace"}
    
    # 3. Evidence Gate evaluation
    external_node = {
        'content': payload['node'],
        'source': 'federation',
        'tier': 2,  # External but trusted
        'origin': payload['namespace'],
        'org_id': payload['org_id']
    }
    
    gate_result = evidence_gate(external_node)
    
    if gate_result != "PASS":
        return {"status": "REJECT", "reason": "Failed Evidence Gate"}
    
    # 4. Store as external candidate in Private Graph
    external_candidate = store_as_external(payload['node'], {
        'source': 'federation',
        'namespace': payload['namespace'],
        'received_at': now(),
        'trust_level': get_trust_level(payload['org_id'])
    })
    
    # 5. Trigger ILE evaluation
    queue_for_ile_evaluation(external_candidate)
    
    audit_log.record("FEDERATION_RECEIVE_SUCCESS", payload['namespace'])
    
    return {"status": "ACCEPT", "node_id": external_candidate.id}
```

---

## ⚔️ Conflict Resolution

### When Conflicts Occur

```python
def handle_remote_knowledge(remote_node):
    # Find similar local node
    local_node = find_similar_node(remote_node)
    
    if not local_node:
        # NEW KNOWLEDGE - no conflict
        create_external_node(remote_node)
        return "NEW"
    
    elif remote_node.rki > local_node.rki + 0.10:
        # REMOTE IS SIGNIFICANTLY BETTER
        update_local_with_remote(local_node, remote_node)
        return "UPDATED"
    
    elif conflict_detected(local_node, remote_node):
        # CONTRADICTORY CLAIMS - create dialectic pair
        create_thesis_antithesis(
            thesis=local_node,
            antithesis=remote_node
        )
        return "DIALECTIC_CREATED"
    
    else:
        # KEEP LOCAL, LOG REMOTE AS ALTERNATIVE
        add_alternative_view(local_node, remote_node)
        return "ALTERNATIVE_ADDED"
```

### Conflict Strategies (Configurable)

```yaml
federation:
  conflict_strategy: "create_dialectic"  # Options:
    # - create_dialectic: Preserve both as thesis/antithesis
    # - keep_local: Ignore remote if local exists
    # - keep_remote: Replace local with remote
    # - manual: Queue for steward review
```

---

## 🗑️ Revocation Across Instances

### Publishing Revocation (Tombstone)

```python
def revoke_and_notify_federation(hive_node_id, reason):
    # 1. Local revocation
    hive_node = revoke_hive_node_local(hive_node_id, reason)
    
    # 2. Create tombstone
    tombstone = {
        'node_id': hive_node.id,
        'namespace': hive_node.namespace,
        'revoked': True,
        'revoked_at': now(),
        'reason': reason,
        'content_hash': hive_node.content_hash,
        'signature': sign(tombstone_data, ORG_PRIVATE_KEY)
    }
    
    # 3. Push to all federation endpoints
    for endpoint in federation_endpoints:
        try:
            push_tombstone(endpoint, tombstone)
        except Exception as e:
            log_federation_error(endpoint, e)
    
    audit_log.record("FEDERATION_REVOKE", hive_node_id, reason)
```

### Receiving Revocation

```python
def receive_revocation(tombstone):
    # Verify signature
    if not verify_signature(tombstone, tombstone['org_id']):
        return "REJECT: Invalid signature"
    
    # Find local copy of remote node
    local_copy = find_external_node_by_hash(tombstone['content_hash'])
    
    if local_copy:
        local_copy.status = "REVOKED_UPSTREAM"
        local_copy.revoke_reason = tombstone['reason']
        local_copy.revoked_at = tombstone['revoked_at']
        
        # Don't delete - preserve audit trail
        # Mark as revoked for future queries
        
        audit_log.record("FEDERATION_REVOKE_RECEIVED", tombstone['node_id'])
        
        return "REVOKED"
    else:
        return "NOT_FOUND"  # Never had this node
```

---

## 🔐 Federation Security

### Trust Levels

```python
class TrustLevel(Enum):
    HIGH = "high"       # Own organization
    MEDIUM = "medium"   # Verified partners
    LOW = "low"         # Public instances

trust_config = {
    'org.acme.*': TrustLevel.HIGH,           # Own namespace
    'org.trusted-partner.*': TrustLevel.MEDIUM,
    'org.public.*': TrustLevel.LOW
}
```

### Signature Verification

```python
def verify_signature(payload, org_id):
    # Get public key for org
    public_key = get_org_public_key(org_id)
    
    if not public_key:
        return False
    
    # Verify signature
    message = serialize_for_signing(payload)
    signature = payload['signature']
    
    return crypto.verify(message, signature, public_key)
```

### Rate Limiting (Federation-Specific)

```yaml
federation:
  rate_limits:
    max_push_per_day: 100      # Per endpoint
    max_receive_per_day: 500   # Total from all
    max_push_size_mb: 10       # Per message
    burst_allowance: 10        # Temporary spike
```

---

## 📊 Federation Metrics

### Health Metrics

```python
federation_metrics = {
    'endpoints_active': 3,
    'total_nodes_pushed': 250,
    'total_nodes_received': 180,
    'acceptance_rate': 0.92,  # 92% passed Evidence Gate
    'conflict_rate': 0.05,    # 5% created dialectics
    'avg_push_latency_ms': 450,
    'failed_pushes_24h': 2
}
```

### Alert Conditions

```yaml
alerts:
  federation_down:
    condition: "endpoint_unreachable > 1_hour"
    action: "notify_ops"
  
  high_rejection_rate:
    condition: "acceptance_rate < 0.70"
    action: "notify_stewards"
  
  signature_failures:
    condition: "invalid_signatures > 5_per_hour"
    action: "block_org_id + notify_security"
```

---

## ⚙️ Federation Configuration

### Minimal Config (Start Here)

```yaml
federation:
  enabled: false  # START DISABLED
  mode: "manual"  # disabled | manual | scheduled
  
  # When enabled, add:
  trusted_namespaces:
    - "org.your-company.*"
    - "org.partner.*"
  
  endpoints: []
    # Example when ready:
    # - url: "https://partner.com/gepetto/federation"
    #   org_id: "partner-org"
    #   trust_level: "medium"
    #   api_key_env: "FEDERATION_PARTNER_KEY"
```

### Full Config (Production)

```yaml
federation:
  enabled: true
  mode: "scheduled"  # Push on schedule
  
  trusted_namespaces:
    - "org.acme.*"              # Own org (HIGH trust)
    - "org.partner-a.*"         # Partner A (MEDIUM)
    - "org.partner-b.*"         # Partner B (MEDIUM)
    - "org.research-network.*" # Research partners (LOW)
  
  endpoints:
    - url: "https://partner-a.com/api/federation/receive"
      org_id: "partner-a"
      trust_level: "medium"
      api_key_env: "FED_KEY_PARTNER_A"
      enabled: true
    
    - url: "https://partner-b.com/api/federation/receive"
      org_id: "partner-b"
      trust_level: "medium"
      api_key_env: "FED_KEY_PARTNER_B"
      enabled: true
  
  # Push schedule
  push_schedule: "0 3 * * *"  # Daily at 03:00
  push_batch_size: 50
  
  # Auto-accept from trusted sources
  auto_accept_from:
    - "org.acme.*"  # Own organization
  
  # Rate limits
  rate_limits:
    max_push_per_day: 100
    max_receive_per_day: 500
    max_push_size_mb: 10
  
  # Conflict handling
  conflict_strategy: "create_dialectic"
  
  # Retry behavior
  retry_failed_pushes: true
  max_retries: 3
  retry_backoff_hours: 1
```

---

## 🚀 Enabling Federation (Step-by-Step)

### Phase 1: Preparation (Pre-Federation)
```
1. Deploy single instance
2. Populate Private Graph
3. Publish to Hive Graph
4. Verify local governance working
```

### Phase 2: Federation Setup
```
5. Generate org key pair (public/private)
6. Exchange public keys with partners
7. Define trusted namespaces
8. Configure endpoints
9. Set federation.enabled: true
```

### Phase 3: First Sync
```
10. Manual push test (mode: manual)
11. Verify receipt at partner
12. Check Evidence Gate logs
13. Review conflict resolution
```

### Phase 4: Scheduled Operation
```
14. Enable mode: scheduled
15. Monitor federation metrics
16. Tune rate limits
17. Expand to more partners
```

---

## 🔗 Related Documents

- **[Local Governance](02_Knowledge_Governance_LOCAL.md)** - Single instance setup
- **[Knowledge Discovery](01_Knowledge_Discovery_Flow.md)** - How knowledge enters
- **[Architecture Map](../overview/Architecture_Map.md)** - System overview
- **[Config Reference](../config/cordis_config.yaml)** - All parameters

---

## 🎯 Summary

**Federation enables:**
- ✅ Push-based knowledge sharing (no pull)
- ✅ Namespace-based trust boundaries
- ✅ Evidence Gate for all remote knowledge
- ✅ Dialectic conflict resolution
- ✅ Revocation across instances
- ✅ Audit trail for all federation events

**Start simple:**
- Begin with federation disabled
- Enable when Hive Graph is populated
- Add partners incrementally
- Monitor metrics closely

---

**Document Status:** Draft v1.0  
**Scope:** Multi-instance federation  
**Prerequisites:** Local governance working  
**Maintainer:** Architecture Team
