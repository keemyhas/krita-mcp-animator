"""
style_reference.py - Reference Analysis, Underlay Alignment & Visual Diff QA
for Krita 5 MCP Bridge.

Uses only PyQt5 (bundled in Krita) + Python stdlib so it works out of the box
with zero extra pip dependencies.
"""

import hashlib
import json
import math
import os
import tempfile
from collections import deque
from datetime import datetime, timezone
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


def _sha256_file(path):
    h = hashlib.sha256()
    with open(str(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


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


def _extract_cropped_subject_image(img, bg_tol=28.0):
    bg_rgb = _detect_background_rgb(img)
    buf, w, h = _qimage_to_rgba_bytes(img)
    subj_alpha = _border_flood_subject_mask(buf, w, h, bg_rgb, bg_tol)
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        ro = y * w
        for x in range(w):
            i = ro + x
            if subj_alpha[i]:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
            else:
                buf[i * 4 + 3] = 0
    if max_x < 0:
        return img, bg_rgb
    cleaned = _rgba_bytes_to_qimage(buf, w, h)
    return cleaned.copy(QRect(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)), bg_rgb


def _compute_panel_metrics(ref_panel, draw_panel, ref_bg, draw_bg, bg_tol):
    """Compute silhouette IoU, color similarity, and +/-2px Ink Edge Overlap F1."""
    mw, mh = 180, 240
    rm = ref_panel.scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBA8888)
    dm = draw_panel.scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBA8888)

    r_blur = rm.scaled(max(8, mw // 4), max(8, mh // 4), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    d_blur = dm.scaled(max(8, mw // 4), max(8, mh // 4), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    inter = 0
    union = 0
    rgb_sum = 0.0
    r_edges = set()
    d_edges = set()

    for y in range(mh):
        for x in range(mw):
            rc = rm.pixelColor(x, y)
            dc = dm.pixelColor(x, y)
            rc_t = (rc.red(), rc.green(), rc.blue())
            dc_t = (dc.red(), dc.green(), dc.blue())
            r_in = rc.alpha() > 32
            d_in = dc.alpha() > 32
            if r_in or d_in:
                union += 1
            if r_in and d_in:
                inter += 1
                rgb_sum += _rgb_dist(rc_t, dc_t)

            if r_in:
                rb = r_blur.pixelColor(x, y)
                r_lum = _luminance(rc_t)
                rb_lum = _luminance((rb.red(), rb.green(), rb.blue()))
                if (rb_lum - r_lum) > 22.0 and r_lum < 130.0:
                    r_edges.add((x, y))
            if d_in:
                db = d_blur.pixelColor(x, y)
                d_lum = _luminance(dc_t)
                db_lum = _luminance((db.red(), db.green(), db.blue()))
                if (db_lum - d_lum) > 22.0 and d_lum < 130.0:
                    d_edges.add((x, y))

    iou = (inter / float(union)) if union > 0 else 0.0
    mean_rgb_delta = (rgb_sum / float(inter)) if inter > 0 else 255.0
    color_sim = max(0.0, 1.0 - (mean_rgb_delta / 255.0))

    # Ink Edge F1 within +/- 2px tolerance
    if r_edges and d_edges:
        def dilate(edge_set):
            out = set()
            for ex, ey in edge_set:
                for dy in (-2, -1, 0, 1, 2):
                    for dx in (-2, -1, 0, 1, 2):
                        out.add((ex + dx, ey + dy))
            return out
        d_dil = dilate(d_edges)
        r_dil = dilate(r_edges)
        recall = sum(1 for p in r_edges if p in d_dil) / float(len(r_edges))
        prec = sum(1 for p in d_edges if p in r_dil) / float(len(d_edges))
        ink_f1 = (2.0 * prec * recall / (prec + recall)) if (prec + recall) > 0 else 0.0
    else:
        ink_f1 = 0.0

    return iou, color_sim, mean_rgb_delta, ink_f1


def compare_reference(doc, payload, layer_to_qimage_fn=None):
    """Create a 3-panel Studio QA Comparison PNG ([Reference | 50% Ghost Overlay | Krita Drawing])
    plus silhouette IoU, Ink Edge F1, color similarity, and optional zoomed subRegions."""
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

    panel_w = int(payload.get("panelWidth", 420))
    panel_h = int(payload.get("panelHeight", 560))
    pad = 16

    def fit_into_panel(img, pw, ph, bg_color=QColor(0, 0, 0, 0)):
        panel = QImage(pw, ph, QImage.Format_RGBA8888)
        panel.fill(bg_color)
        scale = min((pw - pad * 2) / float(max(1, img.width())), (ph - pad * 2) / float(max(1, img.height())))
        dw = img.width() * scale
        dh = img.height() * scale
        dx = (pw - dw) * 0.5
        dy = (ph - dh) * 0.5
        p = QPainter(panel)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(dx, dy, dw, dh), img)
        p.end()
        return panel

    rows = []
    # Main full-subject comparison row
    ref_panel = fit_into_panel(ref_subj, panel_w, panel_h)
    draw_panel = fit_into_panel(draw_subj, panel_w, panel_h)
    iou, color_sim, mean_rgb_delta, ink_f1 = _compute_panel_metrics(ref_panel, draw_panel, ref_bg, draw_bg, bg_tol)
    rows.append(("FULL", panel_h, ref_panel, draw_panel, iou, color_sim, mean_rgb_delta, ink_f1))

    # Optional zoomed sub-regions (e.g. face, hands)
    sub_results = {}
    for sub in payload.get("subRegions") or []:
        sname = str(sub.get("name", "crop"))
        srect = sub.get("rect")
        if not srect or len(srect) != 4:
            continue
        r_sub_rect = _resolve_region(ref_subj.width(), ref_subj.height(), srect)
        d_sub_rect = _resolve_region(draw_subj.width(), draw_subj.height(), srect)
        r_sub = ref_subj.copy(r_sub_rect)
        d_sub = draw_subj.copy(d_sub_rect)
        sub_h = max(220, int(panel_h * 0.55))
        rp = fit_into_panel(r_sub, panel_w, sub_h)
        dp = fit_into_panel(d_sub, panel_w, sub_h)
        s_iou, s_csim, s_delta, s_f1 = _compute_panel_metrics(rp, dp, ref_bg, draw_bg, bg_tol)
        rows.append((sname.upper(), sub_h, rp, dp, s_iou, s_csim, s_delta, s_f1))
        sub_results[sname] = {
            "silhouetteIoU": round(s_iou, 4),
            "inkEdgeF1": round(s_f1, 4),
            "colorSimilarity": round(s_csim, 4),
        }

    # Build multi-row 3-panel Studio QA Comparison Sheet
    header_h = 34
    out_w = panel_w * 3 + 16
    out_h = sum(r[1] + header_h + 6 for r in rows) + 6
    sheet = QImage(out_w, out_h, QImage.Format_RGBA8888)
    sheet.fill(QColor(28, 28, 32, 255))

    p = QPainter(sheet)
    p.setRenderHint(QPainter.Antialiasing, True)
    font = QFont("Arial", 11, QFont.Bold)
    p.setFont(font)
    cur_y = 0
    for tag, rh, rp, dp, r_iou, r_csim, _, r_f1 in rows:
        p.setPen(QPen(QColor(245, 245, 245)))
        p.drawText(12, cur_y + 23, "1. %s REF" % tag)
        p.drawText(panel_w + 16, cur_y + 23, "2. OVERLAY (IoU %.1f%% | Ink F1 %.1f%%)" % (r_iou * 100.0, r_f1 * 100.0))
        p.drawText(panel_w * 2 + 20, cur_y + 23, "3. KRITA (Color %.1f%%)" % (r_csim * 100.0))

        img_y = cur_y + header_h
        p.fillRect(4, img_y, panel_w, rh, QColor(250, 247, 240, 255))
        p.drawImage(4, img_y, rp)
        p.fillRect(panel_w + 8, img_y, panel_w, rh, QColor(250, 247, 240, 255))
        p.drawImage(panel_w + 8, img_y, rp)
        p.setOpacity(0.50)
        p.drawImage(panel_w + 8, img_y, dp)
        p.setOpacity(1.0)
        p.fillRect(panel_w * 2 + 12, img_y, panel_w, rh, QColor(250, 247, 240, 255))
        p.drawImage(panel_w * 2 + 12, img_y, dp)
        cur_y += header_h + rh + 6
    p.end()

    out_path = payload.get("outputPath")
    if not out_path:
        fd, out_path = tempfile.mkstemp(prefix="krita_compare_", suffix=".png")
        os.close(fd)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    sheet.save(out_path, "PNG")

    verdict = "EXCELLENT_MATCH" if (iou >= 0.88 and ink_f1 >= 0.88) else ("GOOD_MATCH" if iou >= 0.72 else "NEEDS_PROPORTION_ADJUSTMENT")
    out = {
        "path": out_path,
        "width": out_w,
        "height": out_h,
        "metrics": {
            "silhouetteIoU": round(iou, 4),
            "inkEdgeF1": round(ink_f1, 4),
            "colorSimilarity": round(color_sim, 4),
            "meanDeltaRGB": round(mean_rgb_delta, 2),
            "verdict": verdict,
        },
    }
    if sub_results:
        out["subRegions"] = sub_results

    # Locked 1:1 gate (S1): evaluate thresholds and persist QA into the asset
    # manifest when manifestPath is supplied. Gate is re-evaluated from stored
    # metrics by validate/render, so this file is the lock record.
    gate_thresholds = {
        "minInkF1": float(payload.get("minInkF1", 0.90)),
        "minIoU": float(payload.get("minIoU", 0.92)),
    }
    gate_passed = iou >= gate_thresholds["minIoU"] and ink_f1 >= gate_thresholds["minInkF1"]
    for _metrics in sub_results.values():
        if _metrics.get("inkEdgeF1", 0) < gate_thresholds["minInkF1"]:
            gate_passed = False
        if _metrics.get("silhouetteIoU", 0) < gate_thresholds["minIoU"]:
            gate_passed = False
    out["referenceGate"] = {"passed": bool(gate_passed), "thresholds": gate_thresholds}

    manifest_path = payload.get("manifestPath")
    if manifest_path:
        manifest = {}
        if os.path.isfile(str(manifest_path)):
            try:
                with open(str(manifest_path), "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    manifest = loaded
            except Exception:
                manifest = {}
        manifest.update({
            "version": 1,
            "locked": True,
            "referencePath": ref_path,
            "referenceSha256": _sha256_file(ref_path),
            "thresholds": gate_thresholds,
            "qa": {
                "silhouetteIoU": round(iou, 4),
                "inkEdgeF1": round(ink_f1, 4),
                "colorSimilarity": round(color_sim, 4),
                "meanDeltaRGB": round(mean_rgb_delta, 2),
                "subRegions": sub_results,
            },
            "passed": bool(gate_passed),
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        })
        parent = os.path.dirname(os.path.abspath(str(manifest_path)))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(str(manifest_path), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        out["referenceGate"]["manifestPath"] = str(manifest_path)
    return out


# ---------------------------------------------------------------------------
# v1.5.2: 1:1 Reference Layer Decomposition & Centerline Vector Tracing
# ---------------------------------------------------------------------------

def _qimage_to_rgba_bytes(img):
    rgba = img.convertToFormat(QImage.Format_RGBA8888)
    ptr = rgba.constBits()
    ptr.setsize(rgba.byteCount())
    return bytearray(ptr), rgba.width(), rgba.height()


def _rgba_bytes_to_qimage(buf, w, h):
    return QImage(bytes(buf), w, h, w * 4, QImage.Format_RGBA8888).copy()


def _border_flood_subject_mask(buf, w, h, bg_rgb, bg_tol):
    """Border-seeded BFS background removal so interior dark skin/shadows are never punched out."""
    total = w * h
    bg_mask = bytearray(total)
    q = deque()

    def try_push(idx):
        if bg_mask[idx]:
            return
        o = idx * 4
        if buf[o + 3] < 32:
            bg_mask[idx] = 1
            q.append(idx)
            return
        dr = buf[o] - bg_rgb[0]
        dg = buf[o + 1] - bg_rgb[1]
        db = buf[o + 2] - bg_rgb[2]
        if (dr * dr + dg * dg + db * db) <= bg_tol * bg_tol:
            bg_mask[idx] = 1
            q.append(idx)

    for x in range(w):
        try_push(x)
        try_push((h - 1) * w + x)
    for y in range(h):
        try_push(y * w)
        try_push(y * w + (w - 1))

    while q:
        idx = q.popleft()
        x = idx % w
        y = idx // w
        if x > 0:
            try_push(idx - 1)
        if x + 1 < w:
            try_push(idx + 1)
        if y > 0:
            try_push(idx - w)
        if y + 1 < h:
            try_push(idx + w)

    # Subject alpha = 255 inside, 0 outside
    subj = bytearray(total)
    for i in range(total):
        if not bg_mask[i]:
            subj[i] = 255
    return subj


def _thin_and_trace_ink_vectors(ink_bin, w, h, off_x, off_y, scale_x, scale_y):
    """Fast Zhang-Suen skeletonization + polyline tracing with local stroke width."""
    img = bytearray(ink_bin)

    def neighbors(x, y):
        i = y * w + x
        return (
            img[i - w],
            img[i - w + 1],
            img[i + 1],
            img[i + w + 1],
            img[i + w],
            img[i + w - 1],
            img[i - 1],
            img[i - w - 1],
        )

    for _ in range(10):
        changed = False
        for step in (0, 1):
            to_del = []
            for y in range(1, h - 1):
                row_off = y * w
                for x in range(1, w - 1):
                    if not img[row_off + x]:
                        continue
                    p2, p3, p4, p5, p6, p7, p8, p9 = neighbors(x, y)
                    cnt = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
                    if cnt < 2 or cnt > 6:
                        continue
                    seq = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
                    trans = 0
                    for k in range(8):
                        if seq[k] == 0 and seq[k + 1] == 1:
                            trans += 1
                    if trans != 1:
                        continue
                    if step == 0:
                        if p2 * p4 * p6 == 0 and p4 * p6 * p8 == 0:
                            to_del.append(row_off + x)
                    else:
                        if p2 * p4 * p8 == 0 and p2 * p6 * p8 == 0:
                            to_del.append(row_off + x)
            if to_del:
                changed = True
                for idx in to_del:
                    img[idx] = 0
        if not changed:
            break

    # Trace connected skeleton chains
    visited = bytearray(w * h)
    dirs = [(-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0)]
    polylines = []

    def local_width(px, py):
        r = 1
        while r < 6:
            hits = 0
            for dy, dx in ((0, -r), (0, r), (-r, 0), (r, 0)):
                nx, ny = px + dx, py + dy
                if 0 <= nx < w and 0 <= ny < h and ink_bin[ny * w + nx]:
                    hits += 1
            if hits < 2:
                break
            r += 1
        return round(max(1.2, (r * 1.4) * scale_x), 2)

    for y in range(1, h - 1):
        for x in range(1, w - 1):
            idx = y * w + x
            if not img[idx] or visited[idx]:
                continue
            chain = []
            cx, cy = x, y
            while True:
                cidx = cy * w + cx
                visited[cidx] = 1
                chain.append((cx, cy))
                nxt = None
                for dx, dy in dirs:
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        nidx = ny * w + nx
                        if img[nidx] and not visited[nidx]:
                            nxt = (nx, ny)
                            break
                if nxt is None:
                    break
                cx, cy = nxt
            if len(chain) >= 3:
                simp = _rdp_simplify([(float(p[0]), float(p[1])) for p in chain], 1.1)
                pts = [
                    [
                        round(off_x + px * scale_x, 1),
                        round(off_y + py * scale_y, 1),
                        local_width(int(round(px)), int(round(py))),
                    ]
                    for px, py in simp
                ]
                polylines.append(pts)
    return polylines


def decompose_reference_layers(doc, payload, write_qimage_to_layer_fn=None):
    """Decompose a reference character image (or panel crop) into 1:1 animation-ready Krita layers:
    01_Base_Flats (quantized under-ink-inpainted color), 02_Shading_Multiply, 03_Highlights_Screen,
    04_Ink_Exact (local black-hat ridge matte), plus optional hidden 05_Ink_Vector_Editable."""
    image_path = payload.get("imagePath") or payload.get("path")
    if not image_path or not os.path.exists(image_path):
        raise RuntimeError("Reference image not found: %s" % image_path)

    src = QImage(image_path).convertToFormat(QImage.Format_RGBA8888)
    if src.isNull():
        raise RuntimeError("Failed to load reference image: %s" % image_path)

    crop_rect = _resolve_region(src.width(), src.height(), payload.get("region"))
    cropped = src.copy(crop_rect)

    # Locked 1:1 decomposition at (near) full reference resolution. Default
    # tracks the source size; cap raised 900 -> 2048 (one-time asset build).
    _src_max = max(cropped.width(), cropped.height(), 1)
    max_dim = int(_clamp(float(payload.get("workMaxDim", _src_max)), 240, 2048))
    work_scale = min(2.0, max_dim / float(max(cropped.width(), cropped.height(), 1)))
    work_w = max(32, int(round(cropped.width() * work_scale)))
    work_h = max(32, int(round(cropped.height() * work_scale)))
    work = cropped.scaled(work_w, work_h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    bg_tol = float(payload.get("bgTolerance", 36.0))
    bg_rgb = _detect_background_rgb(work)
    buf, w, h = _qimage_to_rgba_bytes(work)
    subj_alpha = _border_flood_subject_mask(buf, w, h, bg_rgb, bg_tol)

    # Tight subject bounding box
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        ro = y * w
        for x in range(w):
            if subj_alpha[ro + x]:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < 0:
        min_x, min_y, max_x, max_y = 0, 0, w - 1, h - 1

    # C++ Qt multi-scale local background luminance for Black-Hat Ridge Separation
    blur_small = work.scaled(max(8, w // 4), max(8, h // 4), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    blur_buf, _, _ = _qimage_to_rgba_bytes(blur_small)

    # Extract palette from clean subject (fast sampling)
    palette = _extract_palette(work, bg_rgb, bg_tol, max_colors=int(payload.get("maxColors", 14)))
    ink_swatch = (40, 18, 10)
    non_ink_palette = []
    for sw in palette:
        if sw["role"] == "ink_or_deep_shadow" and sw["luminance"] < 30:
            ink_swatch = tuple(sw["rgb"])
        else:
            non_ink_palette.append(tuple(sw["rgb"]))
    if not non_ink_palette:
        non_ink_palette = [(200, 180, 160)]

    ink_contrast = float(payload.get("inkContrast", 22.0))
    max_ink_lum = float(payload.get("maxInkLuminance", 125.0))
    total = w * h

    ink_alpha = bytearray(total)
    ink_rgba = bytearray(total * 4)
    non_ink_rgba = bytearray(total * 4)

    for i in range(total):
        sa = subj_alpha[i]
        if not sa:
            continue
        o = i * 4
        r, g, b = buf[o], buf[o + 1], buf[o + 2]
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        loc_lum = 0.2126 * blur_buf[o] + 0.7152 * blur_buf[o + 1] + 0.0722 * blur_buf[o + 2]
        ridge = loc_lum - lum

        # Thin dark strokes OR dark subject outer edges
        ia = 0
        if ridge > ink_contrast and lum < max_ink_lum:
            ia = int(min(255, (ridge - ink_contrast) * 5.2))
        elif lum < (ink_swatch[0] * 0.21 + ink_swatch[1] * 0.72 + ink_swatch[2] * 0.07) + 12 and ridge > 8.0:
            ia = 220

        ink_alpha[i] = ia
        if ia > 0:
            ink_rgba[o] = ink_swatch[0]
            ink_rgba[o + 1] = ink_swatch[1]
            ink_rgba[o + 2] = ink_swatch[2]
            ink_rgba[o + 3] = ia

        if ia < 140:
            non_ink_rgba[o] = r
            non_ink_rgba[o + 1] = g
            non_ink_rgba[o + 2] = b
            non_ink_rgba[o + 3] = sa

    # Pull-push under-ink color inpainting via C++ Qt multi-scale pyramid (<15ms)
    non_ink_img = _rgba_bytes_to_qimage(non_ink_rgba, w, h)
    fill_base = non_ink_img.scaled(max(16, w // 3), max(16, h // 3), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    clean_img = QImage(w, h, QImage.Format_RGBA8888)
    clean_img.fill(QColor(0, 0, 0, 0))
    cp = QPainter(clean_img)
    cp.drawImage(0, 0, fill_base)
    cp.drawImage(0, 0, non_ink_img)
    cp.end()

    clean_buf, _, _ = _qimage_to_rgba_bytes(clean_img)
    base_buf = bytearray(total * 4)
    shade_buf = bytearray(total * 4)
    spec_buf = bytearray(total * 4)
    palette_idx = bytearray(total)  # C2: per-pixel palette index for closed-shape tracing

    for i in range(total):
        sa = subj_alpha[i]
        if not sa:
            continue
        o = i * 4
        cr, cg, cb = clean_buf[o], clean_buf[o + 1], clean_buf[o + 2]

        # Snap to nearest non-ink palette color for crisp Base Flats
        best_c = non_ink_palette[0]
        best_i = 0
        best_d = 1e9
        for _ci, pc in enumerate(non_ink_palette):
            d = (cr - pc[0]) * (cr - pc[0]) + (cg - pc[1]) * (cg - pc[1]) + (cb - pc[2]) * (cb - pc[2])
            if d < best_d:
                best_d = d
                best_c = pc
                best_i = _ci
        palette_idx[i] = best_i

        br, bg_c, bb = best_c
        base_buf[o] = br
        base_buf[o + 1] = bg_c
        base_buf[o + 2] = bb
        base_buf[o + 3] = sa

        # Shading Multiply ratio where clean is darker than base flat
        c_lum = 0.2126 * cr + 0.7152 * cg + 0.0722 * cb
        b_lum = 0.2126 * br + 0.7152 * bg_c + 0.0722 * bb
        if c_lum < b_lum - 4.0:
            mr = int(_clamp(round(255.0 * cr / max(1.0, float(br))), 40, 255))
            mg = int(_clamp(round(255.0 * cg / max(1.0, float(bg_c))), 40, 255))
            mb = int(_clamp(round(255.0 * cb / max(1.0, float(bb))), 40, 255))
            ma = int(_clamp((b_lum - c_lum) * 4.0, 0, 235))
            shade_buf[o] = mr
            shade_buf[o + 1] = mg
            shade_buf[o + 2] = mb
            shade_buf[o + 3] = ma
        elif c_lum > b_lum + 8.0:
            sr = int(_clamp(cr - br, 0, 255))
            sg = int(_clamp(cg - bg_c, 0, 255))
            sb = int(_clamp(cb - bb, 0, 255))
            sa_s = int(_clamp((c_lum - b_lum) * 3.5, 0, 220))
            spec_buf[o] = sr
            spec_buf[o + 1] = sg
            spec_buf[o + 2] = sb
            spec_buf[o + 3] = sa_s

    sw = max(1, max_x - min_x + 1)
    sh = max(1, max_y - min_y + 1)
    subj_box = QRect(min_x, min_y, sw, sh)

    base_crop = _rgba_bytes_to_qimage(base_buf, w, h).copy(subj_box)
    shade_crop = _rgba_bytes_to_qimage(shade_buf, w, h).copy(subj_box)
    spec_crop = _rgba_bytes_to_qimage(spec_buf, w, h).copy(subj_box)
    ink_crop = _rgba_bytes_to_qimage(ink_rgba, w, h).copy(subj_box)

    # Project onto active Krita document targetRect
    target_rect = payload.get("targetRect")
    if target_rect and len(target_rect) == 4:
        tx, ty, tw, th = [float(v) for v in target_rect]
        s_fit = min(tw / float(sw), th / float(sh))
        fit_w, fit_h = sw * s_fit, sh * s_fit
        off_x = tx + (tw - fit_w) * 0.5
        off_y = ty + (th - fit_h) * 0.5
    elif doc is not None:
        tw, th = float(doc.width()) * 0.85, float(doc.height()) * 0.90
        s_fit = min(tw / float(sw), th / float(sh))
        fit_w, fit_h = sw * s_fit, sh * s_fit
        off_x = (doc.width() - fit_w) * 0.5
        off_y = (doc.height() - fit_h) * 0.5
    else:
        s_fit = 1.0
        fit_w, fit_h = float(sw), float(sh)
        off_x, off_y = 0.0, 0.0

    prefix = str(payload.get("layerPrefix", ""))
    created_layers = []
    if doc is not None and write_qimage_to_layer_fn is not None:
        layer_specs = [
            (prefix + "01_Base_Flats", base_crop, "normal", 255),
            (prefix + "02_Shading_Multiply", shade_crop, "multiply", 215),
            (prefix + "03_Highlights_Screen", spec_crop, "screen", 200),
            (prefix + "04_Ink_Exact", ink_crop, "normal", 255),
        ]
        for lname, qpart, bmode, op in layer_specs:
            canvas_img = QImage(doc.width(), doc.height(), QImage.Format_RGBA8888)
            canvas_img.fill(QColor(0, 0, 0, 0))
            p = QPainter(canvas_img)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(QRectF(off_x, off_y, fit_w, fit_h), qpart)
            p.end()
            layer = write_qimage_to_layer_fn(doc, lname, canvas_img)
            layer.setOpacity(op)
            if bmode != "normal" and hasattr(layer, "setBlendingMode"):
                layer.setBlendingMode(bmode)
            created_layers.append(layer.name())

    vector_paths = None
    if bool(payload.get("emitVectorPaths", True)):
        ink_bin = bytearray(sw * sh)
        for ry in range(sh):
            src_row = (min_y + ry) * w + min_x
            dst_row = ry * sw
            for rx in range(sw):
                if ink_alpha[src_row + rx] >= 96:
                    ink_bin[dst_row + rx] = 1
        vector_paths = _thin_and_trace_ink_vectors(ink_bin, sw, sh, off_x, off_y, s_fit, s_fit)
        if doc is not None and vector_paths:
            vname = prefix + "05_Ink_Vector_Editable"
            vimg = QImage(doc.width(), doc.height(), QImage.Format_RGBA8888)
            vimg.fill(QColor(0, 0, 0, 0))
            layer = write_qimage_to_layer_fn(doc, vname, vimg)
            layer.setVisible(False)
            created_layers.append(layer.name())

    if doc is not None:
        doc.refreshProjection()
        doc.waitForDone()

    # C2: closed-shape vector tracing per palette region (+ ink), projected
    # into target canvas coordinates. The bridge handler turns these into
    # editable vector layers; paths here are FULL fidelity (handler truncates
    # only the HTTP response copy).
    vector_shapes = None
    if bool(payload.get("emitClosedShapes", True)):
        try:
            try:
                from .curve_ops import contours_to_svg_paths
            except Exception:
                from curve_ops import contours_to_svg_paths  # type: ignore
            _tol = float(payload.get("shapeSimplifyTol", 1.5))
            _smooth = int(payload.get("shapeSmoothIterations", 1))
            _origin = (off_x - min_x * s_fit, off_y - min_y * s_fit)
            vector_shapes = []
            _masks = [bytearray(total) for _ in non_ink_palette]
            _ink_mask = bytearray(total)
            for _i in range(total):
                if subj_alpha[_i]:
                    _masks[palette_idx[_i]][_i] = 1
                    if ink_alpha[_i] >= 96:
                        _ink_mask[_i] = 1
            for _ci, _rgb in enumerate(non_ink_palette):
                _paths = contours_to_svg_paths(_masks[_ci], w, h, origin=_origin,
                                               scale=s_fit, tolerance=_tol,
                                               smooth_iterations=_smooth)
                if _paths:
                    vector_shapes.append({
                        "color": _hex(_rgb), "paths": _paths,
                        "pathCount": len(_paths),
                        "pointCount": sum(p.count("L") + 1 for p in _paths),
                    })
            _ink_paths = contours_to_svg_paths(_ink_mask, w, h, origin=_origin,
                                               scale=s_fit, tolerance=_tol,
                                               smooth_iterations=_smooth)
            if _ink_paths:
                vector_shapes.append({
                    "color": _hex(ink_swatch), "paths": _ink_paths,
                    "pathCount": len(_ink_paths),
                    "pointCount": sum(p.count("L") + 1 for p in _ink_paths),
                })
        except Exception:
            vector_shapes = None

    locked_palette = [sw["hex"] for sw in palette]
    out = {
        "layersCreated": created_layers,
        "projectedTargetBounds": {"x": round(off_x, 1), "y": round(off_y, 1), "w": round(fit_w, 1), "h": round(fit_h, 1)},
        "inkColor": _hex(ink_swatch),
        "paletteCount": len(non_ink_palette),
        "palette": palette,
        "lockedPalette": locked_palette,
        "workSize": {"w": w, "h": h},
        "sourceSize": {"w": src.width(), "h": src.height()},
    }
    if vector_paths is not None:
        out["vectorPolylineCount"] = len(vector_paths)
        out["vectorPolylines"] = vector_paths[:200]
    if vector_shapes is not None:
        out["vectorShapes"] = vector_shapes

    manifest_path = payload.get("manifestPath")
    if manifest_path:
        manifest = {
            "version": 1,
            "locked": True,
            "asset": str(payload.get("layerPrefix") or os.path.splitext(os.path.basename(str(image_path)))[0]),
            "referencePath": str(image_path),
            "referenceSha256": _sha256_file(image_path),
            "palette": palette,
            "lockedPalette": locked_palette,
            "inkColor": _hex(ink_swatch),
            "layersCreated": created_layers,
            "thresholds": {
                "minInkF1": float(payload.get("minInkF1", 0.90)),
                "minIoU": float(payload.get("minIoU", 0.92)),
            },
            "qa": None,
            "passed": False,
            "note": "Run krita_compare_reference with the same manifestPath to record QA and lock the 1:1 gate.",
        }
        parent = os.path.dirname(os.path.abspath(str(manifest_path)))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(str(manifest_path), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        out["manifestPath"] = str(manifest_path)
        out["manifestWritten"] = True
    return out


# ---------------------------------------------------------------------------
# P3: Colorize fill - palette-snapped region fills tucked under ink lines.
# Segmentation core lives in fill_ops.py (pure, unit-tested); this wrapper
# only bridges QImage <-> flat buffers and paints the result layer.
# ---------------------------------------------------------------------------

def _parse_hex_color(s):
    s = str(s).lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError("palette color must be #RGB or #RRGGBB, got %r" % s)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def colorize_fill(doc, payload, layer_to_qimage_fn=None, write_qimage_to_layer_fn=None):
    """Segment a line-art/color-sketch source by its ink barriers and fill
    each enclosed region with its mean color snapped to `palette` (if given),
    grown `growPx` (default 2) under the ink. Exterior (border-touching)
    regions are left transparent unless fillBackground is true.
    Source: payload.imagePath, or payload.layerName via layer_to_qimage_fn."""
    try:
        from .fill_ops import segment_regions, region_dominant_means, nearest_palette_index, grow_labels
    except Exception:
        from fill_ops import segment_regions, region_dominant_means, nearest_palette_index, grow_labels  # type: ignore

    image_path = payload.get("imagePath") or payload.get("path")
    layer_name = payload.get("layerName")
    if image_path:
        src = QImage(str(image_path)).convertToFormat(QImage.Format_RGBA8888)
        if src.isNull():
            raise RuntimeError("Failed to load source image: %s" % image_path)
    elif layer_name:
        if layer_to_qimage_fn is None:
            raise RuntimeError("layer_to_qimage_fn unavailable for layer source")
        src = layer_to_qimage_fn(doc, str(layer_name))
    else:
        raise RuntimeError("colorize_fill needs imagePath or layerName")

    buf, w, h = _qimage_to_rgba_bytes(src)
    ink_thr = float(payload.get("inkThreshold", 125.0))
    total = w * h
    ink_mask = bytearray(total)
    ink_count = 0
    for i in range(total):
        o = i * 4
        if buf[o + 3] < 32:
            continue
        lum = 0.2126 * buf[o] + 0.7152 * buf[o + 1] + 0.0722 * buf[o + 2]
        # Ink = dark AND low saturation: saturated strokes (red/blue fills)
        # are color intent, not barriers, even when their luminance is low.
        sat = max(buf[o], buf[o + 1], buf[o + 2]) - min(buf[o], buf[o + 1], buf[o + 2])
        if lum < ink_thr and sat < 60:
            ink_mask[i] = 1
            ink_count += 1

    non_ink = bytearray(total)
    for i in range(total):
        non_ink[i] = 0 if ink_mask[i] else 1
    labels, n_regions = segment_regions(non_ink, w, h)
    means = region_dominant_means(labels, buf, w, h)

    palette_hex = payload.get("palette") or []
    palette_rgb = [_parse_hex_color(c) for c in palette_hex]
    region_color = {}
    used_palette = []
    for lab, mean in means.items():
        if palette_rgb:
            pi = nearest_palette_index(mean, palette_rgb)
            region_color[lab] = palette_rgb[pi]
            hx = "#%02X%02X%02X" % palette_rgb[pi]
            if hx not in used_palette:
                used_palette.append(hx)
        else:
            region_color[lab] = mean

    border_labels = set()
    if not bool(payload.get("fillBackground", False)):
        for x in range(w):
            border_labels.add(labels[x])
            border_labels.add(labels[(h - 1) * w + x])
        for y in range(h):
            border_labels.add(labels[y * w])
            border_labels.add(labels[y * w + w - 1])
        border_labels.discard(0)

    grown = grow_labels(labels, w, h, ink_mask, int(payload.get("growPx", 2)))
    out_buf = bytearray(total * 4)
    filled = 0
    for i in range(total):
        lab = grown[i]
        if not lab or lab in border_labels:
            continue
        col = region_color.get(lab)
        if col is None:
            continue
        o = i * 4
        out_buf[o], out_buf[o + 1], out_buf[o + 2], out_buf[o + 3] = col[0], col[1], col[2], 255
        filled += 1

    out_name = str(payload.get("outLayerName") or "Flats_Colorize")
    if write_qimage_to_layer_fn is None:
        raise RuntimeError("write_qimage_to_layer_fn unavailable")
    out_img = _rgba_bytes_to_qimage(out_buf, w, h)
    layer = write_qimage_to_layer_fn(doc, out_name, out_img)
    return {
        "layer": layer.name(),
        "regions": n_regions,
        "filledPixels": filled,
        "inkCoveragePct": round(100.0 * ink_count / float(max(1, total)), 2),
        "paletteUsed": used_palette,
        "backgroundSkipped": len(border_labels) if not payload.get("fillBackground") else 0,
    }
