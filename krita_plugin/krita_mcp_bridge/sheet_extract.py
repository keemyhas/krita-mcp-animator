"""
sheet_extract.py - Character animation-sheet extraction (1:1 asset workflow).

When a reference character sheet image is supplied, the studio workflow starts
by copying it 1:1 into editable assets BEFORE rigging:

  1. Segment the sheet into palette regions (body yellow, case maroon, ink,
     white, accent) by nearest-color assignment.
  2. Detect panels (full-body turnaround poses vs face close-ups) from the
     yellow screen blobs and their surrounding subject matter.
  3. Trace closed contours per palette region (curve_ops) and ink as a
     hybrid: solid marks (limbs/eyes/mouths) as filled polygons, outline
     loops (body/glove/shoe edges) as closed stroke contours - classified
     by ink-pixels-per-polygon-area.
  4. Assign traced shapes to rig bones by spatial zone rules, map the front
     pose into rig-canvas coordinates, and map face-panel mouths / blink
     arcs into viseme slots aligned on the front-pose mouth/eyes.
  5. Emit an asset manifest (colors, panels, pivots, rig-ready bones in
     canvas coords + sheet-coord shapes for drawing in Krita).

Pure PIL + stdlib (no Qt), so it runs both inside Krita's Python and in
offline driver scripts. The bridge handler draws the extracted shapes as
editable vector layers in a Krita document (sheet assets), and drivers load
the manifest bones for krita_animate_rig.
"""

import math
import re

from curve_ops import contours_to_svg_paths

PALETTE = {
    "yellow": (0xF4, 0xC4, 0x30),
    "maroon": (0x74, 0x10, 0x20),
    "ink": (0x22, 0x15, 0x18),
    "white": (255, 255, 255),
    "accent": (0xD8, 0x3A, 0x56),
}
HEX = {"yellow": "#F4C430", "maroon": "#741020", "ink": "#221518",
       "white": "#FFFFFF", "accent": "#D83A56"}


def parse_d(d):
    nums = [float(v) for v in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", d)]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def bbox_of(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def area_of(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


def centroid_of(pts):
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def segment(crop):
    """Nearest-palette segmentation. Returns (masks, ink_mask, w, h, bg).

    Background color is sampled from crop borders (median). Pixels nearest
    to bg are unassigned (not subject)."""
    w, h = crop.size
    px = crop.load()
    border = []
    for x in range(0, w, 7):
        border.append(px[x, 0]); border.append(px[x, h - 1])
    for y in range(0, h, 7):
        border.append(px[0, y]); border.append(px[w - 1, y])
    border.sort(key=lambda c: sum(c))
    bg = border[len(border) // 2][:3]
    targets = dict(PALETTE)
    targets["bg"] = bg
    masks = {k: bytearray(w * h) for k in PALETTE}
    ink = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y][:3]
            best, bestd = None, 1e18
            for name, (tr, tg, tb) in targets.items():
                dd = (r - tr) ** 2 + (g - tg) ** 2 + (b - tb) ** 2
                if dd < bestd:
                    bestd, best = dd, name
            if best == "bg":
                continue
            idx = y * w + x
            masks[best][idx] = 1
            if max(r, g, b) < 95:
                ink[idx] = 1
    return masks, ink, w, h, bg


def _is_guide_shape(s):
    """Sheet proportion-guide dashes: very wide + very thin horizontal
    fragments (crop coords). Filtered at assignment (not in segment(),
    where row-clearing would cut through the character)."""
    bw = s["bbox"][2] - s["bbox"][0]
    bh = s["bbox"][3] - s["bbox"][1]
    return bw > 25 and bh < 3


def trace_shapes(crop, tol=1.1):
    """Palette fills as polygons; ink hybrid (fills for solid marks, closed
    stroke contours for outline loops). Items:
    {color, kind: fill|stroke, pts, width(crop px), bbox, area, centroid}"""
    masks, ink, w, h, _bg = segment(crop)
    shapes = []
    for color, mask in masks.items():
        if color == "ink":
            continue
        for d in contours_to_svg_paths(mask, w, h, tolerance=tol, smooth_iterations=1):
            pts = parse_d(d)
            if len(pts) < 3:
                continue
            shapes.append({"color": color, "kind": "fill", "pts": pts, "width": 0,
                           "bbox": bbox_of(pts), "area": area_of(pts),
                           "centroid": centroid_of(pts)})
    for pts in _even_depth_fills(ink, w, h, tol):
        shapes.append({"color": "ink", "kind": "fill", "pts": pts, "width": 0,
                       "bbox": bbox_of(pts), "area": area_of(pts),
                       "centroid": centroid_of(pts)})
    return shapes


def _even_depth_fills(mask, w, h, tol=1.1):
    """Contours of a binary mask keeping only even-depth loops (component
    outer boundaries). Depth is tested with a point ON the loop (pts[0]),
    not the centroid (a concave outer loop's centroid can fall inside its
    own holes). Odd-depth loops are holes - skipped; color shapes drawn on
    top of the outer fill recreate interiors, leaving the ink band peeking
    out as outline. Solid marks render as their filled outer contours."""
    loops = []
    for d in contours_to_svg_paths(mask, w, h, tolerance=tol, smooth_iterations=1):
        pts = parse_d(d)
        if len(pts) >= 3:
            loops.append(pts)

    def _inside(pt, poly):
        x, y = pt
        inside = False
        for i in range(len(poly)):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % len(poly)]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
        return inside

    out = []
    for i, pts in enumerate(loops):
        probe_pt = pts[0]
        depth = sum(1 for j, other in enumerate(loops)
                    if j != i and _inside(probe_pt, other))
        if depth % 2 == 0:
            out.append(pts)
    return out


def _cmd_from_shape(s, transform, scale_width=1.0):
    """transform: (x, y) -> (x, y) in target coords."""
    pts = [[round(float(x), 1), round(float(y), 1)] for x, y in (transform(p) for p in s["pts"])]
    if s["kind"] == "fill":
        return {"type": "polygon", "points": pts, "fill": HEX[s["color"]]}
    return {"type": "polyline", "cap": "round", "points": pts,
            "stroke": HEX[s["color"]],
            "strokeWidth": round(max(1.5, s["width"] * scale_width), 1)}


def detect_panels(sheet_img):
    """Detect pose/face panels from yellow screen blobs.

    Returns [{kind: 'pose'|'face', yellowBBox, bbox(sheet coords)}] sorted
    by (y, x). A yellow blob is a full-body pose when subject matter exists
    below it (legs/shoes) within the band under the screen."""
    masks, _ink, w, h, _bg = segment(sheet_img)
    yellow = masks["yellow"]
    subj = bytearray(w * h)
    for m in masks.values():
        for i, v in enumerate(m):
            if v:
                subj[i] = 1
    panels = []
    min_area = 0.0012 * w * h
    blobs = []
    for d in contours_to_svg_paths(yellow, w, h, tolerance=2.0, smooth_iterations=1):
        pts = parse_d(d)
        if len(pts) < 3 or area_of(pts) < min_area:
            continue
        blobs.append((area_of(pts), bbox_of(pts)))
    # drop fragments nested inside a larger yellow blob (e.g. screen split
    # by the mouth ink into upper/lower yellow regions)
    blobs.sort(key=lambda t: -t[0])
    kept = []
    for area, bb in blobs:
        if any(bb[0] >= k[0] - 2 and bb[1] >= k[1] - 2 and bb[2] <= k[2] + 2 and bb[3] <= k[3] + 2
               for _a, k in kept):
            continue
        kept.append((area, bb))
    for _area, bb in kept:
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        if bw < 12 or bh < 12:
            continue
        # legs test: subject density in the sub-band just below the frame
        # (skipping the maroon frame strip itself; face labels sit lower
        # and sparser). Poses have legs/shoes attached right below.
        y_lo = int(min(h, bb[3] + 0.12 * bh))
        y_hi = int(min(h, bb[3] + 0.40 * bh))
        x_lo = int(max(0, bb[0] - 0.45 * bw)); x_hi = int(min(w, bb[2] + 0.45 * bw))
        cnt = 0; tot = 0
        for yy in range(y_lo, y_hi):
            row = yy * w
            for xx in range(x_lo, x_hi):
                tot += 1
                if subj[row + xx]:
                    cnt += 1
        density = cnt / float(tot) if tot else 0.0
        # turnaround poses live in the sheet's top band; face rows below it
        # fail the pose test even if label text lifts their density
        is_pose = density > 0.09 and bb[1] < 0.45 * h
        if is_pose:
            box = (max(0, bb[0] - 0.42 * bw), max(0, bb[1] - 0.10 * bh),
                   min(w, bb[2] + 0.42 * bw), min(h, bb[3] + 0.62 * bh))
            kind = "pose"
        else:
            box = (max(0, bb[0] - 0.10 * bw), max(0, bb[1] - 0.08 * bh),
                   min(w, bb[2] + 0.10 * bw), min(h, bb[3] + 0.10 * bh))
            kind = "face"
        panels.append({"kind": kind,
                       "yellowBBox": [round(float(v), 1) for v in bb],
                       "bbox": [round(float(v), 1) for v in box]})
    panels.sort(key=lambda p: (round(p["bbox"][1] / 50.0), p["bbox"][0]))
    return panels


def _assign_front(shapes, B, mp, SCALE):
    """Zone assignment for front-pose shapes (canvas-mapped via mp)."""
    bx0, by0, bx1, by1 = B
    BW, BH = bx1 - bx0, by1 - by0

    def zone_of(s):
        cx, cy = mp(s["centroid"])
        wdt = (s["bbox"][2] - s["bbox"][0]) * SCALE
        bb = [mp((s["bbox"][0], s["bbox"][1])), mp((s["bbox"][2], s["bbox"][3]))]
        if s["color"] in ("yellow", "maroon"):
            return "torso"
        if s["color"] == "ink" and wdt > 0.85 * BW:
            return "torso"  # body outline loop (fill or stroke)
        if bb[0][0] < bx0 - 5 and bb[1][0] < bx0 + 0.35 * BW and cy < by1 - 0.05 * BH:
            return "armL"
        if bb[1][0] > bx1 + 5 and bb[0][0] > bx1 - 0.35 * BW and cy < by1 - 0.05 * BH:
            return "armR"
        if bx0 - 5 < cx < bx1 + 5 and by0 - 5 < cy < by0 + 0.82 * BH:
            rel_y = (cy - by0) / BH if BH else 0.0
            if s["color"] == "ink" and rel_y > 0.66 and wdt < 0.35 * BW and abs(cx - (bx0 + bx1) / 2.0) < 0.18 * BW:
                return "torso"  # bottom slit (small centered mark low on body)
            if s["color"] == "accent":
                return "mouth_X"
            if rel_y < 0.40:
                if s["color"] == "ink" and wdt < 0.35 * BW and abs(cx - (bx0 + bx1) / 2.0) < 0.18 * BW and rel_y < 0.16:
                    return "torso"
                return "eyes_open"
            return "mouth_X"
        if cx < bx0 - 10:
            return "armL"
        if cx > bx1 + 10:
            return "armR"
        if cy >= by1 - 8:
            return "legL" if cx < (bx0 + bx1) / 2.0 else "legR"
        return "torso"

    return zone_of


def extract_sheet(image, rig_width=1080, rig_height=1350, rig_scale=3.0, bottom_margin=258):
    """Extract a full asset manifest from a character sheet PIL image.

    Returns JSON-serializable dict:
      colors, panels, front {bones(canvas cmds), sheetBones(sheet-coord cmds),
      pivots, bodyBBox, mapping}, mouthSlots {X,A..H: cmds}, eyesBlink,
      hands [{bbox, cmds(sheet coords)}]
    """
    w, h = image.size
    panels = detect_panels(image)
    poses = [p for p in panels if p["kind"] == "pose"]
    faces = [p for p in panels if p["kind"] == "face"]
    if not poses:
        raise ValueError("no full-body pose panels detected on sheet "
                         "(need a yellow-bodied character with limbs/shoes)")
    # front pose: leftmost pose in the top row band
    top_y = min(p["bbox"][1] for p in poses)
    front_panel = sorted([p for p in poses if p["bbox"][1] < top_y + 0.25 * h],
                         key=lambda p: p["bbox"][0])[0]
    fx0, fy0, fx1, fy1 = [int(round(v)) for v in front_panel["bbox"]]
    front_crop = image.crop((fx0, fy0, fx1, fy1))
    shapes = trace_shapes(front_crop)

    body_shapes = [s for s in shapes if s["color"] in ("yellow", "maroon")]
    if not body_shapes:
        raise ValueError("front pose has no yellow/maroon body shapes")
    bx0 = min(s["bbox"][0] for s in body_shapes); by0 = min(s["bbox"][1] for s in body_shapes)
    bx1 = max(s["bbox"][2] for s in body_shapes); by1 = max(s["bbox"][3] for s in body_shapes)
    subj = [s for s in shapes if s["area"] > 25]
    sx0 = min(s["bbox"][0] for s in subj); sx1 = max(s["bbox"][2] for s in subj)
    sy1 = max(s["bbox"][3] for s in subj)
    OX = rig_width / 2.0 - (sx0 + sx1) / 2.0 * rig_scale
    OY = (rig_height - bottom_margin) - sy1 * rig_scale

    def mp(p):
        return (OX + p[0] * rig_scale, OY + p[1] * rig_scale)

    def sheet_pt(p):
        return (fx0 + p[0], fy0 + p[1])

    B = (OX + bx0 * rig_scale, OY + by0 * rig_scale,
         OX + bx1 * rig_scale, OY + by1 * rig_scale)
    BW, BH = B[2] - B[0], B[3] - B[1]
    zone_of = _assign_front(shapes, B, mp, rig_scale)

    bones = {z: [] for z in ("torso", "armL", "armR", "legL", "legR", "eyes_open", "mouth_X")}
    sheet_bones = {z: [] for z in bones}
    for s in shapes:
        if s["area"] < 10 or _is_guide_shape(s):
            continue
        zone = zone_of(s)
        if s["color"] == "ink" and zone not in ("eyes_open", "mouth_X"):
            continue  # replaced by zone-split ink below (connected network)
        if s["kind"] == "fill":
            order = 2 if (s["color"] == "white" and (s["bbox"][2] - s["bbox"][0]) * rig_scale < 0.07 * BW) else 0
        else:
            order = 1
        bones[zone].append((order, -s["area"], _cmd_from_shape(s, mp, rig_scale)))
        sheet_bones[zone].append((order, -s["area"], _cmd_from_shape(s, sheet_pt, 1.0)))

    # Zone-split ink: the ink network is one connected component (body
    # outline + limbs + glove/shoe outlines), so split the ink MASK by bone
    # zones (overlap at joints) and trace each zone separately. Torso keeps
    # the full underlay (minus face marks, which belong to eyes/mouth bones)
    # so its outline peeks out around color shapes; arms/legs get solid ink.
    _masks, _ink, _w, _h, _bg = segment(front_crop)
    _cbw_pre = bx1 - bx0
    _cbh_pre = by1 - by0
    _face_rects = []
    for s in shapes:
        if s["color"] != "ink" or zone_of(s) not in ("eyes_open", "mouth_X"):
            continue
        # only SMALL face marks (eyes/brows/mouth) - a giant outline loop
        # mis-zoned here would punch a character-sized hole in every zone
        if (s["bbox"][2] - s["bbox"][0]) > 0.60 * _cbw_pre or (s["bbox"][3] - s["bbox"][1]) > 0.45 * _cbh_pre:
            continue
        _face_rects.append((s["bbox"][0] - 3, s["bbox"][1] - 3,
                            s["bbox"][2] + 3, s["bbox"][3] + 3))

    def _in_face_rect(x, y):
        for (rx0, ry0, rx1, ry1) in _face_rects:
            if rx0 <= x <= rx1 and ry0 <= y <= ry1:
                return True
        return False

    _cbw = bx1 - bx0
    _cbh = by1 - by0
    _cmidx = (bx0 + bx1) / 2.0
    def _in_armL(x, y):
        # strictly outside the body plus a 2px joint overlap only - wider
        # overlap strips sweep their straight cut edge into stray lines
        # when the arm rotates (torso z-order hides the joint seam)
        if y <= by0 + 0.35 * _cbh:
            return False
        return x < bx0 + 2

    def _in_armR(x, y):
        if y <= by0 + 0.35 * _cbh:
            return False
        return x > bx1 - 2

    def _in_legL(x, y):
        return y > by1 - 3 and x < _cmidx

    def _in_legR(x, y):
        return y > by1 - 3 and x >= _cmidx

    _zone_defs = {
        # torso ink = body underlay WITHOUT arm/leg zones (else its full-
        # silhouette fill would paint over gloves/shoes at rig z-order)
        "torso": lambda x, y: not (_in_face_rect(x, y) or _in_armL(x, y) or _in_armR(x, y)
                                   or _in_legL(x, y) or _in_legR(x, y)),
        "armL": lambda x, y: _in_armL(x, y) and not _in_face_rect(x, y),
        "armR": lambda x, y: _in_armR(x, y) and not _in_face_rect(x, y),
        "legL": lambda x, y: _in_legL(x, y) and not _in_face_rect(x, y),
        "legR": lambda x, y: _in_legR(x, y) and not _in_face_rect(x, y),
    }
    for _zone, _keep in _zone_defs.items():
        _zm = bytearray(_w * _h)
        for _y in range(_h):
            _row = _y * _w
            for _x in range(_w):
                if _ink[_row + _x] and _keep(_x, _y):
                    _zm[_row + _x] = 1
        for _pts in _even_depth_fills(_zm, _w, _h):
            _sh = {"color": "ink", "kind": "fill", "pts": _pts, "width": 0,
                   "bbox": bbox_of(_pts), "area": area_of(_pts),
                   "centroid": centroid_of(_pts)}
            if _is_guide_shape(_sh):
                continue  # sheet proportion-guide dashes
            if _zone in ("armL", "armR", "legL", "legR") and _sh["area"] < 220:
                continue  # zone-boundary fragments sweep into stray curls when limbs rotate
            bones[_zone].append((0, -_sh["area"], _cmd_from_shape(_sh, mp, rig_scale)))
            sheet_bones[_zone].append((0, -_sh["area"], _cmd_from_shape(_sh, sheet_pt, 1.0)))
    for d in (bones, sheet_bones):
        for z in d:
            d[z] = [c for _, _, c in sorted(d[z], key=lambda t: (t[0], t[1]))]

    fx_pts = [p[0] for c in bones["mouth_X"] for p in c["points"]]
    fy_pts = [p[1] for c in bones["mouth_X"] for p in c["points"]]
    FMW = (max(fx_pts) - min(fx_pts)) if fx_pts else 200.0
    mouth_cx = (min(fx_pts) + max(fx_pts)) / 2.0 if fx_pts else rig_width / 2.0
    mouth_cy = (min(fy_pts) + max(fy_pts)) / 2.0 if fy_pts else B[1] + 0.65 * BH

    def face_data(panel):
        x0, y0, x1, y1 = [int(round(v)) for v in panel["bbox"]]
        crop = image.crop((x0, y0, x1, y1))
        fshapes = trace_shapes(crop)
        yell = [s for s in fshapes if s["color"] == "yellow"]
        fb = max(yell, key=lambda s: s["area"])["bbox"] if yell else (0, 0, crop.width, crop.height)
        return crop, fshapes, fb

    def mouth_candidates(fshapes, fb):
        fh = max(1.0, fb[3] - fb[1])
        fw = max(1.0, fb[2] - fb[0])
        out = []
        for s in fshapes:
            if s["color"] in ("yellow", "maroon"):
                continue
            rel = (s["centroid"][1] - fb[1]) / fh
            cx = s["centroid"][0]
            bw = s["bbox"][2] - s["bbox"][0]
            # mouth zone only: lower-center band, inset from frame edges,
            # narrower than the face (excludes frame strips + bottom slit)
            if 0.50 <= rel <= 0.88 and fb[0] + 0.12 * fw < cx < fb[2] - 0.12 * fw and bw < 0.80 * fw:
                if s["color"] == "ink" and rel > 0.72 and bw < 0.35 * fw and abs(cx - (fb[0] + fb[2]) / 2.0) < 0.18 * fw:
                    continue  # bottom slit
                out.append(s)
        return out

    def map_mouth(fshapes, fb, target_w):
        cand = mouth_candidates(fshapes, fb)
        if not cand:
            return [], None
        mx0 = min(s["bbox"][0] for s in cand); mx1 = max(s["bbox"][2] for s in cand)
        my0 = min(s["bbox"][1] for s in cand); my1 = max(s["bbox"][3] for s in cand)
        mcx, mcy = (mx0 + mx1) / 2.0, (my0 + my1) / 2.0
        k = target_w / max(1.0, mx1 - mx0)
        cmds = []
        for s in sorted(cand, key=lambda s: (s["kind"] == "stroke", -s["area"])):
            def tf(p, _mcx=mcx, _mcy=mcy, _k=k):
                return (mouth_cx + (p[0] - _mcx) * _k, mouth_cy + (p[1] - _mcy) * _k)
            cmds.append(_cmd_from_shape(s, tf, k))
        info = {"w": mx1 - mx0, "h": my1 - my0, "faceW": fb[2] - fb[0], "faceH": fb[3] - fb[1],
                "hasTeeth": any(s["color"] == "white" for s in cand),
                "hasTongue": any(s["color"] == "accent" for s in cand)}
        return cmds, info

    # classify face panels into slots by mouth geometry
    slots = {"X": bones["mouth_X"]}
    blink_source = None
    face_infos = []
    for p in faces:
        crop, fshapes, fb = face_data(p)
        cmds, info = map_mouth(fshapes, fb, FMW)
        if info is None:
            continue
        # closed-eye detection: eye-zone ink shapes are thin arcs (low height)
        eye_zone = [s for s in fshapes if s["color"] == "ink"
                    and 0.15 < (s["centroid"][1] - fb[1]) / max(1.0, fb[3] - fb[1]) < 0.48]
        eyes_closed = bool(eye_zone) and all((s["bbox"][3] - s["bbox"][1]) < 0.22 * (fb[3] - fb[1]) for s in eye_zone)
        info["eyesClosed"] = eyes_closed
        info["cmds"] = cmds
        info["panel"] = p
        info["fshapes"] = fshapes
        info["fb"] = fb
        face_infos.append(info)
        if eyes_closed and blink_source is None:
            blink_source = info
    for info in face_infos:
        fw, fh = info["faceW"], info["faceH"]
        mw, mh = info["w"], info["h"]
        if info["eyesClosed"]:
            slot = "H"
        elif mh > 0.85 * mw:
            slot = "D"
        elif mw < 0.38 * fw:
            slot = "F"
        elif info["hasTeeth"]:
            slot = "E"
        elif mh < 0.16 * fh:
            slot = "A"
        elif info["hasTongue"] and mw > 0.55 * fw:
            slot = "H"
        else:
            slot = "C"
        # rescale cmds from FMW mapping to slot-native width for D/F small
        if slot not in slots:
            slots[slot] = info["cmds"]
            info["slot"] = slot
    # synthesize missing phonetic slots from traced geometry
    def xform(cmds, sx, sy):
        out = []
        for c in cmds:
            nc = dict(c)
            nc["points"] = [[round(mouth_cx + (x - mouth_cx) * sx, 1),
                             round(mouth_cy + (y - mouth_cy) * sy, 1)] for x, y in c["points"]]
            if nc["type"] == "polyline" and "strokeWidth" in nc:
                nc["strokeWidth"] = round(max(1.5, nc["strokeWidth"] * min(sx, sy)), 1)
            out.append(nc)
        return out

    if "C" not in slots:
        slots["C"] = xform(slots["X"], 0.80, 0.72)
    if "E" not in slots:
        slots["E"] = xform(slots["X"], 0.90, 0.85)
    if "B" not in slots:
        slots["B"] = xform(slots["E"], 0.85, 0.62)
    if "G" not in slots:
        slots["G"] = xform(slots["X"], 0.78, 0.58)
    if "A" not in slots:
        slots["A"] = xform(slots["X"], 0.60, 0.22)
    if "D" not in slots:
        slots["D"] = xform(slots["X"], 0.75, 1.25)
    if "F" not in slots:
        slots["F"] = xform(slots["X"], 0.34, 0.55)
    if "H" not in slots:
        slots["H"] = xform(slots["X"], 0.95, 0.95)
    # validate traced slots: F must contain an ink shape (surprised O can
    # segment as tongue-only); D height capped to ~1.9x front mouth height
    if not any(c.get("fill") == HEX["ink"] for c in slots.get("F", [])):
        slots["F"] = xform(slots["D"], 0.38, 0.42)
    if slots.get("D"):
        _ys = [p[1] for c in slots["D"] for p in c["points"]]
        _dh = max(_ys) - min(_ys)
        _cap = 165.0
        if _dh > _cap:
            slots["D"] = xform(slots["D"], 1.0, _cap / _dh)

    # blink arcs: from the closed-eyes face panel if found, else synthesize
    # by flattening open-eye shapes vertically about their centers.
    blink_cmds = []
    eye_boxes = []
    for s in shapes:
        if s["color"] == "ink" and s["kind"] == "fill":
            cx, cy = mp(s["centroid"])
            if B[0] < cx < B[2] and B[1] + 0.15 * BH < cy < B[1] + 0.42 * BH:
                bb = (mp((s["bbox"][0], s["bbox"][1])), mp((s["bbox"][2], s["bbox"][3])))
                if (bb[1][0] - bb[0][0]) > 0.05 * BW and (bb[1][1] - bb[0][1]) > 0.06 * BH:
                    eye_boxes.append(bb)
    eye_boxes = sorted(eye_boxes, key=lambda b: b[0][0])[:2]
    if blink_source is not None and len(eye_boxes) == 2:
        earcs = [s for s in blink_source["fshapes"] if s["color"] == "ink" and not _is_guide_shape(s)
                 and 0.26 < (s["centroid"][1] - blink_source["fb"][1]) / max(1.0, blink_source["fb"][3] - blink_source["fb"][1]) < 0.48
                 and (s["bbox"][2] - s["bbox"][0]) > 0.10 * (blink_source["fb"][2] - blink_source["fb"][0])]
        earcs = sorted(earcs, key=lambda s: s["centroid"][0])
        for arc, (tx0, ty0), (tx1, ty1) in zip(earcs, [b[0] for b in eye_boxes], [b[1] for b in eye_boxes]):
            ab = arc["bbox"]
            def tf(p, _ab=ab, _tx0=tx0, _ty0=ty0, _tx1=tx1, _ty1=ty1):
                return (_tx0 + (p[0] - _ab[0]) / max(1.0, _ab[2] - _ab[0]) * (_tx1 - _tx0),
                        _ty0 + (p[1] - _ab[1]) / max(1.0, _ab[3] - _ab[1]) * (_ty1 - _ty0))
            blink_cmds.append(_cmd_from_shape(arc, tf, (tx1 - tx0) / max(1.0, ab[2] - ab[0])))
    if len(blink_cmds) != 2:
        # incomplete traced arcs (one eye missing) -> synthesize both eyes
        blink_cmds = []
        for c in bones["eyes_open"]:
            if c.get("fill") != HEX["ink"]:
                continue
            pts = c["points"]
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            cyv = (min(ys) + max(ys)) / 2.0
            blink_cmds.append({"type": "polygon", "fill": HEX["ink"],
                               "points": [[round(x, 1), round(cyv + (y - cyv) * 0.18, 1)] for x, y in pts]})
    if not blink_cmds:
        blink_cmds = bones["eyes_open"]

    # hand assets: white clusters outside all panels (sheet coords)
    hands = []
    panel_boxes = [p["bbox"] for p in panels]
    masks_all, _ink_all, _w, _h, _bg = segment(image)
    white_shapes = []
    for d in contours_to_svg_paths(masks_all["white"], w, h, tolerance=1.5, smooth_iterations=1):
        pts = parse_d(d)
        if len(pts) < 3 or area_of(pts) < 0.0004 * w * h:
            continue
        cx, cy = centroid_of(pts)
        inside = any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in panel_boxes)
        if not inside:
            white_shapes.append({"pts": pts, "bbox": bbox_of(pts), "centroid": (cx, cy),
                                 "area": area_of(pts)})
    clusters = []
    for s in sorted(white_shapes, key=lambda s: -s["area"]):
        placed = False
        for cl in clusters:
            if any(math.hypot(s["centroid"][0] - o["centroid"][0],
                              s["centroid"][1] - o["centroid"][1]) < 0.09 * w for o in cl):
                cl.append(s); placed = True; break
        if not placed:
            clusters.append([s])
    for cl in clusters:
        if sum(s["area"] for s in cl) < 0.001 * w * h:
            continue
        bx0 = min(s["bbox"][0] for s in cl); by0 = min(s["bbox"][1] for s in cl)
        bx1 = max(s["bbox"][2] for s in cl); by1 = max(s["bbox"][3] for s in cl)
        cmds = [{"type": "polygon", "fill": HEX["white"],
                 "points": [[round(float(x), 1), round(float(y), 1)] for x, y in s["pts"]]}
                for s in cl]
        hands.append({"bbox": [round(float(bx0), 1), round(float(by0), 1),
                               round(float(bx1), 1), round(float(by1), 1)],
                      "cmds": cmds})

    pivots = {
        "pelvis": [rig_width / 2.0, round(B[3], 1)],
        "legL": [round(B[0] + 0.28 * BW, 1), round(B[3] - 6, 1)],
        "legR": [round(B[0] + 0.72 * BW, 1), round(B[3] - 6, 1)],
        "torso": [rig_width / 2.0, round(B[1] + 0.55 * BH, 1)],
        "armL": [round(B[0] + 6, 1), round(B[1] + 0.52 * BH, 1)],
        "armR": [round(B[2] - 6, 1), round(B[1] + 0.52 * BH, 1)],
        "eyes": [rig_width / 2.0, round(B[1] + 0.42 * BH, 1)],
        "mouth": [round(mouth_cx, 1), round(mouth_cy, 1)],
    }

    colors = {}
    px = image.load()
    counts = {}
    for yy in range(0, h, 3):
        for xx in range(0, w, 3):
            r, g, b = px[xx, yy][:3]
            key = (r // 32 * 32, g // 32 * 32, b // 32 * 32)
            counts[key] = counts.get(key, 0) + 1
    for (r, g, b), n in sorted(counts.items(), key=lambda kv: -kv[1])[:8]:
        colors["#%02X%02X%02X" % (r + 16, g + 16, b + 16)] = n

    return {
        "colors": colors,
        "palette": {k: HEX[k] for k in HEX},
        "panels": panels,
        "frontPanel": front_panel,
        "bones": {z: bones[z] for z in ("torso", "armL", "armR", "legL", "legR")},
        "sheetBones": sheet_bones,
        "eyesOpen": bones["eyes_open"],
        "eyesBlink": blink_cmds,
        "mouthSlots": slots,
        "hands": hands,
        "pivots": pivots,
        "bodyBBox": [round(float(v), 1) for v in B],
        "mapping": {"scale": rig_scale, "origin": [round(OX, 1), round(OY, 1)],
                    "frontCropBox": [fx0, fy0, fx1, fy1]},
        "rigCanvas": {"width": rig_width, "height": rig_height},
    }


def shapes_to_svg(cmds):
    """Rig/sheet command dicts -> SVG body markup (paths/polylines)."""
    parts = []
    for c in cmds:
        pts = c["points"]
        if not pts:
            continue
        if c["type"] == "polygon":
            d = "M" + " L".join("%.1f,%.1f" % (x, y) for x, y in pts) + " Z"
            parts.append('<path d="%s" fill="%s"/>' % (d, c.get("fill", "#000000")))
        else:
            pp = " ".join("%.1f,%.1f" % (x, y) for x, y in pts)
            parts.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="%.1f" '
                         'stroke-linecap="round" stroke-linejoin="round"/>'
                         % (pp, c.get("stroke", "#221518"), float(c.get("strokeWidth", 3))))
    return "".join(parts)
