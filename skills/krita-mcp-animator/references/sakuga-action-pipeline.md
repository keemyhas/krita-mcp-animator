# Sakuga 2D Action & Elemental FX Production Pipeline

Use this playbook when directing high-energy 2D action choreography (e.g., *Legend of Korra* / *Studio Mir* / *Fortiche* painterly lineless combat, elemental FX, whip-pans, and kinetic impacts) through `krita-mcp-animator`.

---

## 1. Shot Structure & Sakuga Timing (24 fps)
- **Short, readable cuts (1.5–4.0s / 36–96 frames):** Avoid long static 10-second wide shots with stiff puppet motion. Cut cleanly on action beats:
  1. **Stance / Anticipation** (6–12 frames on 2s, slow coil)
  2. **Launch / Smear** (2–4 frames on 1s, rapid elongation + velocity smear)
  3. **Impact Frame** (1–2 frames: `bw_flash` / `invert` / `radial_burst` + peak camera `shake` + ballistic `debris` burst)
  4. **Follow-Through / Recoil / Slide** (12–24 frames on 2s with Verlet cape/hair settling & dust clouds)
- Lock exact **impact frame indices** before animating so `krita_animate_rig`, `krita_animate_sakuga_fx`, and `krita_animate_camera` hit on the exact same frame.

---

## 2. Asset Strategy: Lineless / Painterly Hybrid (Avoid Stiff Cutouts)
Pure single-sprite cutout rigs look rigid on foreshortened punches, crouches, and mid-air twists. Use the **Hybrid Extreme-Pose + Multi-Plane Plate** workflow:
1. **Overscanned Z-Depth Plates (`2×–3×` width):** Generate or paint separate clean environment planes:
   - `depth: 0.2` — Sky / clouds / atmospheric horizon
   - `depth: 0.5` — Distant mesas / buildings / mountains
   - `depth: 1.0` — Ground plane / arena floor
2. **Lineless Extreme-Pose Sprite Sheets:** Generate or paint **4–6 extreme poses per shot** (anticipation, strike, crouch, recoil, airborne) on a pure `#FFFFFF` or chroma backdrop, matching painterly 2-tone cel-shaded silhouettes.
3. **Extract Clean RGBA Sprites:** Run `krita_extract_sprite(mode: "flood")` (or `mode: "chroma"` for enclosed gaps between limbs) on each pose.

---

## 3. Articulated Action & Cloth/Cape Physics (`krita_animate_rig`)
Drive hero characters on `04_Characters_Base` using **`krita_animate_rig`** (`step: 2` for weighty acting, `step: 1` for fast impact bursts):
- **Hybrid Slot Swaps (`slots`):** Snap between foreshortened extreme-pose sprites at anticipation → impact → follow-through so anatomy deforms convincingly.
- **2-Bone Analytic IK (`ikChains`):** Anchor feet to the ground during stances, crouches, and slides so there is zero foot-skating.
- **2D Verlet Cloth Physics (`clothChains`):** Attach flowing capes, sashes, scarves, and long hair with `gravity`, `windX`, `windFreq`, and `damping`.
- **Automatic Velocity Smears (`smearThreshold`):** Set `smearThreshold: 24..36` for automatic translucent smear echoes on fast limbs/weapons, paired with volume-preserving `squash` (`sx * sy = 1`).

---

## 4. 24 fps Elemental Sakuga FX (`krita_animate_sakuga_fx`)
Use **`krita_animate_sakuga_fx`** on `02_FX_Atmosphere_Back` (behind characters) and `06_FX_Kinetic_Smears` (in front of characters) at **`step: 1` (`24 fps`)**:
- **`lava_wave`:** Multi-layered turbulent painterly Bezier lava/fire waves (crimson base → molten orange mid → `#FFF3B0` glowing crest + radial heat bloom + rising embers).
- **`water_whip`:** Cubic-Bezier water-arm tendril whipping from `origin` to `target` with sinusoidal propagation, translucent cyan/teal body, white specular ribbon, and flying droplets.
- **`combustion_ring`:** Concentric jagged expanding shockwave rings centered at `origin` with hot core flash and rapid ease-out fade.
- **`fireball_barrage`:** Perspective-scaled fireballs accelerating exponentially (`u^2.2`) along radial vanishing-point rays from `origin` toward the camera with motion-blur comet tails and radial speed lines.
- **`speed_lines`:** High-energy radial anime speed lines converging on `origin` + directional combat smear arc from `origin` to `target`.

For custom choreography beyond the 5 presets, delegate 24 fps `QPainter` Bezier JSON arrays to grunt workers and paint via `krita_draw_frames_batch`.

---

## 5. Multi-Plane 2.5D Camera, Debris, & Elemental Rim Lighting
- **`krita_animate_camera`:**
  - Composite depth-sorted planes (`0.2` sky, `0.5` mountains, `1.0` hero/ground, `1.4` foreground dust/fireballs) with whip-pans and rapid zooms.
  - Enable **rack-focus Depth-of-Field** (`focusDepth`, `blurStrength`).
  - Sync **trauma camera shake (`shake`)** to impact beats.
  - Trigger **ballistic `debris` & `sparks` emitters** (`burstFrame`, `origin`, `gravity`, `bounceY`) on ground hits.
  - Insert **1-frame sakuga `impactFrames`** (`bw_flash`, `invert`, `radial_burst`) on the exact impact frame.
- **Elemental Rim Light & Satsuei Grade:**
  - Use `krita_manage_layer(action: "create_clipping_group")` (`inheritAlpha: true`, `screen` / `color_dodge`) to wrap hot orange lava glow or cyan water bounce tightly around `04_Characters_Base`.
  - Finish with **`krita_apply_style_preset`** (`anime_cel` or `realistic_lighting`, `rimTargetLayer: "04_Characters_Base"`) + **`krita_composite_grade`** for highlight bloom, 35mm halation, subtle grain, and vignette.

---

## 6. Operational Reliability & Post-Production (`ffmpeg`)
- **Sequential Krita MCP Calls:** Never fire two mutating Krita MCP tool calls in parallel—Krita's Qt event loop can switch active document tabs. Execute Krita mutations sequentially and save `.kra` snapshots via `krita_export_scene`.
- **Chunked Synchronous Rendering:** When rendering >48 frames synchronously, render in **40–48 frame chunks** (`startFrame`/`endFrame`) into the same `outDir`, then encode cleanly via `ffmpeg -framerate 24 -i frame_%04d.png -c:v libx264 -pix_fmt yuv420p -crf 16`.
- **Post Motion Blur & Audio:** Add subtle frame-blended motion blur on whip-pans (`tblend` / `minterpolate`), cut tightly on beats, layer punchy elemental/impact SFX + driving score with `-8 dB` `sidechaincompress` ducking and `loudnorm=I=-14:TP=-1.5:LRA=11`.
- **Close-Up 3D-Rotated Brawls:** For 1–2s close-up hand-to-hand shots with full anatomical 3D rotation, generate/draw 8–12 sequential pose keyframes per second rather than relying on 2D bone rotation alone.
