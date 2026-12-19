"""
bridge.py - Krita 5 MCP Bridge Plugin

Provides a local HTTP JSON API for controlling Krita from external tools.
All Krita/Qt GUI operations are marshalled onto the Qt main thread via a
queue + QTimer pump. The HTTP server runs in a daemon thread.
"""

import base64
import collections
import contextlib
import io
import json
import math
import os
import queue
import random
import subprocess
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from krita import Krita, Extension, InfoObject

from PyQt5.QtCore import QTimer, Qt, QByteArray
from PyQt5.QtGui import (
    QImage,
    QPainter,
    QPainterPath,
    QColor,
    QPen,
    QBrush,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QRadialGradient,
    QPolygonF,
)
from PyQt5.QtCore import QPointF, QRectF

import PyQt5.QtCore as QtCore
import PyQt5.QtGui as QtGui
import PyQt5.QtWidgets as QtWidgets


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

HOST = "127.0.0.1"
PORT = 5678
BRIDGE_VERSION = "1.5.5"
MAIN_THREAD_TIMEOUT = 120.0
TIMER_INTERVAL_MS = 20

try:
    from .safety import (
        BridgeHttpError,
        CheckpointManager,
        PythonExecutionGate,
        history_action as _safety_history_action,
        is_python_enabled as _is_python_enabled,
    )
    from .layer_anim_ops import (
        layer_reorder as _ops_layer_reorder,
        layer_transform as _ops_layer_transform,
        timeline_playback as _ops_timeline_playback,
    )
    from .visual_qa import (
        CanvasCompareStore,
        capture_canvas_enhanced as _qa_capture_canvas,
        render_contact_sheet as _qa_render_contact_sheet,
        validate_project as _qa_validate_project,
    )
    from .render_jobs import RenderJobManager
    from .curve_ops import (
        normalize_command as _normalize_curve_command,
        evaluate_easing as _curve_evaluate_easing,
        fit_text_size as _fit_text_size,
    )
    from .pass_export import PassExportManager
    from .rig_jobs import RigJobManager
except Exception:
    from safety import (
        BridgeHttpError,
        CheckpointManager,
        PythonExecutionGate,
        history_action as _safety_history_action,
        is_python_enabled as _is_python_enabled,
    )
    from layer_anim_ops import (
        layer_reorder as _ops_layer_reorder,
        layer_transform as _ops_layer_transform,
        timeline_playback as _ops_timeline_playback,
    )
    from visual_qa import (
        CanvasCompareStore,
        capture_canvas_enhanced as _qa_capture_canvas,
        render_contact_sheet as _qa_render_contact_sheet,
        validate_project as _qa_validate_project,
    )
    from render_jobs import RenderJobManager
    from curve_ops import (
        normalize_command as _normalize_curve_command,
        evaluate_easing as _curve_evaluate_easing,
        fit_text_size as _fit_text_size,
    )
    from pass_export import PassExportManager
    from rig_jobs import RigJobManager

_CHECKPOINT_MANAGER = CheckpointManager()
_PYTHON_GATE = PythonExecutionGate()
_COMPARE_STORE = CanvasCompareStore()
_RENDER_MANAGER = RenderJobManager()
_PASS_MANAGER = PassExportManager()
_RIG_MANAGER = RigJobManager()


@contextlib.contextmanager
def _batchmode_guard(doc):
    prev = None
    try:
        if hasattr(doc, "batchmode"):
            prev = bool(doc.batchmode())
    except Exception:
        prev = None
    try:
        doc.setBatchmode(True)
    except Exception:
        pass
    try:
        yield
    finally:
        if prev is not None:
            try:
                doc.setBatchmode(prev)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Color parsing helper
# ---------------------------------------------------------------------------

def parse_qcolor(hex_str):
    """Parse a hex color string into a QColor.

    Supports:
      - "#RGB"
      - "#RRGGBB"
      - "#RRGGBBAA"
      - "transparent"
      - None -> transparent
    """
    if hex_str is None:
        return QColor(0, 0, 0, 0)
    if isinstance(hex_str, QColor):
        return QColor(hex_str)
    s = str(hex_str).strip()
    if s.lower() == "transparent":
        return QColor(0, 0, 0, 0)
    if s.startswith("#"):
        s = s[1:]
    if len(s) == 3:
        r = int(s[0] * 2, 16)
        g = int(s[1] * 2, 16)
        b = int(s[2] * 2, 16)
        return QColor(r, g, b, 255)
    if len(s) == 6:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return QColor(r, g, b, 255)
    if len(s) == 8:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        a = int(s[6:8], 16)
        return QColor(r, g, b, a)
    # Fallback: try QColor constructor
    c = QColor(hex_str)
    if c.isValid():
        return c
    return QColor(0, 0, 0, 255)


_IMAGE_CACHE = collections.OrderedDict()
_IMAGE_CACHE_MAX = 48


def _key_out_background_qimage(qimg, color="auto", tolerance=36, feather=18, auto_trim=False, mode="flood", seed_points=None):
    """Background removal supporting 'flood' (border flood-fill preserving internal whites)
    and 'chroma' (global chroma-key with spill suppression for green/magenta/blue screens).
    """
    img = qimg.convertToFormat(QImage.Format_ARGB32).copy()
    w = img.width()
    h = img.height()
    if w <= 0 or h <= 0:
        return img

    ptr = img.bits()
    ptr.setsize(img.byteCount())
    buf = bytearray(ptr)

    # Sample reference background color (auto = average of 4 corners)
    if not color or str(color).lower() == "auto":
        corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
        sr = sg = sb = 0
        for cx, cy in corners:
            idx = (cy * w + cx) * 4
            sb += buf[idx]
            sg += buf[idx + 1]
            sr += buf[idx + 2]
        ref_b, ref_g, ref_r = sb // 4, sg // 4, sr // 4
    else:
        qc = parse_qcolor(color)
        ref_r, ref_g, ref_b = qc.red(), qc.green(), qc.blue()

    tol = max(1, int(tolerance or 36))
    fth = max(0, int(feather or 18))
    soft_lim = tol + fth

    def dist_at(p):
        idx = p * 4
        db = buf[idx] - ref_b
        dg = buf[idx + 1] - ref_g
        dr = buf[idx + 2] - ref_r
        return int(math.sqrt(dr * dr + dg * dg + db * db))

    if str(mode or "flood").lower() == "chroma":
        # Global chroma-key (ideal for solid #00FF00 / #FF00FF studio sprites — clears gaps between limbs too!)
        is_green_screen = ref_g > ref_r + 40 and ref_g > ref_b + 40
        for p in range(w * h):
            idx = p * 4
            d = dist_at(p)
            if d <= tol:
                buf[idx + 3] = 0
            elif d <= soft_lim:
                ratio = (d - tol) / float(max(1, fth))
                buf[idx + 3] = int(buf[idx + 3] * ratio)
                if is_green_screen:
                    # Mild green spill suppression on semi-transparent boundary pixels
                    rb_avg = (buf[idx] + buf[idx + 2]) // 2
                    if buf[idx + 1] > rb_avg:
                        buf[idx + 1] = int(rb_avg + (buf[idx + 1] - rb_avg) * ratio)
    else:
        visited = bytearray(w * h)
        dq = collections.deque()

        # Seed from all 4 borders plus optional interior seed_points
        for x in range(w):
            for y in (0, h - 1):
                p = y * w + x
                if not visited[p]:
                    d = dist_at(p)
                    if d <= soft_lim:
                        visited[p] = 1
                        dq.append((p, d))
        for y in range(1, h - 1):
            for x in (0, w - 1):
                p = y * w + x
                if not visited[p]:
                    d = dist_at(p)
                    if d <= soft_lim:
                        visited[p] = 1
                        dq.append((p, d))
        for sp in (seed_points or []):
            sx, sy = int(sp[0]), int(sp[1])
            if 0 <= sx < w and 0 <= sy < h:
                p = sy * w + sx
                if not visited[p]:
                    d = dist_at(p)
                    if d <= soft_lim:
                        visited[p] = 1
                        dq.append((p, d))

        while dq:
            p, d = dq.popleft()
            idx = p * 4
            if d <= tol:
                buf[idx + 3] = 0
                x = p % w
                y = p // w
                if x > 0:
                    np = p - 1
                    if not visited[np]:
                        nd = dist_at(np)
                        if nd <= soft_lim:
                            visited[np] = 1
                            dq.append((np, nd))
                if x + 1 < w:
                    np = p + 1
                    if not visited[np]:
                        nd = dist_at(np)
                        if nd <= soft_lim:
                            visited[np] = 1
                            dq.append((np, nd))
                if y > 0:
                    np = p - w
                    if not visited[np]:
                        nd = dist_at(np)
                        if nd <= soft_lim:
                            visited[np] = 1
                            dq.append((np, nd))
                if y + 1 < h:
                    np = p + w
                    if not visited[np]:
                        nd = dist_at(np)
                        if nd <= soft_lim:
                            visited[np] = 1
                            dq.append((np, nd))
            else:
                ratio = (d - tol) / float(max(1, fth))
                buf[idx + 3] = int(buf[idx + 3] * ratio)

    out = QImage(bytes(buf), w, h, w * 4, QImage.Format_ARGB32).copy()
    if auto_trim:
        min_x, min_y, max_x, max_y = w, h, -1, -1
        for y in range(h):
            row = y * w * 4
            for x in range(w):
                if buf[row + x * 4 + 3] > 10:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    if y > max_y:
                        max_y = y
        if max_x >= min_x and max_y >= min_y:
            out = out.copy(min_x, min_y, max_x - min_x + 1, max_y - min_y + 1)
    return out


def _load_cached_image(file_path, crop=None, key_bg=None):
    if not file_path or not os.path.exists(file_path):
        raise RuntimeError("Image file not found: %s" % file_path)
    mtime = os.path.getmtime(file_path)
    crop_key = tuple(int(v) for v in crop) if crop else None
    kb_key = None
    if key_bg:
        if isinstance(key_bg, dict):
            sp = tuple(tuple(int(c) for c in pt) for pt in (key_bg.get("seedPoints") or []))
            kb_key = (
                str(key_bg.get("color", "auto")),
                int(key_bg.get("tolerance", 36)),
                int(key_bg.get("feather", 18)),
                bool(key_bg.get("autoTrim", False)),
                str(key_bg.get("mode", "flood")),
                sp,
            )
        else:
            kb_key = ("auto", 36, 18, False, "flood", ())
    cache_key = (os.path.abspath(file_path), mtime, crop_key, kb_key)
    cached = _IMAGE_CACHE.get(cache_key)
    if cached is not None:
        _IMAGE_CACHE.move_to_end(cache_key)
        return cached

    img = QImage(file_path)
    if img.isNull():
        raise RuntimeError("Failed to decode image: %s" % file_path)
    if crop_key and len(crop_key) == 4:
        img = img.copy(crop_key[0], crop_key[1], crop_key[2], crop_key[3])
    if kb_key is not None:
        img = _key_out_background_qimage(img, kb_key[0], kb_key[1], kb_key[2], kb_key[3], kb_key[4], kb_key[5])
    else:
        img = img.convertToFormat(QImage.Format_ARGB32)

    _IMAGE_CACHE[cache_key] = img
    while len(_IMAGE_CACHE) > _IMAGE_CACHE_MAX:
        _IMAGE_CACHE.popitem(last=False)
    return img


def _extract_sprite(sourcePath, outPath, crop, keyColor, tolerance, feather, autoTrim, previewMaxWidth, mode="flood", seedPoints=None):
    img = _load_cached_image(
        sourcePath,
        crop=crop,
        key_bg={
            "color": keyColor or "auto",
            "tolerance": tolerance,
            "feather": feather,
            "autoTrim": autoTrim,
            "mode": mode or "flood",
            "seedPoints": seedPoints or [],
        },
    )
    os.makedirs(os.path.dirname(os.path.abspath(outPath)), exist_ok=True)
    if not img.save(outPath, "PNG"):
        raise RuntimeError("Failed to save extracted sprite to %s" % outPath)

    prev = img
    mw = int(previewMaxWidth or 512)
    if prev.width() > mw:
        prev = prev.scaledToWidth(mw, Qt.SmoothTransformation)
    # Composite preview on subtle checkerboard so transparency is visually obvious
    cb = QImage(prev.width(), prev.height(), QImage.Format_ARGB32)
    p = QPainter(cb)
    tile = 16
    for y in range(0, prev.height(), tile):
        for x in range(0, prev.width(), tile):
            c = QColor(225, 229, 235) if ((x // tile + y // tile) % 2 == 0) else QColor(198, 204, 212)
            p.fillRect(x, y, tile, tile, c)
    p.drawImage(0, 0, prev)
    p.end()
    ba = QByteArray()
    qbuf = QtCore.QBuffer(ba)
    qbuf.open(QtCore.QIODevice.WriteOnly)
    cb.save(qbuf, "PNG")
    qbuf.close()
    b64 = base64.b64encode(bytes(ba)).decode("ascii")
    return {
        "ok": True,
        "sourcePath": sourcePath,
        "outPath": outPath,
        "width": img.width(),
        "height": img.height(),
        "base64Png": b64,
    }


def _composite_grade(layerName, vignetteStrength, vignetteColor, lightColor, lightX, lightY, lightRadius, grainStrength, blurLayerName, blurRadius):
    app = _get_app()
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")

    if blurLayerName and blurRadius and float(blurRadius) > 0:
        bl = _find_layer(doc, blurLayerName)
        if bl is not None:
            flt = app.filter("gaussian blur")
            if flt is not None:
                cfg = flt.configuration()
                cfg.setProperty("horizRadius", float(blurRadius))
                cfg.setProperty("vertRadius", float(blurRadius))
                cfg.setProperty("lockAspect", True)
                flt.setConfiguration(cfg)
                flt.apply(bl, 0, 0, doc.width(), doc.height())

    lname = layerName or "Composite_Grade_FX"
    layer = _find_layer(doc, lname)
    if layer is None or layer.type() != "paintlayer":
        layer = doc.createNode(lname, "paintlayer")
        doc.rootNode().addChildNode(layer, None)

    w, h = doc.width(), doc.height()
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)

    # Atmospheric key light wash
    if lightColor:
        lx = w * 0.5 if lightX is None else float(lightX)
        ly = h * 0.15 if lightY is None else float(lightY)
        lr = max(w, h) * 0.7 if lightRadius is None else float(lightRadius)
        lc = parse_qcolor(lightColor)
        lc0 = QColor(lc.red(), lc.green(), lc.blue(), lc.alpha())
        lc1 = QColor(lc.red(), lc.green(), lc.blue(), 0)
        grad = QRadialGradient(lx, ly, lr)
        grad.setColorAt(0.0, lc0)
        grad.setColorAt(1.0, lc1)
        painter.fillRect(0, 0, w, h, QBrush(grad))

    # Cinematic edge vignette
    vs = float(vignetteStrength or 0.0)
    if vs > 0.0:
        vc = parse_qcolor(vignetteColor or "#0B1020")
        rad = math.hypot(w * 0.5, h * 0.5)
        grad = QRadialGradient(w * 0.5, h * 0.5, rad)
        grad.setColorAt(0.0, QColor(vc.red(), vc.green(), vc.blue(), 0))
        grad.setColorAt(0.58, QColor(vc.red(), vc.green(), vc.blue(), 0))
        grad.setColorAt(1.0, QColor(vc.red(), vc.green(), vc.blue(), int(min(1.0, vs) * 235)))
        painter.fillRect(0, 0, w, h, QBrush(grad))

    painter.end()

    # Optional subtle anime film grain overlay
    gs = float(grainStrength or 0.0)
    ptr = img.bits()
    ptr.setsize(img.byteCount())
    if gs > 0.0:
        buf = bytearray(ptr)
        rng = random.Random(42)
        amp = int(min(0.2, gs) * 255)
        # Fast 2x2 subtle grain blocks for crisp organic texture with low CPU overhead
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                g = rng.randint(-amp, amp)
                if g == 0:
                    continue
                val = 255 if g > 0 else 0
                a = abs(g)
                for dy in (0, 1):
                    yy = y + dy
                    if yy >= h:
                        continue
                    row = yy * w * 4
                    for dx in (0, 1):
                        xx = x + dx
                        if xx >= w:
                            continue
                        idx = row + xx * 4
                        if buf[idx + 3] == 0:
                            buf[idx] = val
                            buf[idx + 1] = val
                            buf[idx + 2] = val
                            buf[idx + 3] = a
        data = bytes(buf)
    else:
        data = bytes(ptr)

    layer.setPixelData(data, 0, 0, w, h)
    doc.refreshProjection()
    doc.waitForDone()
    return {
        "ok": True,
        "layer": layer.name(),
        "vignetteStrength": vs,
        "grainStrength": gs,
        "blurredLayer": blurLayerName if (blurLayerName and blurRadius) else None,
    }


# ---------------------------------------------------------------------------
# Main-thread dispatcher
# ---------------------------------------------------------------------------

class MainThreadDispatcher:
    """Marshals callables onto the Qt main thread using a queue + QTimer."""

    def __init__(self):
        self._queue = queue.Queue()
        self._timer = None

    def start(self):
        if self._timer is not None:
            return
        self._timer = QTimer()
        self._timer.setInterval(TIMER_INTERVAL_MS)
        self._timer.timeout.connect(self._drain)
        self._timer.start()

    def stop(self):
        if self._timer is not None:
            try:
                self._timer.stop()
            except Exception:
                pass
            self._timer = None

    def _drain(self):
        # Process everything currently queued, but bound the work per tick
        # so we don't starve the event loop.
        processed = 0
        while processed < 64:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            fn, args, result_box, done_event = item
            try:
                data = fn(*args)
                result_box["ok"] = True
                result_box["data"] = data
            except BridgeHttpError as exc:
                result_box["ok"] = False
                result_box["http_error"] = exc
                result_box["error"] = exc.message
                result_box["traceback"] = ""
            except Exception as exc:
                result_box["ok"] = False
                result_box["error"] = str(exc)
                result_box["traceback"] = traceback.format_exc()
            finally:
                done_event.set()
            processed += 1

    def call(self, fn, *args, timeout=MAIN_THREAD_TIMEOUT):
        """Run fn(*args) on the main thread and return its result.

        Raises BridgeHttpError or RuntimeError on timeout or if fn raised.
        """
        result_box = {}
        done_event = threading.Event()
        self._queue.put((fn, args, result_box, done_event))
        if not done_event.wait(timeout):
            raise RuntimeError(
                "Timed out waiting for main thread after %.1fs" % timeout
            )
        if not result_box.get("ok"):
            http_err = result_box.get("http_error")
            if http_err is not None:
                raise http_err
            err = result_box.get("error", "Unknown error")
            tb = result_box.get("traceback", "")
            raise RuntimeError("%s\n%s" % (err, tb))
        return result_box.get("data")


# ---------------------------------------------------------------------------
# Krita helpers (all called on main thread)
# ---------------------------------------------------------------------------

def _get_app():
    return Krita.instance()


def _get_active_doc():
    app = _get_app()
    return app.activeDocument()


def _find_layer_recursive(layers, name):
    """Recursively find a layer by name in a list of layers."""
    for layer in layers:
        if layer.name() == name:
            return layer
        children = layer.childNodes()
        if children:
            found = _find_layer_recursive(children, name)
            if found is not None:
                return found
    return None


def _find_layer(doc, name):
    if doc is None:
        return None
    root = doc.rootNode()
    if root is None:
        return None
    return _find_layer_recursive(root.childNodes(), name)


def _layer_to_dict(layer):
    bounds = layer.bounds()
    return {
        "name": layer.name(),
        "type": layer.type(),
        "visible": bool(layer.visible()),
        "opacity": int(layer.opacity()),
        "blendingMode": layer.blendingMode(),
        "bounds": {
            "x": int(bounds.x()),
            "y": int(bounds.y()),
            "width": int(bounds.width()),
            "height": int(bounds.height()),
        },
        "children": [_layer_to_dict(c) for c in layer.childNodes()],
    }


def _ensure_window_for_doc(doc):
    """Make sure the document has a view in the active window."""
    app = _get_app()
    window = app.activeWindow()
    if window is None:
        # Try to create a window
        try:
            window = app.createWindow()
        except Exception:
            window = None
    if window is not None:
        try:
            window.addView(doc)
        except Exception:
            pass
    return window


def _create_document(name, width, height, resolution, colorModel, colorDepth, bgColor):
    app = _get_app()
    doc = app.createDocument(
        int(width),
        int(height),
        name,
        colorModel,
        colorDepth,
        "",
        float(resolution),
    )
    if doc is None:
        raise RuntimeError("Failed to create document")

    # Fill background layer (or clear to transparent when requested)
    if bgColor is not None:
        is_trans = str(bgColor).lower() == "transparent"
        color = QColor(0, 0, 0, 0) if is_trans else parse_qcolor(bgColor)
        root = doc.rootNode()
        bg_layer = None
        if root is not None:
            for c in root.childNodes():
                if c.type() == "paintlayer":
                    bg_layer = c
                    break
        if bg_layer is not None:
            img = QImage(doc.width(), doc.height(), QImage.Format_ARGB32)
            img.fill(color)
            ptr = img.bits()
            ptr.setsize(img.byteCount())
            data = bytes(ptr)
            bg_layer.setPixelData(
                data, 0, 0, img.width(), img.height()
            )

    _ensure_window_for_doc(doc)
    doc.refreshProjection()
    doc.waitForDone()
    return doc


def _open_document(path):
    app = _get_app()
    doc = app.openDocument(path)
    if doc is None:
        raise RuntimeError("Failed to open document: %s" % path)
    _ensure_window_for_doc(doc)
    doc.refreshProjection()
    doc.waitForDone()
    return doc


def _export_document(path, fmt):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    fmt_l = (fmt or "").lower()
    if path.lower().endswith(".kra") or fmt_l == "kra":
        ok = doc.saveAs(path)
        if not ok:
            raise RuntimeError("saveAs failed for %s" % path)
        return {"ok": True, "path": path, "format": "kra"}
    with _batchmode_guard(doc):
        info = InfoObject()
        ok = doc.exportImage(path, info)
    if not ok:
        raise RuntimeError("exportImage failed for %s" % path)
    return {"ok": True, "path": path, "format": fmt_l or "png"}


def _capture_canvas(maxWidth, outPath):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    w = doc.width()
    h = doc.height()
    img = doc.projection(0, 0, w, h)
    if img is None:
        raise RuntimeError("Failed to get projection")
    img = img.copy()
    if maxWidth and img.width() > int(maxWidth):
        new_w = int(maxWidth)
        new_h = max(1, int(round(img.height() * (new_w / float(img.width())))))
        img = img.scaled(
            new_w, new_h, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
    if outPath is None:
        fd, outPath = tempfile.mkstemp(prefix="krita_capture_", suffix=".png")
        os.close(fd)
    ok = img.save(outPath, "PNG")
    if not ok:
        raise RuntimeError("Failed to save capture to %s" % outPath)
    # Read back bytes for base64
    with open(outPath, "rb") as f:
        raw = f.read()
    b64 = base64.b64encode(raw).decode("ascii")
    return {
        "path": outPath,
        "width": img.width(),
        "height": img.height(),
        "base64Png": b64,
    }


def _apply_layer_props(layer, visible=None, opacity=None, blendingMode=None, inheritAlpha=None, alphaLock=None, colorLabel=None):
    if visible is not None:
        layer.setVisible(bool(visible))
    if opacity is not None:
        layer.setOpacity(int(opacity))
    if blendingMode is not None:
        layer.setBlendingMode(str(blendingMode))
    if inheritAlpha is not None and hasattr(layer, "setInheritAlpha"):
        layer.setInheritAlpha(bool(inheritAlpha))
    if alphaLock is not None and hasattr(layer, "setAlphaLocked"):
        layer.setAlphaLocked(bool(alphaLock))
    if colorLabel is not None and hasattr(layer, "setColorLabel"):
        layer.setColorLabel(int(colorLabel))


def _layer_manage(
    action,
    name,
    layerType,
    parentName,
    newName,
    visible,
    opacity,
    blendingMode,
    inheritAlpha=None,
    alphaLock=None,
    colorLabel=None,
    clipLayerName=None,
    clipBlendingMode=None,
):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    root = doc.rootNode()
    if root is None:
        raise RuntimeError("Document has no root node")

    if action == "create":
        parent = root
        if parentName:
            p = _find_layer(doc, parentName)
            if p is None:
                raise RuntimeError("Parent layer not found: %s" % parentName)
            parent = p
        lt = (layerType or "paintlayer").lower()
        if lt in ("paintlayer", "vectorlayer", "grouplayer", "filllayer"):
            layer = doc.createNode(name or lt, lt)
        else:
            raise RuntimeError("Unsupported layerType: %s" % layerType)
        parent.addChildNode(layer, None)
        _apply_layer_props(layer, visible, opacity, blendingMode, inheritAlpha, alphaLock, colorLabel)
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": "create", "name": layer.name()}

    if action == "delete":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        layer.remove()
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": "delete", "name": name}

    if action == "update":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        if newName is not None:
            layer.setName(str(newName))
        _apply_layer_props(layer, visible, opacity, blendingMode, inheritAlpha, alphaLock, colorLabel)
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": "update", "name": layer.name()}

    if action == "set_active":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        doc.setActiveNode(layer)
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": "set_active", "name": layer.name()}

    if action == "duplicate":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        dup = layer.duplicate()
        if newName:
            dup.setName(str(newName))
        parent = layer.parentNode() or root
        parent.addChildNode(dup, layer)
        _apply_layer_props(dup, visible, opacity, blendingMode, inheritAlpha, alphaLock, colorLabel)
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": "duplicate", "name": dup.name()}

    if action == "merge_down":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        merged = layer.mergeDown()
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": "merge_down", "name": merged.name() if merged else name}

    if action == "create_clipping_group":
        base_layer = _find_layer(doc, name)
        if base_layer is None:
            raise RuntimeError("Base layer not found: %s" % name)
        parent = base_layer.parentNode() or root
        grp_name = newName or ("%s_ClipGroup" % base_layer.name())
        grp = doc.createNode(grp_name, "grouplayer")
        parent.addChildNode(grp, base_layer)
        # Move base_layer into grp by duplicating then removing original (safe across Krita 5 builds)
        base_copy = base_layer.duplicate()
        base_copy.setName(base_layer.name())
        grp.addChildNode(base_copy, None)
        base_layer.remove()
        clip_name = clipLayerName or ("%s_Clip" % base_copy.name())
        clip_layer = doc.createNode(clip_name, "paintlayer")
        grp.addChildNode(clip_layer, base_copy)
        clip_layer.setInheritAlpha(True)
        if clipBlendingMode:
            clip_layer.setBlendingMode(str(clipBlendingMode))
        elif blendingMode:
            clip_layer.setBlendingMode(str(blendingMode))
        if opacity is not None:
            clip_layer.setOpacity(int(opacity))
        if colorLabel is not None and hasattr(grp, "setColorLabel"):
            grp.setColorLabel(int(colorLabel))
        doc.setActiveNode(clip_layer)
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "create_clipping_group",
            "groupName": grp.name(),
            "baseLayer": base_copy.name(),
            "clipLayer": clip_layer.name(),
            "inheritAlpha": True,
        }

    raise RuntimeError("Unknown action: %s" % action)


def _mask_add(layerName, maskType, maskName, filterName, filterConfig, commands):
    app = _get_app()
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    layer = _find_layer(doc, layerName)
    if layer is None:
        raise RuntimeError("Layer not found: %s" % layerName)
    mt = (maskType or "transparencymask").lower()
    if mt == "transparencymask":
        mname = maskName or ("%s_Mask" % layer.name())
        mask = doc.createTransparencyMask(mname)
        layer.addChildNode(mask, None)
        if commands:
            w = doc.width()
            h = doc.height()
            img = QImage(w, h, QImage.Format_Grayscale8)
            img.fill(255)
            # Paint commands on ARGB32 then convert to Grayscale8 for clean anti-aliased gradients/shapes
            rgba = QImage(w, h, QImage.Format_ARGB32)
            rgba.fill(QColor(255, 255, 255, 255))
            painter = QPainter(rgba)
            painter.setRenderHint(QPainter.Antialiasing, True)
            try:
                _apply_paint_commands(painter, commands)
            finally:
                painter.end()
            gray = rgba.convertToFormat(QImage.Format_Grayscale8)
            ptr = gray.bits()
            ptr.setsize(gray.byteCount())
            mask.setPixelData(bytes(ptr), 0, 0, w, h)
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "layer": layer.name(), "maskName": mask.name(), "maskType": "transparencymask"}

    if mt == "filtermask":
        if not filterName:
            raise RuntimeError("Missing 'filterName' for filtermask")
        flt = app.filter(filterName)
        if flt is None:
            raise RuntimeError("Filter not found: %s" % filterName)
        cfg = flt.configuration()
        for k, v in (filterConfig or {}).items():
            try:
                cfg.setProperty(k, v)
            except Exception:
                pass
        flt.setConfiguration(cfg)
        mname = maskName or ("%s_%s" % (layer.name(), filterName))
        sel = Krita.instance().activeDocument().selection()
        if sel is None:
            from krita import Selection
            sel = Selection()
            sel.select(0, 0, doc.width(), doc.height(), 255)
        mask = doc.createFilterMask(mname, flt, sel)
        layer.addChildNode(mask, None)
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "layer": layer.name(), "maskName": mask.name(), "maskType": "filtermask", "filterName": filterName}

    raise RuntimeError("Unsupported maskType: %s" % maskType)


def _check_silhouette(mode, layerName, maxWidth, outPath):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    w = doc.width()
    h = doc.height()
    if layerName:
        layer = _find_layer(doc, layerName)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % layerName)
        raw = layer.pixelData(0, 0, w, h)
        src = QImage(raw, w, h, w * 4, QImage.Format_ARGB32).copy()
    else:
        src = doc.projection(0, 0, w, h).convertToFormat(QImage.Format_ARGB32)

    m = (mode or "both").lower()

    def make_silhouette(qimg):
        # Black silhouette on light neutral gray background so shape reads unmistakably
        sil = QImage(qimg.width(), qimg.height(), QImage.Format_ARGB32)
        sil.fill(QColor(235, 238, 242, 255))
        mask_img = qimg.copy()
        p = QPainter(mask_img)
        p.setCompositionMode(QPainter.CompositionMode_SourceIn)
        p.fillRect(0, 0, mask_img.width(), mask_img.height(), QColor(15, 18, 28, 255))
        p.end()
        p2 = QPainter(sil)
        p2.drawImage(0, 0, mask_img)
        p2.end()
        return sil

    if m == "mirror":
        out_img = src.mirrored(True, False)
    elif m == "silhouette":
        out_img = make_silhouette(src)
    else:
        # Side-by-side: left = horizontal mirror, right = black silhouette
        mir = src.mirrored(True, False)
        sil = make_silhouette(src)
        out_img = QImage(w * 2, h, QImage.Format_ARGB32)
        p = QPainter(out_img)
        p.drawImage(0, 0, mir)
        p.drawImage(w, 0, sil)
        p.end()

    mw = int(maxWidth or 1024)
    if out_img.width() > mw:
        out_img = out_img.scaledToWidth(mw, Qt.SmoothTransformation)

    if not outPath:
        fd, outPath = tempfile.mkstemp(prefix="krita_qa_", suffix=".png")
        os.close(fd)
    os.makedirs(os.path.dirname(os.path.abspath(outPath)), exist_ok=True)
    out_img.save(outPath, "PNG")
    with open(outPath, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return {
        "ok": True,
        "mode": m,
        "layerName": layerName,
        "path": outPath,
        "width": out_img.width(),
        "height": out_img.height(),
        "base64Png": b64,
    }


def _draw_symmetric(layerName, mode, copies, cx, cy, clear, commands):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    layer = _find_layer(doc, layerName)
    if layer is None or layer.type() != "paintlayer":
        root = doc.rootNode()
        layer = doc.createNode(layerName or "Symmetry", "paintlayer")
        root.addChildNode(layer, None)

    w = doc.width()
    h = doc.height()
    ax = w / 2.0 if cx is None else float(cx)
    ay = h / 2.0 if cy is None else float(cy)
    n = max(1, int(copies or 4))
    m = (mode or "mirror_x").lower()

    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    if not clear:
        try:
            existing = layer.pixelData(0, 0, w, h)
            if existing:
                img = QImage(existing, w, h, w * 4, QImage.Format_ARGB32).copy()
        except Exception:
            pass

    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    def draw_with_transform(angle_deg=0.0, sx=1.0, sy=1.0):
        painter.save()
        painter.translate(ax, ay)
        if angle_deg:
            painter.rotate(angle_deg)
        if sx != 1.0 or sy != 1.0:
            painter.scale(sx, sy)
        painter.translate(-ax, -ay)
        _apply_paint_commands(painter, commands or [])
        painter.restore()

    try:
        if m == "mirror_x":
            draw_with_transform(0.0, 1.0, 1.0)
            draw_with_transform(0.0, -1.0, 1.0)
        elif m == "mirror_y":
            draw_with_transform(0.0, 1.0, 1.0)
            draw_with_transform(0.0, 1.0, -1.0)
        elif m == "mirror_xy":
            draw_with_transform(0.0, 1.0, 1.0)
            draw_with_transform(0.0, -1.0, 1.0)
            draw_with_transform(0.0, 1.0, -1.0)
            draw_with_transform(0.0, -1.0, -1.0)
        elif m == "radial":
            step = 360.0 / n
            for i in range(n):
                draw_with_transform(i * step, 1.0, 1.0)
        elif m == "snowflake":
            step = 360.0 / n
            for i in range(n):
                draw_with_transform(i * step, 1.0, 1.0)
                draw_with_transform(i * step, -1.0, 1.0)
        else:
            raise RuntimeError("Unknown symmetry mode: %s" % mode)
    finally:
        painter.end()

    ptr = img.bits()
    ptr.setsize(img.byteCount())
    layer.setPixelData(bytes(ptr), 0, 0, w, h)
    doc.refreshProjection()
    doc.waitForDone()
    return {
        "ok": True,
        "layer": layer.name(),
        "mode": m,
        "copies": n,
        "center": [ax, ay],
        "width": w,
        "height": h,
    }


def _tile_pattern(layerName, clear, commands, previewRepeat, previewMaxWidth, outPath, toggleWrapAround):
    app = _get_app()
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")

    if toggleWrapAround is not None:
        act = app.action("wrap_around_mode")
        if act is not None and bool(act.isChecked()) != bool(toggleWrapAround):
            act.trigger()

    layer = _find_layer(doc, layerName)
    if layer is None or layer.type() != "paintlayer":
        root = doc.rootNode()
        layer = doc.createNode(layerName or "TilePattern", "paintlayer")
        root.addChildNode(layer, None)

    w = doc.width()
    h = doc.height()
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    if not clear:
        try:
            existing = layer.pixelData(0, 0, w, h)
            if existing:
                img = QImage(existing, w, h, w * 4, QImage.Format_ARGB32).copy()
        except Exception:
            pass

    if commands:
        painter = QPainter(img)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        try:
            # Wrap-around render across all 3x3 periodic edge offsets for zero-seam tiling
            for dy in (-h, 0, h):
                for dx in (-w, 0, w):
                    painter.save()
                    painter.translate(dx, dy)
                    _apply_paint_commands(painter, commands)
                    painter.restore()
        finally:
            painter.end()

        ptr = img.bits()
        ptr.setsize(img.byteCount())
        layer.setPixelData(bytes(ptr), 0, 0, w, h)
        doc.refreshProjection()
        doc.waitForDone()

    result = {"ok": True, "layer": layer.name(), "width": w, "height": h}
    rep = int(previewRepeat or 0)
    if rep >= 2:
        rep = min(rep, 5)
        tile = doc.projection(0, 0, w, h).convertToFormat(QImage.Format_ARGB32)
        mw = int(previewMaxWidth or 900)
        tile_w = max(32, mw // rep)
        tile_h = max(32, int(round(tile_w * (h / float(w)))))
        scaled_tile = tile.scaled(tile_w, tile_h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        grid = QImage(tile_w * rep, tile_h * rep, QImage.Format_ARGB32)
        p = QPainter(grid)
        for ry in range(rep):
            for rx in range(rep):
                p.drawImage(rx * tile_w, ry * tile_h, scaled_tile)
        p.end()
        if not outPath:
            fd, outPath = tempfile.mkstemp(prefix="krita_tile_", suffix=".png")
            os.close(fd)
        os.makedirs(os.path.dirname(os.path.abspath(outPath)), exist_ok=True)
        grid.save(outPath, "PNG")
        with open(outPath, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        result.update({
            "previewRepeat": rep,
            "previewPath": outPath,
            "previewWidth": grid.width(),
            "previewHeight": grid.height(),
            "base64Png": b64,
        })
    return result


def _layer_import_image(
    path, layerName, x, y, width, height, opacity, blendingMode
):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    img = QImage(path)
    if img.isNull():
        raise RuntimeError("Failed to load image: %s" % path)
    if width is not None and height is not None:
        img = img.scaled(
            int(width), int(height), Qt.IgnoreAspectRatio, Qt.SmoothTransformation
        )
    elif width is not None:
        img = img.scaledToWidth(int(width), Qt.SmoothTransformation)
    elif height is not None:
        img = img.scaledToHeight(int(height), Qt.SmoothTransformation)

    # Convert to ARGB32 (BGRA in memory) to match Krita U8 RGBA pixelData
    img = img.convertToFormat(QImage.Format_ARGB32)

    root = doc.rootNode()
    layer = doc.createNode(layerName or "Imported", "paintlayer")
    root.addChildNode(layer, None)

    ptr = img.bits()
    ptr.setsize(img.byteCount())
    data = bytes(ptr)
    layer.setPixelData(data, int(x), int(y), img.width(), img.height())
    layer.setOpacity(int(opacity))
    layer.setBlendingMode(str(blendingMode))
    doc.refreshProjection()
    doc.waitForDone()
    return {
        "layer": layer.name(),
        "width": img.width(),
        "height": img.height(),
    }


def _draw_svg(layerName, svg, clear):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    layer = _find_layer(doc, layerName)
    if layer is None or layer.type() != "vectorlayer" or not hasattr(layer, "addShapesFromSvg"):
        root = doc.rootNode()
        vname = layerName or "Vector"
        if layer is not None and layer.type() != "vectorlayer":
            vname = vname + "_Vector"
        if hasattr(doc, "createVectorLayer"):
            layer = doc.createVectorLayer(vname)
        else:
            layer = doc.createNode(vname, "vectorlayer")
        root.addChildNode(layer, None)
    if clear:
        # Remove existing shapes
        try:
            shapes = layer.shapes()
            for s in shapes:
                s.remove()
        except Exception:
            pass
    layer.addShapesFromSvg(svg)
    doc.refreshProjection()
    doc.waitForDone()
    return {"layer": layer.name()}


def _apply_paint_commands(painter, commands):
    for cmd in commands:
        ctype = cmd.get("type")
        # C1 curve helpers: rewrite smooth/bezier/arc/spiral commands (and the
        # generic `smooth` flag) into plain polyline/polygon/path commands.
        if ctype in ("smooth_polyline", "smoothed_polygon", "bezier", "arc", "spiral") or cmd.get("smooth"):
            try:
                cmd = _normalize_curve_command(cmd)
            except ValueError as exc:
                raise BridgeHttpError(400, str(exc))
            ctype = cmd.get("type")
        if ctype == "fill":
            color = parse_qcolor(cmd.get("color", "#000000"))
            painter.fillRect(painter.viewport(), color)
        elif ctype == "linear_gradient":
            x1 = float(cmd.get("x1", 0))
            y1 = float(cmd.get("y1", 0))
            x2 = float(cmd.get("x2", 0))
            y2 = float(cmd.get("y2", 0))
            grad = QLinearGradient(x1, y1, x2, y2)
            for stop in cmd.get("stops", []):
                offset = float(stop[0])
                color = parse_qcolor(stop[1])
                grad.setColorAt(offset, color)
            rect = cmd.get("rect")
            if rect:
                r = QRectF(
                    float(rect[0]),
                    float(rect[1]),
                    float(rect[2]),
                    float(rect[3]),
                )
            else:
                r = QRectF(painter.viewport())
            painter.fillRect(r, QBrush(grad))
        elif ctype == "radial_gradient":
            cx = float(cmd.get("cx", cmd.get("x", 0)))
            cy = float(cmd.get("cy", cmd.get("y", 0)))
            radius = float(cmd.get("radius", cmd.get("r", 100)))
            grad = QRadialGradient(cx, cy, radius)
            stops = cmd.get("stops") or []
            if stops:
                for stop in stops:
                    if isinstance(stop, dict):
                        offset = float(stop.get("offset", 0))
                        color = parse_qcolor(stop.get("color", "#00000000"))
                    else:
                        offset = float(stop[0])
                        color = parse_qcolor(stop[1])
                    grad.setColorAt(offset, color)
            else:
                grad.setColorAt(0.0, parse_qcolor(cmd.get("color", "#88FFFFFF")))
                grad.setColorAt(1.0, parse_qcolor(cmd.get("endColor", "#00000000")))
            rect = cmd.get("rect")
            if rect:
                r = QRectF(
                    float(rect[0]),
                    float(rect[1]),
                    float(rect[2]),
                    float(rect[3]),
                )
            else:
                r = QRectF(painter.viewport())
            painter.fillRect(r, QBrush(grad))
        elif ctype == "rect":
            x = float(cmd.get("x", 0))
            y = float(cmd.get("y", 0))
            w = float(cmd.get("w", 0))
            h = float(cmd.get("h", 0))
            radius = float(cmd.get("radius", 0))
            fill = cmd.get("fill")
            stroke = cmd.get("stroke")
            strokeWidth = float(cmd.get("strokeWidth", 2))
            r = QRectF(x, y, w, h)
            if fill is not None:
                painter.setBrush(QBrush(parse_qcolor(fill)))
            else:
                painter.setBrush(Qt.NoBrush)
            if stroke is not None:
                pen = QPen(parse_qcolor(stroke))
                pen.setWidthF(strokeWidth)
                painter.setPen(pen)
            else:
                painter.setPen(Qt.NoPen)
            if radius > 0:
                painter.drawRoundedRect(r, radius, radius)
            else:
                painter.drawRect(r)
        elif ctype == "ellipse":
            x = float(cmd.get("x", 0))
            y = float(cmd.get("y", 0))
            w = float(cmd.get("w", 0))
            h = float(cmd.get("h", 0))
            fill = cmd.get("fill")
            stroke = cmd.get("stroke")
            strokeWidth = float(cmd.get("strokeWidth", 2))
            r = QRectF(x, y, w, h)
            if fill is not None:
                painter.setBrush(QBrush(parse_qcolor(fill)))
            else:
                painter.setBrush(Qt.NoBrush)
            if stroke is not None:
                pen = QPen(parse_qcolor(stroke))
                pen.setWidthF(strokeWidth)
                painter.setPen(pen)
            else:
                painter.setPen(Qt.NoPen)
            painter.drawEllipse(r)
        elif ctype == "polygon":
            pts = cmd.get("points", [])
            poly = QPolygonF([QPointF(float(p[0]), float(p[1])) for p in pts])
            fill = cmd.get("fill")
            stroke = cmd.get("stroke")
            strokeWidth = float(cmd.get("strokeWidth", 2))
            if fill is not None:
                painter.setBrush(QBrush(parse_qcolor(fill)))
            else:
                painter.setBrush(Qt.NoBrush)
            if stroke is not None:
                pen = QPen(parse_qcolor(stroke))
                pen.setWidthF(strokeWidth)
                painter.setPen(pen)
            else:
                painter.setPen(Qt.NoPen)
            painter.drawPolygon(poly)
        elif ctype == "polyline":
            pts = cmd.get("points", [])
            poly = QPolygonF([QPointF(float(p[0]), float(p[1])) for p in pts])
            stroke = cmd.get("stroke", "#000000")
            strokeWidth = float(cmd.get("strokeWidth", 3))
            cap = cmd.get("cap", "round")
            pen = QPen(parse_qcolor(stroke))
            pen.setWidthF(strokeWidth)
            if cap == "round":
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
            elif cap == "square":
                pen.setCapStyle(Qt.SquareCap)
                pen.setJoinStyle(Qt.MiterJoin)
            else:
                pen.setCapStyle(Qt.FlatCap)
                pen.setJoinStyle(Qt.MiterJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolyline(poly)
        elif ctype == "path":
            path = QPainterPath()
            for op in cmd.get("ops", []):
                if not op:
                    continue
                code = str(op[0]).upper()
                if code == "M" and len(op) >= 3:
                    path.moveTo(float(op[1]), float(op[2]))
                elif code == "L" and len(op) >= 3:
                    path.lineTo(float(op[1]), float(op[2]))
                elif code == "Q" and len(op) >= 5:
                    path.quadTo(float(op[1]), float(op[2]), float(op[3]), float(op[4]))
                elif code == "C" and len(op) >= 7:
                    path.cubicTo(
                        float(op[1]), float(op[2]),
                        float(op[3]), float(op[4]),
                        float(op[5]), float(op[6]),
                    )
                elif code == "Z":
                    path.closeSubpath()
            fill = cmd.get("fill")
            stroke = cmd.get("stroke")
            strokeWidth = float(cmd.get("strokeWidth", 2))
            cap = cmd.get("cap", "round")
            if fill is not None:
                painter.setBrush(QBrush(parse_qcolor(fill)))
            else:
                painter.setBrush(Qt.NoBrush)
            if stroke is not None:
                pen = QPen(parse_qcolor(stroke))
                pen.setWidthF(strokeWidth)
                if cap == "round":
                    pen.setCapStyle(Qt.RoundCap)
                    pen.setJoinStyle(Qt.RoundJoin)
                elif cap == "square":
                    pen.setCapStyle(Qt.SquareCap)
                    pen.setJoinStyle(Qt.MiterJoin)
                else:
                    pen.setCapStyle(Qt.FlatCap)
                    pen.setJoinStyle(Qt.MiterJoin)
                painter.setPen(pen)
            else:
                painter.setPen(Qt.NoPen)
            painter.drawPath(path)
        elif ctype == "tapered_path":
            raw_pts = cmd.get("points", [])
            if len(raw_pts) >= 2:
                base_w = float(cmd.get("strokeWidth", cmd.get("width", 4.0)))
                min_w = float(cmd.get("minWidth", 0.6))
                taper_start = max(0.0, min(0.5, float(cmd.get("taperStart", 0.22))))
                taper_end = max(0.0, min(0.5, float(cmd.get("taperEnd", 0.22))))
                closed = bool(cmd.get("closed", False))
                smooth = bool(cmd.get("smooth", True))
                color = parse_qcolor(cmd.get("stroke", cmd.get("color", "#1A1412")))
                light_rad = math.radians(float(cmd.get("lightAngle", -135.0)))
                lx_dir, ly_dir = math.cos(light_rad), math.sin(light_rad)
                shadow_weight = float(cmd.get("shadowWeight", 1.35))

                pts = []
                for p in raw_pts:
                    px, py = float(p[0]), float(p[1])
                    pw = float(p[2]) if len(p) >= 3 else None
                    pts.append((px, py, pw))

                # Catmull-Rom subdivision for organic ink flow
                if smooth and len(pts) >= 3:
                    sub = []
                    steps = int(cmd.get("subdivisions", 6))
                    n = len(pts)
                    seg_count = n if closed else (n - 1)
                    for i in range(seg_count):
                        p0 = pts[(i - 1) % n] if closed else pts[max(0, i - 1)]
                        p1 = pts[i % n]
                        p2 = pts[(i + 1) % n]
                        p3 = pts[(i + 2) % n] if closed else pts[min(n - 1, i + 2)]
                        for s in range(steps):
                            t = s / float(steps)
                            t2 = t * t
                            t3 = t2 * t
                            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                            if p1[2] is not None and p2[2] is not None:
                                w = p1[2] + (p2[2] - p1[2]) * t
                            else:
                                w = p1[2] if p1[2] is not None else p2[2]
                            sub.append((x, y, w))
                    if not closed:
                        sub.append(pts[-1])
                    pts = sub

                # Compute cumulative arc length
                n = len(pts)
                arc = [0.0] * n
                for i in range(1, n):
                    arc[i] = arc[i - 1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
                total_len = max(1e-5, arc[-1])

                left_side = []
                right_side = []
                for i in range(n):
                    prev_p = pts[(i - 1) % n] if closed else pts[max(0, i - 1)]
                    next_p = pts[(i + 1) % n] if closed else pts[min(n - 1, i + 1)]
                    tx = next_p[0] - prev_p[0]
                    ty = next_p[1] - prev_p[1]
                    tlen = math.hypot(tx, ty)
                    if tlen < 1e-6:
                        nx, ny = 0.0, 1.0
                    else:
                        nx, ny = -ty / tlen, tx / tlen

                    if pts[i][2] is not None:
                        w = pts[i][2]
                    elif closed:
                        # Directional weight: thicker on shadow side, thinner on lit side
                        dot = nx * lx_dir + ny * ly_dir
                        factor = 1.0 + (shadow_weight - 1.0) * (-dot)
                        w = max(min_w, base_w * max(0.55, factor))
                    else:
                        u = arc[i] / total_len
                        env = 1.0
                        if taper_start > 0 and u < taper_start:
                            env = u / taper_start
                        if taper_end > 0 and u > (1.0 - taper_end):
                            env = min(env, (1.0 - u) / taper_end)
                        env = env * env * (3.0 - 2.0 * env)  # smoothstep
                        w = min_w + (base_w - min_w) * env

                    hw = w * 0.5
                    left_side.append(QPointF(pts[i][0] + nx * hw, pts[i][1] + ny * hw))
                    right_side.append(QPointF(pts[i][0] - nx * hw, pts[i][1] - ny * hw))

                ribbon = QPolygonF(left_side + list(reversed(right_side)))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(color))
                painter.drawPolygon(ribbon)
        elif ctype == "clip_path":
            cpath = QPainterPath()
            for op in cmd.get("ops", []):
                if not op:
                    continue
                code = str(op[0]).upper()
                if code == "M" and len(op) >= 3:
                    cpath.moveTo(float(op[1]), float(op[2]))
                elif code == "L" and len(op) >= 3:
                    cpath.lineTo(float(op[1]), float(op[2]))
                elif code == "Q" and len(op) >= 5:
                    cpath.quadTo(float(op[1]), float(op[2]), float(op[3]), float(op[4]))
                elif code == "C" and len(op) >= 7:
                    cpath.cubicTo(float(op[1]), float(op[2]), float(op[3]), float(op[4]), float(op[5]), float(op[6]))
                elif code == "Z":
                    cpath.closeSubpath()
            painter.setClipPath(cpath)
        elif ctype == "clear_clip":
            painter.setClipping(False)
        elif ctype == "save":
            painter.save()
        elif ctype == "restore":
            painter.restore()
        elif ctype == "translate":
            painter.translate(float(cmd.get("dx", 0)), float(cmd.get("dy", 0)))
        elif ctype == "rotate":
            deg = float(cmd.get("degrees", 0))
            cx = cmd.get("cx")
            cy = cmd.get("cy")
            if cx is not None and cy is not None:
                painter.translate(float(cx), float(cy))
                painter.rotate(deg)
                painter.translate(-float(cx), -float(cy))
            else:
                painter.rotate(deg)
        elif ctype == "scale":
            sx = float(cmd.get("sx", 1))
            sy = float(cmd.get("sy", sx))
            cx = cmd.get("cx")
            cy = cmd.get("cy")
            if cx is not None and cy is not None:
                painter.translate(float(cx), float(cy))
                painter.scale(sx, sy)
                painter.translate(-float(cx), -float(cy))
            else:
                painter.scale(sx, sy)
        elif ctype == "opacity":
            painter.setOpacity(max(0.0, min(1.0, float(cmd.get("value", 1.0)))))
        elif ctype == "image":
            img_path = cmd.get("path")
            crop = cmd.get("crop")
            key_bg = cmd.get("keyBg")
            src_img = _load_cached_image(img_path, crop=crop, key_bg=key_bg)
            x = float(cmd.get("x", 0))
            y = float(cmd.get("y", 0))
            w_opt = cmd.get("w")
            h_opt = cmd.get("h")
            if w_opt is not None and h_opt is not None:
                dw, dh = float(w_opt), float(h_opt)
            elif w_opt is not None:
                dw = float(w_opt)
                dh = dw * (src_img.height() / float(max(1, src_img.width())))
            elif h_opt is not None:
                dh = float(h_opt)
                dw = dh * (src_img.width() / float(max(1, src_img.height())))
            else:
                dw, dh = float(src_img.width()), float(src_img.height())

            draw_img = src_img
            flip_x = bool(cmd.get("flipX", False))
            flip_y = bool(cmd.get("flipY", False))
            if flip_x or flip_y:
                draw_img = draw_img.mirrored(flip_x, flip_y)

            tint = cmd.get("tint")
            if tint:
                tinted = draw_img.copy()
                tp = QPainter(tinted)
                tp.setCompositionMode(QPainter.CompositionMode_SourceAtop)
                tp.fillRect(0, 0, tinted.width(), tinted.height(), parse_qcolor(tint))
                tp.end()
                draw_img = tinted

            painter.drawImage(QRectF(x, y, dw, dh), draw_img)
        elif ctype == "text":
            x = float(cmd.get("x", 0))
            y = float(cmd.get("y", 0))
            text = str(cmd.get("text", ""))
            color = parse_qcolor(cmd.get("color", "#000000"))
            font_family = str(cmd.get("font", "Arial"))
            size = int(cmd.get("size", 32))
            bold = bool(cmd.get("bold", False))
            font = QFont(font_family, size)
            if cmd.get("sizePx") is not None:
                # Exact canvas-pixel em size (W6): bypass point-size DPI scaling
                # (legacy `size` is points and renders ~1.3-1.9x larger).
                font.setPixelSize(max(1, int(cmd.get("sizePx"))))
            font.setBold(bold)
            if cmd.get("maxWidth"):
                # Auto-fit: shrink (never grow) so the measured text fits.
                try:
                    _fm = QFontMetrics(font)
                    _adv = _fm.horizontalAdvance(text) if hasattr(_fm, "horizontalAdvance") else _fm.width(text)
                    if cmd.get("sizePx") is not None:
                        font.setPixelSize(max(1, int(round(_fit_text_size(font.pixelSize(), _adv, float(cmd.get("maxWidth")))))))
                    else:
                        font.setPointSizeF(max(1.0, _fit_text_size(font.pointSizeF(), _adv, float(cmd.get("maxWidth")))))
                except Exception:
                    pass
            painter.setFont(font)
            painter.setPen(QPen(color))
            painter.setBrush(Qt.NoBrush)
            painter.drawText(QPointF(x, y), text)
        else:
            raise RuntimeError("Unknown draw command type: %s" % ctype)


def _draw_raster(layerName, clear, commands):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    layer = _find_layer(doc, layerName)
    if layer is None or layer.type() != "paintlayer":
        root = doc.rootNode()
        layer = doc.createNode(layerName or "Paint", "paintlayer")
        root.addChildNode(layer, None)

    w = doc.width()
    h = doc.height()
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)

    if not clear:
        try:
            existing = layer.pixelData(0, 0, w, h)
            if existing:
                # existing is BGRA bytes matching Format_ARGB32
                img = QImage(
                    existing, w, h, w * 4, QImage.Format_ARGB32
                ).copy()
        except Exception:
            pass

    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    try:
        _apply_paint_commands(painter, commands or [])
    finally:
        painter.end()

    ptr = img.bits()
    ptr.setsize(img.byteCount())
    data = bytes(ptr)
    layer.setPixelData(data, 0, 0, w, h)
    doc.refreshProjection()
    doc.waitForDone()
    return {"layer": layer.name(), "width": w, "height": h}


def _filter_apply(layerName, filterName, config):
    app = _get_app()
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    layer = _find_layer(doc, layerName)
    if layer is None:
        raise RuntimeError("Layer not found: %s" % layerName)
    flt = app.filter(filterName)
    if flt is None:
        raise RuntimeError("Filter not found: %s" % filterName)
    cfg = flt.configuration()
    for k, v in (config or {}).items():
        try:
            cfg.setProperty(k, v)
        except Exception:
            pass
    flt.setConfiguration(cfg)
    flt.apply(layer, 0, 0, doc.width(), doc.height())
    doc.refreshProjection()
    doc.waitForDone()
    return {"layer": layer.name(), "filter": filterName}


def _python_execute(code):
    app = _get_app()
    doc = _get_active_doc()
    g = {
        "Krita": Krita,
        "app": app,
        "doc": doc,
        "QtCore": QtCore,
        "QtGui": QtGui,
        "QtWidgets": QtWidgets,
    }
    buf = io.StringIO()
    result = None
    with contextlib.redirect_stdout(buf):
        exec(code, g)
    if "result" in g:
        result = g["result"]
    if doc is not None:
        try:
            doc.refreshProjection()
            doc.waitForDone()
        except Exception:
            pass
    return {"stdout": buf.getvalue(), "result": result}


def _animation_setup(fps, startFrame, endFrame, animatedLayers):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    doc.setFramesPerSecond(int(fps))
    doc.setFullClipRangeStartTime(int(startFrame))
    doc.setFullClipRangeEndTime(int(endFrame))
    doc.setCurrentTime(int(startFrame))
    enabled = []
    root = doc.rootNode()
    for lname in (animatedLayers or []):
        layer = _find_layer(doc, lname)
        if layer is None:
            layer = doc.createNode(lname, "paintlayer")
            root.addChildNode(layer, None)
        if not layer.animated():
            layer.enableAnimation()
        enabled.append(layer.name())
    doc.refreshProjection()
    doc.waitForDone()
    return {
        "ok": True,
        "fps": doc.framesPerSecond(),
        "startFrame": doc.fullClipRangeStartTime(),
        "endFrame": doc.fullClipRangeEndTime(),
        "animatedLayers": enabled,
    }


def _animation_draw_frame(layerName, frame, clear, commands):
    app = _get_app()
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    layer = _find_layer(doc, layerName)
    if layer is None or layer.type() != "paintlayer":
        root = doc.rootNode()
        layer = doc.createNode(layerName or "AnimLayer", "paintlayer")
        root.addChildNode(layer, None)
    if not layer.animated():
        layer.enableAnimation()
    f = int(frame)
    doc.setActiveNode(layer)
    doc.setCurrentTime(f)
    doc.waitForDone()
    if not layer.hasKeyframeAtTime(f):
        act = app.action("add_blank_frame")
        if act is not None:
            act.trigger()
            doc.waitForDone()

    w = doc.width()
    h = doc.height()
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    if not clear:
        try:
            existing = layer.pixelData(0, 0, w, h)
            if existing:
                img = QImage(existing, w, h, w * 4, QImage.Format_ARGB32).copy()
        except Exception:
            pass

    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    try:
        _apply_paint_commands(painter, commands or [])
    finally:
        painter.end()

    ptr = img.bits()
    ptr.setsize(img.byteCount())
    layer.setPixelData(bytes(ptr), 0, 0, w, h)
    doc.refreshProjection()
    doc.waitForDone()
    return {"ok": True, "layer": layer.name(), "frame": f, "width": w, "height": h}


def _ease(t, mode="ease_in_out"):
    # M1: single easing evaluator in curve_ops. Legacy string modes keep
    # byte-identical outputs; dict specs ({"bezier": ...}) and *_bezier
    # presets are additive. ctx["ease"] consumers (rig/camera) gain dict
    # support transparently by passing the spec through.
    return _curve_evaluate_easing(mode, t)


def _animation_tween(layerName, startFrame, endFrame, commands, fromTransform, toTransform, easing, pivot, clear, step):
    sf = int(startFrame)
    ef = int(endFrame)
    st = max(1, int(step or 1))
    if ef < sf:
        raise RuntimeError("endFrame must be >= startFrame")
    ft = fromTransform or {}
    tt = toTransform or {}
    px = None if not pivot else float(pivot[0])
    py = None if not pivot else float(pivot[1])

    def lerp(key, default_val):
        a = float(ft.get(key, default_val))
        b = float(tt.get(key, a))
        return a, b

    x0, x1 = lerp("x", 0.0)
    y0, y1 = lerp("y", 0.0)
    r0, r1 = lerp("rotate", 0.0)
    sx0, sx1 = lerp("scaleX", 1.0)
    sy0, sy1 = lerp("scaleY", sx0 if "scaleY" not in ft else ft["scaleY"])
    if "scaleY" not in tt and "scaleX" in tt:
        sy1 = sx1
    op0, op1 = lerp("opacity", 1.0)

    span = max(1, ef - sf)
    drawn = []
    for f in range(sf, ef + 1, st):
        u = _ease((f - sf) / float(span), easing)
        dx = x0 + (x1 - x0) * u
        dy = y0 + (y1 - y0) * u
        deg = r0 + (r1 - r0) * u
        sx = sx0 + (sx1 - sx0) * u
        sy = sy0 + (sy1 - sy0) * u
        op = max(0.0, min(1.0, op0 + (op1 - op0) * u))

        frame_cmds = [{"type": "save"}, {"type": "opacity", "value": op}]
        if dx != 0.0 or dy != 0.0:
            frame_cmds.append({"type": "translate", "dx": dx, "dy": dy})
        if deg != 0.0:
            rot_cmd = {"type": "rotate", "degrees": deg}
            if px is not None and py is not None:
                rot_cmd["cx"] = px
                rot_cmd["cy"] = py
            frame_cmds.append(rot_cmd)
        if sx != 1.0 or sy != 1.0:
            sc_cmd = {"type": "scale", "sx": sx, "sy": sy}
            if px is not None and py is not None:
                sc_cmd["cx"] = px
                sc_cmd["cy"] = py
            frame_cmds.append(sc_cmd)
        frame_cmds.extend(commands or [])
        frame_cmds.append({"type": "restore"})

        _animation_draw_frame(layerName, f, True if clear is None else bool(clear), frame_cmds)
        drawn.append(f)

    return {"ok": True, "layer": layerName, "easing": easing or "ease_in_out", "framesDrawn": drawn, "count": len(drawn)}


def _animation_draw_frames_batch(layerName, frames):
    drawn = []
    for item in (frames or []):
        res = _animation_draw_frame(
            item.get("layerName", layerName),
            item.get("frame", 0),
            item.get("clear", True),
            item.get("commands", []),
        )
        drawn.append(res["frame"])
    return {"ok": True, "layer": layerName, "framesDrawn": drawn, "count": len(drawn)}


def _animation_timeline(action, frame, layerName, enabled):
    app = _get_app()
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")

    if action == "set_frame":
        if frame is None:
            raise RuntimeError("Missing 'frame' for set_frame")
        doc.setCurrentTime(int(frame))
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": action, "currentFrame": doc.currentTime()}

    layer = _find_layer(doc, layerName) if layerName else doc.activeNode()
    if layer is None:
        raise RuntimeError("Layer not found: %s" % layerName)
    doc.setActiveNode(layer)

    if action == "onion_skin":
        if not layer.animated():
            layer.enableAnimation()
        flag = True if enabled is None else bool(enabled)
        if hasattr(layer, "setOnionSkinEnabled"):
            layer.setOnionSkinEnabled(flag)
        else:
            act = app.action("toggle_onion_skin")
            if act is not None:
                if act.isCheckable():
                    if bool(act.isChecked()) != flag:
                        act.trigger()
                else:
                    act.trigger()
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": action, "layer": layer.name(), "onionSkinEnabled": flag}

    if action == "duplicate_frame":
        if frame is not None:
            doc.setCurrentTime(int(frame))
            doc.waitForDone()
        act = app.action("add_duplicate_frame")
        if act is None:
            raise RuntimeError("Krita action 'add_duplicate_frame' not available")
        act.trigger()
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": action, "layer": layer.name(), "frame": doc.currentTime()}

    if action == "remove_keyframe":
        if frame is not None:
            doc.setCurrentTime(int(frame))
            doc.waitForDone()
        act = app.action("remove_frames")
        if act is None:
            raise RuntimeError("Krita action 'remove_frames' not available")
        act.trigger()
        doc.refreshProjection()
        doc.waitForDone()
        return {"ok": True, "action": action, "layer": layer.name(), "frame": doc.currentTime()}

    raise RuntimeError("Unknown timeline action: %s" % action)


def _animation_export_spritesheet(outPath, columns, startFrame, endFrame, frameWidth, frameHeight, metaJsonPath):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    sf = doc.fullClipRangeStartTime() if startFrame is None else int(startFrame)
    ef = doc.fullClipRangeEndTime() if endFrame is None else int(endFrame)
    count = max(0, ef - sf + 1)
    if count == 0:
        raise RuntimeError("Empty frame range: %d..%d" % (sf, ef))

    w = doc.width()
    h = doc.height()
    fw = int(frameWidth) if frameWidth else w
    fh = int(frameHeight) if frameHeight else h
    cols = max(1, int(columns)) if columns else count
    rows = (count + cols - 1) // cols

    sheet = QImage(cols * fw, rows * fh, QImage.Format_ARGB32)
    sheet.fill(Qt.transparent)
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    frames_meta = []
    try:
        for idx, f in enumerate(range(sf, ef + 1)):
            doc.setCurrentTime(f)
            doc.refreshProjection()
            doc.waitForDone()
            proj = doc.projection(0, 0, w, h)
            if fw != w or fh != h:
                proj = proj.scaled(fw, fh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            col = idx % cols
            row = idx // cols
            x = col * fw
            y = row * fh
            painter.drawImage(x, y, proj)
            frames_meta.append({"frame": f, "index": idx, "x": x, "y": y, "w": fw, "h": fh})
    finally:
        painter.end()

    os.makedirs(os.path.dirname(os.path.abspath(outPath)), exist_ok=True)
    sheet.save(outPath, "PNG")

    meta = {
        "image": os.path.basename(outPath),
        "sheetWidth": sheet.width(),
        "sheetHeight": sheet.height(),
        "frameWidth": fw,
        "frameHeight": fh,
        "columns": cols,
        "rows": rows,
        "fps": doc.framesPerSecond() or 24,
        "frameCount": count,
        "frames": frames_meta,
    }
    if metaJsonPath:
        os.makedirs(os.path.dirname(os.path.abspath(metaJsonPath)), exist_ok=True)
        with open(metaJsonPath, "w", encoding="utf-8") as fh_out:
            json.dump(meta, fh_out, indent=2)

    return {"ok": True, "outPath": outPath, "metaJsonPath": metaJsonPath, **meta}


def _animation_render(outDir, prefix, startFrame, endFrame, exportMp4, exportGif=None, gifWidth=None):
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    os.makedirs(outDir, exist_ok=True)
    sf = doc.fullClipRangeStartTime() if startFrame is None else int(startFrame)
    ef = doc.fullClipRangeEndTime() if endFrame is None else int(endFrame)
    fps = doc.framesPerSecond() or 24
    w = doc.width()
    h = doc.height()
    written = []
    for f in range(sf, ef + 1):
        doc.setCurrentTime(f)
        doc.refreshProjection()
        doc.waitForDone()
        img = doc.projection(0, 0, w, h)
        fp = os.path.join(outDir, "%s%04d.png" % (prefix, f))
        img.save(fp, "PNG")
        written.append(fp)

    mp4_result = None
    mp4_error = None
    if exportMp4:
        pattern = os.path.join(outDir, "%s%%04d.png" % prefix)
        os.makedirs(os.path.dirname(os.path.abspath(exportMp4)), exist_ok=True)
        encoders = [
            ["-c:v", "libx264", "-pix_fmt", "yuv420p"],
            ["-c:v", "libopenh264", "-pix_fmt", "yuv420p"],
            ["-c:v", "mpeg4", "-q:v", "3"],
        ]
        last_err = None
        for enc_args in encoders:
            try:
                proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-framerate",
                        str(fps),
                        "-start_number",
                        str(sf),
                        "-i",
                        pattern,
                        *enc_args,
                        exportMp4,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if proc.returncode == 0:
                    mp4_result = exportMp4
                    last_err = None
                    break
                last_err = (proc.stderr or proc.stdout or "")[-400:]
            except Exception as exc:
                last_err = str(exc)
                break
        mp4_error = last_err

    gif_result = None
    gif_error = None
    if exportGif:
        pattern = os.path.join(outDir, "%s%%04d.png" % prefix)
        os.makedirs(os.path.dirname(os.path.abspath(exportGif)), exist_ok=True)
        scale_filter = ("scale=%d:-1:flags=lanczos," % int(gifWidth)) if gifWidth else ""
        vf = "fps=%d,%ssplit[s0][s1];[s0]palettegen[p];[s1][p]paletteuse" % (fps, scale_filter)
        try:
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-framerate",
                    str(fps),
                    "-start_number",
                    str(sf),
                    "-i",
                    pattern,
                    "-vf",
                    vf,
                    exportGif,
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode == 0:
                gif_result = exportGif
            else:
                gif_error = (proc.stderr or proc.stdout or "")[-400:]
        except Exception as exc:
            gif_error = str(exc)

    return {
        "ok": True,
        "outDir": outDir,
        "frameCount": len(written),
        "fps": fps,
        "startFrame": sf,
        "endFrame": ef,
        "firstFrame": written[0] if written else None,
        "lastFrame": written[-1] if written else None,
        "mp4Path": mp4_result,
        "mp4Error": mp4_error,
        "gifPath": gif_result,
        "gifError": gif_error,
    }


def _bridge_ctx(dispatcher=None):
    ctx = {
        "Krita": Krita,
        "get_doc": _studio_get_doc,
        "get_active_doc": _get_active_doc,
        "get_app": _get_app,
        "find_layer": _find_layer,
        "layer_to_dict": _layer_to_dict,
        "ensure_window": _ensure_window_for_doc,
        "batchmode_guard": _batchmode_guard,
        "dispatcher": dispatcher,
        "http_error": BridgeHttpError,
        "assert_not_rendering": _RENDER_MANAGER.assert_not_rendering,
    }
    ctx["maybe_auto_checkpoint"] = lambda doc, op, force=False, skip=False: _CHECKPOINT_MANAGER.maybe_auto_checkpoint(
        ctx, doc, op, force=force, skip=skip
    )
    return ctx


def _attach_auto_cp(res, cp):
    if cp is not None and isinstance(res, dict):
        res["autoCheckpoint"] = cp
    return res


def _handle_animation_setup(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "animation_setup", force=True, skip=bool(payload.get("skipCheckpoint", False)))
    res = _animation_setup(
        payload.get("fps", 24),
        payload.get("startFrame", 0),
        payload.get("endFrame", 47),
        payload.get("animatedLayers", []),
    )
    return _attach_auto_cp(res, cp)


def _handle_animation_draw_frame(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "draw_frame", force=False, skip=bool(payload.get("skipCheckpoint", False)))
    res = _animation_draw_frame(
        payload.get("layerName", "AnimLayer"),
        payload.get("frame", 0),
        payload.get("clear", True),
        payload.get("commands", []),
    )
    return _attach_auto_cp(res, cp)


def _handle_animation_tween(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "tween_frames", force=True, skip=bool(payload.get("skipCheckpoint", False)))
    res = _animation_tween(
        payload.get("layerName", "TweenLayer"),
        payload.get("startFrame", 0),
        payload.get("endFrame", 12),
        payload.get("commands", []),
        payload.get("from", {}),
        payload.get("to", {}),
        payload.get("easing", "ease_in_out"),
        payload.get("pivot"),
        payload.get("clear", True),
        payload.get("step", 1),
    )
    return _attach_auto_cp(res, cp)


def _handle_animation_draw_frames_batch(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "draw_frames_batch", force=True, skip=bool(payload.get("skipCheckpoint", False)))
    res = _animation_draw_frames_batch(
        payload.get("layerName", "AnimLayer"),
        payload.get("frames", []),
    )
    return _attach_auto_cp(res, cp)


def _handle_animation_timeline(payload):
    action = payload.get("action")
    if not action:
        raise BridgeHttpError(400, "Missing 'action'")
    return _ops_timeline_playback(
        _bridge_ctx(),
        action,
        frame=payload.get("frame"),
        layer_name=payload.get("layerName"),
        enabled=payload.get("enabled"),
        start_frame=payload.get("startFrame"),
        end_frame=payload.get("endFrame"),
        fps=payload.get("fps"),
        skip_checkpoint=bool(payload.get("skipCheckpoint", False)),
    )


def _handle_animation_spritesheet(payload):
    _RENDER_MANAGER.assert_not_rendering()
    outPath = payload.get("outPath")
    if not outPath:
        raise BridgeHttpError(400, "Missing 'outPath'")
    return _animation_export_spritesheet(
        outPath,
        payload.get("columns"),
        payload.get("startFrame"),
        payload.get("endFrame"),
        payload.get("frameWidth"),
        payload.get("frameHeight"),
        payload.get("metaJsonPath"),
    )


def _handle_animation_render_offthread(dispatcher, payload):
    outDir = payload.get("outDir")
    if not outDir:
        raise BridgeHttpError(400, "Missing 'outDir'")
    export_mp4 = payload.get("exportMp4")
    export_gif = payload.get("exportGif")
    # S4 default: stream raw frames Krita -> ffmpeg stdin (no PNG sequence on
    # disk) whenever an MP4 is requested. Falls back to classic PNG mode for
    # GIF/encodeOnly/resume/keepPngFrames, or when ffmpeg is unavailable.
    stream_pipe = payload.get("streamPipe")
    if stream_pipe is None:
        import shutil as _shutil
        stream_pipe = bool(
            export_mp4 and not export_gif and not payload.get("encodeOnly")
            and not payload.get("skipExistingFrames") and not payload.get("keepPngFrames")
            and _shutil.which("ffmpeg")
        )
    else:
        stream_pipe = bool(stream_pipe)
    return _RENDER_MANAGER.start_render(
        _bridge_ctx(dispatcher=dispatcher),
        out_dir=outDir,
        prefix=payload.get("prefix", "frame_"),
        start_frame=payload.get("startFrame"),
        end_frame=payload.get("endFrame"),
        export_mp4=export_mp4,
        export_gif=export_gif,
        gif_width=payload.get("gifWidth"),
        async_mode=bool(payload.get("async", False)),
        skip_existing_frames=bool(payload.get("skipExistingFrames", False)),
        encode_only=bool(payload.get("encodeOnly", False)),
        reference_manifests=payload.get("referenceManifests"),
        require_reference_gate=bool(payload.get("requireReferenceGate", False)),
        min_ink_f1=payload.get("minInkF1"),
        min_iou=payload.get("minIoU"),
        lock_fps=bool(payload.get("lockFrameRate", False)),
        expected_fps=float(payload.get("expectedFps", 24) or 24),
        stream_pipe=stream_pipe,
        keep_png_frames=bool(payload.get("keepPngFrames", False)),
        allow_frame_gaps=bool(payload.get("allowFrameGaps", False)),
        mp4_crf=int(payload.get("mp4Crf", 14) or 14),
        mp4_preset=str(payload.get("mp4Preset", "slow") or "slow"),
        crop_x=int(payload.get("cropX", 0) or 0),
        crop_y=int(payload.get("cropY", 0) or 0),
        crop_w=payload.get("cropWidth"),
        crop_h=payload.get("cropHeight"),
    )


def _handle_pass_export_offthread(dispatcher, payload):
    out_root = payload.get("outRoot")
    if not out_root:
        raise BridgeHttpError(400, "Missing 'outRoot'")
    return _PASS_MANAGER.start(
        _bridge_ctx(dispatcher=dispatcher),
        out_root=out_root,
        passes_cfg=payload.get("passes"),
        shot_id=str(payload.get("shotId", "SC01_SH010") or "SC01_SH010"),
        start_frame=payload.get("startFrame"),
        end_frame=payload.get("endFrame"),
        one_based=bool(payload.get("oneBased", True)),
        wait=bool(payload.get("wait", False)),
        bit_depth=int(payload.get("bitDepth", 8) or 8),
        fmt=str(payload.get("format", "png") or "png"),
    )


def _try_set_passthrough_off(node):
    for meth in ("setPassThroughMode", "setPassThrough"):
        fn = getattr(node, meth, None)
        if callable(fn):
            try:
                fn(False)
                return True
            except Exception:
                continue
    return False


def _try_create_transform_mask(parent_node, doc=None, name="Transform Mask"):
    # Krita 5 Document API: doc.createTransformMask(name) -> TransformMask,
    # then attach under the parent node via addChildNode (verified in docs).
    if doc is not None:
        fn = getattr(doc, "createTransformMask", None)
        if callable(fn):
            try:
                mask = fn(name)
            except Exception:
                mask = None
            if mask is not None:
                try:
                    if parent_node is not None and hasattr(parent_node, "addChildNode"):
                        parent_node.addChildNode(mask, None)
                except Exception:
                    pass
                return mask
    # Fallback: legacy node-receiver spellings.
    for meth in ("createTransformMask", "addTransformMask"):
        fn = getattr(parent_node, meth, None) if parent_node is not None else None
        if callable(fn):
            try:
                return fn()
            except Exception:
                continue
    return None


def _try_grayscale(node, doc):
    # Krita Node API (docs): setColorSpace(colorModel, colorDepth, colorProfile)
    # converts the node in place and returns bool. The valid GRAYA/U8 profile
    # name is install-specific, so enumerate Krita.profiles() first (gray-ish
    # names first, then every registered profile), verifying via colorModel().
    fn = getattr(node, "setColorSpace", None)
    if callable(fn):
        candidates = []
        try:
            _app = Krita.instance()
            _profiles_fn = getattr(_app, "profiles", None)
            if callable(_profiles_fn):
                try:
                    _plist = _profiles_fn()
                except Exception:
                    _plist = []
                _names = []
                for _p in (_plist or []):
                    if isinstance(_p, str):
                        _names.append(_p)
                    else:
                        for _getter in ("name", "id"):
                            _g = getattr(_p, _getter, None)
                            if callable(_g):
                                try:
                                    _names.append(str(_g()))
                                    break
                                except Exception:
                                    continue
                candidates.extend(n for n in _names if "gray" in n.lower() or "grey" in n.lower())
                candidates.extend(n for n in _names if n not in candidates)
        except Exception:
            pass
        candidates.extend(p for p in ("", "GrayA", "Grayscale", "Gray.8", "Generic GRAYA", "GRAYA")
                          if p not in candidates)
        for profile in candidates:
            try:
                ok = fn("GRAYA", "U8", profile)
            except Exception:
                continue
            if ok:
                try:
                    if str(node.colorModel()).upper().startswith("GRAY"):
                        return True
                except Exception:
                    return True
    # Fallback spellings (older/other builds); report honestly on failure.
    for obj, meth in ((node, "convertToColorSpace"), (doc, "convertColorSpace")):
        fn2 = getattr(obj, meth, None) if obj is not None else None
        if callable(fn2):
            for args in (("GRAYA",), (node, "GRAYA")):
                try:
                    fn2(*args)
                    return True
                except Exception:
                    continue
    return False


def _handle_shot_create(payload):
    try:
        from .shot_scaffold import build_shot_plan
    except Exception:
        from shot_scaffold import build_shot_plan  # type: ignore

    try:
        plan = build_shot_plan(
            payload.get("projectRoot"),
            scene_id=payload.get("sceneId", "SC01"),
            shot_id=payload.get("shotId", "SH010"),
            stage=payload.get("stage", "LAY"),
            version=payload.get("version", 1),
            char_id=payload.get("charId", "CHAR_A"),
            delivery_width=payload.get("deliveryWidth", 1920),
            delivery_height=payload.get("deliveryHeight", 1080),
            overscan_pct=payload.get("overscanPct", 15),
            fps=payload.get("fps", 24),
            frame_count=payload.get("frameCount", 192),
            dpi=payload.get("dpi", 150),
            ocio_config=payload.get("ocioConfig", ""),
        )
    except ValueError as exc:
        raise BridgeHttpError(400, str(exc))

    warnings = []
    try:
        _cm_path = os.path.join(plan["projectRoot"], "01_ASSETS", "color_management.json")
        os.makedirs(os.path.dirname(_cm_path), exist_ok=True)
        with open(_cm_path, "w", encoding="utf-8") as _fh:
            json.dump(plan.get("colorManagement", {}), _fh, indent=2)
    except Exception as exc:
        warnings.append(f"color_management.json write failed: {exc}")
    for folder in plan["folders"]:
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception as exc:
            warnings.append(f"folder {folder}: {exc}")

    _handle_document_create({
        "name": plan["docName"],
        "width": plan["canvas"]["width"],
        "height": plan["canvas"]["height"],
        "resolution": plan["canvas"]["dpi"],
        "bgColor": "#FFFFFF",
    })
    doc = _get_active_doc()
    if doc is None:
        raise BridgeHttpError(404, "No active document after create")

    by_name = {}
    created = []
    char_id = plan["charId"]
    passthrough_groups = {
        "03_%s" % char_id, "%s_LINE_GROUP" % char_id,
        "%s_LIGHTING_GROUP" % char_id, "%s_COLOR_GROUP" % char_id,
    }
    for spec in plan["layers"]:
        name = spec["name"]
        parent = spec.get("parent")
        is_tmask = spec.get("probe") == "transformmask"
        if is_tmask:
            parent_node = by_name.get(parent)
            mask = _try_create_transform_mask(parent_node, doc, name) if parent_node is not None else None
            if mask is not None:
                try:
                    if hasattr(mask, "setName"):
                        mask.setName(name)
                except Exception:
                    pass
                by_name[name] = mask
                created.append(name)
                continue
            warnings.append(
                f"{name}: Transform Mask API unavailable; placeholder paint layer created (hidden)")
        layer_type = spec["type"]
        node = None
        if spec.get("probe") == "filelayer":
            # W1: real File Layers via Document.createFileLayer (bridge manage
            # create only supports paint/group/vector/fill types).
            _bg_files = payload.get("bgFiles") or {}
            _plane_key = {"BG_FG_Plane": "fg", "BG_Mid_Plane": "mid", "BG_Far_Plane": "far"}.get(name)
            _fname = _bg_files.get(_plane_key) if _plane_key else None
            if not _fname:
                _fname = os.path.join(plan["projectRoot"], "01_ASSETS", "Backgrounds", name + ".png")
            _create_fl = getattr(doc, "createFileLayer", None)
            if callable(_create_fl):
                for _args in ((name, str(_fname), "Bicubic"), (name, str(_fname), "smooth"),
                              (name, str(_fname), "none"), (name, str(_fname))):
                    try:
                        node = _create_fl(*_args)
                    except Exception:
                        node = None
                    if node is not None:
                        break
            if node is not None:
                _parent_node = by_name.get(parent)
                try:
                    if _parent_node is not None and hasattr(_parent_node, "addChildNode"):
                        _parent_node.addChildNode(node, None)
                except Exception:
                    pass
            else:
                warnings.append(f"{name}: File Layer unavailable via Document API; paint layer placeholder created")
                layer_type = "paintlayer"
        if node is None:
            _handle_layer_manage({
                "action": "create", "name": name, "layerType": layer_type,
                "parentName": parent, "skipCheckpoint": True,
            })
            node = _find_layer(doc, name)
        if node is None:
            warnings.append(f"{name}: created layer not found after create")
            continue
        by_name[name] = node
        created.append(name)
        try:
            _apply_layer_props(
                node,
                visible=spec["visible"],
                opacity=spec["opacity"],
                blendingMode=spec["blendingMode"],
                inheritAlpha=spec["inheritAlpha"],
                alphaLock=None,
                colorLabel=spec["colorLabel"] or None,
            )
        except Exception as exc:
            warnings.append(f"{name}: apply props failed: {exc}")
        if spec.get("probe") == "grayscale":
            if not _try_grayscale(node, doc):
                warnings.append(f"{name}: grayscale conversion unavailable via API (left RGBA)")
        # colorizemask probe resolved in the post-pass below (real mask
        # attached to Flats_Body_Base via Document.createColorizeMask).

    # W1: real Colorize Mask on the flats base via Document API (post-pass,
    # since Flats_Body_Base is created after AutoFill_Work in plan order).
    if any(s.get("probe") == "colorizemask" for s in plan["layers"]):
        _cmask = None
        _ccf = getattr(doc, "createColorizeMask", None)
        if callable(_ccf):
            try:
                _cmask = _ccf("ColorizeMask")
            except Exception:
                _cmask = None
        _flats = by_name.get("Flats_Body_Base")
        if _cmask is not None and _flats is not None:
            try:
                _flats.addChildNode(_cmask, None)
                created.append("ColorizeMask")
            except Exception as exc:
                warnings.append(f"Colorize Mask attach failed: {exc}")
        else:
            warnings.append("Colorize Mask unavailable via Document API; AutoFill_Work paint layer only")

    for gname in passthrough_groups:
        node = by_name.get(gname)
        if node is not None and not _try_set_passthrough_off(node):
            warnings.append(f"{gname}: pass-through toggle unavailable via API (set Pass-Through OFF manually)")

    # Camera crop box (vector rect showing the delivery frame inside overscan)
    try:
        cb = plan["cropBox"]
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{plan["canvas"]["width"]}" '
            f'height="{plan["canvas"]["height"]}">'
            f'<rect x="{cb["x"]}" y="{cb["y"]}" width="{cb["width"]}" height="{cb["height"]}" '
            f'fill="none" stroke="#FF00FF" stroke-width="5"/></svg>'
        )
        _draw_svg("Camera_CropBox", svg, True)
    except Exception as exc:
        warnings.append(f"Camera_CropBox draw failed: {exc}")

    # Color-script palette swatches in the guides layer
    try:
        palette = payload.get("palette") or ["#230510", "#800020", "#FFC42E", "#FAEDD1", "#2A5AAB", "#3FA34D"]
        cmds = []
        sx = plan["cropBox"]["x"] + 24
        sy = plan["cropBox"]["y"] + 24
        for i, hexcol in enumerate(palette[:12]):
            cmds.append({"type": "rect", "x": sx + i * 96, "y": sy, "w": 80, "h": 80,
                         "fill": str(hexcol), "stroke": "#230510", "strokeWidth": 2})
        _draw_raster("ColorScript_Palette_Ref", True, cmds)
    except Exception as exc:
        warnings.append(f"ColorScript swatches failed: {exc}")

    # Enable animation only after the hierarchy exists (setup would otherwise
    # create same-named root paint layers for missing entries).
    try:
        _handle_animation_setup({
            "fps": plan["fps"], "startFrame": 0,
            "endFrame": plan["frameCount"] - 1,
            "animatedLayers": plan["animatedLayers"],
            "skipCheckpoint": True,
        })
    except Exception as exc:
        warnings.append(f"animation setup failed: {exc}")

    try:
        _handle_document_export({"path": plan["kraPath"], "format": "kra"})
    except Exception as exc:
        warnings.append(f"kra export failed: {exc}")

    return {
        "ok": True,
        "docName": plan["docName"],
        "kraPath": plan["kraPath"],
        "canvas": plan["canvas"],
        "cropBox": plan["cropBox"],
        "shotDir": plan["shotDir"],
        "foldersCreated": len(plan["folders"]),
        "layersCreated": created,
        "colorManagement": plan.get("colorManagement", {}),
        "warnings": warnings,
    }


def _handle_animation_rig_offthread(dispatcher, payload):
    # Rig needs the STUDIO ctx (ease/draw/anim-layer factory), not just the
    # generic bridge ctx - merge both (studio keys win), checkpoint like sync.
    ctx = _bridge_ctx(dispatcher=dispatcher)
    ctx.update(_studio_ctx())
    try:
        ctx["maybe_auto_checkpoint"](_get_active_doc(), "animate_rig", force=True,
                                      skip=bool((payload or {}).get("skipCheckpoint", False)))
    except Exception:
        pass
    return _RIG_MANAGER.start(ctx, payload,
                              wait=bool(payload.get("wait", False)))


def _handle_storyboard_read(payload):
    """Read Krita's Storyboard Docker model (scene names/durations/comments)
    from the active document and optionally capture each scene-start frame
    as a panel PNG. Runs on the main thread via _dispatch."""
    app = Krita.instance()
    docker = None
    try:
        for w in app.dockers():
            if w.objectName() == "StoryboardDocker":
                docker = w
                break
    except Exception:
        docker = None
    if docker is None:
        return {"ok": True, "scenes": [], "warning": "Storyboard Docker not found"}
    try:
        view = docker.findChild(QtWidgets.QListView, "sceneView")
    except Exception:
        view = None
    if view is None:
        return {"ok": True, "scenes": [], "warning": "Storyboard sceneView not found"}

    doc = _get_active_doc()
    fps = int(payload.get("fps") or (doc.framesPerSecond() if doc else 24) or 24)
    unit = str(payload.get("durationUnit") or "auto")
    out_dir = payload.get("outDir")
    model = view.model()
    orig_frame = doc.currentTime() if doc is not None else 0
    scenes = []
    cursor = 0
    try:
        for r in range(model.rowCount()):
            def _cell(col, _r=r):
                try:
                    idx = model.index(col, 0, model.index(_r, 0))
                    v = model.data(idx)
                    if v is None:
                        v = model.data(model.index(_r, col))
                    return v
                except Exception:
                    return None

            # Krita 5.3 StoryboardModel ground truth (live-verified): each
            # scene row has child rows [0=startFrame, 1=name, 2=unit value,
            # 3=durationFrames]; user comment fields are children 4+. The
            # column-based fallback covers older/other model shapes.
            parent_idx = model.index(r, 0)
            try:
                n_kids = model.rowCount(parent_idx)
            except Exception:
                n_kids = 0

            def _child(k, _p=parent_idx):
                try:
                    return model.data(model.index(k, 0, _p))
                except Exception:
                    return None

            name = None
            dur_frames = None
            comments = []
            if n_kids >= 4:
                name = _child(1)
                try:
                    dur_frames = max(1, int(round(float(_child(3)))))
                except Exception:
                    dur_frames = None
                for k in range(4, n_kids):
                    cv = _child(k)
                    if isinstance(cv, str) and cv.strip():
                        comments.append(cv.strip())
            if not name:
                name = _cell(2)
            if dur_frames is None:
                dur_raw = _cell(1)
                try:
                    dur_val = float(dur_raw)
                except Exception:
                    dur_val = 0.0
                if unit == "seconds" or (unit == "auto" and isinstance(dur_raw, float) and dur_val <= 300):
                    dur_frames = max(1, int(round(dur_val * fps)))
                else:
                    dur_frames = max(1, int(round(dur_val)))
            if not comments:
                for col in (3, 4, 5):
                    cv = _cell(col)
                    if isinstance(cv, str) and cv.strip():
                        comments.append(cv.strip())

            panel_path = None
            if out_dir and doc is not None:
                try:
                    doc.setCurrentTime(cursor)
                    doc.refreshProjection()
                    doc.waitForDone()
                    img = doc.projection(0, 0, doc.width(), doc.height())
                    safe = "".join(c if str(c).isalnum() else "_" for char in str(name or ("scene%d" % r)) for c in [char])[:40] or ("scene%d" % r)
                    os.makedirs(str(out_dir), exist_ok=True)
                    panel_path = os.path.join(str(out_dir), "panel_%02d_%s.png" % (r, safe))
                    if img is not None and hasattr(img, "save"):
                        if not img.save(panel_path, "PNG"):
                            panel_path = None
                    else:
                        panel_path = None
                except Exception:
                    panel_path = None

            scenes.append({
                "name": str(name or ("Scene%d" % (r + 1))),
                "durationFrames": dur_frames,
                "durationSec": round(dur_frames / float(fps), 3),
                "startFrame": cursor,
                "dialogue": " ".join(comments),
                "panelPath": panel_path,
            })
            cursor += dur_frames
    finally:
        if doc is not None:
            try:
                doc.setCurrentTime(orig_frame)
            except Exception:
                pass
    return {"ok": True, "fps": fps, "scenes": scenes}


def _handle_extract_character_sheet(payload):
    """1:1 character-sheet asset extraction (studio workflow step 1).

    Detects panels on a character animation sheet, traces closed shapes +
    ink strokes, draws them as editable vector asset layers in a new Krita
    document (saved .kra), and writes asset_manifest.json with rig-ready
    bones (canvas coords) for krita_animate_rig. Runs on main thread."""
    try:
        from . import sheet_extract
    except Exception:
        import sheet_extract  # type: ignore
    from PIL import Image as _PILImage

    image_path = str(payload.get("imagePath") or "")
    out_dir = str(payload.get("outDir") or "")
    if not image_path or not os.path.isfile(image_path):
        raise BridgeHttpError(400, "imagePath (existing sheet image) is required")
    if not out_dir:
        raise BridgeHttpError(400, "outDir is required")
    img = _PILImage.open(image_path).convert("RGB")
    asset = sheet_extract.extract_sheet(
        img,
        rig_width=int(payload.get("rigWidth", 1080) or 1080),
        rig_height=int(payload.get("rigHeight", 1350) or 1350),
        rig_scale=float(payload.get("rigScale", 3.0) or 3.0),
    )
    os.makedirs(out_dir, exist_ok=True)
    doc_name = str(payload.get("docName") or "sheet_assets")
    sw, sh = img.size
    sdoc = min(1.0, 2048.0 / max(sw, sh)) if max(sw, sh) > 0 else 1.0
    dw, dh = max(16, int(sw * sdoc)), max(16, int(sh * sdoc))
    _handle_document_create({"name": doc_name, "width": dw, "height": dh,
                             "resolution": 150, "bgColor": "#FFFFFF"})
    doc = _get_active_doc()
    qimg = QImage(img.tobytes(), sw, sh, sw * 3, QImage.Format_RGB888).copy()
    if sdoc != 1.0:
        qimg = qimg.scaled(dw, dh)
    _write_qimage_to_layer(doc, "SHEET_REF", qimg.convertToFormat(QImage.Format_RGBA8888))

    def _scaled(cmds):
        out = []
        for c in cmds:
            nc = dict(c)
            nc["points"] = [[round(x * sdoc, 1), round(y * sdoc, 1)] for x, y in c["points"]]
            if nc["type"] == "polyline":
                nc["strokeWidth"] = round(float(c.get("strokeWidth", 3)) * sdoc, 1)
            out.append(nc)
        return out

    def _svg_for(cmds):
        body = sheet_extract.shapes_to_svg(_scaled(cmds))
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                'viewBox="0 0 %d %d">%s</svg>' % (dw, dh, dw, dh, body))

    layers = []
    for zone in ("torso", "armL", "armR", "legL", "legR", "eyes_open", "mouth_X"):
        cmds = (asset.get("sheetBones") or {}).get(zone) or []
        if not cmds:
            continue
        _draw_svg("ASSET_Front_" + zone, _svg_for(cmds), True)
        layers.append("ASSET_Front_" + zone)
    for i, hand in enumerate(asset.get("hands") or []):
        _draw_svg("ASSET_Hand_%d" % i, _svg_for(hand["cmds"]), True)
        layers.append("ASSET_Hand_%d" % i)

    manifest_path = os.path.join(out_dir, "asset_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(asset, fh)
    kra_path = os.path.join(out_dir, "sheet_assets.kra")
    export_warning = None
    try:
        _handle_document_export({"path": kra_path, "format": "kra"})
    except Exception as exc:
        kra_path = None
        export_warning = str(exc)
    poses = [p for p in asset.get("panels") or [] if p.get("kind") == "pose"]
    faces = [p for p in asset.get("panels") or [] if p.get("kind") == "face"]
    return {"ok": True, "manifestPath": manifest_path, "kraPath": kra_path,
            "exportWarning": export_warning, "layersCreated": layers,
            "panels": {"poses": len(poses), "faces": len(faces),
                       "hands": len(asset.get("hands") or [])},
            "colors": asset.get("colors") or {}, "pivots": asset.get("pivots") or {}}


def _handle_anatomy(payload):
    """Animation anatomy library + kinematics (absorbed bundle).

    Actions: catalog | master_rig | spec | validate | ik | shoulder_rhythm |
    easing_presets. Runs on the HTTP thread (pure Python, no Qt/Krita)."""
    try:
        from . import anatomy
    except Exception:
        import anatomy  # type: ignore
    payload = payload or {}
    action = str(payload.get("action") or "catalog").strip().lower()
    try:
        if action == "catalog":
            packs = anatomy.catalog()
            return {"ok": True, "count": len(packs), "packs": packs}
        if action == "master_rig":
            return {"ok": True, "masterRig": anatomy.master_rig()}
        if action == "spec":
            return {"ok": True, "spec": anatomy.spec(payload.get("packId"))}
        if action == "validate":
            res = anatomy.validate_pose(
                payload.get("poseAngles") or {},
                com_x=payload.get("comX"),
                support_span=payload.get("supportSpan"),
                is_dynamic_motion=bool(payload.get("isDynamicMotion", False)),
                allow_smear=bool(payload.get("allowSmear", False)),
                pack_id=payload.get("packId"),
            )
            return {"ok": True, **res}
        if action == "ik":
            res = anatomy.solve_two_bone_ik(
                payload.get("root") or [0, 0],
                payload.get("target") or [0, 0],
                float(payload.get("upperLen", 100)),
                float(payload.get("lowerLen", 100)),
                bend_sign=int(payload.get("bendSign", 1) or 1),
                allow_stretch=bool(payload.get("allowStretch", False)),
            )
            return {"ok": True, **res}
        if action == "shoulder_rhythm":
            return {"ok": True, **anatomy.solve_shoulder_rhythm(
                payload.get("armElevationDeg", 0))}
        if action == "easing_presets":
            return {"ok": True, **anatomy.timing_presets()}
        raise BridgeHttpError(400, "Unknown anatomy action: %s" % action)
    except BridgeHttpError:
        raise
    except ValueError as exc:
        raise BridgeHttpError(400, str(exc))
    except FileNotFoundError as exc:
        raise BridgeHttpError(404, str(exc))


def _handle_crop_layers(payload):
    """Crop paint layers to their content bounds (P5 memory hygiene).

    Destructive to off-canvas pixels outside bounds+padding, so it
    auto-checkpoints first (unless skipCheckpoint). Uses Node.cropNode(x,y,w,h)
    with width/height semantics; verified live against bounds() after crop.
    Returns per-layer {name, before, after} bounds + warnings."""
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "crop_layers", force=True,
                                       skip=bool(payload.get("skipCheckpoint", False)))
    doc = _get_active_doc()
    if doc is None:
        raise BridgeHttpError(404, "No active document")
    padding = max(0, int(payload.get("padding", 0) or 0))
    names = payload.get("layerNames") or []

    def _walk(node):
        out = []
        try:
            children = node.childNodes() or []
        except Exception:
            children = []
        for child in children:
            out.append(child)
            out.extend(_walk(child))
        return out

    targets = []
    if names:
        for nm in names:
            node = _find_layer(doc, str(nm))
            if node is not None:
                targets.append(node)
    else:
        for node in _walk(doc.rootNode()):
            try:
                if node.type() == "paintlayer":
                    targets.append(node)
            except Exception:
                continue

    results = []
    warnings = []
    for node in targets:
        nm = node.name()
        try:
            b = node.bounds()
            before = {"x": int(b.x()), "y": int(b.y()), "width": int(b.width()), "height": int(b.height())}
            if b.isEmpty() or (b.width() <= 0 and b.height() <= 0):
                results.append({"name": nm, "skipped": "empty bounds"})
                continue
            x = max(0, before["x"] - padding)
            y = max(0, before["y"] - padding)
            w = min(doc.width() - x, before["width"] + padding * 2)
            h = min(doc.height() - y, before["height"] + padding * 2)
            if w <= 0 or h <= 0 or (x == before["x"] and y == before["y"]
                                    and w == before["width"] and h == before["height"]):
                results.append({"name": nm, "skipped": "already cropped", "before": before})
                continue
            node.cropNode(int(x), int(y), int(w), int(h))
            b2 = node.bounds()
            after = {"x": int(b2.x()), "y": int(b2.y()), "width": int(b2.width()), "height": int(b2.height())}
            results.append({"name": nm, "before": before, "after": after})
        except Exception as exc:
            warnings.append(f"{nm}: crop failed: {exc}")
    try:
        doc.refreshProjection()
        doc.waitForDone()
    except Exception:
        pass
    return _attach_auto_cp({"ok": True, "results": results, "warnings": warnings}, cp)


def _handle_animation_contact_sheet(payload):
    _RENDER_MANAGER.assert_not_rendering()
    return _qa_render_contact_sheet(
        _bridge_ctx(),
        frames=payload.get("frames"),
        start_frame=payload.get("startFrame"),
        end_frame=payload.get("endFrame"),
        step=payload.get("step"),
        max_frames=payload.get("maxFrames", 16),
        columns=payload.get("columns", 4),
        thumb_width=payload.get("thumbWidth", 320),
        include_labels=bool(payload.get("includeLabels", True)),
        out_path=payload.get("outPath"),
    )


def _studio_get_doc():
    doc = _get_active_doc()
    if doc is None:
        raise RuntimeError("No active document")
    return doc


def _studio_get_or_create_anim_layer(doc, layer_name):
    layer = _find_layer(doc, layer_name)
    if layer is None or layer.type() != "paintlayer":
        layer = doc.createNode(layer_name or "StudioLayer", "paintlayer")
        doc.rootNode().addChildNode(layer, None)
    if not layer.animated():
        layer.enableAnimation()
    return layer


def _studio_draw_frame_image(doc, layer, frame, qimg):
    app = _get_app()
    f = int(frame)
    doc.setActiveNode(layer)
    doc.setCurrentTime(f)
    doc.waitForDone()
    if not layer.hasKeyframeAtTime(f):
        act = app.action("add_blank_frame")
        if act is not None:
            act.trigger()
            doc.waitForDone()
    if qimg.format() != QImage.Format_ARGB32:
        qimg = qimg.convertToFormat(QImage.Format_ARGB32)
    ptr = qimg.bits()
    ptr.setsize(qimg.byteCount())
    layer.setPixelData(bytes(ptr), 0, 0, qimg.width(), qimg.height())
    doc.refreshProjection()
    doc.waitForDone()


def _studio_layer_to_qimage(doc, layer):
    w, h = doc.width(), doc.height()
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    try:
        raw = layer.pixelData(0, 0, w, h)
        if raw:
            img = QImage(raw, w, h, w * 4, QImage.Format_ARGB32).copy()
    except Exception:
        pass
    return img


def _studio_ctx():
    return {
        "get_doc": _studio_get_doc,
        "get_app": _get_app,
        "find_layer": _find_layer,
        "parse_qcolor": parse_qcolor,
        "ease": _ease,
        "apply_paint_commands": _apply_paint_commands,
        "load_cached_image": _load_cached_image,
        "draw_frame_image": _studio_draw_frame_image,
        "get_or_create_anim_layer": _studio_get_or_create_anim_layer,
        "layer_to_qimage": _studio_layer_to_qimage,
    }


def _import_studio_module(mod_name):
    import importlib
    try:
        return importlib.import_module("." + mod_name, package=__package__)
    except Exception:
        return importlib.import_module(mod_name)


def _handle_animation_rig(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "animate_rig", force=True, skip=bool((payload or {}).get("skipCheckpoint", False)))
    mod = _import_studio_module("studio_rig")
    return _attach_auto_cp(mod.animate_rig(_studio_ctx(), payload or {}), cp)


def _handle_animation_lipsync(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "lipsync_audio", force=True, skip=bool((payload or {}).get("skipCheckpoint", False)))
    mod = _import_studio_module("studio_rig")
    return _attach_auto_cp(mod.lipsync_audio(_studio_ctx(), payload or {}), cp)


def _handle_animation_camera(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "animate_camera", force=True, skip=bool((payload or {}).get("skipCheckpoint", False)))
    mod = _import_studio_module("studio_comp")
    return _attach_auto_cp(mod.animate_camera(_studio_ctx(), payload or {}), cp)


def _handle_canvas_style_preset(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "style_preset", force=True, skip=bool((payload or {}).get("skipCheckpoint", False)))
    mod = _import_studio_module("studio_comp")
    return _attach_auto_cp(mod.apply_style_preset(_studio_ctx(), payload or {}), cp)


def _handle_animation_sakuga_fx(payload):
    _RENDER_MANAGER.assert_not_rendering()
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "sakuga_fx", force=True, skip=bool((payload or {}).get("skipCheckpoint", False)))
    mod = _import_studio_module("sakuga_fx")
    return _attach_auto_cp(mod.animate_sakuga_fx(_studio_ctx(), payload or {}), cp)


# ---------------------------------------------------------------------------
# Endpoint handlers (run on main thread via dispatcher)
# ---------------------------------------------------------------------------

def _handle_health():
    app = _get_app()
    doc = app.activeDocument()
    return {
        "ok": True,
        "bridgeVersion": BRIDGE_VERSION,
        "kritaVersion": app.version(),
        "activeDocument": doc.name() if doc is not None else None,
        "port": PORT,
        "pythonEnabled": _is_python_enabled(),
        "activeRenderJob": _RENDER_MANAGER.active_capture_job_id(),
        "checkpointCount": _CHECKPOINT_MANAGER.count_for_doc(doc),
    }


def _handle_scene():
    doc = _get_active_doc()
    if doc is None:
        return {"ok": True, "document": None, "layers": []}
    root = doc.rootNode()
    layers = []
    if root is not None:
        layers = [_layer_to_dict(c) for c in root.childNodes()]
    return {
        "ok": True,
        "document": {
            "name": doc.name(),
            "width": doc.width(),
            "height": doc.height(),
            "resolution": doc.resolution(),
            "colorModel": doc.colorModel(),
            "colorDepth": doc.colorDepth(),
        },
        "layers": layers,
    }


def _handle_document_create(payload):
    name = payload.get("name", "Untitled")
    width = payload.get("width", 1920)
    height = payload.get("height", 1080)
    resolution = payload.get("resolution", 300)
    colorModel = payload.get("colorModel", "RGBA")
    colorDepth = payload.get("colorDepth", "U8")
    bgColor = payload.get("bgColor", "#FFFFFF")
    doc = _create_document(
        name, width, height, resolution, colorModel, colorDepth, bgColor
    )
    return {
        "ok": True,
        "name": doc.name(),
        "width": doc.width(),
        "height": doc.height(),
    }


def _handle_document_open(payload):
    path = payload.get("path")
    if not path:
        raise RuntimeError("Missing 'path'")
    doc = _open_document(path)
    return {"ok": True, "name": doc.name()}


def _handle_document_export(payload):
    path = payload.get("path")
    if not path:
        raise RuntimeError("Missing 'path'")
    fmt = payload.get("format", "png")
    return _export_document(path, fmt)


def _handle_canvas_capture(payload):
    return _qa_capture_canvas(
        _bridge_ctx(),
        max_width=payload.get("maxWidth", 1024),
        out_path=payload.get("outPath"),
        region=payload.get("region"),
        zoom=payload.get("zoom"),
        scaling=payload.get("scaling", "smooth"),
        layer_name=payload.get("layerName"),
        frame=payload.get("frame"),
    )


def _handle_canvas_compare(payload):
    action = payload.get("action")
    if not action:
        raise BridgeHttpError(400, "Missing 'action'")
    return _COMPARE_STORE.compare_canvas(
        _bridge_ctx(),
        action=action,
        tag=payload.get("tag", "default"),
        region=payload.get("region"),
        layer_name=payload.get("layerName"),
        frame=payload.get("frame"),
        include_diff=bool(payload.get("includeDiff", True)),
        max_width=payload.get("maxWidth", 1280),
        out_path=payload.get("outPath"),
        threshold=payload.get("threshold", 4),
    )


def _handle_project_checkpoint(payload):
    action = payload.get("action")
    if not action:
        raise BridgeHttpError(400, "Missing 'action'")
    ctx = _bridge_ctx()
    if action == "save":
        return _CHECKPOINT_MANAGER.save(ctx, label=payload.get("label") or "manual", auto=False)
    if action == "list":
        return _CHECKPOINT_MANAGER.list(ctx)
    if action == "restore":
        _RENDER_MANAGER.assert_not_rendering()
        cp_id = payload.get("checkpointId") or "latest"
        return _CHECKPOINT_MANAGER.restore(
            ctx,
            checkpoint_id=cp_id,
            restore_to_path=payload.get("restoreToPath"),
            close_current=bool(payload.get("closeCurrent", False)),
        )
    if action == "prune":
        return _CHECKPOINT_MANAGER.prune(ctx, keep_last=payload.get("keepLast", 5))
    raise BridgeHttpError(400, "Unknown checkpoint action: %s" % action)


def _handle_project_history(payload):
    _RENDER_MANAGER.assert_not_rendering()
    action = payload.get("action")
    if not action:
        raise BridgeHttpError(400, "Missing 'action'")
    return _safety_history_action(_bridge_ctx(), action, steps=payload.get("steps", 1))


def _handle_project_validate(payload):
    return _qa_validate_project(
        _bridge_ctx(),
        kra_path=payload.get("kraPath"),
        test_reopen=bool(payload.get("testReopen", False)),
        expected_layers=payload.get("expectedLayers"),
        expected_frames=payload.get("expectedFrames"),
        expected_files=payload.get("expectedFiles"),
        reference_manifests=payload.get("referenceManifests"),
        curve_checks=payload.get("curveChecks"),
        motion_checks=payload.get("motionChecks"),
    )


def _handle_layer_transform(payload):
    layer_name = payload.get("layerName")
    if not layer_name:
        raise BridgeHttpError(400, "Missing 'layerName'")
    return _ops_layer_transform(
        _bridge_ctx(),
        layer_name=layer_name,
        translate_x=payload.get("translateX", 0.0),
        translate_y=payload.get("translateY", 0.0),
        scale_x=payload.get("scaleX", 1.0),
        scale_y=payload.get("scaleY", 1.0),
        rotate=payload.get("rotate", 0.0),
        flip_x=bool(payload.get("flipX", False)),
        flip_y=bool(payload.get("flipY", False)),
        pivot=payload.get("pivot", "center"),
        interpolation=payload.get("interpolation", "smooth"),
        frame=payload.get("frame", "current"),
        skip_checkpoint=bool(payload.get("skipCheckpoint", False)),
    )


def _handle_layer_manage(payload):
    action = payload.get("action")
    if action == "reorder":
        name = payload.get("name")
        position = payload.get("position")
        if not name or not position:
            raise BridgeHttpError(400, "Missing 'name' or 'position' for reorder")
        return _ops_layer_reorder(
            _bridge_ctx(),
            name=name,
            position=position,
            target_layer_name=payload.get("targetLayerName"),
            parent_name=payload.get("parentName"),
            allow_keyframe_loss=bool(payload.get("allowKeyframeLoss", False)),
            skip_checkpoint=bool(payload.get("skipCheckpoint", False)),
        )
    if action in ("delete", "merge_down", "create_clipping_group", "create", "duplicate"):
        _RENDER_MANAGER.assert_not_rendering()
    cp = None
    if action in ("delete", "merge_down", "create_clipping_group"):
        ctx = _bridge_ctx()
        cp = ctx["maybe_auto_checkpoint"](
            _get_active_doc(),
            "layer_%s" % action,
            force=True,
            skip=bool(payload.get("skipCheckpoint", False)),
        )
    res = _layer_manage(
        action,
        payload.get("name"),
        payload.get("layerType", "paintlayer"),
        payload.get("parentName"),
        payload.get("newName"),
        payload.get("visible"),
        payload.get("opacity"),
        payload.get("blendingMode"),
        payload.get("inheritAlpha"),
        payload.get("alphaLock"),
        payload.get("colorLabel"),
        payload.get("clipLayerName"),
        payload.get("clipBlendingMode"),
    )
    return _attach_auto_cp(res, cp)


def _handle_mask_add(payload):
    layerName = payload.get("layerName")
    if not layerName:
        raise RuntimeError("Missing 'layerName'")
    return _mask_add(
        layerName,
        payload.get("maskType", "transparencymask"),
        payload.get("maskName"),
        payload.get("filterName"),
        payload.get("filterConfig", {}),
        payload.get("commands"),
    )


def _handle_check_silhouette(payload):
    return _check_silhouette(
        payload.get("mode", "both"),
        payload.get("layerName"),
        payload.get("maxWidth", 1024),
        payload.get("outPath"),
    )


def _handle_extract_sprite(payload):
    # S1 locked workflow: PNG sprite extraction is legacy-only. References must
    # be traced 1:1 into layered .kra masters via krita_trace_reference_layers.
    if not payload.get("allowRasterExtraction"):
        raise BridgeHttpError(
            422,
            "Locked workflow: direct PNG extraction (krita_extract_sprite) is disabled. "
            "Trace the reference 1:1 with krita_trace_reference_layers + manifestPath instead, "
            "or pass allowRasterExtraction:true for legacy projects.",
        )
    src = payload.get("sourcePath")
    out = payload.get("outPath")
    if not src or not out:
        raise RuntimeError("Missing 'sourcePath' or 'outPath'")
    return _extract_sprite(
        src,
        out,
        payload.get("crop"),
        payload.get("keyColor", "auto"),
        payload.get("tolerance", 36),
        payload.get("feather", 18),
        bool(payload.get("autoTrim", True)),
        payload.get("previewMaxWidth", 512),
        payload.get("mode", "flood"),
        payload.get("seedPoints"),
    )


def _handle_composite_grade(payload):
    return _composite_grade(
        payload.get("layerName", "Composite_Grade_FX"),
        payload.get("vignetteStrength", 0.35),
        payload.get("vignetteColor", "#0B1020"),
        payload.get("lightColor"),
        payload.get("lightX"),
        payload.get("lightY"),
        payload.get("lightRadius"),
        payload.get("grainStrength", 0.04),
        payload.get("blurLayerName"),
        payload.get("blurRadius", 0),
    )


def _handle_draw_symmetric(payload):
    return _draw_symmetric(
        payload.get("layerName", "Symmetry"),
        payload.get("mode", "mirror_x"),
        payload.get("copies", 4),
        payload.get("cx"),
        payload.get("cy"),
        bool(payload.get("clear", False)),
        payload.get("commands", []),
    )


def _handle_tile_pattern(payload):
    return _tile_pattern(
        payload.get("layerName", "TilePattern"),
        bool(payload.get("clear", False)),
        payload.get("commands", []),
        payload.get("previewRepeat", 0),
        payload.get("previewMaxWidth", 900),
        payload.get("outPath"),
        payload.get("toggleWrapAround"),
    )


def _handle_layer_import_image(payload):
    # S1 locked workflow: PNG/JPEG imports are legacy-only (see extract_sprite).
    if not payload.get("allowRasterImport"):
        raise BridgeHttpError(
            422,
            "Locked workflow: direct PNG/JPEG import (krita_import_image) is disabled. "
            "Trace the reference 1:1 with krita_trace_reference_layers + manifestPath instead, "
            "or pass allowRasterImport:true for legacy projects.",
        )
    path = payload.get("path")
    if not path:
        raise RuntimeError("Missing 'path'")
    return _layer_import_image(
        path,
        payload.get("layerName", "Imported"),
        payload.get("x", 0),
        payload.get("y", 0),
        payload.get("width"),
        payload.get("height"),
        payload.get("opacity", 255),
        payload.get("blendingMode", "normal"),
    )


def _handle_draw_svg(payload):
    svg = payload.get("svg")
    if not svg:
        raise RuntimeError("Missing 'svg'")
    return _draw_svg(
        payload.get("layerName", "Vector"),
        svg,
        bool(payload.get("clear", False)),
    )


def _handle_draw_raster(payload):
    # S1 locked workflow: raster `image` commands are legacy-only at this entry
    # point (batch/rig internal paths remain for existing legacy projects).
    _cmds = payload.get("commands") or []
    if not payload.get("allowRasterImport") and any(
        isinstance(c, dict) and c.get("type") == "image" for c in _cmds
    ):
        raise BridgeHttpError(
            422,
            "Locked workflow: draw_raster image commands are disabled. "
            "Use traced 1:1 .kra layers (krita_trace_reference_layers) instead, "
            "or pass allowRasterImport:true for legacy projects.",
        )
    return _draw_raster(
        payload.get("layerName", "Paint"),
        bool(payload.get("clear", False)),
        payload.get("commands", []),
    )


def _handle_filter_apply(payload):
    _RENDER_MANAGER.assert_not_rendering()
    layerName = payload.get("layerName")
    filterName = payload.get("filterName")
    if not layerName or not filterName:
        raise BridgeHttpError(400, "Missing 'layerName' or 'filterName'")
    ctx = _bridge_ctx()
    cp = ctx["maybe_auto_checkpoint"](_get_active_doc(), "filter_%s" % filterName, force=True, skip=bool(payload.get("skipCheckpoint", False)))
    res = _filter_apply(layerName, filterName, payload.get("config", {}))
    return _attach_auto_cp(res, cp)


def _write_qimage_to_layer(doc, layer_name, qimg):
    """Write an RGBA8888 QImage to a named paint layer (creating it if needed)."""
    layer = doc.nodeByName(layer_name)
    if layer is None:
        layer = doc.createNode(layer_name, "paintlayer")
        doc.rootNode().addChildNode(layer, None)
    bgra = qimg.convertToFormat(QImage.Format_ARGB32)
    ptr = bgra.constBits()
    ptr.setsize(bgra.byteCount())
    layer.setPixelData(bytes(ptr), 0, 0, bgra.width(), bgra.height())
    return layer


def _layer_to_qimage(doc, layer_name):
    layer = doc.nodeByName(layer_name)
    if layer is None:
        raise RuntimeError("Layer not found: %s" % layer_name)
    w, h = doc.width(), doc.height()
    raw = layer.pixelData(0, 0, w, h)
    return QImage(bytes(raw), w, h, w * 4, QImage.Format_ARGB32).convertToFormat(QImage.Format_RGBA8888)


def _handle_reference_analyze(payload):
    from . import style_reference
    app = Krita.instance()
    doc = app.activeDocument() if app else None
    return style_reference.analyze_reference(doc, payload, write_qimage_to_layer_fn=_write_qimage_to_layer)


def _handle_reference_compare(payload):
    from . import style_reference
    doc = _get_active_doc()
    return style_reference.compare_reference(doc, payload, layer_to_qimage_fn=_layer_to_qimage)


def _handle_colorize_fill(payload):
    from . import style_reference
    doc = _get_active_doc()
    return style_reference.colorize_fill(
        doc, payload,
        layer_to_qimage_fn=_layer_to_qimage,
        write_qimage_to_layer_fn=_write_qimage_to_layer,
    )


def _handle_reference_trace_layers(payload):
    from . import style_reference
    doc = _get_active_doc()
    res = style_reference.decompose_reference_layers(doc, payload, write_qimage_to_layer_fn=_write_qimage_to_layer)
    shapes = res.pop("vectorShapes", None) if isinstance(res, dict) else None
    if shapes and doc is not None:
        prefix = str(payload.get("layerPrefix", ""))
        layer_names = []
        try:
            dw, dh = doc.width(), doc.height()
            for gi, grp in enumerate(shapes):
                hexcol = str(grp.get("color") or "#000000").lstrip("#")
                lname = f"{prefix}06_Shapes_{gi}_{hexcol}"
                body = "".join(
                    f'<path d="{d}" fill="{grp.get("color")}" fill-rule="evenodd"/>'
                    for d in (grp.get("paths") or [])
                )
                svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{dw}" height="{dh}" '
                       f'viewBox="0 0 {dw} {dh}">{body}</svg>')
                _draw_svg(lname, svg, True)
                node = _find_layer(doc, lname)
                if node is not None and hasattr(node, "setVisible"):
                    node.setVisible(False)
                layer_names.append(lname)
            res["vectorShapeLayers"] = layer_names
        except Exception as exc:
            res["vectorShapeWarning"] = str(exc)
    if shapes is not None and isinstance(res, dict):
        res["vectorShapes"] = [
            {"color": g.get("color"), "pathCount": g.get("pathCount"),
             "pointCount": g.get("pointCount"), "paths": (g.get("paths") or [])[:20]}
            for g in shapes
        ]
    return res


def _handle_python_execute(payload):
    code = payload.get("code")
    if code is None:
        raise BridgeHttpError(400, "Missing 'code'")
    return _PYTHON_GATE.execute(
        _bridge_ctx(),
        code=code,
        confirmed=bool(payload.get("confirmed", False)),
        approval_token=payload.get("approvalToken"),
        skip_checkpoint=bool(payload.get("skipCheckpoint", False)),
    )


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    dispatcher = None  # set by extension

    def log_message(self, format, *args):
        # Silence default stderr logging
        pass

    def _send_json(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _dispatch(self, fn, *args):
        try:
            data = self.dispatcher.call(fn, *args)
            if isinstance(data, dict) and "ok" in data:
                self._send_json(200, data)
            else:
                self._send_json(200, {"ok": True, "data": data})
        except BridgeHttpError as exc:
            body = {"ok": False, "error": exc.message}
            if exc.details is not None:
                body["details"] = exc.details
            self._send_json(exc.status_code, body)
        except Exception as exc:
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                },
            )

    def _run_direct(self, fn, *args):
        """Run non-Qt-main-thread handlers (e.g. render job manager) directly on HTTP thread."""
        try:
            data = fn(*args)
            if isinstance(data, dict) and "ok" in data:
                self._send_json(200, data)
            else:
                self._send_json(200, {"ok": True, "data": data})
        except BridgeHttpError as exc:
            body = {"ok": False, "error": exc.message}
            if exc.details is not None:
                body["details"] = exc.details
            self._send_json(exc.status_code, body)
        except Exception as exc:
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                },
            )

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/health":
            self._dispatch(_handle_health)
        elif path == "/scene":
            self._dispatch(_handle_scene)
        elif path == "/animation/render/status":
            from urllib.parse import parse_qs
            qs = parse_qs(query)
            job_id = qs.get("jobId", [None])[0]
            self._run_direct(_RENDER_MANAGER.get_status, job_id)
        elif path == "/animation/pass_export/status":
            from urllib.parse import parse_qs
            qs = parse_qs(query)
            job_id = qs.get("jobId", [None])[0]
            self._run_direct(_PASS_MANAGER.get_status, job_id)
        else:
            self._send_json(404, {"ok": False, "error": "Not found: %s" % path})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        payload = self._read_json()
        if path == "/document/create":
            self._dispatch(_handle_document_create, payload)
        elif path == "/shot/create":
            self._dispatch(_handle_shot_create, payload)
        elif path == "/document/open":
            self._dispatch(_handle_document_open, payload)
        elif path == "/document/export":
            self._dispatch(_handle_document_export, payload)
        elif path == "/project/checkpoint":
            self._dispatch(_handle_project_checkpoint, payload)
        elif path == "/project/history":
            self._dispatch(_handle_project_history, payload)
        elif path == "/project/validate":
            self._dispatch(_handle_project_validate, payload)
        elif path == "/canvas/capture":
            self._dispatch(_handle_canvas_capture, payload)
        elif path == "/canvas/compare":
            self._dispatch(_handle_canvas_compare, payload)
        elif path == "/canvas/check_silhouette":
            self._dispatch(_handle_check_silhouette, payload)
        elif path == "/canvas/colorize_fill":
            self._dispatch(_handle_colorize_fill, payload)
        elif path == "/canvas/composite_grade":
            self._dispatch(_handle_composite_grade, payload)
        elif path == "/sprite/extract":
            self._dispatch(_handle_extract_sprite, payload)
        elif path == "/layer/manage":
            self._dispatch(_handle_layer_manage, payload)
        elif path == "/layer/transform":
            self._dispatch(_handle_layer_transform, payload)
        elif path == "/mask/add":
            self._dispatch(_handle_mask_add, payload)
        elif path == "/layer/import_image":
            self._dispatch(_handle_layer_import_image, payload)
        elif path == "/draw/svg":
            self._dispatch(_handle_draw_svg, payload)
        elif path == "/draw/raster":
            self._dispatch(_handle_draw_raster, payload)
        elif path == "/draw/symmetric":
            self._dispatch(_handle_draw_symmetric, payload)
        elif path == "/draw/tile_pattern":
            self._dispatch(_handle_tile_pattern, payload)
        elif path == "/filter/apply":
            self._dispatch(_handle_filter_apply, payload)
        elif path == "/python/execute":
            self._dispatch(_handle_python_execute, payload)
        elif path == "/animation/setup":
            self._dispatch(_handle_animation_setup, payload)
        elif path == "/animation/draw_frame":
            self._dispatch(_handle_animation_draw_frame, payload)
        elif path == "/animation/draw_frames_batch":
            self._dispatch(_handle_animation_draw_frames_batch, payload)
        elif path == "/animation/tween":
            self._dispatch(_handle_animation_tween, payload)
        elif path == "/animation/timeline":
            self._dispatch(_handle_animation_timeline, payload)
        elif path == "/animation/spritesheet":
            self._dispatch(_handle_animation_spritesheet, payload)
        elif path == "/animation/contact_sheet":
            self._dispatch(_handle_animation_contact_sheet, payload)
        elif path == "/animation/render":
            self._run_direct(_handle_animation_render_offthread, self.dispatcher, payload)
        elif path == "/animation/render/status":
            self._run_direct(_RENDER_MANAGER.get_status, payload.get("jobId"))
        elif path == "/animation/render/cancel":
            self._run_direct(_RENDER_MANAGER.cancel, payload.get("jobId"))
        elif path == "/animation/pass_export":
            self._run_direct(_handle_pass_export_offthread, self.dispatcher, payload)
        elif path == "/animation/pass_export/status":
            self._run_direct(_PASS_MANAGER.get_status, payload.get("jobId"))
        elif path == "/animation/pass_export/cancel":
            self._run_direct(_PASS_MANAGER.cancel, payload.get("jobId"))
        elif path == "/animation/rig/start":
            self._run_direct(_handle_animation_rig_offthread, self.dispatcher, payload)
        elif path == "/animation/rig/status":
            self._run_direct(_RIG_MANAGER.get_status, payload.get("jobId"))
        elif path == "/animation/rig/cancel":
            self._run_direct(_RIG_MANAGER.cancel, payload.get("jobId"))
        elif path == "/storyboard/read":
            self._dispatch(_handle_storyboard_read, payload)
        elif path == "/reference/extract_sheet":
            self._dispatch(_handle_extract_character_sheet, payload)
        elif path == "/anatomy":
            self._run_direct(_handle_anatomy, payload)
        elif path == "/layer/crop_content":
            self._dispatch(_handle_crop_layers, payload)
        elif path == "/animation/rig":
            self._dispatch(_handle_animation_rig, payload)
        elif path == "/animation/lipsync":
            self._dispatch(_handle_animation_lipsync, payload)
        elif path == "/animation/camera":
            self._dispatch(_handle_animation_camera, payload)
        elif path == "/canvas/style_preset":
            self._dispatch(_handle_canvas_style_preset, payload)
        elif path == "/animation/sakuga_fx":
            self._dispatch(_handle_animation_sakuga_fx, payload)
        elif path == "/reference/analyze":
            self._dispatch(_handle_reference_analyze, payload)
        elif path == "/reference/compare":
            self._dispatch(_handle_reference_compare, payload)
        elif path == "/reference/trace_layers":
            self._dispatch(_handle_reference_trace_layers, payload)
        else:
            self._send_json(404, {"ok": False, "error": "Not found: %s" % path})


# ---------------------------------------------------------------------------
# Extension
# ---------------------------------------------------------------------------

class KritaMcpBridgeExtension(Extension):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._server = None
        self._server_thread = None
        self._dispatcher = None

    def setup(self):
        QTimer.singleShot(0, self.start)

    def createActions(self, window):
        self.start()

    def start(self):
        if self._server is not None:
            return
        self._dispatcher = MainThreadDispatcher()
        self._dispatcher.start()
        Handler.dispatcher = self._dispatcher

        try:
            self._server = ThreadingHTTPServer((HOST, PORT), Handler)
        except OSError as exc:
            # Port in use or similar; log and bail
            print("KritaMcpBridge: failed to bind %s:%d: %s" % (HOST, PORT, exc))
            self._dispatcher.stop()
            self._dispatcher = None
            return

        self._server.daemon_threads = True
        self._server_thread = threading.Thread(
            target=self._server.serve_forever,
            name="KritaMcpBridgeHTTP",
            daemon=True,
        )
        self._server_thread.start()
        print("KritaMcpBridge: listening on http://%s:%d" % (HOST, PORT))

    def stop(self):
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        if self._server_thread is not None:
            try:
                self._server_thread.join(timeout=2.0)
            except Exception:
                pass
            self._server_thread = None
        if self._dispatcher is not None:
            self._dispatcher.stop()
            self._dispatcher = None


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

_extension_instance = None


def register():
    """Register the extension with Krita. Safe to call multiple times."""
    global _extension_instance
    if _extension_instance is not None:
        return _extension_instance
    app = Krita.instance()
    ext = KritaMcpBridgeExtension(app)
    app.addExtension(ext)
    _extension_instance = ext
    return ext


# Auto-register when imported inside Krita
try:
    register()
except Exception:
    pass