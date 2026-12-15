---
name: krita-mcp-animator
description: >-
  Create layered 2D illustrations, stylized scenes, frame-by-frame animations,
  GIFs, MP4 videos, and game sprite sheets in Krita using the krita-mcp-animator
  MCP server (18 tools). Use when asked to draw, paint, composite, style-match,
  or animate 2D scenes directly in Krita.
---

# Krita MCP Animator — Agent Playbook

Use this playbook whenever driving Krita via the `krita-mcp-animator` MCP server (`18` tools).

## 1. Canvas & Performance Defaults
- **Animation / Motion Graphics**: `1280x720` or `1920x1080` at **100–150 PPI** (avoid 300 PPI for animation — it slows projection/playback without adding screen sharpness).
- **Frame Rate**: `12 fps` (classic anime/lo-fi "on twos" feel, half the frames to draw) or `24 fps` for fluid motion.
- **Seamless Loops**: Parameterize every animated motion using `t = (frame / totalFrames) * Math.PI * 2` (or phase `(frame / totalFrames + offset) % 1` for rising steam/rain/stars) so frame `N-1` loops smoothly into frame `0`.

## 2. Layer Stack Architecture
Always separate static and dynamic artwork so you never redraw backgrounds on every frame:
1. **`BG_Sky` / `Studio_BG` (`paintlayer`, static)** — gradients, environments, architecture, furniture.
2. **`Midground` (`paintlayer` or `vectorlayer`, static or subtle parallax)** — props, midground silhouettes.
3. **`Subject_Anim` (`paintlayer`, animated)** — characters, moving props, glowing FX.
4. **`Lighting_FX` (`paintlayer`, blendMode `screen` or `add`)** — rim lights, blooms, lens/lamp cones.
5. **`Shadow_Pass` (`paintlayer`, blendMode `multiply`)** — cel-shaded cast shadows and mood vignettes.

## 3. Choosing the Right Drawing Primitive
- **Organic curves (hair, clothing folds, expressive limbs, flames, clouds, ink lines)**: Use `path` (`M`, `L`, `Q`, `C`, `Z` Bezier commands) inside `krita_draw_raster` / `krita_draw_frames_batch`, or editable vector layers via `krita_draw_svg`.
- **Squash-and-stretch, swinging limbs, rotating props**: Wrap shapes in `save` → `translate` / `rotate` / `scale` (with pivot `cx, cy`) / `opacity` → draw → `restore`.
- **Smooth lighting & atmosphere**: Avoid hard bounding rectangles on `radial_gradient` (omit `rect` or make `rect` larger than `2 * radius` so glow feathers cleanly to `00` alpha).
- **Speed**: Prefer **`krita_draw_frames_batch`** to draw all keyframes in a single round-trip instead of calling `krita_draw_frame` 24 times.
- **Compositing & Painterly Bases**: Drop Blender renders, photos, or painted plates onto layers via `krita_import_image`, then paint/animate/filter over them.
- **Heavy Procedural Scenes**: Use `krita_execute_python` when generating complex procedural textures, noise grain, or custom Krita brush workflows.

## 4. 2D Animation Craft Checklist
- **Anticipation & Follow-Through**: Slight counter-move before big motion; hair/clothing/accessories trail 1–2 frames behind body motion.
- **Squash & Stretch**: Preserve volume (`scale(sx, 1/sx)` around contact pivot) on bounces and impacts.
- **Arcs**: Move limbs, heads, and projectiles along curved arcs (`sin`/`cos` or Bezier paths), not rigid straight lines.
- **Secondary Motion**: Add subtle breathing bob (`±3px`), periodic eye blinks (2 frames closed out of 24), drifting dust/steam, or screen glow flicker so characters feel alive.
- **Animating on Twos**: Hold poses for 2 frames using `krita_timeline_control` (`duplicate_frame`) or draw at `12 fps`.

## 5. Mandatory Visual QA Loop (Before Full Render)
Never blindly render 48 frames without looking at the art first:
1. Draw the static background + frame `0` (and a mid-motion frame like frame `N/2`).
2. Call **`krita_capture_canvas`** and inspect the returned inline PNG carefully:
   - Check anatomy/joint connections (no floating necks, detached limbs, or overlapping props hiding key elements like mugs/hands).
   - Check gradient clip edges (no accidental rectangular cutoffs on glows).
   - Check contrast, silhouette readability, and style match against any user reference image.
3. Fix any geometry/layout issues, then batch-render all remaining frames via `krita_draw_frames_batch`.

## 6. Exporting Outputs
- **Video + Looping Preview GIF**: Call **`krita_render_animation`** with `outDir`, `exportMp4`, and `exportGif` (`gifWidth: 640` or `800`).
- **Game Engines / Web CSS `steps()`**: Call **`krita_export_spritesheet`** with `outPath`, `columns`, `frameWidth`, `frameHeight`, and `metaJsonPath` to emit a transparent PNG sprite sheet + JSON atlas.
- **Editable Source**: Always save a layered `.kra` via `krita_export_scene` (`format: "kra"`) if the user plans to hand-polish in Krita later.
