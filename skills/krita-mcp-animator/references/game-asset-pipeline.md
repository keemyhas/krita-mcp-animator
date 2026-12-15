# Krita Game Asset & Illustration Pipeline (Concept → Block → Refine → Polish)

*Adapted from GDQuest's "Learn Krita from Zero" — Krita 5 reference.*

---

## 1. Pipeline Overview

Four sequential stages; errors propagate forward.

| Stage | Focus | Notes |
|---|---|---|
| **Concept** | Research + thumbnailing | Most essential step; every later step depends on it. Short in time, brain-intensive. |
| **Block** | Proportions, palette, base lighting | Foundation. "If you mess up the blocking, the final piece will look bad." |
| **Refine** | Form, lighting, material definition | Still making fundamental decisions; turns blocking into a "somewhat finished" picture. |
| **Polish** | Smooth shading, small details, contrast | Longest stage — typically ≥1/3 of total time; 50–90% for client/mobile/illustration work. |

- **Refine vs. Polish boundary:** Refine = *big picture* (composition, form, lighting, material). Polish = *small chunks* (smoothing shading, adding details).
- **Two blocking approaches:**
  - *Free painting* on a single layer, clean up afterward — suits illustrators/traditional artists, painterly backgrounds.
  - *Sharp silhouettes split across multiple layers* — preferred for gameplay assets (items, characters, UI) that must read sharply on screen; mirrors vector workflows (Illustrator, Affinity Designer, Inkscape).
- **Asset care triage** — three factors determine time investment:
  1. Story/gameplay importance (e.g., main character).
  2. Frequency of on-screen appearance (breakable boxes, hub areas, recurring NPCs).
  3. On-screen size (full-screen reward art = maximum detail).

---

## 2. Concept Phase

### 2.1 Research
- Start from the **requirement** (e.g., "mana potion, full-screen quest reward") and extract **keywords** for search.
- Reference sources:
  - **Google Images** — broad, variable quality; query both subject ("potion") and form ("bottle design").
  - **ArtStation / Dribbble** — professional game art; study how artists abstract real-world lighting and highlights.
  - **Pinterest** — DIY/creative real-world objects, witchcraft bottles, glowing liquids under varied lighting.
  - **textures.com** — neutral, high-res material close-ups (cork, glass impacts, window cracks); requires account. Best for studying *material* without lighting interference.
- **Composite referencing:** no single image needs to be copied. Pull color from one, silhouette/composition from another, lighting from a third.
- **Glass/potion believability notes:**
  - Real reflections are erratic — many small white shapes, full environment reflection (pots, windows, trees, sky). Must be **abstracted** for game assets.
  - **Rim light / outline lighting** (back light) is the standard UI trick to pop an asset off the background; often stylized/inconsistent (e.g., cork lit from left while body is lit all around) — acceptable stylization, but watch for errors.
  - **Dust accumulation** on upward-facing surfaces (bottle shoulders, cork) sells age.
  - **Cork texture seen through glass** appears blurred.
  - **Backlit liquid:** light from below bounces up through the potion; outline is textured/uneven, not a uniform contour line.

### 2.2 Thumbnailing
- Quick sketches/paintings to generate ideas; keep the good, discard the bad.
- Serves as mental warm-up — "take bad ideas out of your mind" early.
- Thumbnail silhouettes can be **reused and refined** later as blocked-in shapes.

---

## 3. Blocking Phase

### 3.1 Core Rules
- Use only **2–3 base colors** (example: blue, orange, gray).
- Two sub-steps: **(a) build silhouettes** of each component, **(b) add base lighting** (shade to indicate light direction).
- **Document size:** work at **2× final asset resolution**. Example: 2000×2000 px document → asset is at most 1000×1000 px in an HD game. Critical because transforms/liquify destroy pixel information.

### 3.2 Technique 1 — Outline + Fill (per-component layers)
1. Create a new layer; set **layer opacity to ~50%** so the sketch shows through.
2. Draw the silhouette outline with a **fixed-size round brush**, **weighted smoothing ON**:
   - **Distance: 40–80 px**
   - **Scalable distance: ON**
3. Fill with the **Fill tool**:
   - **Fast mode: OFF**
   - **Grow selection: 2–3 px** (2 px is often the sweet spot; 3 px too much at 2000×2000)
   - **Limit to current layer: ON** (ignores pixels on other layers)
   - **Alpha lock: OFF**, **Erase mode: OFF**
4. Clean up with **Eraser** and **Liquify**.
- **Sloppy-connect trick:** connect outlines imperfectly, fill, then erase/paint over bad areas.
- **Why separate layers per component:**
  - Gives a sharp mask to paint into via **Alpha Lock**.
  - Lets you sculpt each part individually with Liquify.
  - Makes overlapping shadows easier to paint.
- Layer count guidance: break shapes down heavily for complex assets; 2–4 layers suffice for simple assets or a traditional painterly look.

### 3.3 Technique 2 — Direct Painting of Silhouettes
- Use large brushes: **Ink brush**, **Fill flat directional**, **Shape painting tool**.
- Paint the whole silhouette in **one stroke** (e.g., each rope ring on its own layer).
- Fastest method for small, round, simple shapes; also ideal for thumbnailing appealing silhouettes.
- Refine afterward with Liquify.

### 3.4 Technique 3 — Shape Tool
- Use the **Shape tool** to draw clean outlines quickly.

### 3.5 Liquify (via Free Transform)
- Shortcut: **Ctrl+T** → in Tool Options, click the **water droplet icon** to switch to Liquify mode.
- Recommended parameters: **pen pressure ON for both Size and Amount**; **Amount = 0.05**, **Spacing = 0.05** for real-time fluid feedback.
- **Enter** validates and previews; re-invoking Ctrl+T reloads the saved transform for further sculpting.
- **Pitfall:** switching to another tool validates the transform permanently; validation **loses pixel information** — hence the 2× document size.
- **Liquify works on groups:** group all asset layers, Ctrl+T → Liquify → Enter; Krita recursively applies the transform to every layer in the group. Use for global proportion tweaks (e.g., narrowing the bottle).

### 3.6 Line-Drawing Discipline
- **Don't zoom in too far** — forces stroke fragmentation and produces small artifacts.
- Draw confident lines **from the elbow**; use the **wrist** for small details like round corners.

### 3.7 Color Palette Building
- Pick a starting tint with the **Color Picker**, then adjust with the **Hue/Saturation filter** — shortcut **Ctrl+U**.
- Splits color into **Hue, Saturation, Lightness** with real-time preview.
- Applies only to the **active layer or current selection** — safe for per-component color shifts.
- Use to verify relationships between the 2–3 base colors.

### 3.8 Layer Organization & Navigation
| Action | Shortcut |
|---|---|
| Select layer above/below in hierarchy | **Page Up / Page Down** |
| Move selected layer up/down | **Ctrl+Page Up / Ctrl+Page Down** |
| Pick layer under cursor | **R** + click |
| Add layer to selection | **Shift + R** + click |
| Clipping group | **Ctrl+Shift+G** |
| Toggle Alpha Lock | **/** (user-assigned in Keyboard Shortcuts editor) |

- Group related layers for clarity; fold groups.
- **Color tags:** tagging a group tags all contained layers; use **layer filtering** in the Layers docker to hide other groups and focus.
- Color-code groups so components are identifiable by color rather than name on return to the file.

### 3.9 Base Lighting
- Use a **soft airbrush** (or a basic sharp round brush) to suggest roundness/volume.
- Constrain painting to the shape with **Alpha Lock** (toolbar toggle) or **Clipping Groups (Ctrl+Shift+G)**.
  - Alpha Lock = traditional workflow, paint directly into each component; requires frequent toggling (hence the `/` shortcut).
  - Clipping groups = keeps shadow on its own separate layer.
- **Contact shadow on the ground:** small, not a large cast shadow — instantly adds 3D read and informs lighting on the bottle's base.
- Light direction example: top + slightly left → shadows and cast shadows fall **bottom-right**.
- Add **bounce light** (highlight at the bottom) and **contact shadows between components**.

### 3.10 Error-Checking Tricks
- **M** — mirror the canvas to detect skew/asymmetry; fix with the Transform tool.
- **Rulers + Guides** — drag a guide onto the asset as a straight reference line.
- **Zoom out and squint** — blur reveals silhouette consistency.
- **Rotate canvas** to change perspective; **5** resets rotation, **2** resets zoom.
- **Layer Styles → Color Overlay:** Normal blending mode, black color → toggling it turns the layer into a pure silhouette for balance checks.

---

## 4. Refining Phase

### 4.1 Brush Strategy
- Start by letting **colors bleed** across neighboring surfaces with a **soft noisy brush** — creates color for the smudge engine to sample and a visual guide for lighting.
- **Color Smudge brushes** (pink/purple thumbnails) sample canvas colors and mix them with the Color Picker color — seed tints first, then play with them.
- Use a **sharp flat brush** for a painterly, "sculpting" approach — each stroke carves the form and adds character.
- **Dry brush** strokes add local contrast and a weathered, lived-in material feel.
- Replace the soft blocking gradient with a **harder light/shadow separation**.

### 4.2 Detail vs. Big Picture
- Detailing requires constant balancing between per-part detail and overall composition.
- **Solo-artist workaround:** work on **at least two assets per day** and bounce between documents for a fresh eye (substitute for peer review).

### 4.3 Layer Separation Trade-off
- Many layers = independent control of each material/form.
- But **material interaction** (glass + liquid inside) is harder to paint across layers.
- Mitigation: after refining, **merge layer groups** or **add new layers at the top of the stack** to paint interactions freely.
- **Pitfall:** keeping glass and liquid fully separate left the glass lacking blur and inner reflections — it read as a cross-section rather than a full bottle.
- **Opaque-background trick:** a dark background behind the liquid implies an opaque bottle, removing the need to paint refraction; highlights added at the end sell the glass.

### 4.4 Lighting — Three Essentials
1. **Contact / occlusion shadow** — small, sometimes faint shadow where two surfaces meet; grounds the asset. The bottle-to-ground shadow is the most important.
2. **Bounce light** — light picks up surface color and reflects it onto nearby surfaces. Closer objects + more light = more color bleed. Examples: ground highlight on the bottle's base, blue on the rope, brown under the cork.
3. **Edge shading** — forms turning away from the viewer reflect light away from the camera, producing shade around edges. No formula; strong backlight can invert this into highlights. Requires a mental model of form built from observation and reference.

---

## 5. Polishing Phase

### 5.1 Working Method
- Mostly **local, zoomed-in painting**; lower pressure and opacity than in refining.
- **I** = decrease brush opacity, **O** = increase brush opacity.
- **Highlights** are painted on their own layer so they can be hidden while smoothing the underlying shading.
- **Blending brush presets** only mix/smooth existing canvas colors — apply **selectively**, not everywhere, to preserve contrast between smooth and rough shading. On glass this yields a slightly greasy, natural look.
- **Smudge brushes** (blue thumbnails, white strokes) *pull/move* existing pixels; **blending/mixing brushes** *mix* colors. Both are useful here.
- **Paint details on their own layer** (e.g., thick flake-like cork strokes) so opacity can be lowered for a softer feel, or the layer can be masked out.
- Process is slow and repetitive: go through **each layer** and clean up.

### 5.2 Backtracking
- Revisit earlier decisions if it improves the result. Example: lightening the bottle's backside and masking highlights to suggest transparency was **cancelled** — strong highlights on a dark background read better and give a base for value contrast and final details.
- Design goal: make the hero element (the mana drink) the visual center — the blue glow on dark background wins.

### 5.3 Color Grading
- Definition: improving final picture colors and lightness using **filters and blending modes** to adjust contrast, warmth, and overall look.
- Applied at the **end** of the asset pipeline as a global tweak to make the sprite pop on screen.

---

## 6. Color Mixing Brushes (Color Smudge Engine)

### 6.1 Identification
- Mixing brushes in the GDQuest/CR pack are marked with a **pink stroke** (indicates **Dulling** mode in the **Color Smudge** brush engine) and a **water droplet icon** (indicates a "wet" brush that drags color on the canvas).
- Four mixing presets:
  1. **Flat** — best for backgrounds/flat ground (e.g., scrolling-game roads); less suited to characters.
  2. **Textured soft** — soft with spiky edges; light circular strokes produce gaps (soft + character).
  3. **Simple round** — basic round style (Blizzard-like artwork); non-directional.
  4. **Soft round (wet)** — very wet blending; use in conjunction with any of the other three as a mixing tool rather than a paint-depositing tool.

### 6.2 Core Behavior
- On stroke start, the brush **samples canvas color** and blends it with the **foreground color** selected in the color wheel.
- **Pen pressure controls wetness**: light pressure = mostly canvas color (wet/blending); heavy pressure = dry/opaque paint.
- Unlike most default/online brushes (which are dry), these are designed to both blend with existing canvas color and lay down strong, opaque "thick paint" strokes (acrylic-style: opaque base layer first, then blend with lighter strokes).
- **Color-mixing quirk**: mixing blue over white canvas can yield unexpected light purple — this is the engine's algorithm. Compensate by modulating pen pressure to hit precise colors.

### 6.3 Workflow: Painting Inside a Shape
1. Make a selection (e.g., rectangular/marquee) → fill with base color on a **new layer**.
2. Enable **Preserve Alpha** (Inherit Alpha) on that layer so strokes are clipped to the filled shape.
3. Paint shadows/highlights freely — the brush blends with the base color underneath for soft shading.
4. Add **contact shadows** (e.g., between body and apron) and **separation shadows** (between overlapping cloth pieces) to define form.

### 6.4 Opacity Control for Blending
- Default shortcuts: **I** = decrease brush opacity by 10%, **O** = increase by 10%.
- Lower opacity → brush becomes a blending tool (e.g., black at low opacity only blends canvas color, adds no pigment).
-
