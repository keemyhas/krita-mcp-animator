"""
fill_ops.py - Pure region segmentation + palette fill helpers (P3).

Qt-free and numpy-free so the segmentation core is unit-testable outside
Krita: two-pass union-find connected components over a binary mask,
per-region mean colors from an RGBA buffer, nearest-palette snapping, and
limited BFS growth of region labels into ink pixels (fill tucked 1-2px
under line art, per studio practice).
"""


def segment_regions(mask, w, h):
    """Two-pass union-find segmentation (4-connectivity) of truthy mask cells.

    Returns (labels, count): labels is a list[int] of len w*h with 0 for
    background and 1..count for regions in first-occurrence scan order."""
    w = int(w)
    h = int(h)
    if len(mask) < w * h:
        raise ValueError("mask smaller than w*h")
    labels = [0] * (w * h)
    parent = [0]  # 1-based provisional labels; parent[i] = union parent of i

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:
            nxt = parent[a]
            parent[a] = root
            a = nxt
        return root

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    next_label = 1
    for y in range(h):
        row = y * w
        for x in range(w):
            i = row + x
            if not mask[i]:
                continue
            neigh = []
            if x > 0 and labels[i - 1]:
                neigh.append(labels[i - 1])
            if y > 0 and labels[i - w]:
                neigh.append(labels[i - w])
            if not neigh:
                labels[i] = next_label
                parent.append(next_label)
                next_label += 1
            else:
                labels[i] = neigh[0]
                for other in neigh[1:]:
                    union(neigh[0], other)

    # Second pass: resolve roots and compact labels in scan order.
    remap = {}
    count = 0
    for i in range(w * h):
        lab = labels[i]
        if lab:
            root = find(lab)
            if root not in remap:
                count += 1
                remap[root] = count
            labels[i] = remap[root]
    return labels, count


def region_means(labels, rgba_buf, w, h):
    """Mean (r, g, b) per label from a flat RGBA byte buffer."""
    sums = {}
    for i, lab in enumerate(labels):
        if not lab:
            continue
        o = i * 4
        acc = sums.get(lab)
        if acc is None:
            sums[lab] = [rgba_buf[o], rgba_buf[o + 1], rgba_buf[o + 2], 1]
        else:
            acc[0] += rgba_buf[o]
            acc[1] += rgba_buf[o + 1]
            acc[2] += rgba_buf[o + 2]
            acc[3] += 1
    return {
        lab: (round(s[0] / s[3]), round(s[1] / s[3]), round(s[2] / s[3]))
        for lab, s in sums.items()
    }


def region_dominant_means(labels, rgba_buf, w, h, sat_threshold=40, min_fraction=0.05):
    """Per-region color from saturated pixels when they cover enough of the
    region (color strokes on paper), else the plain mean. This mirrors how
    colorize strokes indicate intent: a sparse red scribble on white should
    snap red, not the white-dominated mean."""
    all_acc = {}
    col_acc = {}
    for i, lab in enumerate(labels):
        if not lab:
            continue
        o = i * 4
        r, g, b = rgba_buf[o], rgba_buf[o + 1], rgba_buf[o + 2]
        acc = all_acc.setdefault(lab, [0, 0, 0, 0])
        acc[0] += r; acc[1] += g; acc[2] += b; acc[3] += 1
        if max(r, g, b) - min(r, g, b) > sat_threshold:
            cacc = col_acc.setdefault(lab, [0, 0, 0, 0])
            cacc[0] += r; cacc[1] += g; cacc[2] += b; cacc[3] += 1
    out = {}
    for lab, acc in all_acc.items():
        cacc = col_acc.get(lab)
        if cacc and cacc[3] >= max(8, min_fraction * acc[3]):
            out[lab] = (round(cacc[0] / cacc[3]), round(cacc[1] / cacc[3]), round(cacc[2] / cacc[3]))
        else:
            out[lab] = (round(acc[0] / acc[3]), round(acc[1] / acc[3]), round(acc[2] / acc[3]))
    return out


def nearest_palette_index(mean, palette_rgb):
    """Index of the palette color nearest to mean (squared RGB distance)."""
    best_i, best_d = 0, None
    for i, pc in enumerate(palette_rgb):
        d = (mean[0] - pc[0]) ** 2 + (mean[1] - pc[1]) ** 2 + (mean[2] - pc[2]) ** 2
        if best_d is None or d < best_d:
            best_i, best_d = i, d
    return best_i


def grow_labels(labels, w, h, ink_mask, grow):
    """Grow region labels into ink pixels by up to `grow` BFS steps.

    Ink pixels within `grow` steps of a region take that region's label
    (fill tucked under the ink edge); deeper ink stays 0. Deterministic:
    seeds are taken in scan order."""
    result = list(labels)
    grow = max(0, int(grow))
    if grow <= 0:
        return result

    def neighbors(i):
        x = i % w
        y = i // w
        if x > 0:
            yield i - 1
        if x + 1 < w:
            yield i + 1
        if y > 0:
            yield i - w
        if y + 1 < h:
            yield i + w

    frontier = []
    for i, lab in enumerate(result):
        if lab and any(ink_mask[n] and not result[n] for n in neighbors(i)):
            frontier.append((i, lab))
    for _ in range(grow):
        if not frontier:
            break
        nxt = []
        for i, lab in frontier:
            for n in neighbors(i):
                if ink_mask[n] and not result[n]:
                    result[n] = lab
                    nxt.append((n, lab))
        frontier = nxt
    return result
