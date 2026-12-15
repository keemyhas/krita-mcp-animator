# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 1.4.x   | Yes       |

## Security Architecture

- The Krita Python bridge (`bridge.py`) binds strictly to **`127.0.0.1`** (localhost only) and does not expose any external network ports.
- `server.mjs` has **zero runtime dependencies** (pure Node.js 20+ built-ins) and communicates over local `stdio` JSON-RPC.
- `krita_execute_python` runs Python code inside the active local Krita session; only connect trusted local MCP clients.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories at:
https://github.com/keemyhas/krita-mcp-animator/security/advisories/new

We will acknowledge reports within 48 hours and coordinate a fix before public disclosure.
