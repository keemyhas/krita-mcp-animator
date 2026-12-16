"""Layer animation operations for the Krita 5 MCP bridge plugin.

This module provides layer reordering, pixel-level transforms, and timeline
playback controls. Pure helper functions are importable outside Krita for
unit testing.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from .safety import BridgeHttpError
except ImportError:  # pragma: no cover - fallback for direct imports
    from safety import BridgeHttpError  # type: ignore

try:  # pragma: no cover - Krita/PyQt5 unavailable in unit tests
    from PyQt5.QtCore import QPointF, Qt
    from PyQt5.QtGui import QImage, QPainter
except Exception:  # pragma: no cover
    QPointF = None  # type: ignore
    Qt = None  # type: ignore
    QImage = None  # type: ignore
    QPainter = None  # type: ignore

try:  # pragma: no cover
    from krita import Krita  # type: ignore
except Exception:  # pragma: no cover
    Krita = None  # type: ignore


_VALID_POSITIONS = ("top", "bottom", "up", "down", "above", "below")


def compute_reorder_list(
    names: Sequence[str],
    target_name: str,
    position: str,
    relative_to: Optional[str] = None,
) -> List[str]:
    """Compute a new sibling ordering (bottom-to-top) for a layer reorder.

    Krita's ``childNodes()`` order is bottom-to-top: index 0 is the bottom-most
    layer and index -1 is the top-most layer.
    """
    if position not in _VALID_POSITIONS:
        raise BridgeHttpError(400, f"Invalid reorder position: {position}")

    names_list = list(names)
    if target_name not in names_list:
        raise BridgeHttpError(404, f"Layer not found among siblings: {target_name}")

    idx = names_list.index(target_name)
    n = len(names_list)

    if position == "bottom":
        new_idx = 0
    elif position == "top":
        new_idx = n - 1
    elif position == "up":
        new_idx = min(n - 1, idx + 1)
    elif position == "down":
        new_idx = max(0, idx - 1)
    elif position == "above":
        if relative_to is None or relative_to not in names_list:
            raise BridgeHttpError(
                400, f"relative_to layer not found among siblings: {relative_to}"
            )
        if relative_to == target_name:
            raise BridgeHttpError(
                400, "relative_to must differ from target layer for 'above'"
            )
        rel_idx = names_list.index(relative_to)
        # Remove target first, then compute insertion index in the reduced list.
        reduced = [x for i, x in enumerate(names_list) if i != idx]
        rel_idx_reduced = reduced.index(relative_to)
        # Place immediately AFTER relative_to (higher index = visually above).
        insert_at = rel_idx_reduced + 1
        reduced.insert(insert_at, target_name)
        return reduced
    elif position == "below":
        if relative_to is None or relative_to not in names_list:
            raise BridgeHttpError(
                400, f"relative_to layer not found among siblings: {relative_to}"
            )
        if relative_to == target_name:
            raise BridgeHttpError(
                400, "relative_to must differ from target layer for 'below'"
            )
        reduced = [x for i, x in enumerate(names_list) if i != idx]
        rel_idx_reduced = reduced.index(relative_to)
        # Place immediately BEFORE relative_to (lower index = visually below).
        insert_at = rel_idx_reduced
        reduced.insert(insert_at, target_name)
        return reduced
    else:  # pragma: no cover - defensive
        raise BridgeHttpError(400, f"Invalid reorder position: {position}")

    reduced = [x for i, x in enumerate(names_list) if i != idx]
    reduced.insert(new_idx, target_name)
    return reduced


def compute_transformed_rect(
    rx: float,
    ry: float,
    rw: float,
    rh: float,
    tx: float,
    ty: float,
    sx: float,
    sy: float,
    rotate_deg: float,
    flip_x: bool,
    flip_y: bool,
    px: float,
    py: float,
) -> Tuple[int, int, int, int]:
    """Compute the integer bounding box of a transformed rectangle.

    The rectangle ``(rx, ry, rw, rh)`` is transformed around pivot ``(px, py)``
    by scale/flip, rotation (degrees clockwise, matching QPainter), and
    translation. A 2px padding is added for anti-aliasing.
    """
    eff_sx = -float(sx) if flip_x else float(sx)
    eff_sy = -float(sy) if flip_y else float(sy)
    rad = math.radians(float(rotate_deg))
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    corners = [
        (rx, ry),
        (rx + rw, ry),
        (rx + rw, ry + rh),
        (rx, ry + rh),
    ]

    xs: List[float] = []
    ys: List[float] = []
    for cx, cy in corners:
        # Translate to pivot
        lx = cx - px
        ly = cy - py
        # Scale / flip
        lx *= eff_sx
        ly *= eff_sy
        # Rotate clockwise (QPainter convention: positive angle = clockwise)
        rx_rot = lx * cos_a - ly * sin_a
        ry_rot = lx * sin_a + ly * cos_a
        # Translate back to pivot + translation
        fx = rx_rot + px + float(tx)
        fy = ry_rot + py + float(ty)
        xs.append(fx)
        ys.append(fy)

    min_x = min(xs)
    max_x = max(xs)
    min_y = min(ys)
    max_y = max(ys)

    pad = 2
    nx = int(math.floor(min_x)) - pad
    ny = int(math.floor(min_y)) - pad
    nw = int(math.ceil(max_x)) - int(math.floor(min_x)) + 2 * pad
    nh = int(math.ceil(max_y)) - int(math.floor(min_y)) + 2 * pad

    if nw < 1:
        nw = 1
    if nh < 1:
        nh = 1

    return (nx, ny, nw, nh)


def _layer_identity(layer: Any) -> Any:
    """Return a stable identity token for a layer object."""
    try:
        uid = layer.uniqueId()
        if uid is not None:
            return ("uid", uid)
    except Exception:
        pass
    return ("name", layer.name())


def layer_reorder(
    ctx: Dict[str, Any],
    name: str,
    position: str,
    target_layer_name: Optional[str] = None,
    parent_name: Optional[str] = None,
    allow_keyframe_loss: bool = False,
    skip_checkpoint: bool = False,
) -> Dict[str, Any]:
    """Reorder a layer within its parent (or reparent then reorder)."""
    ctx["assert_not_rendering"]()
    doc = ctx["get_doc"]()

    layer = ctx["find_layer"](doc, name)
    if layer is None:
        raise BridgeHttpError(404, f"Layer not found: {name}")

    auto_cp = ctx["maybe_auto_checkpoint"](
        doc, "layer_reorder", force=True, skip=skip_checkpoint
    )

    orig_parent = layer.parentNode() or doc.rootNode()

    if parent_name is not None:
        if parent_name in ("__root__", "", "root"):
            dest_parent = doc.rootNode()
        else:
            dest_parent = ctx["find_layer"](doc, parent_name)
            if dest_parent is None:
                raise BridgeHttpError(404, f"Parent layer not found: {parent_name}")
            try:
                ptype = dest_parent.type()
            except Exception:
                ptype = None
            if dest_parent != doc.rootNode() and ptype not in ("grouplayer", "root"):
                raise BridgeHttpError(
                    400,
                    f"Parent layer '{parent_name}' is not a group or root "
                    f"(type='{ptype}').",
                )
    else:
        dest_parent = orig_parent

    if dest_parent != orig_parent:
        try:
            is_animated = bool(layer.animated())
        except Exception:
            is_animated = False
        if is_animated and not allow_keyframe_loss:
            raise BridgeHttpError(
                400,
                "Reparenting an animated layer across groups in Krita may lose "
                "animation keyframes. Pass allowKeyframeLoss=true if you still "
                "want to proceed.",
            )
        dup = layer.duplicate()
        dup.setName(layer.name())
        dest_parent.addChildNode(dup, None)
        layer.remove()
        layer = dup

    children = list(dest_parent.childNodes())
    if not children:
        raise BridgeHttpError(400, "Destination parent has no children to reorder.")

    # Build unique tokens so duplicate sibling names don't collide.
    tokens: List[str] = []
    token_to_layer: Dict[str, Any] = {}
    layer_to_token: Dict[Any, str] = {}
    for i, c in enumerate(children):
        tok = f"__tok_{i}__"
        tokens.append(tok)
        token_to_layer[tok] = c
        layer_to_token[_layer_identity(c)] = tok

    target_ident = _layer_identity(layer)
    if target_ident not in layer_to_token:
        # Fallback: match by name if identity lookup failed.
        for i, c in enumerate(children):
            if c.name() == layer.name():
                target_ident = _layer_identity(c)
                break
    if target_ident not in layer_to_token:
        raise BridgeHttpError(
            404, f"Layer '{name}' not found among destination parent's children."
        )
    target_token = layer_to_token[target_ident]

    relative_token: Optional[str] = None
    if target_layer_name is not None:
        rel_layer = ctx["find_layer"](doc, target_layer_name)
        if rel_layer is None:
            raise BridgeHttpError(
                404, f"Target layer not found: {target_layer_name}"
            )
        rel_ident = _layer_identity(rel_layer)
        if rel_ident not in layer_to_token:
            # Try matching by name within dest_parent children.
            for c in children:
                if c.name() == target_layer_name:
                    rel_ident = _layer_identity(c)
                    break
        if rel_ident not in layer_to_token:
            raise BridgeHttpError(
                404,
                f"Target layer '{target_layer_name}' is not a sibling in the "
                f"destination parent.",
            )
        relative_token = layer_to_token[rel_ident]

    new_tokens = compute_reorder_list(
        tokens, target_token, position, relative_to=relative_token
    )
    new_children = [token_to_layer[t] for t in new_tokens]

    if len(new_children) != len(children):
        raise BridgeHttpError(
            500,
            f"Reorder produced mismatched child count: {len(new_children)} vs "
            f"{len(children)}",
        )

    dest_parent.setChildNodes(new_children)
    doc.refreshProjection()
    doc.waitForDone()

    return {
        "ok": True,
        "action": "reorder",
        "name": layer.name(),
        "parent": dest_parent.name(),
        "position": position,
        "siblingOrderBottomToTop": [c.name() for c in dest_parent.childNodes()],
        "autoCheckpoint": auto_cp,
    }


def layer_transform(
    ctx: Dict[str, Any],
    layer_name: str,
    translate_x: float = 0.0,
    translate_y: float = 0.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    rotate: float = 0.0,
    flip_x: bool = False,
    flip_y: bool = False,
    pivot: Any = "center",
    interpolation: str = "smooth",
    frame: Any = "current",
    skip_checkpoint: bool = False,
) -> Dict[str, Any]:
    """Apply a pixel-level transform to a paint layer."""
    ctx["assert_not_rendering"]()
    doc = ctx["get_doc"]()

    layer = ctx["find_layer"](doc, layer_name)
    if layer is None:
        raise BridgeHttpError(404, f"Layer not found: {layer_name}")

    try:
        ltype = layer.type()
    except Exception:
        ltype = None
    if ltype != "paintlayer":
        raise BridgeHttpError(
            400,
            f"krita_transform_layer currently supports paintlayer only "
            f"(got '{ltype}' for '{layer_name}').",
        )

    try:
        cmodel = doc.colorModel()
        cdepth = doc.colorDepth()
    except Exception:
        cmodel = None
        cdepth = None
    if cmodel != "RGBA" or cdepth != "U8":
        raise BridgeHttpError(
            400,
            f"Unsupported color space {cmodel}/{cdepth} for pixel transform; "
            f"only RGBA/U8 is supported safely.",
        )

    if float(scale_x) == 0.0 or float(scale_y) == 0.0:
        raise BridgeHttpError(400, "scaleX and scaleY must be non-zero")

    auto_cp = ctx["maybe_auto_checkpoint"](
        doc, "layer_transform", force=True, skip=skip_checkpoint
    )

    orig_frame = doc.currentTime()
    try:
        orig_node = doc.activeNode()
    except Exception:
        orig_node = None

    target_frames: List[int]
    try:
        is_animated = bool(layer.animated())
    except Exception:
        is_animated = False

    if frame == "all_keyframes" and is_animated:
        try:
            start_t = int(doc.fullClipRangeStartTime())
            end_t = int(doc.fullClipRangeEndTime())
        except Exception:
            start_t = int(orig_frame)
            end_t = int(orig_frame)
        found: List[int] = []
        for f in range(start_t, end_t + 1):
            try:
                if layer.hasKeyframeAtTime(f):
                    found.append(f)
            except Exception:
                continue
        target_frames = found if found else [int(orig_frame)]
    elif frame is None or frame == "current":
        target_frames = [int(orig_frame)]
    else:
        target_frames = [int(frame)]

    frames_transformed: List[int] = []
    skipped_empty: List[int] = []

    try:
        doc.setActiveNode(layer)
        cw = int(doc.width())
        ch = int(doc.height())

        for f in target_frames:
            if is_animated:
                doc.setCurrentTime(int(f))
                doc.waitForDone()

            b = layer.bounds()
            if b is None or b.isEmpty() or b.width() <= 0 or b.height() <= 0:
                skipped_empty.append(int(f))
                continue

            rx = int(b.x())
            ry = int(b.y())
            rw = int(b.width())
            rh = int(b.height())

            raw = layer.pixelData(rx, ry, rw, rh)
            if raw is None:
                skipped_empty.append(int(f))
                continue

            src_img = QImage(raw, rw, rh, rw * 4, QImage.Format_ARGB32).copy()

            if isinstance(pivot, (list, tuple)) and len(pivot) == 2:
                px = float(pivot[0])
                py = float(pivot[1])
            else:
                px = rx + rw / 2.0
                py = ry + rh / 2.0

            dx, dy, dw, dh = compute_transformed_rect(
                rx,
                ry,
                rw,
                rh,
                float(translate_x),
                float(translate_y),
                float(scale_x),
                float(scale_y),
                float(rotate),
                bool(flip_x),
                bool(flip_y),
                px,
                py,
            )

            max_w = max(1, cw * 4)
            max_h = max(1, ch * 4)
            dw = max(1, min(dw, max_w))
            dh = max(1, min(dh, max_h))

            dst_img = QImage(dw, dh, QImage.Format_ARGB32)
            dst_img.fill(Qt.transparent)

            painter = QPainter(dst_img)
            try:
                painter.setRenderHint(QPainter.Antialiasing, True)
                smooth = str(interpolation or "smooth").lower() != "nearest"
                painter.setRenderHint(QPainter.SmoothPixmapTransform, smooth)

                painter.translate(-dx, -dy)
                painter.translate(px + float(translate_x), py + float(translate_y))
                if float(rotate) != 0.0:
                    painter.rotate(float(rotate))
                eff_sx = -float(scale_x) if flip_x else float(scale_x)
                eff_sy = -float(scale_y) if flip_y else float(scale_y)
                painter.scale(eff_sx, eff_sy)
                painter.translate(-px, -py)
                painter.drawImage(QPointF(rx, ry), src_img)
            finally:
                painter.end()

            # Clear old bounds so no ghost pixels remain.
            try:
                layer.setPixelData(bytes(rw * rh * 4), rx, ry, rw, rh)
            except Exception:
                pass

            ptr = dst_img.bits()
            ptr.setsize(dst_img.byteCount())
            dst_bytes = bytes(ptr)
            layer.setPixelData(dst_bytes, dx, dy, dw, dh)

            frames_transformed.append(int(f))
    finally:
        try:
            doc.setCurrentTime(int(orig_frame))
        except Exception:
            pass
        if orig_node is not None:
            try:
                doc.setActiveNode(orig_node)
            except Exception:
                pass
        try:
            doc.refreshProjection()
            doc.waitForDone()
        except Exception:
            pass

    return {
        "ok": True,
        "layer": layer.name(),
        "framesTransformed": frames_transformed,
        "skippedEmptyFrames": skipped_empty,
        "transform": {
            "translateX": translate_x,
            "translateY": translate_y,
            "scaleX": scale_x,
            "scaleY": scale_y,
            "rotate": rotate,
            "flipX": flip_x,
            "flipY": flip_y,
            "pivot": pivot,
            "interpolation": interpolation,
        },
        "autoCheckpoint": auto_cp,
    }


def _get_krita_action(ctx: Dict[str, Any], name: str) -> Any:
    """Look up a Krita action by name, returning None if unavailable."""
    try:
        app = ctx["get_app"]() if isinstance(ctx, dict) and callable(ctx.get("get_app")) else (Krita.instance() if Krita is not None else None)
        if app is None:
            return None
        return app.action(name)
    except Exception:
        return None


def _trigger_action(action: Any) -> bool:
    """Trigger a QAction if it exists and is enabled. Returns True on success."""
    if action is None:
        return False
    try:
        if hasattr(action, "isEnabled") and not action.isEnabled():
            return False
        action.trigger()
        return True
    except Exception:
        return False


def _collect_animated_layers(node: Any, out: List[Any]) -> None:
    """Recursively collect animated layers from a node tree."""
    try:
        children = list(node.childNodes())
    except Exception:
        children = []
    for child in children:
        try:
            if child.animated():
                out.append(child)
        except Exception:
            pass
        try:
            if child.type() == "grouplayer":
                _collect_animated_layers(child, out)
        except Exception:
            pass


def _keyframes_for_layer(layer: Any, start_t: int, end_t: int) -> List[int]:
    """Return list of keyframe times for a layer within [start_t, end_t]."""
    frames: List[int] = []
    for f in range(int(start_t), int(end_t) + 1):
        try:
            if layer.hasKeyframeAtTime(f):
                frames.append(f)
        except Exception:
            continue
    return frames


def timeline_playback(
    ctx: Dict[str, Any],
    action: str,
    frame: Optional[int] = None,
    layer_name: Optional[str] = None,
    enabled: Optional[bool] = None,
    start_frame: Optional[int] = None,
    end_frame: Optional[int] = None,
    fps: Optional[int] = None,
    skip_checkpoint: bool = False,
) -> Dict[str, Any]:
    """Control timeline playback and animation state."""
    ctx["assert_not_rendering"]()
    doc = ctx["get_doc"]()

    if action == "set_frame":
        if frame is None:
            raise BridgeHttpError(400, "frame is required for set_frame")
        doc.setCurrentTime(int(frame))
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "set_frame",
            "currentFrame": int(doc.currentTime()),
        }

    if action == "get_status":
        try:
            cur = int(doc.currentTime())
        except Exception:
            cur = 0
        try:
            cur_fps = int(doc.framesPerSecond())
        except Exception:
            cur_fps = 0
        try:
            full_start = int(doc.fullClipRangeStartTime())
            full_end = int(doc.fullClipRangeEndTime())
        except Exception:
            full_start, full_end = 0, 0
        try:
            pb_start = int(doc.playBackStartTime())
            pb_end = int(doc.playBackEndTime())
        except Exception:
            pb_start, pb_end = full_start, full_end

        animated: List[Any] = []
        try:
            _collect_animated_layers(doc.rootNode(), animated)
        except Exception:
            pass

        animated_info = []
        for lay in animated:
            try:
                lname = lay.name()
            except Exception:
                lname = ""
            kfs = _keyframes_for_layer(lay, full_start, full_end)
            animated_info.append({"name": lname, "keyframes": kfs})

        return {
            "ok": True,
            "action": "get_status",
            "currentFrame": cur,
            "fps": cur_fps,
            "fullClipRange": [full_start, full_end],
            "playbackRange": [pb_start, pb_end],
            "animatedLayers": animated_info,
        }

    if action in ("play", "pause", "toggle_play", "stop"):
        toggle_action = _get_krita_action(ctx, "toggle_playback")
        stop_action = _get_krita_action(ctx, "stop_playback") or _get_krita_action(ctx, "stop")
        note = ""

        if action == "play":
            triggered = False
            if toggle_action is not None:
                try:
                    checkable = bool(toggle_action.isCheckable())
                    checked = bool(toggle_action.isChecked()) if checkable else False
                except Exception:
                    checkable = False
                    checked = False
                if checkable and checked:
                    note = "Playback already active."
                else:
                    triggered = _trigger_action(toggle_action)
                    if not triggered:
                        note = "toggle_playback action could not be triggered."
            else:
                note = "toggle_playback action not available."
            return {
                "ok": True,
                "action": "play",
                "triggered": triggered,
                "note": note,
            }

        if action == "pause":
            triggered = False
            if toggle_action is not None:
                try:
                    checkable = bool(toggle_action.isCheckable())
                    checked = bool(toggle_action.isChecked()) if checkable else False
                except Exception:
                    checkable = False
                    checked = False
                if checkable and checked:
                    triggered = _trigger_action(toggle_action)
                    note = "Paused via toggle_playback."
                else:
                    if stop_action is not None:
                        triggered = _trigger_action(stop_action)
                        note = "Paused via stop_playback."
                    else:
                        triggered = _trigger_action(toggle_action)
                        note = "Paused via toggle_playback (fallback)."
            else:
                note = "No playback action available."
            return {
                "ok": True,
                "action": "pause",
                "triggered": triggered,
                "note": note,
            }

        if action == "toggle_play":
            triggered = _trigger_action(toggle_action)
            if not triggered:
                note = "toggle_playback action not available or disabled."
            return {
                "ok": True,
                "action": "toggle_play",
                "triggered": triggered,
                "note": note,
            }

        # action == "stop"
        triggered = False
        if toggle_action is not None:
            try:
                checkable = bool(toggle_action.isCheckable())
                checked = bool(toggle_action.isChecked()) if checkable else False
            except Exception:
                checkable = False
                checked = False
            if checkable and checked:
                triggered = _trigger_action(toggle_action)
        if not triggered and stop_action is not None:
            triggered = _trigger_action(stop_action)
        try:
            seek_to = int(doc.playBackStartTime())
        except Exception:
            try:
                seek_to = int(doc.fullClipRangeStartTime())
            except Exception:
                seek_to = 0
        try:
            doc.setCurrentTime(seek_to)
            doc.refreshProjection()
            doc.waitForDone()
        except Exception:
            pass
        return {
            "ok": True,
            "action": "stop",
            "triggered": triggered,
            "currentFrame": seek_to,
        }

    if action == "step_next":
        next_f = int(doc.currentTime()) + 1
        doc.setCurrentTime(next_f)
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "step_next",
            "currentFrame": int(doc.currentTime()),
        }

    if action == "step_prev":
        prev_f = max(0, int(doc.currentTime()) - 1)
        doc.setCurrentTime(prev_f)
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "step_prev",
            "currentFrame": int(doc.currentTime()),
        }

    if action in ("next_keyframe", "prev_keyframe"):
        action_name = "next_keyframe" if action == "next_keyframe" else "previous_keyframe"
        act = _get_krita_action(ctx, action_name)
        triggered = _trigger_action(act)
        if triggered:
            doc.refreshProjection()
            doc.waitForDone()
            return {
                "ok": True,
                "action": action,
                "triggered": True,
                "currentFrame": int(doc.currentTime()),
            }

        # Fallback: scan active layer keyframes.
        try:
            active = doc.activeNode()
        except Exception:
            active = None
        if active is None and layer_name is not None:
            active = ctx["find_layer"](doc, layer_name)
        if active is None:
            raise BridgeHttpError(
                400,
                f"Cannot perform {action}: no active layer and no keyframe action.",
            )

        try:
            start_t = int(doc.fullClipRangeStartTime())
            end_t = int(doc.fullClipRangeEndTime())
        except Exception:
            start_t, end_t = 0, 0
        kfs = _keyframes_for_layer(active, start_t, end_t)
        cur = int(doc.currentTime())
        target: Optional[int] = None
        if action == "next_keyframe":
            for k in kfs:
                if k > cur:
                    target = k
                    break
        else:
            for k in reversed(kfs):
                if k < cur:
                    target = k
                    break
        if target is None:
            return {
                "ok": True,
                "action": action,
                "triggered": False,
                "currentFrame": cur,
                "note": "No keyframe found in that direction.",
            }
        doc.setCurrentTime(int(target))
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": action,
            "triggered": True,
            "currentFrame": int(doc.currentTime()),
        }

    if action == "set_playback_range":
        if start_frame is None or end_frame is None:
            raise BridgeHttpError(
                400, "start_frame and end_frame are required for set_playback_range"
            )
        if int(end_frame) < int(start_frame):
            raise BridgeHttpError(
                400,
                f"end_frame ({end_frame}) must be >= start_frame ({start_frame})",
            )
        doc.setPlayBackRange(int(start_frame), int(end_frame))
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "set_playback_range",
            "playbackRange": [int(start_frame), int(end_frame)],
        }

    if action == "set_fps":
        if fps is None or int(fps) < 1:
            raise BridgeHttpError(400, "fps must be an integer >= 1")
        doc.setFramesPerSecond(int(fps))
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "set_fps",
            "fps": int(doc.framesPerSecond()),
        }

    if action == "onion_skin":
        layer = ctx["find_layer"](doc, layer_name) if layer_name else doc.activeNode()
        if layer is None:
            raise BridgeHttpError(404, f"Layer not found: {layer_name}")
        doc.setActiveNode(layer)
        try:
            if not layer.animated():
                layer.enableAnimation()
        except Exception:
            pass

        desired = True if enabled is None else bool(enabled)
        applied = False
        note = ""
        try:
            if hasattr(layer, "setOnionSkinEnabled"):
                layer.setOnionSkinEnabled(desired)
                applied = True
        except Exception:
            applied = False
        if not applied:
            act = _get_krita_action(ctx, "toggle_onion_skin")
            if act is not None:
                try:
                    checkable = bool(act.isCheckable())
                    checked = bool(act.isChecked()) if checkable else False
                except Exception:
                    checkable = False
                    checked = False
                if not checkable or checked != desired:
                    applied = _trigger_action(act)
                else:
                    applied = True
            else:
                note = "onion skin control not available."
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "onion_skin",
            "layer": layer.name(),
            "onionSkinEnabled": desired,
            "enabled": desired,
            "applied": applied,
            "note": note,
        }

    if action == "duplicate_frame":
        layer = ctx["find_layer"](doc, layer_name) if layer_name else doc.activeNode()
        if layer is None:
            raise BridgeHttpError(404, f"Layer not found: {layer_name}")
        doc.setActiveNode(layer)
        if frame is not None:
            doc.setCurrentTime(int(frame))
            doc.waitForDone()
        act = _get_krita_action(ctx, "add_duplicate_frame")
        triggered = _trigger_action(act)
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "duplicate_frame",
            "layer": layer.name(),
            "triggered": triggered,
            "frame": int(doc.currentTime()),
            "currentFrame": int(doc.currentTime()),
        }

    if action == "remove_keyframe":
        layer = ctx["find_layer"](doc, layer_name) if layer_name else doc.activeNode()
        if layer is None:
            raise BridgeHttpError(404, f"Layer not found: {layer_name}")
        doc.setActiveNode(layer)
        auto_cp = ctx["maybe_auto_checkpoint"](
            doc, "remove_keyframe", force=True, skip=skip_checkpoint
        )
        if frame is not None:
            doc.setCurrentTime(int(frame))
            doc.waitForDone()
        act = _get_krita_action(ctx, "remove_frames")
        triggered = _trigger_action(act)
        doc.refreshProjection()
        doc.waitForDone()
        return {
            "ok": True,
            "action": "remove_keyframe",
            "layer": layer.name(),
            "triggered": triggered,
            "frame": int(doc.currentTime()),
            "currentFrame": int(doc.currentTime()),
            "autoCheckpoint": auto_cp,
        }

    raise BridgeHttpError(400, f"Unknown timeline action: {action}")