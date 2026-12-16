# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 1.5.x   | Yes       |
| 1.4.x   | Legacy    |

## Security Architecture

- **Localhost-only bridge**: The Krita Python bridge (`bridge.py`) binds strictly to **`127.0.0.1:5678`** and does not expose external network ports.
- **Zero-dependency server**: `server.mjs` uses only Node.js 20+ built-ins and communicates over local `stdio` JSON-RPC.
- **`krita_execute_python` is disabled by default (opt-in)**:
  - Both `server.mjs` and `bridge.py` require `KRITA_MCP_ENABLE_PYTHON=1` to enable Python execution. When unset, `krita_execute_python` is omitted from `tools/list` and rejected with HTTP `403` if called.
  - When opted in, `safety.py` enforces an **AST static validator** (blocking imports outside a small safe allowlist, `open`/`exec`/`eval`/`__import__`, dunder escapes like `__class__`/`__subclasses__`/`__globals__`, and unsafe Qt classes like `QProcess`/`QFile`/`QDir`/`QtCore`), a **two-step preview-then-confirm** single-use SHA-256 `approvalToken` flow, restricted `__builtins__`, safe Qt value types only (`QColor`, `QPointF`, `QRectF`, `Qt`), and an automatic pre-execution `.kra` checkpoint.
  - **Threat model boundary**: In-process CPython guardrails are defense-in-depth, not a kernel/OS container sandbox — Krita objects (`doc`, `app`) still execute inside Krita's own process. Only enable `KRITA_MCP_ENABLE_PYTHON=1` for trusted local workflows and prefer the typed MCP tools (`krita_manage_layer`, `krita_transform_layer`, `krita_timeline_control`, `krita_checkpoint`, etc.).
- **Recoverable edits**: Risky structural layer/animation operations automatically create versioned `.kra` checkpoints in a centralized user folder (`%LOCALAPPDATA%/krita-mcp/checkpoints/` on Windows, `~/.krita-mcp/checkpoints/` on macOS/Linux; overridable via `KRITA_MCP_CHECKPOINT_DIR`) without mutating the active document's path.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories at:
https://github.com/keemyhas/krita-mcp-animator/security/advisories/new

We will acknowledge reports within 48 hours and coordinate a fix before public disclosure.
