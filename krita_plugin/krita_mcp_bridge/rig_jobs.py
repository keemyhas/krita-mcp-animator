"""
rig_jobs.py - Asynchronous rig job manager (R-remaining #2).

Long rig draws previously ran as one synchronous main-thread call, blowing
dispatcher timeouts while Krita kept working (client saw 500s). This manager
runs animate_rig on a worker thread: document/layer setup and every frame's
pixel write are marshalled to the Qt main thread per frame, so health checks
and other calls stay responsive, and jobs support poll/cancel like renders
and pass exports.

The animate function is injectable (default studio_rig.animate_rig) so the
job lifecycle is unit-testable outside Krita with a fake animate_fn.
"""

import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Dict, Optional

try:
    from .safety import BridgeHttpError
except ImportError:  # pragma: no cover - fallback for direct module import
    from safety import BridgeHttpError  # type: ignore


def _load_animate_fn():
    try:
        from .studio_rig import animate_rig
    except Exception:
        try:
            from studio_rig import animate_rig  # type: ignore
        except Exception:
            return None
    return animate_rig


class RigJobManager:
    MAX_JOBS = 16

    def __init__(self, animate_fn=None):
        self._animate_fn = animate_fn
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
            if self._jobs[jid]["meta"].get("status") in ("completed", "failed", "cancelled"):
                self._jobs.pop(jid, None)

    def _snapshot_job(self, job_id):
        with self._lock:
            entry = self._jobs.get(job_id)
            if entry is None:
                raise BridgeHttpError(404, "Rig job not found: %s" % job_id)
            return dict(entry["meta"])

    def start(self, ctx, payload, wait=False):
        if not isinstance(payload, dict) or not payload.get("bones"):
            raise BridgeHttpError(400, "Missing 'bones' array for rig job")
        animate_fn = self._animate_fn or _load_animate_fn()
        if animate_fn is None:
            raise BridgeHttpError(500, "studio_rig.animate_rig unavailable")

        job_id = f"rig_{uuid.uuid4().hex[:10]}"
        cancel_event = threading.Event()
        sf = int(payload.get("startFrame", 0))
        ef = int(payload.get("endFrame", 48))
        step = max(1, int(payload.get("step", 1)))
        total = len(range(sf, ef + 1, step)) if ef >= sf else 0
        job: Dict[str, Any] = {
            "jobId": job_id, "status": "queued", "phase": "queued",
            "layerName": payload.get("layerName", "Rig_Character"),
            "startFrame": sf, "endFrame": ef, "step": step,
            "totalFrames": total, "framesDrawn": 0,
            "error": None, "startedAt": time.time(), "finishedAt": None,
        }
        entry: Dict[str, Any] = {"meta": job, "cancel_event": cancel_event, "thread": None}
        with self._lock:
            self._jobs[job_id] = entry
            self._prune_locked()

        def _update(**kwargs):
            with self._lock:
                job.update(kwargs)

        def _worker():
            try:
                _update(status="running", phase="setup")

                def _setup():
                    doc = ctx["get_doc"]()
                    layer = ctx["get_or_create_anim_layer"](
                        doc, payload.get("layerName", "Rig_Character"))
                    return doc, layer

                doc, layer = self._run_on_main(ctx, _setup)

                ctx2 = dict(ctx)
                ctx2["cancel_event"] = cancel_event
                ctx2["get_doc"] = lambda: doc
                ctx2["get_or_create_anim_layer"] = lambda _d, _n: layer
                _orig_draw = ctx.get("draw_frame_image")

                def _draw(doc_, layer_, f, img):
                    def _do():
                        return _orig_draw(doc_, layer_, f, img)
                    return self._run_on_main(ctx, _do)

                if _orig_draw is not None:
                    ctx2["draw_frame_image"] = _draw
                _orig_load = ctx.get("load_cached_image")
                if _orig_load is not None:
                    def _load(*a, **k):
                        return self._run_on_main(ctx, lambda: _orig_load(*a, **k))
                    ctx2["load_cached_image"] = _load

                _update(phase="drawing")
                result = animate_fn(ctx2, payload) or {}
                drawn = result.get("count", 0) if isinstance(result, dict) else 0
                with self._lock:
                    job["framesDrawn"] = int(drawn)
                if cancel_event.is_set():
                    _update(status="cancelled", phase="cancelled")
                else:
                    _update(status="completed", phase="completed")
            except Exception as exc:
                _update(status="failed", phase="failed", error=str(exc))
            finally:
                with self._lock:
                    job["finishedAt"] = time.time()
                    if job["status"] == "running":
                        job["status"] = "failed" if job.get("error") else "completed"
                        job["phase"] = job["status"]

        worker = threading.Thread(target=_worker, name=f"RigJob-{job_id}", daemon=True)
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
            raise BridgeHttpError(404, "Rig job not found: %s" % job_id)
        entry["cancel_event"].set()
        thread = entry.get("thread")
        if thread is not None and thread.is_alive():
            thread.join(timeout=30.0)
        return {"ok": True, "cancelRequested": True, **self._snapshot_job(job_id)}
