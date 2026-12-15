---
name: krita-mcp-animator
description: >-
  Create layered 2D illustrations, game sprites, stylized scenes, frame-by-frame
  animations, GIFs, MP4 videos, and sprite sheets in Krita using the
  krita-mcp-animator MCP server (25 tools + 4 MCP references). Use when asked to
  draw, paint, composite, style-match, or animate 2D scenes directly in Krita.
---

# Krita MCP Animator — Agent Playbook

Use this playbook whenever driving Krita via the `krita-mcp-animator` MCP server (`25` tools + `4` `krita://reference/*` MCP Resources).

## 1. Canvas & Performance Defaults
- **Animation / Motion Graphics**: `1280x720` or `1920x1080` at **100–150 PPI** (avoid 300 PPI for animation — slows playback without adding screen sharpness).
- **Game Assets & Sprites**: Work at **2× final asset resolution** (e.g. `2000x2000` for a `1000x1000` max game sprite) so transforms/Liquify never degrade final crispness.
- **Frame Rate**: `12 fps` (classic anime/lo-fi "on twos" cadence) or `24 fps` for fluid motion.
- **Seamless Loops**: Parameterize cyclic motion with `t = (frame / totalFrames) * Math.PI * 2` (or phase `(frame / totalFrames + offset) % 1` for rising steam/rain/stars).

## 2. 4-Stage Production Pipeline (Concept → Block → Refine → Polish)
1. **Concept**: Define subject, silhouette hook, focal element, and 2–3 dominant base colors.
2. **Block**: Separate each major component onto its own `paintlayer` so you get razor-sharp clipping masks and clean overlaps. Establish primary light direction early.
3. **Refine**: Replace soft blocking washes with intentional light/shadow separation and apply the **3 lighting essentials**:
   - **Contact / occlusion shadow** (grounds objects where surfaces meet)
   - **Bounce light** (nearby surface color bleeding onto undersides)
   - **Edge shading** (forms turning away from camera darken unless backlit by rim light)
4. **Polish & Color Grade**: Place highlights and fine surface details on dedicated top layers (maskable with `krita_add_mask`), then finish with non-destructive `multiply` / `overlay` / `color_dodge` layers or color-adjustment filters (`hsvadjustment`, `levels`, `colorbalance`).

## 3. Layer Stack & Non-Destructive Masking
- Separate static backgrounds from animated keyframe layers so backgrounds are never redrawn per frame.
- Use **`krita_manage_layer` (`action: "create_clipping_group"`)** (Krita's Inherit Alpha workflow) so shadows, highlights, and textures clip cleanly to parent silhouettes without destructive painting.
- Use **`krita_add_mask`** (`transparencymask` with grayscale `QPainter` gradients/shapes, or `filtermask`) for depth-of-field, selective highlights, weathering, and comic panel framing.
- Tag layer groups with `colorLabel` (`0–8`) to keep complex scenes organized.

## 4. Drawing Primitives & Speed
- **Organic curves** (hair, folds, limbs, clouds, ink): Use `path` (`M/L/Q/C/Z` Bezier commands) in `krita_draw_raster` / `krita_draw_frames_batch`, or editable vector layers via `krita_draw_svg`.
- **Squash-and-stretch / articulated limbs**: Wrap shapes in `save` → `translate` / `rotate` / `scale` (with pivot `cx, cy`) / `opacity` → draw → `restore`.
- **Smooth glows**: Omit `rect` on `radial_gradient` (or size `rect` larger than `2 * radius`) to prevent hard rectangular clip lines.
- **Batch & Auto-Tweening**: Use **`krita_tween_frames`** for smooth eased motion (`linear`, `ease_in`, `ease_out`, `ease_in_out`, `overshoot`, `bounce`, `step: 2` on twos) and **`krita_draw_frames_batch`** for custom per-frame poses.
- **Symmetry & Seamless Textures**: Use **`krita_draw_symmetric`** (`mirror_x/y/xy`, `radial`, `snowflake`) and **`krita_tile_pattern`** (`previewRepeat: 3`) for architectural assets, emblems, and zero-seam game tiles.
- **High-Realism / Reference-Locked Anime Hybrid Workflow** (recommended whenever matching a detailed character sheet or painterly environment!):
  1. Generate or provide a high-res painted **environment plate** (plus separate foreground/mirror mask) and style-locked **character key-pose plates** on a clean light/chroma backdrop.
  2. Run **`krita_extract_sprite`** on each pose (uses border flood-fill keying + edge feathering + auto-trim — keeps white eyes, teeth, and shirts 100% opaque while removing exterior backdrop cleanly).
  3. Animate using the cached **`{ type: "image", path, x, y, w, h, flipX, tint }`** command inside `krita_draw_frames_batch` / `krita_tween_frames` (full camera pan/zoom, squash-and-stretch, pose swaps, crossfades, Inherit Alpha mirror clipping, and hand-drawn Krita FX smears/sparkles on top).
  4. Unify character + background with **`krita_composite_grade`** (atmospheric light wash, Depth-of-Field Gaussian blur on background, subtle film grain, and vignette).

## 5. Pose-to-Pose 2D Animation Discipline
- Plan **Key Poses (extremes)** that tell the story alone → **Breakdowns** (spacing & easing) → **In-betweens**. Pass order: **Rough → Ink → Color**.
- Apply arcs, anticipation, follow-through, volume-preserving squash & stretch (`scale(sx, 1/sx)`), and subtle secondary motion (breathing bob, 2-frame blinks, drifting steam).
- For in-place walk cycles / game loops, plan or animate along a path first so onion skins don't overlap into clutter, then center in-place for sprite sheets.

## 6. Mandatory Visual QA Loop (Before Full Render)
1. Draw the static background + frame `0` (and a mid-motion frame `N/2`).
2. Inspect via **`krita_capture_canvas`** AND **`krita_check_silhouette`** (horizontal mirror + black silhouette overlay):
   - Verify anatomy/joint connections (no floating necks, detached limbs, or props hidden behind silhouettes).
   - Verify silhouette readability, symmetry balance, and absence of gradient clip edges.
3. Fix layout/proportion defects first, then batch-render all remaining frames.

## 7. Exporting Outputs
- **Video + Looping GIF**: `krita_render_animation` with `outDir`, `exportMp4`, and `exportGif` (`gifWidth: 640` or `800`).
- **Game Engines / Web CSS `steps()`**: `krita_export_spritesheet` with `outPath`, `columns`, `frameWidth`, `frameHeight`, and `metaJsonPath`.
- **Editable Source**: Save layered `.kra` via `krita_export_scene` (`format: "kra"`).

## 8. Deep Reference Guides (Load On Demand)
Read only the guide relevant to your current task (also available via MCP Resources `krita://reference/*`):
- [Game Asset & Sprite Pipeline](./references/game-asset-pipeline.md) — Concept → Block → Refine → Polish, 3 blocking techniques, lighting rules, Liquify/transform pitfalls.
- [Layers, Masks, Blending Modes & Filters](./references/layers-masks-filters.md) — Blending mode table, Inherit Alpha nested clipping, Transparency Masks + Levels, Color Adjustment / Curves / Cross-Channel "Blend If".
- [Composition, Guides, Symmetry & Tiling](./references/composition-symmetry-tiling.md) — Grids, guides, snapping, comic strip panel framing, symmetry/multibrush/snowflake, wrap-around tiling (`W`).
- [Animation & Vector Workflows](./references/animation-and-vectors.md) — Pose-to-pose animation, onion skinning, timeline navigation, and Krita vector layers/shapes.
