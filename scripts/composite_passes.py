#!/usr/bin/env python3
"""
composite_passes.py - Studio pass compositor (P4).

Rebuilds the final shot from krita_export_passes PNG sequences following the
studio reference 5-stage flow:
  1. Background plate (blurred BG_FAR + sharp BG_MID + FX_BACK multiply)
  2. Character reconstruction (CHAR_BASE + masked Multiply shadow + Screen rim)
  3. Background light wrap (blurred BG glow masked to a feathered inner edge)
  4. Hero merge + clip-first rim bloom + front FX
  5. Foreground DoF blur + film grain, delivery encode (H.264 CRF14 CFR)

Tricks used for straight-alpha passes in ffmpeg:
  * Multiply passes are composited over WHITE first (multiply-by-white is a
    no-op outside the silhouette, so transparent-black pixels never darken).
  * Screen passes are composited over BLACK first (screen-with-black = identity).
  * Light-wrap mask = blur(1 - baseAlpha) * baseAlpha * strength, applied via
    alphamerge + overlay; silhouette alpha restored with alphamerge afterwards.
  * Rim bloom is clipped to the base alpha BEFORE blurring (clip first, bloom
    second), so glow spills outward only.

Usage:
  python composite_passes.py --passes-dir 03_RENDERS --shot-id SC01_SH010 \
      --out shot.mp4 [--fps 24] [--audio vo.wav] [strength/blur params...]
"""
import argparse
import glob
import json
import os
import subprocess
import sys

# (pass name, folder, code) in input order
PASS_DEFS = [
    ("BG_FAR", "BG_FAR", "BGFAR"),
    ("BG_MID", "BG_MID", "BGMID"),
    ("FX_BACK", "FX_BACK", "FXBCK"),
    ("CHAR_BASE", "CHAR_A_BASE", "BASE"),
    ("CHAR_SHAD", "CHAR_A_SHAD", "SHAD"),
    ("CHAR_RIM", "CHAR_A_RIM", "RIM"),
    ("FX_FRONT", "FX_FRONT", "FXFRT"),
    ("FG_PROPS", "FG_PROPS", "FG"),
]
REQUIRED = ("BG_MID", "CHAR_BASE")

DEFAULT_CFG = {
    "fps": 24,
    "bg_far_blur": 8.0,       # gblur sigma (~16px gaussian)
    "fx_back_strength": 0.55,
    "shadow_strength": 0.55,
    "rim_strength": 0.85,
    "wrap_strength": 0.28,
    "wrap_bg_blur": 21.0,
    "wrap_edge_blur": 12.0,
    "bloom_blur": 18.0,
    "bloom_strength": 1.0,
    "fx_glow": True,
    "fg_blur": 17.0,
    "grain": 8,
}


def build_filter_graph(present, cfg=None, width=1920, height=1080, frames=48):
    """Build the ffmpeg filter graph for the given set of present passes.

    Returns {"inputs": [...], "filter": "...", "out_label": "vout"} where
    inputs describes each ffmpeg -i argument in order:
      {"kind": "seq", "pattern": ..., "pass": name}
      {"kind": "lavfi", "arg": "color=c=white:s=WxH:r=FPS:d=DUR", "name": "white"}
    Raises ValueError if a required pass is missing."""
    cfg = {**DEFAULT_CFG, **(cfg or {})}
    present = set(present)
    missing = [r for r in REQUIRED if r not in present]
    if missing:
        raise ValueError("required passes missing: %s" % ", ".join(missing))

    inputs = []
    idx = {}

    def add_seq(pass_name):
        idx[pass_name] = len(inputs)
        inputs.append({"kind": "seq", "pass": pass_name})

    for name, _folder, _code in PASS_DEFS:
        if name in present:
            add_seq(name)

    lavfi_cache = {}

    def lavfi(name):
        if name not in lavfi_cache:
            dur = max(0.1, frames / float(cfg["fps"]))
            lavfi_cache[name] = len(inputs)
            inputs.append({
                "kind": "lavfi", "name": name,
                "arg": "color=c=%s:s=%dx%d:r=%s:d=%.3f" % (name, width, height, cfg["fps"], dur),
            })
        return lavfi_cache[name]

    F = []

    def seg(s):
        F.append(s)

    # --- Stage 1: background plate + back FX
    if "BG_FAR" in present:
        seg("[%d]gblur=sigma=%s[bgfar]" % (idx["BG_FAR"], cfg["bg_far_blur"]))
        seg("[%d][bgfar]overlay=0:0[bg0]" % idx["BG_MID"])
    else:
        seg("[%d]null[bg0]" % idx["BG_MID"])
    if "FX_BACK" in present:
        seg("[%d][%d]overlay=0:0[fxbW]" % (idx["FX_BACK"], lavfi("white")))
        seg("[bg0][fxbW]blend=multiply:all_opacity=%s[bg]" % cfg["fx_back_strength"])
    else:
        seg("[bg0]null[bg]")

    # --- Stage 2: character reconstruction
    seg("[%d]null[c0]" % idx["CHAR_BASE"])
    cur = "c0"
    if "CHAR_SHAD" in present:
        seg("[%d][%d]overlay=0:0[shadW]" % (idx["CHAR_SHAD"], lavfi("white")))
        seg("[c0][shadW]blend=multiply:all_opacity=%s[c1]" % cfg["shadow_strength"])
        cur = "c1"
    if "CHAR_RIM" in present:
        seg("[%d][%d]overlay=0:0[rimB]" % (idx["CHAR_RIM"], lavfi("black")))
        seg("[%s][rimB]blend=screen:all_opacity=%s[char]" % (cur, cfg["rim_strength"]))
        cur = "char"
    else:
        seg("[%s]null[char]" % cur)

    # --- Stage 3: background light wrap
    if float(cfg["wrap_strength"]) > 0:
        seg("[bg]split[bgA][bgB]")
        seg("[bgA]gblur=sigma=%s,eq=brightness=-0.15:contrast=0.25[bgGlow0]" % cfg["wrap_bg_blur"])
        seg("[%d]split[baseA][baseB]" % idx["CHAR_BASE"])
        seg("[baseA]alphaextract[am1]")
        seg("[baseB]alphaextract[am2]")
        seg("[am2]lut=y='255-val',gblur=sigma=%s[invBlur]" % cfg["wrap_edge_blur"])
        seg("[invBlur][am2]blend=multiply[wm0]")
        seg("[wm0]lut=y='val*%s'[wrapMask]" % float(cfg["wrap_strength"]))
        seg("[bgGlow0][wrapMask]alphamerge[wrapLayer]")
        seg("[char][wrapLayer]overlay=0:0[charW]")
        seg("[charW][am1]alphamerge[charF]")
    else:
        seg("[char]null[charF]")

    # --- Stage 4: hero merge + rim bloom (clip first, bloom second) + front FX
    seg("[%s][charF]overlay=0:0[hero0]" % ("bgB" if float(cfg["wrap_strength"]) > 0 else "bg"))
    cur = "hero0"
    if "CHAR_RIM" in present:
        seg("[%d]split[rimA][rimB]" % idx["CHAR_RIM"])
        seg("[rimA]alphaextract[raM]")
        seg("[%d]alphaextract[baM]" % idx["CHAR_BASE"])
        seg("[raM][baM]blend=multiply[clipA]")
        seg("[clipA]lut=y='val*%s'[clipAs]" % float(cfg["bloom_strength"]))
        seg("[rimB][clipAs]alphamerge[rimClip]")
        seg("[rimClip]gblur=sigma=%s[bloom]" % cfg["bloom_blur"])
        seg("[hero0][bloom]overlay=0:0[hero]")
        cur = "hero"
    if "FX_FRONT" in present:
        if cfg.get("fx_glow", True):
            seg("[%d]split[fxS][fxG0]" % idx["FX_FRONT"])
            seg("[fxG0]gblur=sigma=3[fxGlow]")
            seg("[%s][fxGlow]overlay=0:0[fxT]" % cur)
            seg("[fxT][fxS]overlay=0:0[hero2]" % ())
            cur = "hero2"
        else:
            seg("[%s][%d]overlay=0:0[hero2]" % (cur, idx["FX_FRONT"]))
            cur = "hero2"

    # --- Stage 5: FG DoF (extend bounds via pad) + grain finish
    if "FG_PROPS" in present:
        seg("[%d]pad=iw+128:ih+128:64:64:black,gblur=sigma=%s,crop=iw-128:ih-128:64:64[fgB]"
            % (idx["FG_PROPS"], cfg["fg_blur"]))
        seg("[%s][fgB]overlay=0:0[fin0]" % cur)
        cur = "fin0"
    if int(cfg.get("grain", 0)) > 0:
        seg("[%s]noise=alls=%s:allf=t[vout]" % (cur, int(cfg["grain"])))
    else:
        seg("[%s]null[vout]" % cur)

    return {"inputs": inputs, "filter": ";".join(F), "out_label": "vout"}


def build_audio_graph(voice_idx=None, music_idx=None, duck_threshold=0.02, duck_ratio=4.0):
    """Sidechain-ducked music-under-voice segment (W5), or None.

    Returns filter_complex segment(s) ending in [aout] when both voice and
    music are present; the caller maps [aout] and encodes AAC. Voice-only /
    music-only keep the plain loudnorm map path in main()."""
    if voice_idx is None or music_idx is None:
        return None
    return (
        "[%d][%d]sidechaincompress=threshold=%s:ratio=%s:attack=200:release=1000[ducked];"
        "[ducked][%d]amix=inputs=2:weights='1 1':normalize=0,"
        "loudnorm=I=-16:TP=-1.5:LRA=11[aout]"
        % (music_idx, voice_idx, duck_threshold, duck_ratio, voice_idx)
    )


def find_pass_pattern(passes_dir, shot_id, folder, code):
    """Return the %04d sequence pattern for a pass, or None if absent."""
    d = os.path.join(passes_dir, folder)
    if not os.path.isdir(d):
        return None
    hits = sorted(glob.glob(os.path.join(d, "%s_%s_*.png" % (shot_id, code))))
    ext = "png"
    if not hits:
        hits = sorted(glob.glob(os.path.join(d, "%s_%s_*.exr" % (shot_id, code))))
        ext = "exr"
    if not hits:
        return None
    first = hits[0]
    # Replace trailing frame number with %04d
    base = first.rsplit("_", 1)[0]
    return os.path.join(d, base + "_%04d." + ext), len(hits)


def encoder_args(fmt="h264", crf=14):
    """Delivery encoder args for the composited master (W4/R4)."""
    fmt = str(fmt or "h264").lower()
    if fmt == "prores4444":
        return ["-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le",
                "-b:v", "220M", "-vendor", "apl0"]
    if fmt == "webm-alpha":
        return ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0",
                "-crf", str(min(63, int(crf) + 16))]
    return ["-c:v", "libx264", "-preset", "slow", "-crf", str(int(crf)), "-pix_fmt", "yuv420p"]


def seq_input_args(pattern, count, fps, total_frames):
    """ffmpeg input args for one pass sequence. Single-frame passes (static
    BG/Text stills) are looped for the shot duration; sequences pass through."""
    if count and int(count) <= 1:
        dur = max(0.1, total_frames / float(fps))
        return ["-loop", "1", "-framerate", str(fps), "-t", "%.3f" % dur, "-i", pattern]
    return ["-framerate", str(fps), "-start_number", "1", "-i", pattern]


def probe_size(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "json", path],
            capture_output=True, text=True, timeout=30)
        info = json.loads(out.stdout or "{}")
        st = (info.get("streams") or [{}])[0]
        return int(st["width"]), int(st["height"])
    except Exception:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Composite Krita studio passes into a finished shot.")
    ap.add_argument("--passes-dir", required=True)
    ap.add_argument("--shot-id", default="SC01_SH010")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--format", choices=["h264", "prores4444", "webm-alpha"], default="h264")
    ap.add_argument("--crf", type=int, default=14)
    ap.add_argument("--width", type=int, default=0)
    ap.add_argument("--height", type=int, default=0)
    ap.add_argument("--audio", default="")
    ap.add_argument("--music", default="")
    ap.add_argument("--duck-threshold", type=float, default=0.02)
    ap.add_argument("--duck-ratio", type=float, default=4.0)
    ap.add_argument("--bg-far-blur", type=float, default=DEFAULT_CFG["bg_far_blur"])
    ap.add_argument("--fx-back-strength", type=float, default=DEFAULT_CFG["fx_back_strength"])
    ap.add_argument("--shadow-strength", type=float, default=DEFAULT_CFG["shadow_strength"])
    ap.add_argument("--rim-strength", type=float, default=DEFAULT_CFG["rim_strength"])
    ap.add_argument("--wrap-strength", type=float, default=DEFAULT_CFG["wrap_strength"])
    ap.add_argument("--bloom-blur", type=float, default=DEFAULT_CFG["bloom_blur"])
    ap.add_argument("--fg-blur", type=float, default=DEFAULT_CFG["fg_blur"])
    ap.add_argument("--grain", type=int, default=DEFAULT_CFG["grain"])
    args = ap.parse_args(argv)

    present = []
    patterns = {}
    counts = {}
    frames = 0
    for name, folder, code in PASS_DEFS:
        found = find_pass_pattern(args.passes_dir, args.shot_id, folder, code)
        if found:
            patterns[name] = found[0]
            counts[name] = found[1]
            present.append(name)
            frames = max(frames, found[1])
    missing_req = [r for r in REQUIRED if r not in present]
    if missing_req:
        print("error: required passes missing: %s (looked in %s for %s_*)"
              % (", ".join(missing_req), args.passes_dir, args.shot_id), file=sys.stderr)
        return 2

    width, height = args.width, args.height
    if not width or not height:
        probe_src = patterns[present[0]]
        first_file = patterns[present[0]].replace("%04d", "0001")
        size = probe_size(first_file)
        if size:
            width, height = size
        else:
            width, height = 1920, 1080

    cfg = {
        "fps": args.fps, "bg_far_blur": args.bg_far_blur,
        "fx_back_strength": args.fx_back_strength,
        "shadow_strength": args.shadow_strength, "rim_strength": args.rim_strength,
        "wrap_strength": args.wrap_strength, "bloom_blur": args.bloom_blur,
        "fg_blur": args.fg_blur, "grain": args.grain,
    }
    graph = build_filter_graph(set(present), cfg, width=width, height=height, frames=frames)

    cmd = ["ffmpeg", "-y"]
    for inp in graph["inputs"]:
        if inp["kind"] == "seq":
            cmd += seq_input_args(patterns[inp["pass"]], counts.get(inp["pass"], 0), args.fps, frames)
        else:
            cmd += ["-f", "lavfi", "-i", inp["arg"]]
    audio_idx = None
    music_idx = None
    next_idx = len(graph["inputs"])
    if args.audio:
        audio_idx = next_idx
        next_idx += 1
        cmd += ["-i", args.audio]
    if args.music:
        music_idx = next_idx
        next_idx += 1
        cmd += ["-i", args.music]
    audio_graph = build_audio_graph(audio_idx, music_idx, args.duck_threshold, args.duck_ratio)
    filter_str = graph["filter"] + ((";" + audio_graph) if audio_graph else "")
    cmd += ["-filter_complex", filter_str, "-map", "[vout]"]
    if audio_graph:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "160k"]
    elif audio_idx is not None:
        cmd += ["-map", "%d:a" % audio_idx, "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k"]
    elif music_idx is not None:
        cmd += ["-map", "%d:a" % music_idx, "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k"]
    cmd += encoder_args(args.format, args.crf) + ["-fps_mode", "cfr", "-r", str(args.fps), args.out]

    print("composite:", " ".join(cmd))
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        print("error: ffmpeg composite failed (rc=%d)" % proc.returncode, file=sys.stderr)
        return proc.returncode
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
