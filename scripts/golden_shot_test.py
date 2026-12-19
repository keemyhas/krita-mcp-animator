#!/usr/bin/env python3
"""
golden_shot_test.py - End-to-end golden-shot regression harness (R1).

Exercises the whole live stack against a running Krita bridge + CLI:
  bridge health -> create doc -> animation setup -> batch-draw 24 frames
  -> export .kra -> headless CLI sequence render -> frame count/size probe.
Requires: Krita running with the MCP bridge plugin enabled, system python
with PIL. Run: python scripts/golden_shot_test.py [--krita-exe PATH] [--keep]
NOTE: the CLI render step blocks while a GUI Krita instance holds the
profile lock (verified live) - run headless renders with the GUI closed.
Exit 0 + "GOLDEN_PASS" on success.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

BRIDGE = "http://127.0.0.1:5678"


def post(path, payload, timeout=600):
    req = urllib.request.Request(BRIDGE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def get(path, timeout=30):
    with urllib.request.urlopen(BRIDGE + path, timeout=timeout) as r:
        return json.loads(r.read().decode())


def find_krita_exe(explicit=""):
    if explicit and os.path.isfile(explicit):
        return explicit
    cands = [shutil.which("krita"),
             r"C:\Program Files\Krita (x64)\bin\krita.exe",
             r"C:\Program Files\Krita (x86)\bin\krita.exe",
             r"C:\Program Files\Krita\bin\krita.exe",
             "/usr/bin/krita", "/usr/local/bin/krita"]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    hits = sorted(glob.glob(r"C:\Program Files\Krita*\bin\krita.exe"))
    return hits[-1] if hits else ""


def _cli_render_and_probe(args, kra, tmp, min_frames=20, expected_size=(640, 640)):
    exe = find_krita_exe(args.krita_exe)
    if not exe:
        print("GOLDEN_FAIL krita executable not found (pass --krita-exe)")
        return 1
    out_dir = os.path.join(tmp, "frames")
    os.makedirs(out_dir, exist_ok=True)
    template = os.path.join(out_dir, "frame_.png")
    proc = subprocess.run([exe, "--export-sequence", "--export-filename", template, kra],
                          capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        print(f"GOLDEN_FAIL cli render rc={proc.returncode}")
        print((proc.stderr or proc.stdout or "")[-800:])
        return 1
    pngs = sorted(glob.glob(os.path.join(out_dir, "*.png")))
    if len(pngs) < min_frames:
        print(f"GOLDEN_FAIL expected >={min_frames} frames, got {len(pngs)}: {pngs[:3]}")
        return 1
    if expected_size:
        from PIL import Image
        with Image.open(pngs[len(pngs) // 2]) as im:
            if im.size != expected_size:
                print(f"GOLDEN_FAIL frame size {im.size} != {expected_size}")
                return 1
        print(f"GOLDEN_PASS frames={len(pngs)} size={expected_size} kra={kra}")
    else:
        print(f"GOLDEN_PASS frames={len(pngs)} kra={kra}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Golden-shot E2E regression (bridge + headless CLI).")
    ap.add_argument("--krita-exe", default="")
    ap.add_argument("--keep", action="store_true", help="keep temp artifacts")
    ap.add_argument("--kra-path", default="",
                    help="skip bridge steps; CLI-render this existing .kra (run with GUI Krita CLOSED)")
    ap.add_argument("--expected-frames", type=int, default=24)
    args = ap.parse_args(argv)

    if args.kra_path:
        if not os.path.isfile(args.kra_path):
            print(f"GOLDEN_FAIL kra not found: {args.kra_path}")
            return 1
        tmp = tempfile.mkdtemp(prefix="krita_golden_")
        try:
            return _cli_render_and_probe(args, args.kra_path, tmp,
                                         min_frames=max(1, int(args.expected_frames * 0.8)),
                                         expected_size=None)
        finally:
            if args.keep:
                print("artifacts kept at", tmp)
            else:
                shutil.rmtree(tmp, ignore_errors=True)

    try:
        health = get("/health", timeout=10)
    except Exception as e:
        print(f"GOLDEN_FAIL bridge unreachable ({e}); start Krita with the MCP bridge plugin enabled")
        return 2
    print("bridge:", health.get("kritaVersion"))

    tmp = tempfile.mkdtemp(prefix="krita_golden_")
    try:
        post("/document/create", {"name": "golden_shot", "width": 640, "height": 640,
                                  "resolution": 72, "bgColor": "#FFFFFF"}, timeout=120)
        post("/animation/setup", {"fps": 24, "startFrame": 0, "endFrame": 23,
                                  "animatedLayers": ["Ball"], "skipCheckpoint": True}, timeout=120)
        frames = []
        for f in range(24):
            cx = 80 + f * 20
            cy = 120 + f * 14
            frames.append({"frame": f, "clear": True, "commands": [
                {"type": "ellipse", "x": cx - 40, "y": cy - 40, "w": 80, "h": 80, "fill": "#E53935"},
            ]})
        for i in range(0, 24, 8):
            post("/animation/draw_frames_batch",
                 {"layerName": "Ball", "skipCheckpoint": True, "frames": frames[i:i + 8]}, timeout=300)
        kra = os.path.join(tmp, "golden.kra")
        post("/document/export", {"path": kra, "format": "kra"}, timeout=300)
        if not os.path.isfile(kra):
            print("GOLDEN_FAIL kra export missing")
            return 1

        return _cli_render_and_probe(args, kra, tmp)
    finally:
        if args.keep:
            print("artifacts kept at", tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
