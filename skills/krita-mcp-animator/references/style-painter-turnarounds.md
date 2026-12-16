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

## PART A: 1:1 Reference-to-Krita Style Copying

### 0. Given vs. Generated Reference Intake (Mandatory)
Whenever you are **given a reference image** OR **asked to generate a reference** (via `image-generator`) for a character, prop, or environment:
- **If given a reference:** Save it immediately to `assets/characters/<name>/reference.<ext>` (or `assets/environments/<name>/reference.<ext>`).
- **If asked to generate a reference:** Prompt `image-generator` for a **flat solid neutral backdrop, zero floor shadows, non-overlapping turnaround panels, and a relaxed open A-pose (`20°–30°` arm clearance, open fingers)** so 1:1 decomposition and limb separation succeed cleanly on pass 1. Save the generated image as `assets/characters/<name>/reference.<ext>` (or `assets/environments/<name>/reference.<ext>`).
- **Trace 1:1 into Krita before animating:** Never animate a raw flat reference image directly—always decompose it into editable Krita layers (`krita_trace_reference_layers`) + articulated `parts/*.png` (or Z-depth `planes/*.png` for environments) inside the local Krita asset folder first.

### 1. 2-Path Reference-Locked Workflow (1:1 Fidelity)
Never eyeball `(x, y)` coordinates from memory — guessing inevitably drifts into generic overly-cartoonized proportions. Follow the **2-Path Contract**:
- **Path A — Views Present in Reference (`krita_trace_reference_layers`):**
  1. Call **`krita_trace_reference_layers`** (`imagePath`, `region`, `targetRect`, `emitVectorPaths: false` by default).
  2. This automatically removes the backdrop via border-seeded flood-fill and decomposes the view into **4 editable, animation-ready Krita layers**:
     - `01_Base_Flats` (quantized under-ink-inpainted base colors — dark hair/beards stay solid here, never hollowed out)
     - `02_Shading_Multiply` (`multiply` tonal shadows between fingers, under knuckles, and in cloth folds)
     - `03_Highlights_Screen` (`screen` eye catchlights, watch crystal, and metallic speculars)
     - `04_Ink_Exact` (local black-hat ridge matte preserving every 1–2px finger junction and facial crease)
  3. Pass `emitVectorPaths: true` only when you need an editable `05_Ink_Vector_Editable` centerline layer (created hidden) for frame-by-frame limb redrawing.
- **Path B — Synthesizing Missing Angles (e.g., 180° Back View):**
  1. Call **`krita_analyze_reference`** to lock onto the Front View's 20-slice `widthProfile`, `silhouetteContour`, and sampled `palette`.
  2. Paint `01_Silhouette_Flats` -> `02_Form_Light_And_AO` -> `03_Tapered_Ink` (`tapered_path` with `lightAngle: -135, shadowWeight: 1.35` and `taperStart`/`taperEnd: 0.25`) aligned to the exact same 10 horizontal proportion lines.

### 2. Mandatory Zoomed Sub-Region QA (`krita_compare_reference`)
Never rely on full-body silhouette IoU alone (which can hide hand or eye drift):
1. Run **`krita_compare_reference`** with **`subRegions`** for `face` and `hands` (e.g., `[{"name": "face", "rect": [0.22, 0.0, 0.56, 0.42]}, {"name": "hands", "rect": [0.20, 0.68, 0.60, 0.24]}]`).
2. Inspect the multi-row 3-panel QA sheet (`[Reference | 50% Ghost Overlay | Krita Drawing]`) via `read_file` and verify **`silhouetteIoU >= 0.88`** and **`inkEdgeF1 >= 0.90`** across full body, face, and fingers before exporting to `assets/characters/<name>/`.
3. Run `krita_check_silhouette` to verify silhouette readability.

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
- **1:1 Reference-Locked Trace + Rigging Workflow (Default):**
  - *Given or Generated Reference Views (Path A):* Run `krita_trace_reference_layers` (`01_Base_Flats`, `02_Shading_Multiply`, `03_Highlights_Screen`, `04_Ink_Exact`) aligned to `00_Proportion_Guides`, then verify zoomed `face`/`hands` crops with `krita_compare_reference` (`inkEdgeF1 >= 0.90`).
  - *Synthesized Missing Views (Path B, e.g., 180° Back):* Paint `tapered_path` + multi-pass shading locked to the Front View's `krita_analyze_reference` `widthProfile` and sampled palette.
  - *Pure Krita Original (No Reference):* Paint all 4 views directly onto Krita layers aligned to `00_Proportion_Guides` using `tapered_path` Bezier strokes.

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
