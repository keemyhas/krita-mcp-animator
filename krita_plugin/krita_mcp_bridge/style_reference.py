"""
style_reference.py - Reference Analysis, Underlay Alignment & Visual Diff QA
for Krita 5 MCP Bridge.

Uses only PyQt5 (bundled in Krita) + Python stdlib so it works out of the box
with zero extra pip dependencies.
"""

import math
import os
import tempfile
from PyQt5.QtCore import Qt, QRect, QRectF, QPointF
from PyQt5.QtGui import QImage, QPainter, QColor, QPen, QFont


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def _rgb_dist(c1, c2):
    dr = c1[0] - c2[0]
    dg = c1[1] - c2[1]
    db = c1[2] - c2[2]
    return math.sqrt(dr * dr + dg * dg + db * db)


def _hex(rgb):
    return "#%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _luminance(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _resolve_region(img_w, img_h, region):
    if not region or len(region) != 4:
        return QRect(0, 0, img_w, img_h)
    rx, ry, rw, rh = [float(v) for v in region]
    # Support normalized 0..1 coordinates
    if 0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0 and 0.0 < rw <= 1.0 and 0.0 < rh <= 1.0:
        x = int(round(rx * img_w))
        y = int(round(ry * img_h))
        w = int(round(rw * img_w))
        h = int(round(rh * img_h))
    else:
        x, y, w, h = int(round(rx)), int(round(ry)), int(round(rw)), int(round(rh))
    x = _clamp(x, 0, max(0, img_w - 1))
    y = _clamp(y, 0, max(0, img_h - 1))
    w = _clamp(w, 1, img_w - x)
    h = _clamp(h, 1, img_h - y)
    return QRect(x, y, w, h)


def _detect_background_rgb(img):
    """Median border color of a QImage (Format_RGBA8888)."""
    w, h = img.width(), img.height()
    samples = []
    step_x = max(1, w // 24)
    step_y = max(1, h // 24)
    for x in range(0, w, step_x):
        for y in (0, min(3, h - 1), max(0, h - 4), h - 1):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                samples.append((c.red(), c.green(), c.blue()))
    for y in range(0, h, step_y):
        for x in (0, min(3, w - 1), max(0, w - 4), w - 1):
            c = img.pixelColor(x, y)
            if c.alpha() > 200:
                samples.append((c.red(), c.green(), c.blue()))
    if not samples:
        return (255, 255, 255)
    rs = sorted(s[0] for s in samples)
    gs = sorted(s[1] for s in samples)
    bs = sorted(s[2] for s in samples)
    m = len(samples) // 2
    return (rs[m], gs[m], bs[m])


def _is_subject_pixel(c, bg_rgb, bg_tol=34.0):
    if c.alpha() < 32:
        return False
    return _rgb_dist((c.red(), c.green(), c.blue()), bg_rgb) > bg_tol


def _extract_palette(img, bg_rgb, bg_tol=34.0, max_colors=10):
    """Quantize subject colors into clean studio swatches."""
    w, h = img.width(), img.height()
    buckets = {}
    total_subject = 0
    step = max(1, int(math.sqrt((w * h) / 14000.0)))
    for y in range(0, h, step):
        for x in range(0, w, step):
            c = img.pixelColor(x, y)
            if not _is_subject_pixel(c, bg_rgb, bg_tol):
                continue
            r, g, b = c.red(), c.green(), c.blue()
            total_subject += 1
            key = (r >> 4, g >> 4, b >> 4)
            entry = buckets.get(key)
            if entry is None:
                buckets[key] = [1, r, g, b]
            else:
                entry[0] += 1
                entry[1] += r
                entry[2] += g
                entry[3] += b

    if total_subject == 0:
        return []

    # Merge nearby buckets so we get distinct artistic color groups
    sorted_buckets = sorted(buckets.values(), key=lambda e: -e[0])
    merged = []
    for cnt, sr, sg, sb in sorted_buckets:
        avg = (sr / cnt, sg / cnt, sb / cnt)
        placed = False
        for m in merged:
            m_avg = (m[1] / m[0], m[2] / m[0], m[3] / m[0])
            if _rgb_dist(avg, m_avg) < 34.0:
                m[0] += cnt
                m[1] += sr
                m[2] += sg
                m[3] += sb
                placed = True
                break
        if not placed:
            merged.append([cnt, sr, sg, sb])

    merged.sort(key=lambda e: -e[0])
    top = merged[:max_colors]
    palette = []
    for cnt, sr, sg, sb in top:
        rgb = (int(round(sr / cnt)), int(round(sg / cnt)), int(round(sb / cnt)))
        lum = _luminance(rgb)
        if lum < 45:
            role = "ink_or_deep_shadow"
        elif lum < 95:
            role = "dark_tone"
        elif lum < 175:
            role = "midtone"
        else:
            role = "light_or_highlight"
        palette.append({
            "hex": _hex(rgb),
            "rgb": list(rgb),
            "role": role,
            "luminance": round(lum, 1),
            "coveragePct": round(100.0 * cnt / total_subject, 2),
        })
    return palette


def _build_subject_mask(img, bg_rgb, bg_tol=34.0):
    """Return tight subject bounds (x0, y0, x1, y1) and per-row left/right silhouette."""
    w, h = img.width(), img.height()
    row_bounds = [None] * h
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        lx = -1
        rx = -1
        for x in range(w):
            if _is_subject_pixel(img.pixelColor(x, y), bg_rgb, bg_tol):
                if lx < 0:
                    lx = x
                rx = x
        if lx >= 0:
            row_bounds[y] = (lx, rx)
            if lx < min_x:
                min_x = lx
            if rx > max_x:
                max_x = rx
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
    if max_x < 0:
        return (0, 0, w - 1, h - 1), row_bounds
    return (min_x, min_y, max_x, max_y), row_bounds


def _rdp_simplify(pts, eps):
    if len(pts) <= 2:
        return pts
    ax, ay = pts[0]
    bx, by = pts[-1]
    dx, dy = bx - ax, by - ay
    denom = math.hypot(dx, dy)
    max_d = -1.0
    idx = 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        if denom < 1e-6:
            d = math.hypot(px - ax, py - ay)
        else:
            d = abs(dy * px - dx * py + bx * ay - by * ax) / denom
        if d > max_d:
            max_d = d
            idx = i
    if max_d > eps:
        left = _rdp_simplify(pts[: idx + 1], eps)
        right = _rdp_simplify(pts[idx:], eps)
        return left[:-1] + right
    return [pts[0], pts[-1]]


def analyze_reference(doc, payload, write_qimage_to_layer_fn=None):
    """Analyze a reference image for exact proportions, palette, silhouette contours,
    and optionally import it as a semi-transparent locked underlay layer in Krita."""
    image_path = payload.get("imagePath") or payload.get("path")
    if not image_path or not os.path.exists(image_path):
        raise RuntimeError("Reference image not found: %s" % image_path)

    src = QImage(image_path).convertToFormat(QImage.Format_RGBA8888)
    if src.isNull():
        raise RuntimeError("Failed to load reference image: %s" % image_path)

    crop_rect = _resolve_region(src.width(), src.height(), payload.get("region"))
    cropped = src.copy(crop_rect)

    # Work at a fast analysis resolution (max 360px) while mapping back cleanly
    work_scale = min(1.0, 360.0 / float(max(cropped.width(), cropped.height(), 1)))
    work_w = max(16, int(round(cropped.width() * work_scale)))
    work_h = max(16, int(round(cropped.height() * work_scale)))
    work = cropped.scaled(work_w, work_h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    bg_tol = float(payload.get("bgTolerance", 36.0))
    bg_rgb = _detect_background_rgb(work)
    (sx0, sy0, sx1, sy1), row_bounds = _build_subject_mask(work, bg_rgb, bg_tol)
    sw = max(1, sx1 - sx0 + 1)
    sh = max(1, sy1 - sy0 + 1)

    # Map subject bounds to cropped pixel space
    inv = 1.0 / work_scale
    subj_crop_x = int(round(sx0 * inv))
    subj_crop_y = int(round(sy0 * inv))
    subj_crop_w = int(round(sw * inv))
    subj_crop_h = int(round(sh * inv))

    # Optional targetRect on Krita canvas for 1:1 coordinate projection
    target_rect = payload.get("targetRect")
    if target_rect and len(target_rect) == 4:
        tx, ty, tw, th = [float(v) for v in target_rect]
        # Preserve aspect ratio of subject inside targetRect, centered horizontally & bottom-aligned
        scale_fit = min(tw / float(sw), th / float(sh))
        fit_w = sw * scale_fit
        fit_h = sh * scale_fit
        off_x = tx + (tw - fit_w) * 0.5
        off_y = ty + (th - fit_h) * 0.5
    else:
        scale_fit = inv
        fit_w = subj_crop_w
        fit_h = subj_crop_h
        off_x = float(subj_crop_x)
        off_y = float(subj_crop_y)

    def to_target(wx, wy):
        return (
            round(off_x + (wx - sx0) * scale_fit, 1),
            round(off_y + (wy - sy0) * scale_fit, 1),
        )

    # 20-slice anatomical width profile (every 5% of character height)
    slices = []
    left_contour = []
    right_contour = []
    for i in range(21):
        pct = i * 5
        wy = _clamp(int(round(sy0 + (sh - 1) * (pct / 100.0))), 0, work_h - 1)
        rb = row_bounds[wy]
        if rb is None:
            continue
        lx, rx = rb
        tlx, ty_c = to_target(lx, wy)
        trx, _ = to_target(rx, wy)
        left_contour.append((tlx, ty_c))
        right_contour.append((trx, ty_c))
        slices.append({
            "yPct": pct,
            "y": ty_c,
            "leftX": tlx,
            "rightX": trx,
            "centerX": round((tlx + trx) * 0.5, 1),
            "width": round(trx - tlx, 1),
            "widthRatio": round((rx - lx + 1) / float(sw), 3),
        })

    # Simplified left + right outer silhouette polylines in target canvas coords
    simp_eps = float(payload.get("simplifyEpsilon", 2.5))
    left_simp = _rdp_simplify(left_contour, simp_eps)
    right_simp = _rdp_simplify(right_contour, simp_eps)
    silhouette_loop = [[p[0], p[1]] for p in left_simp] + [[p[0], p[1]] for p in reversed(right_simp)]

    max_colors = int(payload.get("maxColors", 10))
    palette = _extract_palette(work, bg_rgb, bg_tol, max_colors=max_colors)

    underlay_layer = None
    if payload.get("importUnderlay") and doc is not None and write_qimage_to_layer_fn is not None:
        layer_name = str(payload.get("underlayLayerName", "00_Reference_Underlay"))
        opacity = int(_clamp(float(payload.get("underlayOpacity", 90)), 0, 255))
        subject_crop_img = cropped.copy(QRect(subj_crop_x, subj_crop_y, subj_crop_w, subj_crop_h))
        canvas_img = QImage(doc.width(), doc.height(), QImage.Format_RGBA8888)
        canvas_img.fill(QColor(0, 0, 0, 0))
        p = QPainter(canvas_img)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(off_x, off_y, fit_w, fit_h), subject_crop_img)
        p.end()
        layer = write_qimage_to_layer_fn(doc, layer_name, canvas_img)
        layer.setOpacity(opacity)
        doc.refreshProjection()
        doc.waitForDone()
        underlay_layer = layer.name()

    return {
        "sourceSize": {"width": src.width(), "height": src.height()},
        "cropRect": {"x": crop_rect.x(), "y": crop_rect.y(), "w": crop_rect.width(), "h": crop_rect.height()},
        "backgroundColor": _hex(bg_rgb),
        "subjectBoundsInCrop": {"x": subj_crop_x, "y": subj_crop_y, "w": subj_crop_w, "h": subj_crop_h},
        "projectedTargetBounds": {"x": round(off_x, 1), "y": round(off_y, 1), "w": round(fit_w, 1), "h": round(fit_h, 1)},
        "palette": palette,
        "widthProfile": slices,
        "silhouetteContour": silhouette_loop,
        "underlayLayer": underlay_layer,
    }


def _extract_cropped_subject_image(img, bg_tol=36.0):
    bg_rgb = _detect_background_rgb(img)
    (sx0, sy0, sx1, sy1), _ = _build_subject_mask(img, bg_rgb, bg_tol)
    w = max(1, sx1 - sx0 + 1)
    h = max(1, sy1 - sy0 + 1)
    return img.copy(QRect(sx0, sy0, w, h)), bg_rgb


def compare_reference(doc, payload, layer_to_qimage_fn=None):
    """Create a 3-panel Studio QA Comparison PNG ([Reference | 50% Ghost Overlay | Krita Drawing])
    plus silhouette IoU & color similarity metrics."""
    ref_path = payload.get("referencePath") or payload.get("imagePath")
    if not ref_path or not os.path.exists(ref_path):
        raise RuntimeError("Reference image not found: %s" % ref_path)
    if doc is None:
        raise RuntimeError("No active Krita document to compare.")

    ref_src = QImage(ref_path).convertToFormat(QImage.Format_RGBA8888)
    ref_rect = _resolve_region(ref_src.width(), ref_src.height(), payload.get("refRegion"))
    ref_crop = ref_src.copy(ref_rect)

    # Grab active canvas or specific layer
    layer_name = payload.get("layerName")
    if layer_name and layer_to_qimage_fn is not None:
        canvas_full = layer_to_qimage_fn(doc, layer_name)
    else:
        w, h = doc.width(), doc.height()
        raw = doc.pixelData(0, 0, w, h)
        canvas_full = QImage(bytes(raw), w, h, w * 4, QImage.Format_ARGB32).convertToFormat(QImage.Format_RGBA8888)

    canvas_rect = _resolve_region(canvas_full.width(), canvas_full.height(), payload.get("canvasRegion"))
    canvas_crop = canvas_full.copy(canvas_rect)

    bg_tol = float(payload.get("bgTolerance", 36.0))
    ref_subj, ref_bg = _extract_cropped_subject_image(ref_crop, bg_tol)
    draw_subj, draw_bg = _extract_cropped_subject_image(canvas_crop, bg_tol)

    # Normalize both subjects into a shared 420x560 comparison panel
    panel_w = int(payload.get("panelWidth", 420))
    panel_h = int(payload.get("panelHeight", 560))
    pad = 16

    def fit_into_panel(img, bg_color=QColor(250, 247, 240, 255)):
        panel = QImage(panel_w, panel_h, QImage.Format_RGBA8888)
        panel.fill(bg_color)
        scale = min((panel_w - pad * 2) / float(max(1, img.width())), (panel_h - pad * 2) / float(max(1, img.height())))
        dw = img.width() * scale
        dh = img.height() * scale
        dx = (panel_w - dw) * 0.5
        dy = (panel_h - dh) * 0.5
        p = QPainter(panel)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(dx, dy, dw, dh), img)
        p.end()
        return panel

    ref_panel = fit_into_panel(ref_subj)
    draw_panel = fit_into_panel(draw_subj)

    # Compute Silhouette IoU & Color Delta on downsampled 140x186 grid
    mw, mh = 140, 186
    rm = ref_panel.scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    dm = draw_panel.scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    inter = 0
    union = 0
    rgb_sum = 0.0
    for y in range(mh):
        for x in range(mw):
            rc = rm.pixelColor(x, y)
            dc = dm.pixelColor(x, y)
            r_in = _is_subject_pixel(rc, ref_bg, bg_tol) and _rgb_dist((rc.red(), rc.green(), rc.blue()), (250, 247, 240)) > 22
            d_in = _is_subject_pixel(dc, draw_bg, bg_tol) and _rgb_dist((dc.red(), dc.green(), dc.blue()), (250, 247, 240)) > 22
            if r_in or d_in:
                union += 1
            if r_in and d_in:
                inter += 1
                rgb_sum += _rgb_dist((rc.red(), rc.green(), rc.blue()), (dc.red(), dc.green(), dc.blue()))

    iou = (inter / float(union)) if union > 0 else 0.0
    mean_rgb_delta = (rgb_sum / float(inter)) if inter > 0 else 255.0
    color_sim = max(0.0, 1.0 - (mean_rgb_delta / 255.0))

    # Build 3-panel Studio QA Comparison Sheet
    header_h = 36
    out_w = panel_w * 3 + 16
    out_h = panel_h + header_h + 8
    sheet = QImage(out_w, out_h, QImage.Format_RGBA8888)
    sheet.fill(QColor(28, 28, 32, 255))

    p = QPainter(sheet)
    p.setRenderHint(QPainter.Antialiasing, True)
    # Panel 1: Reference
    p.drawImage(4, header_h, ref_panel)
    # Panel 2: 50% Ghost Overlay
    p.drawImage(panel_w + 8, header_h, ref_panel)
    p.setOpacity(0.50)
    p.drawImage(panel_w + 8, header_h, draw_panel)
    p.setOpacity(1.0)
    # Panel 3: Krita Drawing
    p.drawImage(panel_w * 2 + 12, header_h, draw_panel)

    # Labels
    p.setPen(QPen(QColor(245, 245, 245)))
    font = QFont("Arial", 12, QFont.Bold)
    p.setFont(font)
    p.drawText(12, 24, "1. REFERENCE")
    p.drawText(panel_w + 16, 24, "2. 50%% OVERLAY (IoU: %.1f%%)" % (iou * 100.0))
    p.drawText(panel_w * 2 + 20, 24, "3. KRITA DRAWING (Color: %.1f%%)" % (color_sim * 100.0))
    p.end()

    out_path = payload.get("outputPath")
    if not out_path:
        fd, out_path = tempfile.mkstemp(prefix="krita_compare_", suffix=".png")
        os.close(fd)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    sheet.save(out_path, "PNG")

    verdict = "EXCELLENT_MATCH" if iou >= 0.84 else ("GOOD_MATCH" if iou >= 0.72 else "NEEDS_PROPORTION_ADJUSTMENT")
    return {
        "path": out_path,
        "width": out_w,
        "height": out_h,
        "metrics": {
            "silhouetteIoU": round(iou, 4),
            "colorSimilarity": round(color_sim, 4),
            "meanDeltaRGB": round(mean_rgb_delta, 2),
            "verdict": verdict,
        },
    }
