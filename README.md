# Krita Scene & Animation MCP Server

A **zero-dependency Node.js MCP (Model Context Protocol) server** paired with a **Qt main-thread-safe Krita 5 Python bridge plugin** for AI-driven 2D scene illustration, SVG/raster painting, layer compositing, inline canvas vision feedback, and **frame-by-frame 2D animation + MP4 rendering**.

![Krita MCP Animator Live Demo](./assets/demo.gif)

*16-frame 2D animation drawn and rendered live in Krita 5.3.1 via `krita_create_document`, `krita_draw_raster`, `krita_setup_animation`, `krita_draw_frame`, and `krita_render_animation`.*

---

## Features

- **Zero external dependencies**: Pure Node.js 20+ MCP stdio server (`server.mjs`) + Krita 5 bundled PyQt5 plugin (`bridge.py`). Instant startup, no Python virtualenvs or `npm install` required.
- **Qt Main-Thread Safe**: HTTP requests on `127.0.0.1:5678` are marshalled safely onto Qt's GUI thread via a thread-safe queue + `QTimer` pump (prevents Krita crashes).
- **Accurate Color Handling**: Uses `QImage.Format_ARGB32` (little-endian BGRA) matching Krita `U8` RGBA pixel buffers so colors never swap channels.
- **Inline Canvas Vision (`krita_capture_canvas`)**: Returns an MCP image block directly to multimodal AI agents so they can inspect artwork and iterate visually.
- **Full 2D Frame-by-Frame Animation**: Configure FPS/timeline ranges, create independent keyframes, paint frames with anti-aliased `QPainter` primitives, and export numbered PNG sequences or MP4 video (via `ffmpeg`).

---

## Available MCP Tools (15)

| Tool | Purpose |
| --- | --- |
| `krita_health` | Check Krita version, bridge status, and active document |
| `krita_get_scene` | Inspect document dimensions and recursive layer tree |
| `krita_create_document` | Create a new canvas with custom size, DPI, color model, and background |
| `krita_open_document` | Open an existing `.kra`, `.png`, or `.psd` document |
| `krita_export_scene` | Export flattened `.png`/`.jpg`/`.psd` or save layered `.kra` |
| `krita_capture_canvas` | Capture a scaled PNG preview and return it inline as an MCP image |
| `krita_manage_layer` | Create (`paintlayer`, `vectorlayer`, `grouplayer`), update, delete, or activate layers (blend modes, opacity, visibility) |
| `krita_import_image` | Import external PNG/JPG assets (e.g. Blender renders, photos, textures) as positioned layers |
| `krita_draw_svg` | Inject crisp, editable SVG markup onto vector layers |
| `krita_draw_raster` | Draw anti-aliased fills, linear/radial gradients, rects, ellipses, polygons, polylines, and text via `QPainter` |
| `krita_apply_filter` | Apply Krita filters (`gaussian blur`, `hsvadjustment`, `levels`, `sharpen`, etc.) to any layer |
| `krita_execute_python` | Run custom Krita Python scripts with `Krita`, `app`, `doc`, `QtCore`, `QtGui`, `QtWidgets` pre-bound |
| `krita_setup_animation` | Configure FPS, start/end frame range, and enable animation on paint layers |
| `krita_draw_frame` | Jump to frame `N`, create an independent blank keyframe, and paint frame commands |
| `krita_render_animation` | Render timeline frames as numbered PNGs and optionally encode an MP4 via `ffmpeg` |

---

## Quick Start

### 1. Install the Krita Bridge Plugin

**Windows (PowerShell):**
```powershell
.\install-plugin.ps1
```

**macOS / Linux:**
```bash
chmod +x install-plugin.sh && ./install-plugin.sh
```

Then open **Krita**, go to **Settings → Configure Krita → Python Plugin Manager**, check **Krita MCP Bridge**, and restart Krita.

Verify the bridge is running:
```bash
curl http://127.0.0.1:5678/health
```

### 2. Register the MCP Server

Add to your MCP client config (**Antigravity** `mcp_config.json`, **Claude Desktop**, **Cursor**, etc.):

```json
{
  "mcpServers": {
    "krita": {
      "command": "node",
      "args": ["/absolute/path/to/krita-mcp-animator/server.mjs"]
    }
  }
}
```

**OpenCode (`opencode.json`):**
```json
{
  "mcp": {
    "krita": {
      "type": "local",
      "command": ["node", "/absolute/path/to/krita-mcp-animator/server.mjs"],
      "enabled": true
    }
  }
}
```

*(Optional: override the bridge URL via the `KRITA_BRIDGE_URL` environment variable; defaults to `http://127.0.0.1:5678`.)*

---

## Security Note

- The Krita bridge binds strictly to **`127.0.0.1`** (localhost only) and does not expose itself to the network.
- `krita_execute_python` executes arbitrary Python inside your local Krita session; only connect trusted local MCP clients.

---

## License

MIT — see [LICENSE](./LICENSE).
