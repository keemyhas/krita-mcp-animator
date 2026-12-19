# Changelog

All notable changes to `krita-mcp-animator` are documented here.

## [Unreleased]

### Added
- **Animation anatomy library + kinematics (`krita_anatomy`):** absorbed the Animation Anatomy & Rigging bundle — 14 bundled biomechanical packs (`anatomy_data/specs/pack_01..14.json`: joints/ROM degrees, key poses, sequences, rules), 27-node 2.5D `master_rig_hierarchy.json`, 15 rigged reference sheets in `assets/anatomy-sheets/`, analytic 2-bone soft-IK (anti-popping clamp + smear `allowStretch`), Pack 04 2:1 scapulohumeral shoulder rhythm, ROM + Center-of-Mass pose validator (`validate`), and `easing_presets`.
- **Timing presets in the easing evaluator:** `anticipation`, `snap_attack`, `heavy_settle`, `blink_close`, `blink_open`, `step_hold` (usable anywhere an easing name is accepted).
- **Reference resource `krita://reference/anatomy-director`:** distilled biomechanics playbook (pack catalog, ROM table, 20 rules, timing curves, workflow).
- **Character-sheet extraction (`krita_extract_character_sheet`):** `sheet_extract.py` — panel detection (poses/faces/hands), 1:1 closed-shape + ink tracing, asset layers drawn in Krita, `asset_manifest.json` with rig-ready bones and traced mouth viseme slots (added earlier, noted here for completeness).

## [1.5.5] - 2026-12-19

### Added
- **Full studio pipeline (51 default tools):** storyboard ingest (`krita_ingest_storyboard`, files or live Storyboard Docker), shot scaffolding with real File Layers/Transform Masks/Colorize Mask (`krita_create_shot`), 1:1 trace lock with SHA-256 tamper detection (`krita_trace_reference_layers` / `krita_compare_reference`), palette-snapped colorize (`krita_colorize_fill`), async rig jobs + foot-skate QA in `krita_validate_project`, EXR pass companions (`krita_export_passes` `format:"exr"`), ffmpeg pass compositor with ProRes4444/WebM-alpha delivery (`krita_composite_passes`), HTML review pages (`krita_build_review_page`), EDL export (`krita_export_edl`), Blender comp builder (`krita_build_blender_comp`), headless render farm (`krita_render_headless`), content-bounds layer crop (`krita_crop_layers`), and `krita_inbetween` for X-sheet cadence in-betweening.
- Curve/motion craft: Chaikin/Catmull-Rom/Bézier easings, spatial path sampling, tangent-jump & velocity-spike QA, polygon morphing, closed-shape contour tracing.

### Known limitations
- Grayscale conversion via `Node.setColorSpace` is rejected on Krita 5.3.1 (warned per layer; manual GUI conversion works).
- Blender 5.x removed compositor Mix/Math nodes — Multiply stages are skipped with reasons in the builder report; the ffmpeg compositor is the reference path.

## [1.5.2] - 2026-12-16

### Added
- **1:1 Reference Layer Decomposition (`krita_trace_reference_layers`):**
  - Border-seeded BFS background removal (preserves dark skin/shadows without punching holes).
  - Local black-hat ridge filter isolating crisp `04_Ink_Exact` lineart (including interlocking fingers, eyelids, watch hands) while keeping dark hair/beards on `01_Base_Flats`.
  - Under-ink pull-push color inpainting + 3-layer tonal separation (`01_Base_Flats`, `02_Shading_Multiply`, `03_Highlights_Screen`), plus optional hidden `05_Ink_Vector_Editable` (`emitVectorPaths: false` by default).
- **Zoomed Multi-Crop & Ink Edge F1 QA (`krita_compare_reference`):**
  - Added `inkEdgeF1` (`±2px` ridge overlap metric) and `subRegions` support for zoomed Face and Hands verification strips.


## [1.5.1] - 2026-12-16

### Added
- **Reference-Locked Character Creation & Tapered Ink (`style_reference.py`, `bridge.py`):**
  - Added `krita_analyze_reference` (`POST /reference/analyze`) to extract exact subject bounds, quantized multi-tone palettes, 20-slice anatomical width profiles, and simplified silhouette contours projected into Krita canvas coordinates (with optional `00_Reference_Underlay` import).
  - Added `krita_compare_reference` (`POST /reference/compare`) to render a 3-panel Studio QA comparison (`[Reference | 50% Ghost Overlay | Krita Drawing]`) with silhouette IoU and color similarity metrics.
  - Added `tapered_path`, `clip_path`, and `clear_clip` commands in `krita_draw_raster` for Catmull-Rom variable-width calligraphic ink ribbons and shadow-weighted silhouettes.
- **Sakuga Action FX (`sakuga_fx.py`):**
  - Added `krita_animate_sakuga_fx` (`POST /animation/sakuga_fx`) for frame-by-frame elemental FX, speed lines, and combat smears.
- **Safety, Visual QA, Off-Thread Render Jobs & Animation Craft References:**
  - Added `safety.py`, `visual_qa.py`, `render_jobs.py`, `layer_anim_ops.py`, plus `animation-director.md`, `sakuga-action-pipeline.md`, and `style-painter-turnarounds.md` craft playbooks.
- **Local-First Asset Workflow (`SKILL.md`):**
  - Standardized `assets/characters/`, `assets/environments/`, `scenes/`, and `Output/` production pipeline.


## [1.4.5] - 2026-12-16

### Improved
- **Volumetric God-Rays (`studio_comp.py`):** Upgraded to smooth bell-curve feathered horizontal alpha + vertical distance fade + optical blur so light shafts look silky and atmospheric instead of hard-edged bars.
- **2D Verlet Cloth / Cape Renderer (`studio_rig.py`):** Upgraded from flat polygons to smooth quadratic-bezier cloth silhouettes with directional cel-shaded gradient lighting, scalloped trailing hem, and internal fabric fold crease lines.

## [1.4.4] - 2026-12-16

### Added
- **4 Studio-Level 2D Animation MCP Tools (25 → 29 tools)** powered by modular `studio_rig.py` and `studio_comp.py`:
  - `krita_animate_rig` — Hierarchical 2D cutout skeleton animator with parent-child pivots, exact **2-bone analytic IK** (eliminating foot-skating), **2D Verlet cloth/cape/hair ribbon physics**, volume-preserving squash & stretch (`sx * sy = 1.0`), follow-through lag frames, moving-hold breathing, hybrid drawing-slot swaps, and automatic velocity smear trails.
  - `krita_lipsync_audio` — Zero-dependency pure-Python WAV acoustic analyzer (RMS + ZCR + 3-band Goertzel formants) + text alignment generating **Preston Blair / Rhubarb 9-viseme (`X, A–H`)** cue sheets with studio 1-frame audio lead and direct expressive anime/cartoon mouth rendering.
  - `krita_animate_camera` — Multi-plane 2.5D parallax camera rig with keyframed pan/zoom/rotation, automatic Z-depth rack-focus DoF blur, trauma camera shake, deterministic KyoAni atmospheric particles (`dust`, `petals`, `snow`, `rain`, `sparks`) + **ballistic impact `debris` scatter physics**, and single-frame **sakuga impact flashes** (`bw_flash`, `invert`, `radial_burst`).
  - `krita_apply_style_preset` — 7 studio *Satsuei* look presets (`anime_cel`, `ghibli_painterly`, `western_tv_cutout`, `spiderverse_comic`, `noir_ink`, `retro_vhs_90s`, `realistic_lighting`) featuring bright-pass bloom, warm 35mm film halation, volumetric god-rays, alpha-extracted **directional 2D rim lighting**, Kyoto Animation colored line art (*Nuru-sen*), shadow halftones, RGB split, vignette, and 35mm film grain.
- **1 New Native MCP Craft Reference Resource (4 → 5 resources)**: `krita://reference/studio-animation-rigging`.

## [1.4.3] - 2026-12-15

### Added
- **Glama Inspection & Registry Support**: Added `glama.json` (maintainer schema), hardened non-root `Dockerfile` + `.dockerignore` for automated MCP Inspector & quality grading, `smithery.yaml` stdio configuration, and `SECURITY.md`.

## [1.4.2] - 2026-12-15

### Added
- **Glama MCP Directory Verification**: Added live Glama score badge, directory card, and MCP Inspector link to `README.md`.

## [1.4.1] - 2026-12-15

### Added
- **Comparison Table ("Why Krita MCP Animator?")** in `README.md`.
- **1280×640 GitHub Social Preview Banner** (`assets/social-preview.png`) rendered live in Krita.
- **GitHub Issue Templates** (`.github/ISSUE_TEMPLATE/bug_report.md` and `feature_request.md`).

## [1.4.0] - 2026-12-15

### Added
- **One-Command Plug-and-Play Setup (`setup.mjs` / `npx -y github:keemyhas/krita-mcp-animator --setup`)**:
  - Automatically installs the Krita Python Bridge plugin across Windows, macOS, and Linux, pre-enables `enable_krita_mcp_bridge=true` in `kritarc`, installs the bundled Agent Skill + 4 Krita craft references, and auto-registers `"krita"` in detected MCP configs (Antigravity, Claude Desktop, Cursor) with `.bak` backups.
  - Added `--check` health diagnostic (`node setup.mjs --check`) and `--dry-run` preview mode.
- **Studio Hero Demo in README**: Added `assets/studio-demo.gif` showcasing the 220-frame *"The Rogue Reflection"* Studio Edition animation right at the top of the repository.

## [1.3.0] - 2026-12-15

### Added
- **Studio Bitmap Sprite Compositing & Animation (`image` command in `QPainter`)**:
  - Draw, animate, squash-and-stretch, flip (`flipX`/`flipY`), tint (`SourceAtop`), and crop (`crop`) high-res painted environment plates and AI/hand-drawn character sprites directly inside `krita_draw_raster`, `krita_draw_frame`, `krita_draw_frames_batch`, and `krita_tween_frames` with LRU in-memory image caching.
  - Built-in **border flood-fill background keying** (`keyBg`) removes exterior backdrops cleanly while preserving white eyes, teeth, and clothing inside characters.
- **2 New MCP Tools (23 → 25 total)**:
  - `krita_extract_sprite` — crop a pose from a character reference sheet, remove the backdrop via flood-fill + anti-aliased edge feathering, auto-trim transparent padding, save a reusable transparent RGBA PNG, and return an inline checkerboard QA preview.
  - `krita_composite_grade` — apply cinematic studio finish (atmospheric radial light wash, vignette, subtle anime film grain, and background Depth-of-Field Gaussian blur).

## [1.2.0] - 2026-12-15

### Added
- **4 Native MCP Reference Resources (`resources/list`, `resources/read`)** + progressive-disclosure skill references distilled from GDQuest's 57-video *"Learn Krita from Zero"* curriculum:
  - `krita://reference/game-asset-pipeline`
  - `krita://reference/layers-masks-filters`
  - `krita://reference/composition-symmetry-tiling`
  - `krita://reference/animation-and-vectors`
- **5 New MCP Tools (18 → 23 total)**:
  - `krita_add_mask` — attach non-destructive `transparencymask` (with grayscale `QPainter` gradients/shapes) or `filtermask` to any layer or group.
  - `krita_check_silhouette` — visual QA preview returning horizontally mirrored and/or pure black silhouette PNGs inline.
  - `krita_draw_symmetric` — `mirror_x`, `mirror_y`, `mirror_xy`, `radial`, and `snowflake` symmetric drawing engine.
  - `krita_tile_pattern` — zero-seam wrap-around tiling across all 9 edge offsets + inline NxN repeat preview.
  - `krita_tween_frames` — automated 2D keyframe tweening with easing curves (`linear`, `ease_in`, `ease_out`, `ease_in_out`, `overshoot`, `bounce`) and optional animating on twos (`step: 2`).
- **Enhanced `krita_manage_layer`**: added `inheritAlpha`, `alphaLock`, `colorLabel` (`0–8`), `action: "duplicate"`, `action: "merge_down"`, and `action: "create_clipping_group"` (1-call non-destructive Inherit Alpha clipping group).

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
