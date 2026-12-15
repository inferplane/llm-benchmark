// Frame preview for agent runs of the Seoul drive task.
// usage: node /work/tools/preview.cjs <t> [t ...]   (seconds, 0 <= t <= 180)
// The client only queues a request file in /work/seoul-drive/.preview-queue/ and waits;
// `node preview.cjs --serve` (started by the sandbox outside the harness's own command
// sandbox, because Codex's seccomp filter forbids syscalls Chromium needs) renders it.
// Every harness therefore previews through the same renderer.
// Opens /work/seoul-drive/artwork.html exactly as tools/record_frames.cjs does — the
// same init script (virtual clock, seeded Math.random, rAF queue), viewport 1280x720,
// SwiftShader WebGL, every non-local request blocked — calls window.renderFrame(t) for
// each requested time in order, and writes /work/seoul-drive/preview/t-<t>.png.
// Prints one JSON line per frame (render ms, errors) and a summary line.
// Pages are served through request interception (no listening socket).
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

const WORK = process.env.PREVIEW_ROOT || "/work";
const PAGE = "seoul-drive/artwork.html";
const OUT = path.join(WORK, "seoul-drive", "preview");
const ORIGIN = "http://seoul-drive.local";
const FRAME_TIMEOUT_MS = 20000;
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript" };

// Verbatim copy of INIT in tools/record_frames.cjs (bench.seoul_drive_agent selfcheck asserts it).
const INIT = `(() => {
  let now = 0; const start = 1765843200000; const queue = new Map(); let id = 0;
  performance.now = () => now;
  const RealDate = Date;
  class FakeDate extends RealDate { constructor(...a) { super(...(a.length ? a : [start + now])); } static now() { return start + now; } }
  window.Date = FakeDate;
  window.requestAnimationFrame = (cb) => { id += 1; queue.set(id, cb); return id; };
  window.cancelAnimationFrame = (h) => queue.delete(h);
  let seed = 0x9e3779b9;
  Math.random = () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  window.__advance = (ms) => { now = ms; const cbs = [...queue.values()]; queue.clear(); for (const cb of cbs) { try { cb(now); } catch (e) { console.error(e); } } };
  window.matchMedia = ((orig) => (q) => /prefers-reduced-motion/.test(q) ? { matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} } : orig.call(window, q))(window.matchMedia);
})();`;

const QUEUE = path.join(WORK, "seoul-drive", ".preview-queue");

async function render(times) {
  const lines = [];
  const log = (o) => lines.push(JSON.stringify(o));
  const browser = await chromium.launch({
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1 });
    let errors = [];
    const blocked = [];
    page.on("pageerror", (e) => errors.push(String(e).slice(0, 300)));
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 300)); });
    await page.route("**/*", (route) => {
      const u = route.request().url();
      if (!u.startsWith(ORIGIN + "/")) { blocked.push(u.slice(0, 200)); return route.abort(); }
      const rel = decodeURIComponent(new URL(u).pathname).replace(/^\/+/, "");
      const file = path.resolve(WORK, rel);
      if (!file.startsWith(path.resolve(WORK) + path.sep) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
        return route.fulfill({ status: 404, body: "" });
      }
      return route.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || "application/octet-stream", body: fs.readFileSync(file) });
    });
    await page.addInitScript(INIT);
    const t0 = Date.now();
    await page.goto(`${ORIGIN}/${PAGE}`, { waitUntil: "load", timeout: 120000 });
    await page.evaluate(() => window.__advance(0));
    log({ loaded_ms: Date.now() - t0, has_renderFrame: await page.evaluate(() => typeof window.renderFrame === "function"), errors });
    errors = [];
    fs.mkdirSync(OUT, { recursive: true });
    let worst = 0;
    for (const t of times) {
      const s = Date.now();
      let timedOut = false;
      await Promise.race([
        page.evaluate(async (tt) => {  // same order as the recorder's step()
          if (typeof window.renderFrame === "function") { const r = window.renderFrame(tt); if (r && typeof r.then === "function") await r; }
          window.__advance(tt * 1000);
        }, t),
        new Promise((r) => setTimeout(() => { timedOut = true; r(); }, FRAME_TIMEOUT_MS)),
      ]);
      const ms = Date.now() - s;
      worst = Math.max(worst, ms);
      const file = path.join(OUT, `t-${t.toFixed(2).padStart(6, "0")}.png`);
      await page.screenshot({ path: file });
      log({ t, render_ms: ms, over_20s_limit: timedOut, file, errors });
      errors = [];
      if (timedOut) break;
    }
    log({ frames: times.length, worst_render_ms: worst, blocked: [...new Set(blocked)] });
  } catch (e) {
    log({ error: String(e).slice(0, 1000) });
  } finally {
    await browser.close().catch(() => {});
  }
  return lines;
}

async function serve() {
  fs.mkdirSync(QUEUE, { recursive: true });
  for (;;) {
    const reqs = fs.existsSync(QUEUE) ? fs.readdirSync(QUEUE).filter((f) => /^req-[\w-]+\.json$/.test(f)).sort() : [];
    for (const f of reqs) {
      const id = f.slice(4, -5);
      let times = [];
      try { times = JSON.parse(fs.readFileSync(path.join(QUEUE, f), "utf8")).times; } catch { times = []; }
      fs.rmSync(path.join(QUEUE, f), { force: true });
      const lines = Array.isArray(times) && times.length ? await render(times) : [JSON.stringify({ error: "bad request" })];
      fs.writeFileSync(path.join(QUEUE, `res-${id}.tmp`), lines.join("\n") + "\n");
      fs.renameSync(path.join(QUEUE, `res-${id}.tmp`), path.join(QUEUE, `res-${id}.txt`));
    }
    await new Promise((r) => setTimeout(r, 250));
  }
}

async function client(times) {
  fs.mkdirSync(QUEUE, { recursive: true });
  const id = `${Date.now()}-${process.pid}`;
  fs.writeFileSync(path.join(QUEUE, `req-${id}.tmp`), JSON.stringify({ times }));
  fs.renameSync(path.join(QUEUE, `req-${id}.tmp`), path.join(QUEUE, `req-${id}.json`));
  const res = path.join(QUEUE, `res-${id}.txt`);
  const deadline = Date.now() + 120000 + times.length * (FRAME_TIMEOUT_MS + 5000) + 600000;  // includes queue wait
  while (!fs.existsSync(res)) {
    if (Date.now() > deadline) { console.error("preview timed out"); process.exit(1); }
    await new Promise((r) => setTimeout(r, 250));
  }
  const text = fs.readFileSync(res, "utf8");
  fs.rmSync(res, { force: true });
  process.stdout.write(text);
  if (/"error":/.test(text.split("\n")[0])) process.exit(1);
}

(async () => {
  if (process.argv[2] === "--serve") return serve();
  const times = process.argv.slice(2).map(Number);
  if (!times.length || times.some((t) => !Number.isFinite(t) || t < 0 || t > 180)) {
    console.error("usage: node /work/tools/preview.cjs <t> [t ...]  (seconds, 0..180)");
    process.exit(2);
  }
  if (times.length > 12) { console.error("at most 12 frames per call"); process.exit(2); }
  return client(times);
})().catch((e) => { console.error(String(e)); process.exit(1); });
