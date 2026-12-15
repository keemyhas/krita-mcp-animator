# Changelog

All notable changes to `krita-mcp-animator` are documented here.

## [1.1.0] - 2026-12-15

### Added
- **Agent Skill (`skills/krita-mcp-animator/SKILL.md`)**: Plug-and-play playbook for Antigravity, Claude Code, Cursor, and OpenCode covering 2D animation principles, layer architecture, and visual QA loops.
- **3 New MCP Tools (15 → 18 total)**:
  - `krita_draw_frames_batch` — render multi-frame animations in a single round-trip (up to 10× faster).
  - `krita_timeline_control` — playhead scrubbing (`set_frame`), onion skin toggle (`onion_skin`), frame holds (`duplicate_frame`), and keyframe deletion (`remove_keyframe`).
  - `krita_export_spritesheet` — export transparent PNG sprite sheets (strip or grid) + JSON atlas metadata for Godot, Unity, Phaser, Three.js, and CSS `steps()`.
- **Richer `QPainter` Drawing Engine**:
  - Cubic & quadratic **Bezier paths** (`path` command with `M`, `L`, `Q`, `C`, `Z` via `QPainterPath`) for organic character lines, hair, and fluid FX.
  - **Transform & opacity stack** (`save`, `restore`, `translate`, `rotate`, `scale`, `opacity`) for squash-and-stretch and articulated limbs.
- **Native GIF Export + Auto-Codec MP4 Fallback**: `krita_render_animation` now supports palette-optimized `exportGif` (`gifWidth`) and automatically falls back across `libx264` → `libopenh264` → `mpeg4`.
- **Examples & CI**: Added runnable `examples/sunset-orb.mjs`, `examples/artist-at-desk.mjs`, `npm test` smoke suite, and GitHub Actions CI.

## [1.0.0] - 2026-12-15

### Added
- Initial release with 15 MCP tools, zero-dependency Node.js stdio server, and Qt main-thread-safe Krita 5 bridge plugin.
