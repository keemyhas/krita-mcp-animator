"""
bridge.py - Krita 5 MCP Bridge Plugin

Provides a local HTTP JSON API for controlling Krita from external tools.
All Krita/Qt GUI operations are marshalled onto the Qt main thread via a
queue + QTimer pump. The HTTP server runs in a daemon thread.
"""

import base64
import contextlib
import io
import json
import os
import queue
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
MAIN_THREAD_TIMEOUT = 120.0
TIMER_INTERVAL_MS = 20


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
            except Exception as exc:
                result_box["ok"] = False
                result_box["error"] = str(exc)
                result_box["traceback"] = traceback.format_exc()
            finally:
                done_event.set()
            processed += 1

    def call(self, fn, *args, timeout=MAIN_THREAD_TIMEOUT):
        """Run fn(*args) on the main thread and return its result.

        Raises RuntimeError on timeout or if fn raised.
        """
        result_box = {}
        done_event = threading.Event()
        self._queue.put((fn, args, result_box, done_event))
        if not done_event.wait(timeout):
            raise RuntimeError(
                "Timed out waiting for main thread after %.1fs" % timeout
            )
        if not result_box.get("ok"):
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

    # Fill background layer if requested
    if bgColor is not None and str(bgColor).lower() != "transparent":
        color = parse_qcolor(bgColor)
        root = doc.rootNode()
        bg_layer = None
        if root is not None:
            for c in root.childNodes():
                if c.type() == "paintlayer":
                    bg_layer = c
                    break
        if bg_layer is not None:
            # Build a QImage in ARGB32 (BGRA in memory) and write pixel data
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
        return {"path": path, "format": "kra"}
    doc.setBatchmode(True)
    info = InfoObject()
    ok = doc.exportImage(path, info)
    if not ok:
        raise RuntimeError("exportImage failed for %s" % path)
    return {"path": path, "format": fmt_l or "png"}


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


def _layer_manage(
    action,
    name,
    layerType,
    parentName,
    newName,
    visible,
    opacity,
    blendingMode,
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
        if lt == "paintlayer":
            layer = doc.createNode(name or "Paint Layer", "paintlayer")
        elif lt == "vectorlayer":
            layer = doc.createNode(name or "Vector Layer", "vectorlayer")
        elif lt == "grouplayer":
            layer = doc.createNode(name or "Group Layer", "grouplayer")
        else:
            raise RuntimeError("Unsupported layerType: %s" % layerType)
        parent.addChildNode(layer, None)
        if visible is not None:
            layer.setVisible(bool(visible))
        if opacity is not None:
            layer.setOpacity(int(opacity))
        if blendingMode is not None:
            layer.setBlendingMode(str(blendingMode))
        doc.refreshProjection()
        doc.waitForDone()
        return {"action": "create", "name": layer.name()}

    if action == "delete":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        layer.remove()
        doc.refreshProjection()
        doc.waitForDone()
        return {"action": "delete", "name": name}

    if action == "update":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        if newName is not None:
            layer.setName(str(newName))
        if visible is not None:
            layer.setVisible(bool(visible))
        if opacity is not None:
            layer.setOpacity(int(opacity))
        if blendingMode is not None:
            layer.setBlendingMode(str(blendingMode))
        doc.refreshProjection()
        doc.waitForDone()
        return {"action": "update", "name": layer.name()}

    if action == "set_active":
        layer = _find_layer(doc, name)
        if layer is None:
            raise RuntimeError("Layer not found: %s" % name)
        doc.setActiveNode(layer)
        doc.refreshProjection()
        doc.waitForDone()
        return {"action": "set_active", "name": layer.name()}

    raise RuntimeError("Unknown action: %s" % action)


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
    if layer is None or layer.type() != "vectorlayer":
        root = doc.rootNode()
        layer = doc.createNode(layerName or "Vector", "vectorlayer")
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
            cx = float(cmd.get("cx", 0))
            cy = float(cmd.get("cy", 0))
            radius = float(cmd.get("radius", 100))
            grad = QRadialGradient(cx, cy, radius)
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
        elif ctype == "text":
            x = float(cmd.get("x", 0))
            y = float(cmd.get("y", 0))
            text = str(cmd.get("text", ""))
            color = parse_qcolor(cmd.get("color", "#000000"))
            font_family = str(cmd.get("font", "Arial"))
            size = int(cmd.get("size", 32))
            bold = bool(cmd.get("bold", False))
            font = QFont(font_family, size)
            font.setBold(bold)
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
        layer.setOnionSkinEnabled(flag)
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


def _handle_animation_setup(payload):
    return _animation_setup(
        payload.get("fps", 24),
        payload.get("startFrame", 0),
        payload.get("endFrame", 47),
        payload.get("animatedLayers", []),
    )


def _handle_animation_draw_frame(payload):
    return _animation_draw_frame(
        payload.get("layerName", "AnimLayer"),
        payload.get("frame", 0),
        payload.get("clear", True),
        payload.get("commands", []),
    )


def _handle_animation_draw_frames_batch(payload):
    return _animation_draw_frames_batch(
        payload.get("layerName", "AnimLayer"),
        payload.get("frames", []),
    )


def _handle_animation_timeline(payload):
    action = payload.get("action")
    if not action:
        raise RuntimeError("Missing 'action'")
    return _animation_timeline(
        action,
        payload.get("frame"),
        payload.get("layerName"),
        payload.get("enabled"),
    )


def _handle_animation_spritesheet(payload):
    outPath = payload.get("outPath")
    if not outPath:
        raise RuntimeError("Missing 'outPath'")
    return _animation_export_spritesheet(
        outPath,
        payload.get("columns"),
        payload.get("startFrame"),
        payload.get("endFrame"),
        payload.get("frameWidth"),
        payload.get("frameHeight"),
        payload.get("metaJsonPath"),
    )


def _handle_animation_render(payload):
    outDir = payload.get("outDir")
    if not outDir:
        raise RuntimeError("Missing 'outDir'")
    return _animation_render(
        outDir,
        payload.get("prefix", "frame_"),
        payload.get("startFrame"),
        payload.get("endFrame"),
        payload.get("exportMp4"),
        payload.get("exportGif"),
        payload.get("gifWidth"),
    )


# ---------------------------------------------------------------------------
# Endpoint handlers (run on main thread via dispatcher)
# ---------------------------------------------------------------------------

def _handle_health():
    app = _get_app()
    doc = app.activeDocument()
    return {
        "ok": True,
        "kritaVersion": app.version(),
        "activeDocument": doc.name() if doc is not None else None,
        "port": PORT,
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
    maxWidth = payload.get("maxWidth", 1024)
    outPath = payload.get("outPath")
    return _capture_canvas(maxWidth, outPath)


def _handle_layer_manage(payload):
    return _layer_manage(
        payload.get("action"),
        payload.get("name"),
        payload.get("layerType", "paintlayer"),
        payload.get("parentName"),
        payload.get("newName"),
        payload.get("visible"),
        payload.get("opacity"),
        payload.get("blendingMode"),
    )


def _handle_layer_import_image(payload):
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
    return _draw_raster(
        payload.get("layerName", "Paint"),
        bool(payload.get("clear", False)),
        payload.get("commands", []),
    )


def _handle_filter_apply(payload):
    layerName = payload.get("layerName")
    filterName = payload.get("filterName")
    if not layerName or not filterName:
        raise RuntimeError("Missing 'layerName' or 'filterName'")
    return _filter_apply(layerName, filterName, payload.get("config", {}))


def _handle_python_execute(payload):
    code = payload.get("code")
    if code is None:
        raise RuntimeError("Missing 'code'")
    return _python_execute(code)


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
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._dispatch(_handle_health)
        elif path == "/scene":
            self._dispatch(_handle_scene)
        else:
            self._send_json(404, {"ok": False, "error": "Not found: %s" % path})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        payload = self._read_json()
        if path == "/document/create":
            self._dispatch(_handle_document_create, payload)
        elif path == "/document/open":
            self._dispatch(_handle_document_open, payload)
        elif path == "/document/export":
            self._dispatch(_handle_document_export, payload)
        elif path == "/canvas/capture":
            self._dispatch(_handle_canvas_capture, payload)
        elif path == "/layer/manage":
            self._dispatch(_handle_layer_manage, payload)
        elif path == "/layer/import_image":
            self._dispatch(_handle_layer_import_image, payload)
        elif path == "/draw/svg":
            self._dispatch(_handle_draw_svg, payload)
        elif path == "/draw/raster":
            self._dispatch(_handle_draw_raster, payload)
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
        elif path == "/animation/timeline":
            self._dispatch(_handle_animation_timeline, payload)
        elif path == "/animation/spritesheet":
            self._dispatch(_handle_animation_spritesheet, payload)
        elif path == "/animation/render":
            self._dispatch(_handle_animation_render, payload)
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