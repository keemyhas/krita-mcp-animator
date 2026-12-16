"""Safety, opt-in Python execution, checkpointing, and history helpers for the Krita 5 MCP bridge plugin."""

import ast
import contextlib
import hashlib
import io
import json
import math
import os
import secrets
import shutil
import threading
import time
import zipfile

try:
    from krita import Krita, InfoObject
except Exception:  # pragma: no cover - outside Krita
    Krita = None
    InfoObject = None

try:
    from PyQt5.QtCore import QPointF, QRectF, Qt
    from PyQt5.QtGui import QColor
except Exception:  # pragma: no cover - outside Krita
    QPointF = None
    QRectF = None
    Qt = None
    QColor = None


class BridgeHttpError(Exception):
    """HTTP-style error raised by bridge operations."""

    def __init__(self, status_code, message, details=None):
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = str(message)
        self.details = details


def is_python_enabled():
    """Return True only when Python execution is explicitly opted in."""
    return os.environ.get("KRITA_MCP_ENABLE_PYTHON", "").strip() == "1"


FORBIDDEN_MODULES = frozenset({
    "os", "sys", "subprocess", "socket", "http", "urllib", "ftplib", "ssl",
    "requests", "shutil", "pathlib", "ctypes", "importlib", "multiprocessing",
    "threading", "webbrowser", "tempfile", "glob", "builtins", "io", "pickle",
    "marshal", "signal", "pty", "fcntl", "winreg", "msvcrt", "code", "runpy",
    "inspect", "gc",
})

FORBIDDEN_CALLS = frozenset({
    "open", "exec", "eval", "compile", "__import__", "getattr", "setattr",
    "delattr", "globals", "locals", "vars", "breakpoint", "input", "memoryview",
    "type", "dir", "help",
})

FORBIDDEN_QT_NAMES = frozenset({
    "QProcess", "QProcessEnvironment", "QFile", "QSaveFile", "QTemporaryFile",
    "QDir", "QFileInfo", "QSettings", "QDesktopServices", "QNetworkAccessManager",
    "QTcpSocket", "QUdpSocket", "QLocalSocket", "QtCore", "QtGui", "QtWidgets",
})

SAFE_IMPORT_MODULES = frozenset({
    "math", "json", "re", "collections", "itertools", "functools", "random",
    "datetime",
})

WARNING_CALL_NAMES = frozenset({
    "saveAs", "exportImage", "openDocument", "remove", "close",
})


def validate_python_code(code):
    """Validate Python source against the bridge safety policy."""
    if not isinstance(code, str) or not code.strip():
        raise BridgeHttpError(400, "Python code must be a non-empty string")

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise BridgeHttpError(400, f"Python syntax error: {exc}")

    violations = []
    warnings = []
    node_count = 0

    for node in ast.walk(tree):
        node_count += 1

        if isinstance(node, ast.Import):
            for alias in node.names:
                top = (alias.name or "").split(".")[0]
                if top in FORBIDDEN_MODULES or top not in SAFE_IMPORT_MODULES:
                    violations.append(f"Import of module '{alias.name}' is not allowed")

        elif isinstance(node, ast.ImportFrom):
            top = (node.module or "").split(".")[0]
            if top in FORBIDDEN_MODULES or top not in SAFE_IMPORT_MODULES:
                violations.append(f"Import from module '{node.module}' is not allowed")

        elif isinstance(node, ast.Attribute):
            attr = node.attr or ""
            if attr.startswith("__") or attr.endswith("__"):
                violations.append(f"Access to dunder attribute '{attr}' is not allowed")
            elif attr in FORBIDDEN_QT_NAMES:
                violations.append(f"Access to forbidden Qt name '{attr}' is not allowed")

        elif isinstance(node, ast.Name):
            name = node.id or ""
            if name in FORBIDDEN_QT_NAMES:
                violations.append(f"Use of forbidden Qt name '{name}' is not allowed")
            elif name.startswith("__") and name.endswith("__"):
                violations.append(f"Use of dunder name '{name}' is not allowed")

        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_CALLS:
                violations.append(f"Call to forbidden function '{func.id}' is not allowed")
            if isinstance(func, ast.Attribute) and func.attr in WARNING_CALL_NAMES:
                warnings.append(f"Code calls '{func.attr}', which may modify documents or files")

    if violations:
        raise BridgeHttpError(
            403,
            "Python code rejected by safety policy",
            {"violations": violations},
        )

    return {"safe": True, "warnings": warnings, "astNodes": node_count}


class PythonExecutionGate:
    """Two-step approval gate for opt-in Python execution."""

    TTL_SECONDS = 300
    MAX_PENDING = 32

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = {}

    def _prune_expired_locked(self):
        now = time.time()
        expired = [tok for tok, entry in self._pending.items() if entry.get("expires_at", 0) < now]
        for tok in expired:
            self._pending.pop(tok, None)

    def execute(self, ctx, code, confirmed=False, approval_token=None, skip_checkpoint=False):
        if not is_python_enabled():
            raise BridgeHttpError(
                403,
                "krita_execute_python is disabled by default. Set KRITA_MCP_ENABLE_PYTHON=1 on both the MCP server and Krita to opt in, or use typed MCP tools.",
            )

        validation = validate_python_code(code)
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()

        with self._lock:
            self._prune_expired_locked()

            if not confirmed or not approval_token:
                while len(self._pending) >= self.MAX_PENDING:
                    oldest = min(self._pending.items(), key=lambda kv: kv[1].get("expires_at", 0))[0]
                    self._pending.pop(oldest, None)
                token = secrets.token_hex(16)
                self._pending[token] = {
                    "sha256": code_hash,
                    "expires_at": time.time() + self.TTL_SECONDS,
                }
                return {
                    "ok": True,
                    "status": "preview_required",
                    "code": code,
                    "sha256": code_hash,
                    "approvalToken": token,
                    "expiresInSeconds": self.TTL_SECONDS,
                    "warnings": validation["warnings"],
                    "message": "Review the code above and re-call krita_execute_python with confirmed=true and this approvalToken to execute.",
                }

            entry = self._pending.pop(approval_token, None)

        if not entry or entry.get("expires_at", 0) < time.time() or entry.get("sha256") != code_hash:
            raise BridgeHttpError(
                403,
                "Invalid, expired, or code-mismatched approvalToken. Request a fresh preview first.",
            )

        app = ctx["get_app"]()
        doc = ctx["get_active_doc"]()

        auto_cp = None
        if doc is not None:
            auto_cp = ctx["maybe_auto_checkpoint"](
                doc, "python_execute", force=True, skip=skip_checkpoint
            )

        safe_builtins = {
            "len": len,
            "range": range,
            "min": min,
            "max": max,
            "sum": sum,
            "abs": abs,
            "round": round,
            "int": int,
            "float": float,
            "str": str,
            "bool": bool,
            "list": list,
            "dict": dict,
            "set": set,
            "tuple": tuple,
            "enumerate": enumerate,
            "zip": zip,
            "sorted": sorted,
            "reversed": reversed,
            "any": any,
            "all": all,
            "map": map,
            "filter": filter,
            "isinstance": isinstance,
            "print": print,
            "Exception": Exception,
            "ValueError": ValueError,
            "RuntimeError": RuntimeError,
            "KeyError": KeyError,
            "IndexError": IndexError,
        }

        g = {
            "__builtins__": safe_builtins,
            "math": math,
            "Krita": ctx.get("Krita"),
            "app": app,
            "doc": doc,
        }

        if QColor is not None:
            g["QColor"] = QColor
        if QPointF is not None:
            g["QPointF"] = QPointF
        if QRectF is not None:
            g["QRectF"] = QRectF
        if Qt is not None:
            g["Qt"] = Qt

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exec(compile(code, "<krita_mcp_python>", "exec"), g)

        result = g.get("result")
        try:
            json.dumps(result)
        except Exception:
            result = repr(result)

        if doc is not None:
            try:
                doc.refreshProjection()
                doc.waitForDone()
            except Exception:
                pass

        return {
            "ok": True,
            "status": "executed",
            "stdout": buf.getvalue(),
            "result": result,
            "autoCheckpoint": auto_cp,
        }


def default_checkpoint_root():
    """Return the default checkpoint directory."""
    env_dir = os.environ.get("KRITA_MCP_CHECKPOINT_DIR")
    if env_dir:
        return os.path.abspath(env_dir)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "krita-mcp", "checkpoints")
    return os.path.join(os.path.expanduser("~"), ".krita-mcp", "checkpoints")


def is_valid_kra_zip(file_path):
    """Return True if file_path is a non-empty zip containing maindoc.xml."""
    try:
        if not file_path or not os.path.exists(file_path):
            return False
        if os.path.getsize(file_path) <= 0:
            return False
        if not zipfile.is_zipfile(file_path):
            return False
        with zipfile.ZipFile(file_path, "r") as zf:
            return "maindoc.xml" in zf.namelist()
    except Exception:
        return False


def make_doc_slug(doc_name, file_path=""):
    """Build a filesystem-safe slug for a document."""
    raw = os.path.basename(file_path) if file_path else (doc_name or "untitled")
    cleaned = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in raw)
    cleaned = cleaned.strip("_") or "untitled"
    if file_path:
        norm = os.path.normcase(os.path.abspath(file_path))
        suffix = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:8]
    else:
        suffix = "unsaved"
    return f"{cleaned}_{suffix}"


def _count_layers_recursive(node):
    if node is None:
        return 0
    count = 1
    try:
        children = node.childNodes()
    except Exception:
        children = []
    for child in children or []:
        count += _count_layers_recursive(child)
    return count


class CheckpointManager:
    """Manage .kra checkpoints for documents."""

    def __init__(self, root_dir=None, max_checkpoints=None, auto_cooldown_sec=None):
        self.root_dir = os.path.abspath(root_dir) if root_dir else default_checkpoint_root()

        if max_checkpoints is None:
            env_max = os.environ.get("KRITA_MCP_MAX_CHECKPOINTS")
            try:
                max_checkpoints = int(env_max) if env_max else 20
            except Exception:
                max_checkpoints = 20
        self.max_checkpoints = max(1, int(max_checkpoints))

        if auto_cooldown_sec is None:
            env_cd = os.environ.get("KRITA_MCP_AUTO_CHECKPOINT_COOLDOWN")
            try:
                auto_cooldown_sec = float(env_cd) if env_cd else 30.0
            except Exception:
                auto_cooldown_sec = 30.0
        self.auto_cooldown_sec = float(auto_cooldown_sec)

        self._last_auto_ts = {}
        self._lock = threading.Lock()

    def _doc_dir(self, slug):
        return os.path.join(self.root_dir, slug)

    def manifest_path(self, slug):
        return os.path.join(self._doc_dir(slug), "manifest.json")

    def _load_manifest(self, slug):
        path = self.manifest_path(slug)
        if not os.path.exists(path):
            return {"nextSeq": 1, "checkpoints": []}
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return {"nextSeq": 1, "checkpoints": []}
            data.setdefault("nextSeq", 1)
            data.setdefault("checkpoints", [])
            return data
        except Exception:
            return {"nextSeq": 1, "checkpoints": []}

    def _save_manifest(self, slug, data):
        doc_dir = self._doc_dir(slug)
        os.makedirs(doc_dir, exist_ok=True)
        path = self.manifest_path(slug)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)

    def _slug_for_doc(self, doc):
        name = ""
        file_path = ""
        try:
            name = doc.name() or ""
        except Exception:
            name = ""
        try:
            file_path = doc.fileName() or ""
        except Exception:
            file_path = ""
        return make_doc_slug(name or "untitled", file_path)

    def _write_checkpoint_file(self, ctx, doc, cp_path):
        """Write a valid .kra to cp_path using non-disruptive strategies."""
        os.makedirs(os.path.dirname(cp_path), exist_ok=True)

        # Strategy 1: exportImage under batchmode guard
        try:
            info = InfoObject() if InfoObject is not None else None
            guard = ctx.get("batchmode_guard")
            if guard is not None:
                with guard(doc):
                    doc.exportImage(cp_path, info)
            else:
                doc.exportImage(cp_path, info)
            if is_valid_kra_zip(cp_path):
                return True
        except Exception:
            pass

        # Strategy 2: clone + saveAs
        clone = None
        try:
            clone = doc.clone()
            try:
                clone.setBatchmode(True)
            except Exception:
                pass
            clone.saveAs(cp_path)
            if is_valid_kra_zip(cp_path):
                return True
        except Exception:
            pass
        finally:
            if clone is not None:
                try:
                    clone.close()
                except Exception:
                    pass

        # Cleanup partial file
        try:
            if os.path.exists(cp_path):
                os.remove(cp_path)
        except Exception:
            pass
        return False

    def save(self, ctx, label="manual", auto=False):
        doc = ctx["get_doc"]()
        if doc is None:
            raise BridgeHttpError(400, "No active document to checkpoint")

        slug = self._slug_for_doc(doc)
        doc_dir = self._doc_dir(slug)
        os.makedirs(doc_dir, exist_ok=True)

        with self._lock:
            manifest = self._load_manifest(slug)
            seq = int(manifest.get("nextSeq", 1))
            manifest["nextSeq"] = seq + 1

            cp_id = f"cp_{seq:04d}"
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            safe_label = "".join(
                ch if (ch.isalnum() or ch in "_-") else "_" for ch in (label or "manual")
            ).strip("_") or "manual"
            filename = f"{cp_id}_{timestamp}_{safe_label}.kra"
            cp_path = os.path.join(doc_dir, filename)

            if not self._write_checkpoint_file(ctx, doc, cp_path):
                raise BridgeHttpError(500, f"Failed to write valid .kra checkpoint at {cp_path}")

            layer_count = 0
            try:
                layer_count = _count_layers_recursive(doc.rootNode())
            except Exception:
                layer_count = 0

            current_frame = None
            try:
                current_frame = doc.currentTime()
            except Exception:
                current_frame = None

            try:
                size_bytes = os.path.getsize(cp_path)
            except Exception:
                size_bytes = 0

            try:
                original_path = doc.fileName() or None
            except Exception:
                original_path = None

            entry = {
                "id": cp_id,
                "label": label,
                "auto": bool(auto),
                "path": cp_path,
                "createdAt": time.time(),
                "timestamp": timestamp,
                "sizeBytes": size_bytes,
                "layerCount": layer_count,
                "currentFrame": current_frame,
                "originalFilePath": original_path,
            }

            manifest["checkpoints"].append(entry)

            # Prune oldest beyond max_checkpoints
            while len(manifest["checkpoints"]) > self.max_checkpoints:
                old = manifest["checkpoints"].pop(0)
                old_path = old.get("path")
                if old_path:
                    try:
                        if os.path.exists(old_path):
                            os.remove(old_path)
                    except Exception:
                        pass

            self._save_manifest(slug, manifest)
            self._last_auto_ts[slug] = time.time()

            return {
                "ok": True,
                "checkpoint": entry,
                "totalCheckpoints": len(manifest["checkpoints"]),
            }

    def maybe_auto_checkpoint(self, ctx, doc, operation, force=False, skip=False):
        if skip or doc is None:
            return None

        slug = self._slug_for_doc(doc)
        now = time.time()
        if not force:
            last = self._last_auto_ts.get(slug, 0.0)
            if (now - last) < self.auto_cooldown_sec:
                return None

        res = self.save(ctx, label=f"auto_{operation}", auto=True)
        cp = res["checkpoint"]
        return {"id": cp["id"], "path": cp["path"], "label": cp["label"]}

    def list(self, ctx):
        doc = ctx["get_doc"]()
        if doc is None:
            return {
                "ok": True,
                "checkpointDir": self.root_dir,
                "count": 0,
                "checkpoints": [],
            }
        slug = self._slug_for_doc(doc)
        manifest = self._load_manifest(slug)
        entries = []
        for entry in manifest.get("checkpoints", []):
            e = dict(entry)
            e["exists"] = os.path.exists(e.get("path", ""))
            entries.append(e)
        return {
            "ok": True,
            "checkpointDir": self._doc_dir(slug),
            "count": len(entries),
            "checkpoints": entries,
        }

    def count_for_doc(self, doc):
        if doc is None:
            return 0
        slug = self._slug_for_doc(doc)
        manifest = self._load_manifest(slug)
        return len(manifest.get("checkpoints", []))

    def restore(self, ctx, checkpoint_id, restore_to_path=None, close_current=False):
        app = ctx["get_app"]()
        doc = ctx["get_doc"]()
        if doc is None:
            raise BridgeHttpError(400, "No active document to restore")

        slug = self._slug_for_doc(doc)
        manifest = self._load_manifest(slug)
        checkpoints = manifest.get("checkpoints", [])

        entry = None
        if checkpoint_id == "latest":
            for candidate in reversed(checkpoints):
                if os.path.exists(candidate.get("path", "")):
                    entry = candidate
                    break
        else:
            for candidate in checkpoints:
                if candidate.get("id") == checkpoint_id:
                    entry = candidate
                    break

        if entry is None:
            raise BridgeHttpError(404, f"Checkpoint not found: {checkpoint_id}")

        cp_path = entry.get("path", "")
        if not is_valid_kra_zip(cp_path):
            raise BridgeHttpError(400, f"Checkpoint file is missing or corrupted: {cp_path}")

        pre_restore = self.save(ctx, label="pre_restore", auto=True)

        target_open_path = cp_path
        if restore_to_path:
            parent = os.path.dirname(os.path.abspath(restore_to_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.copy2(cp_path, restore_to_path)
            target_open_path = restore_to_path

        new_doc = app.openDocument(target_open_path)
        if new_doc is None:
            raise BridgeHttpError(500, f"Krita failed to open restored document: {target_open_path}")

        try:
            ctx["ensure_window"](new_doc)
        except Exception:
            pass
        try:
            new_doc.refreshProjection()
            new_doc.waitForDone()
        except Exception:
            pass

        if close_current and doc is not None:
            try:
                doc.close()
            except Exception:
                pass

        warning = None
        if not restore_to_path:
            warning = (
                "Opened checkpoint copy directly without overwriting the original file. "
                "Export or saveAs to your working path when ready."
            )

        return {
            "ok": True,
            "action": "restore",
            "restoredId": entry["id"],
            "openedPath": target_open_path,
            "originalFilePath": entry.get("originalFilePath"),
            "preRestoreCheckpoint": pre_restore["checkpoint"],
            "warning": warning,
        }

    def prune(self, ctx, keep_last=5):
        doc = ctx["get_doc"]()
        if doc is None:
            return {"ok": True, "action": "prune", "removedCount": 0, "remainingCount": 0}

        slug = self._slug_for_doc(doc)
        keep = max(0, int(keep_last))

        with self._lock:
            manifest = self._load_manifest(slug)
            checkpoints = manifest.get("checkpoints", [])
            if keep == 0:
                to_remove = checkpoints
                remaining = []
            elif len(checkpoints) > keep:
                to_remove = checkpoints[:-keep]
                remaining = checkpoints[-keep:]
            else:
                to_remove = []
                remaining = checkpoints

            removed = 0
            for entry in to_remove:
                path = entry.get("path")
                if path:
                    try:
                        if os.path.exists(path):
                            os.remove(path)
                        removed += 1
                    except Exception:
                        pass

            manifest["checkpoints"] = remaining
            self._save_manifest(slug, manifest)

            return {
                "ok": True,
                "action": "prune",
                "removedCount": removed,
                "remainingCount": len(remaining),
            }


def history_action(ctx, action, steps=1):
    """Perform undo/redo/status on the active document."""
    if action not in ("undo", "redo", "status"):
        raise BridgeHttpError(400, f"Invalid history action: {action}")

    try:
        steps = int(steps)
    except Exception:
        steps = 1
    steps = max(1, min(20, steps))

    app = ctx["get_app"]()
    doc = ctx["get_doc"]()

    undo_act = None
    redo_act = None
    try:
        undo_act = app.action("edit_undo")
    except Exception:
        undo_act = None
    try:
        redo_act = app.action("edit_redo")
    except Exception:
        redo_act = None

    note = (
        "Krita's Python pixelData edits may not always create undo entries; "
        "use krita_checkpoint for guaranteed rollback."
    )

    if action == "status":
        return {
            "ok": True,
            "action": "status",
            "canUndo": bool(undo_act and undo_act.isEnabled()),
            "canRedo": bool(redo_act and redo_act.isEnabled()),
            "note": note,
        }

    act = undo_act if action == "undo" else redo_act
    executed = 0
    for _ in range(steps):
        if act is None or not act.isEnabled():
            break
        try:
            act.trigger()
        except Exception:
            break
        executed += 1
        if doc is not None:
            try:
                doc.refreshProjection()
                doc.waitForDone()
            except Exception:
                pass

    return {
        "ok": True,
        "action": action,
        "stepsRequested": steps,
        "stepsExecuted": executed,
        "canUndo": bool(undo_act and undo_act.isEnabled()),
        "canRedo": bool(redo_act and redo_act.isEnabled()),
        "note": note,
    }