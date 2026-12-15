# Studio 2D Animation, Cutout Rigging, Lip-Sync & Compositing (*Satsuei*)

Production reference for building broadcast- and anime-grade 2D animations in Krita 5 with **`krita-mcp-animator` v1.4.4+**.

---

## 1. Cutout Rigging Hierarchy, Pivots & Overlap Art (`krita_animate_rig`)

Studios using Toon Boom Harmony, Spine 2D, and *Bluey*'s hybrid pipeline structure every character as a **directed parent-child bone tree** rooted at the center of gravity:

```
root (pelvis/hips)
├── torso (chest)
│   ├── neck → head
│   │   ├── hair_back   (z: -2, lagFrames: 3 or Verlet clothChain)
│   │   ├── eyes        (slots: open / half / blink / wide / smug)
│   │   ├── mouth       (slots: X, A, B, C, D, E, F, G, H driven by krita_lipsync_audio)
│   │   └── hair_front  (z: +4, lagFrames: 2)
│   ├── upper_arm_L → forearm_L → hand_L (slots: open / fist / point)
│   └── upper_arm_R → forearm_R → hand_R
├── thigh_L → shin_L → foot_L  (optional 2-bone IK chain)
└── thigh_R → shin_R → foot_R  (optional 2-bone IK chain)
```

### Core Rules
- **Pivot Placement:** Place `pivot: [px, py]` dead-center inside the anatomical joint (shoulder ball, elbow center, wrist, hip, knee).
- **Overlap Art:** Extend rounded joint caps slightly *under* the parent limb so rotating 90–140° never opens a seam or gap.
- **Hybrid Drawing Swaps:** Never animate everything with rigid rotation—use `slots` to swap hand gestures, eye blinks, and lip-sync mouth drawings on key beats.

---

## 2. 2-Bone IK, Volume-Preserving Squash & Stretch, Cloth Physics & Moving Holds

| Technique | Parameter in `krita_animate_rig` | Studio Purpose |
| --- | --- | --- |
| **2-Bone Analytic IK** | `ikChains` + keyframe `ikTargets` | Plants feet on the floor (eliminates foot-skating) and reaches props cleanly via law-of-cosines joint angles. |
| **Volume-Preserving Squash** | `squash: 0.8` (squash) or `1.25` (stretch) | Automatically applies `scaleY *= squash` and `scaleX /= squash` (`sx * sy = 1.0`) so mass stays solid. |
| **Follow-Through / Lag** | `lagFrames: 2..4`, `springAmp: 0.35` | Hair, ears, ties, and tails trail 2–4 frames behind parent velocity so parts never stop on the same frame. |
| **2D Verlet Cloth / Hair** | `clothChains` (`nodes`, `gravity`, `windX`, `damping`, `taper`) | Real multi-node ribbon physics reacting to character motion, gravity, and wind gusts. |
| **Moving Holds** | `breathAmp: 2.5`, `breathPeriod: 28` | Keeps held poses subtly alive with breathing micro-motion instead of looking frozen. |
| **Velocity Smears** | `smearThreshold: 32` | Auto-paints translucent motion-trail echoes whenever a bone snaps across the frame at high speed. |

---

## 3. Timing on 1s / 2s / 3s & Sakuga Impact Frames

- **Ones (`step: 1`, 24 fps):** Fast camera pans, rapid punches, snappy lip-sync, fluttering cloth.
- **Twos (`step: 2`, 12 drawings/sec):** Industry anime & TV standard—organic feel, half the render time.
- **Threes (`step: 3`, 8 drawings/sec):** Stylized comic / *Spider-Verse* snappy posing or slow heavy weight.
- **Sakuga Impact Frames (`impactFrames` in `krita_animate_camera`):** Insert a **single-frame** `bw_flash`, `invert`, or `radial_burst` on the exact frame a punch or slam connects to sell kinetic force.

---

## 4. Audio-Driven Lip-Sync: Preston Blair / Rhubarb 9-Viseme Chart (`krita_lipsync_audio`)

| Viseme | Mouth Shape | Phonemes / Sounds | Examples |
| :---: | --- | --- | --- |
| **`X`** | Relaxed closed neutral | Silence / rest | *(pause)* |
| **`A`** | Closed lips, slight press | `M`, `B`, `P` | *Mom, Baby, Pop* |
| **`B`** | Slightly open, teeth near-closed | `K`, `S`, `T`, `D`, `N`, `R`, `Z`, `EE` | *Sit, Bee, Key* |
| **`C`** | Medium open jaw | `EH`, `AE` | *Men, Bat* |
| **`D`** | Wide-open dropped jaw | `AA` (loud open vowels) | *Father, Ah* |
| **`E`** | Slightly rounded mid-open | `AO`, `ER` | *Off, Bird* |
| **`F`** | Tight puckered circle | `OO`, `OW`, `W` | *You, Show, Way* |
| **`G`** | Upper teeth on lower lip | `F`, `V` | *For, Very* |
| **`H`** | Open, tongue tip behind upper teeth | `L` | *Lull, All* |

### Studio Lip-Sync Rules
- **1-Frame Audio Lead (`leadFrames: 1`):** Always open the mouth **1 frame earlier** than the sound hits—human perception reads audio slightly faster than visuals.
- **Two Workflows:**
  1. **Direct layer paint:** Pass `wavPath` (or `script`) + `layerName: "Mouth"` to paint expressive procedural anime/cartoon mouths (or custom `visemeSprites`) straight onto Krita's timeline.
  2. **Rig-driven:** Omit `layerName`, read the returned `cues` array, and inject `poses.mouth.slot = cue.viseme` into `krita_animate_rig` keyframes so the mouth moves with the character's head bone!

---

## 5. Multi-Plane 2.5D Parallax Camera & Particles (`krita_animate_camera`)

Split scenes across Z-depth planes so camera pans, zooms, and rack-focus blur create cinematic depth:

| Plane | `depth` | Visual Behavior |
| --- | :---: | --- |
| Sky / Far Backdrop | `0.15 – 0.30` | Moves slowly; gentle background DoF blur |
| Far Scenery | `0.45 – 0.65` | Mid-slow parallax |
| **Hero Character Plane** | **`1.00`** | Default `focusDepth: 1.0` (tack sharp) |
| Foreground Framing / Bokeh | `1.35 – 1.65` | Sweeps fast across frame; soft foreground blur |

- Add **`particles`** (`dust`, `petals`, `snow`, `sparks`, `rain`) for Kyoto Animation atmospheric depth.
- Use **`shake`** (`6`–`18` px) for 3–5 frames right after an `impactFrame` hit.

---

## 6. Studio *Satsuei* Compositing & Look Presets (`krita_apply_style_preset`)

| Preset | Optical Recipe | Best For |
| --- | --- | --- |
| **`anime_cel`** | Bright-pass bloom + warm reddish-orange 35mm **halation** + subtle warm wash + fine film grain + vignette | Modern theatrical anime (KyoAni / Makoto Shinkai) |
| **`ghibli_painterly`** | Soft golden-hour diffusion + gentle highlight bloom + volumetric sunbeams + warm grain | Painterly fantasy & daylight exteriors |
| **`western_tv_cutout`** | Clean crisp clarity + subtle highlight lift (no heavy grain/vignette) | *Bluey*, *Archer*, modern vector TV |
| **`spiderverse_comic`** | Shadow halftone dot grid + 3px cyan/magenta RGB split + comic contrast | Graphic-novel & stepped-frame action |
| **`noir_ink`** | Deep chiaroscuro spotlight vignette + heavy grain + vertical film scratches | Detective noir & dramatic monochrome |
| **`retro_vhs_90s`** | Soft horizontal CRT scanlines + warm phosphor bloom + dark corners | 90s OVA & retro anime aesthetic |
| **`realistic_lighting`** | Bloom + halation + **volumetric god-rays** + alpha-extracted **directional 2D Rim Light** (`rimTargetLayer`, `lightAngle`, `rimColor`) | Cinematic backlit hero shots |

### Kyoto Animation Colored Line Art (*Nuru-sen*)
Pass `lineArtLayer: "InkLines"`, `lineTintColor: "#5A3832"`, `lineTintStrength: 0.45` to tint harsh black outlines with warm environment color via `SourceAtop`, blending characters seamlessly into painted backgrounds.
