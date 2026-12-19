import math
import os
import struct
import sys
import json
import time
import shutil
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "krita_plugin", "krita_mcp_bridge")))

from safety import (
    BridgeHttpError,
    validate_python_code,
    PythonExecutionGate,
    CheckpointManager,
    is_valid_kra_zip,
    make_doc_slug,
    history_action,
)
from layer_anim_ops import compute_reorder_list, compute_transformed_rect, timeline_playback
from visual_qa import (
    clamp_region, compute_rgba_diff, select_contact_frames, validate_project, evaluate_reference_gate,
)
from render_jobs import (
    compute_final_render_status, RenderJobManager, audit_frame_sequence, build_mp4_pipe_cmd,
)
from curve_ops import (
    chaikin, stabilize, catmull_rom_ops, arc_points, spiral_points,
    resample_arc_length, normalize_command,
    legacy_ease, cubic_bezier_y, evaluate_easing, catmull_rom_value,
    sample_temporal_curve,
    trace_pixel_contours, simplify_closed, contours_to_svg_paths, polygon_area,
    sample_spatial_path, tangent_jumps, max_tangent_jump,
    analyze_keyframe_motion, morph_polygons, fit_text_size,
)
from fill_ops import (
    segment_regions, region_means, region_dominant_means,
    nearest_palette_index, grow_labels,
)
from studio_rig import _align_words_to_script, _sample_keyframes, cues_from_word_timings, foot_skate_report, lipsync_audio
import studio_rig
from rig_jobs import RigJobManager
import anatomy
from studio_comp import _sample_camera
from pass_export import (
    build_pass_plan, pass_filename, compute_solo_visible, PassExportManager, DEFAULT_PASSES,
)
from shot_scaffold import build_shot_plan


def _make_kra(path, extra_files=None):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/x-krita")
        zf.writestr("maindoc.xml", "<image/>")
        if extra_files:
            for name, data in extra_files.items():
                zf.writestr(name, data)


class _FakeImage:
    def __init__(self, delay=0.0):
        self._delay = delay

    def copy(self, *args):
        return self

    def save(self, fp, fmt="PNG"):
        if self._delay:
            time.sleep(self._delay)
        with open(fp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\nFAKE")
        return True


class _FakeRoot:
    def __init__(self, layers):
        self._layers = layers

    def childNodes(self):
        return list(self._layers)


class _FakeAction:
    def __init__(self, enabled=True, checkable=False):
        self._enabled = enabled
        self._checkable = checkable
        self._checked = False
        self.triggered = 0

    def isEnabled(self):
        return self._enabled

    def isCheckable(self):
        return self._checkable

    def isChecked(self):
        return self._checked

    def trigger(self):
        self.triggered += 1
        if self._checkable:
            self._checked = not self._checked


class _FakeDoc:
    def __init__(self, name="test.kra", path="", render_delay=0.0):
        self._name = name
        self._path = path
        self._modified = False
        self._layers = []
        self._frame = 0
        self._fps = 24
        self._playback_range = (0, 24)
        self._batchmode = False
        self._active = None
        self._render_delay = render_delay

    def name(self):
        return self._name

    def fileName(self):
        return self._path

    def width(self):
        return 128

    def height(self):
        return 128

    def batchmode(self):
        return self._batchmode

    def setBatchmode(self, v):
        self._batchmode = bool(v)

    def exportImage(self, path, info=None):
        _make_kra(path)
        return True

    def saveAs(self, path):
        _make_kra(path)
        self._path = path
        return True

    def close(self):
        return True

    def refreshProjection(self):
        pass

    def waitForDone(self):
        pass

    def rootNode(self):
        return _FakeRoot(self._layers)

    def layers(self):
        return list(self._layers)

    def addLayer(self, layer):
        self._layers.append(layer)
        if self._active is None:
            self._active = layer

    def activeNode(self):
        return self._active

    def setActiveNode(self, node):
        self._active = node

    def currentTime(self):
        return self._frame

    def setCurrentTime(self, f):
        self._frame = int(f)

    def framesPerSecond(self):
        return self._fps

    def setFramesPerSecond(self, fps):
        self._fps = int(fps)

    def fullClipRangeStartTime(self):
        return self._playback_range[0]

    def fullClipRangeEndTime(self):
        return self._playback_range[1]

    def playBackStartTime(self):
        return self._playback_range[0]

    def playBackEndTime(self):
        return self._playback_range[1]

    def setPlayBackRange(self, start, end):
        self._playback_range = (int(start), int(end))

    def projection(self, x, y, w, h):
        return _FakeImage(delay=self._render_delay)


class _FakeLayer:
    def __init__(self, name="Layer 1", animated=True):
        self._name = name
        self._visible = True
        self._animated = animated
        self._keyframes = {0, 5}

    def name(self):
        return self._name

    def type(self):
        return "paintlayer"

    def visible(self):
        return self._visible

    def setVisible(self, v):
        self._visible = v

    def animated(self):
        return self._animated

    def childNodes(self):
        return []

    def hasKeyframeAtTime(self, frame):
        return int(frame) in self._keyframes


class _FakeApp:
    def __init__(self, doc=None):
        self._doc = doc
        self._windows = []
        self._actions = {
            "edit_undo": _FakeAction(enabled=True),
            "edit_redo": _FakeAction(enabled=True),
            "toggle_playback": _FakeAction(enabled=True, checkable=True),
            "stop_playback": _FakeAction(enabled=True),
            "remove_frames": _FakeAction(enabled=True),
            "add_duplicate_frame": _FakeAction(enabled=True),
        }

    def activeDocument(self):
        return self._doc

    def openDocument(self, path):
        if os.path.exists(path):
            return _FakeDoc(name=os.path.basename(path), path=path)
        return None

    def action(self, name):
        return self._actions.get(name)

    def activeWindow(self):
        return self._windows[0] if self._windows else None

    def addWindow(self, w):
        self._windows.append(w)


class _FakeWindow:
    def __init__(self, doc=None):
        self._doc = doc

    def addView(self, doc):
        self._doc = doc


class _FakeKrita:
    pass


def _make_ctx(doc=None, app=None, window=None):
    doc = doc or _FakeDoc()
    app = app or _FakeApp(doc)
    window = window or _FakeWindow(doc)
    if not app._windows:
        app.addWindow(window)

    @contextmanager
    def batchmode_guard(d):
        prev = d.batchmode()
        d.setBatchmode(True)
        try:
            yield
        finally:
            d.setBatchmode(prev)

    def get_doc():
        return doc

    def get_app():
        return app

    def ensure_window(d=None):
        return window

    def find_layer(d, name):
        for l in d.layers():
            if l.name() == name:
                return l
        return None

    def maybe_auto_checkpoint(d, op, force=False, skip=False):
        return None

    def assert_not_rendering():
        return None

    return {
        "get_doc": get_doc,
        "get_active_doc": get_doc,
        "get_app": get_app,
        "ensure_window": ensure_window,
        "batchmode_guard": batchmode_guard,
        "find_layer": find_layer,
        "maybe_auto_checkpoint": maybe_auto_checkpoint,
        "assert_not_rendering": assert_not_rendering,
        "Krita": _FakeKrita,
    }


class TestPythonSafety(unittest.TestCase):
    def test_blocked_imports(self):
        cases = [
            "import os",
            "from subprocess import run",
            "import socket",
            "open('x')",
            "eval('1')",
            "doc.__class__.__subclasses__()",
            "QProcess()",
            "QtCore.QFile('x')",
        ]
        for code in cases:
            with self.subTest(code=code):
                with self.assertRaises(BridgeHttpError) as cm:
                    validate_python_code(code)
                self.assertEqual(cm.exception.status_code, 403)

    def test_benign_code_accepted(self):
        res = validate_python_code("x = 1 + 2\nprint(x)")
        self.assertTrue(res["safe"])
        self.assertIsInstance(res["warnings"], list)
        self.assertGreater(res["astNodes"], 0)

    def test_warning_on_save_as(self):
        res = validate_python_code("doc.saveAs('x.kra')")
        self.assertTrue(res["safe"])
        self.assertTrue(any("saveAs" in w or "save" in w.lower() for w in res["warnings"]))

    def test_gate_disabled(self):
        gate = PythonExecutionGate()
        ctx = _make_ctx()
        prev = os.environ.pop("KRITA_MCP_ENABLE_PYTHON", None)
        try:
            with self.assertRaises(BridgeHttpError) as cm:
                gate.execute(ctx, "print('hi')")
            self.assertEqual(cm.exception.status_code, 403)
        finally:
            if prev is not None:
                os.environ["KRITA_MCP_ENABLE_PYTHON"] = prev

    def test_gate_preview_and_token(self):
        gate = PythonExecutionGate()
        ctx = _make_ctx()
        code = "print('hi'); result = 6 * 7"
        prev = os.environ.get("KRITA_MCP_ENABLE_PYTHON")
        os.environ["KRITA_MCP_ENABLE_PYTHON"] = "1"
        try:
            preview = gate.execute(ctx, code, confirmed=False)
            self.assertEqual(preview["status"], "preview_required")
            self.assertIn("approvalToken", preview)
            token = preview["approvalToken"]
            with self.assertRaises(BridgeHttpError) as cm:
                gate.execute(ctx, code, confirmed=True, approval_token="bad-token")
            self.assertEqual(cm.exception.status_code, 403)
            with self.assertRaises(BridgeHttpError) as cm:
                gate.execute(ctx, "result = 999", confirmed=True, approval_token=token)
            self.assertEqual(cm.exception.status_code, 403)
            # Request fresh token since prior mismatched attempt popped it
            preview2 = gate.execute(ctx, code, confirmed=False)
            token2 = preview2["approvalToken"]
            result = gate.execute(ctx, code, confirmed=True, approval_token=token2)
            self.assertEqual(result["status"], "executed")
            self.assertEqual(result["stdout"], "hi\n")
            self.assertEqual(result["result"], 42)
            # Single-use token cannot be replayed
            with self.assertRaises(BridgeHttpError) as cm:
                gate.execute(ctx, code, confirmed=True, approval_token=token2)
            self.assertEqual(cm.exception.status_code, 403)
        finally:
            if prev is None:
                os.environ.pop("KRITA_MCP_ENABLE_PYTHON", None)
            else:
                os.environ["KRITA_MCP_ENABLE_PYTHON"] = prev


class TestCheckpointsAndHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.kra = os.path.join(self.tmp, "doc.kra")
        _make_kra(self.kra)
        self.doc = _FakeDoc(name="doc.kra", path=self.kra)
        self.ctx = _make_ctx(doc=self.doc)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_is_valid_kra_zip(self):
        self.assertTrue(is_valid_kra_zip(self.kra))
        bad = os.path.join(self.tmp, "bad.kra")
        with open(bad, "w") as f:
            f.write("not a zip")
        self.assertFalse(is_valid_kra_zip(bad))
        self.assertFalse(is_valid_kra_zip(os.path.join(self.tmp, "missing.kra")))

    def test_make_doc_slug(self):
        s = make_doc_slug("My Doc.kra", "/tmp/My Doc.kra")
        self.assertTrue(s)
        self.assertNotIn(" ", s)
        self.assertEqual(make_doc_slug("a.kra"), make_doc_slug("a.kra"))

    def test_save_list_and_fifo_prune(self):
        root = os.path.join(self.tmp, "ckpts")
        mgr = CheckpointManager(root_dir=root, max_checkpoints=3)
        for i in range(4):
            res = mgr.save(self.ctx, label=f"manual-{i}")
            self.assertTrue(res["ok"])
            self.assertIn("checkpoint", res)
            self.assertIn("totalCheckpoints", res)
        listed = mgr.list(self.ctx)
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["count"], 3)
        self.assertEqual(len(listed["checkpoints"]), 3)

    def test_maybe_auto_checkpoint_cooldown(self):
        root = os.path.join(self.tmp, "ckpts2")
        mgr = CheckpointManager(root_dir=root, max_checkpoints=5, auto_cooldown_sec=60.0)
        first = mgr.maybe_auto_checkpoint(self.ctx, self.doc, "op1")
        self.assertIsNotNone(first)
        second = mgr.maybe_auto_checkpoint(self.ctx, self.doc, "op2")
        self.assertIsNone(second)
        forced = mgr.maybe_auto_checkpoint(self.ctx, self.doc, "op3", force=True)
        self.assertIsNotNone(forced)
        skipped = mgr.maybe_auto_checkpoint(self.ctx, self.doc, "op4", skip=True)
        self.assertIsNone(skipped)

    def test_restore_non_destructive_and_to_path(self):
        root = os.path.join(self.tmp, "ckpts3")
        mgr = CheckpointManager(root_dir=root, max_checkpoints=5)
        saved = mgr.save(self.ctx, label="manual")
        cid = saved["checkpoint"]["id"]
        res = mgr.restore(self.ctx, cid)
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "restore")
        self.assertEqual(res["restoredId"], cid)
        self.assertIn("preRestoreCheckpoint", res)
        self.assertIsNotNone(res["preRestoreCheckpoint"])

        target = os.path.join(self.tmp, "restored.kra")
        res2 = mgr.restore(self.ctx, cid, restore_to_path=target)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["openedPath"], target)

    def test_prune_keep_last(self):
        root = os.path.join(self.tmp, "ckpts4")
        mgr = CheckpointManager(root_dir=root, max_checkpoints=10)
        for i in range(4):
            mgr.save(self.ctx, label=f"m{i}")
        res = mgr.prune(self.ctx, keep_last=1)
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "prune")
        self.assertEqual(res["remainingCount"], 1)
        self.assertEqual(res["removedCount"], 3)

    def test_history_action(self):
        res = history_action(self.ctx, "status")
        self.assertTrue(res["ok"])
        self.assertTrue(res["canUndo"])
        self.assertTrue(res["canRedo"])
        res = history_action(self.ctx, "undo")
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "undo")
        self.assertEqual(res["stepsExecuted"], 1)
        res = history_action(self.ctx, "redo")
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "redo")
        self.assertEqual(res["stepsExecuted"], 1)
        with self.assertRaises(BridgeHttpError) as cm:
            history_action(self.ctx, "bogus")
        self.assertEqual(cm.exception.status_code, 400)


class TestLayerAndTimelineOps(unittest.TestCase):
    def test_compute_reorder_list_positions(self):
        # Krita childNodes() order is bottom-to-top: index 0 = bottom, -1 = top
        names = ["A", "B", "C", "D"]
        self.assertEqual(compute_reorder_list(names, "A", "top"), ["B", "C", "D", "A"])
        self.assertEqual(compute_reorder_list(names, "D", "bottom"), ["D", "A", "B", "C"])
        self.assertEqual(compute_reorder_list(names, "A", "up"), ["B", "A", "C", "D"])
        self.assertEqual(compute_reorder_list(names, "B", "down"), ["B", "A", "C", "D"])
        self.assertEqual(compute_reorder_list(names, "C", "above", relative_to="A"), ["A", "C", "B", "D"])
        self.assertEqual(compute_reorder_list(names, "A", "below", relative_to="C"), ["B", "A", "C", "D"])

    def test_compute_reorder_list_errors(self):
        names = ["A", "B"]
        with self.assertRaises(BridgeHttpError) as cm:
            compute_reorder_list(names, "A", "invalid")
        self.assertEqual(cm.exception.status_code, 400)
        with self.assertRaises(BridgeHttpError) as cm:
            compute_reorder_list(names, "Z", "top")
        self.assertEqual(cm.exception.status_code, 404)
        with self.assertRaises(BridgeHttpError) as cm:
            compute_reorder_list(names, "A", "above", relative_to="Z")
        self.assertEqual(cm.exception.status_code, 400)

    def test_compute_transformed_rect(self):
        # compute_transformed_rect adds 2px anti-aliasing padding on each side
        r = compute_transformed_rect(0, 0, 10, 10, 5, 5, 1.0, 1.0, 0, False, False, 0, 0)
        self.assertEqual(r, (3, 3, 14, 14))
        r = compute_transformed_rect(0, 0, 10, 10, 0, 0, 2.0, 2.0, 0, False, False, 0, 0)
        self.assertEqual(r, (-2, -2, 24, 24))
        r = compute_transformed_rect(0, 0, 10, 10, 0, 0, 1.0, 1.0, 90, False, False, 0, 0)
        self.assertEqual(len(r), 4)
        self.assertGreater(r[2], 0)
        self.assertGreater(r[3], 0)

    def test_timeline_playback(self):
        doc = _FakeDoc()
        layer = _FakeLayer("L1")
        doc.addLayer(layer)
        ctx = _make_ctx(doc=doc)
        res = timeline_playback(ctx, "get_status")
        self.assertTrue(res["ok"])
        res = timeline_playback(ctx, "set_frame", frame=5)
        self.assertTrue(res["ok"])
        self.assertEqual(doc.currentTime(), 5)
        res = timeline_playback(ctx, "step_next")
        self.assertTrue(res["ok"])
        res = timeline_playback(ctx, "step_prev")
        self.assertTrue(res["ok"])
        res = timeline_playback(ctx, "set_fps", fps=30)
        self.assertTrue(res["ok"])
        self.assertEqual(doc.framesPerSecond(), 30)
        res = timeline_playback(ctx, "set_playback_range", start_frame=0, end_frame=50)
        self.assertTrue(res["ok"])
        res = timeline_playback(ctx, "play")
        self.assertTrue(res["ok"])
        res = timeline_playback(ctx, "stop")
        self.assertTrue(res["ok"])

        called = {"n": 0}
        def maybe_cp(d, op, force=False, skip=False):
            called["n"] += 1
            return {"ok": True}
        ctx["maybe_auto_checkpoint"] = maybe_cp
        res = timeline_playback(ctx, "remove_keyframe", frame=5, layer_name="L1")
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(called["n"], 1)


class TestVisualQA(unittest.TestCase):
    def test_clamp_region(self):
        self.assertEqual(clamp_region(0, 0, 10, 10, 100, 100), (0, 0, 10, 10))
        self.assertEqual(clamp_region(-5, -5, 10, 10, 100, 100), (0, 0, 5, 5))
        self.assertEqual(clamp_region(95, 95, 10, 10, 100, 100), (95, 95, 5, 5))
        with self.assertRaises(BridgeHttpError) as cm:
            clamp_region(200, 200, 10, 10, 100, 100)
        self.assertEqual(cm.exception.status_code, 400)

    def test_compute_rgba_diff(self):
        w, h = 4, 4
        before = bytes([0] * (w * h * 4))
        after = bytes([0] * (w * h * 4))
        res = compute_rgba_diff(before, after, w, h)
        self.assertEqual(res.get("changedPixels", res.get("changed", 0)), 0)
        after2 = bytearray(after)
        after2[0] = 255
        res2 = compute_rgba_diff(before, bytes(after2), w, h)
        self.assertEqual(res2.get("changedPixels", res2.get("changed", 0)), 1)

    def test_select_contact_frames(self):
        self.assertEqual(select_contact_frames(frames=[1, 2, 3]), [1, 2, 3])
        self.assertEqual(select_contact_frames(start_frame=0, end_frame=10, step=2), [0, 2, 4, 6, 8, 10])
        even = select_contact_frames(start_frame=0, end_frame=100, max_frames=5)
        self.assertLessEqual(len(even), 5)
        self.assertGreater(len(even), 0)

    def test_validate_project_pass_and_fail(self):
        tmp = tempfile.mkdtemp()
        try:
            kra = os.path.join(tmp, "proj.kra")
            _make_kra(kra)
            exported = os.path.join(tmp, "out.png")
            with open(exported, "wb") as f:
                f.write(b"fake-png-bytes")
            doc = _FakeDoc(name="proj.kra", path=kra)
            layer = _FakeLayer("Layer 1")
            doc.addLayer(layer)
            ctx = _make_ctx(doc=doc)
            res = validate_project(
                ctx,
                kra_path=kra,
                test_reopen=True,
                expected_layers=["Layer 1"],
                expected_frames=[{"layerName": "Layer 1", "frames": [0, 5]}],
                expected_files=[exported],
            )
            self.assertTrue(res["passed"], f"Expected validation to pass, got failures: {res['failures']}")
            res2 = validate_project(ctx, kra_path=kra, expected_layers=["Missing Layer"])
            self.assertFalse(res2["passed"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _write_manifest(tmp, name, ink=0.95, iou=0.96, sub_ink=0.93, locked=True, qa=True):
    path = os.path.join(tmp, name)
    manifest = {
        "version": 1,
        "locked": locked,
        "thresholds": {"minInkF1": 0.90, "minIoU": 0.92},
        "qa": (
            {
                "inkEdgeF1": ink,
                "silhouetteIoU": iou,
                "subRegions": {"face": {"inkEdgeF1": sub_ink, "silhouetteIoU": 0.94}},
            }
            if qa else None
        ),
        "passed": bool(locked and qa and ink >= 0.90 and iou >= 0.92 and sub_ink >= 0.90),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh)
    return path


class TestReferenceGate(unittest.TestCase):
    def test_gate_pass_and_failures(self):
        tmp = tempfile.mkdtemp()
        try:
            good = _write_manifest(tmp, "good.json")
            res = evaluate_reference_gate([good])
            self.assertTrue(res["passed"], res)

            bad_ink = _write_manifest(tmp, "bad.json", ink=0.80)
            res = evaluate_reference_gate([bad_ink])
            self.assertFalse(res["passed"])
            self.assertTrue(any("inkEdgeF1" in f for f in res["results"][0]["failures"]))

            bad_sub = _write_manifest(tmp, "badsub.json", sub_ink=0.50)
            res = evaluate_reference_gate([bad_sub])
            self.assertFalse(res["passed"])
            self.assertTrue(any("subRegion:face" in f for f in res["results"][0]["failures"]))

            no_qa = _write_manifest(tmp, "noqa.json", qa=False)
            self.assertFalse(evaluate_reference_gate([no_qa])["passed"])

            unlocked = _write_manifest(tmp, "unlocked.json", locked=False)
            self.assertFalse(evaluate_reference_gate([unlocked])["passed"])

            missing = os.path.join(tmp, "missing.json")
            self.assertFalse(evaluate_reference_gate([missing])["passed"])

            # Stored `passed: true` alone must never satisfy the gate.
            tampered = _write_manifest(tmp, "tampered.json", ink=0.10)
            with open(tampered, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            data["passed"] = True
            with open(tampered, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            self.assertFalse(evaluate_reference_gate([tampered])["passed"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_reference_hash_tamper_detected(self):
        import hashlib
        tmp = tempfile.mkdtemp()
        try:
            ref = os.path.join(tmp, "ref.png")
            payload = b"fake-reference-v1"
            with open(ref, "wb") as fh:
                fh.write(payload)
            manifest_path = os.path.join(tmp, "manifest.json")
            manifest = {
                "version": 1, "locked": True,
                "referencePath": ref,
                "referenceSha256": hashlib.sha256(payload).hexdigest(),
                "thresholds": {"minInkF1": 0.90, "minIoU": 0.92},
                "qa": {"inkEdgeF1": 0.95, "silhouetteIoU": 0.96},
                "passed": True,
            }
            with open(manifest_path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh)
            self.assertTrue(evaluate_reference_gate([manifest_path])["passed"])
            with open(ref, "wb") as fh:
                fh.write(b"tampered-reference")
            res = evaluate_reference_gate([manifest_path])
            self.assertFalse(res["passed"])
            self.assertTrue(any("sha256 mismatch" in f for f in res["results"][0]["failures"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_validate_project_reference_gate(self):
        tmp = tempfile.mkdtemp()
        try:
            kra = os.path.join(tmp, "proj.kra")
            _make_kra(kra)
            doc = _FakeDoc(name="proj.kra", path=kra)
            doc.addLayer(_FakeLayer("Layer 1"))
            ctx = _make_ctx(doc=doc)
            good = _write_manifest(tmp, "good.json")
            res = validate_project(ctx, kra_path=kra, reference_manifests=[good])
            self.assertTrue(res["passed"], res["failures"])
            bad = _write_manifest(tmp, "bad.json", iou=0.50)
            res2 = validate_project(ctx, kra_path=kra, reference_manifests=[bad])
            self.assertFalse(res2["passed"])
            self.assertTrue(any(c["name"].startswith("reference_gate:") and not c["passed"] for c in res2["checks"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCurveOps(unittest.TestCase):
    def test_fit_text_size(self):
        self.assertEqual(fit_text_size(64, 1280, 640), 32.0)
        self.assertEqual(fit_text_size(64, 100, 640), 64.0)  # already fits: unchanged
        self.assertEqual(fit_text_size(64, 0, 640), 64.0)    # unmeasured: unchanged
        self.assertEqual(fit_text_size(10, 10000, 100), 1.0)  # floor at 1.0

    def test_chaikin_open_preserves_endpoints_and_grows(self):
        pts = [[0, 0], [10, 20], [20, 0], [30, 20]]
        out = chaikin(pts, iterations=1, closed=False)
        self.assertEqual(len(out), 8)
        self.assertEqual(out[0], [0, 0])
        self.assertEqual(out[-1], [30, 20])
        # First cut points on segment 0: Q=(2.5,5), R=(7.5,15)
        self.assertEqual(out[1], [2.5, 5.0])
        self.assertEqual(out[2], [7.5, 15.0])

    def test_chaikin_closed_square(self):
        pts = [[0, 0], [10, 0], [10, 10], [0, 10]]
        out = chaikin(pts, iterations=1, closed=True)
        self.assertEqual(len(out), 8)
        self.assertNotEqual(out[0], out[-1])

    def test_chaikin_zero_iterations_identity(self):
        self.assertEqual(chaikin([[1, 2], [3, 4]], iterations=0), [[1.0, 2.0], [3.0, 4.0]])

    def test_catmull_rom_ops_open_and_closed(self):
        ops = catmull_rom_ops([[0, 0], [10, 10], [20, 0]], closed=False)
        self.assertEqual(ops[0], ["M", 0, 0])
        self.assertEqual(len([o for o in ops if o[0] == "C"]), 2)
        self.assertEqual(ops[-1][-2:], [20, 0])
        closed = catmull_rom_ops([[0, 0], [10, 0], [10, 10], [0, 10]], closed=True)
        self.assertEqual(closed[-1], ["Z"])
        self.assertEqual(len([o for o in closed if o[0] == "C"]), 4)
        self.assertEqual(closed[-2][-2:], [0, 0])

    def test_arc_and_spiral(self):
        arc = arc_points(100, 100, 50, 0, 90)
        self.assertEqual(arc[0], [150.0, 100.0])
        self.assertEqual(arc[-1], [100.0, 150.0])  # clockwise, y-down screen coords
        sp = spiral_points(0, 0, 10, 110, 0, 2)
        radii = [round(math.hypot(x, y), 1) for x, y in sp]
        self.assertEqual(radii, sorted(radii))

    def test_stabilize_and_resample(self):
        st = stabilize([[0, 0], [100, 50], [200, 0]], alpha=0.5)
        self.assertEqual(st[0], [0, 0])
        self.assertEqual(st[-1], [200, 0])
        self.assertNotEqual(st[1], [100, 50])  # pulled toward previous point
        rs = resample_arc_length([[0, 0], [30, 0], [30, 40]], 8, closed=False)
        self.assertEqual(len(rs), 8)
        self.assertEqual(rs[0], [0, 0])
        self.assertEqual(rs[-1], [30, 40])

    def test_normalize_command(self):
        out = normalize_command({"type": "smooth_polyline", "points": [[0, 0], [10, 20], [20, 0]], "stroke": "#000"})
        self.assertEqual(out["type"], "polyline")
        self.assertGreater(len(out["points"]), 3)
        out = normalize_command({"type": "bezier", "points": [[0, 0], [10, 10], [20, 0]], "fill": "#fff"})
        self.assertEqual(out["type"], "path")
        self.assertEqual(out["ops"][0][0], "M")
        out = normalize_command({"type": "arc", "cx": 0, "cy": 0, "r": 10, "start": 0, "end": 90, "fill": "#fff"})
        self.assertEqual(out["type"], "polygon")
        out = normalize_command({"type": "polygon", "points": [[0, 0], [10, 20], [20, 0]], "smooth": True, "fill": "#fff"})
        self.assertEqual(out["type"], "polygon")
        self.assertGreater(len(out["points"]), 3)
        with self.assertRaises(ValueError):
            normalize_command({"type": "smooth_polyline", "points": [[0, 0]]})


class TestMotionCurves(unittest.TestCase):
    def test_legacy_easings_byte_identical(self):
        for t in (0.0, 0.25, 0.5, 0.75, 1.0):
            expected = 2.0 * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 2) / 2.0
            self.assertAlmostEqual(evaluate_easing("ease_in_out", t), expected, places=12)
        self.assertAlmostEqual(evaluate_easing("bounce", 0.5), 0.76562, places=4)
        self.assertAlmostEqual(evaluate_easing("overshoot", 1.0), 1.0, places=9)
        self.assertAlmostEqual(evaluate_easing(None, 0.5), legacy_ease(0.5, "ease_in_out"), places=12)

    def test_cubic_bezier_solver(self):
        for x in (0.1, 0.5, 0.9):
            self.assertAlmostEqual(cubic_bezier_y(x, 0.0, 0.0, 1.0, 1.0), x, places=6)
        vals = [evaluate_easing("ease_in_out_bezier", i / 20.0) for i in range(21)]
        self.assertEqual(vals, sorted(vals))
        over = max(evaluate_easing("overshoot_bezier", i / 100.0) for i in range(101))
        self.assertGreater(over, 1.0)
        with self.assertRaises(ValueError):
            cubic_bezier_y(0.5, 1.5, 0.0, 0.0, 1.0)

    def test_evaluate_easing_dict_spec(self):
        a = evaluate_easing({"bezier": [[0.42, 0.0], [1.0, 1.0]]}, 0.5)
        b = evaluate_easing("ease_in_bezier", 0.5)
        self.assertAlmostEqual(a, b, places=9)
        self.assertLess(a, 0.4)  # slow start

    def test_catmull_rom_temporal(self):
        self.assertAlmostEqual(catmull_rom_value(0, 100, 200, 300, 0.0), 100.0)
        self.assertAlmostEqual(catmull_rom_value(0, 100, 200, 300, 1.0), 200.0)
        keys = [(0, 0), (10, 100), (20, 100), (30, 200)]
        self.assertAlmostEqual(sample_temporal_curve(keys, 10), 100.0)
        self.assertAlmostEqual(sample_temporal_curve(keys, 20), 100.0)
        # CR overshoots the plateau (characteristic Catmull-Rom behavior)
        self.assertGreater(sample_temporal_curve(keys, 12), 102.0)
        # Velocity continuity at the knot (central slopes either side)
        left = (sample_temporal_curve(keys, 10) - sample_temporal_curve(keys, 9.5)) / 0.5
        right = (sample_temporal_curve(keys, 10.5) - sample_temporal_curve(keys, 10)) / 0.5
        self.assertLess(abs(left - right), 2.0)

    def test_rig_catmull_and_bezier(self):
        stub = lambda u, mode="ease_in_out": evaluate_easing(mode, u)  # noqa: E731
        keys = [
            {"frame": 0, "curve": "catmull", "poses": {"b": {"x": 0, "slot": "A"}}},
            {"frame": 10, "poses": {"b": {"x": 100, "slot": "B"}}},
            {"frame": 20, "poses": {"b": {"x": 100}}},
            {"frame": 30, "poses": {"b": {"x": 200}}},
        ]
        poses12, _ = _sample_keyframes(keys, 12, stub)
        self.assertGreater(poses12["b"]["x"], 102.0)  # CR overshoot through rig sampler
        poses4, _ = _sample_keyframes(keys, 4, stub)
        poses6, _ = _sample_keyframes(keys, 6, stub)
        self.assertEqual(poses4["b"]["slot"], "A")
        self.assertEqual(poses6["b"]["slot"], "B")  # midpoint swap in CR mode

        bkeys = [
            {"frame": 0, "poses": {"b": {"x": 0}}},
            {"frame": 10, "easing": {"bezier": [[0.42, 0.0], [1.0, 1.0]]}, "poses": {"b": {"x": 100}}},
        ]
        poses5, _ = _sample_keyframes(bkeys, 5, stub)
        self.assertLess(poses5["b"]["x"], 40.0)
        self.assertGreater(poses5["b"]["x"], 20.0)

    def test_lipsync_proportional_alignment(self):
        import wave as _wave
        from studio_rig import lipsync_audio
        tmp = tempfile.mkdtemp()
        try:
            sr = 22050
            wav_path = os.path.join(tmp, "voice.wav")
            with _wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
                frames = bytearray()
                for i in range(sr * 2):
                    t = i / sr
                    v = 0.8 * math.sin(2 * math.pi * 200 * t) if 0.5 <= t < 1.5 else 0.0
                    frames += int(v * 32767).to_bytes(2, "little", signed=True)
                wf.writeframes(bytes(frames))
            # 6x "a" (D viseme) + 6x "o" (F viseme per _script_to_visemes):
            # proportional mapping must still emit script visemes late.
            res = lipsync_audio({}, {"wavPath": wav_path, "script": "aaaaaa" + "oooooo",
                                     "fps": 24, "startFrame": 0, "leadFrames": 0})
            cues = res.get("cues") or []
            by_frame = {c["frame"]: c["viseme"] for c in cues}
            self.assertEqual(by_frame.get(14), "D")
            self.assertEqual(by_frame.get(30), "F")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_camera_catmull(self):
        stub = lambda u, mode="ease_in_out": evaluate_easing(mode, u)  # noqa: E731
        keys = [
            {"frame": 0, "curve": "catmull", "x": 0},
            {"frame": 10, "x": 100},
            {"frame": 20, "x": 100},
            {"frame": 30, "x": 200},
        ]
        self.assertGreater(_sample_camera(keys, 12, stub)["x"], 102.0)
        self.assertAlmostEqual(_sample_camera(keys, 12, stub)["zoom"], 1.0)


class TestPassExport(unittest.TestCase):
    def test_default_plan_template(self):
        plan = build_pass_plan(None, 0, 47, shot_id="SC01_SH010")
        names = [p["name"] for p in plan["passes"]]
        self.assertEqual(names, ["BG_FAR", "BG_MID", "FX_BACK", "CHAR_BASE",
                                 "CHAR_SHAD", "CHAR_RIM", "FX_FRONT", "FG_PROPS"])
        bgfar = plan["passes"][0]
        self.assertTrue(bgfar["singleFrame"])
        self.assertEqual(bgfar["files"], [{"frame": 0, "filename": "SC01_SH010_BGFAR_0001.png"}])
        shad = [p for p in plan["passes"] if p["name"] == "CHAR_SHAD"][0]
        self.assertTrue(shad["forceNormal"])
        self.assertEqual(sum(len(p["files"]) for p in plan["passes"]), 1 + 48 * 7)

    def test_pass_filename_and_solo_visible(self):
        self.assertEqual(pass_filename("SC01_SH010", "BASE", 0), "SC01_SH010_BASE_0001.png")
        self.assertEqual(pass_filename("SC01_SH010", "BASE", 0, one_based=False), "SC01_SH010_BASE_0000.png")
        visible, missing = compute_solo_visible(
            {"G": None, "A": "G", "B": "G", "ROOT2": None}, ["A", "NOPE"])
        self.assertEqual(visible, {"A", "G"})
        self.assertEqual(missing, ["NOPE"])

    def _fake_ctx_with_layers(self, names):
        doc = _FakeDoc()
        layers = {}
        for nm in names:
            layer = _FakeLayer(nm)
            doc.addLayer(layer)
            layers[nm] = layer
        return {"get_doc": lambda: doc, "dispatcher": None}, doc, layers

    def test_manager_exports_and_restores_state(self):
        tmp = tempfile.mkdtemp()
        try:
            ctx, doc, layers = self._fake_ctx_with_layers(["06_BG_FAR_SKY", "05_BG_MIDGROUND"])
            passes = [
                {"name": "BG_FAR", "folder": "BG_FAR", "code": "BGFAR",
                 "targets": ["06_BG_FAR_SKY"], "singleFrame": True},
                {"name": "BG_MID", "folder": "BG_MID", "code": "BGMID",
                 "targets": ["05_BG_MIDGROUND"]},
            ]
            mgr = PassExportManager()
            res = mgr.start(ctx, tmp, passes_cfg=passes, shot_id="SC01_SH010",
                            start_frame=0, end_frame=1, wait=True)
            self.assertEqual(res["status"], "completed", res)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "BG_FAR", "SC01_SH010_BGFAR_0001.png")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "BG_MID", "SC01_SH010_BGMID_0002.png")))
            self.assertTrue(os.path.isfile(os.path.join(tmp, "pass_manifest.json")))
            # Document state restored after export
            self.assertTrue(all(l.visible() for l in layers.values()))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_manager_bitdepth_recorded(self):
        tmp = tempfile.mkdtemp()
        try:
            ctx, doc, layers = self._fake_ctx_with_layers(["BG_LAYER"])
            passes = [{"name": "BG", "folder": "BG", "code": "BG", "targets": ["BG_LAYER"]}]
            mgr = PassExportManager()
            res = mgr.start(ctx, tmp, passes_cfg=passes, shot_id="SC01_SH010",
                            start_frame=0, end_frame=0, wait=True, bit_depth=16)
            self.assertEqual(res["status"], "completed", res)
            self.assertEqual(res["bitDepth"], 16)
            with open(os.path.join(tmp, "pass_manifest.json"), "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
            self.assertEqual(manifest["bitDepth"], 16)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_manager_missing_target_partial(self):
        tmp = tempfile.mkdtemp()
        try:
            ctx, doc, layers = self._fake_ctx_with_layers(["BG_LAYER"])
            passes = [
                {"name": "GOOD", "folder": "GOOD", "code": "GOOD", "targets": ["BG_LAYER"]},
                {"name": "BAD", "folder": "BAD", "code": "BAD", "targets": ["NOPE"]},
            ]
            mgr = PassExportManager()
            res = mgr.start(ctx, tmp, passes_cfg=passes, shot_id="SC01_SH010",
                            start_frame=0, end_frame=0, wait=True)
            self.assertEqual(res["status"], "partial", res)
            bad = [p for p in res["passes"] if p["name"] == "BAD"][0]
            self.assertEqual(bad["status"], "failed")
            self.assertIn("not found", bad["error"])
            self.assertTrue(layers["BG_LAYER"].visible())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestShotScaffold(unittest.TestCase):
    def test_plan_folders_canvas_and_naming(self):
        plan = build_shot_plan(r"C:\proj", scene_id="SC01", shot_id="SH010", stage="LAY",
                               version=1, delivery_width=1920, delivery_height=1080,
                               overscan_pct=15, frame_count=144)
        self.assertEqual(plan["docName"], "SC01_SH010_LAY_v001")
        self.assertTrue(plan["kraPath"].endswith(os.path.join("01_KRITA", "SC01_SH010_LAY_v001.kra")))
        self.assertEqual(plan["canvas"]["width"], 2208)
        self.assertEqual(plan["canvas"]["height"], 1242)
        self.assertEqual(plan["cropBox"]["x"], 144)
        self.assertEqual(plan["cropBox"]["y"], 81)
        folders = [os.path.basename(f) for f in plan["folders"]]
        for required in ("01_Script_Boards", "02_Animatic", "03_ColorScript",
                         "VO_Master", "BG_FAR", "CHAR_A_SHAD", "04_COMP", "Exports"):
            self.assertIn(required, folders)

    def test_layer_hierarchy_parents_before_children(self):
        plan = build_shot_plan(r"C:\proj")
        names = [l["name"] for l in plan["layers"]]
        seen = set()
        for spec in plan["layers"]:
            parent = spec["parent"]
            if parent is not None:
                self.assertIn(parent, seen, f"parent {parent} of {spec['name']} must be created first")
            seen.add(spec["name"])
        for required in ("00_GUIDES_NO_EXPORT", "Camera_CropBox", "03_CHAR_A",
                         "CHAR_A_LINE_GROUP", "Core_Shadow", "Rim_Light",
                         "05_BG_MIDGROUND", "99_WORK_NO_EXPORT", "TieDown_Pass"):
            self.assertIn(required, names)
        # Animated layers exclude guides/work/transform-mask placeholders
        for excluded in ("Camera_CropBox", "TieDown_Pass", "Cam_Parallax_MID"):
            self.assertNotIn(excluded, plan["animatedLayers"])
        self.assertIn("Ink_Body_Main", plan["animatedLayers"])

    def test_ocio_config_recorded_in_plan(self):
        plan = build_shot_plan(r"C:\proj", ocio_config=r"C:\configs\studio.ocio")
        self.assertEqual(plan["colorManagement"]["ocioConfig"], r"C:\configs\studio.ocio")
        self.assertEqual(plan["colorManagement"]["passBitDepthDefault"], 8)

    def test_invalid_stage_and_counts(self):
        with self.assertRaises(ValueError):
            build_shot_plan(r"C:\proj", stage="FINAL")
        with self.assertRaises(ValueError):
            build_shot_plan(r"C:\proj", frame_count=0)


class TestClosedShapes(unittest.TestCase):
    def test_square_contour_area(self):
        w = h = 20
        m = bytearray(w * h)
        for y in range(5, 13):
            for x in range(5, 13):
                m[y * w + x] = 1
        cs = trace_pixel_contours(m, w, h)
        self.assertEqual(len(cs), 1)
        self.assertAlmostEqual(abs(polygon_area(cs[0])), 64.0)

    def test_donut_outer_and_hole(self):
        w = h = 15
        m = bytearray(w * h)
        for y in range(2, 13):
            for x in range(2, 13):
                if x in (2, 3, 11, 12) or y in (2, 3, 11, 12):
                    m[y * w + x] = 1
        cs = trace_pixel_contours(m, w, h)
        self.assertEqual(len(cs), 2)
        self.assertEqual(sorted(round(abs(polygon_area(c)), 1) for c in cs), [49.0, 121.0])

    def test_two_blobs_and_svg_paths(self):
        w, h = 30, 12
        m = bytearray(w * h)
        for y in range(2, 6):
            for x in list(range(2, 6)) + list(range(20, 26)):
                m[y * w + x] = 1
        self.assertEqual(len(trace_pixel_contours(m, w, h)), 2)
        paths = contours_to_svg_paths(m, w, h, origin=(10, 20), scale=0.5, tolerance=1.5)
        self.assertEqual(len(paths), 2)
        self.assertTrue(paths[0].startswith("M"))
        self.assertTrue(paths[0].endswith("Z"))

    def test_simplify_closed_drops_collinear(self):
        out = simplify_closed([(0, 0), (5, 0), (10, 0), (10, 10), (0, 10)], 1.0)
        self.assertEqual(len(out), 4)


class TestCompositePasses(unittest.TestCase):
    def _load_builder(self):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..", "scripts", "composite_passes.py")
        spec = importlib.util.spec_from_file_location("composite_passes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_full_graph_five_stage_flow(self):
        mod = self._load_builder()
        present = {"BG_FAR", "BG_MID", "FX_BACK", "CHAR_BASE", "CHAR_SHAD",
                   "CHAR_RIM", "FX_FRONT", "FG_PROPS"}
        g = mod.build_filter_graph(present, {}, width=1080, height=1350, frames=24)
        f = g["filter"]
        self.assertIn("gblur=sigma=8", f)
        self.assertEqual(f.count("blend=multiply"), 4)  # fxback + shadow + wrap-mask + bloom clip
        self.assertIn("blend=screen", f)
        self.assertIn("alphamerge", f)
        self.assertIn("noise=alls=8", f)
        self.assertTrue(f.rstrip().endswith("[vout]"))
        kinds = [i["kind"] for i in g["inputs"]]
        self.assertEqual(kinds.count("seq"), 8)
        self.assertEqual(kinds.count("lavfi"), 2)  # white + black helpers

    def test_minimal_graph_without_optionals(self):
        mod = self._load_builder()
        g = mod.build_filter_graph({"BG_MID", "CHAR_BASE"}, {"wrap_strength": 0},
                                   width=640, height=360, frames=12)
        self.assertNotIn("blend=", g["filter"])
        self.assertNotIn("alphamerge", g["filter"])
        self.assertEqual(len([i for i in g["inputs"] if i["kind"] == "seq"]), 2)

    def test_audio_ducking_graph(self):
        mod = self._load_builder()
        g = mod.build_audio_graph(voice_idx=5, music_idx=6, duck_threshold=0.02, duck_ratio=4.0)
        self.assertIn("[6][5]sidechaincompress", g)
        self.assertIn("amix=inputs=2", g)
        self.assertIn("loudnorm", g)
        self.assertIsNone(mod.build_audio_graph(voice_idx=5, music_idx=None))
        self.assertIsNone(mod.build_audio_graph(voice_idx=None, music_idx=6))

    def test_required_passes_enforced(self):
        mod = self._load_builder()
        with self.assertRaises(ValueError):
            mod.build_filter_graph({"BG_MID"}, {}, width=640, height=360, frames=12)


class TestMotionPathsQA(unittest.TestCase):
    def test_spatial_path_catmull_arc(self):
        path = [[0, 0, 0], [10, 100, 0], [20, 100, 100]]
        x, y = sample_spatial_path(path, 5)
        self.assertAlmostEqual(x, 50.0, places=1)
        self.assertLess(y, 0.0)  # CR anticipation dip off the chord

    def test_spatial_path_constant_speed(self):
        path = {"points": [[0, 0, 0], [10, 300, 0], [20, 300, 400]], "constantSpeed": True}
        x, y = sample_spatial_path(path, 10)
        # Half the duration at constant speed != at the corner (300, 0)
        self.assertGreater(math.hypot(x - 300, y - 0), 30.0)
        self.assertGreater(x, 250.0)

    def test_tangent_jumps(self):
        zig = [(0, 0), (10, 10), (20, 0), (30, 10)]
        self.assertAlmostEqual(max_tangent_jump(zig), 90.0)
        arc = arc_points(0, 0, 100, 0, 90)
        self.assertLess(max_tangent_jump(arc), 15.0)

    def test_velocity_spikes_rig_and_camera(self):
        rig_keys = [
            {"frame": 0, "poses": {"b": {"x": 0}}},
            {"frame": 10, "poses": {"b": {"x": 100}}},
            {"frame": 20, "poses": {"b": {"x": 101}}},
            {"frame": 30, "poses": {"b": {"x": 102}}},
        ]
        res = analyze_keyframe_motion(rig_keys)
        self.assertIn("b.x", res["channels"])
        self.assertAlmostEqual(res["maxJump"], 9.9, places=3)
        cam = analyze_keyframe_motion([{"frame": 0, "x": 0}, {"frame": 10, "x": 50}, {"frame": 20, "x": 51}])
        self.assertAlmostEqual(cam["channels"]["x"]["maxJump"], 4.9, places=3)

    def test_rig_and_camera_path_override(self):
        stub = lambda u, mode="ease_in_out": evaluate_easing(mode, u)  # noqa: E731
        keys = [
            {"frame": 0, "poses": {"b": {"x": 0, "y": 0}},
             "paths": {"b": [[0, 500, 500], [10, 600, 500], [20, 600, 600]]}},
            {"frame": 10, "poses": {"b": {"x": 0, "y": 0}}},
            {"frame": 20, "poses": {"b": {"x": 0, "y": 0}}},
        ]
        poses, _ = _sample_keyframes(keys, 10, stub)
        self.assertEqual((poses["b"]["x"], poses["b"]["y"]), (600.0, 500.0))
        cam_keys = [
            {"frame": 0, "x": 0, "y": 0, "path": [[0, 10, 20], [10, 110, 20]]},
            {"frame": 10, "x": 0, "y": 0},
        ]
        out = _sample_camera(cam_keys, 10, stub)
        self.assertEqual((out["x"], out["y"]), (110.0, 20.0))

    def test_morph_polygons(self):
        a = [[0, 0], [100, 0], [100, 100], [0, 100]]
        b = [[40, 40], [60, 40], [60, 60], [40, 60]]
        mid = morph_polygons(a, b, 0.5, samples=64)
        self.assertEqual(len(mid), 64)
        area = abs(polygon_area([(x, y) for x, y in mid]))
        self.assertTrue(3000 < area < 4500, area)  # midpoint side ~60 -> area ~3600
        start = morph_polygons(a, b, 0.0, samples=16)
        expected = {tuple(p) for p in resample_arc_length(a, 16, closed=True)}
        self.assertEqual({tuple(p) for p in start}, expected)


class TestFillOps(unittest.TestCase):
    def test_segment_by_ink_cross(self):
        w = h = 11
        ink = bytearray(w * h)
        nonink = bytearray(w * h)
        for y in range(h):
            for x in range(w):
                if x == 5 or y == 5:
                    ink[y * w + x] = 1
                else:
                    nonink[y * w + x] = 1
        labels, n = segment_regions(nonink, w, h)
        self.assertEqual(n, 4)

    def test_region_means_and_palette_snap(self):
        w = h = 11
        labels = [0] * (w * h)
        buf = bytearray(w * h * 4)
        for y in range(h):
            for x in range(w):
                i = y * w + x
                labels[i] = 1 if x < 5 else 2
                r, g, b = (250, 10, 10) if x < 5 else (10, 240, 10)
                buf[i * 4:i * 4 + 4] = bytes([r, g, b, 255])
        means = region_means(labels, buf, w, h)
        self.assertEqual(means[1], (250, 10, 10))
        self.assertEqual(nearest_palette_index(means[1], [(255, 0, 0), (0, 255, 0)]), 0)
        self.assertEqual(nearest_palette_index(means[2], [(255, 0, 0), (0, 255, 0)]), 1)

    def test_dominant_means_use_colored_pixels(self):
        # 90 white + 10 saturated red pixels in one region -> dominant mean is red
        labels = [1] * 100
        buf = bytearray(100 * 4)
        for i in range(100):
            r, g, b = (229, 57, 53) if i < 10 else (255, 255, 255)
            buf[i * 4:i * 4 + 4] = bytes([r, g, b, 255])
        means = region_dominant_means(labels, buf, 10, 10)
        self.assertEqual(means[1], (229, 57, 53))

    def test_grow_labels_into_ink(self):
        labels = [1, 1, 0, 0, 0, 0, 2]
        ink = bytearray([0, 0, 1, 1, 1, 0, 0])
        grown = grow_labels(labels, 7, 1, ink, 1)
        self.assertEqual(grown[2], 1)
        self.assertEqual(grown[3], 0)
        self.assertEqual(grown[4], 0)


class TestRenderCrop(unittest.TestCase):
    def test_delivery_crop_meta_and_render(self):
        tmp = tempfile.mkdtemp()
        try:
            doc = _FakeDoc()
            ctx = {"get_doc": lambda: doc, "dispatcher": None}
            mgr = RenderJobManager()
            res = mgr.start_render(ctx, tmp, start_frame=0, end_frame=1,
                                   crop_x=10, crop_y=5, crop_w=64, crop_h=48)
            self.assertEqual(res["status"], "completed", res)
            self.assertEqual((res["width"], res["height"]), (64, 48))
            self.assertEqual(res["cropRect"], {"x": 10, "y": 5, "width": 64, "height": 48})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestW7Scripts(unittest.TestCase):
    def _load_script(self, filename):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..", "scripts", filename)
        spec = importlib.util.spec_from_file_location(filename[:-3], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_manifest_to_edl(self):
        mod = self._load_script("manifest_to_edl.py")
        manifest = {
            "sceneId": "SC01", "fps": 24,
            "shots": [
                {"shotId": "SC01_SH010", "startFrame": 0, "endFrame": 141, "frameCount": 142, "dialogue": "Hello Koseisa"},
                {"shotId": "SC01_SH020", "startFrame": 142, "endFrame": 374, "frameCount": 233, "dialogue": ""},
            ],
        }
        edl = mod.manifest_to_edl(manifest)
        self.assertIn("TITLE: SC01", edl)
        self.assertIn("FCM: NON-DROP FRAME", edl)
        self.assertIn("SC01_SH010", edl)
        self.assertIn("00:00:05:22", edl)  # record-in of shot 2 = frame 142 @24fps
        self.assertIn("* FROM CLIP NAME: SC01_SH020", edl)

    def test_blender_generator_and_present_scan(self):
        mod = self._load_script("blender_comp_builder.py")
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "BG_MID"))
            with open(os.path.join(tmp, "BG_MID", "SC01_SH010_BGMID_0001.png"), "wb") as fh:
                fh.write(b"x")
            present = mod.present_passes(tmp, "SC01_SH010")
            self.assertIn("BG_MID", present)
            src = mod.generate_blender_script(tmp, "SC01_SH010", os.path.join(tmp, "out.blend"),
                                              present, fps=24, width=1080, height=1350)
            self.assertIn("CompositorNodeMix", src)
            self.assertIn("BLENDER_COMP_SAVED", src)
            self.assertIn("SC01_SH010_BGMID_0001.png", src)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestRigJobs(unittest.TestCase):
    def _fake_ctx(self, drawn):
        doc = _FakeDoc()
        layer = _FakeLayer("Rig_Character")
        return {"get_doc": lambda: doc, "dispatcher": None,
                "get_or_create_anim_layer": lambda d, n: layer,
                "draw_frame_image": lambda d, l, f, img: drawn.append(f),
                "ease": lambda u, mode="ease_in_out": evaluate_easing(mode, u)}

    def test_async_rig_completes(self):
        drawn = []
        def fake_anim(ctx2, payload):
            n = 0
            for f in range(payload["startFrame"], payload["endFrame"] + 1):
                if ctx2.get("cancel_event") and ctx2["cancel_event"].is_set():
                    break
                ctx2["draw_frame_image"](None, None, f, None)
                n += 1
            return {"count": n}
        mgr = RigJobManager(animate_fn=fake_anim)
        res = mgr.start(self._fake_ctx(drawn), {"bones": [{"id": "b"}], "startFrame": 0, "endFrame": 4}, wait=True)
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(res["framesDrawn"], 5)
        self.assertEqual(drawn, [0, 1, 2, 3, 4])

    def test_async_rig_cancel(self):
        drawn = []
        def slow_anim(ctx2, payload):
            n = 0
            for f in range(100):
                if ctx2.get("cancel_event") and ctx2["cancel_event"].is_set():
                    break
                time.sleep(0.02)
                ctx2["draw_frame_image"](None, None, f, None)
                n += 1
            return {"count": n}
        mgr = RigJobManager(animate_fn=slow_anim)
        res = mgr.start(self._fake_ctx(drawn), {"bones": [{"id": "b"}], "startFrame": 0, "endFrame": 99}, wait=False)
        time.sleep(0.15)
        cres = mgr.cancel(res["jobId"])
        self.assertEqual(cres["status"], "cancelled")
        self.assertLess(cres["framesDrawn"], 100)


class TestSheetExtract(unittest.TestCase):
    def test_extract_synthetic_sheet(self):
        from PIL import Image, ImageDraw
        import sheet_extract
        img = Image.new("RGB", (900, 700), (248, 243, 228))
        d = ImageDraw.Draw(img)
        # full-body pose panel (left): maroon case, yellow screen, ink face/limbs, white gloves/shoes
        d.rounded_rectangle([60, 60, 190, 360], radius=18, fill=(0x74, 0x10, 0x20))
        d.rounded_rectangle([72, 72, 178, 348], radius=14, fill=(0xF4, 0xC4, 0x30))
        d.rectangle([105, 92, 145, 102], fill=(0x22, 0x15, 0x18))            # speaker slit
        d.ellipse([88, 130, 106, 168], fill=(0x22, 0x15, 0x18))              # eye L
        d.ellipse([144, 130, 162, 168], fill=(0x22, 0x15, 0x18))             # eye R
        d.pieslice([85, 190, 165, 250], start=0, end=180, fill=(0x22, 0x15, 0x18))  # mouth
        d.ellipse([112, 228, 138, 248], fill=(0xD8, 0x3A, 0x56))              # tongue
        d.line([(62, 220), (34, 300)], fill=(0x22, 0x15, 0x18), width=9)      # arm L
        d.line([(188, 220), (216, 300)], fill=(0x22, 0x15, 0x18), width=9)    # arm R
        d.ellipse([16, 292, 52, 340], fill=(255, 255, 255), outline=(0x22, 0x15, 0x18), width=3)   # glove L
        d.ellipse([198, 292, 234, 340], fill=(255, 255, 255), outline=(0x22, 0x15, 0x18), width=3) # glove R
        d.rectangle([92, 360, 106, 420], fill=(0x22, 0x15, 0x18))             # leg L
        d.rectangle([144, 360, 158, 420], fill=(0x22, 0x15, 0x18))            # leg R
        d.ellipse([70, 416, 130, 446], fill=(255, 255, 255), outline=(0x22, 0x15, 0x18), width=3)  # shoe L
        d.ellipse([126, 416, 186, 446], fill=(255, 255, 255), outline=(0x22, 0x15, 0x18), width=3) # shoe R
        # face panel (right): yellow screen + wide mouth
        d.rounded_rectangle([420, 90, 560, 270], radius=16, fill=(0x74, 0x10, 0x20))
        d.rounded_rectangle([432, 102, 548, 258], radius=12, fill=(0xF4, 0xC4, 0x30))
        d.ellipse([458, 140, 476, 178], fill=(0x22, 0x15, 0x18))
        d.ellipse([504, 140, 522, 178], fill=(0x22, 0x15, 0x18))
        d.pieslice([452, 200, 528, 258], start=0, end=180, fill=(0x22, 0x15, 0x18))

        asset = sheet_extract.extract_sheet(img, rig_width=1080, rig_height=1350, rig_scale=2.0)
        kinds = [p["kind"] for p in asset["panels"]]
        self.assertIn("pose", kinds)
        self.assertIn("face", kinds)
        for zone in ("torso", "armL", "armR", "legL", "legR"):
            self.assertTrue(asset["bones"][zone], zone)
        self.assertTrue(asset["mouthSlots"]["X"])
        self.assertTrue(asset["eyesOpen"])
        self.assertIn("mouth", asset["pivots"])
        self.assertTrue(asset["colors"])


class TestAnatomy(unittest.TestCase):
    def test_catalog_and_specs_load(self):
        cat = anatomy.catalog()
        self.assertEqual(len(cat), 14, cat)
        self.assertEqual(cat[0]["packNumber"], 1)
        by_num = {p["packNumber"]: p for p in cat}
        self.assertEqual(by_num[4]["packId"], "pack_04_shoulder_clavicle")
        self.assertTrue(by_num[6]["primaryBones"])
        spec = anatomy.spec("04")
        self.assertEqual(spec["pack_id"], "pack_04_shoulder_clavicle")
        self.assertEqual(anatomy.spec("shoulder")["pack_id"], "pack_04_shoulder_clavicle")
        self.assertEqual(anatomy.spec("pack_01_head_neck_eyes")["pack_number"], 1)
        rig = anatomy.master_rig()
        self.assertEqual(len(rig["hierarchy"]), 27)
        self.assertEqual(rig["hierarchy"][0]["id"], "pelvis_root")
        with self.assertRaises(ValueError):
            anatomy.spec("no_such_pack")

    def test_validate_rom_and_com(self):
        # within limits
        r = anatomy.validate_pose({"elbow_flexion": 90, "knee_flexion": 45})
        self.assertTrue(r["valid"], r)
        self.assertEqual(r["checked"], 2)
        # out of range
        r = anatomy.validate_pose({"elbow_flexion": 200})
        self.assertFalse(r["valid"])
        self.assertEqual(r["violations"][0]["joint"], "elbow_flexion")
        self.assertEqual(r["violations"][0]["severity"], "error")
        # smear tolerance expands limits 15% (145 * 1.15 = 166.75)
        self.assertTrue(anatomy.validate_pose({"elbow_flexion": 160}, allow_smear=True)["valid"])
        self.assertFalse(anatomy.validate_pose({"elbow_flexion": 160})["valid"])
        # center of mass outside support span -> warning violation
        c = anatomy.validate_pose({}, com_x=100, support_span=(0, 50))
        self.assertFalse(c["valid"])
        self.assertEqual(c["violations"][0]["joint"], "center_of_mass")
        self.assertEqual(c["violations"][0]["severity"], "warning")
        self.assertTrue(anatomy.validate_pose({}, com_x=100, support_span=(0, 50),
                                              is_dynamic_motion=True)["valid"])
        # pack-specific joints via "<joint>.<rom>" keys
        r = anatomy.validate_pose({"glenohumeral_shoulder.abduction_elevation": 170},
                                  pack_id="pack_04_shoulder_clavicle")
        self.assertTrue(r["valid"])
        r = anatomy.validate_pose({"glenohumeral_shoulder.abduction_elevation": 190},
                                  pack_id="04")
        self.assertFalse(r["valid"])

    def test_two_bone_ik_soft_and_stretch(self):
        r = anatomy.solve_two_bone_ik((0, 0), (30, 60), 50, 50)  # dist 67 < soft zone start 96
        self.assertAlmostEqual(r["end_effector"]["x"], 30, delta=0.5)
        self.assertAlmostEqual(r["end_effector"]["y"], 60, delta=0.5)
        self.assertFalse(r["clamped"])
        # out of reach -> softly clamped to max reach
        far = anatomy.solve_two_bone_ik((0, 0), (500, 0), 50, 50)
        self.assertTrue(far["clamped"])
        self.assertLess(far["end_effector"]["x"], 100.01)
        self.assertGreater(far["end_effector"]["x"], 99.0)
        # stretch override reaches the target (smear frame)
        st = anatomy.solve_two_bone_ik((0, 0), (150, 0), 50, 50, allow_stretch=True)
        self.assertAlmostEqual(st["end_effector"]["x"], 150, delta=0.5)
        # bend sign flips the mid joint side
        a = anatomy.solve_two_bone_ik((0, 0), (0, 80), 50, 50, bend_sign=1)
        b = anatomy.solve_two_bone_ik((0, 0), (0, 80), 50, 50, bend_sign=-1)
        self.assertNotAlmostEqual(a["mid_joint"]["x"], b["mid_joint"]["x"], places=1)

    def test_shoulder_rhythm(self):
        r0 = anatomy.solve_shoulder_rhythm(0)
        self.assertEqual(r0["scapula_upward_rot_deg"], 0.0)
        r60 = anatomy.solve_shoulder_rhythm(60)
        self.assertGreater(r60["scapula_upward_rot_deg"], r60["clavicle_elevation_deg"])
        r180 = anatomy.solve_shoulder_rhythm(180)
        self.assertEqual(r180["clavicle_elevation_deg"], 35.0)
        self.assertEqual(r180["scapula_upward_rot_deg"], 60.0)
        self.assertEqual(r180["glenohumeral_deg"], 120.0)
        self.assertAlmostEqual(r180["deltoid_compression_factor"], 1.0)
        # pack spec stage check: 120 deg -> clavicle 22, scapula 38
        r120 = anatomy.solve_shoulder_rhythm(120)
        self.assertAlmostEqual(r120["clavicle_elevation_deg"], 22.0, delta=0.5)
        self.assertAlmostEqual(r120["scapula_upward_rot_deg"], 38.0, delta=0.5)

    def test_timing_presets(self):
        # anticipation pulls back (negative) early
        self.assertLess(evaluate_easing("anticipation", 0.2), 0.0)
        self.assertEqual(evaluate_easing("step_hold", 0.99), 0.0)
        self.assertEqual(evaluate_easing("step_hold", 1.0), 1.0)
        # heavy_settle overshoots past 1 before settling
        over = max(evaluate_easing("heavy_settle", i / 100.0) for i in range(101))
        self.assertGreater(over, 1.005)
        self.assertAlmostEqual(evaluate_easing("snap_attack", 1.0), 1.0, places=9)
        # blink curves: endpoints exact and monotonic non-decreasing
        for name in ("blink_close", "blink_open"):
            self.assertEqual(evaluate_easing(name, 0.0), 0.0)
            self.assertAlmostEqual(evaluate_easing(name, 1.0), 1.0, places=9)
            vals = [evaluate_easing(name, i / 50.0) for i in range(51)]
            self.assertTrue(all(vals[i] <= vals[i + 1] + 1e-9 for i in range(50)), name)
        presets = anatomy.timing_presets()
        for name in ("anticipation", "snap_attack", "heavy_settle", "blink_close", "blink_open"):
            self.assertIn(name, presets["bezierPresets"])


class TestAlignedLipsync(unittest.TestCase):
    def test_cues_from_word_timings_gaps_and_spread(self):
        words = [
            {"word": "welcome", "start": 0.0, "end": 0.5},
            {"word": "to", "start": 0.75, "end": 1.0},
        ]
        cues = cues_from_word_timings(words, fps=24, sf=10, n_frames=36)
        self.assertEqual(len(cues), 36)
        self.assertEqual(cues[0]["frame"], 10)
        # gap 0.5-0.75s -> frames 12..17 (t=(i+0.5)/24 in [0.5,0.75)) rest X
        for i in range(12, 18):
            self.assertEqual(cues[i]["viseme"], "X", cues[i])
        # inside word 1: spread across its viseme sequence, no X
        seq1 = [c["viseme"] for c in cues[:12]]
        self.assertNotIn("X", seq1)
        self.assertEqual(seq1[0], "F")  # 'w' -> F
        # word 2 "to" -> B,E spread over frames 18..23
        seq2 = [c["viseme"] for c in cues[18:24]]
        self.assertEqual(seq2[0], "B")
        self.assertIn("E", seq2)
        # after last word -> X
        self.assertEqual(cues[30]["viseme"], "X")

    def test_align_words_to_script_substitution(self):
        words = [{"word": "Kozysa", "start": 1.9, "end": 2.5},
                 {"word": "walks", "start": 2.5, "end": 2.7}]
        out = _align_words_to_script(words, "Koseisa walks in")
        self.assertEqual(out, words)  # count mismatch -> unchanged
        out2 = _align_words_to_script(words, "Koseisa walks")
        self.assertEqual([w["word"] for w in out2], ["Koseisa", "walks"])
        self.assertEqual(out2[0]["start"], 1.9)

    def test_aligned_success_not_overwritten_by_script(self):
        # Regression: elif-script chained to the energy if used to overwrite
        # successful aligned cues when a script was also present.
        import wave as _wave
        tmp = tempfile.mkdtemp()
        try:
            wav_path = os.path.join(tmp, "tone.wav")
            sr = 22050
            with _wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
                wf.writeframes(b"\x00\x10" * (sr // 2))
            orig = studio_rig._run_align_runner
            studio_rig._run_align_runner = lambda wav, pref="auto": (
                [{"word": "hello", "start": 0.0, "end": 0.5}], "faster-whisper")
            try:
                res = lipsync_audio({}, {"wavPath": wav_path, "script": "hello there friend",
                                         "fps": 24, "startFrame": 0, "backend": "aligned"})
            finally:
                studio_rig._run_align_runner = orig
            self.assertEqual(res["backendUsed"], "aligned:faster-whisper", res)
            self.assertEqual(res["warnings"], [])
            # aligned cues span the wav (0.5s -> 12 frames), not script*2
            self.assertEqual(res["frameCount"], 12)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_aligned_failure_falls_back_to_energy(self):
        import wave as _wave
        tmp = tempfile.mkdtemp()
        try:
            wav_path = os.path.join(tmp, "tone.wav")
            sr = 22050
            with _wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
                frames = bytearray()
                for n in range(sr // 2):
                    v = int(12000 * math.sin(2 * math.pi * 220 * n / sr))
                    frames += struct.pack("<h", v)
                wf.writeframes(bytes(frames))
            orig = studio_rig._run_align_runner
            def _boom(*a, **k):
                raise RuntimeError("forced align failure")
            studio_rig._run_align_runner = _boom
            try:
                res = lipsync_audio({}, {"wavPath": wav_path, "script": "hello studio",
                                         "fps": 24, "startFrame": 0, "backend": "aligned"})
            finally:
                studio_rig._run_align_runner = orig
            self.assertEqual(res["backendUsed"], "energy", res)
            self.assertTrue(res["warnings"], res)
            self.assertGreater(res["frameCount"], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestFootSkate(unittest.TestCase):
    def _bones(self):
        return [
            {"id": "pelvis", "pivot": [540, 905], "offset": [540, 905]},
            {"id": "legL", "parent": "pelvis", "pivot": [495, 895], "offset": [495, 895]},
        ]

    def _rot_for(self, dx):
        rest = math.degrees(math.atan2(173, -12))
        need = math.degrees(math.atan2(173, -12 - dx))
        return need - rest

    def test_uncompensated_skates_compensated_plants(self):
        bones = self._bones()
        foot = {"legL": [483, 1068]}
        ease = lambda u, mode="ease_in_out": evaluate_easing(mode, u)  # noqa: E731
        rigid = [
            {"frame": 0, "poses": {"pelvis": {"x": 0}, "legL": {"rotate": 0}}},
            {"frame": 10, "poses": {"pelvis": {"x": 100}, "legL": {"rotate": 0}}},
        ]
        r1 = foot_skate_report(rigid, bones, ["legL"], ease, ground_y=1050, foot_points=foot)
        self.assertGreater(r1["maxSkate"], 8.0, r1)
        planted = [
            {"frame": 0, "poses": {"pelvis": {"x": 0}, "legL": {"rotate": 0}}},
            {"frame": 10, "poses": {"pelvis": {"x": 100}, "legL": {"rotate": round(self._rot_for(100), 2)}}},
        ]
        r2 = foot_skate_report(planted, bones, ["legL"], ease, ground_y=1050, foot_points=foot)
        self.assertGreater(r2["contacts"], 0, r2)
        self.assertLess(r2["maxSkate"], 3.5, r2)


class TestReviewAndFormats(unittest.TestCase):
    def test_encoder_args(self):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..", "scripts", "composite_passes.py")
        spec = importlib.util.spec_from_file_location("composite_passes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("prores_ks", mod.encoder_args("prores4444", 14))
        self.assertIn("libvpx-vp9", mod.encoder_args("webm-alpha", 14))
        self.assertIn("libx264", mod.encoder_args("h264", 14))

    def test_find_pass_pattern_exr_fallback(self):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..", "scripts", "composite_passes.py")
        spec = importlib.util.spec_from_file_location("composite_passes", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "BG_MID"))
            with open(os.path.join(tmp, "BG_MID", "SC01_SH010_BGMID_0001.exr"), "wb") as fh:
                fh.write(b"x")
            found = mod.find_pass_pattern(tmp, "SC01_SH010", "BG_MID", "BGMID")
            self.assertIsNotNone(found)
            self.assertTrue(found[0].endswith(".exr"), found)
            self.assertEqual(found[1], 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_review_page_html(self):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..", "scripts", "review_page.py")
        spec = importlib.util.spec_from_file_location("review_page", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        manifest = {
            "sceneId": "SC01", "fps": 24,
            "shots": [{"shotId": "SC01_SH010", "startFrame": 0, "endFrame": 141,
                       "frameCount": 142, "durationSec": 5.9,
                       "dialogue": "Hello <b>Koseisa</b>", "panelFile": __file__,
                       "cadence": {"character": 2}}],
        }
        status = {"SC01_SH010": {"status": "completed",
                                  "passes": [{"name": "BG_MID", "status": "completed", "filesWritten": 24}]}}
        html_text = mod.build_review_html(manifest, status, os.path.join(tempfile.gettempdir(), "review.html"))
        self.assertIn("SC01_SH010", html_text)
        self.assertIn("BG_MID completed (24)", html_text)
        self.assertIn("&lt;b&gt;", html_text)
        self.assertIn("00:00:05:21", html_text)


class TestRenderJobs(unittest.TestCase):
    def test_compute_final_render_status(self):
        self.assertEqual(compute_final_render_status(True, None, 0, {}, {}), "cancelled")
        self.assertEqual(compute_final_render_status(False, "boom", 3, {}, {}), "failed")
        self.assertEqual(compute_final_render_status(False, None, 0, {}, {}), "failed")
        self.assertEqual(
            compute_final_render_status(False, None, 5, {"requested": True, "ok": False}, {}),
            "partial",
        )
        self.assertEqual(
            compute_final_render_status(False, None, 5, {"requested": True, "ok": True}, {}),
            "completed",
        )

    def test_start_render_sync(self):
        tmp = tempfile.mkdtemp()
        try:
            doc = _FakeDoc()
            ctx = {"get_doc": lambda: doc, "dispatcher": None}
            mgr = RenderJobManager()
            res = mgr.start_render(ctx, tmp, prefix="frame_", start_frame=0, end_frame=2)
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["framesRendered"], 3)
            self.assertTrue(res["pngPreserved"])
            status = mgr.get_status(res["jobId"])
            self.assertEqual(status["status"], "completed")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_skip_existing_frames(self):
        tmp = tempfile.mkdtemp()
        try:
            for i in range(3):
                with open(os.path.join(tmp, f"frame_{i:04d}.png"), "wb") as f:
                    f.write(b"png")
            doc = _FakeDoc()
            ctx = {"get_doc": lambda: doc, "dispatcher": None}
            mgr = RenderJobManager()
            res = mgr.start_render(ctx, tmp, prefix="frame_", start_frame=0, end_frame=2, skip_existing_frames=True)
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["framesSkipped"], 3)
            self.assertEqual(res["framesRendered"], 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_async_and_cancel(self):
        tmp = tempfile.mkdtemp()
        try:
            doc = _FakeDoc(render_delay=0.05)
            ctx = {"get_doc": lambda: doc, "dispatcher": None}
            mgr = RenderJobManager()
            res = mgr.start_render(ctx, tmp, prefix="frame_", start_frame=0, end_frame=15, async_mode=True)
            job_id = res["jobId"]
            time.sleep(0.12)
            cancel_res = mgr.cancel(job_id)
            self.assertTrue(cancel_res["cancelRequested"])
            self.assertEqual(cancel_res["status"], "cancelled")
            self.assertGreaterEqual(cancel_res["framesRendered"], 1)
            self.assertTrue(os.path.exists(os.path.join(tmp, "frame_0000.png")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_audit_frame_sequence_and_status(self):
        audit = audit_frame_sequence(range(4), {0, 1, 3}, {0: "a", 1: "a", 3: "b"})
        self.assertEqual(audit["missing"], [2])
        self.assertEqual(audit["duplicateFrames"], 1)
        self.assertFalse(audit["passed"])
        self.assertEqual(
            compute_final_render_status(False, None, 3, {}, {}, audit=audit), "partial"
        )
        ok = audit_frame_sequence(range(3), {0, 1, 2}, {0: "a", 1: "b", 2: "c"})
        self.assertTrue(ok["passed"])
        self.assertEqual(
            compute_final_render_status(False, None, 3, {}, {}, audit=ok), "completed"
        )

    def test_build_mp4_pipe_cmd(self):
        cmd = build_mp4_pipe_cmd(1280, 720, 24, "out.mp4", crf=14, preset="slow")
        self.assertIn("rawvideo", cmd)
        self.assertIn("pipe:0", cmd)
        self.assertIn("1280x720", cmd)
        self.assertEqual(cmd[cmd.index("-crf") + 1], "14")
        self.assertEqual(cmd[cmd.index("-fps_mode") + 1], "cfr")
        # Minimal-ffmpeg fallback (e.g. Krita's bundled build): no libx264.
        cmd_mpeg4 = build_mp4_pipe_cmd(640, 360, 24, "out.mp4", codec="mpeg4")
        self.assertIn("mpeg4", cmd_mpeg4)
        self.assertNotIn("-crf", cmd_mpeg4)

    def test_locked_render_gates(self):
        tmp = tempfile.mkdtemp()
        try:
            ctx = {"get_doc": lambda: _FakeDoc(), "dispatcher": None}
            mgr = RenderJobManager()
            # requireReferenceGate with no manifests -> refused before capture
            with self.assertRaises(BridgeHttpError):
                mgr.start_render(ctx, tmp, start_frame=0, end_frame=1, require_reference_gate=True)
            # Failing manifest -> refused
            bad = _write_manifest(tmp, "bad.json", ink=0.20)
            with self.assertRaises(BridgeHttpError) as cm:
                mgr.start_render(ctx, tmp, start_frame=0, end_frame=1, reference_manifests=[bad])
            self.assertEqual(cm.exception.status_code, 422)
            # Locked fps mismatch -> refused
            doc12 = _FakeDoc()
            doc12.setFramesPerSecond(12)
            ctx12 = {"get_doc": lambda: doc12, "dispatcher": None}
            with self.assertRaises(BridgeHttpError) as cm:
                mgr.start_render(ctx12, tmp, start_frame=0, end_frame=1, lock_fps=True, expected_fps=24)
            self.assertEqual(cm.exception.status_code, 422)
            # Passing gate + locked 24fps -> renders and records audit/gate
            good = _write_manifest(tmp, "good.json")
            res = mgr.start_render(
                ctx, tmp, start_frame=0, end_frame=2,
                reference_manifests=[good], require_reference_gate=True,
                lock_fps=True, expected_fps=24,
            )
            self.assertEqual(res["status"], "completed", res)
            self.assertTrue(res["referenceGate"]["passed"])
            self.assertTrue(res["audit"]["passed"])
            self.assertEqual(res["audit"]["expected"], 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stream_pipe_failure_is_reported(self):
        # FakeImage has no QImage bits API, so raw pipe capture must fail
        # cleanly (entity error + audit), never silently produce an MP4.
        tmp = tempfile.mkdtemp()
        try:
            doc = _FakeDoc()
            ctx = {"get_doc": lambda: doc, "dispatcher": None}
            mgr = RenderJobManager()
            res = mgr.start_render(
                ctx, tmp, start_frame=0, end_frame=2,
                export_mp4=os.path.join(tmp, "out.mp4"), stream_pipe=True,
            )
            self.assertIn("Stream pipe failed", res["error"] or "")
            self.assertFalse(res["audit"]["passed"])
            self.assertEqual(res["audit"]["missingCount"], 3)
            self.assertFalse(os.path.exists(os.path.join(tmp, "out.mp4")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_encode_only_empty_dir(self):
        tmp = tempfile.mkdtemp()
        try:
            doc = _FakeDoc()
            ctx = {"get_doc": lambda: doc, "dispatcher": None}
            mgr = RenderJobManager()
            res = mgr.start_render(ctx, tmp, prefix="frame_", start_frame=0, end_frame=2, encode_only=True)
            self.assertEqual(res["status"], "failed")
            self.assertFalse(res["ok"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()