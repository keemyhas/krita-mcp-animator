---
name: krita-animation-director
description: >-
  Studio 2D animation art direction, storyboarding, color scripting, cinematography,
  and timing/X-sheet planning for Krita MCP productions. Use before animating any
  scene or commercial to break scripts into impact-locked shot lists, thumbnail
  storyboards, color scripts, camera staging (180-degree rule, eye trace, lens
  choices), and structured Krita MCP scene handoffs.
---

# Krita Animation Director — Art Direction, Storyboarding & Staging Playbook

Use this skill **before** creating final Krita animation documents whenever directing a multi-shot 2D animation, commercial, anime fight sequence, or short film. Great animation fails more often from weak staging, broken geography, or flat pacing than from drawing detail—nail the director's blueprint first.

---

## 1. The 5-Stage Director's Pre-Production Pipeline

1. **Script & Emotional Beat Sheet:** Break the narrative into 3 acts (Setup/Tension → Turn/Breakthrough → Climax/Resolution). Assign each beat a target duration (`1.5s–4.0s` for action cuts; `4.0s–8.0s` for atmospheric/dialogue beats) and exact frame budget at `24 fps`.
2. **Rough Thumbnail Storyboards (Clarity Over Polish):**
   - Follow Toniko Pantoja's core rule: *never spend hours rendering a shot that doesn't read in a 10-second rough thumbnail.*
   - Draw rough gesture thumbnails in Krita (`krita_draw_raster` on a `Storyboard_Rough` layer) testing composition, focal silhouette, and screen direction before generating or painting final plates.
3. **Animatic & Audio-First Timing (X-Sheet):**
   - Lock voiceover, key SFX hits, and musical downbeats first so every cut, anticipation, and impact frame lands on a real audio beat.
   - Mark exact **Exposure Sheet (X-Sheet)** cadences per shot:
     - **On 1s (`step: 1`, 24 drawings/sec):** Fast action, whipping camera moves, rain/particles, kinetic smears, elemental FX (`krita_animate_sakuga_fx`), impact frames. Locked studio renders use `lockFrameRate: true` at 24fps.
     - **On 2s (`step: 2`, 12 drawings/sec) — acting default:** Standard character acting, walks, dialogue gestures and head turns (`krita_animate_rig`), declared per element in the X-sheet. The timeline stays locked at 24fps; the render audit counts holds so declared cadence is never confused with a frame-rate drop.
     - **Moving Holds / 3s:** Emotional pauses, subtle breathing (`breathAmp`, `breathPeriod`), anticipation coils before explosive motion.
4. **Color Script & Value Keys:**
   - Map the entire sequence as a horizontal strip of small color/lighting keys showing the emotional temperature arc:
     - *Tension / Crisis:* Cool storm blues, desaturated slates, harsh fluorescent greens, tight shadows.
     - *Breakthrough / Action:* Warm amber or vibrant elemental accents (`#00D2A0`, `#FF6B00`) cutting through darks with high rim contrast.
     - *Clarity / Resolution:* Golden-hour volumetric sunbeams (`godRays: true`), open sky values, warm key light.
   - **Value Hierarchy Rule (Squint Test):** Keep backgrounds within **40–60% value contrast** (pushed back with atmospheric haze/DOF) and hero characters/FX at **80–100% contrast** so the focal point pops instantly even in grayscale.
5. **Director's Shot Manifest (Krita MCP Handoff):** Hand off a concrete per-shot spec (see Section 5) so production executes cleanly without guesswork.

---

## 2. Cinematography, Staging & Spatial Clarity

### Staging & Silhouette Readability
- **One Idea Per Shot:** Every cut must communicate one unmistakable action or emotion.
- **Silhouette Test:** Verify every hero key pose with `krita_check_silhouette`. If you cannot tell what the character is doing from a solid black silhouette, push the limb separation, Line of Action, and negative space before polishing.
- **Kill Visual Tangents:** Never let a background doorframe, horizon line, or prop edge kiss a character's head, shoulder, or weapon silhouette.

### The 180-Degree Rule & Screen Direction
- Draw an imaginary axis line between interacting characters (or along a character's travel direction). Keep the camera on **one side of that axis** across cuts so Character A always looks/moves left-to-right and Character B right-to-left.
- Only cross the 180-degree line intentionally (e.g., an aerial whip-pan or shock cut) to trigger deliberate disorientation.

### Eye Trace Across Cuts
- Track **where the viewer's eye sits** at the end of Shot A (driven by highest contrast, leading lines, or moving hands/eyes), and place the **entry focal point of Shot B** in that same screen quadrant so cuts feel seamless and hypnotic instead of jarring.

### Simulated Lens Psychology in 2D
| Simulated Lens | Visual Behavior in Krita (`krita_animate_camera`) | Emotional Purpose |
|---|---|---|
| **24mm Wide** | Strong perspective, deep parallax (`0.2..1.5`), sweeping pull-out/dolly | Scale, epic environments, chaos, institutional/world scope |
| **35mm Narrative** | Balanced perspective, natural spatial staging | Ensemble ward/room scenes, physical choreography |
| **50mm Intimate** | Minimal distortion, human eye-level framing, subtle handheld `shake` | Tension, focused character acting, dialogue |
| **85mm Telephoto** | Flattened depth, shallow DOF (`focusDepth` + `blurStrength`), tight framing | Emotional close-ups, UI/tablet inserts, intense pressure |

---

## 3. Shape Language & Art Direction Rules
- **Circles / Soft Curves:** Warm, approachable, trustworthy characters & calm environments.
- **Squares / Rectangles:** Grounded, authoritative, institutional stability.
- **Triangles / Diagonals:** Danger, speed, combat energy, unstable crises.
- **Line & Lighting Discipline:** Lock one consistent line language across the entire film—either tapered dark ink, KyoAni colored *Nuru-sen* (`krita_apply_style_preset(lineArtLayer, lineTintColor)`), or lineless painterly cel—and enforce the **3 lighting essentials** (contact/occlusion shadow, surface bounce light, directional Inherit Alpha rim light).

---

## 4. Action & Impact Beat Architecture
For every high-energy gesture or combat beat, direct the exact 4-phase rhythm:
1. **Anticipation** (6–12f on 2s): Opposite-direction coil to telegraph weight.
2. **Launch + Smear** (2–4f on 1s): Velocity smear (`smearThreshold`) + `krita_animate_sakuga_fx(effect: "speed_lines")`.
3. **Impact Frame** (1–2f): `krita_animate_camera` `impactFrames` (`bw_flash` / `invert` / `radial_burst`) + peak `shake` + ballistic `debris`/`sparks` burst.
4. **Follow-Through & Settle** (12–24f on 2s): Verlet cloth/cape/hair lag (`clothChains`), dust settle, breathing hold.

---

## 4.5 Pre-Scene 1:1 Krita Asset Gate (Mandatory Before `scenes/`)
Before creating or animating any `scenes/scene_XX.kra` file:
1. Ensure every cast character (`assets/characters/<name>/`) and environment (`assets/environments/<name>/`) has been saved locally.
2. If any character or environment uses a **user-provided reference** or **generated reference (`image-generator`)**, verify it has been **traced 1:1 into Krita** (`krita_trace_reference_layers` with `manifestPath` for characters/props; Z-depth decomposition `01_Sky`..`04_Foreground_Props` for environments), locked via zoomed `krita_compare_reference` with the same manifest (`inkEdgeF1 >= 0.90`, `IoU >= 0.92` — enforced: pass `referenceManifests` to `krita_validate_project` and `krita_render_animation` with `requireReferenceGate: true`; failing manifests refuse render), and saved as layered `.kra` + `manifest.json` inside the Krita asset folder (no PNG parts as authoring source).

---

## 5. Director's Shot Manifest Template (Handoff to `krita-mcp-animator`)

Before building any `.kra` file, produce a Shot Manifest table like this:

```markdown
| Shot | Timecode (Frames @ 24fps) | Lens & Camera Move | Screen Dir / Eye Trace | Color Script / Rim | Krita MCP Tools |
|---|---|---|---|---|---|
| S01 | 0:00–0:03 (0–71) | 24mm backward dolly (1.20→1.00) | L→R entry, eye exits center-right | Cool storm cyan `#4CC9F0` | `krita_animate_camera` (rain + parallax), `krita_composite_grade` |
| S02 | 0:03–0:05 (0–47) | 50mm push-in + impact `shake: 14` | Center-right lock → radial blast | Hot orange `#FF6B00` rim | `krita_animate_rig` (`slots` + `clothChains`), `krita_animate_sakuga_fx` (`combustion_ring`), `impactFrames: radial_burst` |
```

Always review rough key poses (`Frame 0`, midpoint, peak impact, final frame) with `krita_capture_canvas` + `krita_check_silhouette` before rendering full frame sequences.
