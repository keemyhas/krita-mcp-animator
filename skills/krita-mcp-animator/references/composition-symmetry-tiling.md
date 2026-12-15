# Krita Composition, Grids, Guides, Snapping, Symmetry & Wrap-Around Tiling

*Attribution: distilled from GDQuest's "Learn Krita from Zero" course.*

## 1. Grid

- **Docker:** `Settings > Dockers > Grid and Guides` (grid + guides share one docker).
- **Toggle:** `View > Show Grid` — default `Ctrl+Shift+'`.
- **Spacing** is saved per-document. Default square cells; **unlink** X/Y to make rectangular cells.
- **Lock-proportions pitfall:** with proportions locked, halving one value halves the other. To restore square cells, **unlink and reset manually**.
- **Subdivisions** group cells N×N and draw intermediate lines in a lighter style. When adding subdivisions, divide spacing by the same factor to keep cell size constant.
- **Grid offset** adds a gutter on the top/left (rarely needed).
- **Styling:** main and subdivision lines each get solid/dashed/dotted + independent color (blue or orange recommended).
- **Use cases:** icon/UI sizing (one icon per cell), sprite sheets and animation frame grids, tile sets (guarantees identical tile dimensions), web/graphic layout gutters (e.g. 128 px).

## 2. Guides

- **Prerequisites:** `Show Guides` checked in the Grid and Guides docker; **rulers visible** (`View > Show Rulers`) to read pixel positions and drag guides from.
- **Create:** drag from the **horizontal ruler** → horizontal guide; from the **vertical ruler** → vertical guide.
- **Edit:** hover a guide → double-arrow cursor → drag.
- **Delete:** drag the guide **outside the document** and release (any side).
- **Lock:** `Lock Guides` must be **off** to move/delete; turn **on** to prevent accidental moves while drawing/snapping.
- **Use cases:** straightening a scanned drawing (align a horizontal guide to the page top edge, `Ctrl+T` to rotate/translate the layer, verify with a vertical guide on the right edge); safe frames for multi-resolution/mobile UI; card/column layouts (guides every 2 major grid lines = 3 card slots); character balance checks.

## 3. Snapping

- **Toggle panel:** `Shift+S` opens the snapping popup; click any entry to toggle its checkbox.

| Target | Notes |
|---|---|
| Grid | Snaps to grid lines **and intersections**. Works even when the grid is **hidden**. |
| Guides | Works even when guides are hidden. |
| Orthogonal | Vector-only. Projects bounding-box edges to infinity (Photoshop smart-guide equivalent). |
| Node | Vector-only. Snaps to vector control points/nodes (polygon corners, Bézier/freehand path points). |
| Extension | Vector-only, **open shapes only**. Projects the tangent of the last path point; use to cap/close open shapes. |
| Intersection | Vector-only. Snaps to where two vector shapes cross. |
| Bounding Box | Vector-only. Snaps to the actual bounding box (no infinite projection). |
| Image Bounds | Snaps to top/left/right/bottom document edges. |
| Image Center | Snaps to the horizontal and vertical center lines (not just the center point). Not drawn visually — snap guides there to bisect the document. |

- **Tool support:** selection tools, shape drawing tools, vector tools, transform tool (corners when scaling), Move tool (layer **center** only snaps). Guide creation from rulers also snaps.
- **Key workflow:** snap guides to the grid → hide the grid → disable grid snapping → work against the few guide lines only.

## 4. Vector Layers (required for vector snapping)

- **Create:** Layers docker → dropdown arrow next to *Insert Paint Layer* → **Vector Layer**, or press `V`.
- Only shape tools work on vector layers: line, rectangle, ellipse, polygon, polyline, Bézier curve, freehand path.
- Edit with the vector tools at the top of the toolbox (e.g. vector selection to round rectangle corners).
- Vector layers do **not** respond to symmetry (see §6).

## 5. Comic Strip / Panel Layout Workflow

**Panel extraction:**
1. `Ctrl+R` → rectangular selection tool; select a panel on the background layer.
2. `Ctrl+X`, `Ctrl+V` → cuts the panel to its own layer.
3. Repeat per panel; `Ctrl+Shift+A` to deselect all.
4. Save as `.kra` to reuse the panel layers.

**Document setup:** A4 @ 150 PPI = 1240 px wide; a **40×40 px grid** divides evenly (1240/40 = 31 cells) so major grid lines land on page edges.

**Gutter:** with grid snapping on (`Shift+S`), drag guides 2 cells in from each edge; lock guides; enable snap-to-guides.

**Importing:**
- Right-click layer → **Copy Layer** in source doc → right-click → **Paste Layer** in target doc.
- Drag-and-drop image files onto the canvas → each file inserted as a separate layer.

**Non-destructive transforms — Transform Mask:**
- Right-click layer → **Add Transform Mask**; select the mask, `Ctrl+T` to scale/rotate/move. Original layer data is preserved; hide the mask to see the untransformed source.
- The Move tool still moves the underlying layer.
- A Transform Mask can also be applied to a **group**.

**Panel masking with Inherit Alpha:**
1. New paint layer inside the `page` group, at the **bottom** of the group.
2. Make rectangular selections snapped to guides; fill with any color.
3. Move layer to top with `Ctrl+Page Up` and lower opacity to check alignment.
4. To move a layer **into** a group: place it directly below the group, then `Ctrl+Page Up`.
5. Group all panels → enable **Inherit Alpha** on the group → the group inherits the alpha of the bottom filled layer, clipping all panels to the frame.
6. Keep the logo **outside** the group so it can overhang the frame.

**Cleanup tricks:**
- Elliptical selection + `Ctrl+X` / `Ctrl+V` to isolate a badge shape; `Shift+Delete` fills with background color.
- `Shift+R` + click selects the layer under the cursor.
- Move tool on a panel moves both the transform mask and the underlying drawing together.

## 6. Symmetry

### A. Toolbar symmetry (horizontal / vertical)
- Two toggle buttons; usable singly or together.
- Drag the handle to reposition the axis; drag the handle itself out of the way.
- **No snapping support** for symmetry axes.
- Per-button dropdown: **Hide line**, **Lock line**, **Move to Canvas Center**.
- Works with all shape drawing tools.
- **Does not work with selections.**
- **Does not work with vector layers** (shape tools on a vector layer ignore symmetry).

### B. Multibrush tool
- Shortcut: `Q` by default (author remaps to `Shift+B`). Same brush presets, smoothing, and assistants as Freehand Brush.
- **Axes:** toggle on/off; click the axis-point button then click-drag on canvas to place **and angle** the axis (angled axes are unavailable in toolbar symmetry).
- **Modes:**
  - **Translate** — N copies offset on canvas.
  - **Symmetry** — N radial axes around canvas center (2 = split in two, 3 = thirds, etc.).
  - **Mirror** — horizontal/vertical mirror about the (angleable) axis; combinable with toolbar symmetry.
  - **Snowflake** — radial symmetry + mirroring: 1 = horizontal mirror, 2 = H+V, 3 = 3 mirrored copies, 4 = 8 copies.
- Line tool (`V`) works with toolbar symmetry but **not** with multibrush radial symmetry.

**Symmetry selection trick (no native symmetric selection):**
1. Lower the layer opacity to see through.
2. Paint the selection outline with the multibrush (as if using an outline selection tool).
3. Fill the painted selection with the Fill tool.
4. Right-click layer → **Select Opaque** → yields a selection matching the layer content.

## 7. Wrap-Around Mode (Tiling)

- Toggle with `W`. Brush strokes wrap across canvas edges → seamless patterns.
- Works with drawing tools **and selection tools**.
- Combine with toolbar symmetry and multibrush (e.g. snowflake = 4 for corner pieces) to build tiles.
- **Pitfall — repetition:** unique details in one area become obvious when tiled. Zoom out frequently to preview repetition; distribute scratches, dust, and main pattern elements evenly.
- Even a good tile repeated 10–20× in-engine shows tiling unless broken up by props (characters, furniture, beams, foliage).
- Architectural tiles benefit from heavy symmetry (central unique element + 4 symmetric corners + symmetric panel divisions); natural materials need "organized chaos."

## 8. Selections as Masks

**Core concept:** Selection = opacity mask = alpha mask. A selection is a grayscale image: black (0%) leaves pixels unchanged, white (100%) applies full effect, grays weight the operation. Enable **Global Selection Mask** to visualize the selection as a mask layer.

- **Rectangular selection: `Ctrl+R`** (behavior applies equally to the ellipse tool). Click-drag defines start and end points.
- **Modifiers held *while drawing* (not before, not after):**
  - **Shift** — constrain proportions
  - **Ctrl** — use start point as center instead of corner
  - **Alt** — move the selection while drawing (snaps nearest bounding-box corner to cursor)
- **Outline Selection Tool:** freehand outline defines the selection; best with a tablet. **No default shortcut — assign one** (author uses `Q`). Antialiasing can be disabled in Tool Options for pixel art.
- **Add / Subtract / Intersect (works with *every* selection tool):**
  - Hold **Shift** before drawing → **add**
  - Hold **Alt** before drawing → **subtract**
  - Hold **Shift + Alt** before drawing → **intersect (multiply)**
  - Modifiers can be combined across different tools (e.g. rectangle add, then outline subtract).
- **Contiguous Selection Tool (magic wand equivalent):** selects the area around the clicked pixel based on color similarity. **Fuzziness** in Tool Options controls tolerance: high = accepts dissimilar colors; low = only near-identical colors. Use for uniform color/value regions (hair, ear shadow, body areas).
- **Selection display:** the **status bar, far-left icon** toggles **marching ants ↔ red overlay**. The red overlay reveals transparency/smoothness in the selection that marching ants cannot show.

## 9. Canvas Navigation & Pop-up Palette

| Action | Shortcut |
|---|---|
| New document | `Ctrl+N` |
| Pan | `Space+drag` or `Middle Mouse+drag` |
| Free zoom | `Ctrl+Space+drag` |
| Snap zoom | `Ctrl+Alt+Space+drag` |
| Zoom 100% | `1` |
| Fit to viewport (shorter side) | `2` |
| Fit to width | `3` |
| Rotate canvas | `Shift+Space+drag` |
| Rotate snapped to 15° | `Shift+Alt+Space+drag` |
| Rotate 15° CCW / CW | `4` / `6` (or `Ctrl+[` / `Ctrl+]`) |
| Reset rotation to 0° | `5` |
| Canvas-only / distraction-free | `Tab` |

- **Pop-up palette:** **right-click on canvas**. Top-left = foreground/background swatches; outer ring = quick-access brush presets; center = color picker (hue ring + saturation/value triangle); between picker and presets = color history; bottom-right icon = tag selector (default: **"favorite presets"**).
- **Color shortcuts:** `X` swaps foreground/background; `D` resets to black foreground / white background. Freehand brush always paints with the foreground color.
- **Advanced Color Selector docker** works identically to the pop-up picker. Top-left menu icon → alternative picker types; the **second option (square in the middle)** is recommended — vertical axis = value, horizontal axis = saturation (more precise than default).
- **Managing favorites:** Brush Presets docker → right-click preset → **Assign to tag → favorite presets**. Remove via the top dropdown → **favorite presets** → right-click preset → **Remove from this tag**.

## 10. Reference Workflow (PureRef)

- **PureRef** (free, Win/Mac/Linux): virtual reference board that floats over Krita.
- **Navigation:** Alt+drag or middle-mouse pan; mouse wheel or `Z`+drag to zoom; `Space` or double-click toggles zoom-to-image; `←/→` cycle images while zoomed; right-click+drag to move canvas.
- **Manipulation:** drag to move; Shift+click / box-select for multi-select; `Ctrl+drag` rotate (`Shift` = 45° increments); `Shift+Alt+drag` flip horizontal (left/right) or vertical (up/down); `Ctrl+Alt+drag` scale; `Ctrl+Shift+Alt+drag` opacity; `C+drag` crop; `Ctrl+N` add a note (moves with its image); `Ctrl+Shift+P` auto-pack images.
- **Save:** `Ctrl+S` → `.pur` file.
- **Overlay with Krita:** `Alt+1/2/3` = dark/light/transparent background presets; right-click → **Mode → Always on Top**; **Mode → Transparent to Mouse** (unlock with `Ctrl+T` or the PureRef tray icon). Recommended layout: small PureRef strip on one side, Krita canvas panned to the other side (Krita allows panning the canvas off-center, unlike Photoshop).
- **Settings:** "Embed local images and save file" — ON keeps pixels inside the `.pur` (portable, larger file); OFF links to disk (small file, not portable).
- Drag-and-drop images directly from a web browser; PureRef downloads and stores them.
