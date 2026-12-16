---
name: krita-style-painter-turnarounds
description: >-
  Paint characters directly into Krita by copying a reference art style stroke for
  stroke (line weight, tapering, lineless brushwork, cel/painterly shading, palette)
  and produce animation-ready multi-angle character body turnaround sheets (Front,
  3/4 Angular, Side, and Back views) with strict horizontal proportion guides and
  clean RGBA sprite extraction for 2D animation.
---

# Krita Style Painter & Character Turnaround Sheet Playbook

Use this skill whenever you need to:
1. **Copy a reference art style stroke-for-stroke directly into Krita** as clean, editable, animation-ready layers (instead of pasting flat static images that cannot be animated cleanly).
2. **Generate and paint full character body turnaround sheets** (**Front View, 3/4 Angular View, Side View, and Back View**) with strict anatomical proportion alignment so every angle stays 100% on-model during 2D animation.

---

## PART A: Stroke-for-Stroke Reference Style Copying in Krita

### 1. Lock Proportions & Palette with `krita_analyze_reference` (NEVER Guess Blind)
Never eyeball `(x, y)` coordinates from memory — guessing inevitably drifts into generic overly-cartoonized proportions. Before painting a single stroke:
1. Call **`krita_analyze_reference`** on the reference image (passing `region` in pixels or normalized `[0..1]` if cropping one panel of a multi-view sheet, plus `targetRect` on your Krita canvas and `importUnderlay: true` to place a locked `00_Reference_Underlay` at ~35% opacity).
2. Read the returned **`widthProfile`** (20-slice anatomical widths for crown, temples, cheekbones, jaw, neck, shoulders, waist), **`silhouetteContour`** (exact outer anchor points in canvas coordinates), and **`palette`** (exact sampled HEX values for Ink, Deep Shadow/AO, Base, Midtone, and Highlights).
3. Inspect the reference (`read_file`) to record its **Style DNA**:
   - **Tapered Calligraphic Ink (`tapered_path`):** NEVER use flat uniform `strokeWidth` across an entire character. Use `tapered_path` (`closed: true, lightAngle: -135, shadowWeight: 1.35`) on outer silhouettes so shadow edges swell organically (`4.5–5.5px`) while lit edges thin (`2.4–3.2px`), and use `tapered_path` (`taperStart: 0.25, taperEnd: 0.25, minWidth: 0.7`) on eyelids, nose bridges, lip corners, knuckles, and cloth folds!
   - **Multi-Pass Form Shading (NOT Flat 1-Tone Fills):** Combine base color fills with `clip_path` + `linear_gradient` / `radial_gradient` soft lighting (forehead/cheekbone/nose-bridge highlights, hair-fade gradients, cloth fold volume), warm/cool cel shadows, dark **ambient occlusion** (under beard, collar, lapels, nostrils, stethoscope), and crisp **specular glints** (eyes, metallic hardware, watches).

### 2. Native Krita Layered Painting Stack (Animation-Ready)
Create a high-resolution Krita document (`2400×1200` or `3200×1600` at `100 PPI`) and build every character view with this **non-destructive studio layer stack**:

1. `00_Reference_Underlay` *(optional, hidden before export)* — Semi-transparent reference imported via `krita_analyze_reference(importUnderlay: true)`.
2. `00_Proportion_Guides` *(hidden before export)* — 10 horizontal anatomical guide lines locked to `widthProfile` across all 4 turnaround views.
3. `01_Silhouette_Flats` — Clean closed Bezier `path` (`M/L/Q/C/Z`) local color blocks aligned to `silhouetteContour`.
4. `02_Form_Light_And_AO` — Clipped (`clip_path` or `create_clipping_group` with `inheritAlpha: true`) soft `linear_gradient` / `radial_gradient` volume light, cel shadows, and crevice Ambient Occlusion (under chin/beard, collar, lapels, nostrils, stethoscope).
5. `03_Tapered_Ink_Linework` — *(Skip for lineless styles.)* Variable-weight calligraphic ink via `tapered_path` (thick shadow-weighted outer contour, razor-tapered interior folds & facial creases). Optionally tint with `krita_apply_style_preset(lineArtLayer, lineTintColor)`.
6. `04_Highlights_Specular` — Crisp eye catchlights, skin forehead/nose-bridge sheen, and metallic speculars (stethoscope, watch, pins).

### 3. Mandatory Reference Overlay QA Loop (`krita_compare_reference`)
Never assume the first pass matches the reference:
1. Run **`krita_compare_reference`** (`referencePath`, `refRegion`, `canvasRegion` or `layerName`) to generate the **3-panel Studio QA Comparison** (`[Reference | 50% Ghost Overlay | Krita Drawing]`) + quantitative `silhouetteIoU` and `colorSimilarity`.
2. Inspect the 50% Ghost Overlay with `read_file`: if jawline, eye spacing, nose shape, shoulder slope, or collar alignment drifts by more than a few pixels (`silhouetteIoU < 0.80`), refine the strokes and re-verify until it locks onto the reference!
3. Run `krita_check_silhouette` to verify silhouette readability before exporting to `assets/characters/<name>/`.

---

## PART B: Multi-Angle Character Body Turnaround Sheets

Whenever a character will be animated across multiple shots, camera angles, or action choreography, build a **4-View Studio Turnaround Model Sheet** (`Front`, `3/4 Angular`, `Side`, `Back`) before animating scenes.

### 1. Standard 4-View Canvas Layout (`3200×1600` at `100 PPI`, Pure `#FFFFFF` Backdrop)
Arrange 4 evenly spaced vertical columns (`800px` wide each) with generous white margin between figures (zero overlap, zero floor shadows):

| Column | Angle | Primary Animation Role |
|---|---|---|
| **Col 1 (`x: 400`)** | **Front View (`0°`)** | Master symmetry, baseline height, facial geometry, front costume landmarks |
| **Col 2 (`x: 1200`)** | **3/4 Angular View (`45°`)** | **Primary acting angle** — reveals 3D torso/head volume, breaks flat symmetry, tests silhouette readability |
| **Col 3 (`x: 2000`)** | **Side / Profile View (`90°`)** | Nose/brow protrusion, spinal posture curvature, chest/back depth, stride clearance |
| **Col 4 (`x: 2800`)** | **Back View (`180°`)** | Rear hair/braids, cape/jacket tails, straps, backpack/gear, explicit Left/Right asymmetry |

*(Optional: Add a 5th column for `3/4 Back (135°)` on complex armored/caped action heroes.)*

### 2. Mandatory Horizontal Proportion Grid (`00_Proportion_Guides`)
Draw **10 crisp horizontal guide lines** across the entire `3200px` width from the master Front View so every single view aligns to the exact pixel—preventing height drift or head-size warping during rotation:
1. **Crown / Hair Peak** (topmost silhouette limit)
2. **Brow / Eye Line**
3. **Nose Tip / Bottom of Ears**
4. **Chin / Jawline**
5. **Shoulder Acromion Line**
6. **Chest / Bust Line**
7. **Waist / Belt Line**
8. **Hip / Crotch Line** (center of mass)
9. **Knee Joint Line**
10. **Solid Ground Baseline** (all feet planted flat on the exact same `Y` coordinate—never let feet float)

### 3. Production Model-Sheet Rules
- **Neutral Relaxed A-Pose:** Arms angled slightly away from the torso (`~20°–30°`) with hands open/relaxed so armpits, sleeves, and side torso details remain 100% visible for rigging and limb separation.
- **Explicit Asymmetry Callouts:** If the character has an asymmetrical badge, scar, holster, or hairstyle, verify anatomical **Left vs. Right** stays consistent across Front → 3/4 → Side → Back (never accidentally mirrored!).
- **Margin Color Palette Bar:** Place flat HEX swatch blocks (`Base`, `Shadow`, `Skin`, `Hair`, `Accent`) in the top-left margin so every downstream scene samples identical colors.
- **Hybrid Generation + Krita Cleanup Workflow:**
  - *Option 1 (Pure Krita Paint):* Paint all 4 views directly onto Krita layers (`01_Silhouette_Flats` → `04_Stroke_Linework`) aligned to `00_Proportion_Guides` using `krita_draw_raster` Bezier `path` strokes.
  - *Option 2 (Reference-Locked Hybrid + Krita Overpaint):* Generate a clean 4-view turnaround sheet on pure `#FFFFFF` via `image-generator` locked to the reference style, import into Krita aligned to `00_Proportion_Guides`, verify proportions with `krita_capture_canvas` + `krita_check_silhouette`, and overpaint any off-model strokes directly in Krita.

### 4. Standard Local Asset Folder & Animation Handoff
Save every raw-drawn character and environment directly into the project's local asset folders before building scenes:
- **Characters:** `assets/characters/<name>/`
  - `<name>_turnaround.kra` (master layered 4-view turnaround: Front, 3/4 Angular, Side, Back with 10-line proportion grid)
  - `<name>_rig_parts.kra` (12+ separate articulated limb layers with rounded joint overlap caps)
  - `parts/` (`head_front.png`, `head_3q.png`, `head_side.png`, `head_back.png`, `torso.png`, `upper_arm_l.png`, `forearm_l.png`, `thigh_l.png`, `shin_l.png`, etc., extracted via `krita_extract_sprite`)
- **Environments:** `assets/environments/<name>/`
  - `<name>_env.kra` (raw Krita painted environment split into Z-depth planes: sky `0.2`, distant horizon `0.5`, ground `1.0`, foreground `1.4`)
  - `planes/` (exported transparent/opaque plane PNGs for `krita_animate_camera`)
- **Scenes & Video Outputs:** Assemble into `scenes/scene_XX.kra` (animating limb-by-limb with `krita_animate_rig` 2-bone IK, Verlet `clothChains`, and frame-by-frame limb redraws) and render final `.mp4` videos into `Output/`.
