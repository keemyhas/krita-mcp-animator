"""
pass_export.py - Studio multi-pass exporter (P1, per the studio reference).

Exports logical layer groups as separate PNG pass sequences (BG_FAR, BG_MID,
FX_BACK, CHAR_BASE, split CHAR_SHAD/CHAR_RIM, FX_FRONT, FG_PROPS) into
per-pass folders with strict 4-digit naming, isolating visibility per pass
and temporarily unclipping/unnormalizing split shadow/rim layers, then
restoring the exact document state in a finally block.

Design mirrors render_jobs.py: a threaded job manager whose Krita/Qt work is
marshalled onto the main thread via ctx["dispatcher"] callables, so it is
unit-testable outside Krita with fake docs. PNGs carry straight alpha
(unassociated), matching Krita's native export.

Pure helpers (build_pass_plan, pass_filename, compute_solo_visible) have no
Qt/Krita dependencies.
"""

import json
import os
import re
import subprocess
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

try:
    from .safety import BridgeHttpError
except ImportError:  # pragma: no cover - fallback for direct module import
    from safety import BridgeHttpError  # type: ignore


# Article pass-export template (Part 2.3). Targets are layer/group names in
# the studio hierarchy; override per project via the `passes` payload.
DEFAULT_PASSES = [
    {"name": "BG_FAR", "folder": "BG_FAR", "code": "BGFAR",
     "targets": ["06_BG_FAR_SKY"], "alpha": False, "singleFrame": True},
    {"name": "BG_MID", "folder": "BG_MID", "code": "BGMID",
     "targets": ["05_BG_MIDGROUND"], "alpha": True},
    {"name": "FX_BACK", "folder": "FX_BACK", "code": "FXBCK",
     "targets": ["04_FX_BACK"], "alpha": True},
    {"name": "CHAR_BASE", "folder": "CHAR_A_BASE", "code": "BASE",
     "targets": ["CHAR_A_LINE_GROUP", "CHAR_A_COLOR_GROUP"], "alpha": True},
    {"name": "CHAR_SHAD", "folder": "CHAR_A_SHAD", "code": "SHAD",
     "targets": ["Core_Shadow"], "alpha": True, "forceNormal": True},
    {"name": "CHAR_RIM", "folder": "CHAR_A_RIM", "code": "RIM",
     "targets": ["Rim_Light"], "alpha": True, "forceNormal": True},
    {"name": "FX_FRONT", "folder": "FX_FRONT", "code": "FXFRT",
     "targets": ["02_FX_FRONT"], "alpha": True},
    {"name": "FG_PROPS", "folder": "FG_PROPS", "code": "FG",
     "targets": ["01_FG_ELEMENTS"], "alpha": True},
]


def pass_filename(shot_id, code, frame, one_based=True):
    """Strict 4-digit padded pass filename: SC01_SH010_BGFAR_0001.png."""
    n = int(frame) + (1 if one_based else 0)
    return "%s_%s_%04d.png" % (str(shot_id), str(code), n)


def build_pass_plan(passes_cfg, start_frame, end_frame, shot_id="SC01_SH010", one_based=True):
    """Validate pass configs and expand them into a concrete export plan.

    Each pass: {name, folder, code, targets, alpha, forceNormal,
    singleFrame, files: [{frame, filename}]}. Raises BridgeHttpError(400)
    on invalid config. `passes_cfg=None` uses DEFAULT_PASSES."""
    start_frame = int(start_frame)
    end_frame = int(end_frame)
    if end_frame < start_frame:
        raise BridgeHttpError(400, "Invalid frame range: %s..%s" % (start_frame, end_frame))
    cfg = passes_cfg if passes_cfg else DEFAULT_PASSES
    if not isinstance(cfg, list) or not cfg:
        raise BridgeHttpError(400, "passes must be a non-empty array")

    plan_passes = []
    for i, p in enumerate(cfg):
        if not isinstance(p, dict):
            raise BridgeHttpError(400, "passes[%d] must be an object" % i)
        targets = p.get("targets") or p.get("targetLayers") or []
        if isinstance(targets, str):
            targets = [targets]
        if not targets:
            raise BridgeHttpError(400, "passes[%d] (%s) needs non-empty targets"
                                  % (i, p.get("name", "?")))
        name = str(p.get("name") or p.get("folder") or ("PASS%d" % i))
        folder = str(p.get("folder") or name)
        code = str(p.get("code") or name)
        overrides = p.get("overrides") or {}
        single = bool(p.get("singleFrame", p.get("single_frame", False)))
        frames = [start_frame] if single else list(range(start_frame, end_frame + 1))
        plan_passes.append({
            "name": name,
            "folder": folder,
            "code": code,
            "targets": [str(t) for t in targets],
            "alpha": bool(p.get("alpha", True)),
            "forceNormal": bool(p.get("forceNormal", overrides.get("forceNormal", False))),
            "singleFrame": single,
            "files": [{"frame": f, "filename": pass_filename(shot_id, code, f, one_based)}
                      for f in frames],
        })
    return {
        "shotId": str(shot_id),
        "oneBased": bool(one_based),
        "startFrame": start_frame,
        "endFrame": end_frame,
        "passes": plan_passes,
    }


def compute_solo_visible(node_parents, target_names):
    """node_parents: {name: parent_name|None}. Returns (visible_set, missing):
    targets plus all their ancestors are visible; unknown targets reported."""
    visible = set()
    missing = []
    for t in target_names or []:
        if t not in node_parents:
            missing.append(t)
            continue
        cur = t
        seen = set()
        while cur is not None and cur not in seen:
            visible.add(cur)
            seen.add(cur)
            cur = node_parents.get(cur)
    return visible, missing


_EXR_ENCODER_CACHE = None


def _ffmpeg_has_exr():
    global _EXR_ENCODER_CACHE
    if _EXR_ENCODER_CACHE is not None:
        return _EXR_ENCODER_CACHE
    ok = False
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                             capture_output=True, text=True, timeout=30)
        ok = bool(re.search(r"\bexr\b", out.stdout or ""))
    except Exception:
        ok = False
    _EXR_ENCODER_CACHE = ok
    return ok


def _convert_pass_to_exr(pass_dir, plan_pass, fps):
    """Convert a completed PNG pass sequence to EXR via ffmpeg (if available).
    Returns None on success, error string otherwise. PNGs are kept either way."""
    if not _ffmpeg_has_exr():
        return "ffmpeg exr encoder unavailable"
    files = plan_pass.get("files") or []
    if not files:
        return "no frames to convert"
    first = files[0]["filename"]
    m = re.match(r"^(.*?)(\d+)(\.[^.]+)$", first)
    if not m:
        return "cannot derive sequence pattern from %s" % first
    prefix, digits, _ext = m.group(1), m.group(2), m.group(3)
    in_pattern = os.path.join(pass_dir, prefix + "%04d.png")
    out_pattern = os.path.join(pass_dir, prefix + "%04d.exr")
    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-start_number", str(int(digits)),
           "-i", in_pattern, "-frames:v", str(len(files)),
           "-c:v", "exr", "-compression", "zip1", out_pattern]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except Exception as exc:
        return "ffmpeg exr conversion failed to run: %s" % exc
    if proc.returncode != 0:
        return "ffmpeg exr conversion failed: %s" % (proc.stderr or "")[-400:]
    return None


def _node_children(node):
    try:
        children = node.childNodes()
        return list(children) if children else []
    except Exception:
        return []


def _safe_get(node, method, default=None):
    fn = getattr(node, method, None)
    if not callable(fn):
        return default
    try:
        return fn()
    except Exception:
        return default


class PassExportManager:
    """Thread-safe manager for asynchronous multi-pass export jobs."""

    MAX_JOBS = 16

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()

    @staticmethod
    def _run_on_main(ctx, fn):
        dispatcher = ctx.get("dispatcher") if isinstance(ctx, dict) else None
        if dispatcher is None:
            return fn()
        return dispatcher.call(fn)

    def _prune_locked(self):
        if len(self._jobs) <= self.MAX_JOBS:
            return
        for jid in list(self._jobs.keys()):
            if len(self._jobs) <= self.MAX_JOBS:
                break
            if self._jobs[jid]["meta"].get("status") in ("completed", "partial", "failed", "cancelled"):
                self._jobs.pop(jid, None)

    def _snapshot_job(self, job_id):
        with self._lock:
            entry = self._jobs.get(job_id)
            if entry is None:
                raise BridgeHttpError(404, "Pass export job not found: %s" % job_id)
            meta = entry["meta"]
            snap = dict(meta)
            snap["passes"] = [dict(p) for p in meta.get("passes", [])]
            return snap

    def start(self, ctx, out_root, passes_cfg=None, shot_id="SC01_SH010",
              start_frame=None, end_frame=None, one_based=True, wait=False, bit_depth=8, fmt="png"):
        if not out_root or not isinstance(out_root, str):
            raise BridgeHttpError(400, "Missing 'outRoot'")

        doc_holder: Dict[str, Any] = {"doc": ctx.get("doc") if isinstance(ctx, dict) else None}

        def _read_meta():
            d = doc_holder["doc"]
            if d is None and isinstance(ctx, dict) and callable(ctx.get("get_doc")):
                d = ctx["get_doc"]()
                doc_holder["doc"] = d
            if d is None:
                raise BridgeHttpError(404, "No active document")
            return {
                "sf": int(d.fullClipRangeStartTime()),
                "ef": int(d.fullClipRangeEndTime()),
                "w": int(d.width()),
                "h": int(d.height()),
                "fps": float(d.framesPerSecond() or 24.0),
                "orig_frame": int(d.currentTime()),
            }

        meta = self._run_on_main(ctx, _read_meta)
        doc = doc_holder["doc"]
        sf = meta["sf"] if start_frame is None else int(start_frame)
        ef = meta["ef"] if end_frame is None else int(end_frame)
        w, h = meta["w"], meta["h"]
        fps_meta = float(meta.get("fps") or 24.0)
        orig_frame = meta["orig_frame"]

        plan = build_pass_plan(passes_cfg, sf, ef, shot_id=shot_id, one_based=one_based)
        os.makedirs(out_root, exist_ok=True)

        job_id = f"pass_{uuid.uuid4().hex[:10]}"
        cancel_event = threading.Event()
        total_files = sum(len(p["files"]) for p in plan["passes"])
        job: Dict[str, Any] = {
            "jobId": job_id,
            "status": "queued",
            "phase": "queued",
            "outRoot": out_root,
            "shotId": plan["shotId"],
            "bitDepth": int(bit_depth),
            "format": str(fmt).lower(),
            "warnings": [],
            "startFrame": sf,
            "endFrame": ef,
            "totalFiles": total_files,
            "filesWritten": 0,
            "currentPass": None,
            "passes": [
                {"name": p["name"], "folder": p["folder"], "code": p["code"],
                 "status": "queued", "filesWritten": 0, "totalFiles": len(p["files"]),
                 "error": None}
                for p in plan["passes"]
            ],
            "error": None,
            "startedAt": time.time(),
            "finishedAt": None,
        }
        entry: Dict[str, Any] = {"meta": job, "cancel_event": cancel_event, "thread": None}
        with self._lock:
            self._jobs[job_id] = entry
            self._prune_locked()

        def _update(**kwargs):
            with self._lock:
                job.update(kwargs)

        def _update_pass(idx, **kwargs):
            with self._lock:
                job["passes"][idx].update(kwargs)

        def _collect(_doc):
            nodes = []  # (node, name, parent_name)

            def walk(parent_node, parent_name):
                for child in _node_children(parent_node):
                    nm = _safe_get(child, "name")
                    if nm is None:
                        continue
                    nodes.append((child, str(nm), parent_name))
                    walk(child, str(nm))

            root = _doc.rootNode()
            walk(root, None)
            return nodes

        def _snapshot_state(nodes):
            snap = {}
            for node, nm, _parent in nodes:
                state = {"visible": _safe_get(node, "visible")}
                op = _safe_get(node, "opacity")
                bl = _safe_get(node, "blendingMode")
                ia = _safe_get(node, "inheritAlpha")
                if op is not None:
                    state["opacity"] = op
                if bl is not None:
                    state["blendingMode"] = bl
                if ia is not None:
                    state["inheritAlpha"] = ia
                snap[nm] = state
            return snap

        def _restore_state(nodes, snap):
            by_name = {nm: node for node, nm, _p in nodes}
            for nm, state in snap.items():
                node = by_name.get(nm)
                if node is None:
                    continue
                try:
                    if state.get("visible") is not None and hasattr(node, "setVisible"):
                        node.setVisible(bool(state["visible"]))
                except Exception:
                    pass
                try:
                    if "opacity" in state and hasattr(node, "setOpacity"):
                        node.setOpacity(state["opacity"])
                except Exception:
                    pass
                try:
                    if "blendingMode" in state and hasattr(node, "setBlendingMode"):
                        node.setBlendingMode(str(state["blendingMode"]))
                except Exception:
                    pass
                try:
                    if "inheritAlpha" in state and hasattr(node, "setInheritAlpha"):
                        node.setInheritAlpha(bool(state["inheritAlpha"]))
                except Exception:
                    pass

        def _apply_pass(_doc, nodes, plan_pass, solo_visible):
            by_name = {nm: node for node, nm, _p in nodes}
            for node, nm, _p in nodes:
                try:
                    if hasattr(node, "setVisible"):
                        node.setVisible(nm in solo_visible)
                except Exception:
                    pass
            if plan_pass.get("forceNormal"):
                for t in plan_pass["targets"]:
                    node = by_name.get(t)
                    if node is None:
                        continue
                    try:
                        if hasattr(node, "setBlendingMode"):
                            node.setBlendingMode("normal")
                    except Exception:
                        pass
                    try:
                        if hasattr(node, "setOpacity"):
                            node.setOpacity(255)
                    except Exception:
                        pass
                    try:
                        if hasattr(node, "setInheritAlpha"):
                            node.setInheritAlpha(False)
                    except Exception:
                        pass

        def _capture(_doc, f, fp):
            _doc.setCurrentTime(int(f))
            _doc.refreshProjection()
            _doc.waitForDone()
            img = _doc.projection(0, 0, w, h)
            if img is None:
                raise RuntimeError(f"Failed to obtain projection for pass frame {f}")
            if int(bit_depth) == 16 and hasattr(img, "convertToFormat"):
                _fmt = getattr(img, "Format_RGBA64", None)
                if _fmt is not None:
                    try:
                        _converted = img.convertToFormat(_fmt)
                        if _converted is not None:
                            img = _converted
                    except Exception:
                        pass
            if not img.save(fp, "PNG"):
                raise RuntimeError(f"Failed to save pass frame {f} to {fp}")

        def _restore_time(_doc):
            try:
                _doc.setCurrentTime(orig_frame)
            except Exception:
                pass

        def _worker():
            nodes_holder: Dict[str, Any] = {}

            def _setup():
                nodes = _collect(doc)
                nodes_holder["nodes"] = nodes
                nodes_holder["snap"] = _snapshot_state(nodes)
                return nodes_holder["snap"]

            try:
                self._run_on_main(ctx, _setup)
                _update(status="running", phase="exporting")
                any_failed = False
                any_completed = False
                for pi, plan_pass in enumerate(plan["passes"]):
                    if cancel_event.is_set():
                        _update_pass(pi, status="cancelled")
                        continue
                    _update(currentPass=plan_pass["name"], phase="exporting_%s" % plan_pass["name"])
                    _update_pass(pi, status="running")
                    nodes = nodes_holder.get("nodes") or []
                    node_parents = {nm: pn for _n, nm, pn in nodes}
                    solo_visible, missing = compute_solo_visible(node_parents, plan_pass["targets"])
                    if missing:
                        any_failed = True
                        _update_pass(pi, status="failed",
                                     error="targets not found: %s" % ", ".join(missing))
                        continue
                    pass_dir = os.path.join(out_root, plan_pass["folder"])
                    os.makedirs(pass_dir, exist_ok=True)
                    try:
                        self._run_on_main(ctx, lambda pp=plan_pass, sv=solo_visible: _apply_pass(doc, nodes, pp, sv))
                        written = 0
                        pass_error = None
                        for file_info in plan_pass["files"]:
                            if cancel_event.is_set():
                                pass_error = "cancelled"
                                break
                            fp = os.path.join(pass_dir, file_info["filename"])
                            try:
                                self._run_on_main(
                                    ctx, lambda f=file_info["frame"], p=fp: _capture(doc, f, p))
                            except Exception as exc:
                                pass_error = f"Frame {file_info['frame']} capture failed: {exc}"
                                break
                            written += 1
                            with self._lock:
                                job["filesWritten"] += 1
                                job["passes"][pi]["filesWritten"] = written
                        if not pass_error and not cancel_event.is_set() and str(fmt).lower() == "exr":
                            _exr_err = _convert_pass_to_exr(pass_dir, plan_pass, fps_meta)
                            if _exr_err:
                                with self._lock:
                                    job.setdefault("warnings", []).append(
                                        "%s: EXR conversion failed (%s); PNG pass retained"
                                        % (plan_pass["name"], _exr_err))
                        if cancel_event.is_set():
                            _update_pass(pi, status="cancelled", error=pass_error)
                        elif pass_error:
                            any_failed = True
                            _update_pass(pi, status="failed", error=pass_error)
                        else:
                            any_completed = True
                            _update_pass(pi, status="completed")
                    except Exception as exc:
                        any_failed = True
                        _update_pass(pi, status="failed", error=str(exc))
            except Exception as exc:
                _update(error=f"Pass export worker failed: {exc}")
                any_failed = True
            finally:
                try:
                    if nodes_holder.get("snap") is not None:
                        self._run_on_main(
                            ctx, lambda: _restore_state(nodes_holder["nodes"], nodes_holder["snap"]))
                except Exception:
                    pass
                try:
                    self._run_on_main(ctx, lambda: _restore_time(doc))
                except Exception:
                    pass
                with self._lock:
                    if cancel_event.is_set():
                        job["status"] = "cancelled"
                    elif job.get("error"):
                        job["status"] = "failed"
                    elif any_failed and any_completed:
                        job["status"] = "partial"
                    elif any_failed:
                        job["status"] = "failed"
                    else:
                        job["status"] = "completed"
                    job["phase"] = job["status"]
                    job["finishedAt"] = time.time()
                    job["currentPass"] = None
                try:
                    manifest = {
                        "shotId": plan["shotId"],
                        "outRoot": out_root,
                        "startFrame": sf, "endFrame": ef,
                        "oneBased": plan["oneBased"],
                        "bitDepth": job.get("bitDepth", 8),
                        "format": job.get("format", "png"),
                        "warnings": job.get("warnings", []),
                        "passes": [
                            {"name": p["name"], "folder": p["folder"], "code": p["code"],
                             "alpha": p["alpha"], "forceNormal": p["forceNormal"],
                             "targets": p["targets"]}
                            for p in plan["passes"]
                        ],
                        "results": [dict(p) for p in job["passes"]],
                        "status": job["status"],
                    }
                    with open(os.path.join(out_root, "pass_manifest.json"), "w", encoding="utf-8") as fh:
                        json.dump(manifest, fh, indent=2)
                except Exception:
                    pass

        worker = threading.Thread(target=_worker, name=f"PassExport-{job_id}", daemon=True)
        entry["thread"] = worker
        worker.start()
        if wait:
            worker.join(timeout=1800)
        return self._snapshot_job(job_id)

    def get_status(self, job_id=None):
        if job_id:
            return {"ok": True, **self._snapshot_job(job_id)}
        with self._lock:
            jobs = [self._snapshot_job(jid) for jid in reversed(list(self._jobs.keys()))]
        return {"ok": True, "jobs": jobs}

    def cancel(self, job_id=None):
        with self._lock:
            if not job_id:
                for jid in reversed(list(self._jobs.keys())):
                    if self._jobs[jid]["meta"].get("status") in ("queued", "running"):
                        job_id = jid
                        break
            entry = self._jobs.get(job_id) if job_id else None
        if entry is None:
            raise BridgeHttpError(404, "Pass export job not found: %s" % job_id)
        entry["cancel_event"].set()
        thread = entry.get("thread")
        if thread is not None and thread.is_alive():
            thread.join(timeout=10.0)
        return {"ok": True, "cancelRequested": True, **self._snapshot_job(job_id)}
