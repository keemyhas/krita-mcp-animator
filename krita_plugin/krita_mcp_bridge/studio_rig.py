"""
studio_rig.py - Studio 2D Cutout Skeleton Rigging, 2-Bone IK, Verlet Cloth/Hair
Physics, Secondary Motion, Smear Trails, and Zero-Dependency WAV Lip-Sync
(Preston Blair / Rhubarb A-H + X Visemes) for Krita 5 MCP Bridge.
"""

import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

try:
    from PyQt5.QtCore import QPointF, QRectF, Qt
    from PyQt5.QtGui import (
        QBrush,
        QColor,
        QImage,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPolygonF,
        QTransform,
    )
except Exception:  # pure helpers remain importable/testable without Qt
    QPointF = QRectF = Qt = QBrush = QColor = QImage = QLinearGradient = None
    QPainter = QPainterPath = QPen = QPolygonF = QTransform = None

try:
    from .curve_ops import catmull_rom_value as _cr_value, sample_spatial_path as _sample_path
except Exception:
    try:
        from curve_ops import catmull_rom_value as _cr_value, sample_spatial_path as _sample_path
    except Exception:
        _cr_value = None
        _sample_path = None


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def _lerp(a, b, u):
    return a + (b - a) * u


def _sample_keyframes(keyframes, frame, ease_fn):
    """Interpolate bone poses and IK targets at `frame` from sorted keyframes."""
    if not keyframes:
        return {}, {}
    kfs = sorted(keyframes, key=lambda k: int(k.get("frame", 0)))

    def _apply_paths(_poses):
        if _sample_path is None:
            return _poses
        _paths = {}
        for _kk in kfs:
            for _bid, _spec in (_kk.get("paths") or {}).items():
                if _bid not in _paths:
                    _paths[_bid] = _spec
        for _bid, _spec in _paths.items():
            try:
                _x, _y = _sample_path(_spec, frame)
            except Exception:
                continue
            _poses.setdefault(_bid, {})["x"] = _x
            _poses[_bid]["y"] = _y
        return _poses

    if frame <= int(kfs[0].get("frame", 0)):
        return _apply_paths(dict(kfs[0].get("poses", {}))), dict(kfs[0].get("ikTargets", {}))
    if frame >= int(kfs[-1].get("frame", 0)):
        return _apply_paths(dict(kfs[-1].get("poses", {}))), dict(kfs[-1].get("ikTargets", {}))

    prev_kf = kfs[0]
    next_kf = kfs[-1]
    seg_i = 0
    for i in range(len(kfs) - 1):
        f0 = int(kfs[i].get("frame", 0))
        f1 = int(kfs[i + 1].get("frame", 0))
        if f0 <= frame <= f1:
            prev_kf = kfs[i]
            next_kf = kfs[i + 1]
            seg_i = i
            break

    f0 = int(prev_kf.get("frame", 0))
    f1 = int(next_kf.get("frame", 0))
    span = max(1, f1 - f0)
    easing = next_kf.get("easing") or prev_kf.get("easing") or "ease_in_out"
    # M1 temporal curves: any key with curve:"catmull" switches numeric
    # channels to Catmull-Rom-in-time (C1 velocity continuity across keys);
    # slot swaps still happen at the segment midpoint. Dict easing specs
    # ({"bezier": ...}) flow through ease_fn (curve_ops) unchanged.
    use_crm = _cr_value is not None and any(str(k.get("curve", "")).lower() == "catmull" for k in kfs)
    if use_crm:
        u = (frame - f0) / float(span)
    elif isinstance(easing, str) and easing.lower() == "stepped":
        u = 0.0 if frame < f1 else 1.0
    else:
        u = ease_fn((frame - f0) / float(span), easing)

    p0_map = prev_kf.get("poses", {}) or {}
    p1_map = next_kf.get("poses", {}) or {}
    bone_ids = set(p0_map.keys()) | set(p1_map.keys())
    poses = {}
    num_keys = ("x", "y", "rotate", "scaleX", "scaleY", "squash", "opacity", "z")
    for bid in bone_ids:
        a = p0_map.get(bid, {}) or {}
        b = p1_map.get(bid, {}) or {}
        merged = {}
        for nk in num_keys:
            if nk in a or nk in b:
                default = 1.0 if nk in ("scaleX", "scaleY", "squash", "opacity") else 0.0
                va = float(a.get(nk, default))
                vb = float(b.get(nk, va))
                if use_crm:
                    def _chan(idx, _nk=nk, _bid=bid):
                        kk = kfs[max(0, min(len(kfs) - 1, idx))]
                        m = (kk.get("poses", {}) or {}).get(_bid, {}) or {}
                        return float(m[_nk]) if _nk in m else None

                    v0 = _chan(seg_i - 1)
                    v3 = _chan(seg_i + 2)
                    merged[nk] = _cr_value(va if v0 is None else v0, va, vb,
                                           vb if v3 is None else v3, u)
                    if nk in ("scaleX", "scaleY", "squash"):
                        merged[nk] = max(0.05, merged[nk])
                else:
                    merged[nk] = _lerp(va, vb, u)
        if "slot" in a or "slot" in b:
            merged["slot"] = b["slot"] if (u >= 0.5 and "slot" in b) else a.get("slot", b.get("slot"))
        poses[bid] = merged

    ik0 = prev_kf.get("ikTargets", {}) or {}
    ik1 = next_kf.get("ikTargets", {}) or {}
    ik_out = {}
    for cid in set(ik0.keys()) | set(ik1.keys()):
        t0 = ik0.get(cid) or ik1.get(cid)
        t1 = ik1.get(cid) or ik0.get(cid)
        if t0 and t1 and len(t0) >= 2 and len(t1) >= 2:
            ik_out[cid] = [_lerp(float(t0[0]), float(t1[0]), u), _lerp(float(t0[1]), float(t1[1]), u)]

    # M2 spatial trajectories: per-bone timed paths override x/y (arcs +
    # optional constant-speed reparameterization via curve_ops).
    return _apply_paths(poses), ik_out


def _affine_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def _fk_transforms(bones, poses):
    """Pure-python FK world transforms {bone_id: affine} mirroring compute_fk
    (no breath/lag/IK secondary terms - QA approximation)."""
    ordered, _by_id = _topological_bones(bones)
    world = {}
    for b in ordered:
        bid = b["id"]
        pid = b.get("parent")
        tf = world.get(pid, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
        pose = poses.get(bid, {}) or {}
        ox, oy = (b.get("offset") or [0.0, 0.0])[:2]
        px, py = (b.get("pivot") or [0.0, 0.0])[:2]
        dx = float(pose.get("x", 0.0))
        dy = float(pose.get("y", 0.0))
        rot = float(pose.get("rotate", 0.0))
        sx = float(pose.get("scaleX", 1.0))
        sy = float(pose.get("scaleY", 1.0))
        squash = float(pose.get("squash", 1.0))
        if squash > 0.05 and abs(squash - 1.0) > 1e-4:
            sy *= squash
            sx /= squash
        rad = math.radians(rot)
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        tf = _affine_mul(tf, (1.0, 0.0, 0.0, 1.0, float(ox) + dx, float(oy) + dy))
        tf = _affine_mul(tf, (cos_r, sin_r, -sin_r, cos_r, 0.0, 0.0))
        tf = _affine_mul(tf, (sx, 0.0, 0.0, sy, 0.0, 0.0))
        tf = _affine_mul(tf, (1.0, 0.0, 0.0, 1.0, -float(px), -float(py)))
        world[bid] = tf
    return world


def _fk_pivot_world(bones, poses):
    """Pure-python FK pivot positions mirroring compute_fk (no breath/lag/IK
    secondary terms - QA approximation). Returns {bone_id: (x, y)}."""
    ordered, _by_id = _topological_bones(bones)
    world = {}
    out = {}
    for b in ordered:
        bid = b["id"]
        pid = b.get("parent")
        tf = world.get(pid, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
        pose = poses.get(bid, {}) or {}
        ox, oy = (b.get("offset") or [0.0, 0.0])[:2]
        px, py = (b.get("pivot") or [0.0, 0.0])[:2]
        dx = float(pose.get("x", 0.0))
        dy = float(pose.get("y", 0.0))
        rot = float(pose.get("rotate", 0.0))
        sx = float(pose.get("scaleX", 1.0))
        sy = float(pose.get("scaleY", 1.0))
        squash = float(pose.get("squash", 1.0))
        if squash > 0.05 and abs(squash - 1.0) > 1e-4:
            sy *= squash
            sx /= squash
        rad = math.radians(rot)
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        tf = _affine_mul(tf, (1.0, 0.0, 0.0, 1.0, float(ox) + dx, float(oy) + dy))
        tf = _affine_mul(tf, (cos_r, sin_r, -sin_r, cos_r, 0.0, 0.0))
        tf = _affine_mul(tf, (sx, 0.0, 0.0, sy, 0.0, 0.0))
        tf = _affine_mul(tf, (1.0, 0.0, 0.0, 1.0, -float(px), -float(py)))
        world[bid] = tf
        a, bb, c, d, e, f_ = tf
        out[bid] = (a * float(px) + c * float(py) + e, bb * float(px) + d * float(py) + f_)
    return out


def foot_skate_report(keyframes, bones, foot_bones, ease_fn, ground_y, root_bone=None, foot_points=None):
    """Foot-skate QA: during ground-contact frames, a planted foot's world
    horizontal speed should be ~0 (it is stationary on the ground while the
    body moves over it). Skate sample = |foot_vx| at contact frames.
    Foot world position uses foot_points {bone: [x, y]} in bone command space
    (e.g. shoe center); defaults to pivot + (0, 160) approximation.
    Returns {maxSkate, meanSkate, contacts, worstFrame} in px/frame.
    Approximation: FK without breath/lag/IK secondary terms."""
    if not keyframes or not foot_bones:
        return {"maxSkate": 0.0, "meanSkate": 0.0, "contacts": 0, "worstFrame": None}
    _ordered, by_id = _topological_bones(bones)
    foot_points = foot_points or {}
    f_lo = min(int(k.get("frame", 0)) for k in keyframes)
    f_hi = max(int(k.get("frame", 0)) for k in keyframes)
    prev = None
    samples = []
    contacts = 0
    for f in range(f_lo, f_hi + 1):
        poses, _ik = _sample_keyframes(keyframes, f, ease_fn)
        transforms = _fk_transforms(bones, poses)
        pos = {}
        for fb in foot_bones:
            tf = transforms.get(fb)
            if tf is None:
                continue
            pt = foot_points.get(fb)
            if pt is None:
                piv = (by_id.get(fb) or {}).get("pivot") or [0, 0]
                pt = [float(piv[0]), float(piv[1]) + 160.0]
            a, bb, c, d, e, f_ = tf
            pos[fb] = (a * float(pt[0]) + c * float(pt[1]) + e,
                       bb * float(pt[0]) + d * float(pt[1]) + f_)
        if prev is not None:
            for fb in foot_bones:
                if fb not in pos or fb not in prev:
                    continue
                if pos[fb][1] >= float(ground_y) - 2.0 and prev[fb][1] >= float(ground_y) - 2.0:
                    contacts += 1
                    samples.append((f, abs(pos[fb][0] - prev[fb][0])))
        prev = pos
    if not samples:
        return {"maxSkate": 0.0, "meanSkate": 0.0, "contacts": 0, "worstFrame": None}
    worst_f, worst_v = max(samples, key=lambda s: s[1])
    return {
        "maxSkate": round(worst_v, 3),
        "meanSkate": round(sum(v for _f, v in samples) / len(samples), 3),
        "contacts": contacts,
        "worstFrame": int(worst_f),
    }


def _topological_bones(bones):
    by_id = {b["id"]: b for b in bones if "id" in b}
    visited = set()
    ordered = []

    def visit(bid):
        if bid in visited or bid not in by_id:
            return
        visited.add(bid)
        p = by_id[bid].get("parent")
        if p and p in by_id:
            visit(p)
        ordered.append(by_id[bid])

    for b in bones:
        if "id" in b:
            visit(b["id"])
    return ordered, by_id


def _solve_2bone_ik(sx, sy, tx, ty, l1, l2, bend_dir=1):
    """Exact law-of-cosines 2-bone IK returning (upper_world_deg, lower_rel_deg)."""
    dx = float(tx) - float(sx)
    dy = float(ty) - float(sy)
    l1 = max(1e-3, float(l1))
    l2 = max(1e-3, float(l2))
    dist = math.hypot(dx, dy)
    min_d = abs(l1 - l2) + 1e-3
    max_d = (l1 + l2) - 1e-3
    dist = _clamp(dist, min_d, max_d)

    base = math.atan2(dy, dx)
    cos_a = _clamp((l1 * l1 + dist * dist - l2 * l2) / (2.0 * l1 * dist), -1.0, 1.0)
    cos_b = _clamp((l1 * l1 + l2 * l2 - dist * dist) / (2.0 * l1 * l2), -1.0, 1.0)
    sign = 1.0 if float(bend_dir) >= 0 else -1.0
    upper_rad = base + sign * math.acos(cos_a)
    lower_rel_rad = -sign * (math.pi - math.acos(cos_b))
    return math.degrees(upper_rad), math.degrees(lower_rel_rad)


def _draw_bone_content(ctx, painter, bone, slot_name):
    """Draw a bone's active slot or default image/commands in local bone space."""
    slots = bone.get("slots") or {}
    content = None
    if slot_name and slot_name in slots:
        content = slots[slot_name]
    elif bone.get("defaultSlot") and bone["defaultSlot"] in slots:
        content = slots[bone["defaultSlot"]]

    if isinstance(content, list):
        ctx["apply_paint_commands"](painter, content)
        return
    if isinstance(content, dict):
        img_path = content.get("image") or content.get("path")
        if img_path:
            qimg = ctx["load_cached_image"](img_path)
            rect = content.get("imageRect") or bone.get("imageRect")
            if rect and len(rect) == 4:
                painter.drawImage(QRectF(rect[0], rect[1], rect[2], rect[3]), qimg)
            else:
                painter.drawImage(0, 0, qimg)
        if content.get("commands"):
            ctx["apply_paint_commands"](painter, content["commands"])
        return
    if isinstance(content, str):
        qimg = ctx["load_cached_image"](content)
        rect = bone.get("imageRect")
        if rect and len(rect) == 4:
            painter.drawImage(QRectF(rect[0], rect[1], rect[2], rect[3]), qimg)
        else:
            painter.drawImage(0, 0, qimg)
        return

    if bone.get("image"):
        qimg = ctx["load_cached_image"](bone["image"])
        rect = bone.get("imageRect")
        if rect and len(rect) == 4:
            painter.drawImage(QRectF(rect[0], rect[1], rect[2], rect[3]), qimg)
        else:
            painter.drawImage(0, 0, qimg)
    if bone.get("commands"):
        ctx["apply_paint_commands"](painter, bone["commands"])


def _step_verlet_chain(state, anchor_x, anchor_y, cfg, frame_idx):
    nodes = state["pos"]
    prev = state["prev"]
    n = len(nodes)
    seg_len = max(2.0, float(cfg.get("segmentLength", 18.0)))
    grav = float(cfg.get("gravity", 1.6))
    wind_x = float(cfg.get("windX", 0.3))
    wind_y = float(cfg.get("windY", 0.0))
    wind_freq = float(cfg.get("windFreq", 0.22))
    damping = _clamp(float(cfg.get("damping", 0.92)), 0.5, 0.995)

    nodes[0] = [anchor_x, anchor_y]
    prev[0] = [anchor_x, anchor_y]

    gust = math.sin(frame_idx * wind_freq) * abs(wind_x) * 0.65
    for i in range(1, n):
        cx, cy = nodes[i]
        px, py = prev[i]
        vx = (cx - px) * damping
        vy = (cy - py) * damping
        prev[i] = [cx, cy]
        nodes[i] = [
            cx + vx + wind_x + gust * (i / float(max(1, n - 1))),
            cy + vy + grav + wind_y,
        ]

    for _ in range(6):
        nodes[0] = [anchor_x, anchor_y]
        for i in range(1, n):
            x0, y0 = nodes[i - 1]
            x1, y1 = nodes[i]
            dx = x1 - x0
            dy = y1 - y0
            d = math.hypot(dx, dy) or 1e-4
            diff = (d - seg_len) / d
            if i == 1:
                nodes[1] = [x1 - dx * diff, y1 - dy * diff]
            else:
                nodes[i - 1] = [x0 + dx * diff * 0.35, y0 + dy * diff * 0.35]
                nodes[i] = [x1 - dx * diff * 0.65, y1 - dy * diff * 0.65]


def _draw_cloth_ribbon(ctx, painter, nodes, cfg):
    if len(nodes) < 2:
        return
    width = max(2.0, float(cfg.get("width", 22.0)))
    taper = _clamp(float(cfg.get("taper", 0.25)), 0.05, 2.5)
    fill_col = ctx["parse_qcolor"](cfg.get("color", "#334155"))
    shadow_col = ctx["parse_qcolor"](cfg.get("shadowColor")) if cfg.get("shadowColor") else fill_col.darker(155)
    hi_col = fill_col.lighter(118)
    out_col = ctx["parse_qcolor"](cfg.get("outlineColor", "#0F172A"))
    out_w = float(cfg.get("outlineWidth", 2.0))

    left_pts = []
    right_pts = []
    mid_pts = []
    n = len(nodes)
    for i, (x, y) in enumerate(nodes):
        if i == 0:
            tx, ty = nodes[1][0] - x, nodes[1][1] - y
        elif i == n - 1:
            tx, ty = x - nodes[i - 1][0], y - nodes[i - 1][1]
        else:
            tx, ty = nodes[i + 1][0] - nodes[i - 1][0], nodes[i + 1][1] - nodes[i - 1][1]
        mag = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / mag, tx / mag
        t = i / float(max(1, n - 1))
        # Natural cloth flare curve (starts narrow at shoulder clasp, flares organically)
        flare = _lerp(0.65, taper, math.pow(t, 0.78))
        half_w = 0.5 * width * flare
        left_pts.append(QPointF(x + nx * half_w, y + ny * half_w))
        right_pts.append(QPointF(x - nx * half_w, y - ny * half_w))
        mid_pts.append(QPointF(x, y))

    # Smooth quadratic-bezier cloth silhouette with soft scalloped trailing hem
    path = QPainterPath()
    path.moveTo(left_pts[0])
    for i in range(1, n - 1):
        mx = 0.5 * (left_pts[i].x() + left_pts[i + 1].x())
        my = 0.5 * (left_pts[i].y() + left_pts[i + 1].y())
        path.quadTo(left_pts[i], QPointF(mx, my))
    path.lineTo(left_pts[-1])

    # Curved trailing hem with subtle 2-wave flutter scallop
    tail_dir_x = nodes[-1][0] - nodes[-2][0]
    tail_dir_y = nodes[-1][1] - nodes[-2][1]
    tmag = math.hypot(tail_dir_x, tail_dir_y) or 1.0
    ux, uy = tail_dir_x / tmag, tail_dir_y / tmag
    hem_c1 = QPointF(
        _lerp(left_pts[-1].x(), right_pts[-1].x(), 0.28) + ux * (width * 0.14),
        _lerp(left_pts[-1].y(), right_pts[-1].y(), 0.28) + uy * (width * 0.14),
    )
    hem_mid = QPointF(
        0.5 * (left_pts[-1].x() + right_pts[-1].x()) - ux * (width * 0.08),
        0.5 * (left_pts[-1].y() + right_pts[-1].y()) - uy * (width * 0.08),
    )
    hem_c2 = QPointF(
        _lerp(left_pts[-1].x(), right_pts[-1].x(), 0.72) + ux * (width * 0.16),
        _lerp(left_pts[-1].y(), right_pts[-1].y(), 0.72) + uy * (width * 0.16),
    )
    path.quadTo(hem_c1, hem_mid)
    path.quadTo(hem_c2, right_pts[-1])

    for i in range(n - 2, 0, -1):
        mx = 0.5 * (right_pts[i].x() + right_pts[i - 1].x())
        my = 0.5 * (right_pts[i].y() + right_pts[i - 1].y())
        path.quadTo(right_pts[i], QPointF(mx, my))
    path.lineTo(right_pts[0])
    path.closeSubpath()

    # Directional cel-shaded gradient across the cloth (shoulder highlight -> deep shadowed hem)
    grad = QLinearGradient(left_pts[0], right_pts[-1])
    grad.setColorAt(0.0, hi_col)
    grad.setColorAt(0.45, fill_col)
    grad.setColorAt(1.0, shadow_col)

    painter.save()
    painter.setBrush(QBrush(grad))
    if out_w > 0:
        pen = QPen(out_col, out_w)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
    else:
        painter.setPen(Qt.NoPen)
    painter.drawPath(path)

    # Subtle internal cel-shaded fabric fold crease lines along cloth flow
    if n >= 4:
        fold_col = QColor(shadow_col.red(), shadow_col.green(), shadow_col.blue(), 145)
        fpen = QPen(fold_col, max(1.5, out_w * 0.75))
        fpen.setCapStyle(Qt.RoundCap)
        painter.setPen(fpen)
        painter.setBrush(Qt.NoBrush)
        for frac in (0.32, 0.68):
            fp = QPainterPath()
            p0 = QPointF(
                _lerp(left_pts[1].x(), right_pts[1].x(), frac),
                _lerp(left_pts[1].y(), right_pts[1].y(), frac),
            )
            fp.moveTo(p0)
            for i in range(2, n):
                pi = QPointF(
                    _lerp(left_pts[i].x(), right_pts[i].x(), frac),
                    _lerp(left_pts[i].y(), right_pts[i].y(), frac),
                )
                fp.lineTo(pi)
            painter.drawPath(fp)
    painter.restore()


def animate_rig(ctx, payload):
    """Render hierarchical 2D cutout rig + 2-bone IK + Verlet cloth + smears."""
    doc = ctx["get_doc"]()
    w, h = doc.width(), doc.height()
    layer_name = payload.get("layerName", "Rig_Character")
    sf = int(payload.get("startFrame", 0))
    ef = int(payload.get("endFrame", 48))
    step = max(1, int(payload.get("step", 1)))
    if ef < sf:
        raise RuntimeError("endFrame must be >= startFrame")

    bones_in = payload.get("bones") or []
    if not bones_in:
        raise RuntimeError("Missing 'bones' array for krita_animate_rig")
    bones, by_id = _topological_bones(bones_in)
    ik_chains = payload.get("ikChains") or []
    cloth_chains = payload.get("clothChains") or []
    keyframes = payload.get("keyframes") or []
    smear_thresh = float(payload.get("smearThreshold", 32.0))
    layer = ctx["get_or_create_anim_layer"](doc, layer_name)

    # Pre-sample raw parent history for lag/follow-through secondary motion
    parent_rot_hist = {b["id"]: [] for b in bones}
    parent_pos_hist = {b["id"]: [] for b in bones}
    prev_world_origin = {}
    cloth_states = {}

    drawn = []
    frames_seq = list(range(sf, ef + 1, step))
    for frame_idx, f in enumerate(frames_seq):
        _cancel = ctx.get("cancel_event") if isinstance(ctx, dict) else None
        if _cancel is not None and _cancel.is_set():
            break
        poses, ik_targets = _sample_keyframes(keyframes, f, ctx["ease"])

        # First FK pass to know parent world positions for IK
        world_tf = {}
        world_rot = {}
        bone_op = {}
        bone_slot = {}
        bone_z = {}

        def compute_fk(ik_overrides=None):
            world_tf.clear()
            world_rot.clear()
            for b in bones:
                bid = b["id"]
                pid = b.get("parent")
                p_tf = world_tf.get(pid, QTransform()) if pid else QTransform()
                p_rot = world_rot.get(pid, 0.0) if pid else 0.0

                pose = poses.get(bid, {})
                ox, oy = (b.get("offset") or [0.0, 0.0])[:2]
                px, py = (b.get("pivot") or [0.0, 0.0])[:2]
                dx = float(pose.get("x", 0.0))
                dy = float(pose.get("y", 0.0))
                rot = float(pose.get("rotate", 0.0))
                sx = float(pose.get("scaleX", 1.0))
                sy = float(pose.get("scaleY", 1.0))
                squash = float(pose.get("squash", 1.0))
                if squash > 0.05 and abs(squash - 1.0) > 1e-4:
                    sy *= squash
                    sx /= squash

                # Moving-hold breathing
                b_amp = float(b.get("breathAmp", 0.0))
                if b_amp != 0.0:
                    b_per = max(4.0, float(b.get("breathPeriod", 24.0)))
                    wave_v = math.sin(2.0 * math.pi * (f - sf) / b_per)
                    dy += wave_v * b_amp
                    sy *= 1.0 + wave_v * (b_amp * 0.004)
                    sx /= 1.0 + wave_v * (b_amp * 0.004)

                # Secondary motion / follow-through lag from parent history
                lag = int(round(float(b.get("lagFrames", 0))))
                if lag > 0 and pid and pid in parent_rot_hist:
                    r_hist = parent_rot_hist[pid]
                    p_hist = parent_pos_hist[pid]
                    if len(r_hist) >= 2:
                        idx_lag = max(0, len(r_hist) - 1 - lag)
                        spring_amp = float(b.get("springAmp", 0.35))
                        rot_vel = r_hist[-1] - r_hist[idx_lag]
                        pos_dx = p_hist[-1][0] - p_hist[idx_lag][0]
                        rot -= _clamp(rot_vel * spring_amp + pos_dx * 0.12 * spring_amp, -45.0, 45.0)

                if ik_overrides and bid in ik_overrides:
                    mode_ik, val_ik = ik_overrides[bid]
                    if mode_ik == "world":
                        rot = val_ik - p_rot
                    else:
                        rot = val_ik

                tf = QTransform(p_tf)
                tf.translate(float(ox) + dx, float(oy) + dy)
                tf.rotate(rot)
                tf.scale(sx, sy)
                tf.translate(-float(px), -float(py))

                world_tf[bid] = tf
                world_rot[bid] = p_rot + rot
                bone_op[bid] = _clamp(float(pose.get("opacity", 1.0)), 0.0, 1.0)
                bone_slot[bid] = pose.get("slot") or b.get("defaultSlot")
                bone_z[bid] = float(pose.get("z", b.get("z", 0.0)))

        compute_fk()

        # Analytic 2-bone IK pass
        if ik_chains and ik_targets:
            ik_overrides = {}
            for ch in ik_chains:
                cid = ch.get("id")
                if not cid or cid not in ik_targets:
                    continue
                ub = ch.get("upperBone")
                lb = ch.get("lowerBone")
                if ub not in world_tf or lb not in world_tf:
                    continue
                u_piv = by_id[ub].get("pivot") or [0.0, 0.0]
                start_pt = world_tf[ub].map(QPointF(float(u_piv[0]), float(u_piv[1])))
                tx, ty = ik_targets[cid]
                u_deg, l_rel = _solve_2bone_ik(
                    start_pt.x(), start_pt.y(), tx, ty,
                    ch.get("upperLen", 60.0), ch.get("lowerLen", 60.0),
                    ch.get("bendDir", 1),
                )
                ik_overrides[ub] = ("world", u_deg)
                ik_overrides[lb] = ("rel", l_rel)
            if ik_overrides:
                compute_fk(ik_overrides)

        # Record bone history for next frame's follow-through lag
        for b in bones:
            bid = b["id"]
            piv = b.get("pivot") or [0.0, 0.0]
            wpt = world_tf[bid].map(QPointF(float(piv[0]), float(piv[1])))
            parent_rot_hist[bid].append(world_rot[bid])
            parent_pos_hist[bid].append((wpt.x(), wpt.y()))

        # Step Verlet cloth/hair chains
        cloth_draw_items = []
        for cc in cloth_chains:
            cid = cc.get("id") or ("cloth_%d" % len(cloth_draw_items))
            ab = cc.get("attachBone")
            aoff = cc.get("attachOffset") or [0.0, 0.0]
            if ab and ab in world_tf:
                pt = world_tf[ab].map(QPointF(float(aoff[0]), float(aoff[1])))
                ax, ay = pt.x(), pt.y()
            else:
                ax, ay = float(aoff[0]), float(aoff[1])

            if cid not in cloth_states:
                n_nodes = max(3, int(cc.get("nodes", 7)))
                seg_l = float(cc.get("segmentLength", 18.0))
                init_pts = [[ax, ay + i * seg_l] for i in range(n_nodes)]
                cloth_states[cid] = {
                    "pos": [list(p) for p in init_pts],
                    "prev": [list(p) for p in init_pts],
                }
            _step_verlet_chain(cloth_states[cid], ax, ay, cc, frame_idx)
            cloth_draw_items.append((float(cc.get("z", -1.0)), cid, cc, cloth_states[cid]["pos"]))

        # Render frame sorted by z-order
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        render_queue = []
        for idx_b, b in enumerate(bones):
            render_queue.append((bone_z[b["id"]], 0, idx_b, "bone", b))
        for idx_c, (cz, cid, cc, cnodes) in enumerate(cloth_draw_items):
            render_queue.append((cz, 1, idx_c, "cloth", (cc, cnodes)))
        render_queue.sort(key=lambda item: (item[0], item[1], item[2]))

        try:
            for _, _, _, kind, obj in render_queue:
                if kind == "cloth":
                    cc, cnodes = obj
                    _draw_cloth_ribbon(ctx, painter, cnodes, cc)
                else:
                    b = obj
                    bid = b["id"]
                    op = bone_op[bid]
                    if op <= 0.001:
                        continue
                    tf = world_tf[bid]
                    piv = b.get("pivot") or [0.0, 0.0]
                    cur_pt = tf.map(QPointF(float(piv[0]), float(piv[1])))

                    # Automatic velocity smear trail when moving fast
                    if smear_thresh > 0 and bid in prev_world_origin:
                        px0, py0, prev_tf = prev_world_origin[bid]
                        speed = math.hypot(cur_pt.x() - px0, cur_pt.y() - py0)
                        if speed >= smear_thresh:
                            for echo_u, echo_op in ((0.65, 0.22), (0.35, 0.42)):
                                ex = (px0 - cur_pt.x()) * echo_u
                                ey = (py0 - cur_pt.y()) * echo_u
                                etf = QTransform(tf)
                                etf.translate(ex, ey)
                                painter.save()
                                painter.setOpacity(op * echo_op)
                                painter.setTransform(etf, False)
                                _draw_bone_content(ctx, painter, b, bone_slot[bid])
                                painter.restore()

                    prev_world_origin[bid] = (cur_pt.x(), cur_pt.y(), QTransform(tf))

                    painter.save()
                    painter.setOpacity(op)
                    painter.setTransform(tf, False)
                    _draw_bone_content(ctx, painter, b, bone_slot[bid])
                    painter.restore()
        finally:
            painter.end()

        ctx["draw_frame_image"](doc, layer, f, img)
        drawn.append(f)

    return {
        "ok": True,
        "layer": layer.name(),
        "framesDrawn": drawn,
        "count": len(drawn),
        "bones": len(bones),
        "clothChains": len(cloth_chains),
        "ikChains": len(ik_chains),
    }


# ---------------------------------------------------------------------------
# Zero-Dependency WAV Audio Lip-Sync (Preston Blair / Rhubarb A-H + X)
# ---------------------------------------------------------------------------

def _read_wav_mono(wav_path):
    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    samples = []
    if sw == 1:
        vals = struct.unpack("<%dB" % (len(raw)), raw)
        scale = 128.0
        for i in range(0, len(vals), nch):
            s = sum((vals[i + c] - 128.0) / scale for c in range(nch)) / nch
            samples.append(s)
    elif sw == 2:
        cnt = len(raw) // 2
        vals = struct.unpack("<%dh" % cnt, raw)
        scale = 32768.0
        for i in range(0, cnt, nch):
            s = sum(vals[i + c] / scale for c in range(nch)) / nch
            samples.append(s)
    elif sw == 3:
        scale = 8388608.0
        step = 3 * nch
        for i in range(0, len(raw) - step + 1, step):
            acc = 0.0
            for c in range(nch):
                o = i + c * 3
                b0, b1, b2 = raw[o], raw[o + 1], raw[o + 2]
                v = b0 | (b1 << 8) | (b2 << 16)
                if v & 0x800000:
                    v -= 0x1000000
                acc += v / scale
            samples.append(acc / nch)
    elif sw == 4:
        cnt = len(raw) // 4
        vals = struct.unpack("<%di" % cnt, raw)
        scale = 2147483648.0
        for i in range(0, cnt, nch):
            s = sum(vals[i + c] / scale for c in range(nch)) / nch
            samples.append(s)
    else:
        raise RuntimeError("Unsupported WAV sample width: %d bytes" % sw)
    return sr, samples


def _goertzel_energy(chunk, sr, target_hz):
    n = len(chunk)
    if n < 8:
        return 0.0
    k = int(0.5 + (n * target_hz) / float(sr))
    omega = (2.0 * math.pi * k) / float(n)
    coeff = 2.0 * math.cos(omega)
    s0 = s1 = s2 = 0.0
    for x in chunk:
        s0 = x + coeff * s1 - s2
        s2 = s1
        s1 = s0
    power = max(0.0, s1 * s1 + s2 * s2 - coeff * s1 * s2)
    return math.sqrt(power) / float(n)


def _script_to_visemes(text):
    """Map English text roughly to Preston Blair / Rhubarb viseme sequence."""
    s = (text or "").lower()
    out = []
    i = 0
    while i < len(s):
        pair = s[i : i + 2]
        ch = s[i]
        if pair in ("oo", "ou", "ow", "qu", "wh"):
            out.append("F")
            i += 2
            continue
        if pair in ("ee", "ea", "sh", "ch", "th"):
            out.append("B")
            i += 2
            continue
        if ch in "mbp":
            out.append("A")
        elif ch in "fv":
            out.append("G")
        elif ch == "l":
            out.append("H")
        elif ch in "uw":
            out.append("F")
        elif ch == "o":
            out.append("E")
        elif ch == "a":
            out.append("D")
        elif ch in "ei":
            out.append("C")
        elif ch in "kstzdnrgycj":
            out.append("B")
        elif ch in " .,!?;:-":
            out.append("X")
        i += 1
    return out or ["X"]


def _draw_procedural_mouth(ctx, painter, viseme, cx, cy, scale, style, colors):
    """Draw expressive studio Preston Blair / Rhubarb mouth shapes (X, A-H)."""
    lip = ctx["parse_qcolor"](colors["lip"])
    inside = ctx["parse_qcolor"](colors["inside"])
    tongue = ctx["parse_qcolor"](colors["tongue"])
    teeth = ctx["parse_qcolor"](colors["teeth"])

    painter.save()
    painter.translate(cx, cy)
    painter.scale(scale, scale)

    lw = 3.2 if style == "anime" else 4.2
    pen = QPen(lip, lw)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)

    v = (viseme or "X").upper()
    if v == "X":
        # Relaxed closed neutral mouth
        p = QPainterPath()
        p.moveTo(-18, 0)
        p.quadTo(0, 4, 18, -1)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(p)
    elif v == "A":
        # Closed pressed M/B/P lips
        p = QPainterPath()
        p.moveTo(-20, 1)
        p.quadTo(0, -2, 20, 1)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(p)
    elif v == "B":
        # Slightly open teeth clenched (K/S/T/EE)
        painter.setBrush(QBrush(teeth))
        painter.drawRoundedRect(QRectF(-20, -6, 40, 12), 5, 5)
        painter.drawLine(QPointF(-16, 0), QPointF(16, 0))
    elif v == "C":
        # Medium open EH/AE
        painter.setBrush(QBrush(inside))
        painter.drawEllipse(QRectF(-20, -10, 40, 22))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(teeth))
        painter.drawRoundedRect(QRectF(-15, -9, 30, 6), 2, 2)
        painter.setBrush(QBrush(tongue))
        painter.drawEllipse(QRectF(-12, 3, 24, 8))
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QRectF(-20, -10, 40, 22))
    elif v == "D":
        # Wide-open AA jaw drop
        painter.setBrush(QBrush(inside))
        painter.drawEllipse(QRectF(-22, -14, 44, 34))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(teeth))
        painter.drawRoundedRect(QRectF(-16, -13, 32, 7), 3, 3)
        painter.setBrush(QBrush(tongue))
        painter.drawEllipse(QRectF(-14, 7, 28, 12))
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QRectF(-22, -14, 44, 34))
    elif v == "E":
        # Rounded mid-open AO/ER
        painter.setBrush(QBrush(inside))
        painter.drawEllipse(QRectF(-14, -12, 28, 26))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(tongue))
        painter.drawEllipse(QRectF(-9, 5, 18, 8))
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QRectF(-14, -12, 28, 26))
    elif v == "F":
        # Puckered circle OO/OW/W
        painter.setBrush(QBrush(inside))
        painter.drawEllipse(QRectF(-10, -10, 20, 20))
    elif v == "G":
        # Upper teeth resting on lower lip (F/V)
        painter.setBrush(QBrush(inside))
        painter.drawRoundedRect(QRectF(-18, -7, 36, 15), 6, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(teeth))
        painter.drawRoundedRect(QRectF(-14, -6, 28, 8), 2, 2)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(-18, -7, 36, 15), 6, 6)
    elif v == "H":
        # Tongue raised behind upper teeth (L)
        painter.setBrush(QBrush(inside))
        painter.drawEllipse(QRectF(-18, -10, 36, 22))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(tongue))
        painter.drawEllipse(QRectF(-11, -6, 22, 14))
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QRectF(-18, -10, 36, 22))

    painter.restore()


_ALIGN_PY_CACHE = {"exe": None, "probed": False}


def _find_align_python():
    """Locate a Python with faster-whisper or whisperx importable (cached).

    Krita's bundled Python normally lacks both, so probe the env override,
    PATH python, then sys.executable. find_spec avoids heavy imports."""
    if _ALIGN_PY_CACHE["probed"]:
        return _ALIGN_PY_CACHE["exe"]
    _ALIGN_PY_CACHE["probed"] = True
    candidates = []
    for cand in (os.environ.get("KRITA_MCP_PYTHON"), shutil.which("python"), sys.executable):
        if cand and cand not in candidates:
            candidates.append(cand)
    probe = ("import importlib.util,sys;"
             "sys.exit(0 if (importlib.util.find_spec('faster_whisper')"
             " or importlib.util.find_spec('whisperx')) else 1)")
    for exe in candidates:
        try:
            r = subprocess.run([exe, "-c", probe], capture_output=True, timeout=60)
        except Exception:
            continue
        if r.returncode == 0:
            _ALIGN_PY_CACHE["exe"] = exe
            return exe
    return None


def _run_align_runner(wav_path, backend_pref="auto"):
    """Run lipsync_align_runner.py under an align-capable Python.

    Returns (words, backendUsed). Raises RuntimeError on any failure so
    callers can fall back to the zero-dependency energy analyzer."""
    runner = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "lipsync_align_runner.py")
    if not os.path.isfile(runner):
        raise RuntimeError("alignment runner missing: %s" % runner)
    exe = _find_align_python()
    if not exe:
        raise RuntimeError("no Python with faster-whisper/whisperx found "
                           "(set KRITA_MCP_PYTHON)")
    fd, out_path = tempfile.mkstemp(suffix="_align_cues.json")
    os.close(fd)
    try:
        proc = subprocess.run(
            [exe, runner, "--wav", str(wav_path), "--out", out_path,
             "--backend", backend_pref],
            capture_output=True, text=True, timeout=900)
        data = {}
        try:
            with open(out_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            data = {}
        words = data.get("words") or []
        if proc.returncode != 0 or not words:
            errs = "; ".join(data.get("errors") or []) or \
                (proc.stderr or proc.stdout or "")[-400:]
            raise RuntimeError("alignment runner failed: %s" % errs[:400])
        return words, str(data.get("backendUsed") or "aligned")
    finally:
        try:
            os.unlink(out_path)
        except Exception:
            pass


def _align_words_to_script(words, script):
    """Swap ASR word texts for script tokens when counts match (same timings,
    correct visemes for proper nouns ASR mishears)."""
    if not script or not words:
        return words
    toks = [t for t in str(script).split() if t]
    if len(toks) != len(words):
        return words
    return [dict(w, word=t) for w, t in zip(words, toks)]


def cues_from_word_timings(words, fps, sf, n_frames):
    """Build per-frame viseme cues from ASR word timings (pure, testable).

    Each word's viseme sequence (from _script_to_visemes) is spread across
    its true timed span; gaps between words read as rest shape X."""
    fps = max(1, int(fps))
    sf = int(sf)
    n_frames = max(1, int(n_frames))
    spans = []
    for w in words or []:
        try:
            start = float(w["start"]); end = float(w["end"]); text = str(w.get("word") or "")
        except Exception:
            continue
        if end <= start or not text.strip():
            continue
        seq = [v for v in _script_to_visemes(text) if v != "X"] or ["X"]
        spans.append((start, end, seq))
    spans.sort(key=lambda s: s[0])
    cues = []
    wi = 0
    for i in range(n_frames):
        t = (i + 0.5) / float(fps)
        while wi < len(spans) and spans[wi][1] <= t:
            wi += 1
        vis = "X"
        if wi < len(spans) and spans[wi][0] <= t < spans[wi][1]:
            start, end, seq = spans[wi]
            frac = (t - start) / max(0.01, end - start)
            vis = seq[min(len(seq) - 1, int(frac * len(seq)))]
        cues.append({"frame": sf + i, "viseme": vis,
                     "energy": 0.0 if vis == "X" else 0.7})
    return cues


def lipsync_audio(ctx, payload):
    """Analyze a WAV file (or script) into Preston Blair/Rhubarb visemes & optionally paint."""
    wav_path = payload.get("wavPath")
    script = payload.get("script")
    fps = max(1, int(payload.get("fps", 24)))
    sf = int(payload.get("startFrame", 0))
    ef = payload.get("endFrame")
    lead = int(payload.get("leadFrames", 1))
    sil_thresh = float(payload.get("silenceThreshold", 0.04))
    overrides = payload.get("overrides") or {}

    raw_cues = []
    warnings = []
    backend_used = "energy"
    _aligned_done = False
    if wav_path and os.path.exists(wav_path) and \
            str(payload.get("backend") or "energy").lower() in ("aligned", "whisperx"):
        try:
            _pref = "whisperx" if str(payload.get("backend")).lower() == "whisperx" else "auto"
            _words, _used = _run_align_runner(wav_path, _pref)
            _sr, _samples = _read_wav_mono(wav_path)
            _spf = max(1, int(round(_sr / float(fps))))
            _n = max(1, int(math.ceil(len(_samples) / float(_spf))))
            if ef is not None:
                _n = max(1, int(ef) - sf + 1)
            raw_cues = cues_from_word_timings(
                _align_words_to_script(_words, script), fps, sf, _n)
            backend_used = "aligned:" + str(_used)
            _aligned_done = True
        except Exception as exc:
            warnings.append("aligned lip-sync failed (%s); fell back to energy analyzer"
                            % str(exc)[:300])
    if wav_path and os.path.exists(wav_path) and not _aligned_done:
        sr, samples = _read_wav_mono(wav_path)
        spf = max(1, int(round(sr / float(fps))))
        n_frames = max(1, int(math.ceil(len(samples) / float(spf))))
        if ef is not None:
            n_frames = max(1, int(ef) - sf + 1)

        # Compute RMS + ZCR + 3 formant bands
        feats = []
        peak_rms = 1e-6
        for i in range(n_frames):
            seg = samples[i * spf : (i + 1) * spf]
            if not seg:
                feats.append((0.0, 0.0, 0.0, 0.0, 0.0))
                continue
            rms = math.sqrt(sum(x * x for x in seg) / float(len(seg)))
            if rms > peak_rms:
                peak_rms = rms
            zc = 0
            for j in range(1, len(seg)):
                if (seg[j] >= 0.0) != (seg[j - 1] >= 0.0):
                    zc += 1
            zcr = zc / float(max(1, len(seg)))
            e_lo = _goertzel_energy(seg, sr, 450.0)
            e_mid = _goertzel_energy(seg, sr, 1050.0)
            e_hi = _goertzel_energy(seg, sr, 2500.0)
            feats.append((rms, zcr, e_lo, e_mid, e_hi))

        script_seq = _script_to_visemes(script) if script else None
        if script_seq:
            # W5: proportional alignment - distribute the script's visemes
            # across eligible (voiced) frames so script content spans the
            # whole utterance instead of exhausting early (old 1:1 advance).
            script_seq = [v for v in script_seq if v != "X"] or None
        _elig_pos = {}
        if script_seq:
            _elig = [i for i, (rms, *_r) in enumerate(feats) if rms / peak_rms >= sil_thresh * 1.9]
            _elig_pos = {fi: pos for pos, fi in enumerate(_elig)}

        for i, (rms, zcr, e_lo, e_mid, e_hi) in enumerate(feats):
            norm_e = rms / peak_rms
            if norm_e < sil_thresh:
                vis = "X"
            elif norm_e < sil_thresh * 1.9:
                vis = "A" if zcr < 0.14 else "G"
            else:
                if script_seq and i in _elig_pos:
                    _pos = _elig_pos[i]
                    vis = script_seq[min(len(script_seq) - 1,
                                         int(_pos * len(script_seq) / max(1, len(_elig_pos))))]
                elif zcr > 0.22 or e_hi > max(e_lo, e_mid) * 1.15:
                    vis = "B"
                elif norm_e > 0.62 and e_mid >= e_lo * 0.85:
                    vis = "D"
                elif e_lo > e_mid * 1.25:
                    vis = "F" if norm_e < 0.55 else "E"
                elif e_mid > e_lo * 1.1:
                    vis = "C"
                else:
                    vis = "E"
            raw_cues.append({"frame": sf + i, "viseme": vis, "energy": round(norm_e, 3)})
    elif script and not _aligned_done:
        backend_used = "script"
        seq = _script_to_visemes(script)
        total = (int(ef) - sf + 1) if ef is not None else max(len(seq) * 2, 24)
        for i in range(total):
            idx = min(len(seq) - 1, int(i * len(seq) / float(max(1, total))))
            vis = seq[idx]
            raw_cues.append({"frame": sf + i, "viseme": vis, "energy": 0.0 if vis == "X" else 0.7})
    elif not _aligned_done:
        raise RuntimeError("Provide either 'wavPath' (existing WAV file) or 'script' text")

    # Apply studio 1-frame audio lead (mouth anticipates audio by `lead` frames)
    n_cues = len(raw_cues)
    cues = []
    for i in range(n_cues):
        src_i = _clamp(i + lead, 0, n_cues - 1)
        vis = raw_cues[src_i]["viseme"]
        f_num = raw_cues[i]["frame"]
        if str(f_num) in overrides:
            vis = str(overrides[str(f_num)]).upper()
        cues.append({"frame": f_num, "viseme": vis, "energy": raw_cues[i]["energy"]})

    # Smooth isolated 1-frame chatter (A-B-A -> A-A-A) unless overridden
    for i in range(1, len(cues) - 1):
        f_str = str(cues[i]["frame"])
        if f_str in overrides:
            continue
        if cues[i - 1]["viseme"] == cues[i + 1]["viseme"] and cues[i]["viseme"] != cues[i - 1]["viseme"]:
            cues[i]["viseme"] = cues[i - 1]["viseme"]

    counts = {}
    for c in cues:
        v = c["viseme"]
        counts[v] = counts.get(v, 0) + 1

    # Optionally paint synced mouths onto an animated Krita layer
    painted_layer = None
    layer_name = payload.get("layerName")
    if layer_name:
        doc = ctx["get_doc"]()
        w, h = doc.width(), doc.height()
        layer = ctx["get_or_create_anim_layer"](doc, layer_name)
        mpos = payload.get("mouthPos") or [w * 0.5, h * 0.5]
        cx, cy = float(mpos[0]), float(mpos[1])
        mscale = float(payload.get("mouthScale", 1.0))
        mstyle = payload.get("mouthStyle", "anime")
        colors = {
            "lip": payload.get("lipColor", "#2B1B17"),
            "inside": payload.get("insideColor", "#7A1F2B"),
            "tongue": payload.get("tongueColor", "#E06B7D"),
            "teeth": payload.get("teethColor", "#FFFFFF"),
        }
        sprites = payload.get("visemeSprites") or {}
        last_vis = None
        for c in cues:
            vis = c["viseme"]
            if vis == last_vis:
                continue  # Hold frame automatically on Krita timeline!
            last_vis = vis
            img = QImage(w, h, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            painter = QPainter(img)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            try:
                if vis in sprites:
                    sp = sprites[vis]
                    if isinstance(sp, list):
                        ctx["apply_paint_commands"](painter, sp)
                    elif isinstance(sp, str):
                        qimg = ctx["load_cached_image"](sp)
                        sw, sh = qimg.width() * mscale, qimg.height() * mscale
                        painter.drawImage(QRectF(cx - sw * 0.5, cy - sh * 0.5, sw, sh), qimg)
                else:
                    _draw_procedural_mouth(ctx, painter, vis, cx, cy, mscale, mstyle, colors)
            finally:
                painter.end()
            ctx["draw_frame_image"](doc, layer, c["frame"], img)
        painted_layer = layer.name()

    return {
        "ok": True,
        "backendUsed": backend_used,
        "warnings": warnings,
        "fps": fps,
        "frameCount": len(cues),
        "leadFrames": lead,
        "cues": cues,
        "paintedLayer": painted_layer,
        "visemeCounts": counts,
    }
