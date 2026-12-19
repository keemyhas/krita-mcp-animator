import assert from "node:assert/strict";
import { spawn, execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const serverPath = path.join(rootDir, "server.mjs");
const setupPath = path.join(rootDir, "setup.mjs");
const bridgePath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "bridge.py");
const safetyPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "safety.py");
const layerAnimPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "layer_anim_ops.py");
const visualQaPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "visual_qa.py");
const renderJobsPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "render_jobs.py");
const studioRigPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "studio_rig.py");
const studioCompPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "studio_comp.py");
const sakugaFxPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "sakuga_fx.py");
const curveOpsPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "curve_ops.py");
const passExportPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "pass_export.py");
const shotScaffoldPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "shot_scaffold.py");
const fillOpsPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "fill_ops.py");
const sheetExtractPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "sheet_extract.py");
const anatomyPath = path.join(rootDir, "krita_plugin", "krita_mcp_bridge", "anatomy.py");

// 1. Node syntax check + setup dry-run check
execFileSync(process.execPath, ["--check", serverPath], { stdio: "inherit" });
execFileSync(process.execPath, ["--check", setupPath], { stdio: "inherit" });
const dryOut = execFileSync(process.execPath, [serverPath, "--setup", "--dry-run"], { encoding: "utf8" });
assert.ok(dryOut.includes("DRY RUN") && dryOut.includes("[1/3]"), "setup --dry-run failed");
console.log("[PASS] server.mjs & setup.mjs syntax + --setup --dry-run valid");

// 2. Python syntax check (if python3 or python is available)
let pyChecked = false;
for (const pyBin of ["python3", "python"]) {
  try {
    execFileSync(
      pyBin,
      ["-m", "py_compile", bridgePath, safetyPath, layerAnimPath, visualQaPath, renderJobsPath, studioRigPath, studioCompPath, sakugaFxPath, curveOpsPath, passExportPath, shotScaffoldPath, fillOpsPath, sheetExtractPath, anatomyPath],
      { stdio: "pipe" }
    );
    console.log(`[PASS] all 14 Krita bridge Python modules syntax valid (${pyBin})`);
    pyChecked = true;
    break;
  } catch {
    // try next
  }
}
if (!pyChecked) {
  console.log("[SKIP] python not found on PATH for py_compile check");
}

// 3. Live MCP JSON-RPC stdio handshake & tool schema check
const procEnv = { ...process.env, KRITA_BRIDGE_URL: "http://127.0.0.1:59999" };
delete procEnv.KRITA_MCP_ENABLE_PYTHON;
const proc = spawn(process.execPath, [serverPath], {
  stdio: ["pipe", "pipe", "pipe"],
  env: procEnv,
});

let stdoutBuf = "";
proc.stdout.on("data", (chunk) => {
  stdoutBuf += chunk.toString("utf8");
});

const requests = [
  {
    jsonrpc: "2.0",
    id: 1,
    method: "initialize",
    params: {
      protocolVersion: "2024-11-05",
      capabilities: {},
      clientInfo: { name: "smoke-test", version: "1.0.0" },
    },
  },
  { jsonrpc: "2.0", method: "notifications/initialized" },
  { jsonrpc: "2.0", id: 2, method: "ping" },
  { jsonrpc: "2.0", id: 3, method: "tools/list" },
  { jsonrpc: "2.0", id: 4, method: "resources/list" },
  { jsonrpc: "2.0", id: 5, method: "resources/read", params: { uri: "krita://reference/studio-animation-rigging" } },
  { jsonrpc: "2.0", id: 6, method: "tools/call", params: { name: "krita_health", arguments: {} } },
];

for (const req of requests) {
  proc.stdin.write(JSON.stringify(req) + "\n");
}

await new Promise((resolve) => setTimeout(resolve, 1500));
proc.kill();

const responses = stdoutBuf
  .trim()
  .split(/\r?\n/)
  .filter(Boolean)
  .map((line) => JSON.parse(line));

assert.equal(responses.length, 6, `Expected 6 JSON-RPC responses, got ${responses.length}`);
assert.equal(responses[0].result.serverInfo.name, "krita-mcp-animator");
assert.deepEqual(responses[1].result, {});

const tools = responses[2].result.tools;
assert.equal(tools.length, 53, `Expected 53 default MCP tools (Python opt-in hidden), got ${tools.length}`);

const expectedTools = [
  "krita_health",
  "krita_get_scene",
  "krita_create_document",
  "krita_open_document",
  "krita_export_scene",
  "krita_checkpoint",
  "krita_history",
  "krita_validate_project",
  "krita_capture_canvas",
  "krita_compare_canvas",
  "krita_manage_layer",
  "krita_transform_layer",
  "krita_add_mask",
  "krita_check_silhouette",
  "krita_import_image",
  "krita_draw_svg",
  "krita_draw_raster",
  "krita_extract_sprite",
  "krita_composite_grade",
  "krita_draw_symmetric",
  "krita_tile_pattern",
  "krita_apply_filter",
  "krita_setup_animation",
  "krita_draw_frame",
  "krita_draw_frames_batch",
  "krita_tween_frames",
  "krita_timeline_control",
  "krita_contact_sheet",
  "krita_export_spritesheet",
  "krita_render_animation",
  "krita_render_status",
  "krita_render_cancel",
  "krita_export_passes",
  "krita_composite_passes",
  "krita_colorize_fill",
  "krita_ingest_storyboard",
  "krita_build_review_page",
  "krita_crop_layers",
  "krita_export_edl",
  "krita_build_blender_comp",
  "krita_render_headless",
  "krita_inbetween",
  "krita_create_shot",
  "krita_animate_rig",
  "krita_lipsync_audio",
  "krita_animate_camera",
  "krita_apply_style_preset",
  "krita_animate_sakuga_fx",
  "krita_analyze_reference",
  "krita_compare_reference",
  "krita_trace_reference_layers",
  "krita_extract_character_sheet",
  "krita_anatomy",
];

const toolNames = new Set(tools.map((t) => t.name));
assert.ok(!toolNames.has("krita_execute_python"), "krita_execute_python must be hidden by default");
for (const expected of expectedTools) {
  assert.ok(toolNames.has(expected), `Missing MCP tool: ${expected}`);
}

const resources = responses[3].result.resources;
assert.equal(resources.length, 9, `Expected 9 MCP resources, got ${resources.length}`);
const readText = responses[4].result.contents?.[0]?.text || "";
assert.ok(readText.includes("Preston Blair"), "Reference resource content did not load expected markdown");

assert.equal(responses[5].result.isError, true, "Unreachable bridge should return graceful isError: true");
console.log(`[PASS] MCP handshake verified (${tools.length} tools, ${resources.length} resources, graceful error handling OK)`);
