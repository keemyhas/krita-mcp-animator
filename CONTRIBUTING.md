# Contributing to `krita-mcp-animator`

Contributions, bug reports, and new animation examples are welcome!

## Local Development
1. Clone the repository and install the Krita bridge plugin (`./install-plugin.ps1` on Windows or `./install-plugin.sh` on macOS/Linux).
2. Enable **Krita MCP Bridge** in Krita (`Settings → Configure Krita → Python Plugin Manager`) and restart Krita.
3. Run the automated syntax + MCP JSON-RPC smoke test before opening a PR:
   ```bash
   npm test
   ```

## Guidelines
- Keep `server.mjs` **zero-dependency** (Node 20+ built-ins only).
- Always marshal Krita/PyQt5 calls onto Qt's main thread via `MainThreadDispatcher` in `bridge.py`.
- Keep the HTTP bridge bound strictly to `127.0.0.1` (localhost only).
- Never write diagnostics to `stdout` in `server.mjs` (`stdout` is reserved exclusively for MCP JSON-RPC messages; use `stderr`).
