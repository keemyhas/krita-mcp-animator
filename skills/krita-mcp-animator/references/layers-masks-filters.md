# Krita Layers, Blending Modes, Masks & Non-Destructive Filters

*Adapted from GDQuest "Learn Krita from Zero" — Krita 5 reference.*

## 1. Layers Docker — Core Operations

| Action | Shortcut / Method |
|---|---|
| New paint layer | `Insert` or `+` icon |
| Select layer | Click; `Shift+click` = contiguous range; `Ctrl+click` = toggle individual |
| Pick layer from canvas | Hold `R` + click (`Shift+R+click` adds; `Shift+R+drag` selects all under cursor; skips locked layers) |
| Navigate stack | `Page Up` / `Page Down` (also enters/leaves groups) |
| Move layer up/down | `Ctrl+Page Up` / `Ctrl+Page Down` (open group = enters it; closed group = skips over) |
| Rename | Double-click name or `F2` |
| Edit properties (multi-select) | `F3` — name, visibility, lock, Inherit Alpha, Pass Through, Alpha Lock, channel, blend mode, opacity, color label |
| Duplicate | `Ctrl+J` (multi-selection OK) |
| Merge | `Ctrl+E` (multi-selection OK, incl. groups) |
| Delete layer | `Shift+Delete` (plain `Delete` only clears content) |
| Group / Ungroup | `Ctrl+G` / `Ctrl+Alt+G` (ungroup also pulls layers out of parent group) |
| Cut / Copy selection to new layer | `Ctrl+Shift+J` / `Ctrl+Alt+J` (single layer only) |

**Drag-and-drop indicators:** rectangle around a layer = drop above (or *into* if group); thin line = insert at that exact hierarchy position.

**Visibility & isolation:**
- Eye icon: filled = visible, empty = hidden.
- `Ctrl+click` eye = isolate that layer/group (toggle to restore).
- **Isolate Layer mode** (right-click layer): only selected layers are affected by canvas ops; visibility untouched. Clicking any layer exits.

**Color tags / labels:**
- Right-click selected layers → assign color (or set via `F3`); click cross to remove.
- Filter icon next to blend-mode dropdown lists colors in use; click one or more to filter. **All** restores. **No Label** shows untagged only.
- Filtering retains the current selection and keeps parent groups visible for hierarchy context.

## 2. Blending Modes

**Two locations, different behavior:**
- **Layers docker dropdown** = non-destructive, applies to whole layer, editable anytime.
- **Toolbar dropdown** = destructive, baked into pixels as you paint; saved with brush presets.

| Mode | Behavior / Use |
|---|---|
| **Normal** | Replaces pixels below; respects brush opacity/softness. |
| **Erase** | Inverse of Normal; what the eraser tool switches to. |
| **Multiply** | Darkens. Shadows, coloring grayscale. Works well with oranges/greens. |
| **Screen** | Lightens toward picked color. |
| **Lighten** | Paints only where picked color is *lighter* (moss in cracks, dark crevices). |
| **Darken** | Paints only where picked color is *darker* (over highlights). |
| **Overlay** | Light colors lighten + contrast; dark colors darken + contrast. Multiply+Screen with contrast boost. Great for grayscale coloring. |
| **Color Dodge** | Brightens only; brighter picked color = stronger. Soft shading, blown highlights. |
| **Color** | Replaces hue + saturation, preserves luminosity. Recoloring, grayscale coloring. |
| **Greater** (Mix) | Prevents new strokes from increasing opacity past current max — fixes overlapping transparent strokes with pixel brush engine. |

**Toolbar shortcuts** (`Shift+Alt+<letter>`): `N` Normal, `M` Multiply, `S` Screen, `O` Overlay, `D` Color Dodge, `C` Color, `G` Lighten, `K` Darken. Full list: Preferences → Keyboard Shortcuts → blending mode category.

**Pitfall:** Color Smudge brushes blend on canvas and only apply color when pressed hard — can produce unexpected results with blend modes.

## 3. Transparency Masks

A **grayscale paint layer** attached as a child of a layer, controlling that layer's alpha. Non-destructive erasing: black = 0%, white = 100%, grays = intermediate.

- **Add:** right-click layer → **Add → Transparency Mask**. No default shortcut — assign one in Keyboard Shortcuts.
- **Paint:** color selector restricts to black/white/gray; any brush works. Black erases, white restores — fully reversible.
- **View mask content:** `Alt+click` mask thumbnail.
- **Move/group:** masks move like layers; moving into a group makes it affect the whole group.
- **Stacking:** Krita allows any number of masks on one layer.

**Filters on masks:** apply filters directly to a mask. Example: paint a radial gradient on a mask over a blurred layer, then run **Levels** (`Ctrl+L`) on the mask — push blacks up and grays toward whites to sharpen the transition and control depth-of-field falloff.

**Convert Layer → Transparency Mask:** right-click → **Convert → Transparency Mask** (desaturates layer, uses it as mask).
- *Recoloring dark values:* blue-filled layer, blend mode **Color**, add converted mask as child, **invert mask** (`Ctrl+I`), refine with **Levels** to target dark ranges. Lower opacity to taste.

**Game-art use cases:**
- *Highlight polishing:* `Ctrl+Shift+G` clipping group → paint highlights → add transparency mask → paint black with smudging brush to push back alpha whites. `I` lowers brush opacity, `O` raises.
- *Dirt/rust/blood:* clipping group → paint dirt from bottom → enable **Preserve Alpha** (`/`) to darken/redden → add transparency mask → erase from sides, top, contact areas. Judge at in-game size.
- *Depth of field:* blur a duplicate layer, mask it, refine with Levels.

## 4. Preserve Alpha & Inherit Alpha (Clipping)

**Preserve Alpha** (`/`): restricts painting to existing pixels of the current layer. **Destructive.**

**Inherit Alpha** (alpha icon on layer row; crossed alpha = ON): layer clips to the alpha of **all other layers in the same group**; if not in a group, clips to all layers in the document.
- Inherits from **multiple layers simultaneously** (unlike Photoshop's single-layer clipping).
- Works on **groups** as well as paint layers.
- **Nested hierarchy:** a child inside a group can inherit the group's alpha while the group inherits from a base layer below — multi-level clipping (cork → bottle, liquid → bottle, label → bottle).

**Global shadow workflow:**
1. New layer above character layers, toggle Inherit Alpha ON.
2. Set blend mode to **Multiply**.
3. Paint with light brown airbrush — shadows apply across the whole character on one layer, respecting sprite transparency.

**Quick clipping group:** `Ctrl+Shift+G` on a selected layer creates a group containing the original layer **plus a new paint layer with Inherit Alpha toggled off**. Paint immediately and non-destructively; change opacity, blend mode, or delete the shadow layer anytime.

## 5. Filters

**Desaturate** (`Ctrl+Shift+U`): **Luminosity** recommended (perceptual, preserves brightness/contrast). Lightness can wash out; Average, Min, Max — avoid.

**Hue/Saturation** (`Ctrl+U`): operates on selected color range (selector at bottom). HSL sliders; **Colorize** checkbox grayscales then applies chosen hue — good for base-toning grayscale. Nudge Hue one direction while adjusting Saturation/Lightness to boost shadows or shift mood.

**Gaussian Blur** (Blur category): Radius controls strength; H/V radii linked by default — click link button to unlink for directional blur. Combine with transparency mask for depth-of-field.

**Sharpen / Unsharp Mask:** Sharpen is fixed and may be too strong/weak. Unsharp Mask: **Amount** (1–2 often enough; default too strong), **Radius** (larger for larger images), **Threshold** (how different neighbors must be before sharpening; higher = fewer pixels; 0 = uniform).

**Levels** (`Ctrl+L`):
- *Input levels (top):* histogram of image values. Black slider right = darker/more contrast; white slider left = brighter; middle gray right = darker midtones, left = lighter. Compress range using histogram to find where whites actually sit.
- *Output levels (bottom):* remaps output range. Left = min output (raising removes pure blacks); right = max output (lowering caps whites).
- Use **Preview** to compare.

**Color Adjustment / Curves** (`Ctrl+M`): horizontal ramp = input, vertical = output. Drag corner points to remap black/white; click curve to add control points. Straight diagonal = values preserved; curvature = contrast change in that range. Add a second point to pin a range (e.g., pin darks, boost highlights).
- **Channels:** RGBA, R/G/B, **Alpha**, **Lightness**.
- *Lightness:* change brightness without blowing out colors (RGBA boosts color contrast too).
- *Alpha:* reshape opacity curves. Pull bottom-left point right to erase near-transparent stray pixels and tighten sprite edges — key for game sprite cleanup. Also tweaks soft gradient falloff.

**Color Balance** (`Ctrl+B`): **Shadows / Midtones / Highlights**, each with Cyan↔Red, Magenta↔Green, Yellow↔Blue sliders. Use for color contrast (e.g., yellow highlights + blue shadows).

**Threshold** (Edges): level slider — below → black, above → white. Primarily a masking tool.

**Wavelet Decompose** (Image): splits image into layers by detail frequency, each set to **Grain Merge**. Portrait use: paint mid-gray on high-frequency scales (3–4) to remove blemishes while preserving skin grain and sharpness.

**Gradient Map:** maps image values to gradient colors (dark → left, bright → right). Mood changes, base-coloring grayscale. In Krita 4+ works as a **filter layer** with selectable blend modes (Copy default; Overlay adds contrast + saturation) and opacity.

**Filter Layers & Filter Masks:**
- **Filter layer:** Add-layer dropdown arrow → **Filter Layer** (like Photoshop adjustment layers, but more powerful). Non-destructive; edit later via right-click → Properties or `F3`.
- **Filter mask:** from the filter dialog, click **Create Filter Mask** to attach to a layer.
- **Painting on a filter layer/mask:** paint black to negate the filter locally; use gradient tool (black→transparent) for soft falloff.

**Cross-Channel Adjustment Curves ("Blend If"):** Filter layer → **Cross Channel Color Adjustment**. Pick a **channel** to modify (e.g., Alpha) and a **driver channel** (e.g., Lightness; also Saturation).
- *Sky isolation example:* Channel = Alpha, Driver = Lightness. Add a point at mid-gray on x-axis and raise to full opacity on y; pull left point right to fade darks. Steeper line = sharper transition; wider point spacing = softer. Upper half of y-axis stays opaque — focus on the line between the first two points.
- Combine with a **transparency mask on the group** (black gradient) to remove foreground, then apply a **Gradient Map filter layer** inside the group to color-grade only the sky. Add a separate filter layer below for the foreground.

**Other:** **GMIC** (bottom of Filter menu, 400+ effects, multi-threaded on Windows); **Halftone** (Artistic).

## 6. Quick Reference — Misc

- **Soft Proofing** (`Ctrl+Y`): configure color model in Image Properties → Soft Proofing tab. Grayscale preview checks value composition.
- **Stroke Selection:** Edit menu.
- **New Layer from Visible:** equivalent of Photoshop's Copy Merged.
- **Numeric input boxes accept expressions:** `*2` doubles brush size, `-200` offsets position by −200 px. Supports multiplication, division, addition, units.
- **Move tool nudging:** arrows = 1 px; `Shift+arrow` = 10 px.
- **Free Transform snapping:** hold `Shift` to snap to H/V axes and 15° increments. Show X/Y via Tool Options → Show Coordinates.
- **Snapping menu:** `Shift+S` on canvas — toggles snapping for grid, guides, vector shapes, geometric tools, transform tool. Layer bounding boxes do not snap to guides; only selection centers do.
- **Convert group → animated layer:** Layers menu (animation workspace) — each layer becomes one frame.
- **Animated brush tips:** import GIMP `.gih` via Brush Preset Editor → Import Resources; frames selected by drawing angle or pen pressure.
- **Pixel brush engine:** Ratio (pressure-driven squash), Fuzzy Stroke (randomizes per stroke rather than per dab — subtle hue variation).
- **Use Pen Pressure toggle:** add via Settings → Configure Toolbars → Brushes and Stuff toolbar.
- **Quick Brush engine:** fast, size + spacing only, no pressure opacity/flow — large documents/inking.
- **Animated masks:** transparency masks and filter layers can be animated like paint layers.
- **Graph editor:** animates layer opacity only.
- **FFmpeg video export & animated GIF export.**
- **Spriter export:** converts full layer hierarchy for rigging.
- **Shortcut schemes:** Default, Photoshop-compatible, Paint Tool SAI-compatible (Preferences → Keyboard Shortcuts and Canvas Input Settings).
- **Zoom relative to mouse:** Canvas Input Settings → Zoom canvas → Relative Zoom mode.
