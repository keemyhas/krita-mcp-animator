# Krita MCP Animator

[![CI](https://github.com/keemyhas/krita-mcp-animator/actions/workflows/ci.yml/badge.svg)](https://github.com/keemyhas/krita-mcp-animator/actions/workflows/ci.yml)
[![Glama MCP Server](https://glama.ai/mcp/servers/keemyhas/krita-mcp-animator/badges/score.svg)](https://glama.ai/mcp/servers/keemyhas/krita-mcp-animator)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Node.js >= 20](https://img.shields.io/badge/node-%3E%3D20-brightgreen.svg)](https://nodejs.org)

A **zero-dependency Node.js MCP (Model Context Protocol) server**, **Qt main-thread-safe Krita 5 Python bridge plugin**, and **Agent Skill** for AI-driven 2D scene illustration, Bezier/SVG/raster painting, layer compositing, inline canvas vision feedback, **frame-by-frame 2D animation**, **game sprite sheets**, and **GIF/MP4 rendering**.

![The Rogue Reflection — 220-Frame Studio Edition Animated Live in Krita](./assets/studio-demo.gif)

*Above: **"The Rogue Reflection"** — 220 frames @ 24 fps animated live in Krita 5.3.1 using `krita-mcp-animator` v1.4 (chroma-keyed character sprites, trapezoidal Inherit Alpha mirror clipping, dynamic camera snap-zooms, hand-drawn FX smears, cinema film grain/vignette grade, and synced SFX).*

<details>
<summary>More Live Demos (Procedural Character & Motion Graphics)</summary>

| Lo-Fi Artist at Desk (24 frames, 12 fps) | Twilight Orb Loop (16 frames, 12 fps) |
| :---: | :---: |
| ![Artist Working on Krita](./assets/artist-demo.gif) | ![Twilight Orb Animation](./assets/demo.gif) |

</details>

---

## Why Krita MCP Animator?

| Capability | Typical Krita MCPs | **Krita MCP Animator** |
| --- | :---: | :---: |
| Dependencies | Python venv / `pip` / FastMCP | **Zero dependencies** (Node 20+ built-ins) |
| Install UX | Manual plugin copy + JSON editing | **1-command** `npx ... --setup` (auto-enables Krita plugin) |
| 2D Animation Timeline | None / basic | **Batch keyframes, eased auto-tweening, onion skin, holds** |
| Studio Bitmap Sprites | Raw layer import only | **Cached `image` compositing + flood/chroma keying & spill suppression** |
| Game Dev & Video Export | Manual PNG save | **Sprite sheets + JSON atlas, auto-codec MP4, palette GIF** |
| Visual QA & Craft | None | **Inline canvas vision, mirror/silhouette QA, 4 MCP Reference Resources** |

---

## Features

- **Zero external dependencies**: Pure Node.js 20+ MCP stdio server (`server.mjs`) + Krita 5 bundled PyQt5 plugin (`bridge.py`). Instant startup, no Python virtualenvs or `npm install` required.
- **Qt Main-Thread Safe**: HTTP requests on `127.0.0.1:5678` are marshalled safely onto Qt's GUI thread via a queue + `QTimer` pump.
- **Accurate Color Handling**: Uses `QImage.Format_ARGB32` (little-endian BGRA) matching Krita `U8` RGBA pixel buffers so Red/Blue channels never swap.
- **Rich Vector & Raster Drawing Engine**: Editable SVG vector layers (`krita_draw_svg`) plus anti-aliased `QPainter` commands including **cubic/quadratic Bezier paths (`M/L/Q/C/Z`)**, **transform & opacity stacks (`save/restore/translate/rotate/scale/opacity`)**, gradients, shapes, and typography.
- **Inline Canvas Vision (`krita_capture_canvas`)**: Returns an MCP image block directly to multimodal AI agents so they can visually QA frames before batch rendering.
- **Full 2D Animation Pipeline**: Single-frame and **10× faster batch keyframe drawing** (`krita_draw_frames_batch`), playhead/onion-skin/hold-frame timeline controls, transparent **PNG sprite sheets + JSON atlases** (Godot/Unity/Phaser/Three.js/CSS `steps()`), and **native GIF + MP4 export** with automatic `ffmpeg` codec fallback.
- **Bundled Agent Skill**: Drop-in [`skills/krita-mcp-animator/SKILL.md`](./skills/krita-mcp-animator/SKILL.md) playbook for Antigravity, Claude Code, Cursor, and OpenCode.

---

## Available MCP Tools (36 default / 37 with opt-in Python) & Reference Resources (5)

| Category | Tool | Purpose |
| --- | --- | --- |
| **Safety & QA** | `krita_checkpoint` | Save, list, non-destructively restore, or prune versioned `.kra` checkpoints (`%LOCALAPPDATA%/krita-mcp/checkpoints/` or `~/.krita-mcp/checkpoints/`) |
| | `krita_history` | Run `undo`, `redo`, or inspect undo/redo `status` (with checkpoint rollback guidance) |
| | `krita_validate_project` | Post-edit validation: active doc, `.kra` ZIP + optional headless `testReopen`, expected layers, keyframes, and exported files |
| | `krita_compare_canvas` | Before/after visual verification: `snapshot_before` + `compare` with pixel diff metrics and labeled Before \| After \| Diff PNG |
| **Scene & Vision** | `krita_health` | Check Krita version, bridge version, Python opt-in state, active render job, and checkpoint count |
| | `krita_get_scene` | Inspect document dimensions and recursive layer tree |
| | `krita_create_document` | Create a new canvas with custom size, DPI, color model, and background |
| | `krita_open_document` | Open an existing `.kra`, `.png`, or `.psd` document |
| | `krita_export_scene` | Export flattened `.png`/`.jpg`/`.psd` or save layered `.kra` |
| | `krita_capture_canvas` | Capture full canvas, cropped `region` with `zoom` (`smooth`/`nearest`), single `layerName`, or specific `frame` inline as PNG |
| | `krita_check_silhouette` | Inline visual QA returning horizontal mirror (`M`) and/or black silhouette preview |
| **Layers, Masks & FX** | `krita_manage_layer` | Create, update, delete, duplicate, merge down, `create_clipping_group`, and `reorder` (`top`/`bottom`/`up`/`down`/`above`/`below` + reparent) |
| | `krita_transform_layer` | Typed pixel transform: translate, scale, rotate, flipX/Y around pivot on `current`, specific frame, or `all_keyframes` (auto-checkpoints) |
| | `krita_add_mask` | Attach non-destructive `transparencymask` (paintable via `QPainter`) or `filtermask` to any layer/group |
| | `krita_import_image` | Import external PNG/JPG assets (e.g. Blender renders, textures) as positioned layers |
| | `krita_extract_sprite` | Crop pose from a reference sheet, flood-fill key out backdrop (keeping white eyes/teeth!), auto-trim to transparent RGBA PNG |
| | `krita_composite_grade` | Studio lighting wash, cinematic vignette, subtle film grain, and background Depth-of-Field Gaussian blur |
| | `krita_apply_filter` | Apply Krita filters (`gaussian blur`, `hsvadjustment`, `levels`, `sharpen`, etc.) with auto-checkpoint |
| **Drawing** | `krita_draw_svg` | Inject crisp, editable SVG markup onto vector layers |
| | `krita_draw_raster` | Draw anti-aliased fills, gradients, shapes, Bezier `path`, **cached bitmap `image` sprites**, text, and transforms |
| | `krita_draw_symmetric` | Mirror (`mirror_x`, `mirror_y`, `mirror_xy`), `radial`, or `snowflake` symmetric drawing |
| | `krita_tile_pattern` | Seamless wrap-around tiling across all 9 edge offsets + optional inline NxN tile QA preview |
| | `krita_execute_python` *(opt-in)* | Disabled by default (`KRITA_MCP_ENABLE_PYTHON=1`); preview-then-confirm token + AST/safe-Qt guardrails |
| **2D Animation** | `krita_setup_animation` | Configure FPS, clip start/end range, and enable animation on paint layers |
| | `krita_draw_frame` | Create/select keyframe `N` and paint anti-aliased `QPainter` commands |
| | `krita_draw_frames_batch` | Draw multiple keyframes in one round-trip (up to 10× faster loops) |
| | `krita_tween_frames` | Automated 2D tweening with easing (`linear`, `ease_in`, `ease_out`, `ease_in_out`, `overshoot`, `bounce`) + animating on twos (`step: 2`) |
| | `krita_timeline_control` | Playhead (`set_frame`, `step_next/prev`, `next/prev_keyframe`), playback (`play`, `pause`, `toggle_play`, `stop`, `set_playback_range`, `set_fps`, `get_status`), `onion_skin`, `duplicate_frame`, `remove_keyframe` |
| | `krita_contact_sheet` | Render a labeled animation contact sheet grid of key frames inline as PNG |
| | `krita_export_spritesheet` | Stitch animation frames into a PNG sprite sheet (strip/grid) + JSON metadata |
| | `krita_render_animation` | Render numbered PNG frames (always preserved on error/cancel) + optional MP4/GIF, with `async`, `skipExistingFrames`, and `encodeOnly` recovery |
| | `krita_render_status` | Poll progress, phase, output paths, and errors of active/recent render jobs |
| | `krita_render_cancel` | Cancel an active render job cleanly while preserving rendered PNG frames |
| **Studio Rigging & FX** | `krita_animate_rig` | Hierarchical 2D cutout skeleton, 2-bone IK, **Verlet cloth/cape/hair physics**, volume-preserving squash/stretch, lag follow-through, moving holds, slot swaps, and velocity smears |
| | `krita_lipsync_audio` | Zero-dependency WAV/script analyzer producing **Preston Blair / Rhubarb 9-viseme (`X, A–H`)** lip-sync cues + direct anime/cartoon mouth rendering with 1-frame lead |
| | `krita_animate_camera` | Multi-plane 2.5D parallax camera with rack-focus DoF blur, trauma shake, KyoAni atmospheric particles + **ballistic impact debris**, and **sakuga impact frames** |
| | `krita_apply_style_preset` | 7 studio *Satsuei* presets (`anime_cel`, `ghibli_painterly`, `western_tv_cutout`, `spiderverse_comic`, `noir_ink`, `retro_vhs_90s`, `realistic_lighting`) with bloom, halation, volumetric god-rays, directional 2D rim light & colored line art |
| **Studio Pipeline** | `krita_ingest_storyboard` | Panels + script (files or live Storyboard Docker) → `shot_manifest.json`, X-sheet cadences, dialogue/timing, and a timed animatic |
| | `krita_create_shot` | Numbered shot scaffold: overscan canvas, exact 00–99 layer hierarchy, real File Layers / Transform Masks / Colorize Mask, palette swatches |
| | `krita_trace_reference_layers` | 1:1 decomposition of a reference (ink + palette flats + closed vector shapes) into editable layers; writes the SHA-256 lock manifest |
| | `krita_analyze_reference` | Decompose a reference image into ink edges + palette regions without writing layers |
| | `krita_compare_reference` | Gate metrics vs the locked reference (`inkEdgeF1`, IoU incl. subRegions) + tamper detection; render/export enforce the lock |
| | `krita_colorize_fill` | Ink-barrier segmentation fill snapped to the traced palette, grown under the ink |
| | `krita_animate_sakuga_fx` | Impact/speed-line/distortion FX passes for action beats |
| | `krita_inbetween` | ffmpeg `minterpolate` in-betweens between held keys, keys preserved exactly (X-sheet cadence 1s/2s/3s) |
| | `krita_export_passes` | Async multi-pass export (BG/CHAR/FX solos, state restore, `pass_manifest.json`; 16-bit PNG or EXR companions) |
| | `krita_composite_passes` | ffmpeg pass compositor: BG DoF, masked shadow/rim, light wrap, clip-first bloom, FG blur, grain, voice-ducked music |
| | `krita_build_review_page` | Static HTML approvals page from manifests (panels, TC ranges, cadences, pass status) — no Krita needed to review |
| | `krita_export_edl` | CMX3600 EDL from the shot manifest for Resolve/Premiere conform |
| | `krita_build_blender_comp` | Blender `.blend` compositor graph from passes (full on 4.x; Mix stages skipped with reasons on 5.x — ffmpeg comp is the reference path) |
| | `krita_render_headless` | CLI render farm (GUI Krita must be closed — profile lock); concurrency pool + partial-crash reporting |
| | `krita_crop_layers` | Memory hygiene: crop paint layers to content bounds (checkpoint-first, destructive pixels reported) |
| | `krita_anatomy` | Biomechanics library + pose guardrails: 14 anatomy packs (ROM limits, key poses, rules), 27-node master rig, two-bone soft-IK (`allowStretch` smear override), 2:1 scapulohumeral shoulder rhythm, ROM + Center-of-Mass validator, animator easing presets (`anticipation`, `snap_attack`, `heavy_settle`, `blink_close`, `blink_open`, `step_hold`) |

### Built-in MCP Reference Resources (`resources/list`, `resources/read`)
- `krita://reference/game-asset-pipeline` — Concept → Block (2× res) → Refine → Polish, 3 lighting essentials, fill/brush setup
- `krita://reference/layers-masks-filters` — Blending modes, Inherit Alpha clipping, Transparency Masks + Levels, Curves/Cross-Channel "Blend If"
- `krita://reference/composition-symmetry-tiling` — Grids, guides, snapping, comic panel framing, symmetry/multibrush, wrap-around tiling
- `krita://reference/animation-and-vectors` — Pose-to-pose 2D animation, onion skinning, transforms (Perspective/Warp/Cage/Liquify), and vectors
- `krita://reference/studio-animation-rigging` — Cutout bone hierarchy, 2-bone IK, Verlet cloth physics, Preston Blair 9-viseme lip-sync, 2.5D multi-plane parallax, sakuga impact frames & *Satsuei* style presets

---

## Quick Start (1-Command Plug-and-Play)

> **Prerequisites:** **Krita 5+** and **Node.js 20+** (plus `ffmpeg` on PATH if you want MP4/GIF export). Zero `npm install`, zero Python virtualenvs, zero API keys required.

### Option A: One-Command Auto-Setup (Recommended)
Run this single command on **Windows, macOS, or Linux**:

```bash
npx -y github:keemyhas/krita-mcp-animator --setup
```

*(Or if you already cloned the repo: `node setup.mjs`.)*

What `--setup` automatically does for you:
1. Installs the **Krita MCP Bridge** plugin into your OS's `pykrita` directory and pre-enables `enable_krita_mcp_bridge=true` in `kritarc`.
2. Installs the server runtime cleanly and auto-registers `"krita"` in detected MCP configs (**Antigravity**, **Claude Desktop**, **Cursor**) with a `.bak` backup.
3. Installs the bundled **Agent Skill** + 4 Krita craft reference guides into detected skill folders.

Then simply **launch (or restart) Krita** and reload MCP servers in your AI client! Verify everything anytime with:
```bash
npx -y github:keemyhas/krita-mcp-animator --check
```

---

### Option B: Manual Install (If You Prefer Full Control)

#### 1. Install the Krita Bridge Plugin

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

#### 2. Register the MCP Server

**Antigravity / Claude Desktop / Cursor (`mcp_config.json`):**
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

*(Override the bridge URL via `KRITA_BRIDGE_URL`; defaults to `http://127.0.0.1:5678`.)*

#### 3. (Optional) Install the Bundled Agent Skill

Copy [`skills/krita-mcp-animator`](./skills/krita-mcp-animator) into your agent's skills folder (e.g. `~/.gemini/config/skills/`, `~/.claude/skills/`, or `.agents/skills/`) so your AI agent automatically follows 2D animation principles, layer staging, and visual QA loops.

---

## Examples & Tests

Run the automated syntax + MCP JSON-RPC smoke test:
```bash
npm test
```

Try the live runnable examples (with Krita running and bridge enabled):
```bash
node examples/sunset-orb.mjs
node examples/artist-at-desk.mjs
```

---

## Glama MCP Directory

[![Krita MCP Animator MCP server](https://glama.ai/mcp/servers/keemyhas/krita-mcp-animator/badges/card.svg)](https://glama.ai/mcp/servers/keemyhas/krita-mcp-animator)

Explore the [Krita MCP Animator listing on Glama](https://glama.ai/mcp/servers/keemyhas/krita-mcp-animator) to:

- Browse all 53 MCP tools (54 with opt-in Python), 9 native craft reference resources, and server quality metrics
- Inspect capabilities online with Glama's [MCP Inspector](https://glama.ai/mcp/inspector) before installing locally

---

## Security Note

- The Krita bridge binds strictly to **`127.0.0.1`** (localhost only).
- `krita_execute_python` executes arbitrary Python inside your local Krita session; only connect trusted local MCP clients.

---

## License

MIT — see [LICENSE](./LICENSE).
