# Anatomy Director - Biomechanical Rigging, Timing & Pose Guardrails

Absorbed from the *Animation Anatomy & Rigging MCP* bundle (v2.0). Use this
reference for any human/character animation: **validate mechanics before
committing keyframes**, drive limbs with **soft-IK** instead of guessed angles,
couple the **shoulder rhythm**, and pick the right **timing curve** per beat.

Bundled data (in the repo):
- `krita_plugin/krita_mcp_bridge/anatomy_data/master_rig_hierarchy.json` -
  canonical 27-node 2.5D bone DAG rooted at `pelvis_root` (color key included).
- `krita_plugin/krita_mcp_bridge/anatomy_data/specs/pack_01..14.json` - 14
  biomechanical packs (joints + ROM degrees, key poses, sequences, rules).
- `assets/anatomy-sheets/pack_00..14.png` - 15 rigged visual reference sheets
  (one per pack + a master anatomy sheet) usable as trace/pose references.

## Tool: `krita_anatomy`

| action | what it returns |
| :--- | :--- |
| `catalog` | all 14 packs: id, title, primary bones, paired packs, sheet path |
| `spec` (`packId`) | full pack JSON: joints/ROM, key poses, sequences, rules |
| `master_rig` | canonical 27-node rig hierarchy + coordinate system + color key |
| `validate` | `{valid, violations}` from ROM limits + static CoM check |
| `ik` | analytic 2-bone soft-IK angles / mid joint / end effector (`allowStretch` for smears) |
| `shoulder_rhythm` | Pack 04 coupled clavicle elevation + scapula rotation |
| `easing_presets` | every timing curve name accepted anywhere an easing is accepted |

`packId` also accepts short forms: `"04"`, `"pack_04"`, or `"shoulder"`.

## Pack Catalog (sheets + ROM + rule highlights)

| # | Pack id | Focus | Key joints / ROM (deg) |
| :--- | :--- | :--- | :--- |
| 01 | `pack_01_head_neck_eyes` | head, neck, blink, eye-lead | cervical C1-C2: flexion 0..45, extension -45..0, tilt -40..40, axial rot -80..80 |
| 02 | `pack_02_face_lipsync` | expressions + phoneme mouths | jaw open 0..35; plosives M/B/P hit 1-2 frames BEFORE audio transient |
| 03 | `pack_03_spine_ribcage_pelvis` | pelvis root, spinal waves | thoracolumbar: flex 0..50, ext -25..0, side bend -30..30, counter-rot -45..45 |
| 04 | `pack_04_shoulder_clavicle` | 2:1 scapulohumeral rhythm | glenohumeral 0..180; clavicle elevation 0..35; scapula upward rot 0..60 |
| 05 | `pack_05_elbow_forearm_wrist` | elbow hinge, twist, wrist spring | elbow 0..145; twist sup -85..80; wrist flex 0..80, ext -70..0, dev -20..35 |
| 06 | `pack_06_hands_fingers` | finger curves, 7 pose presets | MCP 0..90; PIP 0..100; DIP 0..70; thumb CMC opposition 0..60 |
| 07 | `pack_07_lower_body_walk` | hip/knee walk mechanics | hip flex 0..120, ext -20..0, abd 0..45; knee 0..135 |
| 08 | `pack_08_foot_ankle_contact` | heel->ball->toe roll | ankle dorsi 0..20, plantar -50..0; subtalar inv 0..30, ev -15..0 |
| 09 | `pack_09_running_cycle` | flight phase, lean, heel tuck | no double-support; 5-12 deg forward lean; ~90 deg elbows |
| 10 | `pack_10_fighting_aggressor` | strike chain: ground->hip->shoulder->fist | wind-up coil hold before impact |
| 11 | `pack_11_fighting_recipient` | impact reaction + recoil | frame-1 whiplash/compress, then delayed limb flail |
| 12 | `pack_12_impact_frames` | hit-stop, smears, negative frames | 1-2 inverted impact frames; stretch override only here |
| 13 | `pack_13_defensive_evasion` | bob/weave footwork | drop via hip+knee flexion, never spine collapse |
| 14 | `pack_14_perspective_foreshortening` | foreshortening, z-order swap | overlapping cylinder T-junctions; update part z_index per frame |

## Master Rig (27-node 2.5D DAG)

`pelvis_root` -> `spine_lumbar` -> `spine_thoracic` -> `neck_base` -> `head`
-> `eyes_target` / `jaw_mouth`. Arms: `spine_thoracic` -> `clavicle_l/r` ->
`scapula_l/r` -> `upper_arm_l/r` -> `forearm_l/r` -> `wrist_l/r` ->
`hand_l/r` (5-finger chains). Legs: `pelvis_root` -> `thigh_l/r` ->
`shin_l/r` -> `foot_l/r` -> `toes_l/r`.

Color key: pelvis/CoM `#F59E0B`, IK chain `#0EA5E9`, FK rotation `#3B82F6`,
secondary/inertial `#F97316`, driven constraints `#10B981`.

Coordinate system: origin top-left, x right, y down, z toward camera,
rotations in degrees. Squash/stretch volume rule: `sx * sy = 1.0`.

## The 20 Rules That Matter Most

**Head / face (01, 02)**
- Eyes lead head turns by 2-4 frames at 24 fps.
- Blink: fast close 2-3 frames -> 1 frame squashed hold -> slower ease-out open 6-8 frames.
- Smiles raise lower eyelids + cheeks (AU6); never just mouth corners.
- Plosives (M/B/P) reach closed mouth 1-2 frames ahead of the audio hit; jaw follows mouth swap subtly.

**Spine / shoulders (03, 04)**
- Pelvis is the root of motion and global CoM; counter-rotate shoulder and hip axes.
- Animate spine bends as a successive wave pelvis -> chest (area preserved).
- 2:1 scapulohumeral rhythm past 30 deg elevation: for every 2 deg humerus, 1 deg scapula; clavicle rises to ~35 deg by 180 deg; compress deltoid against the neck at full reach.

**Arms / hands (05, 06)**
- Forearm twist is progressive along the forearm (radius over stationary ulna), not a wrist snap.
- Wrist drag = damped spring follower ~2 frames lag; never a rigid stick.
- Fingers curl staggered: pinky -> ring -> middle -> index, and MCP -> PIP -> DIP, 1-frame lags.
- Keep concave palm cupping in relaxed/grip poses. Curl presets (0..1): relaxed .22/.30/.40/.50, fist 1/1/1/1, pointing 0/.90/.95/1.0, pinch .55/.25/.35/.45, splay 0s, cylinder .65/.68/.70/.72, palm-up .12/.16/.22/.28.
- Readable silhouette first; interior finger lines second.

**Legs / feet (07, 08, 09)**
- Hip height = smooth sinusoid: lowest at Down, highest at Up; shift pelvis laterally over the planted leg at Passing. (Our `krita_validate_project` foot_skate check catches slides.)
- Soft-IK damping near knee extension removes robotic pops (use `krita_anatomy` action `ik`).
- Foot contact is a 3-stage mechanical roll: Heel Strike -> Metatarsal Pivot -> Toe Push-Off. Planted foot world position locked during stance; relaxed ankle drag in air.
- Running: airborne flight phase with zero double-support, hip highest in flight / lowest at absorption, 5-12 deg forward torso lean, ~90 deg bent elbows, high heel tuck.

**Action / fight (10-14)**
- Strike power chain: rear-foot drive -> hip rotation -> shoulder torque -> fist extension; hold the wind-up coil.
- Non-striking guard hand stays up at the jaw through the extension.
- Impact reaction: frame-1 whiplash/core compression, then delayed secondary limb flail; snap back grounded.
- 1-2 inverted negative impact frames during hit-stop; smear frames stretch limbs (`allowStretch: true`) only on those frames.
- Evasion drops elevation through hip+knee flexion, not spine collapse; head+sternum trace a clean U.
- Foreshortened limbs: overlapping cylinder T-junctions + elliptical contour rings; swap part z_index per frame when limbs cross depth.

## Timing Curves (usable anywhere easing is accepted)

Added to `krita_animate_rig`, `krita_animate_camera`, `krita_tween_frames`, morphs:

| preset | bezier (x1,y1,x2,y2) | use |
| :--- | :--- | :--- |
| `anticipation` | 0.60,-0.35,0.75,0.05 | pulls back before launch (wind-up) |
| `snap_attack` | 0.10,0.90,0.20,1.00 | explosive extension (strikes) |
| `heavy_settle` | 0.22,1.18,0.36,1.00 | subtle overshoot then settle |
| `blink_close` | 0.55,0.05,0.95,0.35 | fast eyelid shut |
| `blink_open` | 0.15,0.75,0.35,1.00 | slower eyelid open |
| `step_hold` | hold until t=1 | stepped/hold beat |

Also available: `ease_in_bezier`, `ease_out_bezier`, `ease_in_out_bezier`,
`overshoot_bezier`, legacy `linear/ease_in/ease_out/ease_in_out/overshoot/bounce`,
custom `{"bezier":[x1,y1,x2,y2]}`, and Catmull-Rom `curve: "catmull"`.

## Recommended Workflow (with the Krita MCP tools)

1. **Study**: `krita_anatomy(action:"catalog")`, then `spec` + open the pack's
   sheet in `assets/anatomy-sheets/` for the 1-3 relevant packs.
2. **Block poses root-outward**: pelvis shift/height -> spine counter-rotation
   -> shoulders (use `shoulder_rhythm`) -> limbs via `ik` (soft, stretch only
   on smear frames) -> hands/face timing offsets.
3. **Validate before keying**: `krita_anatomy(action:"validate", poseAngles:{...},
   comX, supportSpan)`. Fix violations; expand limits 15% only with
   `allowSmear: true` on smear frames.
4. **Key with curves**: sparse keyframes on `krita_animate_rig` with `easing`
   presets above; add `step` holds for hit-stops; put smear keys on a separate
   FX frame (hand-drawn smear layer or `smearThreshold`).
5. **Check motion**: `krita_validate_project` motionChecks (foot_skate,
   tangent_jumps) then render; export passes and composite.
