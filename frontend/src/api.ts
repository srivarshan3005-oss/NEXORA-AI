// Thin typed client for the NEXORA REST API. The session token lives in localStorage (same-origin app; see SECURITY.md for the trade-off).
const KEY = "nexora_token";
export const getToken = (): string => { try { return localStorage.getItem(KEY) || ""; } catch { return ""; } };
export const setToken = (t: string) => { try { localStorage.setItem(KEY, t); } catch { /* storage unavailable */ } };
export const clearToken = () => { try { localStorage.removeItem(KEY); } catch { /* ignore */ } };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}
export function formatDetail(d: unknown): string {
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => (x && typeof x === "object" && "msg" in x ? `${(x as { loc?: unknown[] }).loc?.slice(1).join(".") || "value"}: ${(x as { msg: string }).msg}` : String(x))).join("; ");
  return d ? JSON.stringify(d) : "request failed";
}
async function raise(r: Response): Promise<never> {
  let msg = `${r.status} ${r.statusText}`;
  try { const j = await r.json(); msg = formatDetail(j.detail ?? j); } catch { /* not JSON */ }
  if (r.status === 401 && getToken()) { clearToken(); window.dispatchEvent(new Event("nexora:unauth")); }
  throw new ApiError(r.status, msg);
}
export async function raw(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const t = getToken(); if (t) headers.set("Authorization", "Bearer " + t);
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const r = await fetch("/api" + path, { ...init, headers });
  if (!r.ok) await raise(r);
  return r;
}
const json = async <T,>(p: string, init?: RequestInit): Promise<T> => (await raw(p, init)).json() as Promise<T>;
export const api = {
  get: <T = any>(p: string) => json<T>(p),
  post: <T = any>(p: string, body?: unknown) => json<T>(p, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T = any>(p: string, body?: unknown) => json<T>(p, { method: "PUT", body: JSON.stringify(body ?? {}) }),
  patch: <T = any>(p: string, body?: unknown) => json<T>(p, { method: "PATCH", body: JSON.stringify(body ?? {}) }),
  del: <T = any>(p: string) => json<T>(p, { method: "DELETE" }),
  upload: <T = any>(p: string, file: Blob) => json<T>(p, { method: "POST", body: file, headers: { "Content-Type": "application/octet-stream" } }),
  blob: async (p: string): Promise<Blob> => (await raw(p)).blob(),
  text: async (p: string): Promise<string> => (await raw(p)).text(),
};
export function saveBlob(b: Blob, filename: string) {
  const url = URL.createObjectURL(b); const a = document.createElement("a"); a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export async function download(path: string, filename: string) { saveBlob(await api.blob(path), filename); }

// Server-Sent-Events over fetch (so the Authorization header can be sent). Resolves when the stream ends or the signal aborts.
export async function stream(path: string, body: unknown, onEvent: (e: any) => void, signal: AbortSignal): Promise<void> {
  const r = await raw(path, { method: "POST", body: JSON.stringify(body), signal });
  const reader = r.body?.getReader(); if (!reader) throw new ApiError(0, "streaming is not supported by this browser");
  const dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { done, value } = await reader.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) if (line.startsWith("data:")) { try { onEvent(JSON.parse(line.slice(5).trim())); } catch { /* ignore malformed event */ } }
    }
  }
}
export const errMsg = (e: unknown): string => (e instanceof Error ? e.message : String(e));
