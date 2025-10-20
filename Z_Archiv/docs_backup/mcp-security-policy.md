# Gepetto MCP Security Policy v1.0

**Document Version:** 1.0  
**Last Updated:** 2025-10-09  
**Status:** Active  

---

## 🎯 Security Philosophy

**Balance Productivity & Protection**

Gepetto prioritizes:
1. **Productivity First** - Security shouldn't block work
2. **Pragmatic Risk** - Accept calculated risks
3. **Defense in Depth** - Multiple backup layers
4. **Least Privilege** - Minimal necessary access

---

## 🏗️ Trust Boundary Architecture

### **Trust Levels**

| Zone | Trust Level | Access Rights | Rationale |
|------|-------------|---------------|-----------|
| **Local Machine** | High | Full filesystem | You control it |
| **Official MCP** (Anthropic) | High | Read-only access | Verified source |
| **Community MCP** (Vetted) | Medium | Pinned version, limited scope | Reviewed code |
| **Community MCP** (Unknown) | Low | Blocked | No trust established |
| **Network/Remote** | None | No access | Air-gapped by default |

---

## 🛡️ MCP Server Rules

### **Rule 1: Principle of Least Privilege**

**Each MCP server gets ONLY what it needs:**

✅ **Good:**
```json
{
  "fs-cordis": {
    "command": "npx",
    "args": ["-y", "@modelcontextprotocol/server-filesystem", "--readonly", "D:\\ai\\CORDIS"]
  }
}
```

❌ **Bad:**
```json
{
  "fs-local": {
    "command": "npx",
    "args": ["-y", "@modelcontextprotocol/server-filesystem", "D:\\ai"]
  }
}
```

---

### **Rule 2: Read-Only by Default**

**Write access only when explicitly needed:**

**Default:** `--readonly` flag  
**Exception:** Only for specific write-enabled servers (e.g., auto-commit)

---

### **Rule 3: Pin Community Packages**

**Never use `npx -y` for community packages:**

**Bad:**
```json
{
  "git-local": {
    "command": "npx",
    "args": ["-y", "@cyanheads/git-mcp-server"]  // Downloads every time!
  }
}
```

**Good:**
```powershell
# Install once, verify hash
npm i -g @cyanheads/git-mcp-server@1.0.0
npm view @cyanheads/git-mcp-server dist.shasum  # Record hash
```

```json
{
  "git-local": {
    "command": "git-mcp-server",  // Use local install
    "args": []
  }
}
```

---

### **Rule 4: Scope Separation**

**Different projects = Different MCP instances:**

```json
{
  "fs-cordis": {
    "command": "npx",
    "args": ["...", "D:\\ai\\CORDIS"]
  },
  "fs-gateway": {
    "command": "npx",
    "args": ["...", "D:\\ai\\gateway"]
  },
  "fs-docs": {
    "command": "npx",
    "args": ["...", "D:\\ai\\docs"]
  }
}
```

**Benefit:** Breach in one scope ≠ compromise of all

---

## 📋 Current MCP Inventory

### **Active Servers:**

| Server | Package | Version | Trust | Scope | Write? |
|--------|---------|---------|-------|-------|--------|
| fs-local | `@modelcontextprotocol/server-filesystem` | Latest | High (Official) | `D:\ai` | ⚠️ YES |
| git-local | `@cyanheads/git-mcp-server` | `npx -y` | ⚠️ Medium (Community) | Full Git | YES |

### **Security Gaps (Current):**

❌ **fs-local:** No `--readonly` flag  
❌ **fs-local:** Too broad scope (entire `D:\ai`)  
❌ **git-local:** Auto-download via `npx -y`  
❌ **git-local:** Not version pinned  
❌ **git-local:** No hash verification  

---

## 🔧 Recommended Configuration (Secured)

### **Filesystem MCP (Granular, Read-Only)**

```json
{
  "fs-cordis-ro": {
    "command": "npx",
    "args": [
      "-y",
      "@modelcontextprotocol/server-filesystem",
      "--readonly",
      "D:\\ai\\CORDIS"
    ],
    "env": {"MCP_LOG_LEVEL": "info"}
  },
  "fs-gateway-ro": {
    "command": "npx",
    "args": [
      "-y",
      "@modelcontextprotocol/server-filesystem",
      "--readonly",
      "D:\\ai\\gateway"
    ],
    "env": {"MCP_LOG_LEVEL": "info"}
  },
  "fs-docs-rw": {
    "command": "npx",
    "args": [
      "-y",
      "@modelcontextprotocol/server-filesystem",
      "D:\\ai\\docs"
    ],
    "env": {"MCP_LOG_LEVEL": "info"}
  }
}
```

**Note:** Only `docs` has write access for documentation updates.

---

### **Git MCP (Pinned, Verified)**

**Setup:**
```powershell
# Install specific version
npm i -g @cyanheads/git-mcp-server@1.0.0

# Verify hash
$hash = npm view @cyanheads/git-mcp-server@1.0.0 dist.shasum
Write-Output "Hash: $hash" > D:\ai\_ops\mcp-hashes.txt
```

**Config:**
```json
{
  "git-local": {
    "command": "git-mcp-server",
    "args": [],
    "env": {"MCP_LOG_LEVEL": "info"}
  }
}
```

---

## 🔐 Security Controls

### **1. Backup Strategy (Defense in Depth)**

| Layer | Method | Frequency | Purpose |
|-------|--------|-----------|---------|
| **L1** | Local Git | Every commit | Version history |
| **L2** | Google Drive | Real-time | File-level backup |
| **L3** | GitHub | On push | Remote backup |

**Result:** Even if MCP compromised → Multiple recovery points

---

### **2. Pre-commit Hook (Prevent Accidents)**

**Location:** `D:\ai\.git\hooks\pre-commit`

**Blocks:**
- Files > 10 MB
- `models/`, `logs/`, `cache/` directories
- `.env`, `.key`, `.pem` files
- Secrets: `API_KEY`, `SECRET`, `TOKEN`

**= First line of defense against data leakage**

---

### **3. Network Isolation (Air-Gap)**

**Current Setup:**
- ✅ MCP servers run locally (no network access)
- ✅ Claude Desktop = only official Anthropic connection
- ✅ No open webhooks or API endpoints

**= Even if MCP compromised, can't exfiltrate data**

---

### **4. Monitoring & Auditing**

**Track changes:**
```powershell
# Daily review
git log --oneline --since="1 day ago"

# Check for unexpected changes
git status
git diff
```

**Check MCP integrity:**
```powershell
# Verify hash hasn't changed
npm view @cyanheads/git-mcp-server dist.shasum
# Compare to D:\ai\_ops\mcp-hashes.txt
```

---

## 📊 Risk Assessment

### **Current Risk Matrix:**

| Threat | Likelihood | Impact | Risk Level | Mitigation |
|--------|-----------|--------|------------|------------|
| **MCP Data Loss** | Low | High | ⚠️ Medium | Backups (L1-L3) |
| **Community Package Compromise** | Medium | Medium | ⚠️ Medium | Pin versions, verify hash |
| **Accidental Deletion** | Low | Medium | ✅ Low | Git history + pre-commit |
| **Data Exfiltration** | Very Low | High | ✅ Low | Network isolation |
| **Malicious Code Injection** | Very Low | Critical | ⚠️ Low-Medium | Code review, pinned versions |

**Overall Risk:** ✅ **Low to Acceptable**

---

## 🎯 Action Items

### **Priority 1: Immediate (Today)**

- [ ] Pin `@cyanheads/git-mcp-server` version
- [ ] Record package hash in `_ops/mcp-hashes.txt`
- [ ] Update config to use local install

### **Priority 2: This Week**

- [ ] Add `--readonly` to filesystem MCP
- [ ] Split MCP servers by scope (CORDIS, gateway, docs)
- [ ] Test read-only workflow

### **Priority 3: This Month**

- [ ] Review @cyanheads/git-mcp-server source code
- [ ] Consider alternatives (official Git MCP if released)
- [ ] Document any custom MCP policies

---

## 📚 References

- [MCP Security Best Practices](https://modelcontextprotocol.io/docs/security)
- [NPM Package Security](https://docs.npmjs.com/packages-and-modules/securing-your-code)
- [Principle of Least Privilege](https://en.wikipedia.org/wiki/Principle_of_least_privilege)

---

## 📝 Changelog

**v1.0 (2025-10-09):**
- Initial security policy
- Documented current state
- Defined rules and recommendations
- Created action items

---

**Next Review:** When adding new MCP servers or after security incidents
