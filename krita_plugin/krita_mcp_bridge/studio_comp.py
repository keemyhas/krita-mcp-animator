"""
studio_comp.py - Multi-Plane 2.5D Parallax Camera, Rack-Focus DoF, Trauma Shake,
KyoAni Atmospheric Particles, Sakuga Impact Frames, and Studio Satsuei Look
Presets (Bloom, Halation, Directional 2D Rim Light, Volumetric God-Rays,
Colored Line Art Nuru-sen, Halftones, RGB Split, 35mm Grain) for Krita 5 MCP.
"""

import math
import random

try:
    from PyQt5.QtCore import QPointF, QRectF, Qt
    from PyQt5.QtGui import (
        QBrush,
        QColor,
        QImage,
        QLinearGradient,
        QPainter,
        QPen,
        QPolygonF,
        QRadialGradient,
    )
except Exception:  # pure helpers remain importable/testable without Qt
    QPointF = QRectF = Qt = QBrush = QColor = QImage = QLinearGradient = None
    QPainter = QPen = QPolygonF = QRadialGradient = None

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


def _fast_blur(qimg, radius):
    """Fast smooth downscale/upscale approximation for DoF, bloom, and halation."""
    r = float(radius)
    if r <= 0.5:
        return qimg
    w, h = qimg.width(), qimg.height()
    if w <= 2 or h <= 2:
        return qimg
    factor = max(1.5, min(24.0, 1.0 + r * 0.55))
    sw = max(2, int(round(w / factor)))
    sh = max(2, int(round(h / factor)))
    small = qimg.scaled(sw, sh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def _extract_bright_pass(qimg, threshold=185, tint_rgb=None, downscale=4):
    """Extract bright pixels at 1/downscale res for fast bloom & warm halation."""
    w, h = qimg.width(), qimg.height()
    sw = max(2, w // downscale)
    sh = max(2, h // downscale)
    small = qimg.scaled(sw, sh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if small.format() != QImage.Format_ARGB32:
        small = small.convertToFormat(QImage.Format_ARGB32)

    ptr = small.bits()
    ptr.setsize(small.byteCount())
    buf = bytearray(ptr)
    thr = int(threshold)
    inv_span = 255.0 / max(1, 255 - thr)

    for i in range(0, len(buf), 4):
        b, g, r, a = buf[i], buf[i + 1], buf[i + 2], buf[i + 3]
        lum = (r * 77 + g * 150 + b * 29) >> 8
        if a < 10 or lum <= thr:
            buf[i] = buf[i + 1] = buf[i + 2] = buf[i + 3] = 0
        else:
            boost = min(255, int((lum - thr) * inv_span))
            if tint_rgb:
                tr, tg, tb = tint_rgb
                buf[i] = (tb * boost) >> 8
                buf[i + 1] = (tg * boost) >> 8
                buf[i + 2] = (tr * boost) >> 8
                buf[i + 3] = boost
            else:
                buf[i] = (b * boost) >> 8
                buf[i + 1] = (g * boost) >> 8
                buf[i + 2] = (r * boost) >> 8
                buf[i + 3] = boost

    out = QImage(bytes(buf), sw, sh, sw * 4, QImage.Format_ARGB32).copy()
    return out.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def _apply_impact_frame(img, style, intensity=1.0):
    """Apply a 1-frame sakuga impact flash (bw_flash, invert, radial_burst)."""
    w, h = img.width(), img.height()
    st = (style or "bw_flash").lower()
    if st in ("bw_flash", "invert"):
        if img.format() != QImage.Format_ARGB32:
            img = img.convertToFormat(QImage.Format_ARGB32)
        ptr = img.bits()
        ptr.setsize(img.byteCount())
        buf = bytearray(ptr)
        if st == "bw_flash":
            for i in range(0, len(buf), 4):
                lum = (buf[i + 2] * 77 + buf[i + 1] * 150 + buf[i] * 29) >> 8
                v = 255 if lum >= 115 else 12
                buf[i] = buf[i + 1] = buf[i + 2] = v
                buf[i + 3] = 255
        else:
            for i in range(0, len(buf), 4):
                buf[i] = 255 - buf[i]
                buf[i + 1] = 255 - buf[i + 1]
                buf[i + 2] = 255 - buf[i + 2]
        img = QImage(bytes(buf), w, h, w * 4, QImage.Format_ARGB32).copy()

    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)
    try:
        cx, cy = w * 0.5, h * 0.5
        max_r = math.hypot(cx, cy) * 1.1
        rng = random.Random(int(intensity * 1000) + 77)
        rays = int(28 + 20 * _clamp(intensity, 0.2, 2.0))
        ray_col = QColor(255, 255, 255, int(210 * _clamp(intensity, 0.2, 1.0)))
        if st == "bw_flash":
            ray_col = QColor(0, 0, 0, 220)
        painter.setPen(Qt.NoPen)
        for idx in range(rays):
            ang = (2.0 * math.pi * idx) / rays + rng.uniform(-0.04, 0.04)
            spread = rng.uniform(0.015, 0.045)
            inner_r = max_r * rng.uniform(0.18, 0.42)
            p1 = QPointF(cx + math.cos(ang) * inner_r, cy + math.sin(ang) * inner_r)
            p2 = QPointF(cx + math.cos(ang - spread) * max_r, cy + math.sin(ang - spread) * max_r)
            p3 = QPointF(cx + math.cos(ang + spread) * max_r, cy + math.sin(ang + spread) * max_r)
            painter.setBrush(QBrush(ray_col if idx % 2 == 0 else QColor(255, 245, 210, 220)))
            painter.drawPolygon(QPolygonF([p1, p2, p3]))
    finally:
        painter.end()
    return img


def _draw_particles(ctx, painter, w, h, cfg, frame_idx, cam_x, cam_y, abs_frame=0):
    """Draw deterministic KyoAni atmospheric particles or ballistic impact debris scatter."""
    ptype = (cfg.get("type") or "dust").lower()
    count = max(1, min(350, int(cfg.get("count", 35))))
    col = ctx["parse_qcolor"](cfg.get("color", "#FFF7D6"))
    depth = float(cfg.get("depth", 1.15))
    speed = float(cfg.get("speed", 1.5))
    size = max(1.0, float(cfg.get("size", 4.0)))
    rng = random.Random(int(cfg.get("seed", 42)))

    if ptype == "debris":
        burst_f = int(cfg.get("burstFrame", 0))
        dt = abs_frame - burst_f
        if dt < 0:
            return
        origin = cfg.get("origin") or [w * 0.5, h * 0.78]
        ox, oy = float(origin[0]), float(origin[1])
        grav = float(cfg.get("gravity", 1.35))
        bounce_y = float(cfg.get("bounceY", oy + 22.0))
        col2 = ctx["parse_qcolor"](cfg.get("secondaryColor", "#94A3B8"))
        out_col = ctx["parse_qcolor"](cfg.get("outlineColor", "#0F172A"))
        painter.save()
        for i in range(count):
            ang = rng.uniform(-math.pi * 0.94, -math.pi * 0.06)
            vel = rng.uniform(speed * 3.5, speed * 16.0)
            vx = math.cos(ang) * vel
            vy = math.sin(ang) * vel
            x = ox + vx * dt - cam_x * depth
            y = oy + vy * dt + 0.5 * grav * (dt * dt) - cam_y * depth
            if y > bounce_y - cam_y * depth:
                y = (bounce_y - cam_y * depth) - abs(y - (bounce_y - cam_y * depth)) * 0.25
            life = max(0.0, 1.0 - (dt / float(max(12, int(cfg.get("lifeFrames", 36))))))
            if life <= 0.02:
                continue
            ps = size * rng.uniform(0.5, 2.2)
            rot = rng.uniform(0, 360) + dt * rng.uniform(-18, 18)
            is_dust = (i % 3 == 0)
            painter.save()
            painter.translate(x, y)
            if is_dust:
                rad = ps * (1.5 + dt * 0.14)
                dc = QColor(col2.red(), col2.green(), col2.blue(), int(155 * life))
                g = QRadialGradient(QPointF(0, 0), rad)
                g.setColorAt(0.0, dc)
                g.setColorAt(1.0, QColor(dc.red(), dc.green(), dc.blue(), 0))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(g))
                painter.drawEllipse(QPointF(0, 0), rad, rad)
            else:
                painter.rotate(rot)
                rc = QColor(col.red(), col.green(), col.blue(), int(245 * life))
                painter.setBrush(QBrush(rc))
                painter.setPen(QPen(QColor(out_col.red(), out_col.green(), out_col.blue(), int(220 * life)), 1.5))
                poly = QPolygonF([
                    QPointF(-ps, -ps * 0.6),
                    QPointF(ps * 0.4, -ps * 0.9),
                    QPointF(ps, ps * 0.2),
                    QPointF(0.0, ps * 0.85),
                    QPointF(-ps * 0.85, ps * 0.4),
                ])
                painter.drawPolygon(poly)
            painter.restore()
        painter.restore()
        return

    painter.save()
    for i in range(count):
        bx = rng.uniform(0, w)
        by = rng.uniform(0, h)
        phase = rng.uniform(0, 6.283)
        psize = size * rng.uniform(0.55, 1.45)
        alpha = int(rng.uniform(70, 210))

        if ptype == "rain":
            x = (bx - frame_idx * speed * 3.0 - cam_x * depth) % w
            y = (by + frame_idx * speed * 18.0 - cam_y * depth) % h
            c = QColor(col.red(), col.green(), col.blue(), alpha)
            painter.setPen(QPen(c, max(1.0, psize * 0.35)))
            painter.drawLine(QPointF(x, y), QPointF(x - 4.0, y + 18.0 * psize * 0.3))
        elif ptype == "sparks":
            x = (bx + math.sin(frame_idx * 0.25 + phase) * 28.0 - cam_x * depth) % w
            y = (by - frame_idx * speed * 4.5 - cam_y * depth) % h
            c = QColor(col.red(), col.green(), col.blue(), alpha)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(c))
            painter.drawEllipse(QPointF(x, y), psize * 0.6, psize * 1.4)
        elif ptype == "petals":
            x = (bx + frame_idx * speed * 2.2 + math.sin(frame_idx * 0.14 + phase) * 24.0 - cam_x * depth) % w
            y = (by + frame_idx * speed * 2.6 - cam_y * depth) % h
            painter.save()
            painter.translate(x, y)
            painter.rotate(math.degrees(phase + frame_idx * 0.12))
            c = QColor(col.red(), col.green(), col.blue(), alpha)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(c))
            painter.drawEllipse(QRectF(-psize, -psize * 0.55, psize * 2.0, psize * 1.1))
            painter.restore()
        else:
            # Dust motes / snow
            vy = speed * (1.8 if ptype == "snow" else -0.45)
            vx = math.sin(frame_idx * 0.08 + phase) * (14.0 if ptype == "snow" else 9.0)
            x = (bx + vx - cam_x * depth) % w
            y = (by + frame_idx * vy - cam_y * depth) % h
            twinkle = 0.65 + 0.35 * math.sin(frame_idx * 0.18 + phase)
            c = QColor(col.red(), col.green(), col.blue(), int(alpha * twinkle))
            grad = QRadialGradient(QPointF(x, y), psize * 1.8)
            grad.setColorAt(0.0, c)
            grad.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(grad))
            painter.drawEllipse(QPointF(x, y), psize * 1.8, psize * 1.8)
    painter.restore()


def _sample_camera(keyframes, frame, ease_fn):
    default = {
        "x": 0.0, "y": 0.0, "zoom": 1.0, "rotate": 0.0,
        "focusDepth": 1.0, "blurStrength": 0.0, "shake": 0.0,
    }
    if not keyframes:
        return default
    kfs = sorted(keyframes, key=lambda k: int(k.get("frame", 0)))

    def _apply_path(out):
        spec = next((k.get("path") for k in kfs if k.get("path")), None)
        if spec and _sample_path is not None:
            try:
                out["x"], out["y"] = _sample_path(spec, frame)
            except Exception:
                pass
        return out

    if frame <= int(kfs[0].get("frame", 0)):
        return _apply_path({k: float(kfs[0].get(k, v)) for k, v in default.items()})
    if frame >= int(kfs[-1].get("frame", 0)):
        return _apply_path({k: float(kfs[-1].get(k, v)) for k, v in default.items()})

    p0, p1 = kfs[0], kfs[-1]
    seg_i = 0
    for i in range(len(kfs) - 1):
        if int(kfs[i].get("frame", 0)) <= frame <= int(kfs[i + 1].get("frame", 0)):
            p0, p1 = kfs[i], kfs[i + 1]
            seg_i = i
            break

    f0, f1 = int(p0.get("frame", 0)), int(p1.get("frame", 0))
    span = max(1, f1 - f0)
    easing = p1.get("easing") or p0.get("easing") or "ease_in_out"
    u = (0.0 if frame < f1 else 1.0) if str(easing).lower() == "stepped" else ease_fn((frame - f0) / float(span), easing)

    # M1 temporal curves: curve:"catmull" on any key -> Catmull-Rom-in-time
    # per channel over carry-forward-filled series (C1 velocity continuity).
    if _cr_value is not None and any(str(k.get("curve", "")).lower() == "catmull" for k in kfs):
        out = {}
        for k, dv in default.items():
            series = []
            last = dv
            for kk in kfs:
                if k in kk:
                    last = float(kk[k])
                series.append(last)

            def _sv(j, _s=series):
                return _s[max(0, min(len(_s) - 1, j))]

            out[k] = _cr_value(_sv(seg_i - 1), _sv(seg_i), _sv(seg_i + 1), _sv(seg_i + 2),
                                (frame - f0) / float(span))
        out["zoom"] = max(0.05, out["zoom"])
        return _apply_path(out)

    out = {}
    for k, dv in default.items():
        v0 = float(p0.get(k, dv))
        v1 = float(p1.get(k, v0))
        out[k] = _lerp(v0, v1, u)
    return _apply_path(out)


def animate_camera(ctx, payload):
    """Multi-plane 2.5D parallax camera rig with rack-focus DoF, particles, and impact frames."""
    doc = ctx["get_doc"]()
    w, h = doc.width(), doc.height()
    out_layer_name = payload.get("outLayer", "Camera_Composite")
    sf = int(payload.get("startFrame", 0))
    ef = int(payload.get("endFrame", 48))
    step = max(1, int(payload.get("step", 1)))
    planes = payload.get("planes") or []
    keyframes = payload.get("keyframes") or []
    particles = payload.get("particles")
    impact_map = {int(it["frame"]): it for it in (payload.get("impactFrames") or []) if "frame" in it}

    if not planes:
        raise RuntimeError("Missing 'planes' array for krita_animate_camera")

    # Pre-load static plane images/commands; animated layer planes are sampled per frame
    resolved = []
    for pl in planes:
        src_layer = ctx["find_layer"](doc, pl["layerName"]) if pl.get("layerName") else None
        static_img = None
        if pl.get("imagePath"):
            static_img = ctx["load_cached_image"](pl["imagePath"])
        elif pl.get("commands"):
            static_img = QImage(w, h, QImage.Format_ARGB32)
            static_img.fill(Qt.transparent)
            p = QPainter(static_img)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            try:
                ctx["apply_paint_commands"](p, pl["commands"])
            finally:
                p.end()
        elif src_layer is not None and not src_layer.animated():
            static_img = ctx["layer_to_qimage"](doc, src_layer)

        resolved.append({
            "cfg": pl,
            "depth": float(pl.get("depth", 1.0)),
            "layer": src_layer,
            "static": static_img,
            "baseX": float(pl.get("baseX", 0.0)),
            "baseY": float(pl.get("baseY", 0.0)),
            "opacity": _clamp(float(pl.get("opacity", 1.0)), 0.0, 1.0),
        })
    resolved.sort(key=lambda r: r["depth"])

    out_layer = ctx["get_or_create_anim_layer"](doc, out_layer_name)
    drawn = []
    impacts_applied = 0

    for frame_idx, f in enumerate(range(sf, ef + 1, step)):
        cam = _sample_camera(keyframes, f, ctx["ease"])
        shk = cam["shake"]
        shk_x = shk_y = shk_r = 0.0
        if shk > 0.01:
            rng = random.Random(f * 7919 + 13)
            shk_x = rng.uniform(-shk, shk)
            shk_y = rng.uniform(-shk, shk)
            shk_r = rng.uniform(-shk * 0.08, shk * 0.08)

        frame_img = QImage(w, h, QImage.Format_ARGB32)
        frame_img.fill(Qt.transparent)
        painter = QPainter(frame_img)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        try:
            for item in resolved:
                if item["static"] is not None:
                    pimg = item["static"]
                elif item["layer"] is not None:
                    doc.setCurrentTime(f)
                    doc.waitForDone()
                    pimg = ctx["layer_to_qimage"](doc, item["layer"])
                else:
                    continue

                d = item["depth"]
                dof_diff = abs(d - cam["focusDepth"])
                if cam["blurStrength"] > 0.05 and dof_diff > 0.08:
                    pimg = _fast_blur(pimg, dof_diff * cam["blurStrength"] * 10.0)

                pzoom = max(0.1, 1.0 + (cam["zoom"] - 1.0) * d)
                px = item["baseX"] - (cam["x"] + shk_x) * d
                py = item["baseY"] - (cam["y"] + shk_y) * d

                painter.save()
                painter.setOpacity(item["opacity"])
                painter.translate(w * 0.5 + px, h * 0.5 + py)
                if cam["rotate"] != 0.0 or shk_r != 0.0:
                    painter.rotate(cam["rotate"] + shk_r)
                painter.scale(pzoom, pzoom)
                painter.translate(-pimg.width() * 0.5, -pimg.height() * 0.5)
                painter.drawImage(0, 0, pimg)
                painter.restore()

            if particles:
                p_list = particles if isinstance(particles, list) else [particles]
                for pcfg in p_list:
                    _draw_particles(ctx, painter, w, h, pcfg, frame_idx, cam["x"] + shk_x, cam["y"] + shk_y, abs_frame=f)
        finally:
            painter.end()

        if f in impact_map:
            imp = impact_map[f]
            frame_img = _apply_impact_frame(
                frame_img, imp.get("style", "bw_flash"), float(imp.get("intensity", 1.0))
            )
            impacts_applied += 1

        ctx["draw_frame_image"](doc, out_layer, f, frame_img)
        drawn.append(f)

    return {
        "ok": True,
        "layer": out_layer.name(),
        "framesDrawn": drawn,
        "count": len(drawn),
        "planes": len(planes),
        "impactFrames": impacts_applied,
    }


# ---------------------------------------------------------------------------
# Studio Satsuei Look Presets & Realistic 2D Lighting
# ---------------------------------------------------------------------------

def _build_rim_light(src_img, angle_deg, rim_qcolor, shift_px=5.0, blur_r=4.0):
    """Extract directional 2D rim light from alpha silhouette."""
    w, h = src_img.width(), src_img.height()
    rad = math.radians(angle_deg)
    dx = math.cos(rad) * shift_px
    dy = math.sin(rad) * shift_px

    # Solid tinted silhouette
    sil = QImage(w, h, QImage.Format_ARGB32)
    sil.fill(Qt.transparent)
    p = QPainter(sil)
    p.drawImage(0, 0, src_img)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(0, 0, w, h, rim_qcolor)
    # Subtract shifted copy to leave bright rim on light-facing edge
    p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
    p.drawImage(QPointF(-dx, -dy), src_img)
    p.end()
    return _fast_blur(sil, blur_r)


def _draw_god_rays(painter, w, h, angle_deg, ray_color, strength=1.0):
    """Paint silky, soft-edged volumetric light shafts using blurred feathered beams."""
    ray_img = QImage(w, h, QImage.Format_ARGB32)
    ray_img.fill(Qt.transparent)
    rp = QPainter(ray_img)
    rp.setRenderHint(QPainter.Antialiasing, True)
    rad = math.radians(angle_deg)
    ox = w * (0.18 if math.cos(rad) >= 0 else 0.82)
    oy = -h * 0.2
    rp.translate(ox, oy)
    rp.rotate(angle_deg + 45.0)
    span = math.hypot(w, h) * 1.45
    rp.setPen(Qt.NoPen)
    for offset_x, width, alpha_mul in (
        (-220, 190, 0.14), (20, 260, 0.20), (310, 170, 0.12), (520, 220, 0.15)
    ):
        # Soft horizontal bell-curve alpha so edges are silky, never hard stripes
        hgrad = QLinearGradient(offset_x, 0, offset_x + width, 0)
        a_peak = int(_clamp(255 * alpha_mul * strength, 0, 165))
        r, g, b = ray_color.red(), ray_color.green(), ray_color.blue()
        hgrad.setColorAt(0.0, QColor(r, g, b, 0))
        hgrad.setColorAt(0.35, QColor(r, g, b, int(a_peak * 0.7)))
        hgrad.setColorAt(0.5, QColor(r, g, b, a_peak))
        hgrad.setColorAt(0.65, QColor(r, g, b, int(a_peak * 0.7)))
        hgrad.setColorAt(1.0, QColor(r, g, b, 0))
        rp.setBrush(QBrush(hgrad))
        rp.drawRect(QRectF(offset_x, 0, width, span))
    rp.end()
    # Vertical fade-out mask toward bottom of canvas + soft optical blur
    fade = QImage(w, h, QImage.Format_ARGB32)
    fade.fill(Qt.transparent)
    fp = QPainter(fade)
    vgrad = QLinearGradient(0, 0, 0, h)
    vgrad.setColorAt(0.0, QColor(255, 255, 255, 255))
    vgrad.setColorAt(0.65, QColor(255, 255, 255, 110))
    vgrad.setColorAt(1.0, QColor(255, 255, 255, 0))
    fp.fillRect(0, 0, w, h, QBrush(vgrad))
    fp.end()
    mp = QPainter(ray_img)
    mp.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    mp.drawImage(0, 0, fade)
    mp.end()
    soft = _fast_blur(ray_img, 14.0)
    painter.save()
    painter.setCompositionMode(QPainter.CompositionMode_Screen)
    painter.drawImage(0, 0, soft)
    painter.restore()


def _draw_film_grain(painter, w, h, strength, seed=101):
    if strength <= 0.002:
        return
    rng = random.Random(seed)
    count = int(min(18000, (w * h) * 0.012 * _clamp(strength, 0.1, 2.0)))
    alpha = int(_clamp(strength * 42.0, 4, 65))
    light = QColor(255, 255, 255, alpha)
    dark = QColor(0, 0, 0, alpha)
    painter.save()
    painter.setPen(Qt.NoPen)
    for i in range(count):
        painter.setBrush(light if (i & 1) == 0 else dark)
        painter.drawRect(rng.randint(0, w - 1), rng.randint(0, h - 1), 2, 2)
    painter.restore()


def _tint_lineart_layer(ctx, doc, layer_name, tint_hex, strength):
    layer = ctx["find_layer"](doc, layer_name)
    if layer is None:
        return False
    w, h = doc.width(), doc.height()
    img = ctx["layer_to_qimage"](doc, layer)
    tint = ctx["parse_qcolor"](tint_hex)
    tint.setAlpha(int(_clamp(strength, 0.0, 1.0) * 255))
    p = QPainter(img)
    p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    p.fillRect(0, 0, w, h, tint)
    p.end()
    ptr = img.bits()
    ptr.setsize(img.byteCount())
    layer.setPixelData(bytes(ptr), 0, 0, w, h)
    return True


def _render_style_fx_frame(ctx, proj, rim_src, preset, strength, light_angle, rim_hex, god_rays, seed):
    w, h = proj.width(), proj.height()
    fx = QImage(w, h, QImage.Format_ARGB32)
    fx.fill(Qt.transparent)
    p = QPainter(fx)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    pr = (preset or "anime_cel").lower()
    st = _clamp(float(strength), 0.1, 2.0)

    try:
        if pr in ("anime_cel", "realistic_lighting", "ghibli_painterly"):
            # Highlight Bloom
            bloom_thr = 178 if pr == "ghibli_painterly" else 190
            bloom = _fast_blur(_extract_bright_pass(proj, bloom_thr), 7.0 * st)
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_Screen)
            p.setOpacity(_clamp(0.45 * st, 0.0, 0.9))
            p.drawImage(0, 0, bloom)
            p.restore()

            # Warm 35mm Film Halation
            if pr in ("anime_cel", "realistic_lighting"):
                hal = _fast_blur(_extract_bright_pass(proj, 200, tint_rgb=(255, 72, 36)), 5.0 * st)
                p.save()
                p.setCompositionMode(QPainter.CompositionMode_Plus)
                p.setOpacity(_clamp(0.28 * st, 0.0, 0.75))
                p.drawImage(0, 0, hal)
                p.restore()

            # Atmospheric Golden / Cool Wash
            wash_col = QColor(255, 224, 170, int(22 * st)) if pr == "ghibli_painterly" else QColor(255, 232, 195, int(14 * st))
            p.fillRect(0, 0, w, h, wash_col)

        if pr == "western_tv_cutout":
            # Crisp rim separation & clean subtle highlight lift
            bloom = _fast_blur(_extract_bright_pass(proj, 215), 4.0)
            p.save()
            p.setOpacity(_clamp(0.22 * st, 0.0, 0.6))
            p.drawImage(0, 0, bloom)
            p.restore()

        if pr == "spiderverse_comic":
            # Halftone dot grid overlay + subtle chromatic RGB offset lines
            p.save()
            p.setPen(Qt.NoPen)
            dot_col = QColor(15, 20, 40, int(34 * st))
            p.setBrush(QBrush(dot_col))
            step = 10
            for yy in range(0, h, step):
                off_x = (step // 2) if ((yy // step) & 1) else 0
                for xx in range(off_x, w, step):
                    p.drawEllipse(xx, yy, 3, 3)
            # Subtle cyan/magenta comic edge shift on bright highlights
            c_shift = _extract_bright_pass(proj, 170, tint_rgb=(0, 230, 255))
            m_shift = _extract_bright_pass(proj, 170, tint_rgb=(255, 40, 140))
            p.setCompositionMode(QPainter.CompositionMode_Plus)
            p.setOpacity(_clamp(0.26 * st, 0.0, 0.65))
            p.drawImage(-3, 0, c_shift)
            p.drawImage(3, 0, m_shift)
            p.restore()

        if pr == "noir_ink":
            # Dramatic dark vignette + vertical vintage scratches
            grad = QRadialGradient(QPointF(w * 0.5, h * 0.45), max(w, h) * 0.62)
            grad.setColorAt(0.0, QColor(0, 0, 0, 0))
            grad.setColorAt(0.65, QColor(8, 10, 16, int(75 * st)))
            grad.setColorAt(1.0, QColor(0, 0, 0, int(195 * st)))
            p.fillRect(0, 0, w, h, QBrush(grad))
            rng = random.Random(seed + 55)
            p.setPen(QPen(QColor(240, 240, 240, int(45 * st)), 1))
            for _ in range(6):
                sx = rng.randint(0, w - 1)
                p.drawLine(sx, 0, sx + rng.randint(-3, 3), h)

        if pr == "retro_vhs_90s":
            # Soft CRT scanlines + warm chroma bloom
            p.setPen(QPen(QColor(0, 0, 0, int(44 * st)), 1))
            for yy in range(0, h, 3):
                p.drawLine(0, yy, w, yy)
            bloom = _fast_blur(_extract_bright_pass(proj, 180, tint_rgb=(255, 195, 150)), 8.0)
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_Screen)
            p.setOpacity(_clamp(0.35 * st, 0.0, 0.7))
            p.drawImage(2, 0, bloom)
            p.restore()

        # Volumetric God-Rays
        use_rays = god_rays if god_rays is not None else (pr in ("realistic_lighting", "ghibli_painterly"))
        if use_rays:
            rcol = ctx["parse_qcolor"](rim_hex or "#FFF0C8")
            _draw_god_rays(p, w, h, light_angle, rcol, st)

        # Directional 2D Rim Light on target character layer
        if rim_src is not None:
            rcol = ctx["parse_qcolor"](rim_hex or ("#FFE8B8" if pr != "spiderverse_comic" else "#FF3399"))
            rim_img = _build_rim_light(rim_src, light_angle, rcol, shift_px=5.5 * st, blur_r=4.0)
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_Plus)
            p.setOpacity(_clamp(0.78 * st, 0.0, 1.0))
            p.drawImage(0, 0, rim_img)
            p.restore()

        # Subtle vignette & 35mm film grain
        if pr != "western_tv_cutout":
            vig_a = int(_clamp((95 if pr == "retro_vhs_90s" else 58) * st, 0, 180))
            vg = QRadialGradient(QPointF(w * 0.5, h * 0.5), max(w, h) * 0.72)
            vg.setColorAt(0.0, QColor(0, 0, 0, 0))
            vg.setColorAt(0.72, QColor(10, 14, 24, int(vig_a * 0.3)))
            vg.setColorAt(1.0, QColor(10, 14, 24, vig_a))
            p.fillRect(0, 0, w, h, QBrush(vg))
            _draw_film_grain(p, w, h, (1.2 if pr == "noir_ink" else 0.55) * st, seed=seed)
    finally:
        p.end()

    return fx


def apply_style_preset(ctx, payload):
    """Apply a studio Satsuei look preset, optional colored line art, and directional rim light."""
    doc = ctx["get_doc"]()
    w, h = doc.width(), doc.height()
    preset = payload.get("preset", "anime_cel")
    strength = float(payload.get("strength", 1.0))
    out_name = payload.get("outLayer", "Studio_Style_FX")
    sf = payload.get("startFrame")
    ef = payload.get("endFrame")
    step = max(1, int(payload.get("step", 1)))
    light_angle = float(payload.get("lightAngle", -45.0))
    rim_color = payload.get("rimColor")
    god_rays = payload.get("godRays")

    # Optional Kyoto Animation colored line art (Nuru-sen)
    line_tinted = False
    if payload.get("lineArtLayer"):
        line_tinted = _tint_lineart_layer(
            ctx, doc, payload["lineArtLayer"],
            payload.get("lineTintColor", "#5A3832"),
            float(payload.get("lineTintStrength", 0.45)),
        )

    rim_layer = ctx["find_layer"](doc, payload["rimTargetLayer"]) if payload.get("rimTargetLayer") else None

    if sf is not None and ef is not None:
        out_layer = ctx["get_or_create_anim_layer"](doc, out_name)
        count = 0
        for f in range(int(sf), int(ef) + 1, step):
            doc.setCurrentTime(f)
            doc.refreshProjection()
            doc.waitForDone()
            proj = doc.projection(0, 0, w, h)
            rim_src = ctx["layer_to_qimage"](doc, rim_layer) if rim_layer is not None else None
            fx = _render_style_fx_frame(ctx, proj, rim_src, preset, strength, light_angle, rim_color, god_rays, seed=101 + f)
            ctx["draw_frame_image"](doc, out_layer, f, fx)
            count += 1
        return {
            "ok": True,
            "preset": preset,
            "layer": out_layer.name(),
            "framesProcessed": count,
            "lineArtTinted": line_tinted,
        }

    # Single-frame / static mode
    doc.refreshProjection()
    doc.waitForDone()
    proj = doc.projection(0, 0, w, h)
    rim_src = ctx["layer_to_qimage"](doc, rim_layer) if rim_layer is not None else None
    fx = _render_style_fx_frame(ctx, proj, rim_src, preset, strength, light_angle, rim_color, god_rays, seed=101)

    out_layer = ctx["find_layer"](doc, out_name)
    if out_layer is None or out_layer.type() != "paintlayer":
        out_layer = doc.createNode(out_name, "paintlayer")
        doc.rootNode().addChildNode(out_layer, None)
    ptr = fx.bits()
    ptr.setsize(fx.byteCount())
    out_layer.setPixelData(bytes(ptr), 0, 0, w, h)
    doc.refreshProjection()
    doc.waitForDone()

    return {
        "ok": True,
        "preset": preset,
        "layer": out_layer.name(),
        "framesProcessed": 1,
        "lineArtTinted": line_tinted,
    }
