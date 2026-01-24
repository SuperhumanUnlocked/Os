# Caddy - Gepetto Local Edge

## Version Information

- **Version:** v2.10.2
- **Platform:** Windows amd64
- **Download Source:** https://caddyserver.com/download
- **Download Date:** 2026-01-24

## SHA256 Checksum

```
4465d5a6c5392f2a9fdce6d2e44cf70dccd7a4b2541c90ef4d6bf005ea29ed78
```

**Verification:**
```powershell
certutil -hashfile caddy.exe SHA256
```

Expected output should match the checksum above.

---

## Usage

### Automatic Start (via Launcher)

Caddy is started automatically by the Gepetto launcher:

```powershell
cd D:\ai\Gepetto
python start.py
```

### Manual Start

```powershell
cd D:\ai\Gepetto\tools\caddy
.\caddy.exe run --config Caddyfile
```

Press `Ctrl+C` to stop.

---

## URL Schema

Caddy acts as a reverse proxy on port **8080**, routing requests to backend services:

| Browser URL | Backend Target | Description |
|-------------|----------------|-------------|
| `http://localhost:8080/` | Static Files | Gepetto Workbench UI |
| `http://localhost:8080/access/*` | 127.0.0.1:8100 | Filesystem Governance (Access Service) |
| `http://localhost:8080/router/*` | 127.0.0.1:8000 | LLM Routing (Router Service) |
| `http://localhost:8080/fallback/*` | spark-509a.local:8000 | Spark Fallback (Remote Router) |

### Examples

| Action | Browser Request | Backend Receives |
|--------|-----------------|------------------|
| Open UI | `/` | `index.html` from static files |
| List Files | `/access/fs/list` | `/fs/list` (Access:8100) |
| Health Check | `/access/health` | `/health` (Access:8100) |
| List Models | `/router/api/models` | `/api/models` (Router:8000) |
| Chat Request | `/router/api/chat` | `/api/chat` (Router:8000) |
| Fallback Chat | `/fallback/api/chat` | `/api/chat` (Spark:8000) |

**Note:** The `handle_path` directive in Caddyfile strips the prefix before forwarding to backends.

---

## Configuration

### Caddyfile Location

```
D:\ai\Gepetto\tools\caddy\Caddyfile
```

### Critical Design Rules

1. **Handler Order Matters:** API handlers (`handle_path`) MUST be defined BEFORE the `file_server` handler
2. **Same-Origin Architecture:** All services accessible via single port (8080) = no CORS issues
3. **Path Stripping:** `handle_path` automatically strips the prefix (e.g., `/access/*` → `/*`)

---

## Troubleshooting

### Port Already in Use

If port 8080 is occupied:

```powershell
# Windows: Find process using port 8080
netstat -ano | findstr :8080

# Kill process by PID
taskkill /PID <PID> /F
```

### Caddy Won't Start

Check for syntax errors in Caddyfile:

```powershell
.\caddy.exe validate --config Caddyfile
```

### 404 on API Endpoints

- Verify handler order in Caddyfile (API handlers before `file_server`)
- Check backend services are running (`http://127.0.0.1:8100/health`, `http://127.0.0.1:8000/health`)

---

## Security Notes

- **Local Development Only:** This configuration is designed for local development
- **No TLS:** Running on HTTP (not HTTPS) - acceptable for localhost
- **No Authentication:** Reverse proxy does not enforce auth (handled by backends)

For production deployment, consider:
- TLS/HTTPS configuration
- Authentication/authorization layer
- Rate limiting
- IP allowlisting

---

**Maintainer:** Mirko Kubin  
**Phase:** 2.9 (UI Separation and Unified Launcher)  
**Last Updated:** 2026-01-24
