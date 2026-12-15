/**
 * Example: 16-frame looping twilight mountain & glowing orb animation
 * Demonstrates batch frame drawing (krita_draw_frames_batch), Bezier paths,
 * sprite sheet export, and GIF + MP4 rendering.
 *
 * Run with Krita open and Krita MCP Bridge enabled:
 *   node examples/sunset-orb.mjs
 */

import path from "node:path";
import { fileURLToPath } from "node:url";

const BASE = (process.env.KRITA_BRIDGE_URL || "http://127.0.0.1:5678").replace(/\/+$/, "");
const OUT_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), "out", "sunset-orb");

async function post(endpoint, body) {
  const res = await fetch(`${BASE}${endpoint}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok || data.ok === false) {
    throw new Error(`${endpoint} failed (${res.status}): ${data.error || JSON.stringify(data)}`);
  }
  return data;
}

await post("/document/create", {
  name: "SunsetOrb_Demo",
  width: 960,
  height: 540,
  resolution: 100,
  bgColor: "#090D24",
});

await post("/draw/raster", {
  layerName: "Sky_BG",
  clear: true,
  commands: [
    {
      type: "linear_gradient",
      x1: 0, y1: 0, x2: 0, y2: 540,
      stops: [[0, "#090D24"], [0.55, "#1E1B4B"], [1, "#6D28D9"]],
    },
    {
      type: "path",
      ops: [
        ["M", 0, 540], ["L", 0, 390],
        ["Q", 180, 270, 420, 380],
        ["Q", 680, 240, 960, 365],
        ["L", 960, 540], ["Z"],
      ],
      fill: "#141133",
    },
    {
      type: "path",
      ops: [
        ["M", 0, 540], ["L", 0, 440],
        ["Q", 310, 340, 580, 430],
        ["Q", 800, 345, 960, 420],
        ["L", 960, 540], ["Z"],
      ],
      fill: "#0A081E",
    },
  ],
});

const FRAMES = 16;
await post("/animation/setup", {
  fps: 12,
  startFrame: 0,
  endFrame: FRAMES - 1,
  animatedLayers: ["Orb_Anim"],
});

const batch = [];
for (let f = 0; f < FRAMES; f++) {
  const t = (f / FRAMES) * Math.PI * 2;
  const cx = 480 + Math.cos(t) * 240;
  const cy = 200 + Math.sin(t * 2) * 55;
  const squash = 1 + Math.sin(t * 2) * 0.08;
  batch.push({
    frame: f,
    clear: true,
    commands: [
      {
        type: "radial_gradient",
        cx, cy, radius: 115,
        stops: [[0, "#FDE047CC"], [0.45, "#F59E0B55"], [1, "#F59E0B00"]],
      },
      { type: "save" },
      { type: "scale", sx: squash, sy: 1 / squash, cx, cy },
      {
        type: "ellipse",
        x: cx - 42, y: cy - 42, w: 84, h: 84,
        fill: "#FEF08A", stroke: "#F59E0B", strokeWidth: 3,
      },
      { type: "restore" },
    ],
  });
}

await post("/animation/draw_frames_batch", { layerName: "Orb_Anim", frames: batch });

const sheet = await post("/animation/spritesheet", {
  outPath: path.join(OUT_DIR, "sunset_orb_sheet.png"),
  columns: 4,
  frameWidth: 320,
  frameHeight: 180,
  metaJsonPath: path.join(OUT_DIR, "sunset_orb_sheet.json"),
});

const render = await post("/animation/render", {
  outDir: path.join(OUT_DIR, "frames"),
  prefix: "orb_",
  exportMp4: path.join(OUT_DIR, "sunset_orb.mp4"),
  exportGif: path.join(OUT_DIR, "sunset_orb.gif"),
  gifWidth: 640,
});

console.log("Sprite sheet:", sheet.outPath, `${sheet.sheetWidth}x${sheet.sheetHeight}`);
console.log("Rendered:", { mp4: render.mp4Path, gif: render.gifPath, frames: render.frameCount });
