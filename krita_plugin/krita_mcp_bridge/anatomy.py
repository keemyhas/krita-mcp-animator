"""
anatomy.py - Animation Anatomy library, kinematics and pose guardrails.

Absorbs the Animation Anatomy & Rigging MCP bundle (v2.0):
  - data/anatomy_data/master_rig_hierarchy.json (27-node 2.5D bone DAG)
  - data/anatomy_data/specs/pack_01..14.json (14 biomechanical packs:
    ROM degrees, key poses, timing sequences, animation rules)
  - two-bone soft IK with anti-popping cushion + smear stretch override
  - Pack 04 2:1 scapulohumeral rhythm solver
  - ROM + Center-of-Mass pose validator.

Pure stdlib (no Qt, no numpy) so it runs inside Krita's bundled Python and
offline test runners alike.
"""

import json
import math
import os

_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "anatomy_data")
_SPECS_DIR = os.path.join(_DATA_DIR, "specs")

# Base joint ROM limits (deg) from the bundle validator. Additional
# per-pack limits are derived from each spec's joints[].rom_deg using keys
# "<joint_name>.<rom_name>" (e.g. "glenohumeral_shoulder.abduction_elevation").
JOINT_LIMITS_DEG = {
    "neck_flexion": (-45, 45),
    "neck_lateral_tilt": (-40, 40),
    "neck_axial_rot": (-80, 80),
    "spine_flex_ext": (-25, 50),
    "shoulder_elevation": (0, 180),
    "elbow_flexion": (0, 145),
    "forearm_twist": (-85, 80),
    "hip_flex_ext": (-20, 120),
    "hip_abduction": (0, 45),
    "knee_flexion": (0, 135),
    "ankle_flex": (-50, 20),
    "ankle_inv_ev": (-15, 30),
}

_CACHE = {}


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def catalog():
    """List all anatomy packs (id, number, title, primary bones, paired)."""
    out = []
    if not os.path.isdir(_SPECS_DIR):
        return out
    for fname in sorted(os.listdir(_SPECS_DIR)):
        if not fname.endswith(".json"):
            continue
        try:
            data = _load_json(os.path.join(_SPECS_DIR, fname))
        except Exception:
            continue
        out.append({
            "packId": data.get("pack_id", fname[:-5]),
            "packNumber": data.get("pack_number"),
            "title": data.get("title"),
            "primaryBones": data.get("primary_bones", []),
            "pairedPacks": data.get("paired_packs", []),
            "sheet": "assets/anatomy-sheets/%s.png" % data.get("pack_id", fname[:-5]),
            "hasKeyPoses": bool(data.get("key_poses")),
            "hasSequences": bool(data.get("sequences")),
            "ruleCount": len(data.get("animation_rules") or []),
        })
    out.sort(key=lambda p: (p.get("packNumber") or 0))
    return out


def master_rig():
    path = os.path.join(_DATA_DIR, "master_rig_hierarchy.json")
    if not os.path.isfile(path):
        raise FileNotFoundError("anatomy master rig data missing")
    return _load_json(path)


def _resolve_pack(pack_id):
    """Accept full id ('pack_04_shoulder_clavicle'), a pack number ('04'/'4')
    or a unique prefix; returns the spec filename."""
    if not pack_id:
        raise ValueError("packId is required")
    raw = str(pack_id).strip().lower()
    files = sorted(f for f in os.listdir(_SPECS_DIR) if f.endswith(".json")) \
        if os.path.isdir(_SPECS_DIR) else []
    for f in files:
        stem = f[:-5].lower()
        if raw == stem or raw == stem.replace("pack_", ""):
            return f
    # numeric pack number ("04", "4", "pack_04")
    digits = "".join(ch for ch in raw if ch.isdigit())
    if digits:
        want = int(digits)
        for f in files:
            if f.lower().startswith("pack_%02d_" % want):
                return f
    for f in files:
        if f.lower().find(raw) >= 0:
            return f
    raise ValueError("anatomy pack not found: %s" % pack_id)


def spec(pack_id):
    """Return the biomechanical spec dict for a pack."""
    return _load_json(os.path.join(_SPECS_DIR, _resolve_pack(pack_id)))


def spec_limits(spec_data):
    """Derive ROM limits from a spec's joints[].rom_deg -> {joint.rom: (lo,hi)}."""
    limits = {}
    for joint in (spec_data or {}).get("joints") or []:
        jname = str(joint.get("name") or "").strip()
        if not jname:
            continue
        for rom_key, bounds in (joint.get("rom_deg") or {}).items():
            if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
                try:
                    limits["%s.%s" % (jname, rom_key)] = (float(bounds[0]), float(bounds[1]))
                except Exception:
                    continue
    return limits


def _limits_for(pack_id):
    limits = dict(JOINT_LIMITS_DEG)
    if pack_id:
        limits.update(spec_limits(spec(pack_id)))
    return limits


def validate_pose(pose_angles, com_x=None, support_span=None,
                  is_dynamic_motion=False, allow_smear=False, pack_id=None):
    """Check pose angles against ROM limits (base table + optional pack spec)
    and static Center-of-Mass balance vs the planted foot span."""
    limits = _limits_for(pack_id)
    violations = []
    checked = 0
    for joint, angle in (pose_angles or {}).items():
        if joint not in limits:
            continue
        try:
            val = float(angle)
        except Exception:
            continue
        checked += 1
        low, high = limits[joint]
        if allow_smear:
            margin = (high - low) * 0.15
            low, high = low - margin, high + margin
        if not (low <= val <= high):
            violations.append({
                "joint": joint,
                "value": val,
                "allowed_range": [round(low, 2), round(high, 2)],
                "severity": "error",
            })
    if com_x is not None and support_span is not None and len(support_span) == 2:
        try:
            cx = float(com_x)
            left_x, right_x = sorted(float(v) for v in support_span)
        except Exception:
            left_x = right_x = cx = 0.0
        if not is_dynamic_motion and not (left_x <= cx <= right_x):
            violations.append({
                "joint": "center_of_mass",
                "value": cx,
                "allowed_range": [left_x, right_x],
                "severity": "warning",
                "note": "CoM outside planted foot base; valid only during falling, "
                        "running, or impact recoil.",
            })
    return {"valid": len(violations) == 0, "checked": checked,
            "violations": violations}


def soft_clamp_distance(d, max_reach, soft_ratio=0.04):
    """Smooth cushion near full extension (removes robotic IK knee/elbow pops)."""
    soft_zone = max_reach * soft_ratio
    hard_start = max_reach - soft_zone
    if d <= hard_start or soft_zone <= 0:
        return d
    excess = d - hard_start
    return hard_start + soft_zone * (1.0 - math.exp(-excess / soft_zone))


def solve_two_bone_ik(root, target, l1, l2, bend_sign=1, allow_stretch=False):
    """Analytic 2-bone soft-IK. root/target: [x, y]; l1 upper, l2 lower length.
    bend_sign flips elbow/knee direction (+1/-1). allow_stretch=True is the
    Pack 12 smear-frame override that scales both bones to reach the target."""
    rx, ry = float(root[0]), float(root[1])
    tx, ty = float(target[0]), float(target[1])
    l1, l2 = float(l1), float(l2)
    dx, dy = tx - rx, ty - ry
    raw_dist = math.hypot(dx, dy)
    min_reach = abs(l1 - l2) + 1e-4
    max_reach = l1 + l2
    clamped = False

    if allow_stretch and raw_dist > max_reach:
        stretch_factor = raw_dist / max_reach
        l1 *= stretch_factor
        l2 *= stretch_factor
        d = raw_dist
    else:
        if raw_dist > max_reach - 1e-4:
            clamped = True
        d = max(min_reach, soft_clamp_distance(raw_dist, max_reach - 1e-4))

    base_angle = math.atan2(dy, dx)
    cos_alpha = max(-1.0, min(1.0, (l1 ** 2 + d ** 2 - l2 ** 2) / (2.0 * l1 * d)))
    cos_beta = max(-1.0, min(1.0, (l1 ** 2 + l2 ** 2 - d ** 2) / (2.0 * l1 * l2)))
    alpha = math.acos(cos_alpha)
    beta = math.acos(cos_beta)

    theta1_world = base_angle + bend_sign * alpha
    theta2_local = -bend_sign * (math.pi - beta)

    mid_x = rx + l1 * math.cos(theta1_world)
    mid_y = ry + l1 * math.sin(theta1_world)
    end_x = mid_x + l2 * math.cos(theta1_world + theta2_local)
    end_y = mid_y + l2 * math.sin(theta1_world + theta2_local)

    return {
        "theta1_deg": round(math.degrees(theta1_world), 3),
        "theta2_local_deg": round(math.degrees(theta2_local), 3),
        "mid_joint": {"x": round(mid_x, 2), "y": round(mid_y, 2)},
        "end_effector": {"x": round(end_x, 2), "y": round(end_y, 2)},
        "extension_ratio": round(raw_dist / (l1 + l2), 4),
        "clamped": clamped,
    }


def solve_shoulder_rhythm(arm_elevation_deg):
    """Pack 04: 2:1 scapulohumeral rhythm coupling clavicle elevation and
    scapula upward rotation from arm elevation (deg, 0..180)."""
    elev = max(0.0, min(180.0, float(arm_elevation_deg)))
    if elev <= 30.0:
        scapula_rot = elev * 0.15
        clavicle_elev = elev * 0.10
    else:
        progress = (elev - 30.0) / 150.0
        scapula_rot = 4.5 + progress * 55.5
        clavicle_elev = 3.0 + progress * 32.0
    deltoid_compression = max(0.0, (elev - 90.0) / 90.0)
    return {
        "glenohumeral_deg": round(elev - scapula_rot, 2),
        "scapula_upward_rot_deg": round(scapula_rot, 2),
        "clavicle_elevation_deg": round(clavicle_elev, 2),
        "deltoid_compression_factor": round(deltoid_compression, 3),
    }


def timing_presets():
    """Easing presets usable in rig keyframes / easing specs (curve_ops)."""
    try:
        from . import curve_ops
    except Exception:
        import curve_ops  # type: ignore
    return {
        "bezierPresets": {k: list(v) for k, v in curve_ops.EASING_BEZIER_PRESETS.items()},
        "legacy": ["linear", "ease_in", "ease_out", "ease_in_out", "overshoot", "bounce"],
        "special": ["step_hold"],
        "note": "Pass a preset name as keyframe easing, or {\"bezier\": [x1,y1,x2,y2]} "
                "for custom curves.",
    }
