"""
curve_ops.py - Deterministic curve helpers for the Krita 5 MCP bridge (C1).

Pure stdlib math (no Qt/Krita imports) so it is importable and unit-testable
outside Krita, mirroring render_jobs.py / visual_qa.py helpers.

Agents author curves as on-curve points; the bridge guarantees smoothness:
  * chaikin(): corner-cutting smoothing for polylines/polygons (closed/open)
  * catmull_rom_ops(): Catmull-Rom spline through points -> cubic Bezier ops
    (M/C/Z in the bridge painter's existing `path` op format)
  * arc_points() / spiral_points(): analytic point generators
  * stabilize(): exponential moving-average point stabilization (endpoints kept)
  * resample_arc_length(): uniform arc-length resampling (for QA/morphing)
  * normalize_command(): rewrite smooth/bezier/arc/spiral paint commands into
    plain polyline/polygon/path commands the painter already understands

Angles are degrees, clockwise-positive in screen coordinates (y down),
matching QPainter rotate() / Qt convention. All outputs rounded to 2dp.
"""

import math


def _pts(points, min_count, label="points"):
    if not points or len(points) < min_count:
        raise ValueError("%s needs at least %d points" % (label, min_count))
    out = []
    for p in points:
        try:
            out.append((float(p[0]), float(p[1])))
        except Exception:
            raise ValueError("%s must be [[x, y], ...] pairs, got %r" % (label, p))
    return out


def _round_pts(pts):
    return [[round(x, 2), round(y, 2)] for x, y in pts]


def chaikin(points, iterations=2, closed=False):
    """Chaikin corner-cutting smoothing. Open polylines keep both endpoints;
    closed polygons wrap around. Iterations clamped to 0..8."""
    pts = _pts(points, 3 if closed else 2)
    iters = max(0, min(8, int(iterations)))
    for _ in range(iters):
        out = []
        if not closed:
            out.append(pts[0])
        n = len(pts)
        seg_count = n if closed else n - 1
        for i in range(seg_count):
            p = pts[i]
            q = pts[(i + 1) % n]
            out.append((0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]))
            out.append((0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1]))
        if not closed:
            out.append(pts[-1])
        pts = out
    return _round_pts(pts)


def stabilize(points, alpha=0.35):
    """Exponential moving-average stabilization. Endpoints are preserved."""
    pts = _pts(points, 2)
    a = max(0.05, min(1.0, float(alpha)))
    out = [pts[0]]
    for p in pts[1:-1]:
        prev = out[-1]
        out.append((prev[0] + a * (p[0] - prev[0]), prev[1] + a * (p[1] - prev[1])))
    if len(pts) > 1:
        out.append(pts[-1])
    return _round_pts(out)


def catmull_rom_ops(points, closed=False):
    """Catmull-Rom spline through on-curve points -> painter path ops.

    Returns [["M", x, y], ["C", c1x, c1y, c2x, c2y, x, y], ..., ["Z"]?].
    Uniform CR to cubic Bezier: C1 = P1 + (P2-P0)/6, C2 = P2 - (P3-P1)/6.
    Open curves use duplicated phantom endpoints."""
    pts = _pts(points, 3 if closed else 2)
    n = len(pts)

    def get(i):
        if closed:
            return pts[i % n]
        return pts[max(0, min(n - 1, i))]

    ops = [["M", round(pts[0][0], 2), round(pts[0][1], 2)]]
    seg_count = n if closed else n - 1
    for i in range(seg_count):
        p0, p1, p2, p3 = get(i - 1), get(i), get(i + 1), get(i + 2)
        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
        ops.append(["C", round(c1[0], 2), round(c1[1], 2), round(c2[0], 2), round(c2[1], 2),
                    round(p2[0], 2), round(p2[1], 2)])
    if closed:
        ops.append(["Z"])
    return ops


def arc_points(cx, cy, r, start_deg, end_deg, segments=None):
    """Points along a circular arc (clockwise-positive degrees, y down)."""
    r = float(r)
    if r <= 0:
        raise ValueError("arc radius must be > 0")
    sweep = float(end_deg) - float(start_deg)
    if segments is None:
        segments = max(4, int(math.ceil(abs(sweep) / 10.0)))
    segments = max(2, int(segments))
    pts = []
    for i in range(segments + 1):
        t = i / float(segments)
        a = math.radians(float(start_deg) + sweep * t)
        pts.append((float(cx) + r * math.cos(a), float(cy) + r * math.sin(a)))
    return _round_pts(pts)


def spiral_points(cx, cy, r0, r1, start_deg, turns, segments=None):
    """Points along an Archimedean spiral from r0 to r1 over `turns` revolutions."""
    turns = float(turns)
    if segments is None:
        segments = max(8, int(abs(turns) * 24))
    segments = max(2, int(segments))
    pts = []
    for i in range(segments + 1):
        t = i / float(segments)
        r = float(r0) + (float(r1) - float(r0)) * t
        a = math.radians(float(start_deg) + 360.0 * turns * t)
        pts.append((float(cx) + r * math.cos(a), float(cy) + r * math.sin(a)))
    return _round_pts(pts)


def resample_arc_length(points, count, closed=False):
    """Uniform arc-length resampling to `count` points (deterministic)."""
    pts = _pts(points, 3 if closed else 2)
    count = max(2, int(count))
    seq = pts + [pts[0]] if closed else list(pts)
    segs = []
    total = 0.0
    for a, b in zip(seq, seq[1:]):
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        segs.append(ln)
        total += ln
    if total <= 0:
        raise ValueError("cannot resample a zero-length curve")
    out = []
    seg_i = 0
    seg_start = 0.0
    for k in range(count):
        target = total * k / float(count - 1 if not closed else count)
        while seg_i < len(segs) - 1 and seg_start + segs[seg_i] < target:
            seg_start += segs[seg_i]
            seg_i += 1
        ln = segs[seg_i]
        t = 0.0 if ln <= 0 else (target - seg_start) / ln
        a, b = seq[seg_i], seq[seg_i + 1]
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return _round_pts(out)


# ---------------------------------------------------------------------------
# Temporal motion curves (M1): easing evaluation + Catmull-Rom in time.
# Legacy named easings are a verbatim port of bridge._ease (byte-identical
# outputs); Bezier curves are additive via preset names or dict specs.
# ---------------------------------------------------------------------------

def legacy_ease(t, mode="ease_in_out"):
    """Polynomial easings ported verbatim from bridge._ease (pre-M1 behavior)."""
    t = max(0.0, min(1.0, float(t)))
    m = (mode or "ease_in_out").lower()
    if m == "linear":
        return t
    if m == "ease_in":
        return t * t
    if m == "ease_out":
        return 1.0 - (1.0 - t) * (1.0 - t)
    if m == "ease_in_out":
        return 2.0 * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 2) / 2.0
    if m == "overshoot":
        c1 = 1.70158
        c3 = c1 + 1.0
        return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)
    if m == "bounce":
        n1, d1 = 7.5625, 2.75
        if t < 1.0 / d1:
            return n1 * t * t
        if t < 2.0 / d1:
            t -= 1.5 / d1
            return n1 * t * t + 0.75
        if t < 2.5 / d1:
            t -= 2.25 / d1
            return n1 * t * t + 0.9375
        t -= 2.625 / d1
        return n1 * t * t + 0.984375
    return t


EASING_BEZIER_PRESETS = {
    "ease_in_bezier": (0.42, 0.0, 1.0, 1.0),
    "ease_out_bezier": (0.0, 0.0, 0.58, 1.0),
    "ease_in_out_bezier": (0.42, 0.0, 0.58, 1.0),
    "overshoot_bezier": (0.34, 1.56, 0.64, 1.0),
    # Animation-anatomy timing presets (absorbed from the Animation Anatomy
    # MCP bundle interpolator): animator shorthand usable anywhere an easing
    # name is accepted (rig keyframes, camera, morph, tween).
    "anticipation": (0.60, -0.35, 0.75, 0.05),   # pulls back before launching
    "snap_attack": (0.10, 0.90, 0.20, 1.00),     # fast explosive extension
    "heavy_settle": (0.22, 1.18, 0.36, 1.00),    # subtle overshoot & settle
    "blink_close": (0.55, 0.05, 0.95, 0.35),     # fast eyelid shut
    "blink_open": (0.15, 0.75, 0.35, 1.00),      # slower smooth eyelid open
}


def _bezier_component(t, c1, c2):
    u = 1.0 - t
    return 3.0 * u * u * t * c1 + 3.0 * u * t * t * c2 + t * t * t


def cubic_bezier_y(x, x1, y1, x2, y2):
    """CSS-style cubic-bezier easing: solve x(t)=x (bisection, deterministic),
    return y(t). Handles x must be in [0, 1]; y is unrestricted (overshoot)."""
    x1, y1, x2, y2 = float(x1), float(y1), float(x2), float(y2)
    if not (0.0 <= x1 <= 1.0 and 0.0 <= x2 <= 1.0):
        raise ValueError("bezier x handles must be in [0, 1], got (%s, %s)" % (x1, x2))
    x = max(0.0, min(1.0, float(x)))
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    t = x
    for _ in range(60):
        bx = _bezier_component(t, x1, x2)
        err = bx - x
        if abs(err) < 1e-10:
            break
        if err > 0:
            hi = t
        else:
            lo = t
        t = 0.5 * (lo + hi)
    return _bezier_component(t, y1, y2)


def evaluate_easing(spec, t):
    """Evaluate an easing spec at t.

    spec: legacy name (str) | "*_bezier" preset | None (-> legacy ease_in_out)
          | {"bezier": [[x1, y1], [x2, y2]] | [x1, y1, x2, y2]}
          | {"preset": "<name>"} / {"name": "<name>"}
    Legacy names keep byte-identical outputs vs the pre-M1 polynomial easings.
    Bezier y may overshoot [0, 1] by design (not clamped)."""
    t = float(t)
    if spec is None:
        return legacy_ease(t, "ease_in_out")
    if isinstance(spec, dict):
        if "bezier" in spec:
            b = spec["bezier"]
            if len(b) == 2:
                (x1, y1), (x2, y2) = b[0], b[1]
            elif len(b) == 4:
                x1, y1, x2, y2 = b
            else:
                raise ValueError("bezier spec needs [[x1,y1],[x2,y2]] or [x1,y1,x2,y2]")
            return cubic_bezier_y(t, float(x1), float(y1), float(x2), float(y2))
        name = spec.get("preset") or spec.get("name") or "ease_in_out"
        return evaluate_easing(str(name), t)
    m = str(spec).strip().lower()
    if m == "step_hold":
        return 0.0 if t < 1.0 else 1.0
    if m in EASING_BEZIER_PRESETS:
        x1, y1, x2, y2 = EASING_BEZIER_PRESETS[m]
        return cubic_bezier_y(t, x1, y1, x2, y2)
    return legacy_ease(t, m)


def catmull_rom_value(v0, v1, v2, v3, t):
    """Uniform Catmull-Rom interpolation between v1 (t=0) and v2 (t=1)."""
    t = float(t)
    t2 = t * t
    t3 = t2 * t
    return 0.5 * ((2.0 * v1) + (-v0 + v2) * t
                  + (2.0 * v0 - 5.0 * v1 + 4.0 * v2 - v3) * t2
                  + (-v0 + 3.0 * v1 - 3.0 * v2 + v3) * t3)


def sample_temporal_curve(keys, frame):
    """Sample a Catmull-Rom-in-time curve. keys: [{frame, value}] or
    [(frame, value)]; holds end values outside the key range. Velocity is
    C1-continuous at interior keys for uniform frame spacing."""
    norm = []
    for k in keys or []:
        if isinstance(k, dict):
            norm.append((int(k.get("frame", 0)), float(k.get("value", 0.0))))
        else:
            norm.append((int(k[0]), float(k[1])))
    if not norm:
        raise ValueError("sample_temporal_curve needs at least one key")
    norm.sort(key=lambda kv: kv[0])
    f = float(frame)
    if f <= norm[0][0]:
        return norm[0][1]
    if f >= norm[-1][0]:
        return norm[-1][1]

    def val(j):
        return norm[max(0, min(len(norm) - 1, j))][1]

    for i in range(len(norm) - 1):
        if norm[i][0] <= f <= norm[i + 1][0]:
            span = max(1, norm[i + 1][0] - norm[i][0])
            return catmull_rom_value(val(i - 1), val(i), val(i + 1), val(i + 2),
                                      (f - norm[i][0]) / float(span))
    return norm[-1][1]


# ---------------------------------------------------------------------------
# Closed-shape contour tracing (C2): pixel-boundary marching contours.
# Pure python over a flat row-major mask; contours follow pixel corners
# (clockwise for outers, counter for holes), then simplify + Chaikin smooth.
# ---------------------------------------------------------------------------

def trace_pixel_contours(mask, w, h):
    """Trace closed contours of a binary mask (flat row-major, truthy=filled).

    Returns a list of polygons (list of (x, y) pixel-corner tuples, no
    duplicated closing point). Holes appear as separate contours."""
    w = int(w); h = int(h)
    if len(mask) < w * h:
        raise ValueError("mask smaller than w*h")

    def filled(x, y):
        return 0 <= x < w and 0 <= y < h and bool(mask[y * w + x])

    edges = {}
    for y in range(h):
        for x in range(w):
            if not filled(x, y):
                continue
            if not filled(x, y - 1):
                edges.setdefault((x, y), []).append((x + 1, y))
            if not filled(x + 1, y):
                edges.setdefault((x + 1, y), []).append((x + 1, y + 1))
            if not filled(x, y + 1):
                edges.setdefault((x + 1, y + 1), []).append((x, y + 1))
            if not filled(x - 1, y):
                edges.setdefault((x, y + 1), []).append((x, y))

    def _subdir(d):
        dx, dy = d
        return [(-dy, dx), (dx, dy), (dy, -dx), (-dx, -dy)]  # right, straight, left, back (y-down)

    contours = []
    while edges:
        start = next(iter(edges))
        first = edges[start].pop(0)
        if not edges[start]:
            del edges[start]
        loop = [start, first]
        prev, cur = start, first
        incoming = (cur[0] - prev[0], cur[1] - prev[1])
        closed = False
        while True:
            if cur == loop[0]:
                closed = True
                break
            cand = edges.get(cur)
            if not cand:
                break
            nxt = None
            if len(cand) == 1:
                nxt = cand.pop(0)
            else:
                for want in _subdir(incoming):
                    for c in list(cand):
                        if (c[0] - cur[0], c[1] - cur[1]) == want:
                            nxt = c
                            cand.remove(c)
                            break
                    if nxt is not None:
                        break
                if nxt is None:
                    nxt = cand.pop(0)
            if not edges.get(cur):
                edges.pop(cur, None)
            incoming = (nxt[0] - cur[0], nxt[1] - cur[1])
            prev, cur = cur, nxt
            loop.append(cur)
            if len(loop) > 4 * w * h + 16:
                break
        if closed and len(loop) >= 4:
            contours.append(loop[:-1])
    return contours


def _rdp_open(pts, tol):
    if len(pts) <= 2:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    tol2 = float(tol) * float(tol)
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ax, ay = pts[a]
        bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        seg_len2 = dx * dx + dy * dy
        best_i, best_d = -1, -1.0
        for i in range(a + 1, b):
            px, py = pts[i]
            if seg_len2 <= 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = ((px - ax) * dx + (py - ay) * dy) / seg_len2
                t = max(0.0, min(1.0, t))
                qx, qy = ax + t * dx, ay + t * dy
                d = (px - qx) ** 2 + (py - qy) ** 2
            if d > best_d:
                best_d, best_i = d, i
        if best_i > 0 and best_d > tol2:
            keep[best_i] = True
            stack.append((a, best_i))
            stack.append((best_i, b))
    return [p for p, k in zip(pts, keep) if k]


def simplify_closed(points, tolerance=1.5):
    """Douglas-Peucker simplification for a closed polygon (list of (x, y))."""
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 4:
        return pts
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    anchor = max(range(len(pts)), key=lambda i: (pts[i][0] - cx) ** 2 + (pts[i][1] - cy) ** 2)
    rotated = pts[anchor:] + pts[:anchor]
    simp = _rdp_open(rotated + [rotated[0]], tolerance)
    return simp[:-1] if len(simp) > 1 else simp


def contours_to_svg_paths(mask, w, h, origin=(0.0, 0.0), scale=1.0,
                          tolerance=1.5, smooth_iterations=1):
    """Trace a binary mask into simplified, smoothed SVG path strings.

    Points are mapped by origin + point*scale (target canvas coords).
    All contours of one mask go into separate paths; combine them under
    one <path fill-rule="evenodd"> in SVG for correct holes."""
    paths = []
    for loop in trace_pixel_contours(mask, w, h):
        pts = simplify_closed(loop, tolerance)
        if len(pts) < 3:
            continue
        if smooth_iterations and int(smooth_iterations) > 0:
            pts = [(float(x), float(y)) for x, y in chaikin(pts, int(smooth_iterations), closed=True)]
        scaled = [(origin[0] + x * scale, origin[1] + y * scale) for x, y in pts]
        d = "M" + " L".join("%.1f,%.1f" % (x, y) for x, y in scaled) + " Z"
        paths.append(d)
    return paths


def polygon_area(points):
    """Signed area (shoelace) of a polygon; sign encodes winding."""
    total = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


# ---------------------------------------------------------------------------
# Spatial trajectories (M2), shape morphing (C4), curve/motion QA (C3/M3)
# ---------------------------------------------------------------------------

def normalize_path_points(spec):
    """Normalize a spatial path spec to ([(frame, x, y)...], constant_speed).

    spec: [[frame, x, y], ...] or {"points": [...], "constantSpeed": bool}."""
    constant = False
    pts = spec
    if isinstance(spec, dict):
        pts = spec.get("points") or []
        constant = bool(spec.get("constantSpeed", False))
    if not pts:
        raise ValueError("path spec needs at least one [frame, x, y] point")
    norm = []
    for p in pts:
        try:
            norm.append((int(p[0]), float(p[1]), float(p[2])))
        except Exception:
            raise ValueError("path points must be [frame, x, y], got %r" % (p,))
    norm.sort(key=lambda t: t[0])
    return norm, constant


def _cr_point(p0, p1, p2, p3, t):
    return (catmull_rom_value(p0[0], p1[0], p2[0], p3[0], t),
            catmull_rom_value(p0[1], p1[1], p2[1], p3[1], t))


def sample_spatial_path(spec, frame):
    """Sample (x, y) on a timed Catmull-Rom spatial path at `frame`.

    Default: CR interpolation in time per segment. constantSpeed=True:
    reparameterizes by arc length so motion covers the whole path at
    uniform speed over its full frame span (feet/hand trajectories)."""
    pts, constant = normalize_path_points(spec)
    if len(pts) == 1:
        return (pts[0][1], pts[0][2])
    f = float(frame)
    if f <= pts[0][0]:
        return (pts[0][1], pts[0][2])
    if f >= pts[-1][0]:
        return (pts[-1][1], pts[-1][2])

    def at(j):
        return pts[max(0, min(len(pts) - 1, j))]

    seg_i = 0
    for i in range(len(pts) - 1):
        if pts[i][0] <= f <= pts[i + 1][0]:
            seg_i = i
            break
    span = max(1, pts[seg_i + 1][0] - pts[seg_i][0])
    t = (f - pts[seg_i][0]) / float(span)

    if not constant:
        p0, p1, p2, p3 = at(seg_i - 1), at(seg_i), at(seg_i + 1), at(seg_i + 2)
        return _cr_point((p0[1], p0[2]), (p1[1], p1[2]), (p2[1], p2[2]), (p3[1], p3[2]), t)

    # Constant speed: dense CR polyline + arc-length lookup by time fraction.
    dense = []
    steps = 16
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
        for s in range(steps):
            dense.append(_cr_point((p0[1], p0[2]), (p1[1], p1[2]),
                                   (p2[1], p2[2]), (p3[1], p3[2]), s / float(steps)))
    dense.append((pts[-1][1], pts[-1][2]))
    lengths = []
    total = 0.0
    for a, b in zip(dense, dense[1:]):
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        lengths.append(ln)
        total += ln
    if total <= 0:
        return (pts[0][1], pts[0][2])
    target = total * max(0.0, min(1.0, (f - pts[0][0]) / float(max(1, pts[-1][0] - pts[0][0]))))
    acc = 0.0
    for i, ln in enumerate(lengths):
        if acc + ln >= target:
            tt = 0.0 if ln <= 0 else (target - acc) / ln
            a, b = dense[i], dense[i + 1]
            return (a[0] + (b[0] - a[0]) * tt, a[1] + (b[1] - a[1]) * tt)
        acc += ln
    return dense[-1]


def morph_polygons(points_a, points_b, t, samples=64, closed=True):
    """Morph between two polygons via arc-length resampling + alignment.

    Both shapes are resampled to `samples` points; for closed shapes the
    target rotation/winding minimizing total squared distance is chosen.
    Returns [[x, y], ...] at interpolation t (clamped 0..1)."""
    t = max(0.0, min(1.0, float(t)))
    samples = max(4, int(samples))
    a_pts = [(float(x), float(y)) for x, y in points_a]
    b_pts = [(float(x), float(y)) for x, y in points_b]
    if len(a_pts) < 2 or len(b_pts) < 2:
        raise ValueError("morph_polygons needs at least 2 points per shape")
    A = resample_arc_length(a_pts, samples, closed=closed)
    B = resample_arc_length(b_pts, samples, closed=closed)
    A = [(float(x), float(y)) for x, y in A]
    B = [(float(x), float(y)) for x, y in B]
    if closed:
        def _cost(cand):
            return sum((ax - bx) ** 2 + (ay - by) ** 2
                       for (ax, ay), (bx, by) in zip(A, cand))
        best, best_cost = None, None
        for rev in (False, True):
            cand0 = list(reversed(B)) if rev else list(B)
            for off in range(samples):
                cand = cand0[off:] + cand0[:off]
                c = _cost(cand)
                if best_cost is None or c < best_cost:
                    best, best_cost = cand, c
        B = best
    out = [(ax + (bx - ax) * t, ay + (by - ay) * t) for (ax, ay), (bx, by) in zip(A, B)]
    return _round_pts(out)


def tangent_jumps(points, closed=False):
    """Turning angles (degrees, 0=straight) at interior joins of a polyline."""
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 3:
        return []
    jumps = []
    idxs = range(len(pts)) if closed else range(1, len(pts) - 1)
    n = len(pts)
    for i in idxs:
        p_prev = pts[(i - 1) % n] if closed else pts[i - 1]
        p_cur = pts[i]
        p_next = pts[(i + 1) % n] if closed else pts[i + 1]
        v1 = (p_cur[0] - p_prev[0], p_cur[1] - p_prev[1])
        v2 = (p_next[0] - p_cur[0], p_next[1] - p_cur[1])
        n1 = math.hypot(*v1)
        n2 = math.hypot(*v2)
        if n1 <= 0 or n2 <= 0:
            jumps.append(0.0)
            continue
        cosang = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
        jumps.append(round(math.degrees(math.acos(cosang)), 2))
    return jumps


def max_tangent_jump(points, closed=False):
    jumps = tangent_jumps(points, closed=closed)
    return max(jumps) if jumps else 0.0


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def analyze_keyframe_motion(keyframes):
    """Velocity-spike QA over rig poses or flat (camera) keyframes.

    Rig mode (any key has "poses"): channels are "bone.property".
    Camera mode: channels are flat numeric keys (frame/easing/curve/path
    excluded). Returns {"channels": {name: {"maxJump", "spikes": [{frame,
    "jump"}]}}, "maxJump": overall_max} with velocities in value/frame."""
    kfs = sorted(keyframes or [], key=lambda k: int(k.get("frame", 0)))
    rig_mode = any(isinstance(k.get("poses"), dict) for k in kfs)
    channels = {}
    for k in kfs:
        f = int(k.get("frame", 0))
        if rig_mode:
            for bid, props in (k.get("poses") or {}).items():
                if not isinstance(props, dict):
                    continue
                for pk, pv in props.items():
                    if _is_number(pv):
                        channels.setdefault("%s.%s" % (bid, pk), []).append((f, float(pv)))
        else:
            for pk, pv in k.items():
                if pk in ("frame", "easing", "curve", "path") or not _is_number(pv):
                    continue
                channels.setdefault(str(pk), []).append((f, float(pv)))
    out_channels = {}
    overall = 0.0
    for name, samples in channels.items():
        samples.sort(key=lambda s: s[0])
        vels = []
        for (f0, v0), (f1, v1) in zip(samples, samples[1:]):
            df = f1 - f0
            if df > 0:
                vels.append((f1, (v1 - v0) / float(df)))
        spikes = []
        max_jump = 0.0
        for (fa, va), (fb, vb) in zip(vels, vels[1:]):
            jump = abs(vb - va)
            max_jump = max(max_jump, jump)
            spikes.append({"frame": int(fb), "jump": round(jump, 4)})
        overall = max(overall, max_jump)
        out_channels[name] = {"maxJump": round(max_jump, 4), "spikes": spikes}
    return {"channels": out_channels, "maxJump": round(overall, 4)}


def fit_text_size(current_size, measured_width, max_width):
    """Shrink-to-fit scaler for text auto-fit: returns current_size unchanged
    when the measured text already fits, else proportionally smaller (>=1)."""
    size = float(current_size)
    mw = float(measured_width or 0)
    maxw = float(max_width or 0)
    if size <= 0 or mw <= 0 or maxw <= 0 or mw <= maxw:
        return round(size, 2)
    return round(max(1.0, size * maxw / mw), 2)


def normalize_command(cmd):
    """Rewrite a curve-helper paint command into polyline/polygon/path ops.

    Handles: smooth_polyline, smoothed_polygon, bezier, arc, spiral, and the
    generic `smooth: true` flag on polyline/polygon. Unknown/other commands
    are returned unchanged (shallow copy). Raises ValueError on bad input."""
    if not isinstance(cmd, dict):
        raise ValueError("paint command must be an object")
    ctype = cmd.get("type")
    out = dict(cmd)

    if ctype == "bezier":
        out["ops"] = catmull_rom_ops(cmd.get("points"), closed=bool(cmd.get("closed", False)))
        out["type"] = "path"
        return out

    if ctype == "arc":
        out["points"] = arc_points(cmd.get("cx", 0), cmd.get("cy", 0), cmd.get("r", 0),
                                    cmd.get("start", 0), cmd.get("end", 360),
                                    cmd.get("segments"))
        out["type"] = "polygon" if cmd.get("fill") else "polyline"
        return out

    if ctype == "spiral":
        out["points"] = spiral_points(cmd.get("cx", 0), cmd.get("cy", 0),
                                       cmd.get("r0", 0), cmd.get("r1", 10),
                                       cmd.get("start", 0), cmd.get("turns", 1),
                                       cmd.get("segments"))
        out["type"] = "polygon" if cmd.get("fill") else "polyline"
        return out

    if ctype == "morph_polygon":
        out["points"] = morph_polygons(
            cmd.get("from") or cmd.get("pointsFrom"),
            cmd.get("to") or cmd.get("pointsTo"),
            float(cmd.get("t", 0.5)),
            samples=int(cmd.get("samples", 64)),
            closed=bool(cmd.get("closed", True)),
        )
        out["type"] = "polygon"
        return out

    if ctype in ("smooth_polyline", "smoothed_polygon") or cmd.get("smooth"):
        closed = bool(cmd.get("closed")) or ctype == "smoothed_polygon" or ctype == "polygon"
        iters = cmd.get("smoothIterations", cmd.get("iterations", 2))
        pts = chaikin(cmd.get("points"), iterations=iters, closed=closed)
        if cmd.get("stabilize"):
            pts = stabilize(pts, cmd.get("stabilizeAlpha", 0.35))
        out["points"] = pts
        if ctype == "smoothed_polygon" or ctype == "polygon" or cmd.get("fill"):
            out["type"] = "polygon"
        else:
            out["type"] = "polyline"
        return out

    return out
