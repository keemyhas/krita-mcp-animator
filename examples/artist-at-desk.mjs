import { setTimeout as sleep } from 'node:timers/promises';

const BASE = 'http://127.0.0.1:5678';

async function post(path, body) {
  const res = await fetch(BASE + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  if (res.status !== 200) {
    const txt = await res.text().catch(() => '');
    throw new Error(`POST ${path} failed with status ${res.status}: ${txt}`);
  }
  return res.json();
}

const W = 1280;
const H = 720;
const FRAMES = 24;
const FPS = 12;

// ---------- helpers ----------
const hex = (r, g, b, a = 1) => {
  const c = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0');
  const aa = Math.max(0, Math.min(255, Math.round(a * 255))).toString(16).padStart(2, '0');
  return `#${c(r)}${c(g)}${c(b)}${aa}`;
};

// ---------- static background ----------
function buildStudioBG() {
  const cmds = [];

  // Wall gradient
  cmds.push({
    type: 'linear_gradient', x1: 0, y1: 0, x2: 0, y2: H,
    stops: [[0, '#12162EFF'], [1, '#1E1B3AFF']],
    rect: [0, 0, W, H]
  });

  // ---- Window (left) ----
  const wx = 70, wy = 65, ww = 280, wh = 250;
  // night sky
  cmds.push({
    type: 'linear_gradient', x1: wx, y1: wy, x2: wx, y2: wy + wh,
    stops: [[0, '#0B1030FF'], [0.6, '#1B2A5EFF'], [1, '#2A3A78FF']],
    rect: [wx, wy, ww, wh]
  });
  // stars
  const stars = [
    [110, 100, 2], [150, 130, 1.5], [200, 95, 2], [250, 140, 1.5],
    [300, 110, 2], [130, 180, 1.5], [280, 200, 1.5], [180, 220, 2],
    [320, 170, 1.5], [95, 240, 1.5], [230, 260, 1.5], [160, 160, 1]
  ];
  for (const [sx, sy, sr] of stars) {
    cmds.push({ type: 'ellipse', x: sx - sr, y: sy - sr, w: sr * 2, h: sr * 2, fill: '#F8FAFCEE' });
  }
  // crescent moon
  cmds.push({ type: 'ellipse', x: 250, y: 110, w: 46, h: 46, fill: '#FDE68A' });
  cmds.push({ type: 'ellipse', x: 262, y: 104, w: 42, h: 42, fill: '#0B1030' });
  // window frame
  cmds.push({ type: 'rect', x: wx, y: wy, w: ww, h: wh, fill: null, stroke: '#0A0C1A', strokeWidth: 10 });
  // muntins
  cmds.push({ type: 'rect', x: wx + ww / 2 - 4, y: wy, w: 8, h: wh, fill: '#0A0C1A' });
  cmds.push({ type: 'rect', x: wx, y: wy + wh / 2 - 4, w: ww, h: 8, fill: '#0A0C1A' });
  // sill
  cmds.push({ type: 'rect', x: wx - 14, y: wy + wh, w: ww + 28, h: 14, radius: 4, fill: '#0A0C1A' });

  // ---- Desk surface ----
  cmds.push({
    type: 'linear_gradient', x1: 0, y1: 500, x2: 0, y2: H,
    stops: [[0, '#3E2723FF'], [1, '#261714FF']],
    rect: [0, 500, W, H - 500]
  });
  // highlight edge
  cmds.push({ type: 'rect', x: 0, y: 500, w: W, h: 4, fill: '#6B4A3A' });

  // ---- Desk lamp (far right) ----
  // glow cone
  cmds.push({
    type: 'radial_gradient', cx: 1090, cy: 440, radius: 290,
    stops: [[0, '#FBBF2450'], [0.45, '#FBBF2422'], [1, '#FBBF2400']]
  });
  // lamp base
  cmds.push({ type: 'rect', x: 1090, y: 470, w: 70, h: 14, radius: 6, fill: '#2A2D3E' });
  // lamp arm
  cmds.push({ type: 'polyline', points: [[1125, 470], [1125, 380], [1085, 340]], stroke: '#3A3F55', strokeWidth: 8, cap: 'round' });
  // lamp shade
  cmds.push({ type: 'polygon', points: [[1050, 340], [1120, 340], [1105, 300], [1065, 300]], fill: '#F59E0B' });
  cmds.push({ type: 'ellipse', x: 1058, y: 336, w: 54, h: 14, fill: '#FDE68A' });

  // ---- Monitor ----
  const mx = 560, my = 120, mw = 460, mh = 300;
  // stand
  cmds.push({ type: 'rect', x: mx + mw / 2 - 22, y: my + mh, w: 44, h: 80, fill: '#1A1E30' });
  cmds.push({ type: 'rect', x: mx + mw / 2 - 70, y: 500 - 14, w: 140, h: 14, radius: 6, fill: '#1A1E30' });
  // bezel
  cmds.push({ type: 'rect', x: mx, y: my, w: mw, h: mh, radius: 14, fill: '#1F2438' });
  // screen area
  cmds.push({ type: 'rect', x: mx + 10, y: my + 10, w: mw - 20, h: mh - 20, radius: 8, fill: '#2A2D3E' });

  // Krita top menu bar
  cmds.push({ type: 'rect', x: mx + 10, y: my + 10, w: mw - 20, h: 26, fill: '#232636' });
  // menu text dots
  for (let i = 0; i < 5; i++) {
    cmds.push({ type: 'rect', x: mx + 22 + i * 34, y: my + 20, w: 22, h: 6, radius: 3, fill: '#4B5168' });
  }

  // Left tool dock
  cmds.push({ type: 'rect', x: mx + 10, y: my + 36, w: 44, h: mh - 46, fill: '#232636' });
  const toolColors = ['#F87171', '#FBBF24', '#34D399', '#60A5FA', '#A78BFA', '#F472B6', '#22D3EE', '#FACC15'];
  for (let i = 0; i < 8; i++) {
    cmds.push({
      type: 'rect', x: mx + 18, y: my + 46 + i * 30, w: 28, h: 22, radius: 4,
      fill: toolColors[i]
    });
  }

  // Right layer docker
  const lx = mx + mw - 10 - 110;
  cmds.push({ type: 'rect', x: lx, y: my + 36, w: 110, h: mh - 46, fill: '#232636' });
  for (let i = 0; i < 4; i++) {
    cmds.push({
      type: 'rect', x: lx + 8, y: my + 46 + i * 34, w: 94, h: 26, radius: 4,
      fill: i === 0 ? '#3B4A6B' : '#2E3348'
    });
    cmds.push({ type: 'rect', x: lx + 14, y: my + 54 + i * 34, w: 40, h: 8, radius: 3, fill: '#5B6480' });
  }

  // Painting canvas (light cream)
  const cx = 635, cy = 165, cw = 285, ch = 205;
  cmds.push({ type: 'rect', x: cx, y: cy, w: cw, h: ch, radius: 4, fill: '#FDF6E3' });

  // Cute landscape sketch on canvas
  // sky wash
  cmds.push({
    type: 'linear_gradient', x1: cx, y1: cy, x2: cx, y2: cy + ch * 0.6,
    stops: [[0, '#BFE3F5AA'], [1, '#FDF6E300']],
    rect: [cx, cy, cw, ch * 0.6]
  });
  // sun
  cmds.push({ type: 'ellipse', x: cx + 200, y: cy + 30, w: 44, h: 44, fill: '#FCD34D' });
  // hills
  cmds.push({
    type: 'polygon',
    points: [[cx, cy + ch], [cx, cy + 130], [cx + 70, cy + 90], [cx + 150, cy + 130], [cx + 220, cy + 100], [cx + cw, cy + 140], [cx + cw, cy + ch]],
    fill: '#86C06C'
  });
  cmds.push({
    type: 'polygon',
    points: [[cx, cy + ch], [cx, cy + 160], [cx + 90, cy + 130], [cx + 180, cy + 160], [cx + cw, cy + 150], [cx + cw, cy + ch]],
    fill: '#5FA85A'
  });
  // little tree
  cmds.push({ type: 'rect', x: cx + 60, y: cy + 130, w: 8, h: 30, fill: '#7C4A2D' });
  cmds.push({ type: 'ellipse', x: cx + 44, y: cy + 100, w: 40, h: 40, fill: '#3F8F4A' });

  // ---- Drawing tablet ----
  cmds.push({
    type: 'polygon',
    points: [[590, 545], [850, 545], [870, 605], [570, 605]],
    fill: '#1E2235'
  });
  cmds.push({
    type: 'polygon',
    points: [[600, 552], [840, 552], [856, 598], [584, 598]],
    fill: '#2A2F48'
  });
  // cyan LED
  cmds.push({ type: 'ellipse', x: 838, y: 588, w: 8, h: 8, fill: '#22D3EE' });

  // ---- Coffee mug (on desk between tablet and lamp) ----
  cmds.push({ type: 'rect', x: 935, y: 468, w: 62, h: 72, radius: 8, fill: '#D97757' });
  cmds.push({ type: 'ellipse', x: 935, y: 460, w: 62, h: 18, fill: '#B85C3E' });
  cmds.push({ type: 'ellipse', x: 943, y: 464, w: 46, h: 10, fill: '#3B2416' });
  // handle
  cmds.push({ type: 'polyline', points: [[997, 488], [1017, 498], [1017, 518], [997, 528]], stroke: '#D97757', strokeWidth: 8, cap: 'round' });

  // ---- HUD caption ----
  cmds.push({
    type: 'text', x: 40, y: 690, text: 'KRITA MCP  •  LIVE 2D ANIMATION',
    color: '#CBD5E199', font: 'Segoe UI', size: 14, bold: false
  });

  return cmds;
}

// ---------- animated frame ----------
function buildArtistFrame(f) {
  const cmds = [];
  const t = (f / FRAMES) * Math.PI * 2;
  const bob = Math.sin(t) * 3.5;

  // ---- Chair back ----
  cmds.push({ type: 'rect', x: 160, y: 340, w: 160, h: 280, radius: 24, fill: '#2B2F45' });
  cmds.push({ type: 'rect', x: 176, y: 356, w: 128, h: 248, radius: 18, fill: '#3A3F5C' });

  // ---- Torso / hoodie ----
  const torsoY = 400 + bob;
  cmds.push({
    type: 'polygon',
    points: [[250, torsoY], [430, torsoY], [450, 620], [230, 620]],
    fill: '#4F46E5'
  });
  // shading
  cmds.push({
    type: 'polygon',
    points: [[250, torsoY], [300, torsoY], [290, 620], [230, 620]],
    fill: '#3F37C9'
  });
  // collar
  cmds.push({ type: 'ellipse', x: 318, y: torsoY - 14, w: 94, h: 36, fill: '#4338CA' });

  // ---- Head ----
  const headCx = 365;
  const headCy = 275 + bob;
  // neck (connects cleanly into hoodie collar)
  cmds.push({ type: 'rect', x: headCx - 18, y: headCy + 42, w: 36, h: 86, fill: '#D9A184' });
  // face
  cmds.push({ type: 'ellipse', x: headCx - 52, y: headCy - 56, w: 104, h: 112, fill: '#E8B49A' });
  // hair silhouette
  cmds.push({
    type: 'polygon',
    points: [
      [headCx - 56, headCy - 20],
      [headCx - 60, headCy - 60],
      [headCx - 30, headCy - 84],
      [headCx + 20, headCy - 86],
      [headCx + 52, headCy - 60],
      [headCx + 46, headCy - 20],
      [headCx + 30, headCy - 40],
      [headCx - 20, headCy - 44]
    ],
    fill: '#1E1B2E'
  });
  // tuft
  cmds.push({
    type: 'polygon',
    points: [[headCx + 30, headCy - 80], [headCx + 58, headCy - 96], [headCx + 44, headCy - 66]],
    fill: '#1E1B2E'
  });

  // eye (facing right) — blink on frames 10, 11
  const blinking = (f === 10 || f === 11);
  if (blinking) {
    cmds.push({
      type: 'polyline',
      points: [[headCx + 14, headCy - 6], [headCx + 26, headCy - 2], [headCx + 38, headCy - 6]],
      stroke: '#1E1B2E', strokeWidth: 3, cap: 'round'
    });
  } else {
    cmds.push({ type: 'ellipse', x: headCx + 16, y: headCy - 14, w: 20, h: 22, fill: '#1E1B2E' });
    cmds.push({ type: 'ellipse', x: headCx + 22, y: headCy - 10, w: 6, h: 6, fill: '#FFFFFF' });
  }
  // eyebrow
  cmds.push({
    type: 'polyline',
    points: [[headCx + 12, headCy - 26], [headCx + 38, headCy - 28]],
    stroke: '#1E1B2E', strokeWidth: 3, cap: 'round'
  });
  // smile
  cmds.push({
    type: 'polyline',
    points: [[headCx + 18, headCy + 22], [headCx + 30, headCy + 28], [headCx + 42, headCy + 22]],
    stroke: '#8B4A3A', strokeWidth: 3, cap: 'round'
  });

  // ---- Headphones ----
  // headband
  cmds.push({
    type: 'polyline',
    points: [[headCx - 40, headCy - 60], [headCx, headCy - 92], [headCx + 40, headCy - 60]],
    stroke: '#1F2438', strokeWidth: 10, cap: 'round'
  });
  // earcup (amber)
  cmds.push({ type: 'ellipse', x: headCx - 62, y: headCy - 30, w: 34, h: 46, fill: '#F59E0B' });
  cmds.push({ type: 'ellipse', x: headCx - 56, y: headCy - 22, w: 22, h: 30, fill: '#FBBF24' });

  // ---- Monitor screen light rim (pulsing) ----
  const rimAlpha = 0.18 + 0.10 * Math.sin(t * 2);
  cmds.push({
    type: 'polygon',
    points: [[headCx + 44, headCy - 40], [headCx + 56, headCy - 30], [headCx + 56, headCy + 40], [headCx + 44, headCy + 50]],
    fill: hex(96, 165, 250, rimAlpha)
  });

  // ---- Animated right arm & stylus ----
  const tipX = 710 + Math.cos(t) * 52;
  const tipY = 558 + Math.sin(t * 2) * 16;

  const shoulderX = 420;
  const shoulderY = 430 + bob;
  const elbowX = 560;
  const elbowY = 500 + bob * 0.5;

  // upper arm
  cmds.push({
    type: 'polyline',
    points: [[shoulderX, shoulderY], [elbowX, elbowY]],
    stroke: '#4F46E5', strokeWidth: 34, cap: 'round'
  });
  // forearm
  cmds.push({
    type: 'polyline',
    points: [[elbowX, elbowY], [tipX - 20, tipY - 10]],
    stroke: '#4F46E5', strokeWidth: 28, cap: 'round'
  });
  // hand
  cmds.push({ type: 'ellipse', x: tipX - 34, y: tipY - 22, w: 34, h: 34, fill: '#E8B49A' });

  // stylus
  const stylusAngle = -0.5;
  const sx1 = tipX - 40 * Math.cos(stylusAngle);
  const sy1 = tipY - 40 * Math.sin(stylusAngle);
  cmds.push({
    type: 'polyline',
    points: [[sx1, sy1], [tipX, tipY]],
    stroke: '#E2E8F0', strokeWidth: 8, cap: 'round'
  });
  // glowing nib
  cmds.push({ type: 'ellipse', x: tipX - 6, y: tipY - 6, w: 12, h: 12, fill: '#38BDF8' });
  cmds.push({
    type: 'radial_gradient', cx: tipX, cy: tipY, radius: 22,
    stops: [[0, '#38BDF8AA'], [1, '#38BDF800']],
    rect: [tipX - 22, tipY - 22, 44, 44]
  });

  // ---- Live painting on Krita canvas ----
  // map stylus motion onto canvas region x:635..920, y:165..370
  const canvasX0 = 635, canvasY0 = 165, canvasW = 285, canvasH = 205;
  const trailPoints = [];
  const maxTrail = 18;
  for (let i = 0; i <= maxTrail; i++) {
    const tf = (f - (maxTrail - i) + FRAMES * 4) % FRAMES;
    const tt = (tf / FRAMES) * Math.PI * 2;
    const px = canvasX0 + canvasW * 0.5 + Math.cos(tt) * (canvasW * 0.32);
    const py = canvasY0 + canvasH * 0.5 + Math.sin(tt * 2) * (canvasH * 0.28);
    trailPoints.push([px, py]);
  }
  // neon magenta ribbon
  cmds.push({
    type: 'polyline',
    points: trailPoints,
    stroke: '#F472B6', strokeWidth: 6, cap: 'round'
  });
  // cyan underglow
  cmds.push({
    type: 'polyline',
    points: trailPoints,
    stroke: '#22D3EE88', strokeWidth: 12, cap: 'round'
  });
  // active tip cursor ring
  const activeTip = trailPoints[trailPoints.length - 1];
  cmds.push({
    type: 'ellipse', x: activeTip[0] - 10, y: activeTip[1] - 10, w: 20, h: 20,
    fill: null, stroke: '#22D3EE', strokeWidth: 2
  });

  // ---- Rising coffee steam ----
  const steamOffsets = [0, 0.33, 0.66];
  for (let s = 0; s < 3; s++) {
    const phase = ((f / FRAMES) + steamOffsets[s]) % 1;
    const baseX = 950 + s * 14;
    const baseY = 462;
    const rise = phase * 85;
    const pts = [];
    for (let k = 0; k <= 6; k++) {
      const kk = k / 6;
      const yy = baseY - rise - kk * 40;
      const xx = baseX + Math.sin((phase * 6 + kk * 4 + s) * Math.PI) * 8;
      pts.push([xx, yy]);
    }
    const alpha = Math.max(0, 0.28 * (1 - phase));
    cmds.push({
      type: 'polyline',
      points: pts,
      stroke: hex(255, 255, 255, alpha),
      strokeWidth: 4,
      cap: 'round'
    });
  }

  return cmds;
}

// ---------- main ----------
async function main() {
  console.log('Creating document...');
  await post('/document/create', {
    name: 'Artist_Working_On_Krita',
    width: W,
    height: H,
    resolution: 150,
    bgColor: '#0F1225'
  });

  console.log('Drawing static Studio_BG layer...');
  await post('/draw/raster', {
    layerName: 'Studio_BG',
    clear: true,
    commands: buildStudioBG()
  });

  console.log('Setting up animation...');
  await post('/animation/setup', {
    fps: FPS,
    startFrame: 0,
    endFrame: FRAMES - 1,
    animatedLayers: ['Artist_Anim']
  });

  for (let f = 0; f < FRAMES; f++) {
    console.log(`Drawing frame ${f + 1}/${FRAMES}...`);
    await post('/animation/draw_frame', {
      layerName: 'Artist_Anim',
      frame: f,
      clear: true,
      commands: buildArtistFrame(f)
    });
  }

  console.log('Rendering animation...');
  const renderResult = await post('/animation/render', {
    outDir: './examples/out/artist-at-desk/frames',
    prefix: 'artist_',
    exportMp4: './examples/out/artist-at-desk/artist.mp4'
  });

  console.log('Render complete:');
  console.log(JSON.stringify(renderResult, null, 2));
}

main().catch((err) => {
  console.error('Animation failed:', err);
  process.exit(1);
});