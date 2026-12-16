import os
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
from visual_qa import clamp_region, compute_rgba_diff, select_contact_frames, validate_project
from render_jobs import compute_final_render_status, RenderJobManager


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