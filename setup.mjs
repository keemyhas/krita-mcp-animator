#!/usr/bin/env node
/**
 * One-Command Plug-and-Play Installer for krita-mcp-animator
 * Works via:
 *   node setup.mjs
 *   npx github:keemyhas/krita-mcp-animator --setup
 *
 * Flags:
 *   --dry-run      Preview all actions without modifying any files
 *   --no-mcp       Skip patching existing MCP client configs
 *   --no-skill     Skip installing the bundled Agent Skill
 *   --check        Check installation health (Krita plugin, ffmpeg, live bridge)
 */

import fs from "node:fs";
import { createHash } from "node:crypto";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const HOME = os.homedir();
const PLATFORM = process.platform;

function getKritaPaths() {
  if (PLATFORM === "win32") {
    const appData = process.env.APPDATA || path.join(HOME, "AppData", "Roaming");
    const localAppData = process.env.LOCALAPPDATA || path.join(HOME, "AppData", "Local");
    return {
      pykritaDir: path.join(appData, "krita", "pykrita"),
      kritarcPath: path.join(localAppData, "kritarc"),
    };
  }
  if (PLATFORM === "darwin") {
    return {
      pykritaDir: path.join(HOME, "Library", "Application Support", "krita", "pykrita"),
      kritarcPath: path.join(HOME, "Library", "Preferences", "kritarc"),
    };
  }
  const xdgData = process.env.XDG_DATA_HOME || path.join(HOME, ".local", "share");
  const xdgConfig = process.env.XDG_CONFIG_HOME || path.join(HOME, ".config");
  return {
    pykritaDir: path.join(xdgData, "krita", "pykrita"),
    kritarcPath: path.join(xdgConfig, "kritarc"),
  };
}

function getMcpConfigCandidates() {
  const candidates = [
    { name: "Antigravity", file: path.join(HOME, ".gemini", "antigravity", "mcp_config.json"), key: "mcpServers" },
    { name: "Cursor", file: path.join(HOME, ".cursor", "mcp.json"), key: "mcpServers" },
  ];
  if (PLATFORM === "win32") {
    const appData = process.env.APPDATA || path.join(HOME, "AppData", "Roaming");
    candidates.push({
      name: "Claude Desktop",
      file: path.join(appData, "Claude", "claude_desktop_config.json"),
      key: "mcpServers",
    });
  } else if (PLATFORM === "darwin") {
    candidates.push({
      name: "Claude Desktop",
      file: path.join(HOME, "Library", "Application Support", "Claude", "claude_desktop_config.json"),
      key: "mcpServers",
    });
  } else {
    candidates.push({
      name: "Claude Desktop",
      file: path.join(HOME, ".config", "Claude", "claude_desktop_config.json"),
      key: "mcpServers",
    });
  }
  return candidates;
}

function getSkillRootCandidates() {
  return [
    { name: "Antigravity Global Skills", dir: path.join(HOME, ".gemini", "config", "skills") },
    { name: "Claude Code Skills", dir: path.join(HOME, ".claude", "skills") },
    { name: "Generic Agent Skills", dir: path.join(HOME, ".agents", "skills") },
  ];
}

function copyRecursive(src, dest, dryRun) {
  if (dryRun) return;
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.cpSync(src, dest, { recursive: true, force: true });
}

function enablePluginInKritarc(kritarcPath, dryRun) {
  const line = "enable_krita_mcp_bridge=true";
  if (!fs.existsSync(kritarcPath)) {
    if (!dryRun) {
      fs.mkdirSync(path.dirname(kritarcPath), { recursive: true });
      fs.writeFileSync(kritarcPath, `[python]\n${line}\n`, "utf8");
    }
    return "created";
  }
  const raw = fs.readFileSync(kritarcPath, "utf8");
  if (/^enable_krita_mcp_bridge=true\r?$/m.test(raw)) {
    return "already_enabled";
  }
  let next;
  if (/^enable_krita_mcp_bridge=/m.test(raw)) {
    next = raw.replace(/^enable_krita_mcp_bridge=.*$/m, line);
  } else if (/^\[python\]/m.test(raw)) {
    next = raw.replace(/^\[python\]/m, `[python]\n${line}`);
  } else {
    next = `${raw.replace(/\s*$/, "")}\n\n[python]\n${line}\n`;
  }
  if (!dryRun) {
    fs.writeFileSync(kritarcPath, next, "utf8");
  }
  return "updated";
}

function installPermanentRuntime(dryRun) {
  // If invoked via ephemeral npx cache, install a permanent copy at ~/.krita-mcp-animator
  const isNpxCache =
    __dirname.toLowerCase().includes("_npx") ||
    __dirname.toLowerCase().includes("npm-cache");
  if (!isNpxCache) {
    return path.join(__dirname, "server.mjs");
  }
  const permDir = path.join(HOME, ".krita-mcp-animator");
  const permServer = path.join(permDir, "server.mjs");
  if (!dryRun) {
    fs.mkdirSync(permDir, { recursive: true });
    fs.copyFileSync(path.join(__dirname, "server.mjs"), permServer);
    fs.copyFileSync(path.join(__dirname, "package.json"), path.join(permDir, "package.json"));
    const srcRefs = path.join(__dirname, "skills", "krita-mcp-animator", "references");
    if (fs.existsSync(srcRefs)) {
      fs.cpSync(srcRefs, path.join(permDir, "skills", "krita-mcp-animator", "references"), {
        recursive: true,
        force: true,
      });
    }
  }
  return permServer;
}

async function runCheck() {
  const { pykritaDir, kritarcPath } = getKritaPaths();
  const pluginInstalled =
    fs.existsSync(path.join(pykritaDir, "krita_mcp_bridge.desktop")) &&
    fs.existsSync(path.join(pykritaDir, "krita_mcp_bridge", "bridge.py"));
  let pluginEnabled = false;
  if (fs.existsSync(kritarcPath)) {
    pluginEnabled = /^enable_krita_mcp_bridge=true\r?$/m.test(fs.readFileSync(kritarcPath, "utf8"));
  }
  let ffmpegOk = false;
  try {
    execFileSync("ffmpeg", ["-version"], { stdio: "pipe" });
    ffmpegOk = true;
  } catch {
    ffmpegOk = false;
  }
  let bridgeHealth = null;
  try {
    const r = await fetch("http://127.0.0.1:5678/health", { signal: AbortSignal.timeout(2000) });
    if (r.ok) bridgeHealth = await r.json();
  } catch {
    bridgeHealth = null;
  }

  // Freshness guard: installed plugin copy must match repo sources, and the
  // expected MCP tool counts are derived from server.mjs itself. (Stale
  // plugin/registry copies fail silently otherwise - hit repeatedly in prod.)
  const hashFile = (p) => createHash("sha256").update(fs.readFileSync(p)).digest("hex");
  const stalePluginFiles = [];
  const missingPluginFiles = [];
  const srcDir = path.join(__dirname, "krita_plugin", "krita_mcp_bridge");
  const dstDir = path.join(pykritaDir, "krita_mcp_bridge");
  if (fs.existsSync(srcDir)) {
    for (const f of fs.readdirSync(srcDir)) {
      if (!f.endsWith(".py")) continue;
      const dst = path.join(dstDir, f);
      if (!fs.existsSync(dst)) missingPluginFiles.push(f);
      else if (hashFile(path.join(srcDir, f)) !== hashFile(dst)) stalePluginFiles.push(f);
    }
  }
  const pluginFresh = pluginInstalled && stalePluginFiles.length === 0 && missingPluginFiles.length === 0;
  let expectedToolsDefault = null;
  let expectedToolsWithPython = null;
  try {
    const src = fs.readFileSync(path.join(__dirname, "server.mjs"), "utf8");
    const total = (src.match(/name: "krita_/g) || []).length;
    if (total > 0) {
      expectedToolsWithPython = total;
      expectedToolsDefault = total - 1; // opt-in python tool hidden by default
    }
  } catch {
    expectedToolsDefault = null;
    expectedToolsWithPython = null;
  }

  console.log(
    JSON.stringify(
      {
        nodeVersion: process.version,
        platform: PLATFORM,
        pluginInstalled,
        pykritaDir,
        pluginEnabledInKritarc: pluginEnabled,
        ffmpegAvailable: ffmpegOk,
        pluginFresh,
        stalePluginFiles,
        missingPluginFiles,
        expectedToolsDefault,
        expectedToolsWithPython,
        registryNote:
          "MCP clients cache the tool list at session start; if your client shows fewer tools than expected, restart the client session. Plugin code loads at Krita start; if stalePluginFiles is non-empty, reinstall the plugin and restart Krita.",
        liveBridge: bridgeHealth || "not_running (launch or restart Krita)",
      },
      null,
      2
    )
  );
}

export async function runSetup(argv = process.argv.slice(2)) {
  const dryRun = argv.includes("--dry-run");
  const skipMcp = argv.includes("--no-mcp");
  const skipSkill = argv.includes("--no-skill");
  const checkOnly = argv.includes("--check");

  if (checkOnly) {
    await runCheck();
    return;
  }

  console.log(`\n=== Krita MCP Animator Setup ${dryRun ? "(DRY RUN) " : ""}===\n`);

  // 1. Install Krita Python Bridge plugin + pre-enable in kritarc
  const { pykritaDir, kritarcPath } = getKritaPaths();
  const srcDesktop = path.join(__dirname, "krita_plugin", "krita_mcp_bridge.desktop");
  const srcPkg = path.join(__dirname, "krita_plugin", "krita_mcp_bridge");

  copyRecursive(srcDesktop, path.join(pykritaDir, "krita_mcp_bridge.desktop"), dryRun);
  copyRecursive(srcPkg, path.join(pykritaDir, "krita_mcp_bridge"), dryRun);
  const rcStatus = enablePluginInKritarc(kritarcPath, dryRun);
  console.log(`[1/3] Krita plugin -> ${pykritaDir}`);
  console.log(`      Pre-enabled in ${kritarcPath} (${rcStatus})`);

  // 2. Resolve stable server.mjs path & register in detected MCP clients
  const serverPath = installPermanentRuntime(dryRun);
  const patchedClients = [];
  if (!skipMcp) {
    for (const c of getMcpConfigCandidates()) {
      if (!fs.existsSync(c.file)) continue;
      try {
        const raw = fs.readFileSync(c.file, "utf8");
        const cfg = JSON.parse(raw);
        cfg[c.key] = cfg[c.key] || {};
        cfg[c.key].krita = { command: "node", args: [serverPath] };
        if (!dryRun) {
          fs.copyFileSync(c.file, `${c.file}.bak`);
          fs.writeFileSync(c.file, JSON.stringify(cfg, null, 2) + "\n", "utf8");
        }
        patchedClients.push(`${c.name} (${c.file})`);
      } catch (err) {
        console.log(`      Skipped ${c.name}: could not parse ${c.file} (${err.message})`);
      }
    }
    if (patchedClients.length > 0) {
      console.log(`[2/3] Registered "krita" MCP server in:`);
      for (const p of patchedClients) console.log(`      - ${p}`);
    } else {
      console.log(`[2/3] No existing MCP client config auto-detected. Add this to your MCP config:`);
      console.log(JSON.stringify({ mcpServers: { krita: { command: "node", args: [serverPath] } } }, null, 2));
    }
  } else {
    console.log(`[2/3] Skipped MCP client config (--no-mcp). Server path: ${serverPath}`);
  }

  // 3. Install bundled Agent Skill into detected skill roots
  const installedSkills = [];
  if (!skipSkill) {
    const srcSkill = path.join(__dirname, "skills", "krita-mcp-animator");
    if (fs.existsSync(srcSkill)) {
      for (const root of getSkillRootCandidates()) {
        if (!fs.existsSync(root.dir)) continue;
        const dest = path.join(root.dir, "krita-mcp-animator");
        copyRecursive(srcSkill, dest, dryRun);
        installedSkills.push(`${root.name} (${dest})`);
      }
    }
    if (installedSkills.length > 0) {
      console.log(`[3/3] Installed bundled Agent Skill + 4 Krita craft references into:`);
      for (const s of installedSkills) console.log(`      - ${s}`);
    } else {
      console.log(`[3/3] Optional Agent Skill available at: ${path.join(__dirname, "skills", "krita-mcp-animator")}`);
    }
  } else {
    console.log(`[3/3] Skipped Agent Skill installation (--no-skill).`);
  }

  console.log(`\nDone! Next steps:`);
  console.log(`  1. Launch (or restart) Krita — 'Krita MCP Bridge' is pre-enabled.`);
  console.log(`  2. Reload MCP servers (or open a new chat) in your AI client.`);
  console.log(`  3. Verify anytime with: node "${path.join(__dirname, "setup.mjs")}" --check\n`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(__filename)) {
  await runSetup(process.argv.slice(2));
}
