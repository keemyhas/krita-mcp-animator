"""Render job management for the Krita 5 MCP bridge plugin.

This module is designed to be safely importable and unit-testable outside of
Krita.  It avoids any top-level imports of ``krita`` or ``PyQt5`` and defers
all Qt/Krita interaction to callables supplied via the ``ctx`` dictionary.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from .safety import BridgeHttpError
except ImportError:  # pragma: no cover - fallback for direct module import
    from safety import BridgeHttpError  # type: ignore


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def compute_final_render_status(
    cancelled: bool,
    fatal_error: Any,
    frames_ready: int,
    mp4_info: Dict[str, Any],
    gif_info: Dict[str, Any],
) -> str:
    """Compute the final status string for a render job.

    Rules:
      * cancelled -> "cancelled"
      * fatal error or no frames -> "failed"
      * requested but failed mp4/gif -> "partial"
      * otherwise -> "completed"
    """
    if cancelled:
        return "cancelled"
    if fatal_error or frames_ready <= 0:
        return "failed"
    mp4_requested = bool(mp4_info.get("requested")) if mp4_info else False
    mp4_ok = bool(mp4_info.get("ok")) if mp4_info else False
    gif_requested = bool(gif_info.get("requested")) if gif_info else False
    gif_ok = bool(gif_info.get("ok")) if gif_info else False
    if (mp4_requested and not mp4_ok) or (gif_requested and not gif_ok):
        return "partial"
    return "completed"


def _terminate_proc(proc: subprocess.Popen) -> None:
    """Best-effort terminate then kill a subprocess."""
    try:
        if proc.poll() is None:
            proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=2.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass


def _run_cancellable_ffmpeg(
    cmd: List[str],
    cancel_event: threading.Event,
    timeout_sec: float = 300.0,
    on_proc: Optional[Callable[[subprocess.Popen], None]] = None,
) -> Tuple[bool, Optional[str], bool]:
    """Run an ffmpeg command, polling for cancellation and timeout.

    Returns ``(ok, error_message, was_cancelled)``.
    """
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError:
        return (
            False,
            "ffmpeg not found on PATH; PNG frames are preserved in outDir",
            False,
        )
    except Exception as exc:  # pragma: no cover - defensive
        return (False, f"Failed to launch ffmpeg: {exc}", False)

    if on_proc is not None:
        try:
            on_proc(proc)
        except Exception:
            pass

    start = time.time()
    try:
        while True:
            if cancel_event.is_set():
                _terminate_proc(proc)
                return (False, "Cancelled during ffmpeg encoding", True)

            if (time.time() - start) > timeout_sec:
                _terminate_proc(proc)
                return (False, f"ffmpeg timed out after {timeout_sec}s", False)

            rc = proc.poll()
            if rc is not None:
                try:
                    stdout, stderr = proc.communicate(timeout=5.0)
                except Exception:
                    stdout, stderr = "", ""
                if rc == 0:
                    return (True, None, False)
                msg = stderr or stdout or f"ffmpeg exited with code {rc}"
                return (False, msg[-600:], False)

            time.sleep(0.15)
    finally:
        # Ensure the process is not left dangling if we exit unexpectedly.
        try:
            if proc.poll() is None:
                _terminate_proc(proc)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Render job manager
# ---------------------------------------------------------------------------

class RenderJobManager:
    """Thread-safe manager for asynchronous render jobs."""

    MAX_JOBS = 32

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._capturing_job_id: Optional[str] = None

    # -- state helpers ------------------------------------------------------

    def is_capturing(self) -> bool:
        with self._lock:
            return self._capturing_job_id is not None

    def active_capture_job_id(self) -> Optional[str]:
        with self._lock:
            return self._capturing_job_id

    def assert_not_rendering(self) -> None:
        with self._lock:
            jid = self._capturing_job_id
        if jid is not None:
            raise BridgeHttpError(
                409,
                f"Render job '{jid}' is currently capturing frames. "
                "Poll krita_render_status or cancel it via krita_render_cancel "
                "before mutating the document.",
            )

    # -- internal helpers ---------------------------------------------------

    def _prune_locked(self) -> None:
        """Prune oldest finished jobs above MAX_JOBS. Caller holds lock."""
        if len(self._jobs) <= self.MAX_JOBS:
            return
        # Iterate oldest first; remove finished entries until under limit.
        for jid in list(self._jobs.keys()):
            if len(self._jobs) <= self.MAX_JOBS:
                break
            entry = self._jobs.get(jid)
            if entry is None:
                continue
            meta = entry.get("meta", {})
            if meta.get("status") in ("completed", "partial", "failed", "cancelled"):
                self._jobs.pop(jid, None)

    def _snapshot(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            entry = self._jobs.get(job_id)
            if entry is None:
                raise BridgeHttpError(404, f"Render job not found: {job_id}")
            meta = entry["meta"]
            # Deep-ish copy of nested dicts to avoid mutation races.
            snap = dict(meta)
            snap["mp4"] = dict(meta.get("mp4") or {})
            snap["gif"] = dict(meta.get("gif") or {})
            return snap

    @staticmethod
    def _run_on_main(ctx: Dict[str, Any], fn: Callable[[], Any]) -> Any:
        """Run ``fn`` on the Qt main thread if a dispatcher is available."""
        dispatcher = ctx.get("dispatcher") if isinstance(ctx, dict) else None
        if dispatcher is None:
            return fn()
        # If we're already on the main thread, dispatcher.call should still
        # work (it typically invokes directly).  We rely on the dispatcher
        # contract: call(fn) executes fn on the main thread and returns result.
        return dispatcher.call(fn)

    # -- public API ---------------------------------------------------------

    def start_render(
        self,
        ctx: Dict[str, Any],
        out_dir: str,
        prefix: str = "frame_",
        start_frame: Optional[int] = None,
        end_frame: Optional[int] = None,
        export_mp4: Optional[str] = None,
        export_gif: Optional[str] = None,
        gif_width: Optional[int] = None,
        async_mode: bool = False,
        skip_existing_frames: bool = False,
        encode_only: bool = False,
    ) -> Dict[str, Any]:
        if not out_dir or not isinstance(out_dir, str):
            raise BridgeHttpError(400, "Missing 'outDir'")

        if not encode_only:
            self.assert_not_rendering()

        # Read document metadata on the main thread.
        doc_holder: Dict[str, Any] = {"doc": ctx.get("doc") if isinstance(ctx, dict) else None}

        def _read_meta() -> Dict[str, Any]:
            d = doc_holder["doc"]
            if d is None and isinstance(ctx, dict) and callable(ctx.get("get_doc")):
                d = ctx["get_doc"]()
                doc_holder["doc"] = d
            if d is None:
                raise BridgeHttpError(404, "No active document")
            sf = d.fullClipRangeStartTime()
            ef = d.fullClipRangeEndTime()
            fps = d.framesPerSecond()
            w = d.width()
            h = d.height()
            orig_frame = d.currentTime()
            return {
                "sf": int(sf),
                "ef": int(ef),
                "fps": float(fps) if fps else 24.0,
                "w": int(w),
                "h": int(h),
                "orig_frame": int(orig_frame),
            }

        meta_info = self._run_on_main(ctx, _read_meta)
        doc = doc_holder["doc"]

        sf = meta_info["sf"] if start_frame is None else int(start_frame)
        ef = meta_info["ef"] if end_frame is None else int(end_frame)
        fps = meta_info["fps"]
        w = meta_info["w"]
        h = meta_info["h"]
        orig_frame = meta_info["orig_frame"]

        if ef < sf:
            raise BridgeHttpError(400, f"Invalid frame range: {sf}..{ef}")

        os.makedirs(out_dir, exist_ok=True)

        job_id = f"render_{uuid.uuid4().hex[:10]}"
        cancel_event = threading.Event()
        total_frames = ef - sf + 1

        hint = None
        if (not async_mode) and total_frames > 48:
            hint = (
                "For renders over 48 frames, pass async=true and poll "
                "krita_render_status to avoid client timeouts."
            )

        job: Dict[str, Any] = {
            "jobId": job_id,
            "status": "queued",
            "phase": "queued",
            "outDir": out_dir,
            "prefix": prefix,
            "startFrame": sf,
            "endFrame": ef,
            "fps": fps,
            "totalFrames": total_frames,
            "framesRendered": 0,
            "framesSkipped": 0,
            "framesReady": 0,
            "currentFrame": None,
            "percent": 0.0,
            "startedAt": time.time(),
            "finishedAt": None,
            "firstFrame": None,
            "lastFrame": None,
            "pngPreserved": True,
            "mp4": {
                "requested": bool(export_mp4),
                "ok": False,
                "path": None,
                "error": None,
            },
            "gif": {
                "requested": bool(export_gif),
                "ok": False,
                "path": None,
                "error": None,
            },
            "error": None,
            "hint": hint,
        }

        entry: Dict[str, Any] = {
            "meta": job,
            "cancel_event": cancel_event,
            "thread": None,
            "proc": None,
        }

        with self._lock:
            self._jobs[job_id] = entry
            self._prune_locked()

        # ---- worker -------------------------------------------------------

        def _update(**kwargs: Any) -> None:
            with self._lock:
                job.update(kwargs)

        def _frame_path(f: int) -> str:
            return os.path.join(out_dir, "%s%04d.png" % (prefix, f))

        def _capture_frame(f: int) -> None:
            def _do() -> None:
                doc.setCurrentTime(f)
                doc.refreshProjection()
                doc.waitForDone()
                img = doc.projection(0, 0, w, h)
                if img is None:
                    raise RuntimeError(f"Failed to obtain projection for frame {f}")
                fp = _frame_path(f)
                ok = img.save(fp, "PNG")
                if not ok:
                    raise RuntimeError(f"Failed to save PNG frame {f} to {fp}")

            self._run_on_main(ctx, _do)

        def _restore_time() -> None:
            try:
                doc.setCurrentTime(orig_frame)
            except Exception:
                pass

        def _worker() -> None:
            try:
                # ---- Frame capture phase ---------------------------------
                if not encode_only:
                    with self._lock:
                        self._capturing_job_id = job_id
                    _update(status="running", phase="rendering_frames")
                    try:
                        for idx, f in enumerate(range(sf, ef + 1)):
                            if cancel_event.is_set():
                                break
                            fp = _frame_path(f)
                            if (
                                skip_existing_frames
                                and os.path.exists(fp)
                                and os.path.getsize(fp) > 0
                            ):
                                with self._lock:
                                    job["framesSkipped"] += 1
                                    job["framesReady"] += 1
                                    job["currentFrame"] = f
                                    if job["firstFrame"] is None:
                                        job["firstFrame"] = f
                                    job["lastFrame"] = f
                                    job["percent"] = round(
                                        (idx + 1) / total_frames * 100.0, 2
                                    )
                                continue

                            try:
                                _capture_frame(f)
                            except Exception as exc:
                                _update(error=f"Frame {f} capture failed: {exc}")
                                break

                            with self._lock:
                                job["framesRendered"] += 1
                                job["framesReady"] += 1
                                job["currentFrame"] = f
                                if job["firstFrame"] is None:
                                    job["firstFrame"] = f
                                job["lastFrame"] = f
                                job["percent"] = round(
                                    (idx + 1) / total_frames * 100.0, 2
                                )
                    finally:
                        try:
                            self._run_on_main(ctx, _restore_time)
                        except Exception:
                            pass
                        with self._lock:
                            if self._capturing_job_id == job_id:
                                self._capturing_job_id = None
                else:
                    # encode_only: scan existing frames
                    _update(status="running", phase="scanning_frames")
                    found = 0
                    first_f = None
                    last_f = None
                    for f in range(sf, ef + 1):
                        if cancel_event.is_set():
                            break
                        fp = _frame_path(f)
                        if os.path.exists(fp) and os.path.getsize(fp) > 0:
                            found += 1
                            if first_f is None:
                                first_f = f
                            last_f = f
                    with self._lock:
                        job["framesSkipped"] = found
                        job["framesReady"] = found
                        job["firstFrame"] = first_f
                        job["lastFrame"] = last_f
                        job["percent"] = 100.0 if found > 0 else 0.0
                    if found == 0:
                        _update(
                            error="No existing PNG frames found in outDir for encodeOnly"
                        )

                # ---- MP4 encoding phase ----------------------------------
                if (
                    not cancel_event.is_set()
                    and not job.get("error")
                    and export_mp4
                    and job["framesReady"] > 0
                ):
                    _update(phase="encoding_mp4")
                    mp4_path = export_mp4
                    try:
                        parent = os.path.dirname(os.path.abspath(mp4_path))
                        if parent:
                            os.makedirs(parent, exist_ok=True)
                    except Exception:
                        pass

                    input_pattern = os.path.join(out_dir, "%s%%04d.png" % prefix)
                    # ffmpeg's image2 demuxer with start_number handles gaps
                    # only if frames are contiguous; we use -start_number.
                    base_cmd = [
                        "ffmpeg",
                        "-y",
                        "-framerate",
                        str(fps),
                        "-start_number",
                        str(sf),
                        "-i",
                        input_pattern,
                        "-frames:v",
                        str(job["framesReady"]),
                    ]

                    codecs = ["libx264", "libopenh264", "mpeg4"]
                    last_err: Optional[str] = None
                    ok_mp4 = False
                    for codec in codecs:
                        if cancel_event.is_set():
                            break
                        cmd = list(base_cmd)
                        if codec == "libx264":
                            cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
                        elif codec == "libopenh264":
                            cmd += ["-c:v", "libopenh264", "-pix_fmt", "yuv420p"]
                        else:
                            cmd += ["-c:v", "mpeg4", "-q:v", "3"]
                        cmd += [mp4_path]

                        def _on_proc(p: subprocess.Popen) -> None:
                            with self._lock:
                                entry["proc"] = p

                        ok, err, was_cancelled = _run_cancellable_ffmpeg(
                            cmd, cancel_event, timeout_sec=300.0, on_proc=_on_proc
                        )
                        with self._lock:
                            entry["proc"] = None
                        if ok:
                            ok_mp4 = True
                            last_err = None
                            break
                        last_err = err
                        if was_cancelled:
                            break

                    with self._lock:
                        job["mp4"]["ok"] = ok_mp4
                        job["mp4"]["path"] = mp4_path if ok_mp4 else None
                        job["mp4"]["error"] = None if ok_mp4 else last_err

                # ---- GIF encoding phase ----------------------------------
                if (
                    not cancel_event.is_set()
                    and not job.get("error")
                    and export_gif
                    and job["framesReady"] > 0
                ):
                    _update(phase="encoding_gif")
                    gif_path = export_gif
                    try:
                        parent = os.path.dirname(os.path.abspath(gif_path))
                        if parent:
                            os.makedirs(parent, exist_ok=True)
                    except Exception:
                        pass

                    input_pattern = os.path.join(out_dir, "%s%%04d.png" % prefix)
                    scale_filter = ""
                    if gif_width and int(gif_width) > 0:
                        scale_filter = f"scale={int(gif_width)}:-1:flags=lanczos,"
                    filter_complex = (
                        f"[0:v]{scale_filter}split[s0][s1];"
                        "[s0]palettegen[p];"
                        "[s1][p]paletteuse"
                    )
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-framerate",
                        str(fps),
                        "-start_number",
                        str(sf),
                        "-i",
                        input_pattern,
                        "-frames:v",
                        str(job["framesReady"]),
                        "-filter_complex",
                        filter_complex,
                        gif_path,
                    ]

                    def _on_proc_gif(p: subprocess.Popen) -> None:
                        with self._lock:
                            entry["proc"] = p

                    ok, err, was_cancelled = _run_cancellable_ffmpeg(
                        cmd, cancel_event, timeout_sec=300.0, on_proc=_on_proc_gif
                    )
                    with self._lock:
                        entry["proc"] = None
                        job["gif"]["ok"] = ok
                        job["gif"]["path"] = gif_path if ok else None
                        job["gif"]["error"] = None if ok else err

            except Exception as exc:  # pragma: no cover - defensive
                _update(error=f"Render worker error: {exc}")
            finally:
                with self._lock:
                    if self._capturing_job_id == job_id:
                        self._capturing_job_id = None
                    status = compute_final_render_status(
                        cancel_event.is_set(),
                        job.get("error"),
                        job.get("framesReady", 0),
                        job.get("mp4") or {},
                        job.get("gif") or {},
                    )
                    job["status"] = status
                    job["phase"] = status
                    job["finishedAt"] = time.time()
                    if status == "completed":
                        job["percent"] = 100.0

        worker = threading.Thread(
            target=_worker, name=f"RenderJob-{job_id}", daemon=True
        )
        with self._lock:
            entry["thread"] = worker
        worker.start()

        if async_mode:
            snap = self._snapshot(job_id)
            return {"ok": True, "async": True, **snap}

        worker.join(timeout=110.0)
        if worker.is_alive():
            snap = self._snapshot(job_id)
            return {
                "ok": True,
                "async": False,
                "timedOutWaiting": True,
                "hint": (
                    "Render is still running in background; poll "
                    "krita_render_status(jobId) or cancel with "
                    "krita_render_cancel(jobId)."
                ),
                **snap,
            }

        snap = self._snapshot(job_id)
        result: Dict[str, Any] = {
            "ok": snap["status"] in ("completed", "partial"),
            **snap,
        }
        # Backward-compatible top-level fields.
        result["frameCount"] = snap["framesReady"]
        result["mp4Path"] = snap["mp4"]["path"]
        result["mp4Error"] = snap["mp4"]["error"]
        result["gifPath"] = snap["gif"]["path"]
        result["gifError"] = snap["gif"]["error"]
        return result

    def get_status(self, job_id: Optional[str] = None) -> Dict[str, Any]:
        if job_id:
            snap = self._snapshot(job_id)
            return {"ok": True, **snap}
        with self._lock:
            active = self._capturing_job_id
            jobs = [self._snapshot(jid) for jid in reversed(list(self._jobs.keys()))]
        return {
            "ok": True,
            "activeCaptureJobId": active,
            "jobs": jobs,
        }

    def cancel(self, job_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if job_id is None:
                if self._capturing_job_id is not None:
                    job_id = self._capturing_job_id
                else:
                    # Find most recent running job.
                    for jid in reversed(list(self._jobs.keys())):
                        meta = self._jobs[jid]["meta"]
                        if meta.get("status") in ("queued", "running"):
                            job_id = jid
                            break
            if job_id is None:
                raise BridgeHttpError(404, "No active render job to cancel")
            entry = self._jobs.get(job_id)
            if entry is None:
                raise BridgeHttpError(404, f"Render job not found: {job_id}")
            cancel_event: threading.Event = entry["cancel_event"]
            proc = entry.get("proc")
            thread = entry.get("thread")

        cancel_event.set()

        if proc is not None:
            try:
                if proc.poll() is None:
                    _terminate_proc(proc)
            except Exception:
                pass

        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

        snap = self._snapshot(job_id)
        return {"ok": True, "cancelRequested": True, **snap}