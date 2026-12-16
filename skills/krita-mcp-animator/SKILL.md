---
name: krita-mcp-animator
description: >-
  Create layered 2D illustrations, game sprites, stylized scenes, frame-by-frame
  animations, sakuga action & elemental FX, GIFs, MP4 videos, and sprite sheets in Krita using the
  krita-mcp-animator MCP server (40 typed tools + 8 MCP references). Use when asked to
  draw, paint, composite, style-match, or animate 2D scenes directly in Krita.
---

# Krita MCP Animator — Agent Playbook

Use this playbook whenever driving Krita via the `krita-mcp-animator` MCP server (`40` default typed tools + `8` `krita://reference/*` MCP Resources).

## 0. Safety-First Editing & Recovery Workflow (Default)
- **Checkpoints first**: Before any major batch edit or experiment, save a named versioned `.kra` snapshot via **`krita_checkpoint` (`action: "save", label: "..."`)**. Destructive/structural ops (`delete`, `merge_down`, `reorder`, `transform`, `filter`, `remove_keyframe`, batch/tween/rig/camera) also auto-checkpoint into the centralized user checkpoint folder (`%LOCALAPPDATA%/krita-mcp/checkpoints/`).
- **Prefer typed tools over Python**: Use `krita_manage_layer(action: "reorder")`, `krita_transform_layer`, and `krita_timeline_control` (`play`, `pause`, `stop`, `step_next/prev`, `next/prev_keyframe`, `set_playback_range`, `set_fps`, `get_status`). `krita_execute_python` is disabled by default (`KRITA_MCP_ENABLE_PYTHON=1` opt-in + preview/confirm token).
- **Undo vs. Restore**: Use `krita_history` (`undo`/`redo`/`status`) for quick UI-action undo, and `krita_checkpoint` (`action: "restore"`) for guaranteed non-destructive rollback of pixel/animation edits.

## 1. Canvas & Performance Defaults
- **Animation / Motion Graphics**: `1280x720` or `1920x1080` at **100–150 PPI** (avoid 300 PPI for animation — slows playback without adding screen sharpness).
- **Game Assets & Sprites**: Work at **2× final asset resolution** (e.g. `2000x2000` for a `1000x1000` max game sprite) so transforms/Liquify never degrade final crispness.
- **Frame Rate**: `12 fps` (classic anime/lo-fi "on twos" cadence) or `24 fps` for fluid motion.
- **Seamless Loops**: Parameterize cyclic motion with `t = (frame / totalFrames) * Math.PI * 2` (or phase `(frame / totalFrames + offset) % 1` for rising steam/rain/stars).

## 1.5 Standard Local-First Production Folder Contract (Default)
Unless the user specifies otherwise, every 2D animation project uses this strict 4-stage local Krita pipeline:
1. **`assets/characters/<name>/`** — Draw characters **raw locally in Krita** on separate articulated limb layers (`Head`, `Torso`, `UpperArm_L/R`, `Forearm_L/R`, `Pelvis`, `Thigh_L/R`, `Shin_L/R`, `Cape/Hair`) with all turnaround views (**Front, 3/4 Angular, Side, Back**) aligned on a 10-line horizontal proportion grid. Save master `.kra` + extracted transparent limb/view PNGs here.
2. **`assets/environments/<name>/`** — Draw environments **raw locally in Krita** split into depth-sorted Z-planes (`01_Sky`, `02_Far_Midground`, `03_Ground`, `04_Foreground_Props`). Save master `.kra` + plate PNGs here.
3. **`scenes/`** — Assemble characters + environments into animated `.kra` scene files (`scenes/scene_01.kra`, ...), animating **limb-by-limb** (2-bone IK, Verlet cloth, frame-by-frame limb edits & kinetic smears — never sliding a single stiff A-pose cutout).
4. **`Output/`** — Export final rendered & audio-mastered `.mp4` video outputs here.

### Mandatory Reference-to-1:1-Krita Rule (Given or Generated References)
Whenever you are **given a reference image** OR **asked to generate a reference** (via `image-generator`):
- **For Characters & Props (`assets/characters/<name>/`):**
  1. Save the input or generated image immediately as `assets/characters/<name>/reference.<ext>`. (If generating via `image-generator`, enforce a flat solid neutral backdrop, non-overlapping views, zero floor shadows, and a relaxed open A-pose so limbs and fingers separate cleanly.)
  2. **Trace 1:1 into Krita** via `krita_trace_reference_layers` (`01_Base_Flats`, `02_Shading_Multiply`, `03_Highlights_Screen`, `04_Ink_Exact`; pass `emitVectorPaths: true` only when redrawing limbs) — never animate a raw flat reference image directly.
  3. Synthesize any missing turnaround views (e.g., 180° Back View) via `krita_analyze_reference` + `tapered_path` locked to the same 10-line horizontal proportion grid.
  4. Verify 1:1 likeness with zoomed `krita_compare_reference` (`subRegions` for `face` and `hands`, `inkEdgeF1 >= 0.90`).
  5. Save `<name>_turnaround.kra`, build `<name>_rig_parts.kra` (with occluded torso under-fill and rounded joint overlap caps), and extract transparent `parts/*.png` before animating in `scenes/`.
- **For Environments (`assets/environments/<name>/`):**
  1. Save the input or generated environment reference as `assets/environments/<name>/reference.<ext>`.
  2. Trace/decompose into overscanned Z-depth layers (`01_Sky`, `02_Far_Midground`, `03_Ground`, `04_Foreground_Props`) inside `assets/environments/<name>/<name>_env.kra`, verify with `krita_compare_reference`, and export `planes/*.png` for `krita_animate_camera`.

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
- **Sakuga 2D Action & Elemental FX Workflow** (recommended for dynamic fights, elemental FX, whip-pans, and high-energy anime cuts!):
  1. Break choreography into **short 1.5–4s cuts** with locked **impact frame indices** before animating.
  2. Use **overscanned Z-depth environment plates** (`0.2` sky, `0.5` horizon, `1.0` ground) + **lineless/painterly extreme-pose sprite sheets** extracted via `krita_extract_sprite`.
  3. Drive characters with **`krita_animate_rig`** (`slots` extreme-pose swaps, `ikChains` 2-bone IK to prevent foot-skating, `clothChains` 2D Verlet cape/hair physics, and `smearThreshold` automatic velocity smears).
  4. Layer 24 fps elemental FX with **`krita_animate_sakuga_fx`** (`lava_wave`, `water_whip`, `combustion_ring`, `fireball_barrage`, `speed_lines`).
  5. Composite with **`krita_animate_camera`** (multi-plane parallax, rack-focus DoF, trauma `shake`, ballistic `debris`/`sparks`, and 1-frame `impactFrames`) + **`krita_apply_style_preset`** (elemental rim light, bloom, 35mm halation).
  6. **Sequential MCP Discipline:** Run Krita mutating tool calls sequentially (never in parallel) to avoid Qt tab-switching, and chunk long renders into 40–48 frame windows if running synchronously.
- **High-Realism / Reference-Locked Workflow** (whenever matching a detailed character sheet or painted environment):
  1. Follow **Section 1.5's Mandatory Reference-to-1:1-Krita Rule**: save `reference.<ext>` in `assets/characters/<name>/` or `assets/environments/<name>/`, decompose 1:1 into Krita via `krita_trace_reference_layers`, verify zoomed `krita_compare_reference` (`inkEdgeF1 >= 0.90`), and extract articulated `parts/*.png` / `planes/*.png` (using `krita_extract_sprite` where needed for backdrop-free trim).
  2. Animate limb-by-limb in `scenes/scene_XX.kra` using `krita_animate_rig` (`ikChains`, `clothChains`, `slots`) or frame-by-frame limb edits in `krita_draw_frames_batch` / `krita_tween_frames`, plus hand-drawn Krita FX smears.
  3. Unify character + background with **`krita_composite_grade`** (atmospheric light wash, Depth-of-Field Gaussian blur on background, subtle film grain, and vignette).

## 5. Pose-to-Pose 2D Animation Discipline
- Plan **Key Poses (extremes)** that tell the story alone → **Breakdowns** (spacing & easing) → **In-betweens**. Pass order: **Rough → Ink → Color**.
- Apply arcs, anticipation, follow-through, volume-preserving squash & stretch (`scale(sx, 1/sx)`), and subtle secondary motion (breathing bob, 2-frame blinks, drifting steam).
- For in-place walk cycles / game loops, plan or animate along a path first so onion skins don't overlap into clutter, then center in-place for sprite sheets.

## 6. Mandatory Visual QA & Validation Loop (Before Full Render)
1. Draw the static background + frame `0` (and a mid-motion frame `N/2`).
2. Inspect details and edits with:
   - **`krita_capture_canvas`** with `region: { x, y, width, height }`, `zoom: 2..4`, and `scaling: "nearest"` for crisp line/pixel inspection (no need to guess from a downscaled full-canvas view).
   - **`krita_compare_canvas`**: call `action: "snapshot_before"` before targeted edits and `action: "compare"` afterward to inspect exact pixel diff metrics + labeled **Before | After | Diff** preview.
   - **`krita_check_silhouette`** (horizontal mirror + black silhouette overlay) to spot proportion skew and weak silhouettes.
   - **`krita_contact_sheet`** to review an entire animation arc in one labeled keyframe grid before committing to a full video render.
3. Run **`krita_validate_project`** after edits/exports to verify expected layers, keyframes, `.kra` archive integrity (`testReopen: true`), and output files.

## 7. Exporting Outputs & Long Render Recovery
- **Video + Looping GIF**: `krita_render_animation` with `outDir`, `exportMp4`, and `exportGif` (`gifWidth: 640` or `800`).
  - For animations **>48 frames**, pass `async: true` and poll **`krita_render_status(jobId)`** (or stop cleanly with **`krita_render_cancel(jobId)`**).
  - Rendered PNG frames are **always preserved** on error or cancellation. To recover from an `ffmpeg` failure or resume a cancelled render without re-capturing Krita frames, re-call `krita_render_animation` with `encodeOnly: true` or `skipExistingFrames: true`.
- **Game Engines / Web CSS `steps()`**: `krita_export_spritesheet` with `outPath`, `columns`, `frameWidth`, `frameHeight`, and `metaJsonPath`.
- **Editable Source**: Save layered `.kra` via `krita_export_scene` (`format: "kra"`).

## 8. Deep Reference Guides (Load On Demand)
Read only the guide relevant to your current task (also available via MCP Resources `krita://reference/*`):
- [Game Asset & Sprite Pipeline](./references/game-asset-pipeline.md) — Concept → Block → Refine → Polish, 3 blocking techniques, lighting rules, Liquify/transform pitfalls.
- [Layers, Masks, Blending Modes & Filters](./references/layers-masks-filters.md) — Blending mode table, Inherit Alpha nested clipping, Transparency Masks + Levels, Color Adjustment / Curves / Cross-Channel "Blend If".
- [Composition, Guides, Symmetry & Tiling](./references/composition-symmetry-tiling.md) — Grids, guides, snapping, comic strip panel framing, symmetry/multibrush/snowflake, wrap-around tiling (`W`).
- [Animation & Vector Workflows](./references/animation-and-vectors.md) — Pose-to-pose animation, onion skinning, timeline navigation, and Krita vector layers/shapes.
- [Studio Animation & Rigging](./references/studio-animation-rigging.md) — Cutout rigs, 2-bone IK, Verlet cloth physics, WAV lip-sync, 2.5D parallax camera, and Satsuei presets.
- [Sakuga 2D Action & Elemental FX Pipeline](./references/sakuga-action-pipeline.md) — Short impact-locked cuts, lineless extreme-pose swaps, `krita_animate_sakuga_fx` (`lava_wave`, `water_whip`, `combustion_ring`, `fireball_barrage`, `speed_lines`), camera shake/impact flashes, and `ffmpeg` motion-blur mastering.
- [Animation Art Direction & Storyboarding](./references/animation-director.md) — Beat sheets, rough thumbnail storyboards, X-sheet timing, color scripts, 180-degree rule, eye trace, lens psychology, and Krita MCP shot manifests.
- [Stroke-for-Stroke Style Painting & Turnarounds](./references/style-painter-turnarounds.md) — Copying reference art styles stroke-for-stroke into Krita layers + 4-view character body turnaround sheets (Front, 3/4 Angular, Side, Back) with horizontal proportion guides and RGBA sprite extraction.
