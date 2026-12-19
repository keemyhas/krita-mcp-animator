#!/usr/bin/env python3
"""
review_page.py - Static HTML review page from studio manifests (R-remaining #6).

Reads shot_manifest.json (krita_ingest_storyboard) plus per-shot
03_RENDERS/pass_manifest.json files (krita_export_passes) and emits a
self-contained approvals page: storyboard panel, timecode range, dialogue,
declared cadences, and pass-export status per shot. Open the HTML in any
browser - no Krita required. Panel images are referenced by relative path.

Usage:
  python review_page.py --manifest shot_manifest.json --out review.html \
      [--project-root C:\\path\\to\\project]
"""
import argparse
import html
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from manifest_to_edl import frames_to_tc  # noqa: E402


def load_pass_status(project_root, shots):
    """{shotId: {"status":..., "passes":[{name,status,filesWritten}]} or None}"""
    status = {}
    for shot in shots:
        sid = str(shot.get("shotId") or "")
        path = os.path.join(str(project_root), "02_SHOTS", sid, "03_RENDERS", "pass_manifest.json")
        entry = None
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                entry = {
                    "status": data.get("status"),
                    "passes": [
                        {"name": p.get("name"), "status": p.get("status"),
                         "filesWritten": p.get("filesWritten", 0)}
                        for p in (data.get("results") or [])
                    ],
                }
            except Exception:
                entry = None
        status[sid] = entry
    return status


def build_review_html(manifest, pass_status, out_html):
    """Render the approvals page HTML string for a shot manifest."""
    fps = int(manifest.get("fps", 24))
    scene = str(manifest.get("sceneId") or "SC01")
    out_dir = os.path.dirname(os.path.abspath(out_html))

    def rel(p):
        if not p:
            return ""
        try:
            return os.path.relpath(str(p), out_dir).replace(os.sep, "/")
        except Exception:
            return str(p).replace(os.sep, "/")

    cards = []
    for shot in manifest.get("shots") or []:
        sid = str(shot.get("shotId") or "")
        panel = shot.get("panelFile")
        if panel and os.path.isfile(str(panel)):
            img_html = '<img src="%s" alt="%s">' % (html.escape(rel(panel), quote=True), html.escape(sid))
        else:
            img_html = '<div class="no-panel">no panel image</div>'
        cad = shot.get("cadence") or {}
        chips = "".join(
            '<span class="chip">%s: %ss</span>' % (html.escape(str(k)), html.escape(str(v)))
            for k, v in cad.items()
        ) or '<span class="chip">cadence: 2s</span>'
        entry = (pass_status or {}).get(sid)
        if entry:
            badges = "".join(
                '<span class="badge %s">%s</span>' % (
                    "ok" if p.get("status") == "completed" else "bad",
                    html.escape("%s %s (%s)" % (p.get("name"), p.get("status"), p.get("filesWritten", 0))))
                for p in entry.get("passes") or []
            ) or '<span class="badge pending">no passes</span>'
            overall = html.escape(str(entry.get("status") or "?"))
        else:
            badges = '<span class="badge pending">no pass export yet</span>'
            overall = "not exported"
        tc_in = frames_to_tc(int(shot.get("startFrame", 0)), fps)
        tc_out = frames_to_tc(int(shot.get("endFrame", 0)), fps)
        cards.append(
            '<article class="card">%s'
            '<div class="meta"><h3>%s</h3>'
            '<div class="tc">%s - %s &middot; %.1fs</div>'
            '<div class="chips">%s</div>'
            '<p class="dialogue">%s</p>'
            '<div class="passes"><span class="overall">%s</span> %s</div>'
            "</div></article>" % (
                img_html, html.escape(sid), tc_in, tc_out,
                float(shot.get("durationSec", 0) or 0), chips,
                html.escape(str(shot.get("dialogue") or "")), overall, badges,
            )
        )

    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<title>Review - %s</title><style>"
        "body{margin:0;font-family:system-ui,Arial,sans-serif;background:#14100d;color:#f5eedd}"
        "header{padding:20px 28px}h1{margin:0;font-size:22px}"
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:18px;padding:0 28px 28px}"
        ".card{background:#221a14;border:1px solid #4a3423;border-radius:10px;overflow:hidden}"
        ".card img{width:100%%;display:block}.no-panel{aspect-ratio:4/5;display:grid;place-items:center;color:#998}"
        ".meta{padding:12px 14px}h3{margin:0 0 4px;font-size:16px}.tc{color:#c9a86a;font-size:13px}"
        ".chips{margin:8px 0}.chip{display:inline-block;background:#3a2a1c;border-radius:999px;"
        "padding:2px 10px;margin-right:6px;font-size:12px}"
        ".dialogue{font-size:13px;color:#e8dcc4;min-height:36px}"
        ".badge{display:inline-block;border-radius:6px;padding:2px 8px;margin:2px 4px 2px 0;font-size:11px}"
        ".badge.ok{background:#1d4028;color:#9fe8b4}.badge.bad{background:#4a1d1d;color:#ffb4b4}"
        ".badge.pending{background:#333;color:#bbb}.overall{font-size:11px;color:#c9a86a;text-transform:uppercase}"
        "</style></head><body>"
        "<header><h1>Review - %s</h1></header><main class=\"grid\">%s</main></body></html>"
        % (html.escape(scene), html.escape(scene), "".join(cards))
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build static HTML review page from studio manifests.")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--project-root", default="")
    args = ap.parse_args(argv)

    with open(args.manifest, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    project_root = args.project_root
    if not project_root:
        # ingest writes manifest into <project>/ingest/ by convention
        parent = os.path.dirname(os.path.abspath(args.manifest))
        project_root = os.path.dirname(parent) if os.path.basename(parent) == "ingest" else parent
    status = load_pass_status(project_root, manifest.get("shots") or [])
    html_text = build_review_html(manifest, status, args.out)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html_text)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
