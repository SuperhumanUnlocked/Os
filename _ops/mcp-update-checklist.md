# MCP Update Checklist

**Package:** @cyanheads/git-mcp-server  
**Current Version:** 2.3.5  
**Date:** 2025-10-09  

---

## Pre-Update

- [ ] Check available version: `npm view @cyanheads/git-mcp-server version`
- [ ] Read Release Notes: https://github.com/cyanheads/git-mcp-server/releases
- [ ] Check GitHub Issues for security concerns
- [ ] Review NPM weekly downloads (community trust)
- [ ] Decision: Update? YES / NO / WAIT

**Reason for update:**
_____________________________________

---

## Update Process

- [ ] Backup current version hash: `type _ops\mcp-hashes.txt`
- [ ] Install new version: `npm i -g @cyanheads/git-mcp-server@X.X.X`
- [ ] Save new hash: `npm view @cyanheads/git-mcp-server@X.X.X dist.shasum >> _ops\mcp-hashes.txt`
- [ ] Add verification date to hash file

---

## Testing

- [ ] Close Claude Desktop completely
- [ ] Kill all Claude.exe processes (Task Manager)
- [ ] Restart Claude Desktop
- [ ] Test: `git status` works
- [ ] Test: `git log` works
- [ ] Test: `git commit` works (if needed)

---

## Rollback (if issues)

```powershell
# Reinstall old version
npm i -g @cyanheads/git-mcp-server@2.3.5

# Restart Claude
```

---

## Post-Update

- [ ] Commit updated hash file
- [ ] Update this checklist with new current version
- [ ] Document any issues encountered
- [ ] Set reminder for next review (3 months)

---

**Update completed:** ___________  
**New version:** ___________  
**Issues:** None / [Describe]  
**Next review:** ___________
