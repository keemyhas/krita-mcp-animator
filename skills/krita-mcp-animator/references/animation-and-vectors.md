# Krita 2D Pose-to-Pose Animation, Transforms & Vector Workflows

*Attribution: distilled from GDQuest's "Learn Krita from Zero" course.*

## 1. Traditional Pose-to-Pose Animation

### Planning (most important step)
1. **Acting** — define who the character is and what they do; act the scene out repeatedly. Record video reference (camera recall + biomechanical/emotional feel).
2. **Analysis** — break the sequence into smaller moves; assess timing and spacing; evaluate against the 12 principles (timing, spacing, exaggeration, arcs, squash & stretch, overlapping action). Create rough drawings with good proportions as visual notes.

### Pose Hierarchy
- **Key poses (extremes)** — most characteristic poses; delimit movement amplitude; must tell the story alone (get director feedback here before production).
- **Breakdowns (in-betweens)** — come *between* key poses but not necessarily at the midpoint; define motion, acceleration/deceleration.
- Plan either on one sheet/large Krita document, or as a sloppy basic animation in the timeline (author's preference — enables nudging frames for snappier timing).

### Production Passes
1. **Rough (blocking)** — sketchy but accurate; key poses + main breakdowns; nail proportions and body-part positions in space.
2. **Refining / inking** — trace over rough; clean lines.
3. **Coloring** — last.

### Workflow Notes
- **Pose-to-pose** (recommended for beginners) vs. **Straight ahead** (frame-by-frame forward; spontaneous but imprecise, requires experience). Experienced animators mix both.
- Skipping planning almost guarantees poor results.
- Modular/3D animation workflows resemble the game-sprite pipeline (planning → blocking → refining → polishing), but animation principles and posing are identical.

## 2. Animation Workspace & Dockers

- **Animation workspace** contains: Layers docker, Animation docker, Onion Skins docker, Timeline docker, plus a large canvas area.
- Krita is optimized for **traditional (frame-by-frame) animation** — no bone/rig/puppet system.

### Animation Docker
- Current frame field; **Start** and **End** frame fields for loop playback.
- Buttons: previous/next keyframe, previous/next frame, **Play**.
- **Frame rate** (fps) and **Playback speed** multiplier (e.g., 8 fps × 2 = double speed; × 0.5 = half speed).
- New keyframe / insert keyframe / delete keyframe buttons (redundant with timeline).
- **Drop frames** (on by default): skips frames to maintain target fps on slow documents. Keep on.
- **Auto key** (on by default, recommended): drawing on a new frame auto-inserts a keyframe; `Delete` also inserts a keyframe. Keep on.
- Toggles the Onion Skins docker.

### Timeline Docker
Three parts: animation layers list (left), **scrub bar** (top), timeline grid.
- **Navigation:** `Space` + right-click-drag = zoom timeline; `Space` + click = pan.
- **Scrub bar** = scrub/preview frames. Click-dragging *in the timeline grid* grabs/moves keyframes instead — use the scrub bar to preview.
- Author's custom shortcuts: `Alt+Left/Right` = previous/next frame; `Ctrl+Left/Right` = previous/next keyframe (also selects frames while moving; hold `Ctrl` to multi-select while navigating).
- `Left/Right` arrows navigate frames when focus is in the timeline, but navigate the layer hierarchy when focus is in the Layers docker — hence the `Alt` variants.
- **Selection:** click = select; `Shift`+click = range; `Ctrl`+click = toggle individual keyframes.
- **Move:** drag selected keyframes. `Alt`+drag = move all keyframes after the clicked one (shift everything forward). `Ctrl`+drag = duplicate keyframes.
- **Active keyframe** = last selected (marked with a small dot). **Active layer** = highlighted blue with orange dot; drawing only affects it.
- **Scrub bar right-click:** Insert Cells Left/Right, Clear Columns (deletes keyframes in all layers), Remove Columns (deletes content and shifts remaining keyframes left). Multi-select frames to insert/remove multiple columns.
- **Layer stack:** click layer to make active; `Page Up`/`Page Down` navigate layers. Right-click → **Show in Timeline** keeps a layer permanently visible in the timeline (useful for layers you always animate on).
- Clicking a frame does *not* change the active layer.
- Per-layer toggles in timeline: visibility, lock, alpha inheritance, alpha lock, onion-skin bulb.
- Right-click layer menu: add new layer, add new animation layer, add existing layer from Layers docker (sets Show in Timeline), remove animation layer. Groups can be added (visibility-toggleable from timeline) but not animated on.
- Zoom icon in top-left of docker as alternative to `Space`+right-click.

## 3. Onion Skinning

- Toggle via the **light bulb** in the Timeline docker (per-layer bulbs also in Layers docker) or the onion icon in the Animation docker.
- **Onion Skins docker:** top row shows relative keyframes — **blue = active**, **gray = inactive**.
  - `-1` and `+1` active by default → previous keyframe in **red**, next in **green**.
  - Add `+2`, `+3` / `-2`, `-3` to see up to three frames each direction.
- Bottom bars adjust **opacity per keyframe** individually.
- Advanced options (arrow at bottom of docker): change tint colors for previous/next frames, or disable tinting entirely (opacity-only).
- Recommended tinting ~**50%** so preview frames are distinguishable from the working frame.
- Settings are saved and persist across animations.
- Use to preview ease-in/ease-out, spacing, and arcs/paths of motion.
- **Walk-cycle rule:** onion skin is less useful for in-place game loops; animate along a path first, then shift keyframes back to animate in place for game-code control.

## 4. Move Tool (`T`)

- Fastest way to move a selection or layer; default shortcut `T` (as in Transform).
- Three selection modes in Tool Options:
  1. **Move current layer only** (default).
  2. **Pick layer under cursor** — selects layer based on where you click.
  3. **Move whole group** — if a layer inside a group is selected, the entire parent group moves.
- With mode 1, selecting a group in the Layers docker moves the whole group.
- Hold `Shift` while dragging to move the parent group instead of the individual layer.
- Slower/sluggish on complex documents (renders live); use Free Transform (`Ctrl+T`) for performance since it uses a preview.

## 5. Free Transform Tool (`Ctrl+T`)

### Activation & Widget
- `Ctrl+T` activates Free Transform from any tool. If the frame widget doesn't appear, check Tool Options → select **Free Transform** (first mode on the left) or right-click → Free Transform.
- **Pitfall:** pressing `Ctrl+T` while already on the Free Transform tool does *not* re-trigger the transform. Click to reopen the frame, or switch to another tool first.
- Widget anatomy:
  - **Inside frame** → move pixels.
  - **8 anchors** → scale (corners scale both axes; sides scale one axis).
  - **Frame edges** (cursor becomes opposing arrows) → shear/skew.
  - **Outside frame** → rotate.
  - **Center crosshair** → pivot point (cursor becomes a hand; click-drag to move).

### Move
- Only one move mode: always moves the layer or group being transformed.

### Rotate
- Pivot is bound by the widget frame — cannot rotate around a point outside the selection.
- No on-canvas snapping to 5°/15° increments.
- `Ctrl` + drag outside frame → **rotate in 3D space** (great for conforming shapes to perspective).
- Plain drag outside frame → rotate on Z-axis only (2D on canvas).
- `Shift` + rotate → snaps to 5° increments.

### Scale
- Scale is always relative to the **opposite anchor**; pivot is ignored by default.
- `Shift` + drag anchor → uniform scale.
- `Alt` + drag anchor → scale around the pivot.
- `Alt` + `Shift` + drag → uniform scale around pivot. **Quirk:** press `Alt`, click, *then* press `Shift` — pressing both before clicking doesn't work reliably.
- No direct on-canvas center scaling; use Tool Options numeric fields for that.

### Shear
- Hover frame edge until cursor shows two opposing arrows, then click-drag.

### Tool Options Docker (numeric precision)
- Enter numeric values to fine-tune transforms.
- **Scale around selection center** is only possible here.
- **Mirror/flip:** unlink the scale (click the link icon to toggle uniform scale), then enter a **minus sign** before the scale value (horizontal or vertical). Alternatively use vector/shape mirror.
- **Pivot:** 3×3 grid — click a cell to set the pivot position.

### Filtering Options (resampling)
Four filters: **Box (nearest neighbor)**, **Bilinear**, **Bicubic**, **Lanczos**.
- **Pixel art → Box filter** (only one that doesn't smooth pixels).
- **Bicubic** produces smoother results than Lanczos when scaling down paintings with tiny details.
- Default (Lanczos) is fine for most cases.

### Multi-Layer Transforms
- Free Transform only affects the **active layer** (bold name in Layers docker). Selecting multiple layers and pressing `Ctrl+T` transforms only the active one.
- To transform multiple layers: select them → `Ctrl+G` to group → select the group → `Ctrl+T`. `Ctrl+Alt+G` ungroups.
- **Transform selections across many layers:** select the top-level group, make a rectangular selection, `Ctrl+T` — Krita recalculates every layer in the group sequentially, preserving all layers (non-destructive to layer structure). Useful for cutout characters with separate outline/body-part layers.
- `R` (Select Layer tool) + click selects a layer under cursor; `Shift`+click with `R` selects multiple layers (does not select parent group).
- Navigate layer stack with `Page Up`/`Page Down` (author remaps to `Alt+[` / `Alt+]`) to reach a group, then `Ctrl+T`.

### Snapping Caveats
- `Shift+S` toggles snapping (grid, guides, etc.).
- **Scaling** snaps the bounding box to rulers/grid/guides reliably.
- **Moving** only snaps the *center* of the box — top/edge snapping to guides is unreliable. Use scale-snapping for precise sprite alignment.

## 6. The Five Transform Modes

1. **Free Transform** — move/scale/rotate in space (default).
2. **Perspective** — conform selection to scene perspective.
3. **Warp** — deform via control points (predefined grid or hand-placed); can work inside the shape (puppet-warp-like).
4. **Cage** — deform via hand-defined closed shape; works on silhouette.
5. **Liquify** — brush-based sculpting (move, grow/shrink, twirl, offset, eraser).

Categories: modes 1–2 **place** the selection; modes 3–5 **sculpt** it.

### Perspective Transform Mode
- Drag the four corner points of the bounding box individually to place a plane in 1-, 2-, or 3-point perspective.
- Zoom out or squash the selection hard → **red circles = vanishing points** appear. Click-drag a vanishing point to re-aim transform edges.
- A 2D plane bounding box yields up to **two vanishing points** on screen.
- Use when Free Transform's 3D rotation isn't enough (illustration/concept art); rarely needed for 2D side/top-down/isometric game views.
- **Workflow:** place/scale with Free Transform first, then switch to Perspective to tweak. Multiple transforms in a row are fine on large documents.
- Can distort proportions deliberately (e.g., enlarge top of a door for a cartoony look).

#### Modular Asset Workflow (concept art)
- Paint textures on separate layers; pick with `R`, duplicate with `Ctrl+J`, transform onto walls.
- Erase overlaps with a soft brush; clip result to the walls layer group.
- Non-destructive alternative: use masks.

### Warp Transform Mode
- Default: **4×4 grid of nodes** appears. Drag nodes to deform.
- **Subdivision** value in Tool Options changes grid density.
- **Manual nodes:** click the radio button next to **Draw**, then click anywhere to add nodes. `Ctrl+Z` cancels adding/moving a node — there is no per-node delete.
- Press **Lock Points** in Tool Options when done adding nodes, then deform.
- **Multi-select nodes:** `Ctrl`+click (selected nodes turn red). Move/rotate them together around their center of mass.
- **Rotate selection:** click-drag *outside* the bounding box (with multiple nodes selected, rotates around their center of mass).
- **Scale multiple nodes:** `Ctrl` + click-drag away from nodes (scales down/compresses).
- **Anchor Strength** parameter: controls deformation algorithm.
  - **Weak** — preserves silhouette well (good for square textures).
  - **Strong** — better for rounded shapes.
  - Experiment per situation (documentation is sparse).
- **Flexibility** slider: how strongly nodes influence neighboring pixels; values **1–2** work well in most cases.
- Good for compressing/expanding parts of a texture (e.g., compress roof tiles at top, expand at bottom for perspective foreshortening).

#### Clones Array (Layer menu)
- Clones a tiling texture into a grid; creates **live clones** (editing the original updates clones).
- Set **Columns** and **Rows** (e.g., 2×2); Krita auto-fills offset/distance for same-size copies.
- Select all textures → `Ctrl+E` to merge into a bitmap.

#### Tiling Texture Cleanup
- Right-click layer → **Add Transparency Mask**; select mask, set color to **Black**, paint to erase excess tiles (shadows, edges).
- Tiling textures always need edge cleanup; acceptable to skip for concept art.
- Author's preference: keep detail textures transparent and apply over a base paint so each asset stays unique.

### Cage Transform Mode
- Manually place control points around the selection to form a **closed cage**; then select/move points like Warp.
- Simpler than Warp; always user-defined points.
- **Smoother deformation** than Warp — doesn't break straight lines as much.
- **Pitfall:** if the cage cuts through the sprite, deformation will cut the sprite. Place nodes outside the silhouette.
- Harder to do localized compression (e.g., compressing roof tiles at top) — deformation is very smooth/subtle; requires pushing nodes hard.
- Both Warp and Cage are good for organic silhouette/proportion tweaks and design variations.

### Liquify Transform Mode

#### Activation
- `Ctrl+T` → click the **Liquify** icon in Tool Options.

#### Sub-modes (plus Eraser)
1. **Move** — push/pull pixels along the brush stroke. Most versatile: tweak silhouettes, scale body parts, shift interior pixels, refine curvature.
2. **Grow/Shrink** — lens zoom-in effect; `Ctrl` (or **Reverse** checkbox) shrinks. Useful for bulging (e.g., head size) and tightening seams/straps/zippers.
3. **Twirl** — rotate shapes clockwise/counterclockwise (Reverse toggles direction). Occasional use: water vortex effects, accentuating hanging-cloth angles.
4. **Offset** — gravity-like push perpendicular
