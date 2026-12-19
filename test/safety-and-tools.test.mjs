import assert from "node:assert/strict";
import http from "node:http";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const serverPath = path.resolve(__dirname, "../server.mjs");

function readBody(req) {
  return new Promise((resolve) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
  });
}

function sendJson(res, status, obj) {
  const payload = JSON.stringify(obj);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(payload),
  });
  res.end(payload);
}

function startMockBridge() {
  const received = [];
  const server = http.createServer(async (req, res) => {
    const raw = await readBody(req);
    let body = {};
    if (raw) {
      try {
        body = JSON.parse(raw);
      } catch {
        body = { _raw: raw };
      }
    }
    const url = req.url || "/";
    received.push({ method: req.method, url, body });

    const pathname = url.split("?")[0];

    if (req.method === "GET" && pathname === "/health") {
      return sendJson(res, 200, {
        ok: true,
        bridgeVersion: "1.5.0",
        pythonEnabled: false,
        activeRenderJob: null,
        checkpointCount: 2,
      });
    }

    if (req.method === "POST" && pathname === "/project/checkpoint") {
      return sendJson(res, 200, {
        ok: true,
        checkpoint: { id: "cp_0001", path: "/tmp/cp_0001.kra" },
      });
    }

    if (req.method === "POST" && pathname === "/project/history") {
      return sendJson(res, 200, {
        ok: true,
        action: body.action,
        canUndo: true,
        canRedo: false,
      });
    }

    if (req.method === "POST" && pathname === "/project/validate") {
      return sendJson(res, 200, {
        ok: true,
        passed: true,
        checkCount: 2,
        failureCount: 0,
        checks: [],
        failures: [],
      });
    }

    if (req.method === "POST" && pathname === "/canvas/capture") {
      if (body.outPath === "wrapped_legacy") {
        return sendJson(res, 200, {
          ok: true,
          data: {
            path: "wrapped_legacy",
            width: 64,
            height: 64,
            base64Png: "iVBORw0KGgo=",
          },
        });
      }
      return sendJson(res, 200, {
        ok: true,
        path: "/tmp/cap.png",
        width: 128,
        height: 128,
        sourceRegion: body.region || null,
        zoom: body.zoom || null,
        scaling: body.scaling || "smooth",
        base64Png: "iVBORw0KGgo=",
      });
    }

    if (req.method === "POST" && pathname === "/canvas/compare") {
      const out = {
        ok: true,
        action: body.action,
        tag: body.tag || "default",
        changedPixels: 12,
        changedPercent: 0.5,
      };
      if (body.action === "compare") {
        out.base64Png = "iVBORw0KGgo=";
      }
      return sendJson(res, 200, out);
    }

    if (req.method === "POST" && pathname === "/layer/manage") {
      return sendJson(res, 200, {
        ok: true,
        action: body.action,
        siblingOrderBottomToTop: ["bg", "fg"],
      });
    }

    if (req.method === "POST" && pathname === "/layer/transform") {
      return sendJson(res, 200, {
        ok: true,
        layer: body.layerName,
        framesTransformed: [0],
      });
    }

    if (req.method === "POST" && pathname === "/animation/timeline") {
      return sendJson(res, 200, {
        ok: true,
        action: body.action,
        currentFrame: 4,
      });
    }

    if (req.method === "POST" && pathname === "/animation/contact_sheet") {
      return sendJson(res, 200, {
        ok: true,
        path: "/tmp/sheet.png",
        frames: [0, 6, 12],
        base64Png: "iVBORw0KGgo=",
      });
    }

    if (req.method === "POST" && pathname === "/animation/render") {
      return sendJson(res, 200, {
        ok: true,
        async: Boolean(body.async),
        jobId: "render_test123",
        status: body.async ? "running" : "completed",
      });
    }

    if (req.method === "GET" && pathname.startsWith("/animation/render/status")) {
      return sendJson(res, 200, {
        ok: true,
        jobId: "render_test123",
        status: "running",
        percent: 50,
      });
    }

    if (req.method === "POST" && pathname === "/animation/render/cancel") {
      return sendJson(res, 200, {
        ok: true,
        jobId: body.jobId || "render_test123",
        status: "cancelled",
        cancelRequested: true,
      });
    }

    if (req.method === "POST" && pathname === "/python/execute") {
      if (body.code === "BLOCKED") {
        return sendJson(res, 403, {
          ok: false,
          error: "Python code rejected by safety policy",
        });
      }
      return sendJson(res, 200, {
        ok: true,
        status: body.confirmed ? "executed" : "preview_required",
        approvalToken: "tok_abc",
      });
    }

    if (req.method === "POST" && pathname === "/draw/raster") {
      if (body.layerName === "CONFLICT_RENDER") {
        return sendJson(res, 409, {
          ok: false,
          error: "Render job active",
        });
      }
      return sendJson(res, 200, { ok: true });
    }

    return sendJson(res, 404, { ok: false, error: `Unhandled ${req.method} ${url}` });
  });

  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({
        server,
        received,
        url: `http://127.0.0.1:${addr.port}`,
      });
    });
  });
}

function runMcpSession(bridgeUrl, extraEnv, calls) {
  return new Promise((resolve, reject) => {
    const env = { ...process.env, KRITA_BRIDGE_URL: bridgeUrl };
    delete env.KRITA_MCP_ENABLE_PYTHON;
    if (extraEnv) {
      for (const [k, v] of Object.entries(extraEnv)) {
        env[k] = v;
      }
    }

    const child = spawn(process.execPath, [serverPath], {
      env,
      stdio: ["pipe", "pipe", "pipe"],
    });

    const responses = new Map();
    const expectedIds = new Set();
    let buffer = "";
    let stderr = "";
    let settled = false;

    const finish = (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try {
        child.kill("SIGTERM");
      } catch {}
      if (err) reject(err);
      else resolve(responses);
    };

    const timer = setTimeout(() => {
      finish(new Error(`MCP session timeout. stderr=${stderr}`));
    }, 5000);

    child.stderr.on("data", (d) => {
      stderr += d.toString();
    });

    child.on("error", (err) => finish(err));

    child.stdout.on("data", (chunk) => {
      buffer += chunk.toString();
      let idx;
      while ((idx = buffer.indexOf("\n")) !== -1) {
        const line = buffer.slice(0, idx).trim();
        buffer = buffer.slice(idx + 1);
        if (!line) continue;
        let msg;
        try {
          msg = JSON.parse(line);
        } catch {
          continue;
        }
        if (msg && msg.id !== undefined && expectedIds.has(msg.id)) {
          responses.set(msg.id, msg);
          expectedIds.delete(msg.id);
          if (expectedIds.size === 0) {
            finish();
          }
        }
      }
    });

    const write = (obj) => {
      child.stdin.write(JSON.stringify(obj) + "\n");
    };

    write({
      jsonrpc: "2.0",
      id: 1,
      method: "initialize",
      params: {
        protocolVersion: "2024-11-05",
        capabilities: {},
        clientInfo: { name: "test", version: "1.0.0" },
      },
    });
    expectedIds.add(1);

    write({ jsonrpc: "2.0", method: "notifications/initialized", params: {} });

    write({ jsonrpc: "2.0", id: 2, method: "tools/list", params: {} });
    expectedIds.add(2);

    let nextId = 3;
    for (const call of calls) {
      const id = nextId++;
      write({
        jsonrpc: "2.0",
        id,
        method: "tools/call",
        params: { name: call.name, arguments: call.arguments || {} },
      });
      expectedIds.add(id);
    }
  });
}

function getToolResult(resp) {
  assert.ok(resp, "response missing");
  assert.ok(resp.result, `missing result: ${JSON.stringify(resp)}`);
  return resp.result;
}

function getTextContent(result) {
  const content = result.content || [];
  return content
    .filter((c) => c.type === "text")
    .map((c) => c.text)
    .join("\n");
}

function getImageContent(result) {
  const content = result.content || [];
  return content.find((c) => c.type === "image");
}

async function main() {
  const bridge = await startMockBridge();
  try {
    // Suite 1: Default (Python disabled)
    {
      const calls = [
        { name: "krita_execute_python", arguments: { code: "print(1)" } },
        {
          name: "krita_capture_canvas",
          arguments: { region: { x: 0, y: 0, width: 10, height: 10 }, zoom: 4, scaling: "nearest" },
        },
        { name: "krita_capture_canvas", arguments: { outPath: "wrapped_legacy" } },
        { name: "krita_compare_canvas", arguments: { action: "snapshot_before", tag: "t1" } },
        { name: "krita_compare_canvas", arguments: { action: "compare", tag: "t1" } },
        { name: "krita_contact_sheet", arguments: { frames: [0, 6, 12] } },
        { name: "krita_checkpoint", arguments: {} },
        { name: "krita_history", arguments: { action: "undo" } },
        { name: "krita_validate_project", arguments: {} },
        { name: "krita_manage_layer", arguments: { action: "reorder" } },
        { name: "krita_transform_layer", arguments: { layerName: "fg" } },
        { name: "krita_timeline_control", arguments: { action: "get_status" } },
        { name: "krita_render_animation", arguments: { async: true } },
        { name: "krita_render_status", arguments: { jobId: "render_test123" } },
        { name: "krita_render_cancel", arguments: { jobId: "render_test123" } },
        { name: "krita_draw_raster", arguments: { layerName: "CONFLICT_RENDER" } },
      ];

      const responses = await runMcpSession(bridge.url, {}, calls);

      const listResp = responses.get(2);
      const tools = listResp.result.tools;
      assert.equal(tools.length, 53, "expected 53 tools in default mode");
      assert.ok(
        !tools.some((t) => t.name === "krita_execute_python"),
        "krita_execute_python must not be listed when python disabled"
      );

      // Python call must be rejected locally and never hit bridge
      const pyResp = getToolResult(responses.get(3));
      assert.equal(pyResp.isError, true);
      assert.match(getTextContent(pyResp), /KRITA_MCP_ENABLE_PYTHON=1/);
      assert.ok(
        !bridge.received.some((r) => r.url.startsWith("/python/execute")),
        "python endpoint must not be called when disabled"
      );

      // Capture with region/zoom/scaling
      const capResp = getToolResult(responses.get(4));
      assert.ok(!capResp.isError, "capture should succeed");
      const capText = getTextContent(capResp);
      assert.match(capText, /128/);
      const capImg = getImageContent(capResp);
      assert.ok(capImg, "capture should include image content");
      assert.equal(capImg.mimeType, "image/png");
      assert.equal(capImg.data, "iVBORw0KGgo=");

      const capCall = bridge.received.find(
        (r) => r.method === "POST" && r.url === "/canvas/capture" && r.body.zoom === 4
      );
      assert.ok(capCall, "capture request should hit bridge with zoom=4");
      assert.equal(capCall.body.scaling, "nearest");
      assert.deepEqual(capCall.body.region, { x: 0, y: 0, width: 10, height: 10 });

      // Capture wrapped legacy
      const legacyResp = getToolResult(responses.get(5));
      assert.ok(!legacyResp.isError, "legacy capture should succeed");
      const legacyImg = getImageContent(legacyResp);
      assert.ok(legacyImg, "legacy capture should unwrap nested .data and include image");
      assert.equal(legacyImg.data, "iVBORw0KGgo=");

      // Compare snapshot_before (no image) and compare (image)
      const snapResp = getToolResult(responses.get(6));
      assert.ok(!snapResp.isError);
      const snapCall = bridge.received.find(
        (r) => r.url === "/canvas/compare" && r.body.action === "snapshot_before"
      );
      assert.ok(snapCall, "snapshot_before should hit bridge");
      assert.equal(snapCall.body.tag, "t1");

      const cmpResp = getToolResult(responses.get(7));
      assert.ok(!cmpResp.isError);
      const cmpImg = getImageContent(cmpResp);
      assert.ok(cmpImg, "compare should include inline image");
      assert.equal(cmpImg.data, "iVBORw0KGgo=");

      // Contact sheet
      const sheetResp = getToolResult(responses.get(8));
      assert.ok(!sheetResp.isError);
      const sheetImg = getImageContent(sheetResp);
      assert.ok(sheetImg, "contact sheet should include inline image");
      assert.equal(sheetImg.data, "iVBORw0KGgo=");
      const sheetCall = bridge.received.find((r) => r.url === "/animation/contact_sheet");
      assert.ok(sheetCall, "contact sheet should hit bridge");

      // Checkpoint
      const cpResp = getToolResult(responses.get(9));
      assert.ok(!cpResp.isError);
      assert.ok(bridge.received.some((r) => r.url === "/project/checkpoint"));

      // History
      const histResp = getToolResult(responses.get(10));
      assert.ok(!histResp.isError);
      const histCall = bridge.received.find((r) => r.url === "/project/history");
      assert.ok(histCall);
      assert.equal(histCall.body.action, "undo");

      // Validate
      const valResp = getToolResult(responses.get(11));
      assert.ok(!valResp.isError);
      assert.ok(bridge.received.some((r) => r.url === "/project/validate"));

      // Manage layer reorder
      const layerResp = getToolResult(responses.get(12));
      assert.ok(!layerResp.isError);
      const layerCall = bridge.received.find((r) => r.url === "/layer/manage");
      assert.ok(layerCall);
      assert.equal(layerCall.body.action, "reorder");

      // Transform layer
      const xformResp = getToolResult(responses.get(13));
      assert.ok(!xformResp.isError);
      const xformCall = bridge.received.find((r) => r.url === "/layer/transform");
      assert.ok(xformCall);
      assert.equal(xformCall.body.layerName, "fg");

      // Timeline get_status
      const tlResp = getToolResult(responses.get(14));
      assert.ok(!tlResp.isError);
      const tlCall = bridge.received.find((r) => r.url === "/animation/timeline");
      assert.ok(tlCall);
      assert.equal(tlCall.body.action, "get_status");

      // Render async
      const renderResp = getToolResult(responses.get(15));
      assert.ok(!renderResp.isError);
      const renderCall = bridge.received.find((r) => r.url === "/animation/render");
      assert.ok(renderCall);
      assert.equal(renderCall.body.async, true);

      // Render status
      const statusResp = getToolResult(responses.get(16));
      assert.ok(!statusResp.isError);
      assert.ok(
        bridge.received.some(
          (r) => r.method === "GET" && r.url.startsWith("/animation/render/status")
        )
      );

      // Render cancel
      const cancelResp = getToolResult(responses.get(17));
      assert.ok(!cancelResp.isError);
      const cancelCall = bridge.received.find((r) => r.url === "/animation/render/cancel");
      assert.ok(cancelCall);
      assert.equal(cancelCall.body.jobId, "render_test123");

      // 409 conflict
      const conflictResp = getToolResult(responses.get(18));
      assert.equal(conflictResp.isError, true);
      assert.match(getTextContent(conflictResp), /HTTP 409/);

      console.log("[PASS] Suite 1: default mode (python disabled, 36 tools, safety + tools)");
    }

    // Suite 2: Opt-in Python enabled
    {
      const calls = [
        {
          name: "krita_execute_python",
          arguments: { code: "print('hi')", confirmed: false, approvalToken: "tok_abc" },
        },
        {
          name: "krita_execute_python",
          arguments: { code: "print('hi')", confirmed: true, approvalToken: "tok_abc" },
        },
        {
          name: "krita_execute_python",
          arguments: { code: "BLOCKED", confirmed: true },
        },
      ];

      const responses = await runMcpSession(
        bridge.url,
        { KRITA_MCP_ENABLE_PYTHON: "1" },
        calls
      );

      const listResp = responses.get(2);
      const tools = listResp.result.tools;
      assert.equal(tools.length, 54, "expected 54 tools when python enabled");
      assert.ok(
        tools.some((t) => t.name === "krita_execute_python"),
        "krita_execute_python must be listed when python enabled"
      );

      const previewResp = getToolResult(responses.get(3));
      assert.ok(!previewResp.isError, "preview call should succeed");
      assert.match(getTextContent(previewResp), /preview_required/);

      const execResp = getToolResult(responses.get(4));
      assert.ok(!execResp.isError, "executed call should succeed");
      assert.match(getTextContent(execResp), /executed/);

      const pyCalls = bridge.received.filter((r) => r.url === "/python/execute");
      assert.ok(pyCalls.length >= 2, "python endpoint should be hit");
      const previewCall = pyCalls.find((r) => r.body.code === "print('hi')" && r.body.confirmed === false);
      assert.ok(previewCall, "preview call should forward confirmed=false");
      assert.equal(previewCall.body.approvalToken, "tok_abc");
      const execCall = pyCalls.find((r) => r.body.code === "print('hi')" && r.body.confirmed === true);
      assert.ok(execCall, "exec call should forward confirmed=true");

      const blockedResp = getToolResult(responses.get(5));
      assert.equal(blockedResp.isError, true);
      assert.match(getTextContent(blockedResp), /HTTP 403/);

      console.log("[PASS] Suite 2: opt-in python enabled (37 tools, forwarding, 403 handling)");
    }

    console.log("[PASS] safety-and-tools.test.mjs completed successfully");
  } finally {
    await new Promise((resolve) => bridge.server.close(resolve));
  }
}

main().catch((err) => {
  console.error("[FAIL]", err);
  process.exit(1);
});