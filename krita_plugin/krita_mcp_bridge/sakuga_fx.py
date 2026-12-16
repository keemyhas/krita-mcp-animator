import math
import random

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
    QRadialGradient,
)


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _ease_out(t):
    t = _clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) * (1.0 - t)


def _ease_in(t):
    t = _clamp(t, 0.0, 1.0)
    return t * t


def _lerp(a, b, t):
    return a + (b - a) * t


def _with_alpha(color, alpha):
    c = QColor(color)
    c.setAlpha(int(_clamp(alpha, 0, 255)))
    return c


def _default_palette(effect):
    if effect == "lava_wave":
        return "#B81D13", "#FF6B00", "#FFF3B0"
    if effect == "water_whip":
        return "#2EC4B6", "#00B4D8", "#FFFFFF"
    if effect == "combustion_ring":
        return "#FF3B00", "#FFB300", "#FFF8D6"
    if effect == "fireball_barrage":
        return "#C1121F", "#FF7B00", "#FFF1A8"
    if effect == "speed_lines":
        return "#FFFFFF", "#9BE7FF", "#FFFFFF"
    return "#B81D13", "#FF6B00", "#FFF3B0"


def _draw_lava_wave(painter, w, h, u, intensity, count, seed, primary, secondary, core):
    rng = random.Random(seed)
    base_y = h * 0.62
    surge = math.sin(u * math.pi * 2.0) * h * 0.04
    layers = [
        (primary, 0.0, 0.30, 0.55),
        (secondary, 0.06, 0.22, 0.75),
        (core, 0.12, 0.14, 0.95),
    ]
    for idx, (col, y_off, amp_frac, alpha_frac) in enumerate(layers):
        path = QPainterPath()
        top = base_y + y_off * h + surge * (1.0 + idx * 0.4)
        path.moveTo(0, h)
        path.lineTo(0, top)
        segs = 6
        seg_w = w / segs
        for i in range(segs):
            x0 = i * seg_w
            x1 = (i + 1) * seg_w
            phase = u * math.pi * 2.0 + i * 1.3 + idx * 0.7
            amp = h * amp_frac * (0.6 + 0.4 * math.sin(phase))
            c1x = x0 + seg_w * 0.33
            c1y = top - amp * (0.8 + 0.4 * math.sin(phase + 0.5))
            c2x = x0 + seg_w * 0.66
            c2y = top + amp * (0.5 + 0.3 * math.cos(phase))
            path.cubicTo(c1x, c1y, c2x, c2y, x1, top + amp * 0.2 * math.sin(phase * 1.7))
        path.lineTo(w, h)
        path.closeSubpath()
        grad = QLinearGradient(0, top - h * 0.15, 0, h)
        c_top = _with_alpha(col, 255 * alpha_frac * intensity)
        c_bot = _with_alpha(col, 255 * alpha_frac * 0.35 * intensity)
        grad.setColorAt(0.0, c_top)
        grad.setColorAt(1.0, c_bot)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawPath(path)

    bloom_cx = w * (0.3 + 0.4 * u)
    bloom_cy = base_y - h * 0.05
    bloom_r = h * 0.35 * (0.8 + 0.2 * math.sin(u * math.pi * 3.0))
    bloom = QRadialGradient(QPointF(bloom_cx, bloom_cy), bloom_r)
    bloom.setColorAt(0.0, _with_alpha(core, 180 * intensity))
    bloom.setColorAt(0.4, _with_alpha(secondary, 90 * intensity))
    bloom.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.setBrush(QBrush(bloom))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(QPointF(bloom_cx, bloom_cy), bloom_r, bloom_r * 0.7)

    ember_count = max(6, count)
    for i in range(ember_count):
        ex = rng.uniform(0, w)
        ey_base = rng.uniform(base_y, h)
        speed = rng.uniform(0.4, 1.2)
        ey = ey_base - ((u * speed * h * 0.6) % (h * 0.5))
        er = rng.uniform(1.5, 4.0) * intensity
        alpha = int(220 * (1.0 - (ey_base - ey) / (h * 0.5)))
        painter.setBrush(QBrush(_with_alpha(core, max(0, alpha))))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(ex, ey), er, er)


def _draw_water_whip(painter, w, h, u, intensity, count, seed, origin, target, primary, secondary, core):
    rng = random.Random(seed)
    ox, oy = origin
    tx, ty = target
    dx, dy = tx - ox, ty - oy
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length

    def whip_point(t):
        base_x = _lerp(ox, tx, t)
        base_y = _lerp(oy, ty, t)
        wave = math.sin(t * math.pi * 3.0 - u * math.pi * 4.0) * length * 0.12 * (1.0 - t * 0.5)
        return base_x + nx * wave, base_y + ny * wave

    def build_ribbon(width_scale, color, alpha):
        path = QPainterPath()
        steps = 24
        left_pts = []
        right_pts = []
        for i in range(steps + 1):
            t = i / steps
            px, py = whip_point(t)
            taper = math.sin(t * math.pi) ** 0.6
            half_w = length * 0.06 * width_scale * taper * intensity
            left_pts.append((px + nx * half_w, py + ny * half_w))
            right_pts.append((px - nx * half_w, py - ny * half_w))
        path.moveTo(*left_pts[0])
        for p in left_pts[1:]:
            path.lineTo(*p)
        for p in reversed(right_pts):
            path.lineTo(*p)
        path.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(_with_alpha(color, alpha)))
        painter.drawPath(path)

    build_ribbon(1.4, primary, 140 * intensity)
    build_ribbon(1.0, secondary, 200 * intensity)
    build_ribbon(0.35, core, 240 * intensity)

    droplet_count = max(8, count)
    for i in range(droplet_count):
        t = rng.uniform(0.1, 1.0)
        px, py = whip_point(t)
        spread = rng.uniform(-1.0, 1.0) * length * 0.08
        px += nx * spread
        py += ny * spread
        r = rng.uniform(2.0, 5.0) * intensity
        painter.setBrush(QBrush(_with_alpha(secondary, 200)))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(px, py), r, r)


def _draw_combustion_ring(painter, w, h, u, intensity, count, seed, origin, primary, secondary, core):
    ox, oy = origin
    max_r = math.hypot(w, h) * 0.55
    ring_count = 3
    for i in range(ring_count):
        stagger = i * 0.12
        local_u = _clamp((u - stagger) / (1.0 - stagger), 0.0, 1.0)
        if local_u <= 0.0:
            continue
        radius = max_r * _ease_out(local_u) * (0.85 + 0.15 * i)
        alpha = int(255 * (1.0 - local_u) * intensity)
        if alpha <= 0:
            continue
        col = primary if i == 0 else secondary if i == 1 else core
        pen = QPen(_with_alpha(col, alpha))
        pen.setWidthF(max(1.0, 14.0 * (1.0 - local_u) * intensity))
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        path = QPainterPath()
        segs = 48
        for s in range(segs + 1):
            ang = (s / segs) * math.pi * 2.0
            jitter = 1.0 + 0.08 * math.sin(ang * 7.0 + i * 1.7 + u * 6.0)
            r = radius * jitter
            px = ox + math.cos(ang) * r
            py = oy + math.sin(ang) * r
            if s == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        painter.drawPath(path)

    if u < 0.25:
        flash = 1.0 - (u / 0.25)
        r = max_r * 0.35 * flash
        grad = QRadialGradient(QPointF(ox, oy), r)
        grad.setColorAt(0.0, _with_alpha(core, 255 * flash * intensity))
        grad.setColorAt(0.5, _with_alpha(secondary, 160 * flash * intensity))
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QPointF(ox, oy), r, r)

    haze = (1.0 - u) * 0.5
    if haze > 0.01:
        r = max_r * 0.6
        grad = QRadialGradient(QPointF(ox, oy), r)
        grad.setColorAt(0.0, _with_alpha(primary, 90 * haze * intensity))
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QPointF(ox, oy), r, r)


def _draw_fireball_barrage(painter, w, h, u, intensity, count, seed, origin, primary, secondary, core):
    rng = random.Random(seed)
    ox, oy = origin
    max_dist = math.hypot(w, h) * 0.75
    n = max(1, count)
    for i in range(n):
        ang = (i / n) * math.pi * 2.0 + rng.uniform(-0.15, 0.15)
        speed = 0.7 + rng.uniform(0.0, 0.6)
        prog = _clamp((u ** 2.2) * speed, 0.0, 1.0)
        dist = max_dist * prog
        px = ox + math.cos(ang) * dist
        py = oy + math.sin(ang) * dist
        scale = 0.4 + prog * 1.6
        radius = 18.0 * scale * intensity

        tail_len = radius * 3.5
        tx = px - math.cos(ang) * tail_len
        ty = py - math.sin(ang) * tail_len
        grad = QLinearGradient(QPointF(px, py), QPointF(tx, ty))
        grad.setColorAt(0.0, _with_alpha(core, 220 * intensity))
        grad.setColorAt(0.4, _with_alpha(secondary, 160 * intensity))
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawEllipse(QPointF((px + tx) * 0.5, (py + ty) * 0.5), tail_len * 0.5, radius * 0.8)

        painter.setBrush(QBrush(_with_alpha(primary, 230 * intensity)))
        painter.drawEllipse(QPointF(px, py), radius, radius)
        painter.setBrush(QBrush(_with_alpha(secondary, 240 * intensity)))
        painter.drawEllipse(QPointF(px, py), radius * 0.7, radius * 0.7)
        painter.setBrush(QBrush(_with_alpha(core, 255 * intensity)))
        painter.drawEllipse(QPointF(px, py), radius * 0.35, radius * 0.35)

    line_count = max(4, n // 2)
    for i in range(line_count):
        ang = (i / line_count) * math.pi * 2.0 + u * 0.5
        r0 = max_dist * 0.3
        r1 = max_dist * 0.9
        x0 = ox + math.cos(ang) * r0
        y0 = oy + math.sin(ang) * r0
        x1 = ox + math.cos(ang) * r1
        y1 = oy + math.sin(ang) * r1
        pen = QPen(_with_alpha(core, 90 * intensity))
        pen.setWidthF(1.5)
        painter.setPen(pen)
        painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))


def _draw_speed_lines(painter, w, h, u, intensity, count, seed, origin, target, primary, secondary, core):
    rng = random.Random(seed + int(u * 1000))
    ox, oy = origin
    cx, cy = w * 0.5, h * 0.5
    max_r = math.hypot(w, h) * 0.75
    n = max(8, count * 4)
    for i in range(n):
        ang = (i / n) * math.pi * 2.0 + rng.uniform(-0.05, 0.05)
        inner = max_r * rng.uniform(0.35, 0.55)
        outer = max_r * rng.uniform(0.85, 1.05)
        half_w = rng.uniform(0.008, 0.02) * max_r
        ca, sa = math.cos(ang), math.sin(ang)
        p_in = QPointF(ox + ca * inner, oy + sa * inner)
        p_out1 = QPointF(ox + ca * outer - sa * half_w, oy + sa * outer + ca * half_w)
        p_out2 = QPointF(ox + ca * outer + sa * half_w, oy + sa * outer - ca * half_w)
        poly = QPolygonF([p_in, p_out1, p_out2])
        col = primary if i % 3 == 0 else secondary if i % 3 == 1 else core
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(_with_alpha(col, 200 * intensity)))
        painter.drawPolygon(poly)

    tx, ty = target
    dx, dy = tx - ox, ty - oy
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    smear_len = length * (0.6 + 0.4 * math.sin(u * math.pi))
    path = QPainterPath()
    path.moveTo(ox, oy)
    path.quadTo(
        ox + dx * 0.5 + nx * length * 0.15,
        oy + dy * 0.5 + ny * length * 0.15,
        ox + dx * (smear_len / length),
        oy + dy * (smear_len / length),
    )
    pen = QPen(_with_alpha(core, 180 * intensity))
    pen.setWidthF(6.0 * intensity)
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)


def animate_sakuga_fx(ctx, payload):
    doc = ctx["get_active_doc"]()
    if doc is None:
        raise RuntimeError("No active document")

    w, h = doc.width(), doc.height()
    layer_name = str(payload.get("layerName") or "Sakuga_FX")
    start_frame = int(payload.get("startFrame", 0))
    end_frame = int(payload.get("endFrame", 48))
    step = max(1, int(payload.get("step", 1)))
    effect = str(payload.get("effect") or "lava_wave").lower()
    origin = payload.get("origin") or [w * 0.5, h * 0.5]
    target = payload.get("target") or [w * 0.85, h * 0.5]
    ox, oy = float(origin[0]), float(origin[1])
    tx, ty = float(target[0]), float(target[1])
    intensity = max(0.1, min(2.0, float(payload.get("intensity", 1.0))))
    count = max(1, int(payload.get("count", 12)))
    seed = int(payload.get("seed", 42))

    defaults = {
        "lava_wave": ("#B81D13", "#FF6B00", "#FFF3B0"),
        "water_whip": ("#0077B6", "#00B4D8", "#E0FBFC"),
        "combustion_ring": ("#FF5400", "#FFBD00", "#FFF8D6"),
        "fireball_barrage": ("#D00000", "#FF7B00", "#FFF3B0"),
        "speed_lines": ("#FFFFFF", "#90E0EF", "#FFF8D6"),
    }
    dp, ds, dc = defaults.get(effect, defaults["lava_wave"])
    parse_qcolor = ctx["parse_qcolor"]
    primary = parse_qcolor(payload.get("primaryColor") or dp)
    secondary = parse_qcolor(payload.get("secondaryColor") or ds)
    core = parse_qcolor(payload.get("coreColor") or dc)

    dispatch = {
        "lava_wave": _draw_lava_wave,
        "water_whip": _draw_water_whip,
        "combustion_ring": _draw_combustion_ring,
        "fireball_barrage": _draw_fireball_barrage,
        "speed_lines": _draw_speed_lines,
    }
    fn = dispatch.get(effect)
    if fn is None:
        raise RuntimeError(
            "Unknown sakuga effect '%s'. Expected one of: %s"
            % (effect, ", ".join(sorted(dispatch.keys())))
        )

    layer = ctx["get_or_create_anim_layer"](doc, layer_name)
    frames_drawn = []
    span = max(1, end_frame - start_frame)
    for f in range(start_frame, end_frame + 1, step):
        u = float(f - start_frame) / float(span)
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(QColor(0, 0, 0, 0))
        painter = QPainter(img)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if effect in ("water_whip", "speed_lines"):
            fn(painter, w, h, u, intensity, count, seed, (ox, oy), (tx, ty), primary, secondary, core)
        elif effect == "lava_wave":
            fn(painter, w, h, u, intensity, count, seed, primary, secondary, core)
        else:
            fn(painter, w, h, u, intensity, count, seed, (ox, oy), primary, secondary, core)
        painter.end()
        ctx["draw_frame_image"](doc, layer, f, img, clear=True)
        frames_drawn.append(f)

    doc.refreshProjection()
    doc.waitForDone()
    return {
        "ok": True,
        "layer": layer_name,
        "effect": effect,
        "framesDrawn": frames_drawn,
        "count": len(frames_drawn),
    }
