import base64
import hashlib
import json
import os
import tempfile
from collections import OrderedDict
from datetime import datetime, timezone

try:
    from .safety import BridgeHttpError, is_valid_kra_zip
except Exception:
    from safety import BridgeHttpError, is_valid_kra_zip

try:
    from .curve_ops import tangent_jumps as _tangent_jumps, analyze_keyframe_motion as _analyze_motion
except Exception:
    try:
        from curve_ops import tangent_jumps as _tangent_jumps, analyze_keyframe_motion as _analyze_motion
    except Exception:
        _tangent_jumps = None
        _analyze_motion = None

try:
    from PyQt5.QtCore import Qt, QRect
    from PyQt5.QtGui import QImage, QPainter, QColor, QFont, QPen
except Exception:
    Qt = None
    QRect = None
    QImage = None
    QPainter = None
    QColor = None
    QFont = None
    QPen = None

try:
    from krita import Krita
except Exception:
    Krita = None


# ---------------------------------------------------------------------------
# Locked 1:1 reference gate (S1): manifest.json QA thresholds enforced in code
# ---------------------------------------------------------------------------

DEFAULT_MIN_INK_F1 = 0.90
DEFAULT_MIN_IOU = 0.92


def _gate_thresholds(manifest, spec=None):
    stored = manifest.get("thresholds") if isinstance(manifest, dict) else None
    if not isinstance(stored, dict):
        stored = {}
    spec = spec if isinstance(spec, dict) else {}

    def pick(key, default):
        for src in (spec, stored):
            v = src.get(key)
            if v is not None:
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
        return float(default)

    return {
        "minInkF1": pick("minInkF1", DEFAULT_MIN_INK_F1),
        "minIoU": pick("minIoU", DEFAULT_MIN_IOU),
    }


def evaluate_reference_manifest(manifest, spec=None):
    """Evaluate one parsed manifest dict against thresholds (pure, no Qt)."""
    failures = []
    if not isinstance(manifest, dict):
        return {"passed": False, "failures": ["manifest is not a JSON object"], "thresholds": _gate_thresholds({}, spec)}
    thresholds = _gate_thresholds(manifest, spec)
    if manifest.get("locked") is not True:
        failures.append("manifest.locked is not true")
    qa = manifest.get("qa")
    if not isinstance(qa, dict):
        failures.append("qa missing (run krita_compare_reference with manifestPath to lock QA)")
        return {"passed": False, "failures": failures, "thresholds": thresholds}

    def check(label, metrics):
        if not isinstance(metrics, dict):
            failures.append("%s: metrics missing" % label)
            return
        for key, thr_key in (("inkEdgeF1", "minInkF1"), ("silhouetteIoU", "minIoU")):
            v = metrics.get(key)
            if v is None:
                failures.append("%s: %s missing" % (label, key))
            elif float(v) < thresholds[thr_key]:
                failures.append("%s: %s=%.4f < %.2f" % (label, key, float(v), thresholds[thr_key]))

    check("full", qa)
    subs = qa.get("subRegions")
    if isinstance(subs, dict):
        for name, metrics in subs.items():
            check("subRegion:%s" % name, metrics)
    return {"passed": not failures, "failures": failures, "thresholds": thresholds}


def evaluate_reference_gate(specs):
    """Evaluate reference manifest specs: [path | {path, minInkF1?, minIoU?}].

    Returns {passed, results:[{path, passed, failures, thresholds}]}.
    Re-evaluates stored QA metrics against thresholds (never trusts a
    stored `passed` flag alone)."""
    results = []
    for spec in specs or []:
        if isinstance(spec, str):
            spec = {"path": spec}
        if not isinstance(spec, dict):
            results.append({"path": str(spec), "passed": False,
                            "failures": ["invalid manifest spec"], "thresholds": _gate_thresholds({})})
            continue
        path = spec.get("path") or spec.get("manifestPath")
        if not path or not os.path.isfile(str(path)):
            results.append({"path": str(path), "passed": False,
                            "failures": ["manifest file not found: %s" % path],
                            "thresholds": _gate_thresholds({}, spec)})
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
        except Exception as exc:
            results.append({"path": str(path), "passed": False,
                            "failures": ["manifest unreadable: %s" % exc],
                            "thresholds": _gate_thresholds({}, spec)})
            continue
        ev = evaluate_reference_manifest(manifest, spec)
        failures = list(ev["failures"])
        # W6: tamper-evident lock - if the manifest carries a reference hash,
        # the reference file on disk must still hash-match (any drift fails).
        _sha = manifest.get("referenceSha256") if isinstance(manifest, dict) else None
        _ref = manifest.get("referencePath") if isinstance(manifest, dict) else None
        if _sha and _ref and os.path.isfile(str(_ref)):
            try:
                _h = hashlib.sha256()
                with open(str(_ref), "rb") as _fh:
                    for _chunk in iter(lambda: _fh.read(1 << 16), b""):
                        _h.update(_chunk)
                if _h.hexdigest() != _sha:
                    failures.append("reference file changed since lock (sha256 mismatch): %s" % _ref)
            except Exception as _exc:
                failures.append("reference hash check failed: %s" % _exc)
        results.append({"path": str(path), "passed": ev["passed"] and not failures,
                        "failures": failures, "thresholds": ev["thresholds"]})
    return {"passed": bool(results) and all(r["passed"] for r in results), "results": results}


def clamp_region(x, y, width, height, canvas_w, canvas_h):
    x = int(x)
    y = int(y)
    width = int(width)
    height = int(height)
    canvas_w = int(canvas_w)
    canvas_h = int(canvas_h)
    x0 = max(0, min(x, canvas_w))
    y0 = max(0, min(y, canvas_h))
    x1 = max(0, min(x + width, canvas_w))
    y1 = max(0, min(y + height, canvas_h))
    rw = x1 - x0
    rh = y1 - y0
    if rw <= 0 or rh <= 0:
        raise BridgeHttpError(400, "Region is empty after clamping to canvas bounds")
    return (x0, y0, rw, rh)


def compute_rgba_diff(before_bytes, after_bytes, width, height, threshold=4):
    width = int(width)
    height = int(height)
    expected = width * height * 4
    if len(before_bytes) != expected or len(after_bytes) != expected:
        raise BridgeHttpError(400, "Buffer size does not match width*height*4")
    threshold = int(threshold)
    total = width * height
    changed = 0
    min_x = width
    min_y = height
    max_x = -1
    max_y = -1
    diff = bytearray(expected)
    b_before = before_bytes
    b_after = after_bytes
    for i in range(0, expected, 4):
        b1 = b_before[i]
        g1 = b_before[i + 1]
        r1 = b_before[i + 2]
        a1 = b_before[i + 3]
        b2 = b_after[i]
        g2 = b_after[i + 1]
        r2 = b_after[i + 2]
        a2 = b_after[i + 3]
        d = max(abs(b1 - b2), abs(g1 - g2), abs(r1 - r2), abs(a1 - a2))
        if d > threshold:
            changed += 1
            px = (i // 4) % width
            py = (i // 4) // width
            if px < min_x:
                min_x = px
            if px > max_x:
                max_x = px
            if py < min_y:
                min_y = py
            if py > max_y:
                max_y = py
            diff[i] = 40
            diff[i + 1] = 40
            diff[i + 2] = 255
            diff[i + 3] = 255
        else:
            gray = int((b2 * 0.114 + g2 * 0.587 + r2 * 0.299) * 0.35)
            diff[i] = gray
            diff[i + 1] = gray
            diff[i + 2] = gray
            diff[i + 3] = 255
    bbox = None
    if changed > 0:
        bbox = [min_x, min_y, max_x - min_x + 1, max_y - min_y + 1]
    pct = round((changed / float(total)) * 100.0, 3) if total > 0 else 0.0
    return {
        "changedPixels": changed,
        "totalPixels": total,
        "changedPercent": pct,
        "diffBoundingBox": bbox,
        "diffBytes": diff,
    }


def select_contact_frames(frames=None, start_frame=0, end_frame=0, step=None, max_frames=16):
    max_frames = max(1, int(max_frames or 16))
    if frames is not None:
        uniq = sorted(set(int(f) for f in frames))
        if len(uniq) > max_frames:
            if max_frames == 1:
                return [uniq[0]]
            idxs = [int(round(i * (len(uniq) - 1) / float(max_frames - 1))) for i in range(max_frames)]
            out = []
            seen = set()
            for i in idxs:
                if i not in seen:
                    seen.add(i)
                    out.append(uniq[i])
            return out
        return uniq
    sf = int(start_frame)
    ef = int(end_frame)
    if step is not None:
        st = int(step)
        if st < 1:
            st = 1
        return list(range(sf, ef + 1, st))[:max_frames]
    if ef <= sf:
        return [sf]
    count = min(max_frames, ef - sf + 1)
    if count == 1:
        return [sf]
    out = []
    for i in range(count):
        f = int(round(sf + (ef - sf) * (i / float(count - 1))))
        if not out or out[-1] != f:
            out.append(f)
    if out[-1] != ef:
        out[-1] = ef
    return out


def _save_png(img, out_path):
    if out_path:
        parent = os.path.dirname(os.path.abspath(out_path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        path = out_path
    else:
        fd, path = tempfile.mkstemp(prefix="krita_capture_", suffix=".png")
        os.close(fd)
    if not img.save(path, "PNG"):
        raise BridgeHttpError(500, f"Failed to save PNG to {path}")
    with open(path, "rb") as f:
        data = f.read()
    return path, base64.b64encode(data).decode("ascii")


def _qimage_from_bytes(data, width, height):
    img = QImage(bytes(data), width, height, width * 4, QImage.Format_ARGB32)
    return img.copy()


def capture_canvas_enhanced(ctx, max_width=1024, out_path=None, region=None, zoom=None,
                            scaling="smooth", layer_name=None, frame=None):
    doc = ctx["get_doc"]()
    if doc is None:
        raise BridgeHttpError(404, "No active document")
    orig_frame = doc.currentTime()
    try:
        if frame is not None:
            doc.setCurrentTime(int(frame))
            doc.refreshProjection()
            doc.waitForDone()
        cw, ch = doc.width(), doc.height()
        if region:
            rx, ry, rw, rh = clamp_region(region["x"], region["y"], region["width"], region["height"], cw, ch)
        else:
            rx, ry, rw, rh = 0, 0, cw, ch
        if layer_name:
            layer = ctx["find_layer"](doc, layer_name)
            if layer is None:
                raise BridgeHttpError(404, f"Layer not found: {layer_name}")
            try:
                raw = layer.projectionPixelData(rx, ry, rw, rh)
            except Exception:
                raw = layer.pixelData(rx, ry, rw, rh)
            img = QImage(bytes(raw), rw, rh, rw * 4, QImage.Format_ARGB32).copy()
        else:
            img = doc.projection(rx, ry, rw, rh).copy()
        qt_mode = Qt.FastTransformation if str(scaling or "smooth").lower() == "nearest" else Qt.SmoothTransformation
        if zoom is not None:
            z = max(0.25, min(8.0, float(zoom)))
            tw = max(1, int(round(img.width() * z)))
            th = max(1, int(round(img.height() * z)))
            img = img.scaled(tw, th, Qt.IgnoreAspectRatio, qt_mode)
        if max_width and img.width() > int(max_width):
            mw = int(max_width)
            mh = max(1, int(round(img.height() * (mw / float(img.width())))))
            img = img.scaled(mw, mh, Qt.IgnoreAspectRatio, qt_mode)
        path, b64 = _save_png(img, out_path)
        return {
            "ok": True,
            "path": path,
            "width": img.width(),
            "height": img.height(),
            "sourceRegion": {"x": rx, "y": ry, "width": rw, "height": rh},
            "zoom": zoom,
            "scaling": scaling or "smooth",
            "layerName": layer_name,
            "frame": int(frame) if frame is not None else orig_frame,
            "base64Png": b64,
        }
    finally:
        if frame is not None:
            try:
                doc.setCurrentTime(orig_frame)
                doc.refreshProjection()
                doc.waitForDone()
            except Exception:
                pass


class CanvasCompareStore:
    def __init__(self, max_entries=16):
        self.max_entries = int(max_entries)
        self._store = OrderedDict()

    def _put(self, tag, entry):
        if tag in self._store:
            self._store.move_to_end(tag)
        self._store[tag] = entry
        while len(self._store) > self.max_entries:
            self._store.popitem(last=False)

    def _capture_raw(self, ctx, region, layer_name, frame):
        doc = ctx["get_doc"]()
        if doc is None:
            raise BridgeHttpError(404, "No active document")
        orig_frame = doc.currentTime()
        try:
            if frame is not None:
                doc.setCurrentTime(int(frame))
                doc.refreshProjection()
                doc.waitForDone()
            cw, ch = doc.width(), doc.height()
            if region:
                rx, ry, rw, rh = clamp_region(region["x"], region["y"], region["width"], region["height"], cw, ch)
            else:
                rx, ry, rw, rh = 0, 0, cw, ch
            if layer_name:
                layer = ctx["find_layer"](doc, layer_name)
                if layer is None:
                    raise BridgeHttpError(404, f"Layer not found: {layer_name}")
                try:
                    raw = layer.projectionPixelData(rx, ry, rw, rh)
                except Exception:
                    raw = layer.pixelData(rx, ry, rw, rh)
                img = QImage(bytes(raw), rw, rh, rw * 4, QImage.Format_ARGB32).copy()
            else:
                img = doc.projection(rx, ry, rw, rh).copy()
            img = img.convertToFormat(QImage.Format_ARGB32)
            ptr = img.bits()
            ptr.setsize(rw * rh * 4)
            data = bytes(ptr)
            return data, rw, rh, {"x": rx, "y": ry, "width": rw, "height": rh}, int(frame) if frame is not None else orig_frame
        finally:
            if frame is not None:
                try:
                    doc.setCurrentTime(orig_frame)
                    doc.refreshProjection()
                    doc.waitForDone()
                except Exception:
                    pass

    def compare_canvas(self, ctx, action, tag="default", region=None, layer_name=None, frame=None,
                       include_diff=True, max_width=1280, out_path=None, threshold=4):
        tag = tag or "default"
        if action == "clear":
            if tag == "*":
                self._store.clear()
            else:
                self._store.pop(tag, None)
            return {"ok": True, "action": "clear", "tag": tag}
        if action == "snapshot_before":
            data, rw, rh, reg_dict, active_frame = self._capture_raw(ctx, region, layer_name, frame)
            self._put(tag, {
                "bytes": data,
                "width": rw,
                "height": rh,
                "region": reg_dict,
                "layerName": layer_name,
                "frame": active_frame,
                "capturedAt": datetime.now(timezone.utc).isoformat(),
            })
            return {
                "ok": True,
                "action": "snapshot_before",
                "tag": tag,
                "width": rw,
                "height": rh,
                "region": reg_dict,
                "layerName": layer_name,
                "frame": active_frame,
            }
        if action == "compare":
            base = self._store.get(tag)
            if base is None:
                raise BridgeHttpError(404, f"No before-snapshot found for tag '{tag}'. Call krita_compare_canvas with action='snapshot_before' first.")
            reg = region if region is not None else base["region"]
            ln = layer_name if layer_name is not None else base["layerName"]
            after_bytes, rw, rh, reg_dict, _ = self._capture_raw(ctx, reg, ln, frame)
            if rw != base["width"] or rh != base["height"]:
                raise BridgeHttpError(400, "Current capture dimensions differ from baseline snapshot")
            diff = compute_rgba_diff(base["bytes"], after_bytes, rw, rh, threshold=int(threshold or 4))
            before_img = _qimage_from_bytes(base["bytes"], rw, rh)
            after_img = _qimage_from_bytes(after_bytes, rw, rh)
            panels = [("Before", before_img), ("After", after_img)]
            if include_diff:
                panels.append(("Diff", _qimage_from_bytes(diff["diffBytes"], rw, rh)))
            header_h = 28
            divider = 4
            total_w = sum(p[1].width() for p in panels) + divider * (len(panels) - 1)
            total_h = header_h + rh
            comp = QImage(total_w, total_h, QImage.Format_ARGB32)
            comp.fill(QColor("#0E1118"))
            painter = QPainter(comp)
            try:
                font = QFont()
                font.setPixelSize(14)
                font.setBold(True)
                painter.setFont(font)
                x = 0
                for label, pimg in panels:
                    painter.fillRect(QRect(x, 0, pimg.width(), header_h), QColor("#141824"))
                    painter.setPen(QColor("#FFFFFF"))
                    painter.drawText(QRect(x + 8, 0, pimg.width() - 16, header_h), Qt.AlignVCenter | Qt.AlignLeft, label)
                    painter.drawImage(x, header_h, pimg)
                    x += pimg.width() + divider
            finally:
                painter.end()
            mw = int(max_width or 1280)
            if comp.width() > mw:
                mh = max(1, int(round(comp.height() * (mw / float(comp.width())))))
                comp = comp.scaled(mw, mh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            path, b64 = _save_png(comp, out_path)
            return {
                "ok": True,
                "action": "compare",
                "tag": tag,
                "changedPixels": diff["changedPixels"],
                "totalPixels": diff["totalPixels"],
                "changedPercent": diff["changedPercent"],
                "diffBoundingBox": diff["diffBoundingBox"],
                "region": reg_dict,
                "width": comp.width(),
                "height": comp.height(),
                "path": path,
                "base64Png": b64,
            }
        raise BridgeHttpError(400, f"Unknown compare action: {action}")


def validate_project(ctx, kra_path=None, test_reopen=False, expected_layers=None,
                     expected_frames=None, expected_files=None, reference_manifests=None,
                     curve_checks=None, motion_checks=None):
    checks = []
    failures = []

    def record(name, passed, detail=""):
        entry = {"name": name, "passed": bool(passed), "detail": detail}
        checks.append(entry)
        if not passed:
            failures.append(entry)
        return passed

    doc = None
    try:
        doc = ctx["get_doc"]()
    except Exception:
        doc = None
    if doc is not None and doc.width() > 0 and doc.height() > 0:
        record("active_document", True, f"{doc.width()}x{doc.height()}")
    else:
        record("active_document", False, "No active document or invalid dimensions")

    if kra_path:
        exists = os.path.isfile(kra_path)
        size = os.path.getsize(kra_path) if exists else 0
        valid_zip = False
        if exists and size > 0:
            try:
                valid_zip = bool(is_valid_kra_zip(kra_path))
            except Exception:
                valid_zip = False
        record("kra_file", exists and size > 0 and valid_zip,
               f"exists={exists} size={size} validZip={valid_zip}")
        if test_reopen and valid_zip:
            app = ctx["get_app"]() if callable(ctx.get("get_app")) else (Krita.instance() if Krita is not None else None)
            reopened = None
            try:
                reopened = app.openDocument(kra_path) if app is not None else None
                ok = reopened is not None and reopened.width() > 0 and reopened.height() > 0
                detail = ""
                if ok:
                    try:
                        lc = len(reopened.rootNode().childNodes())
                    except Exception:
                        lc = -1
                    detail = f"{reopened.width()}x{reopened.height()} layers={lc}"
                record("kra_reopen", ok, detail)
            except Exception as e:
                record("kra_reopen", False, str(e))
            finally:
                if reopened is not None:
                    try:
                        reopened.close()
                    except Exception:
                        pass

    if expected_layers:
        for item in expected_layers:
            if isinstance(item, str):
                spec = {"name": item}
            else:
                spec = dict(item)
            name = spec.get("name")
            layer = None
            try:
                layer = ctx["find_layer"](doc, name) if doc is not None else None
            except Exception:
                layer = None
            if layer is None:
                record(f"layer:{name}", False, "not found")
                continue
            ok = True
            details = []
            if "type" in spec and spec["type"] is not None:
                try:
                    lt = layer.type()
                except Exception:
                    lt = None
                if str(lt) != str(spec["type"]):
                    ok = False
                    details.append(f"type={lt} expected={spec['type']}")
            if "visible" in spec and spec["visible"] is not None:
                try:
                    vis = bool(layer.visible())
                except Exception:
                    vis = None
                if vis != bool(spec["visible"]):
                    ok = False
                    details.append(f"visible={vis} expected={spec['visible']}")
            if spec.get("nonEmpty"):
                try:
                    b = layer.bounds()
                    ne = b.width() > 0 and b.height() > 0
                except Exception:
                    ne = False
                if not ne:
                    ok = False
                    details.append("empty bounds")
            record(f"layer:{name}", ok, "; ".join(details) if details else "ok")

    if expected_frames and doc is not None:
        orig_frame = doc.currentTime()
        try:
            for spec in expected_frames:
                lname = spec.get("layerName")
                frames = spec.get("frames") or []
                non_empty = bool(spec.get("nonEmpty", False))
                layer = None
                try:
                    layer = ctx["find_layer"](doc, lname)
                except Exception:
                    layer = None
                if layer is None:
                    record(f"frames:{lname}", False, "layer not found")
                    continue
                try:
                    animated = bool(layer.animated())
                except Exception:
                    animated = False
                if not animated:
                    record(f"frames:{lname}", False, "layer not animated")
                    continue
                all_ok = True
                details = []
                for f in frames:
                    f = int(f)
                    try:
                        has_kf = bool(layer.hasKeyframeAtTime(f))
                    except Exception:
                        has_kf = False
                    if not has_kf:
                        all_ok = False
                        details.append(f"missing keyframe {f}")
                        continue
                    if non_empty:
                        try:
                            doc.setCurrentTime(f)
                            doc.waitForDone()
                            b = layer.bounds()
                            if not (b.width() > 0 and b.height() > 0):
                                all_ok = False
                                details.append(f"empty at {f}")
                        except Exception as e:
                            all_ok = False
                            details.append(f"error at {f}: {e}")
                record(f"frames:{lname}", all_ok, "; ".join(details) if details else "ok")
        finally:
            try:
                doc.setCurrentTime(orig_frame)
                doc.waitForDone()
            except Exception:
                pass

    if expected_files:
        image_exts = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff")
        for item in expected_files:
            if isinstance(item, str):
                spec = {"path": item}
            else:
                spec = dict(item)
            p = spec.get("path")
            min_bytes = int(spec.get("minBytes", 1) or 1)
            exists = bool(p) and os.path.isfile(p)
            size = os.path.getsize(p) if exists else 0
            ok = exists and size >= min_bytes
            details = [f"exists={exists}", f"size={size}"]
            if ok:
                ext = os.path.splitext(p)[1].lower()
                check_decode = spec.get("checkImageDecode", ext in image_exts)
                if check_decode and QImage is not None:
                    try:
                        img = QImage(p)
                        if img.isNull():
                            ok = False
                            details.append("decode failed")
                    except Exception as e:
                        ok = False
                        details.append(f"decode error: {e}")
            record(f"file:{p}", ok, "; ".join(details))

    if reference_manifests is not None:
        if not reference_manifests:
            record("reference_gate", False, "referenceManifests supplied but empty")
        else:
            gate = evaluate_reference_gate(reference_manifests)
            for res in gate["results"]:
                detail = "; ".join(res["failures"]) if res["failures"] else (
                    "inkF1>=%.2f IoU>=%.2f" % (res["thresholds"]["minInkF1"], res["thresholds"]["minIoU"]))
                record(f"reference_gate:{res['path']}", res["passed"], detail)

    if curve_checks:
        for ci, spec in enumerate(curve_checks):
            if not isinstance(spec, dict):
                record(f"curve_qa:{ci}", False, "check spec must be an object")
                continue
            cname = str(spec.get("name") or f"curve{ci}")
            thr = float(spec.get("maxTangentJumpDeg", 35.0))
            if _tangent_jumps is None:
                record(f"curve_qa:{cname}", False, "curve_ops unavailable")
                continue
            try:
                jumps = _tangent_jumps(spec.get("points") or [], closed=bool(spec.get("closed", False)))
                mx = max(jumps) if jumps else 0.0
                record(f"curve_qa:{cname}", mx <= thr, f"maxTangentJump={mx:.1f}deg thr={thr}")
            except Exception as exc:
                record(f"curve_qa:{cname}", False, str(exc))

    if motion_checks:
        for ci, spec in enumerate(motion_checks):
            if not isinstance(spec, dict):
                record(f"motion_qa:{ci}", False, "check spec must be an object")
                continue
            mname = str(spec.get("name") or f"motion{ci}")
            if _analyze_motion is None:
                record(f"motion_qa:{mname}", False, "curve_ops unavailable")
                continue
            try:
                if spec.get("type") == "foot_skate":
                    try:
                        from .studio_rig import foot_skate_report as _foot_report
                        from .curve_ops import evaluate_easing as _ev_ease
                    except Exception:
                        from studio_rig import foot_skate_report as _foot_report
                        from curve_ops import evaluate_easing as _ev_ease
                    _stub = lambda u, mode="ease_in_out": _ev_ease(mode, u)  # noqa: E731
                    _rep = _foot_report(spec.get("keyframes") or [], spec.get("bones") or [],
                                        spec.get("footBones") or [], _stub,
                                        float(spec.get("groundY", 0)), spec.get("rootBone"),
                                        foot_points=spec.get("footPoints"))
                    _thr = spec.get("maxSkate")
                    _passed = True if _thr is None else _rep["maxSkate"] <= float(_thr)
                    record(f"motion_qa:{mname}", _passed,
                           f"maxSkate={_rep['maxSkate']} meanSkate={_rep['meanSkate']} "
                           f"contacts={_rep['contacts']} worstFrame={_rep['worstFrame']} thr={_thr}")
                    continue
                analysis = _analyze_motion(spec.get("keyframes") or [])
                thr_raw = spec.get("maxVelocityJump")
                passed = True if thr_raw is None else analysis["maxJump"] <= float(thr_raw)
                record(f"motion_qa:{mname}", passed,
                       f"maxVelocityJump={analysis['maxJump']} thr={thr_raw}")
            except Exception as exc:
                record(f"motion_qa:{mname}", False, str(exc))

    return {
        "ok": True,
        "passed": len(failures) == 0,
        "checkCount": len(checks),
        "failureCount": len(failures),
        "summary": f"{len(checks) - len(failures)}/{len(checks)} checks passed",
        "checks": checks,
        "failures": failures,
    }


def render_contact_sheet(ctx, frames=None, start_frame=None, end_frame=None, step=None,
                         max_frames=16, columns=4, thumb_width=320, include_labels=True,
                         out_path=None):
    doc = ctx["get_doc"]()
    if doc is None:
        raise BridgeHttpError(404, "No active document")
    sf = doc.fullClipRangeStartTime() if start_frame is None else int(start_frame)
    ef = doc.fullClipRangeEndTime() if end_frame is None else int(end_frame)
    selected = select_contact_frames(frames=frames, start_frame=sf, end_frame=ef,
                                     step=step, max_frames=int(max_frames or 16))
    if not selected:
        raise BridgeHttpError(400, "No frames selected for contact sheet")
    fps = doc.framesPerSecond() or 24
    cw, ch = doc.width(), doc.height()
    tw = max(64, int(thumb_width or 320))
    th = max(36, int(round(tw * (ch / float(max(1, cw))))))
    cols = max(1, min(len(selected), int(columns or 4)))
    rows = (len(selected) + cols - 1) // cols
    header_h = 24 if include_labels else 0
    pad = 8
    sheet_w = cols * (tw + pad) + pad
    sheet_h = rows * (th + header_h + pad) + pad
    sheet = QImage(sheet_w, sheet_h, QImage.Format_ARGB32)
    sheet.fill(QColor("#0E1118"))
    orig_frame = doc.currentTime()
    painter = QPainter(sheet)
    try:
        font = QFont()
        font.setPixelSize(12)
        painter.setFont(font)
        for idx, f in enumerate(selected):
            col = idx % cols
            row = idx // cols
            x = pad + col * (tw + pad)
            y = pad + row * (th + header_h + pad)
            try:
                doc.setCurrentTime(int(f))
                doc.refreshProjection()
                doc.waitForDone()
                img = doc.projection(0, 0, cw, ch).copy()
                thumb = img.scaled(tw, th, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                painter.drawImage(x, y, thumb)
            except Exception:
                painter.fillRect(QRect(x, y, tw, th), QColor("#1A1F2B"))
            if include_labels:
                painter.fillRect(QRect(x, y + th, tw, header_h), QColor("#141824"))
                painter.setPen(QColor("#FFFFFF"))
                label = f"F{int(f):04d}  ({int(f) / float(fps):.2f}s)"
                painter.drawText(QRect(x + 6, y + th, tw - 12, header_h),
                                 Qt.AlignVCenter | Qt.AlignLeft, label)
            painter.setPen(QPen(QColor("#2A3142"), 1))
            painter.drawRect(QRect(x, y, tw - 1, th + header_h - 1))
    finally:
        painter.end()
        try:
            doc.setCurrentTime(orig_frame)
            doc.refreshProjection()
            doc.waitForDone()
        except Exception:
            pass
    path, b64 = _save_png(sheet, out_path)
    return {
        "ok": True,
        "path": path,
        "width": sheet.width(),
        "height": sheet.height(),
        "columns": cols,
        "rows": rows,
        "frames": selected,
        "fps": fps,
        "base64Png": b64,
    }