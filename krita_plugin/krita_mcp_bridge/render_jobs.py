"""Render job management for the Krita 5 MCP bridge plugin.

This module is designed to be safely importable and unit-testable outside of
Krita.  It avoids any top-level imports of ``krita`` or ``PyQt5`` and defers
all Qt/Krita interaction to callables supplied via the ``ctx`` dictionary.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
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
    audit: Optional[Dict[str, Any]] = None,
) -> str:
    """Compute the final status string for a render job.

    Rules:
      * cancelled -> "cancelled"
      * fatal error or no frames -> "failed"
      * frame audit found missing frames -> "partial"
      * requested but failed mp4/gif -> "partial"
      * otherwise -> "completed"
    """
    if cancelled:
        return "cancelled"
    if fatal_error or frames_ready <= 0:
        return "failed"
    if audit is not None and int(audit.get("missingCount", 0) or 0) > 0:
        return "partial"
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


def audit_frame_sequence(expected_frames, present_frames, frame_hashes=None):
    """Pure frame-completeness audit (S4 locked render).

    Returns missing frames (capped list) and the count of consecutive
    identical frames (intentional holds / on-twos show up here; duplicates
    are reported, never fail the audit — only missing frames do)."""
    expected = [int(f) for f in (expected_frames or [])]
    present = set(int(f) for f in (present_frames or []))
    hashes = frame_hashes or {}
    missing = [f for f in expected if f not in present]
    duplicates = 0
    for prev_f, cur_f in zip(expected, expected[1:]):
        if prev_f in present and cur_f in present:
            ph, ch = hashes.get(prev_f), hashes.get(cur_f)
            if ph is not None and ch is not None and ph == ch:
                duplicates += 1
    return {
        "expected": len(expected),
        "captured": len([f for f in expected if f in present]),
        "missingCount": len(missing),
        "missing": missing[:100],
        "duplicateFrames": duplicates,
        "passed": len(missing) == 0,
    }


_PIPE_CODEC_CACHE: Optional[str] = None


def select_pipe_codec(ffmpeg="ffmpeg"):
    """Pick a pipe encoder the local ffmpeg actually has (cached).

    Krita bundles a minimal ffmpeg without libx264 on some installs, so the
    raw pipe must fall back libx264 -> libopenh264 -> mpeg4 (same ladder as
    the classic PNG encode path) instead of failing mid-render."""
    global _PIPE_CODEC_CACHE
    if _PIPE_CODEC_CACHE is not None:
        return _PIPE_CODEC_CACHE
    codec = "mpeg4"
    try:
        out = subprocess.run([ffmpeg, "-encoders"], capture_output=True, text=True, timeout=15)
        text = out.stdout or ""
        if "libx264" in text:
            codec = "libx264"
        elif "libopenh264" in text:
            codec = "libopenh264"
    except Exception:
        pass
    _PIPE_CODEC_CACHE = codec
    return codec


def build_mp4_pipe_cmd(width, height, fps, out_path, crf=14, preset="slow", codec="libx264"):
    """ffmpeg command streaming raw RGBA frames from stdin (no PNG files)."""
    if codec == "libx264":
        codec_args = ["-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf))]
    elif codec == "libopenh264":
        codec_args = ["-c:v", "libopenh264", "-b:v", "12M"]
    else:
        codec_args = ["-c:v", "mpeg4", "-q:v", "3"]
    return [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pixel_format", "rgba",
        "-video_size", "%dx%d" % (int(width), int(height)),
        "-framerate", str(fps), "-i", "pipe:0",
        "-vf", "format=yuv420p",
        *codec_args,
        "-pix_fmt", "yuv420p", "-fps_mode", "cfr", "-r", str(fps),
        str(out_path),
    ]


def _hash_bytes(data):
    return hashlib.sha256(data).hexdigest()[:16]


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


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
        reference_manifests: Optional[List[Any]] = None,
        require_reference_gate: bool = False,
        min_ink_f1: Optional[float] = None,
        min_iou: Optional[float] = None,
        lock_fps: bool = False,
        expected_fps: float = 24.0,
        stream_pipe: bool = False,
        keep_png_frames: bool = False,
        allow_frame_gaps: bool = False,
        mp4_crf: int = 14,
        mp4_preset: str = "slow",
        crop_x: int = 0,
        crop_y: int = 0,
        crop_w: Optional[int] = None,
        crop_h: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not out_dir or not isinstance(out_dir, str):
            raise BridgeHttpError(400, "Missing 'outDir'")

        # Locked 1:1 reference gate (S1): enforced before any capture.
        reference_gate_summary = None
        if require_reference_gate and not reference_manifests:
            raise BridgeHttpError(
                422, "Locked render requires referenceManifests (asset manifest.json with passing QA)"
            )
        if reference_manifests:
            try:
                from .visual_qa import evaluate_reference_gate
            except ImportError:  # pragma: no cover - direct module import
                from visual_qa import evaluate_reference_gate  # type: ignore
            specs = []
            for item in reference_manifests:
                if isinstance(item, dict):
                    spec = dict(item)
                else:
                    spec = {"path": item}
                if min_ink_f1 is not None:
                    spec.setdefault("minInkF1", float(min_ink_f1))
                if min_iou is not None:
                    spec.setdefault("minIoU", float(min_iou))
                specs.append(spec)
            reference_gate_summary = evaluate_reference_gate(specs)
            if not reference_gate_summary["passed"]:
                details = []
                for res in reference_gate_summary["results"]:
                    if not res["passed"]:
                        details.append("%s: %s" % (res["path"], "; ".join(res["failures"])))
                raise BridgeHttpError(422, "Reference gate failed: " + " | ".join(details))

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

        # Locked frame rate (S4): studio renders must match expectedFps exactly.
        effective_fps = float(expected_fps or 24.0)
        if lock_fps and abs(float(fps) - effective_fps) > 0.01:
            raise BridgeHttpError(
                422,
                "Locked frame rate requires %.3g fps, document is %.3g fps "
                "(set the timeline to %g fps or pass lockFrameRate:false)"
                % (effective_fps, float(fps), effective_fps),
            )
        if lock_fps:
            fps = effective_fps

        w = meta_info["w"]
        h = meta_info["h"]
        orig_frame = meta_info["orig_frame"]

        # P5 delivery crop (overscan): capture only the delivery rectangle
        # from the larger shot canvas; pipe/PNG both use cropped dimensions.
        _cx = max(0, int(crop_x or 0))
        _cy = max(0, int(crop_y or 0))
        cap_w = int(crop_w) if crop_w else w - _cx
        cap_h = int(crop_h) if crop_h else h - _cy
        if _cx + cap_w > w or _cy + cap_h > h or cap_w < 16 or cap_h < 16:
            raise BridgeHttpError(
                400, "Invalid cropRect x=%s y=%s w=%s h=%s for %dx%d canvas"
                % (_cx, _cy, cap_w, cap_h, w, h))

        if ef < sf:
            raise BridgeHttpError(400, f"Invalid frame range: {sf}..{ef}")

        os.makedirs(out_dir, exist_ok=True)

        job_id = f"render_{uuid.uuid4().hex[:10]}"
        cancel_event = threading.Event()
        total_frames = ef - sf + 1

        # Raw-pipe streaming (S4): Krita frames -> ffmpeg stdin, no PNG files.
        # Disabled for GIF (palettegen needs a file sequence), encodeOnly,
        # resume (skipExisting), and explicit keepPngFrames requests.
        stream_effective = bool(
            stream_pipe and export_mp4 and not export_gif
            and not encode_only and not skip_existing_frames and not keep_png_frames
        )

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
            # S1/S4 locked-render metadata
            "referenceGate": reference_gate_summary,
            "lockedFps": bool(lock_fps),
            "streamPipe": stream_effective,
            "mp4Crf": int(mp4_crf),
            "mp4Preset": str(mp4_preset),
            "allowFrameGaps": bool(allow_frame_gaps),
            "audit": None,
            "width": cap_w,
            "height": cap_h,
            "cropRect": ({"x": _cx, "y": _cy, "width": cap_w, "height": cap_h}
                         if (crop_w or crop_h) else None),
        }
        if stream_effective:
            job["pngPreserved"] = False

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
                if (crop_w or crop_h) and hasattr(img, "copy"):
                    try:
                        img = img.copy(_cx, _cy, cap_w, cap_h)
                    except Exception:
                        pass
                fp = _frame_path(f)
                ok = img.save(fp, "PNG")
                if not ok:
                    raise RuntimeError(f"Failed to save PNG frame {f} to {fp}")

            self._run_on_main(ctx, _do)

        def _capture_frame_raw(f: int) -> bytes:
            """Capture frame f as raw RGBA8888 bytes for the ffmpeg pipe."""
            holder: Dict[str, Any] = {}

            def _do_raw() -> None:
                doc.setCurrentTime(f)
                doc.refreshProjection()
                doc.waitForDone()
                img = doc.projection(0, 0, w, h)
                if img is None:
                    raise RuntimeError(f"Failed to obtain projection for frame {f}")
                rgba = img.convertToFormat(img.Format_RGBA8888) if hasattr(img, "convertToFormat") else img
                if (crop_w or crop_h) and hasattr(rgba, "copy"):
                    try:
                        rgba = rgba.copy(_cx, _cy, cap_w, cap_h)
                    except Exception:
                        pass
                ptr = rgba.constBits() if hasattr(rgba, "constBits") else rgba.bits()
                ptr.setsize(rgba.byteCount())
                holder["raw"] = bytes(ptr)

            self._run_on_main(ctx, _do_raw)
            raw = holder.get("raw")
            if raw is None:
                raise RuntimeError(f"Raw capture produced no frame {f}")
            return raw

        def _restore_time() -> None:
            try:
                doc.setCurrentTime(orig_frame)
            except Exception:
                pass

        def _worker() -> None:
            try:
                # ---- Frame capture phase ---------------------------------
                frame_hashes: Dict[int, str] = {}
                present_frames = set()
                pipe_proc = None
                pipe_err_file = None
                pipe_mp4_done = False
                if not encode_only:
                    with self._lock:
                        self._capturing_job_id = job_id
                    _update(status="running", phase="rendering_frames")
                    if stream_effective and export_mp4:
                        try:
                            _parent = os.path.dirname(os.path.abspath(export_mp4))
                            if _parent:
                                os.makedirs(_parent, exist_ok=True)
                            pipe_err_file = tempfile.TemporaryFile(mode="w+b")
                            pipe_proc = subprocess.Popen(
                                build_mp4_pipe_cmd(
                                    cap_w, cap_h, fps, export_mp4,
                                    crf=mp4_crf, preset=mp4_preset, codec=select_pipe_codec(),
                                ),
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=pipe_err_file,
                            )
                            with self._lock:
                                entry["proc"] = pipe_proc
                        except Exception as exc:
                            pipe_proc = None
                            _update(error="Stream pipe failed to start: %s; re-run with streamPipe:false for PNG mode" % exc)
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
                                try:
                                    frame_hashes[f] = _hash_file(fp)
                                except Exception:
                                    pass
                                present_frames.add(f)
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

                            if pipe_proc is not None:
                                try:
                                    raw = _capture_frame_raw(f)
                                    pipe_proc.stdin.write(raw)
                                    pipe_proc.stdin.flush()
                                except Exception as exc:
                                    try:
                                        if pipe_proc.stdin:
                                            pipe_proc.stdin.close()
                                    except Exception:
                                        pass
                                    try:
                                        _terminate_proc(pipe_proc)
                                    except Exception:
                                        pass
                                    with self._lock:
                                        entry["proc"] = None
                                    pipe_proc = None
                                    try:
                                        if export_mp4 and os.path.exists(export_mp4):
                                            os.remove(export_mp4)
                                    except Exception:
                                        pass
                                    _update(error="Stream pipe failed at frame %d: %s; re-run with streamPipe:false for PNG mode" % (f, exc))
                                    break
                                frame_hashes[f] = _hash_bytes(raw)
                                present_frames.add(f)
                            else:
                                try:
                                    _capture_frame(f)
                                except Exception as exc:
                                    _update(error=f"Frame {f} capture failed: {exc}")
                                    break
                                try:
                                    frame_hashes[f] = _hash_file(fp)
                                except Exception:
                                    pass
                                present_frames.add(f)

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
                        if pipe_proc is not None:
                            _pipe_rc = None
                            try:
                                try:
                                    if pipe_proc.stdin:
                                        pipe_proc.stdin.close()
                                except Exception:
                                    pass
                                _pipe_start = time.time()
                                while pipe_proc.poll() is None:
                                    if cancel_event.is_set() or (time.time() - _pipe_start) > 300.0:
                                        _terminate_proc(pipe_proc)
                                        break
                                    time.sleep(0.15)
                                _pipe_rc = pipe_proc.poll()
                            except Exception:
                                _pipe_rc = None
                            _pipe_err = ""
                            try:
                                if pipe_err_file is not None:
                                    pipe_err_file.flush()
                                    pipe_err_file.seek(0)
                                    _pipe_err = pipe_err_file.read().decode("utf-8", "replace")[-600:]
                            except Exception:
                                pass
                            try:
                                if pipe_err_file is not None:
                                    pipe_err_file.close()
                            except Exception:
                                pass
                            pipe_mp4_done = (_pipe_rc == 0 and not cancel_event.is_set())
                            with self._lock:
                                entry["proc"] = None
                                job["mp4"] = {
                                    "requested": True,
                                    "ok": bool(pipe_mp4_done),
                                    "path": export_mp4 if pipe_mp4_done else None,
                                    "error": None if pipe_mp4_done else (_pipe_err or "Stream pipe encode failed (rc=%s)" % _pipe_rc),
                                }
                            if not pipe_mp4_done:
                                try:
                                    if export_mp4 and os.path.exists(export_mp4):
                                        os.remove(export_mp4)
                                except Exception:
                                    pass
                                if not cancel_event.is_set() and not job.get("error"):
                                    _update(error="Stream pipe encode failed (rc=%s): %s" % (_pipe_rc, _pipe_err))
                            pipe_proc = None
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
                            present_frames.add(f)
                            try:
                                frame_hashes[f] = _hash_file(fp)
                            except Exception:
                                pass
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

                audit_result = audit_frame_sequence(range(sf, ef + 1), present_frames, frame_hashes)
                _update(audit=audit_result)
                _audit_ok = bool(audit_result["passed"] or allow_frame_gaps)

                # ---- MP4 encoding phase ----------------------------------
                if (
                    not cancel_event.is_set()
                    and not job.get("error")
                    and export_mp4
                    and job["framesReady"] > 0
                    and not pipe_mp4_done
                    and _audit_ok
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
                            cmd += [
                                "-c:v", "libx264", "-preset", str(mp4_preset),
                                "-crf", str(int(mp4_crf)), "-pix_fmt", "yuv420p",
                                "-fps_mode", "cfr", "-r", str(fps),
                            ]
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

                if (
                    not cancel_event.is_set()
                    and not job.get("error")
                    and export_mp4
                    and not pipe_mp4_done
                    and job["framesReady"] > 0
                    and not _audit_ok
                ):
                    with self._lock:
                        job["mp4"]["error"] = (
                            "Skipped encode: frame audit failed (missing %d of %d); "
                            "pass allowFrameGaps:true to encode anyway"
                            % (audit_result["missingCount"], audit_result["expected"])
                        )

                # ---- GIF encoding phase ----------------------------------
                if (
                    not cancel_event.is_set()
                    and not job.get("error")
                    and export_gif
                    and job["framesReady"] > 0
                    and _audit_ok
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
                        audit=job.get("audit"),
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