# Knowledge Governance (Local)

**How Knowledge is Protected and Controlled within a Single CORDIS Instance**

> **Document Type:** Architecture - Local Security & Control  
> **Status:** Draft v1.0  
> **Date:** 2025-10-11  
> **Scope:** Single instance governance (non-federated)  
> **See Also:** [Federation Architecture](03_Federation_Architecture.md) for multi-instance deployments

---

## 🎯 Purpose

This document describes how a **single CORDIS instance** handles:
1. **Private vs. Publishable Knowledge** - Two-graph architecture
2. **Visibility & Sensitivity Control** - Who can see what
3. **Publishing Process** - How knowledge becomes shareable  
4. **Local Security** - Encryption, access control, audit
5. **Roles & Responsibilities** - Who can do what

**Note:** For connecting multiple instances, see [Federation Architecture](03_Federation_Architecture.md).

---

## 🏗️ Two-Graph Architecture (Local)

Both graphs exist **locally within one instance**. Hive Graph is "ready to share" but actual sharing across instances is covered in the Federation document.

### Private Graph (PG)
- All knowledge starts here
- Encrypted, full content
- Never auto-shared

### Hive Graph (HG)  
- Curated, redacted subset
- Publication-ready
- Can be shared (if federation enabled)

---

## 🔐 Visibility & Sensitivity

### Visibility: private | team | org | hive
### Sensitivity: low | medium | high | secret

**Rule:** `secret` sensitivity = NEVER publish to hive

---

## 📝 Publishing Process (6 Steps)

1. Steward selects node from PG
2. Pre-check (RKI ≥ 0.70, not secret)
3. Redaction (PII, secrets, patterns)
4. Create Publishing Contract
5. Human review & approval
6. Publish to HG

---

## 🛡️ Security

- **Encryption:** AES-256-GCM, separate keys for PG/HG
- **ACL:** Role-based access control
- **Audit:** All actions logged with hash chain
- **PII/Secrets:** Auto-detection and scrubbing

---

## 👥 Roles

- **Owner:** Creates, edits own nodes
- **Steward:** Approves publishing (requires 2FA)
- **Challenger:** Creates antitheses
- **Observer:** Read-only

---

## 🔗 Related

- [Federation Architecture](03_Federation_Architecture.md) - Multi-instance
- [Discovery Flow](01_Knowledge_Discovery_Flow.md) - How knowledge enters
- [Config](../config/cordis_config.yaml) - Parameters

---

**Full details:** See original `02_Knowledge_Governance.md` (archived)  
**Scope:** Local governance only  
**Status:** v1.0
