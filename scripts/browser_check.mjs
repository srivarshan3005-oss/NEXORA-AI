// Real-browser smoke test: drives the built web app in Chromium/Chrome/Edge against a RUNNING backend.
// Usage: node scripts/browser_check.mjs <base-url> [--shots <dir>]    Env: CHROME_PATH (browser executable), PUPPETEER_DIR (folder whose node_modules has puppeteer-core)
// Requires: npm i --no-save puppeteer-core   (in ./frontend). Normally started by scripts/run_browser_check.py, which supplies a disposable backend.
import { createRequire } from "node:module"; import fs from "node:fs"; import path from "node:path"; import { fileURLToPath } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url)); const root = path.resolve(here, "..");
const req = createRequire(path.join(process.env.PUPPETEER_DIR || path.join(root, "frontend"), "x.js")); const puppeteer = req("puppeteer-core");
const base = process.argv[2]; const shots = process.argv.includes("--shots") ? process.argv[process.argv.indexOf("--shots") + 1] : null; if (!base) { console.error("usage: browser_check.mjs <base-url>"); process.exit(2); }
const guess = ["C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe", "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe", "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"];
const exe = process.env.CHROME_PATH || guess.find((p) => fs.existsSync(p)); if (!exe) { console.error("no browser found: set CHROME_PATH"); process.exit(2); }
const PAGES = ["dashboard", "chat", "agents", "research", "documents", "coding", "websites", "data", "memory", "tasks", "tools", "providers", "database", "backups", "account"];
const results = []; const problems = []; const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
if (shots) fs.mkdirSync(shots, { recursive: true });
const browser = await puppeteer.launch({ executablePath: exe, headless: "shell", args: ["--no-sandbox", "--disable-gpu", ...(process.env.CHROME_ARGS ? process.env.CHROME_ARGS.split(" ") : [])] });
console.log("browser:", await browser.version());
let probing = false;
async function newPage(w, h, tag, ctx = browser) {
  const page = await ctx.newPage(); await page.setViewport({ width: w, height: h });
  page.on("console", (m) => { if (!probing && ["error", "warning"].includes(m.type())) problems.push({ tag, kind: "console." + m.type(), text: m.text().slice(0, 300) }); });
  page.on("pageerror", (e) => problems.push({ tag, kind: "pageerror", text: String(e).slice(0, 300) }));
  page.on("requestfailed", (r) => problems.push({ tag, kind: "requestfailed", text: r.url().slice(0, 200) + " " + (r.failure()?.errorText || "") }));
  page.on("response", (r) => { if (r.status() >= 400 && !r.url().includes("/api/auth/me")) problems.push({ tag, kind: "http" + r.status(), text: r.request().method() + " " + r.url().slice(0, 200) }); });
  return page;
}
async function step(name, fn) { const t0 = Date.now(); try { const detail = await fn(); results.push({ name, ok: true, ms: Date.now() - t0, detail: detail || "" }); } catch (e) { results.push({ name, ok: false, ms: Date.now() - t0, detail: String(e.message || e).slice(0, 300) }); } }
const page = await newPage(1280, 800, "desktop");
await step("load app and show the sign-in screen", async () => { await page.goto(base, { waitUntil: "networkidle0" }); await page.waitForSelector("form input[type=password]", { timeout: 8000 }); });
await step("register the first account (admin) through the form", async () => {
  await page.click("button.btn.sm"); await page.type("form input:not([type=password])", "browseruser"); await page.type("form input[type=password]", "browser-pass-123");
  await page.click("button[type=submit]"); await page.waitForSelector("nav[aria-label='Main navigation']", { timeout: 10000 });
  return await page.$eval(".side-foot", (e) => e.textContent);
});
for (const k of PAGES) await step(`page ${k}: renders, no error box, no crash`, async () => {
  await page.evaluate((x) => { location.hash = "#/" + x; }, k); await sleep(500);
  await page.waitForFunction(() => !document.querySelector(".content .loading, .content [aria-busy=true]") || true, { timeout: 5000 });
  await sleep(700);
  const info = await page.evaluate((x) => ({ active: document.querySelector("nav a.active")?.getAttribute("href"), title: document.querySelector(".topbar b")?.textContent, text: (document.querySelector("#content")?.innerText || "").slice(0, 3000), err: [...document.querySelectorAll(".error, [role=alert]")].map((e) => e.textContent.trim().slice(0, 160)), controls: document.querySelectorAll("#content button, #content input, #content select, #content textarea").length }), k);
  if (info.active !== "#/" + k) throw new Error("navigation did not activate " + k + " (" + info.active + ")");
  if (!info.text.trim()) throw new Error("page rendered nothing");
  if (/Something went wrong|Unhandled|Cannot read prop/.test(info.text)) throw new Error("page shows a crash message");
  if (info.err.length) throw new Error("error box: " + info.err.join(" | "));
  if (shots) await page.screenshot({ path: path.join(shots, `desktop-${k}.png`) });
  return `${info.title}; ${info.controls} controls`;
});
await step("chat: send a message and see the streamed assistant reply render", async () => {
  await page.evaluate(() => { location.hash = "#/chat"; }); await sleep(800);
  const newBtn = await page.$$eval("#content button", (bs) => bs.findIndex((b) => /new chat|new conversation|\+/i.test(b.textContent)));
  if (newBtn >= 0) await (await page.$$("#content button"))[newBtn].click(); await sleep(400);
  await page.type("textarea[aria-label=Message]", "Say hello please"); await page.keyboard.down("Control"); await page.keyboard.press("Enter"); await page.keyboard.up("Control");
  await page.waitForFunction(() => /Hello/.test(document.querySelector(".msgs")?.innerText || ""), { timeout: 20000 });
  const t = await page.$eval(".msgs", (e) => e.innerText); if (!/Say hello please/.test(t)) throw new Error("user message not shown"); return t.replace(/\s+/g, " ").slice(0, 120);
});
await step("chat: conversation survives a full page reload", async () => {
  await page.reload({ waitUntil: "networkidle0" }); await page.waitForSelector("nav[aria-label='Main navigation']"); await page.evaluate(() => { location.hash = "#/chat"; }); await sleep(1500);
  const items = await page.$$("#content .convitem"); if (!items.length) throw new Error("no conversation listed after reload"); await items[0].click(); await sleep(1000);
  const t = await page.$eval(".msgs", (e) => e.innerText); if (!/Say hello please/.test(t)) throw new Error("history not restored");
});
await step("token is not exposed in the DOM, URL or console", async () => { const leak = await page.evaluate(() => document.documentElement.innerHTML.includes(localStorage.getItem("nexora_token") || "@@none@@") && !!localStorage.getItem("nexora_token")); if (leak) throw new Error("token present in page HTML"); if (page.url().includes("token")) throw new Error("token in URL"); });
await step("CSP is enforced: an injected inline script is blocked by the browser", async () => {
  probing = true;
  const r = await page.evaluate(async () => { window.__x = 0; const s = document.createElement("script"); s.textContent = "window.__x = 1"; document.head.appendChild(s); await new Promise((r) => setTimeout(r, 200)); return window.__x; });
  probing = false; if (r === 1) throw new Error("inline script executed: CSP not enforced");
});
const lenBefore = problems.length;
// Mobile viewport: no horizontal overflow on any page, navigation drawer works.
const mob = await newPage(390, 844, "mobile", await browser.createBrowserContext());   // separate context: no shared login/localStorage
await step("mobile: sign in again on a phone-sized viewport", async () => {
  await mob.goto(base, { waitUntil: "networkidle0" }); await mob.type("form input:not([type=password])", "browseruser"); await mob.type("form input[type=password]", "browser-pass-123"); await mob.click("button[type=submit]"); await mob.waitForSelector("nav[aria-label='Main navigation']", { timeout: 10000 });
});
await step("mobile: navigation drawer opens via the toggle", async () => { await mob.click("button[aria-label='Toggle navigation']"); await sleep(300); const open = await mob.$eval("aside.side", (e) => e.classList.contains("open")); if (!open) throw new Error("drawer did not open"); await mob.click("button[aria-label='Toggle navigation']"); });
const overflow = [];
for (const k of PAGES) { await mob.evaluate((x) => { location.hash = "#/" + x; }, k); await sleep(900); const o = await mob.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })); if (o.sw > o.iw + 2) overflow.push(`${k}(${o.sw}>${o.iw})`); if (shots) await mob.screenshot({ path: path.join(shots, `mobile-${k}.png`) }); }
results.push({ name: "mobile: no horizontal page overflow on any of the 15 pages", ok: overflow.length === 0, ms: 0, detail: overflow.join(", ") });
await browser.close();
const bad = results.filter((r) => !r.ok); for (const r of results) console.log((r.ok ? "PASS " : "FAIL ") + r.name + (r.detail ? "  -> " + r.detail : ""));
const uniq = [...new Map(problems.map((p) => [p.kind + p.text, p])).values()];
console.log(`\nbrowser problems recorded: ${uniq.length}`); for (const p of uniq) console.log(`  [${p.tag}] ${p.kind}: ${p.text}`);
console.log(`\nsteps: ${results.length - bad.length} passed, ${bad.length} failed`); process.exit(bad.length || uniq.length ? 1 : 0);
