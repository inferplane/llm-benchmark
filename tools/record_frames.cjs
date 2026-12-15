// Deterministic frame recorder for model-written HTML videos.
// usage: node tools/record_frames.cjs <root> <page> <out.mp4> <start_s> <end_s> [fps] [width] [height]
// <root> is served on a loopback origin and <page> (relative to it) is opened; every
// other request is blocked. Frames i/fps for start <= t < end are captured, so a 180 s
// video can be split into chunks rendered by separate browsers and concatenated.
// Time is virtual: performance.now/Date/requestAnimationFrame are replaced before any
// page script runs, Math.random is seeded, and each frame calls window.renderFrame(t)
// (the prompt's time contract) — or, if absent, advances rAF callbacks to t.
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const { spawn } = require("node:child_process");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright-core");

const [dir, pageRel, out, start, end, fps = "30", width = "1280", height = "720"] = process.argv.slice(2);
const START = Number(start), END = Number(end), FPS = Number(fps), W = Number(width), H = Number(height);
const FRAME_TIMEOUT_MS = Number(process.env.FRAME_TIMEOUT_MS || 20000);
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript" };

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

(async () => {
  const server = http.createServer((req, res) => {
    const rel = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/+/, "");
    const file = path.resolve(dir, rel);
    if (!file.startsWith(path.resolve(dir)) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); return res.end(); }
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
  });
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
  const errors = [], blocked = [];
  page.on("pageerror", (e) => errors.push(String(e).slice(0, 300)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 300)); });
  await page.route("**/*", (route) => {
    const u = route.request().url();
    if (u.startsWith(origin)) return route.continue();
    blocked.push(u.slice(0, 200)); return route.abort();
  });
  await page.addInitScript(INIT);
  await page.goto(`${origin}/${pageRel}`, { waitUntil: "load", timeout: 120000 });
  await page.evaluate(() => window.__advance(0));
  const hook = await page.evaluate(() => typeof window.renderFrame === "function");
  const ff = spawn(process.env.FFMPEG || "ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "mjpeg", "-i", "-",
    "-c:v", "libx264", "-preset", "medium", "-crf", process.env.CRF || "28", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], { stdio: ["pipe", "inherit", "inherit"] });
  const first = Math.round(START * FPS), last = Math.round(END * FPS), total = last - first;
  const t0 = Date.now(), timings = []; let aborted = null;
  const step = (t, capture) => page.evaluate(async ({ t, hook }) => {
    if (hook) { const r = window.renderFrame(t); if (r && typeof r.then === "function") await r; }
    window.__advance(t * 1000);
  }, { t, hook });
  const timed = (promise) => Promise.race([promise, new Promise((_, reject) => setTimeout(() => reject(new Error(`frame exceeded ${FRAME_TIMEOUT_MS} ms`)), FRAME_TIMEOUT_MS))]);
  if (!hook) for (let i = 0; i < first; i += 1) await timed(step(i / FPS));  // no pure hook: replay time from 0
  for (let i = first; i < last; i += 1) {
    const t = i / FPS, f0 = Date.now();
    try { await timed(step(t)); } catch (e) { aborted = { frame: i, t, error: String(e).slice(0, 300) }; break; }
    const jpg = await page.screenshot({ type: "jpeg", quality: 90 });
    if (!ff.stdin.write(jpg)) await new Promise((r) => ff.stdin.once("drain", r));
    timings.push(Date.now() - f0);
    if ((i - first) % (FPS * 10) === 0) process.stderr.write(`${path.basename(out)} frame ${i}/${last} t=${t.toFixed(1)}s ${((Date.now() - t0) / 1000).toFixed(0)}s elapsed\n`);
    if (i === first) fs.writeFileSync(out.replace(/\.mp4$/, "-first.jpg"), jpg);
  }
  ff.stdin.end();
  await new Promise((r) => ff.on("close", r));
  timings.sort((a, b) => a - b);
  const report = { frames_requested: total, frames_captured: timings.length, first_frame: first, fps: FPS, start_s: START, end_s: END, viewport: [W, H], render_hook: hook, aborted, errors: errors.slice(0, 50), error_count: errors.length,
    blocked, wall_seconds: (Date.now() - t0) / 1000, frame_ms_p50: timings[Math.floor(timings.length / 2)], frame_ms_p95: timings[Math.floor(timings.length * 0.95)] };
  fs.writeFileSync(out.replace(/\.mp4$/, "-recording.json"), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report));
  await browser.close(); server.close();
  if (aborted) process.exit(3);
})().catch((e) => { console.error(e); process.exit(1); });
