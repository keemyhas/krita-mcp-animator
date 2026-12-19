#!/usr/bin/env python3
"""
manifest_to_edl.py - shot_manifest.json -> CMX3600 EDL (W7).

Consumes the manifest written by krita_ingest_storyboard and emits a
non-drop-frame CMX3600 EDL (one event per shot, record TC from cumulative
frame ranges) for interchange with DaVinci Resolve / Kdenlive / any CMX
reader. Pure stdlib; manifest_to_edl() is unit-tested.

Usage:
  python manifest_to_edl.py --manifest shot_manifest.json --out timeline.edl [--title SC01]
"""


def frames_to_tc(frame, fps):
    frame = max(0, int(frame))
    fps = max(1, int(fps))
    ff = frame % fps
    total_s = frame // fps
    ss = total_s % 60
    mm = (total_s // 60) % 60
    hh = total_s // 3600
    return "%02d:%02d:%02d:%02d" % (hh, mm, ss, ff)


def manifest_to_edl(manifest, title=None):
    """Convert an ingest shot_manifest dict to CMX3600 EDL text."""
    fps = int(manifest.get("fps", 24))
    scene = str(manifest.get("sceneId") or "SC01")
    lines = [
        "TITLE: %s" % (title or scene),
        "FCM: NON-DROP FRAME",
        "",
    ]
    for i, shot in enumerate(manifest.get("shots") or [], start=1):
        shot_id = str(shot.get("shotId") or ("SHOT%03d" % i))
        reel = shot_id[:8].ljust(8)
        rec_in = frames_to_tc(int(shot.get("startFrame", 0)), fps)
        rec_out = frames_to_tc(int(shot.get("endFrame", 0)), fps)
        src_in = "00:00:00:00"
        src_out = frames_to_tc(max(0, int(shot.get("frameCount", 1)) - 1), fps)
        lines.append("%03d  %s V     C        %s %s %s %s"
                     % (i, reel, src_in, src_out, rec_in, rec_out))
        lines.append("* FROM CLIP NAME: %s" % shot_id)
        dialogue = str(shot.get("dialogue") or "").strip()
        if dialogue:
            lines.append("* DIALOGUE: %s" % dialogue[:60])
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="shot_manifest.json -> CMX3600 EDL")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args(argv)

    import json
    with open(args.manifest, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    edl = manifest_to_edl(manifest, title=args.title or None)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(edl)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
