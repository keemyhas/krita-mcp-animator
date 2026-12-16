#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REFS_DIR = path.join(__dirname, "skills", "krita-mcp-animator", "references");
const BRIDGE_URL = (process.env.KRITA_BRIDGE_URL || "http://127.0.0.1:5678").replace(/\/+$/, "");
const PROTOCOL_VERSION = "2024-11-05";
const SERVER_INFO = { name: "krita-mcp-animator", version: "1.5.2" };
const FETCH_TIMEOUT_MS = 125_000;
const PYTHON_ENABLED = String(process.env.KRITA_MCP_ENABLE_PYTHON || "").trim() === "1";

// One-command CLI setup mode: `npx -y github:keemyhas/krita-mcp-animator --setup`
const cliArgs = process.argv.slice(2);
if (cliArgs.includes("--setup") || cliArgs.includes("--install") || cliArgs.includes("--check")) {
  const { runSetup } = await import("./setup.mjs");
  await runSetup(cliArgs);
  process.exit(0);
}

const RESOURCES = [
  {
    uri: "krita://reference/game-asset-pipeline",
    name: "Krita Game Asset & Sprite Pipeline",
    description: "4-stage pipeline (Concept -> Block at 2x -> Refine -> Polish), 3 blocking techniques, 3 lighting essentials, brush/fill settings, and QA tricks.",
    mimeType: "text/markdown",
    file: "game-asset-pipeline.md",
  },
  {
    uri: "krita://reference/layers-masks-filters",
    name: "Krita Layers, Blending Modes, Masks & Filters",
    description: "Blending modes, Inherit Alpha clipping groups, Transparency Masks + Levels, Color Adjustment Curves, Gradient Map, and Cross-Channel Curves ('Blend If').",
    mimeType: "text/markdown",
    file: "layers-masks-filters.md",
  },
  {
    uri: "krita://reference/composition-symmetry-tiling",
    name: "Krita Composition, Grids, Symmetry & Wrap-Around Tiling",
    description: "Grids, guides, snapping, comic strip panel framing, symmetry/multibrush/snowflake modes, and wrap-around seamless tiling.",
    mimeType: "text/markdown",
    file: "composition-symmetry-tiling.md",
  },
  {
    uri: "krita://reference/animation-and-vectors",
    name: "Krita 2D Pose-to-Pose Animation, Transforms & Vectors",
    description: "Traditional pose-to-pose animation, onion skinning, timeline navigation, Free/Perspective/Warp/Cage/Liquify transforms, and vector layers.",
    mimeType: "text/markdown",
    file: "animation-and-vectors.md",
  },
  {
    uri: "krita://reference/studio-animation-rigging",
    name: "Studio 2D Cutout Rigging, Lip-Sync, Parallax & Satsuei Compositing",
    description: "Parent-child cutout rigs, 2-bone analytic IK, Verlet cloth/hair physics, volume-preserving squash & stretch, Preston Blair/Rhubarb 9-viseme WAV lip-sync, 2.5D multi-plane parallax camera, sakuga impact frames, and 7 studio Satsuei look presets.",
    mimeType: "text/markdown",
    file: "studio-animation-rigging.md",
  },
  {
    uri: "krita://reference/sakuga-action-pipeline",
    name: "Sakuga 2D Action & Elemental FX Production Pipeline",
    description: "6-stage painterly lineless 2D sakuga fight pipeline: short impact-locked cuts, overscanned Z-depth plates, hybrid extreme-pose slot swaps + 2-bone IK + Verlet cape physics, 24fps elemental FX (lava_wave, water_whip, combustion_ring, fireball_barrage, speed_lines), multi-plane camera shake/impact flashes, and ffmpeg motion-blur mastering.",
    mimeType: "text/markdown",
    file: "sakuga-action-pipeline.md",
  },
  {
    uri: "krita://reference/animation-director",
    name: "Animation Art Direction, Storyboarding & Scene Staging",
    description: "5-stage director pre-production pipeline (beat sheet, thumbnail storyboards, audio-first X-sheet timing, color scripting, value hierarchy), 180-degree rule, eye trace across cuts, simulated lens psychology (24/35/50/85mm), and structured Krita MCP shot manifests.",
    mimeType: "text/markdown",
    file: "animation-director.md",
  },
  {
    uri: "krita://reference/style-painter-turnarounds",
    name: "Stroke-for-Stroke Style Painting & Multi-Angle Character Turnarounds",
    description: "Mandatory Reference-to-1:1-Krita decomposition (krita_trace_reference_layers for given or generated references, zoomed krita_compare_reference with inkEdgeF1 >= 0.90), tapered calligraphic ink (tapered_path), and 4-view character body turnaround sheets (Front, 3/4 Angular, Side, Back) with 10-line horizontal proportion grids and articulated RGBA parts extraction.",
    mimeType: "text/markdown",
    file: "style-painter-turnarounds.md",
  },
];

function log(...args) {
  try {
    process.stderr.write(`[krita-mcp] ${args.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join(" ")}\n`);
  } catch {
    // ignore
  }
}

function unreachableMessage() {
  return (
    `Krita MCP bridge is not reachable at ${BRIDGE_URL}. ` +
    `Please launch Krita and ensure the 'Krita MCP Bridge' plugin is enabled under ` +
    `Settings -> Configure Krita -> Python Plugin Manager (then restart Krita).`
  );
}

function textContent(text) {
  return { type: "text", text: String(text) };
}

function errorResult(text) {
  return { content: [textContent(text)], isError: true };
}

function okResult(text) {
  return { content: [textContent(text)] };
}

function stringifyResult(data) {
  if (typeof data === "string") return data;
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
}

async function bridgeRequest(method, path, body) {
  const url = `${BRIDGE_URL}${path}`;
  const init = {
    method,
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
  };
  if (body !== undefined && method !== "GET") {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetch(url, init);
  } catch (err) {
    const code = err?.cause?.code || err?.code || "";
    const name = err?.name || "";
    if (
      code === "ECONNREFUSED" ||
      code === "ENOTFOUND" ||
      code === "EHOSTUNREACH" ||
      code === "ECONNRESET" ||
      name === "TimeoutError" ||
      name === "AbortError" ||
      /fetch failed/i.test(String(err?.message || ""))
    ) {
      if (name === "TimeoutError" || name === "AbortError") {
        return { ok: false, error: `Request to Krita MCP bridge at ${BRIDGE_URL} timed out after ${FETCH_TIMEOUT_MS}ms.` };
      }
      return { ok: false, error: unreachableMessage() };
    }
    return { ok: false, error: `Failed to contact Krita MCP bridge at ${BRIDGE_URL}: ${err?.message || String(err)}` };
  }

  const raw = await res.text().catch(() => "");
  let parsed = null;
  if (raw) {
    try {
      parsed = JSON.parse(raw);
    } catch {
      parsed = null;
    }
  }

  if (!res.ok) {
    const detail =
      (parsed && (parsed.error || parsed.message)) ||
      (raw && raw.slice(0, 2000)) ||
      `HTTP ${res.status} ${res.statusText}`;
    return { ok: false, error: `Krita bridge error (HTTP ${res.status}): ${typeof detail === "string" ? detail : stringifyResult(detail)}` };
  }

  if (parsed === null) {
    return { ok: true, data: raw };
  }
  return { ok: true, data: parsed };
}

function unwrapBridgeData(r) {
  if (!r || !r.data || typeof r.data !== "object") return {};
  return r.data.data && typeof r.data.data === "object" ? r.data.data : r.data;
}

function getActiveTools() {
  return PYTHON_ENABLED ? TOOLS : TOOLS.filter((t) => t.name !== "krita_execute_python");
}

const TOOLS = [
  {
    name: "krita_health",
    description:
      "Check whether the Krita MCP bridge plugin is running and responsive. Returns bridge status and basic Krita info. Use this first to verify connectivity.",
    inputSchema: {
      type: "object",
      properties: {},
      additionalProperties: false,
    },
  },
  {
    name: "krita_get_scene",
    description:
      "Get the current Krita scene/document state: active document name, dimensions, resolution, color space, and the full layer tree (names, types, visibility, opacity, blending modes).",
    inputSchema: {
      type: "object",
      properties: {},
      additionalProperties: false,
    },
  },
  {
    name: "krita_create_document",
    description:
      "Create a new Krita document with the given name, pixel dimensions, resolution (DPI), and optional background color.",
    inputSchema: {
      type: "object",
      properties: {
        name: { type: "string", description: "Document name." },
        width: { type: "integer", minimum: 1, description: "Canvas width in pixels." },
        height: { type: "integer", minimum: 1, description: "Canvas height in pixels." },
        resolution: { type: "number", minimum: 1, description: "Resolution in DPI (e.g. 300)." },
        bgColor: {
          type: "string",
          description: "Optional background color as hex (e.g. '#ffffff') or CSS color name.",
        },
      },
      required: ["width", "height"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_open_document",
    description: "Open an existing image/document file from disk in Krita by absolute path.",
    inputSchema: {
      type: "object",
      properties: {
        path: { type: "string", description: "Absolute path to the file to open." },
      },
      required: ["path"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_export_scene",
    description:
      "Export the current document to a file on disk. Supports formats such as png, jpg, jpeg, webp, tif, tiff, bmp, psd, kra.",
    inputSchema: {
      type: "object",
      properties: {
        path: { type: "string", description: "Absolute output file path." },
        format: {
          type: "string",
          description: "Output format/extension, e.g. 'png', 'jpg', 'webp', 'kra'.",
        },
      },
      required: ["path"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_checkpoint",
    description:
      "Save, list, restore, or prune versioned .kra project checkpoints stored in a centralized user folder (non-disruptive; never alters the active document's file path or overwrites original files on restore unless restoreToPath is explicitly provided).",
    inputSchema: {
      type: "object",
      properties: {
        action: {
          type: "string",
          enum: ["save", "list", "restore", "prune"],
          description: "Checkpoint operation to perform.",
        },
        label: { type: "string", description: "Short descriptive label when action='save' (e.g. 'before_inking')." },
        checkpointId: {
          type: "string",
          description: "Checkpoint ID to restore (e.g. 'cp_0003' or 'latest') when action='restore'.",
        },
        restoreToPath: {
          type: "string",
          description: "Optional file path to copy the checkpoint to before opening (otherwise opens checkpoint copy non-destructively).",
        },
        closeCurrent: {
          type: "boolean",
          description: "If true, close the previous active document tab after restoring (default false).",
        },
        keepLast: {
          type: "integer",
          minimum: 0,
          description: "Number of most recent checkpoints to keep when action='prune' (default 5).",
        },
      },
      required: ["action"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_history",
    description:
      "Perform undo/redo or inspect undo/redo availability via Krita's edit_undo/edit_redo actions. Note: direct pixelData writes may not always push to Krita's undo stack, so use krita_checkpoint for guaranteed rollback.",
    inputSchema: {
      type: "object",
      properties: {
        action: {
          type: "string",
          enum: ["undo", "redo", "status"],
          description: "History action to execute.",
        },
        steps: {
          type: "integer",
          minimum: 1,
          maximum: 20,
          description: "Number of undo/redo steps (default 1, max 20).",
        },
      },
      required: ["action"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_validate_project",
    description:
      "Post-edit validation loop: checks that the active document is healthy, optional saved .kra archive is valid (and optionally headlessly re-openable via testReopen), expected layers/keyframes exist (and are non-empty), and exported files exist and decode cleanly.",
    inputSchema: {
      type: "object",
      properties: {
        kraPath: { type: "string", description: "Optional saved .kra file path to verify ZIP/maindoc.xml integrity." },
        testReopen: {
          type: "boolean",
          description: "If true with kraPath, headlessly open and close the .kra in Krita to confirm it parses without disturbing the active view.",
        },
        expectedLayers: {
          type: "array",
          description: "Layer names or specs: string or { name, type?, visible?, nonEmpty? }.",
          items: { anyOf: [{ type: "string" }, { type: "object", additionalProperties: true }] },
        },
        expectedFrames: {
          type: "array",
          description: "Keyframe checks: { layerName, frames: number[], nonEmpty?: boolean }.",
          items: { type: "object", additionalProperties: true },
        },
        expectedFiles: {
          type: "array",
          description: "Exported file checks: path string or { path, minBytes?, checkImageDecode? }.",
          items: { anyOf: [{ type: "string" }, { type: "object", additionalProperties: true }] },
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_capture_canvas",
    description:
      "Capture a PNG snapshot of the full canvas, a cropped region (with optional zoom and nearest/smooth scaling), a single layer, or a specific animation frame, and return it inline as an image for visual inspection.",
    inputSchema: {
      type: "object",
      properties: {
        maxWidth: {
          type: "integer",
          minimum: 1,
          description: "Optional maximum width in pixels for the captured image (aspect ratio preserved; default 1024).",
        },
        outPath: {
          type: "string",
          description: "Optional absolute path where the PNG snapshot should be written.",
        },
        region: {
          type: "object",
          description: "Optional crop rectangle in canvas pixels: { x, y, width, height }.",
          properties: {
            x: { type: "integer" },
            y: { type: "integer" },
            width: { type: "integer", minimum: 1 },
            height: { type: "integer", minimum: 1 },
          },
          required: ["x", "y", "width", "height"],
          additionalProperties: false,
        },
        zoom: {
          type: "number",
          minimum: 0.25,
          maximum: 8,
          description: "Optional zoom multiplier applied to the captured region (0.25..8.0).",
        },
        scaling: {
          type: "string",
          enum: ["smooth", "nearest"],
          description: "Resampling mode: 'smooth' (default) or 'nearest' for crisp pixel/line-art inspection.",
        },
        layerName: {
          type: "string",
          description: "Optional single layer name to capture instead of full canvas projection.",
        },
        frame: {
          type: "integer",
          minimum: 0,
          description: "Optional animation frame number to capture (restores original playhead afterward).",
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_compare_canvas",
    description:
      "Before-and-after visual verification: save a baseline snapshot (action='snapshot_before'), then after edits call action='compare' to get exact pixel diff metrics (changedPixels, changedPercent, diffBoundingBox) plus a labeled Before | After | Diff inline PNG.",
    inputSchema: {
      type: "object",
      properties: {
        action: {
          type: "string",
          enum: ["snapshot_before", "compare", "clear"],
          description: "Comparison action to perform.",
        },
        tag: { type: "string", description: "Snapshot tag name (default 'default'; use '*' with clear to clear all)." },
        region: {
          type: "object",
          description: "Optional crop region { x, y, width, height } in canvas pixels.",
          properties: {
            x: { type: "integer" },
            y: { type: "integer" },
            width: { type: "integer", minimum: 1 },
            height: { type: "integer", minimum: 1 },
          },
          required: ["x", "y", "width", "height"],
          additionalProperties: false,
        },
        layerName: { type: "string", description: "Optional isolated layer name." },
        frame: { type: "integer", minimum: 0, description: "Optional animation frame number." },
        includeDiff: { type: "boolean", description: "Include 3rd Diff highlight panel on compare (default true)." },
        maxWidth: { type: "integer", minimum: 128, description: "Max composite width in pixels (default 1280)." },
        outPath: { type: "string", description: "Optional absolute path to save the comparison PNG." },
        threshold: { type: "integer", minimum: 0, maximum: 255, description: "Per-channel diff sensitivity threshold (default 4)." },
      },
      required: ["action"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_manage_layer",
    description:
      "Manage layers in the active document: create, delete, update, set_active, duplicate, merge_down, create_clipping_group, or reorder (top, bottom, up, down, above, below, and group reparenting). Destructive/structural actions auto-checkpoint unless skipCheckpoint=true.",
    inputSchema: {
      type: "object",
      properties: {
        action: {
          type: "string",
          enum: ["create", "delete", "update", "set_active", "duplicate", "merge_down", "create_clipping_group", "reorder"],
          description: "Layer operation to perform.",
        },
        name: { type: "string", description: "Target layer name (or name for new layer)." },
        layerType: {
          type: "string",
          description: "Layer type when creating: 'paintlayer' (default), 'grouplayer', 'vectorlayer', 'filllayer'.",
        },
        parentName: { type: "string", description: "Optional parent group layer name when creating or reordering (use '__root__' for top-level root)." },
        newName: { type: "string", description: "New name for update/duplicate, or group name for create_clipping_group." },
        position: {
          type: "string",
          enum: ["top", "bottom", "up", "down", "above", "below"],
          description: "Target stack position when action='reorder'.",
        },
        targetLayerName: {
          type: "string",
          description: "Sibling reference layer name when action='reorder' with position='above' or 'below'.",
        },
        allowKeyframeLoss: {
          type: "boolean",
          description: "Explicit confirmation flag if moving an animated layer across parent groups.",
        },
        visible: { type: "boolean", description: "Visibility flag." },
        opacity: { type: "number", minimum: 0, maximum: 255, description: "Opacity (0-255)." },
        blendingMode: {
          type: "string",
          description: "Blending mode (e.g. 'normal', 'multiply', 'screen', 'overlay', 'color_dodge', 'color', 'greater').",
        },
        inheritAlpha: { type: "boolean", description: "Enable/disable Inherit Alpha clipping on the layer/group." },
        alphaLock: { type: "boolean", description: "Enable/disable Preserve Alpha (Alpha Lock) on the layer." },
        colorLabel: { type: "integer", minimum: 0, maximum: 8, description: "Krita layer color tag index (0=none, 1-8=colors)." },
        clipLayerName: { type: "string", description: "Name for the clipped paint layer created by create_clipping_group." },
        clipBlendingMode: { type: "string", description: "Optional blending mode for the clipped child layer (e.g. 'multiply')." },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["action"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_transform_layer",
    description:
      "Transform existing paint layer pixels safely with explicit typed arguments: translate, scale, rotate, flipX/flipY around a pivot, on the current frame, a specific frame, or all_keyframes. Auto-checkpoints before transforming.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target paint layer name." },
        translateX: { type: "number", description: "Horizontal offset in pixels (default 0)." },
        translateY: { type: "number", description: "Vertical offset in pixels (default 0)." },
        scaleX: { type: "number", description: "Horizontal scale factor (default 1.0, must be non-zero)." },
        scaleY: { type: "number", description: "Vertical scale factor (default 1.0, must be non-zero)." },
        rotate: { type: "number", description: "Clockwise rotation angle in degrees (default 0)." },
        flipX: { type: "boolean", description: "Mirror horizontally around pivot (default false)." },
        flipY: { type: "boolean", description: "Mirror vertically around pivot (default false)." },
        pivot: {
          anyOf: [
            { type: "string", enum: ["center"] },
            { type: "array", items: { type: "number" }, minItems: 2, maxItems: 2 },
          ],
          description: "Transform pivot: 'center' (default, center of layer content bounds) or [x, y] canvas coordinates.",
        },
        interpolation: {
          type: "string",
          enum: ["smooth", "nearest"],
          description: "Pixel resampling mode: 'smooth' (default) or 'nearest' for pixel art.",
        },
        frame: {
          anyOf: [
            { type: "string", enum: ["current", "all_keyframes"] },
            { type: "integer", minimum: 0 },
          ],
          description: "Which frame(s) to transform: 'current' (default), a frame number, or 'all_keyframes'.",
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["layerName"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_add_mask",
    description:
      "Attach a non-destructive 'transparencymask' (optionally painted with grayscale QPainter gradients/shapes) or 'filtermask' (e.g. gaussian blur, hsvadjustment, levels, colorbalance) to any layer or group.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target layer or group name." },
        maskType: {
          type: "string",
          enum: ["transparencymask", "filtermask"],
          description: "Type of mask to attach (default 'transparencymask').",
        },
        maskName: { type: "string", description: "Optional name for the new mask." },
        filterName: { type: "string", description: "Krita filter ID (required when maskType is 'filtermask')." },
        filterConfig: { type: "object", description: "Filter configuration properties.", additionalProperties: true },
        commands: {
          type: "array",
          description: "Optional QPainter grayscale commands for transparencymask (white=#FFFFFF opaque, black=#000000 hidden).",
          items: { type: "object", additionalProperties: true },
        },
      },
      required: ["layerName"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_check_silhouette",
    description:
      "Visual QA tool returning an inline PNG showing the canvas (or a single layer) horizontally mirrored ('mirror'), as a pure dark silhouette ('silhouette'), or side-by-side ('both', default) to spot proportion skew and weak silhouettes.",
    inputSchema: {
      type: "object",
      properties: {
        mode: { type: "string", enum: ["both", "mirror", "silhouette"], description: "Inspection mode (default 'both')." },
        layerName: { type: "string", description: "Optional single layer name to inspect instead of full canvas projection." },
        maxWidth: { type: "integer", minimum: 64, description: "Max preview width in pixels (default 1024)." },
        outPath: { type: "string", description: "Optional file path to save the QA PNG." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_import_image",
    description:
      "Import an image file from disk into the active document as a new layer, optionally positioned/scaled and with opacity/blending mode.",
    inputSchema: {
      type: "object",
      properties: {
        path: { type: "string", description: "Absolute path to the image file to import." },
        layerName: { type: "string", description: "Optional name for the new layer." },
        x: { type: "integer", description: "Optional X offset in pixels." },
        y: { type: "integer", description: "Optional Y offset in pixels." },
        width: { type: "integer", minimum: 1, description: "Optional target width in pixels." },
        height: { type: "integer", minimum: 1, description: "Optional target height in pixels." },
        opacity: { type: "number", minimum: 0, maximum: 255, description: "Optional layer opacity (0-255)." },
        blendingMode: { type: "string", description: "Optional blending mode name." },
      },
      required: ["path"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_draw_svg",
    description:
      "Draw SVG markup onto a vector layer in the active document. Optionally clears the layer first. Useful for crisp shapes, text, and vector art.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target layer name (created if missing)." },
        svg: { type: "string", description: "SVG markup string to render onto the layer." },
        clear: { type: "boolean", description: "If true, clear the layer before drawing." },
      },
      required: ["svg"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_draw_raster",
    description:
      "Draw anti-aliased raster primitives AND cached bitmap sprites onto a paint layer via QPainter commands: fill, linear_gradient, radial_gradient, rect, ellipse, polygon, polyline, path (Bezier M/L/Q/C/Z), image (PNG/JPG with crop, flipX/Y, border flood-fill keyBg, tint), text, and transform stack (save, restore, translate, rotate, scale, opacity).",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target paint layer name (created if missing)." },
        clear: { type: "boolean", description: "If true, clear the layer before drawing." },
        commands: {
          type: "array",
          description:
            "Ordered QPainter commands (fill, linear_gradient, radial_gradient, rect, ellipse, polygon, polyline, path, image, text, save, restore, translate, rotate, scale, opacity).",
          items: { type: "object", additionalProperties: true },
        },
      },
      required: ["commands"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_extract_sprite",
    description:
      "Crop a pose/expression from a reference sheet or generated character plate, cleanly remove the exterior backdrop via border flood-fill keying + edge feathering (preserving white eyes/teeth/clothes!), auto-trim transparent margins, save a reusable transparent RGBA PNG, and return a checkerboard preview inline.",
    inputSchema: {
      type: "object",
      properties: {
        sourcePath: { type: "string", description: "Absolute path to source image or character reference sheet." },
        outPath: { type: "string", description: "Absolute output path for the extracted transparent PNG sprite." },
        crop: {
          type: "array",
          items: { type: "integer" },
          minItems: 4,
          maxItems: 4,
          description: "Optional [x, y, width, height] crop rectangle in source pixels.",
        },
        keyColor: { type: "string", description: "Backdrop color hex or 'auto' (default: samples image corners)." },
        mode: { type: "string", enum: ["flood", "chroma"], description: "'flood' (default, border flood-fill preserving internal whites) or 'chroma' (global chroma-key with green-spill suppression, clears enclosed gaps between limbs)." },
        seedPoints: { type: "array", description: "Optional [[x,y], ...] interior seed points for 'flood' mode (e.g. enclosed pocket between legs).", items: { type: "array", items: { type: "integer" } } },
        tolerance: { type: "integer", minimum: 1, maximum: 200, description: "Backdrop color match tolerance (default 36)." },
        feather: { type: "integer", minimum: 0, maximum: 100, description: "Anti-aliased edge feather transition width (default 18)." },
        autoTrim: { type: "boolean", description: "Auto-trim surrounding transparent padding (default true)." },
        previewMaxWidth: { type: "integer", minimum: 64, description: "Max inline checkerboard preview width (default 512)." },
      },
      required: ["sourcePath", "outPath"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_composite_grade",
    description:
      "Apply studio anime/film compositing polish: atmospheric radial light wash, cinematic edge vignette, subtle film grain overlay on a dedicated FX layer, and optional background Depth-of-Field Gaussian blur.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target FX layer name (default 'Composite_Grade_FX')." },
        vignetteStrength: { type: "number", minimum: 0, maximum: 1, description: "Vignette intensity 0..1 (default 0.35)." },
        vignetteColor: { type: "string", description: "Vignette hex color (default '#0B1020')." },
        lightColor: { type: "string", description: "Optional atmospheric radial light wash hex color with alpha (e.g. '#FFF3D155')." },
        lightX: { type: "number", description: "Light center X in pixels." },
        lightY: { type: "number", description: "Light center Y in pixels." },
        lightRadius: { type: "number", description: "Light radius in pixels." },
        grainStrength: { type: "number", minimum: 0, maximum: 0.2, description: "Subtle film grain strength 0..0.2 (default 0.04)." },
        blurLayerName: { type: "string", description: "Optional background layer name to apply Depth-of-Field Gaussian blur to." },
        blurRadius: { type: "number", minimum: 0, maximum: 60, description: "Gaussian blur radius for blurLayerName." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_draw_symmetric",
    description:
      "Draw anti-aliased QPainter commands with automatic symmetry mirroring or radial replication: mirror_x, mirror_y, mirror_xy, radial (N rotated copies), or snowflake (N rotated + mirrored copies, matching Krita's Multibrush Snowflake mode).",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target paint layer name (created if missing)." },
        mode: {
          type: "string",
          enum: ["mirror_x", "mirror_y", "mirror_xy", "radial", "snowflake"],
          description: "Symmetry replication mode (default 'mirror_x').",
        },
        copies: { type: "integer", minimum: 2, maximum: 32, description: "Number of radial/snowflake axes (default 4)." },
        cx: { type: "number", description: "Symmetry center X (defaults to canvas center)." },
        cy: { type: "number", description: "Symmetry center Y (defaults to canvas center)." },
        clear: { type: "boolean", description: "If true, clear the layer before drawing." },
        commands: {
          type: "array",
          description: "List of QPainter commands replicated across the symmetry axes.",
          items: { type: "object", additionalProperties: true },
        },
      },
      required: ["commands"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_tile_pattern",
    description:
      "Draw seamless wrap-around tiling textures by wrapping QPainter commands across all 9 periodic edge offsets (zero seams), optionally toggling Krita's Wrap-Around view mode and returning an inline NxN tiled preview image (e.g. previewRepeat: 3) to inspect for repetition artifacts.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target paint layer name (created if missing)." },
        clear: { type: "boolean", description: "If true, clear the layer before drawing." },
        commands: {
          type: "array",
          description: "QPainter commands rendered seamlessly across canvas edges.",
          items: { type: "object", additionalProperties: true },
        },
        previewRepeat: { type: "integer", minimum: 2, maximum: 5, description: "Optional NxN repeat grid preview returned inline as PNG (e.g. 3 for 3x3)." },
        previewMaxWidth: { type: "integer", minimum: 128, description: "Max width of the preview PNG (default 900)." },
        outPath: { type: "string", description: "Optional file path to save the NxN preview PNG." },
        toggleWrapAround: { type: "boolean", description: "Optional boolean to enable/disable Krita's live Wrap-Around viewport mode." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_apply_filter",
    description:
      "Apply a filter to a layer in the active document. Provide the filter name (e.g. 'blur', 'sharpen', 'desaturate', 'invert', 'levels', 'brightness_contrast') and a config object of filter parameters.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target layer name (defaults to active layer)." },
        filterName: { type: "string", description: "Filter identifier to apply." },
        config: {
          type: "object",
          description: "Filter-specific configuration parameters.",
          additionalProperties: true,
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["filterName"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_execute_python",
    description:
      "Opt-in guarded Python escape hatch (requires KRITA_MCP_ENABLE_PYTHON=1 on both server and Krita). Runs AST validation (blocks os/subprocess/socket/open/dunders/QProcess) and requires two-step preview-then-confirm (call once to receive an approvalToken, then re-call with confirmed=true and approvalToken). Prefer typed tools whenever possible.",
    inputSchema: {
      type: "object",
      properties: {
        code: { type: "string", description: "Python source code to validate and execute inside Krita." },
        confirmed: {
          type: "boolean",
          description: "Set true alongside approvalToken after reviewing the preview output.",
        },
        approvalToken: {
          type: "string",
          description: "Single-use approval token returned by the preview step.",
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["code"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_setup_animation",
    description:
      "Configure the active document's 2D animation timeline (FPS, start/end frame range) and enable animation on one or more paint layers (creating missing layers).",
    inputSchema: {
      type: "object",
      properties: {
        fps: { type: "integer", minimum: 1, maximum: 120, description: "Frames per second (default 24)." },
        startFrame: { type: "integer", minimum: 0, description: "Clip start frame (default 0)." },
        endFrame: { type: "integer", minimum: 0, description: "Clip end frame (default 47)." },
        animatedLayers: {
          type: "array",
          items: { type: "string" },
          description: "Layer names to enable animation on (created as paint layers if missing).",
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_draw_frame",
    description:
      "Create/select a keyframe at a specific frame number on an animated paint layer and draw anti-aliased QPainter commands (supports fill, gradients, shapes, Bezier path, text, and save/restore/translate/rotate/scale/opacity).",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target animated paint layer name (created and animated if missing)." },
        frame: { type: "integer", minimum: 0, description: "Frame index to draw on." },
        clear: { type: "boolean", description: "If true (default), clear frame before drawing." },
        commands: {
          type: "array",
          description: "List of QPainter drawing commands for this frame.",
          items: { type: "object", additionalProperties: true },
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["layerName", "frame", "commands"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_draw_frames_batch",
    description:
      "Draw multiple animated keyframes in a single round-trip (up to 10x faster than calling krita_draw_frame per frame). Ideal for rendering full 12/24/48-frame loops.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Default target animated paint layer name." },
        frames: {
          type: "array",
          description: "Array of { frame, clear?, layerName?, commands } objects.",
          items: {
            type: "object",
            properties: {
              frame: { type: "integer", minimum: 0 },
              clear: { type: "boolean" },
              layerName: { type: "string" },
              commands: { type: "array", items: { type: "object", additionalProperties: true } },
            },
            required: ["frame", "commands"],
            additionalProperties: false,
          },
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["layerName", "frames"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_tween_frames",
    description:
      "Automated 2D keyframe tweening: interpolates a list of QPainter commands from startFrame to endFrame with easing (linear, ease_in, ease_out, ease_in_out, overshoot, bounce) across position (x, y), rotation, squash/stretch (scaleX, scaleY), and opacity—optionally on twos (step: 2).",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target animated paint layer name." },
        startFrame: { type: "integer", minimum: 0, description: "First frame index." },
        endFrame: { type: "integer", minimum: 0, description: "Last frame index." },
        step: { type: "integer", minimum: 1, description: "Frame step (1 = on ones, 2 = animate on twos)." },
        easing: {
          type: "string",
          enum: ["linear", "ease_in", "ease_out", "ease_in_out", "overshoot", "bounce"],
          description: "Easing curve (default 'ease_in_out').",
        },
        pivot: {
          type: "array",
          items: { type: "number" },
          minItems: 2,
          maxItems: 2,
          description: "Optional [cx, cy] pivot point for rotation and squash/stretch scaling.",
        },
        from: {
          type: "object",
          description: "Start transform values: { x?, y?, rotate?, scaleX?, scaleY?, opacity? }.",
          additionalProperties: true,
        },
        to: {
          type: "object",
          description: "End transform values: { x?, y?, rotate?, scaleX?, scaleY?, opacity? }.",
          additionalProperties: true,
        },
        clear: { type: "boolean", description: "If true (default), clear each frame before drawing." },
        commands: {
          type: "array",
          description: "QPainter commands for the subject being tweened.",
          items: { type: "object", additionalProperties: true },
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["layerName", "startFrame", "endFrame", "commands"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_timeline_control",
    description:
      "Control Krita's 2D animation timeline and playback: jump playhead (set_frame), inspect status & keyframes (get_status), play/pause/toggle_play/stop, step_next/step_prev, next_keyframe/prev_keyframe, set_playback_range, set_fps, toggle onion_skin, duplicate_frame, or remove_keyframe (auto-checkpoints).",
    inputSchema: {
      type: "object",
      properties: {
        action: {
          type: "string",
          enum: [
            "set_frame",
            "get_status",
            "play",
            "pause",
            "toggle_play",
            "stop",
            "step_next",
            "step_prev",
            "next_keyframe",
            "prev_keyframe",
            "set_playback_range",
            "set_fps",
            "onion_skin",
            "duplicate_frame",
            "remove_keyframe",
          ],
          description: "Timeline or playback action to execute.",
        },
        frame: { type: "integer", minimum: 0, description: "Target frame number (required for set_frame, optional for duplicate/remove)." },
        layerName: { type: "string", description: "Target layer name (optional; defaults to active layer)." },
        enabled: { type: "boolean", description: "Boolean toggle for onion_skin action (default true)." },
        startFrame: { type: "integer", minimum: 0, description: "Start frame for set_playback_range." },
        endFrame: { type: "integer", minimum: 0, description: "End frame for set_playback_range." },
        fps: { type: "integer", minimum: 1, maximum: 120, description: "Frames per second for set_fps." },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint on remove_keyframe." },
      },
      required: ["action"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_contact_sheet",
    description:
      "Render a labeled animation contact sheet grid of key frames (with frame numbers and timestamps) and return it inline as a PNG for rapid visual animation review.",
    inputSchema: {
      type: "object",
      properties: {
        frames: {
          type: "array",
          items: { type: "integer", minimum: 0 },
          description: "Explicit list of frame numbers to include.",
        },
        startFrame: { type: "integer", minimum: 0, description: "Start frame when auto-sampling." },
        endFrame: { type: "integer", minimum: 0, description: "End frame when auto-sampling." },
        step: { type: "integer", minimum: 1, description: "Optional fixed frame interval when auto-sampling." },
        maxFrames: { type: "integer", minimum: 1, maximum: 64, description: "Maximum number of frames in the sheet (default 16)." },
        columns: { type: "integer", minimum: 1, maximum: 12, description: "Grid columns (default 4)." },
        thumbWidth: { type: "integer", minimum: 64, maximum: 1024, description: "Thumbnail width in pixels (default 320)." },
        includeLabels: { type: "boolean", description: "Draw frame/time header bars (default true)." },
        outPath: { type: "string", description: "Optional absolute path to save the contact sheet PNG." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_export_spritesheet",
    description:
      "Stitch rendered animation frames into a transparent PNG sprite sheet (strip or grid) with optional JSON atlas metadata for Godot, Unity, Phaser, Three.js, or CSS steps().",
    inputSchema: {
      type: "object",
      properties: {
        outPath: { type: "string", description: "Absolute output path for the PNG sprite sheet." },
        columns: { type: "integer", minimum: 1, description: "Frames per row (defaults to single horizontal strip)." },
        startFrame: { type: "integer", minimum: 0, description: "Optional start frame override." },
        endFrame: { type: "integer", minimum: 0, description: "Optional end frame override." },
        frameWidth: { type: "integer", minimum: 1, description: "Optional resized width per frame tile." },
        frameHeight: { type: "integer", minimum: 1, description: "Optional resized height per frame tile." },
        metaJsonPath: { type: "string", description: "Optional output path for JSON sprite atlas metadata." },
      },
      required: ["outPath"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_render_animation",
    description:
      "Render the animation timeline to a numbered PNG frame sequence in outDir, and optionally encode MP4/GIF via ffmpeg. Always preserves PNG frames on error/cancel, returns structured status/jobId/paths/errors, and supports async background execution, skipExistingFrames, and encodeOnly recovery.",
    inputSchema: {
      type: "object",
      properties: {
        outDir: { type: "string", description: "Directory to save numbered PNG frames." },
        prefix: { type: "string", description: "Filename prefix (default 'frame_')." },
        startFrame: { type: "integer", minimum: 0, description: "Optional start frame override." },
        endFrame: { type: "integer", minimum: 0, description: "Optional end frame override." },
        exportMp4: { type: "string", description: "Optional output .mp4 file path (uses ffmpeg if available)." },
        exportGif: { type: "string", description: "Optional output .gif file path (palettegen/paletteuse via ffmpeg)." },
        gifWidth: { type: "integer", minimum: 64, description: "Optional width in pixels for the exported GIF (preserves aspect ratio)." },
        async: {
          type: "boolean",
          description: "If true, start rendering in background and return jobId immediately (recommended for >48 frames; poll krita_render_status).",
        },
        skipExistingFrames: {
          type: "boolean",
          description: "If true, skip frames whose PNG already exists in outDir (resume after cancellation).",
        },
        encodeOnly: {
          type: "boolean",
          description: "If true, skip Krita frame capture and encode MP4/GIF directly from existing PNGs in outDir.",
        },
      },
      required: ["outDir"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_render_status",
    description:
      "Inspect progress, phase, output paths, and errors of an active or recent animation render job (or list all recent render jobs when jobId is omitted).",
    inputSchema: {
      type: "object",
      properties: {
        jobId: { type: "string", description: "Optional render job ID returned by krita_render_animation." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_render_cancel",
    description:
      "Cancel an active animation render job cleanly (stops frame capture or terminates ffmpeg, preserving all already-rendered PNG frames on disk).",
    inputSchema: {
      type: "object",
      properties: {
        jobId: { type: "string", description: "Optional render job ID (defaults to active render job)." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_animate_rig",
    description:
      "Animate a studio 2D hierarchical cutout skeleton rig on Krita's timeline with parent-child bone pivots, 2-bone analytic IK (no foot-skating), 2D Verlet cloth/cape/hair ribbon physics, volume-preserving squash & stretch (sx*sy=1), secondary motion lag/follow-through, moving-hold breathing, hybrid drawing-slot swaps (blinks, hands, mouths), and automatic velocity smear trails.",
    inputSchema: {
      type: "object",
      properties: {
        layerName: { type: "string", description: "Target animated paint layer name (default 'Rig_Character')." },
        startFrame: { type: "integer", minimum: 0, description: "First frame to render (default 0)." },
        endFrame: { type: "integer", minimum: 0, description: "Last frame to render (default 48)." },
        step: { type: "integer", minimum: 1, description: "Frame step: 1 = on ones (24fps), 2 = on twos (12fps), 3 = on threes (default 1)." },
        bones: {
          type: "array",
          description: "Hierarchical bone definitions: { id, parent?, pivot:[px,py], offset:[ox,oy], z?, commands?, image?, imageRect?, slots?, defaultSlot?, lagFrames?, springAmp?, breathAmp?, breathPeriod? }.",
          items: { type: "object" },
        },
        ikChains: {
          type: "array",
          description: "Optional 2-bone analytic IK chains: { id, upperBone, lowerBone, upperLen, lowerLen, bendDir (1|-1) }.",
          items: { type: "object" },
        },
        clothChains: {
          type: "array",
          description: "Optional 2D Verlet physics chains for capes, hair, scarves, ribbons: { id, attachBone, attachOffset:[dx,dy], nodes?, segmentLength?, gravity?, windX?, windY?, windFreq?, damping?, width?, taper?, color?, outlineColor?, outlineWidth?, z? }.",
          items: { type: "object" },
        },
        keyframes: {
          type: "array",
          description: "Keyframed poses & IK targets: { frame, easing?, poses: { boneId: { x?, y?, rotate?, scaleX?, scaleY?, squash?, opacity?, slot?, z? } }, ikTargets?: { chainId: [tx, ty] } }.",
          items: { type: "object" },
        },
        smearThreshold: { type: "number", minimum: 0, description: "World pixel speed threshold to auto-paint translucent velocity smear echoes (default 32, 0 disables)." },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["bones"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_lipsync_audio",
    description:
      "Zero-dependency WAV audio (or dialogue script) lip-sync analyzer using Preston Blair / Rhubarb 9-viseme shapes (X, A-H) with studio 1-frame audio lead and chatter smoothing. Returns a frame-by-frame viseme cue sheet and optionally paints synced expressive anime/cartoon mouths or custom viseme sprites onto a Krita animated layer.",
    inputSchema: {
      type: "object",
      properties: {
        wavPath: { type: "string", description: "Absolute path to an uncompressed PCM .wav dialogue file (8/16/24/32-bit mono/stereo)." },
        script: { type: "string", description: "Optional spoken text to align/guide phoneme-to-viseme shapes (or generate cues without WAV)." },
        fps: { type: "integer", minimum: 1, description: "Timeline frame rate (default 24)." },
        startFrame: { type: "integer", minimum: 0, description: "Starting timeline frame (default 0)." },
        endFrame: { type: "integer", minimum: 0, description: "Optional ending frame override." },
        leadFrames: { type: "integer", description: "Studio audio lead in frames (default 1: mouth anticipates sound by 1 frame)." },
        silenceThreshold: { type: "number", minimum: 0, description: "Normalized RMS silence cutoff for 'X' rest shape (default 0.04)." },
        overrides: { type: "object", description: "Optional frame-to-viseme overrides, e.g. { '12': 'D', '14': 'F' }." },
        layerName: { type: "string", description: "Optional animated paint layer name to paint synced mouths directly." },
        mouthPos: { type: "array", items: { type: "number" }, description: "Mouth center [x, y] on canvas when painting directly." },
        mouthScale: { type: "number", description: "Scale multiplier for painted mouth (default 1.0)." },
        mouthStyle: { type: "string", enum: ["anime", "cartoon"], description: "Built-in procedural mouth style (default 'anime')." },
        lipColor: { type: "string", description: "Lip outline hex color (default '#2B1B17')." },
        insideColor: { type: "string", description: "Mouth interior hex color (default '#7A1F2B')." },
        tongueColor: { type: "string", description: "Tongue hex color (default '#E06B7D')." },
        teethColor: { type: "string", description: "Teeth hex color (default '#FFFFFF')." },
        visemeSprites: { type: "object", description: "Optional map of viseme ('X','A'..'H') to PNG file path or QPainter command array." },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_animate_camera",
    description:
      "Multi-plane 2.5D parallax camera compositor with keyframed pan/zoom/rotation, automatic rack-focus Depth-of-Field blur by Z-depth, trauma camera shake, deterministic KyoAni atmospheric particles (dust, petals, snow, rain, sparks) + ballistic gravity impact debris bursts, and single-frame sakuga impact flashes (bw_flash, invert, radial_burst).",
    inputSchema: {
      type: "object",
      properties: {
        outLayer: { type: "string", description: "Output animated composite layer name (default 'Camera_Composite')." },
        startFrame: { type: "integer", minimum: 0, description: "Start frame (default 0)." },
        endFrame: { type: "integer", minimum: 0, description: "End frame (default 48)." },
        step: { type: "integer", minimum: 1, description: "Frame step (default 1)." },
        planes: {
          type: "array",
          description: "Depth-sorted planes: { name, depth (0.2=sky..1.0=hero..1.5=foreground), layerName?, imagePath?, commands?, baseX?, baseY?, opacity? }.",
          items: { type: "object" },
        },
        keyframes: {
          type: "array",
          description: "Camera keyframes: { frame, x?, y?, zoom?, rotate?, focusDepth?, blurStrength?, shake?, easing? }.",
          items: { type: "object" },
        },
        particles: {
          description: "Optional particle emitter object or array of emitters: { type ('dust'|'snow'|'petals'|'sparks'|'rain'|'debris'), count?, color?, secondaryColor?, depth?, speed?, size?, seed?, burstFrame?, origin?:[x,y], gravity?, bounceY?, lifeFrames? }.",
        },
        impactFrames: {
          type: "array",
          description: "Optional 1-frame sakuga impact hits: { frame, style ('bw_flash'|'invert'|'radial_burst'), intensity? }.",
          items: { type: "object" },
        },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["planes"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_apply_style_preset",
    description:
      "Apply studio Satsuei compositing and realistic 2D lighting presets (anime_cel, ghibli_painterly, western_tv_cutout, spiderverse_comic, noir_ink, retro_vhs_90s, realistic_lighting) with highlight bloom, warm 35mm film halation, volumetric god-rays, alpha-extracted directional 2D rim lighting, Kyoto Animation colored line art (Nuru-sen), shadow halftones, RGB split, vignette, and film grain.",
    inputSchema: {
      type: "object",
      properties: {
        preset: {
          type: "string",
          enum: [
            "anime_cel",
            "ghibli_painterly",
            "western_tv_cutout",
            "spiderverse_comic",
            "noir_ink",
            "retro_vhs_90s",
            "realistic_lighting",
          ],
          description: "Studio look preset (default 'anime_cel').",
        },
        strength: { type: "number", minimum: 0.1, maximum: 2.0, description: "Effect intensity multiplier (default 1.0)." },
        outLayer: { type: "string", description: "Output FX overlay layer name (default 'Studio_Style_FX')." },
        startFrame: { type: "integer", minimum: 0, description: "Optional start frame for animated per-frame grading." },
        endFrame: { type: "integer", minimum: 0, description: "Optional end frame for animated per-frame grading." },
        step: { type: "integer", minimum: 1, description: "Frame step when animating grading (default 1)." },
        lightAngle: { type: "number", description: "Key/rim light direction in degrees (default -45)." },
        rimColor: { type: "string", description: "Optional hex color for directional rim light and volumetric god-rays." },
        godRays: { type: "boolean", description: "Enable/disable volumetric light shafts." },
        rimTargetLayer: { type: "string", description: "Optional character layer name to extract directional 2D rim lighting from its alpha silhouette." },
        lineArtLayer: { type: "string", description: "Optional line-art layer name for Kyoto Animation colored line tinting (Nuru-sen)." },
        lineTintColor: { type: "string", description: "Hex tint color for lineArtLayer (default '#5A3832')." },
        lineTintStrength: { type: "number", minimum: 0, maximum: 1, description: "Tint opacity 0..1 for lineArtLayer (default 0.45)." },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "krita_animate_sakuga_fx",
    description:
      "Procedural 24fps 2D sakuga elemental & action FX generator: painterly multi-layer lava_wave, cubic-Bezier water_whip tendrils, jagged expanding combustion_ring shockwaves, perspective-scaled fireball_barrage with radial speed lines, and anime speed_lines + combat smear arcs.",
    inputSchema: {
      type: "object",
      properties: {
        effect: {
          type: "string",
          enum: ["lava_wave", "water_whip", "combustion_ring", "fireball_barrage", "speed_lines"],
          description: "Sakuga elemental/action FX preset (default 'lava_wave').",
        },
        layerName: { type: "string", description: "Target animated paint layer name (default 'Sakuga_FX')." },
        startFrame: { type: "integer", minimum: 0, description: "First frame index (default 0)." },
        endFrame: { type: "integer", minimum: 0, description: "Last frame index (default 48)." },
        step: { type: "integer", minimum: 1, description: "Frame step (default 1 for 24fps on ones)." },
        origin: {
          type: "array",
          items: { type: "number" },
          minItems: 2,
          maxItems: 2,
          description: "Origin [x, y] in canvas pixels (blast center, whip base, or vanishing point).",
        },
        target: {
          type: "array",
          items: { type: "number" },
          minItems: 2,
          maxItems: 2,
          description: "Optional target [x, y] for water_whip or speed_lines combat smear arc.",
        },
        primaryColor: { type: "string", description: "Optional primary hex color override." },
        secondaryColor: { type: "string", description: "Optional secondary/midtone hex color override." },
        coreColor: { type: "string", description: "Optional hot core/highlight hex color override." },
        intensity: { type: "number", minimum: 0.1, maximum: 2.0, description: "FX intensity multiplier (default 1.0)." },
        count: { type: "integer", minimum: 1, maximum: 120, description: "Element count (fireballs, rings, embers, line density; default 12)." },
        seed: { type: "integer", description: "Deterministic RNG seed (default 42)." },
        skipCheckpoint: { type: "boolean", description: "If true, skip automatic pre-edit .kra checkpoint." },
      },
      required: ["effect"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_analyze_reference",
    description:
      "Analyze a character/style reference image (or a cropped panel of a multi-view turnaround sheet) to extract exact subject bounds, quantized multi-tone color palette, 20-slice anatomical width profile, and simplified silhouette contour projected into target Krita canvas coordinates. Optionally imports the reference onto a semi-transparent locked underlay layer (00_Reference_Underlay) so characters match the reference instead of looking overly cartoonized.",
    inputSchema: {
      type: "object",
      properties: {
        imagePath: { type: "string", description: "Absolute path to the reference image (.jpg, .png, etc.)." },
        region: {
          type: "array",
          items: { type: "number" },
          minItems: 4,
          maxItems: 4,
          description: "Optional crop [x, y, w, h] in pixels OR normalized 0..1 coordinates (e.g. [0, 0, 0.5, 0.5] for top-left panel).",
        },
        targetRect: {
          type: "array",
          items: { type: "number" },
          minItems: 4,
          maxItems: 4,
          description: "Optional target [x, y, w, h] on the active Krita canvas to project landmarks and contours into exact canvas coordinates.",
        },
        importUnderlay: {
          type: "boolean",
          description: "If true, imports the cropped reference onto a semi-transparent Krita paint layer aligned to targetRect.",
        },
        underlayLayerName: { type: "string", description: "Layer name for imported underlay (default '00_Reference_Underlay')." },
        underlayOpacity: { type: "integer", minimum: 0, maximum: 255, description: "Underlay layer opacity 0-255 (default 90)." },
        maxColors: { type: "integer", minimum: 2, maximum: 24, description: "Max palette swatches to extract (default 10)." },
        bgTolerance: { type: "number", minimum: 5, maximum: 120, description: "RGB distance threshold separating subject from background (default 36)." },
        simplifyEpsilon: { type: "number", minimum: 0.5, maximum: 20, description: "RDP simplification tolerance in target pixels (default 2.5)." },
      },
      required: ["imagePath"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_compare_reference",
    description:
      "Compare the active Krita drawing (or a specific layer/region) against a reference image. Generates a 3-panel Studio QA comparison image ([Reference | 50% Ghost Overlay | Krita Drawing]) and returns quantitative silhouette IoU and color similarity metrics to catch proportion drift before exporting.",
    inputSchema: {
      type: "object",
      properties: {
        referencePath: { type: "string", description: "Absolute path to the reference image." },
        refRegion: {
          type: "array",
          items: { type: "number" },
          minItems: 4,
          maxItems: 4,
          description: "Optional reference crop [x, y, w, h] in pixels or normalized 0..1 coordinates.",
        },
        canvasRegion: {
          type: "array",
          items: { type: "number" },
          minItems: 4,
          maxItems: 4,
          description: "Optional active Krita canvas crop [x, y, w, h] in pixels or normalized 0..1 coordinates.",
        },
        layerName: { type: "string", description: "Optional single Krita layer name to compare (defaults to full visible projection)." },
        outputPath: { type: "string", description: "Optional absolute path to save the 3-panel comparison PNG." },
        bgTolerance: { type: "number", minimum: 5, maximum: 120, description: "RGB distance threshold separating subject from background (default 36)." },
        panelWidth: { type: "integer", minimum: 160, maximum: 900, description: "Width of each comparison panel (default 420)." },
        panelHeight: { type: "integer", minimum: 160, maximum: 1200, description: "Height of each comparison panel (default 560)." },
        subRegions: {
          type: "array",
          description: "Optional zoomed sub-region crops (e.g. face, hands) to append below the full-body QA strip.",
          items: {
            type: "object",
            properties: {
              name: { type: "string" },
              rect: { type: "array", items: { type: "number" }, minItems: 4, maxItems: 4 },
            },
            required: ["name", "rect"],
          },
        },
      },
      required: ["referencePath"],
      additionalProperties: false,
    },
  },
  {
    name: "krita_trace_reference_layers",
    description:
      "Decompose a reference character image (or panel crop) into 1:1 animation-ready Krita layers: 01_Base_Flats (quantized under-ink-inpainted color), 02_Shading_Multiply (finger/fold tonal shadows), 03_Highlights_Screen (eye/metal speculars), and 04_Ink_Exact (local black-hat ridge matte preserving delicate finger junctions). Optionally emits hidden 05_Ink_Vector_Editable centerlines when emitVectorPaths=true.",
    inputSchema: {
      type: "object",
      properties: {
        imagePath: { type: "string", description: "Absolute path to the reference image." },
        region: {
          type: "array",
          items: { type: "number" },
          minItems: 4,
          maxItems: 4,
          description: "Optional crop [x, y, w, h] in pixels or normalized 0..1 coordinates.",
        },
        targetRect: {
          type: "array",
          items: { type: "number" },
          minItems: 4,
          maxItems: 4,
          description: "Optional target [x, y, w, h] on the active Krita canvas.",
        },
        layerPrefix: { type: "string", description: "Optional prefix for created layers (e.g. 'Front_')." },
        workMaxDim: { type: "integer", minimum: 240, maximum: 900, description: "Working max dimension for decomposition (default 640)." },
        maxColors: { type: "integer", minimum: 3, maximum: 24, description: "Max palette swatches for Base Flats (default 14)." },
        bgTolerance: { type: "number", minimum: 5, maximum: 120, description: "RGB distance threshold for border background flood removal (default 36)." },
        inkContrast: { type: "number", minimum: 6, maximum: 80, description: "Local black-hat ridge contrast threshold separating ink from dark hair/beard (default 22)." },
        maxInkLuminance: { type: "number", minimum: 30, maximum: 200, description: "Max luminance for ink extraction (default 125)." },
        emitVectorPaths: { type: "boolean", description: "If true, also traces tapered_path centerlines onto a hidden 05_Ink_Vector_Editable layer (default false)." },
      },
      required: ["imagePath"],
      additionalProperties: false,
    },
  },
];

function pickDefined(obj, keys) {
  const out = {};
  if (!obj || typeof obj !== "object") return out;
  for (const k of keys) {
    if (obj[k] !== undefined) out[k] = obj[k];
  }
  return out;
}

async function callTool(name, args) {
  const a = args && typeof args === "object" ? args : {};

  switch (name) {
    case "krita_health": {
      const r = await bridgeRequest("GET", "/health");
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_get_scene": {
      const r = await bridgeRequest("GET", "/scene");
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_create_document": {
      const body = pickDefined(a, ["name", "width", "height", "resolution", "bgColor"]);
      const r = await bridgeRequest("POST", "/document/create", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_open_document": {
      const body = pickDefined(a, ["path"]);
      const r = await bridgeRequest("POST", "/document/open", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_export_scene": {
      const body = pickDefined(a, ["path", "format"]);
      const r = await bridgeRequest("POST", "/document/export", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_checkpoint": {
      const body = pickDefined(a, ["action", "label", "checkpointId", "restoreToPath", "closeCurrent", "keepLast"]);
      const r = await bridgeRequest("POST", "/project/checkpoint", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_history": {
      const body = pickDefined(a, ["action", "steps"]);
      const r = await bridgeRequest("POST", "/project/history", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_validate_project": {
      const body = pickDefined(a, ["kraPath", "testReopen", "expectedLayers", "expectedFrames", "expectedFiles"]);
      const r = await bridgeRequest("POST", "/project/validate", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_capture_canvas": {
      const body = pickDefined(a, ["maxWidth", "outPath", "region", "zoom", "scaling", "layerName", "frame"]);
      const r = await bridgeRequest("POST", "/canvas/capture", body);
      if (!r.ok) return errorResult(r.error);
      const data = unwrapBridgeData(r);
      const base64Png = data.base64Png || data.base64 || data.pngBase64;
      const meta = {
        path: data.path ?? data.outPath ?? a.outPath ?? null,
        width: data.width ?? null,
        height: data.height ?? null,
        sourceRegion: data.sourceRegion ?? null,
        zoom: data.zoom ?? null,
        scaling: data.scaling ?? null,
        layerName: data.layerName ?? null,
        frame: data.frame ?? null,
      };
      const content = [textContent(stringifyResult(meta))];
      if (typeof base64Png === "string" && base64Png.length > 0) {
        content.push({ type: "image", data: base64Png, mimeType: "image/png" });
      } else {
        content.push(textContent("Warning: bridge response did not include base64Png image data."));
      }
      return { content };
    }

    case "krita_compare_canvas": {
      const body = pickDefined(a, [
        "action",
        "tag",
        "region",
        "layerName",
        "frame",
        "includeDiff",
        "maxWidth",
        "outPath",
        "threshold",
      ]);
      const r = await bridgeRequest("POST", "/canvas/compare", body);
      if (!r.ok) return errorResult(r.error);
      const d = unwrapBridgeData(r);
      const { base64Png, ...meta } = d;
      const content = [textContent(stringifyResult(meta))];
      if (typeof base64Png === "string" && base64Png.length > 0) {
        content.push({ type: "image", data: base64Png, mimeType: "image/png" });
      }
      return { content };
    }

    case "krita_manage_layer": {
      const body = pickDefined(a, [
        "action",
        "name",
        "layerType",
        "parentName",
        "newName",
        "position",
        "targetLayerName",
        "allowKeyframeLoss",
        "visible",
        "opacity",
        "blendingMode",
        "inheritAlpha",
        "alphaLock",
        "colorLabel",
        "clipLayerName",
        "clipBlendingMode",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/layer/manage", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_transform_layer": {
      const body = pickDefined(a, [
        "layerName",
        "translateX",
        "translateY",
        "scaleX",
        "scaleY",
        "rotate",
        "flipX",
        "flipY",
        "pivot",
        "interpolation",
        "frame",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/layer/transform", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_add_mask": {
      const body = pickDefined(a, [
        "layerName",
        "maskType",
        "maskName",
        "filterName",
        "filterConfig",
        "commands",
      ]);
      const r = await bridgeRequest("POST", "/mask/add", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_check_silhouette": {
      const body = pickDefined(a, ["mode", "layerName", "maxWidth", "outPath"]);
      const r = await bridgeRequest("POST", "/canvas/check_silhouette", body);
      if (!r.ok) return errorResult(r.error);
      const d = r.data?.data ?? r.data ?? {};
      const content = [
        textContent(
          stringifyResult({
            mode: d.mode,
            layerName: d.layerName ?? null,
            path: d.path,
            width: d.width,
            height: d.height,
          })
        ),
      ];
      if (d.base64Png) {
        content.push({ type: "image", data: d.base64Png, mimeType: "image/png" });
      }
      return { content };
    }

    case "krita_import_image": {
      const body = pickDefined(a, [
        "path",
        "layerName",
        "x",
        "y",
        "width",
        "height",
        "opacity",
        "blendingMode",
      ]);
      const r = await bridgeRequest("POST", "/layer/import_image", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_draw_svg": {
      const body = pickDefined(a, ["layerName", "svg", "clear"]);
      const r = await bridgeRequest("POST", "/draw/svg", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_draw_raster": {
      const body = pickDefined(a, ["layerName", "clear", "commands"]);
      const r = await bridgeRequest("POST", "/draw/raster", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_extract_sprite": {
      const body = pickDefined(a, [
        "sourcePath",
        "outPath",
        "crop",
        "keyColor",
        "mode",
        "seedPoints",
        "tolerance",
        "feather",
        "autoTrim",
        "previewMaxWidth",
      ]);
      const r = await bridgeRequest("POST", "/sprite/extract", body);
      if (!r.ok) return errorResult(r.error);
      const d = r.data?.data ?? r.data ?? {};
      const content = [
        textContent(
          stringifyResult({
            outPath: d.outPath,
            width: d.width,
            height: d.height,
          })
        ),
      ];
      if (d.base64Png) {
        content.push({ type: "image", data: d.base64Png, mimeType: "image/png" });
      }
      return { content };
    }

    case "krita_composite_grade": {
      const body = pickDefined(a, [
        "layerName",
        "vignetteStrength",
        "vignetteColor",
        "lightColor",
        "lightX",
        "lightY",
        "lightRadius",
        "grainStrength",
        "blurLayerName",
        "blurRadius",
      ]);
      const r = await bridgeRequest("POST", "/canvas/composite_grade", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_draw_symmetric": {
      const body = pickDefined(a, ["layerName", "mode", "copies", "cx", "cy", "clear", "commands"]);
      const r = await bridgeRequest("POST", "/draw/symmetric", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_tile_pattern": {
      const body = pickDefined(a, [
        "layerName",
        "clear",
        "commands",
        "previewRepeat",
        "previewMaxWidth",
        "outPath",
        "toggleWrapAround",
      ]);
      const r = await bridgeRequest("POST", "/draw/tile_pattern", body);
      if (!r.ok) return errorResult(r.error);
      const d = r.data?.data ?? r.data ?? {};
      const content = [
        textContent(
          stringifyResult({
            layer: d.layer,
            width: d.width,
            height: d.height,
            previewRepeat: d.previewRepeat ?? 0,
            previewPath: d.previewPath ?? null,
          })
        ),
      ];
      if (d.base64Png) {
        content.push({ type: "image", data: d.base64Png, mimeType: "image/png" });
      }
      return { content };
    }

    case "krita_apply_filter": {
      const body = pickDefined(a, ["layerName", "filterName", "config", "skipCheckpoint"]);
      const r = await bridgeRequest("POST", "/filter/apply", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_execute_python": {
      if (!PYTHON_ENABLED) {
        return errorResult(
          "krita_execute_python is disabled by default for safety. Set KRITA_MCP_ENABLE_PYTHON=1 on both the MCP server and Krita to opt in, or use the typed MCP tools (krita_manage_layer, krita_transform_layer, krita_timeline_control, krita_checkpoint, etc.)."
        );
      }
      const body = pickDefined(a, ["code", "confirmed", "approvalToken", "skipCheckpoint"]);
      const r = await bridgeRequest("POST", "/python/execute", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_setup_animation": {
      const body = pickDefined(a, ["fps", "startFrame", "endFrame", "animatedLayers", "skipCheckpoint"]);
      const r = await bridgeRequest("POST", "/animation/setup", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_draw_frame": {
      const body = pickDefined(a, ["layerName", "frame", "clear", "commands", "skipCheckpoint"]);
      const r = await bridgeRequest("POST", "/animation/draw_frame", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_draw_frames_batch": {
      const body = pickDefined(a, ["layerName", "frames", "skipCheckpoint"]);
      const r = await bridgeRequest("POST", "/animation/draw_frames_batch", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_tween_frames": {
      const body = pickDefined(a, [
        "layerName",
        "startFrame",
        "endFrame",
        "step",
        "easing",
        "pivot",
        "from",
        "to",
        "clear",
        "commands",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/animation/tween", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_timeline_control": {
      const body = pickDefined(a, ["action", "frame", "layerName", "enabled", "startFrame", "endFrame", "fps", "skipCheckpoint"]);
      const r = await bridgeRequest("POST", "/animation/timeline", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_contact_sheet": {
      const body = pickDefined(a, [
        "frames",
        "startFrame",
        "endFrame",
        "step",
        "maxFrames",
        "columns",
        "thumbWidth",
        "includeLabels",
        "outPath",
      ]);
      const r = await bridgeRequest("POST", "/animation/contact_sheet", body);
      if (!r.ok) return errorResult(r.error);
      const d = unwrapBridgeData(r);
      const { base64Png, ...meta } = d;
      const content = [textContent(stringifyResult(meta))];
      if (typeof base64Png === "string" && base64Png.length > 0) {
        content.push({ type: "image", data: base64Png, mimeType: "image/png" });
      }
      return { content };
    }

    case "krita_export_spritesheet": {
      const body = pickDefined(a, [
        "outPath",
        "columns",
        "startFrame",
        "endFrame",
        "frameWidth",
        "frameHeight",
        "metaJsonPath",
      ]);
      const r = await bridgeRequest("POST", "/animation/spritesheet", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_render_animation": {
      const body = pickDefined(a, [
        "outDir",
        "prefix",
        "startFrame",
        "endFrame",
        "exportMp4",
        "exportGif",
        "gifWidth",
        "async",
        "skipExistingFrames",
        "encodeOnly",
      ]);
      const r = await bridgeRequest("POST", "/animation/render", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_render_status": {
      const q = a.jobId ? `?jobId=${encodeURIComponent(String(a.jobId))}` : "";
      const r = await bridgeRequest("GET", `/animation/render/status${q}`);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_render_cancel": {
      const body = pickDefined(a, ["jobId"]);
      const r = await bridgeRequest("POST", "/animation/render/cancel", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_animate_rig": {
      const body = pickDefined(a, [
        "layerName",
        "startFrame",
        "endFrame",
        "step",
        "bones",
        "ikChains",
        "clothChains",
        "keyframes",
        "smearThreshold",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/animation/rig", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_lipsync_audio": {
      const body = pickDefined(a, [
        "wavPath",
        "script",
        "fps",
        "startFrame",
        "endFrame",
        "leadFrames",
        "silenceThreshold",
        "overrides",
        "layerName",
        "mouthPos",
        "mouthScale",
        "mouthStyle",
        "lipColor",
        "insideColor",
        "tongueColor",
        "teethColor",
        "visemeSprites",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/animation/lipsync", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_animate_camera": {
      const body = pickDefined(a, [
        "outLayer",
        "startFrame",
        "endFrame",
        "step",
        "planes",
        "keyframes",
        "particles",
        "impactFrames",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/animation/camera", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_apply_style_preset": {
      const body = pickDefined(a, [
        "preset",
        "strength",
        "outLayer",
        "startFrame",
        "endFrame",
        "step",
        "lightAngle",
        "rimColor",
        "godRays",
        "rimTargetLayer",
        "lineArtLayer",
        "lineTintColor",
        "lineTintStrength",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/canvas/style_preset", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_animate_sakuga_fx": {
      const body = pickDefined(a, [
        "effect",
        "layerName",
        "startFrame",
        "endFrame",
        "step",
        "origin",
        "target",
        "primaryColor",
        "secondaryColor",
        "coreColor",
        "intensity",
        "count",
        "seed",
        "skipCheckpoint",
      ]);
      const r = await bridgeRequest("POST", "/animation/sakuga_fx", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(r.data));
    }

    case "krita_analyze_reference": {
      const body = pickDefined(a, [
        "imagePath",
        "region",
        "targetRect",
        "importUnderlay",
        "underlayLayerName",
        "underlayOpacity",
        "maxColors",
        "bgTolerance",
        "simplifyEpsilon",
      ]);
      const r = await bridgeRequest("POST", "/reference/analyze", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(unwrapBridgeData(r)));
    }

    case "krita_compare_reference": {
      const body = pickDefined(a, [
        "referencePath",
        "refRegion",
        "canvasRegion",
        "layerName",
        "outputPath",
        "bgTolerance",
        "panelWidth",
        "panelHeight",
        "subRegions",
      ]);
      const r = await bridgeRequest("POST", "/reference/compare", body);
      if (!r.ok) return errorResult(r.error);
      const d = unwrapBridgeData(r);
      const content = [textContent(stringifyResult(d))];
      if (d && typeof d.path === "string" && fs.existsSync(d.path)) {
        try {
          const b64 = fs.readFileSync(d.path).toString("base64");
          content.push({ type: "image", data: b64, mimeType: "image/png" });
        } catch {
          // Non-fatal if image read fails
        }
      }
      return { content };
    }

    case "krita_trace_reference_layers": {
      const body = pickDefined(a, [
        "imagePath",
        "region",
        "targetRect",
        "layerPrefix",
        "workMaxDim",
        "maxColors",
        "bgTolerance",
        "inkContrast",
        "maxInkLuminance",
        "emitVectorPaths",
      ]);
      const r = await bridgeRequest("POST", "/reference/trace_layers", body);
      if (!r.ok) return errorResult(r.error);
      return okResult(stringifyResult(unwrapBridgeData(r)));
    }

    default:
      return errorResult(`Unknown tool: ${name}`);
  }
}

function send(message) {
  try {
    process.stdout.write(JSON.stringify(message) + "\n");
  } catch (err) {
    log("Failed to write to stdout:", err?.message || String(err));
  }
}

function sendResult(id, result) {
  send({ jsonrpc: "2.0", id, result });
}

function sendError(id, code, message, data) {
  const error = { code, message };
  if (data !== undefined) error.data = data;
  send({ jsonrpc: "2.0", id, error });
}

async function handleMessage(msg) {
  if (!msg || typeof msg !== "object") return;
  const { id, method, params } = msg;

  // Notifications (no id) — never respond.
  if (id === undefined || id === null) {
    if (method === "notifications/initialized") {
      log("Client initialized notification received.");
    }
    return;
  }

  if (typeof method !== "string") {
    sendError(id, -32600, "Invalid Request: missing method");
    return;
  }

  try {
    switch (method) {
      case "initialize": {
        sendResult(id, {
          protocolVersion: PROTOCOL_VERSION,
          capabilities: { tools: {}, resources: {} },
          serverInfo: SERVER_INFO,
        });
        return;
      }

      case "ping": {
        sendResult(id, {});
        return;
      }

      case "resources/list": {
        sendResult(id, {
          resources: RESOURCES.map(({ uri, name, description, mimeType }) => ({
            uri,
            name,
            description,
            mimeType,
          })),
        });
        return;
      }

      case "resources/read": {
        const uri = params?.uri;
        const entry = RESOURCES.find((r) => r.uri === uri);
        if (!entry) {
          sendError(id, -32002, `Resource not found: ${uri}`);
          return;
        }
        try {
          const text = fs.readFileSync(path.join(REFS_DIR, entry.file), "utf8");
          sendResult(id, {
            contents: [{ uri: entry.uri, mimeType: entry.mimeType, text }],
          });
        } catch (err) {
          sendError(id, -32603, `Failed to read resource '${uri}': ${err?.message || String(err)}`);
        }
        return;
      }

      case "tools/list": {
        sendResult(id, { tools: getActiveTools() });
        return;
      }

      case "tools/call": {
        const toolName = params?.name;
        const toolArgs = params?.arguments ?? {};
        if (typeof toolName !== "string" || toolName.length === 0) {
          sendResult(id, errorResult("Invalid tools/call: missing tool name."));
          return;
        }
        let result;
        try {
          result = await callTool(toolName, toolArgs);
        } catch (err) {
          result = errorResult(`Tool '${toolName}' failed: ${err?.message || String(err)}`);
        }
        sendResult(id, result);
        return;
      }

      default: {
        sendError(id, -32601, `Method not found: ${method}`);
        return;
      }
    }
  } catch (err) {
    log("Unhandled error handling message:", err?.stack || String(err));
    sendError(id, -32603, `Internal error: ${err?.message || String(err)}`);
  }
}

let buffer = "";
let queue = Promise.resolve();

function enqueueLine(line) {
  const trimmed = line.trim();
  if (!trimmed) return;
  let msg;
  try {
    msg = JSON.parse(trimmed);
  } catch (err) {
    log("Failed to parse JSON-RPC line:", err?.message || String(err));
    sendError(null, -32700, "Parse error");
    return;
  }
  queue = queue.then(() => handleMessage(msg)).catch((err) => {
    log("Queue error:", err?.stack || String(err));
  });
}

process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  buffer += chunk;
  let idx;
  while ((idx = buffer.indexOf("\n")) !== -1) {
    const line = buffer.slice(0, idx);
    buffer = buffer.slice(idx + 1);
    enqueueLine(line);
  }
});

process.stdin.on("end", () => {
  if (buffer.trim().length > 0) {
    enqueueLine(buffer);
    buffer = "";
  }
  queue.finally(() => {
    process.exit(0);
  });
});

process.stdin.on("error", (err) => {
  log("stdin error:", err?.message || String(err));
});

process.stdout.on("error", (err) => {
  log("stdout error:", err?.message || String(err));
});

process.on("uncaughtException", (err) => {
  log("uncaughtException:", err?.stack || String(err));
});

process.on("unhandledRejection", (err) => {
  log("unhandledRejection:", err?.stack || String(err));
});

log(`krita-mcp server started. Bridge URL: ${BRIDGE_URL}`);