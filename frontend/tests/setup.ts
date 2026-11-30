// A jsdom window on top of Node globals. Node's own fetch / AbortController / Blob / File / URL are deliberately kept (jsdom's AbortSignal is rejected by Node's fetch).
import { JSDOM } from "jsdom";
const BASE = process.env.NEXORA_BASE_URL;
if (!BASE) throw new Error("NEXORA_BASE_URL is not set: run these tests through scripts/run_ui_integration.py (it starts a real backend).");
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: "http://localhost/", pretendToBeVisual: true });
const g = globalThis as any;
for (const k of Object.getOwnPropertyNames(dom.window)) {
  if (k in g || k === "window" || k === "undefined") continue;
  try { Object.defineProperty(g, k, { configurable: true, get: () => (dom.window as any)[k], set: (v) => { (dom.window as any)[k] = v; } }); } catch { /* ignore */ }
}
for (const k of ["window", "document", "navigator", "localStorage", "sessionStorage", "location", "history", "getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame"]) {
  try { Object.defineProperty(g, k, { configurable: true, get: () => (dom.window as any)[k] }); } catch { /* ignore */ }
}
for (const k of ["Event", "CustomEvent"]) { try { Object.defineProperty(g, k, { configurable: true, writable: true, value: (dom.window as any)[k] }); } catch { /* ignore */ } }   // window.dispatchEvent only accepts jsdom events
g.IS_REACT_ACT_ENVIRONMENT = true;
(dom.window as any).matchMedia = (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
(dom.window as any).HTMLElement.prototype.scrollIntoView = function () {};
(dom.window as any).confirm = () => true;
const realFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = ((u: any, i?: any) => realFetch(typeof u === "string" && u.startsWith("/") ? BASE + u : u, i)) as typeof fetch;
(dom.window as any).fetch = globalThis.fetch;
const { configure } = await import("@testing-library/dom");   // must load AFTER the DOM globals exist
configure({ asyncUtilTimeout: 15000 });
