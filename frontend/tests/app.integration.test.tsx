import { File as NodeFile } from "node:buffer";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createElement } from "react";
import { App, PAGES } from "../src/App";

const BASE = process.env.NEXORA_BASE_URL!;
const w = window as any;
let tok = "";                                              // session of the admin test user; every test starts signed in with it (tests are independent)
beforeAll(async () => {
  const body = JSON.stringify({ username: "tester", password: "correct-horse-1" }); const h = { "Content-Type": "application/json" };
  let r = await fetch("/api/auth/register", { method: "POST", headers: h, body }); if (!r.ok) r = await fetch("/api/auth/login", { method: "POST", headers: h, body });
  tok = (await r.json()).token; expect(tok).toBeTruthy();
});
beforeEach(() => { w.localStorage.setItem("nexora_token", tok); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const dump = async <T,>(label: string, fn: () => Promise<T>): Promise<T> => { try { return await fn(); } catch (e) { console.error(`--- DOM at failure (${label}) ---\n` + (document.body.textContent || "").slice(0, 1500)); throw e; } };
const mount = (page: string) => { w.location.hash = "#/" + page; return render(createElement(App)); };
const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const click = (el: HTMLElement) => fireEvent.click(el);
const type = (el: HTMLElement, value: string) => fireEvent.change(el, { target: { value } });
const btn = (name: string | RegExp) => screen.findByRole("button", { name });
const file = (name: string, text: string) => new NodeFile([text], name) as unknown as File;
const pick = (container: HTMLElement, f: File, sel = "input[type=file]") => { const i = container.querySelector(sel) as HTMLInputElement; Object.defineProperty(i, "files", { value: [f], configurable: true }); fireEvent.change(i); };
const api = async (path: string, init: RequestInit = {}) => (await fetch("/api" + path, { ...init, headers: { ...(init.headers as object), Authorization: "Bearer " + w.localStorage.getItem("nexora_token"), ...(init.body && typeof init.body === "string" ? { "Content-Type": "application/json" } : {}) } })).json();
const confirmDialog = async (label: string | RegExp) => { const d = await screen.findByRole("dialog"); click(within(d).getByRole("button", { name: label })); };
const alerts = () => screen.queryAllByRole("alert");

describe("NEXORA frontend against a live backend", () => {
  it("shows the sign-in screen when signed out and registers a new (non-admin) user through the UI", async () => {
    w.localStorage.removeItem("nexora_token"); mount("dashboard"); await screen.findByText(/Sign in to continue/);
    click(screen.getByRole("button", { name: /Need an account/ })); type(screen.getByLabelText("Username"), "newbie"); type(screen.getByLabelText(/^Password/), "correct-horse-2"); click(screen.getByRole("button", { name: "Create account" }));
    await heading("Dashboard"); expect(await screen.findByText("Language model")).toBeTruthy(); expect(screen.getByText("Code execution")).toBeTruthy(); expect(screen.queryByText(/\(admin\)/)).toBeNull();
    expect(await screen.findByText("Ollama connected")).toBeTruthy();            // the stub speaks Ollama's protocol
    click(screen.getByRole("button", { name: "Sign out" })); await screen.findByText(/Sign in to continue/); expect(w.localStorage.getItem("nexora_token")).toBeNull();
  });

  it("offers all 15 pages in the navigation and every page renders its heading with real data and no error banner", async () => {
    expect(PAGES.length).toBe(15); mount("dashboard"); await heading("Dashboard");
    for (const [key, title] of PAGES) {
      cleanup(); mount(key); await heading(title === "Chat" ? /./ : title).catch(async () => { if (key !== "chat") throw new Error("missing heading for " + title); });
      if (key === "chat") await screen.findByLabelText("Message"); await waitFor(() => expect(screen.queryAllByRole("status", { name: /Loading/ }).length).toBe(0), { timeout: 15000 });
      expect(alerts().map((a) => a.textContent), `error banner on ${title}`).toEqual([]);
    }
  });

  it("signs the user out when the session is revoked server-side (secure session handling), then signs back in", async () => {
    await api("/auth/sessions");
    const r = mount("dashboard"); await heading("Dashboard"); const before = tok;
    const login = await (await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "tester", password: "correct-horse-1" }) })).json();
    await fetch("/api/auth/logout-all", { method: "POST", headers: { Authorization: "Bearer " + login.token } });              // kills every session, including the one the UI holds
    click(await screen.findByRole("link", { name: "Memory" })); await screen.findByText(/Sign in to continue/);               // the next API call got a 401 and the app returned to the login screen
    expect(w.localStorage.getItem("nexora_token")).toBeNull();
    type(screen.getByLabelText("Username"), "tester"); type(screen.getByLabelText(/^Password/), "wrong-password"); click(screen.getByRole("button", { name: "Sign in" })); expect((await screen.findByRole("alert")).textContent).toMatch(/invalid username or password/i);
    type(screen.getByLabelText(/^Password/), "correct-horse-1"); click(screen.getByRole("button", { name: "Sign in" })); await heading("Memory"); tok = w.localStorage.getItem("nexora_token"); expect(tok).not.toBe(before); r.unmount();
  });

  it("Chat: streams a model reply with Markdown and highlighted code, offers copy/regenerate, and manages conversations (rename, pin, archive, export, delete)", async () => {
    mount("chat"); const box = await screen.findByLabelText("Message"); type(box, "Say hello"); click(await btn("Send"));
    await screen.findByText("world", { selector: "strong" }); expect(document.querySelector("pre code")?.textContent).toContain("print(1)"); expect(document.querySelector("pre code .hljs-built_in, pre code .hljs-title, pre code [class*=hljs]") || document.querySelector("code.hljs, code[class*=language-]")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Copy code" }).length).toBe(1); await screen.findByRole("button", { name: "Regenerate" });
    click(screen.getAllByRole("button", { name: "Copy" })[0]);                                                          // clipboard may be unavailable in jsdom: the app must degrade gracefully, not crash
    click(screen.getByRole("button", { name: "Regenerate" })); await waitFor(() => expect(document.querySelectorAll(".msg.assistant").length).toBe(1)); await screen.findByText("world", { selector: "strong" });
    expect(document.querySelectorAll(".msg.user").length).toBe(1);                                                      // regenerate did not duplicate the question
    vi.spyOn(w, "prompt").mockReturnValue("Renamed chat"); click(screen.getByRole("button", { name: "Rename" })); await waitFor(() => expect(screen.getAllByText("Renamed chat").length).toBeGreaterThan(0));
    click(screen.getByRole("button", { name: "Pin" })); await screen.findByRole("button", { name: "Unpin" }); await waitFor(() => expect(document.querySelector(".convitem")?.textContent).toContain("📌"));
    type(screen.getByLabelText("Search conversations"), "hello"); await waitFor(() => expect(document.querySelectorAll(".convitem").length).toBe(1)); type(screen.getByLabelText("Search conversations"), "zzzzzz-no-match"); await screen.findByText("No matches."); type(screen.getByLabelText("Search conversations"), "");
    const conv = (await api("/conversations"))[0]; const md = await (await fetch(`/api/conversations/${conv.id}/export?format=md`, { headers: { Authorization: "Bearer " + w.localStorage.getItem("nexora_token") } })).text(); expect(md).toContain("# Renamed chat");
    click(screen.getByRole("button", { name: "Archive" })); await screen.findByRole("button", { name: "Unarchive" }); click(screen.getByLabelText("Archived")); await waitFor(() => expect(document.querySelectorAll(".convitem").length).toBe(1)); click(screen.getByRole("button", { name: "Unarchive" })); click(screen.getByLabelText("Archived"));
    click(await btn("Delete")); await confirmDialog("Delete"); await waitFor(async () => expect((await api("/conversations")).length).toBe(0));
  });

  it("Chat: Stop keeps the partial answer; non-model intents (calculator) are answered; attachments reach the model", async () => {
    mount("chat"); type(await screen.findByLabelText("Message"), "SLOWSTREAM please"); click(await btn("Send")); const stop = await btn("Stop"); await screen.findByText(/slow/, {}, { timeout: 10000 }); click(stop);
    await waitFor(async () => { const c = (await api("/conversations"))[0]; const full = await api(`/conversations/${c.id}`); const a = full.messages.filter((m: any) => m.role === "assistant"); expect(a.length).toBe(1); expect(a[0].content.length).toBeGreaterThan(3); expect(a[0].content.length).toBeLessThan(150); }, { timeout: 10000 });
    cleanup(); mount("chat"); click(await btn("New chat")); type(await screen.findByLabelText("Message"), "calc 6*7"); click(await btn("Send")); await screen.findByText("42", { exact: false });
    const up = document.querySelector("input[type=file]") as HTMLInputElement; Object.defineProperty(up, "files", { value: [file("policy.txt", "Employees get 25 days of annual leave.")], configurable: true }); fireEvent.change(up); await screen.findByText(/📎 policy\.txt/);
    type(screen.getByLabelText("Message"), "How many days of leave?"); click(await btn("Send")); await screen.findAllByText(/Context used/); const conv = (await api("/conversations"))[0]; const full = await api(`/conversations/${conv.id}`); expect(full.messages.find((m: any) => m.role === "user" && m.content.includes("days of leave")).attachments.length).toBe(1);
    await screen.findByText("world", { selector: "strong" });                               // let the reply finish before cleaning up (deleting mid-stream has its own regression test)
    for (const c of await api("/conversations")) await api(`/conversations/${c.id}`, { method: "DELETE" });
  });

  it("Agent Workspace: runs a subset of specialists end-to-end and shows each model-backed output", async () => {
    mount("agents"); await heading("Agent Workspace"); click(await screen.findByLabelText("Choose roles")); click(await screen.findByLabelText(/Planning/)); type(screen.getByLabelText("Task"), "Plan a product launch"); click(screen.getByRole("button", { name: "Start job" }));
    await screen.findByText(/Job #/); await screen.findByText("Answer", { selector: "h3" }, { timeout: 40000 }); expect(screen.getAllByText(/Planner|Orchestrator/).length).toBeGreaterThan(1); expect(screen.getByText("passed")).toBeTruthy();
  });

  it("Research: lists search providers and shows an honest empty state", async () => {
    mount("research"); await heading("Research"); await screen.findByText("No research yet."); const sel = screen.getByLabelText("Search provider") as HTMLSelectElement; expect(sel.options.length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Start" }).hasAttribute("disabled")).toBe(true);
  });

  it("Document Studio: uploads, extracts, previews, searches and answers with citations", async () => {
    const r = mount("documents"); await heading("Document Studio"); pick(r.container, file("handbook.md", "# Leave\nEmployees receive 25 days of annual leave.\n\n# Remote\nRemote work needs approval."));
    await screen.findByRole("link", { name: "handbook.md" }); expect((await screen.findAllByText("ok")).length).toBeGreaterThan(0); await screen.findByText(/Employees receive 25 days/);
    type(screen.getByLabelText("Query"), "annual leave days"); click(screen.getByRole("button", { name: "Search" })); await screen.findByText(/Retrieval mode/); await screen.findByText(/handbook\.md — section/);
    click(screen.getByRole("button", { name: "Ask with citations" })); await screen.findByText(/The answer is in the document/); expect(screen.getByText("cites sources")).toBeTruthy();
    click(screen.getByRole("tab", { name: "Summarize" })); click(await btn("Summarize")); await screen.findByText(/Hello/, {}, { timeout: 20000 });
    click(within((await screen.findByRole("link", { name: "handbook.md" })).closest("tr")!).getByRole("button", { name: "Delete" })); await confirmDialog("Delete"); await waitFor(() => expect(screen.queryByRole("link", { name: "handbook.md" })).toBeNull());
  });

  it("Coding Studio: creates a project, edits and saves a file, asks the model, and runs real tests in the sandbox (or shows why execution is disabled)", async () => {
    mount("coding"); await heading("Coding Studio"); type(screen.getByLabelText("Project name"), "UI Demo"); click(screen.getByRole("button", { name: "Create" })); click(await screen.findByRole("treeitem", { name: /^📄 main\.py$/ }));
    const ed = (await screen.findByLabelText("Editor for main.py")) as HTMLTextAreaElement; expect(ed.value).toContain("def greet"); type(ed, ed.value + "\n# edited\n"); click(screen.getByRole("button", { name: /^Save/ })); await waitFor(async () => { const p = (await api("/code/projects")).projects[0]; expect((await api(`/code/projects/${p.id}/file?path=main.py`)).content).toContain("# edited"); });
    type(screen.getByLabelText("Instruction"), "explain this"); click(screen.getByRole("button", { name: "Run" })); await screen.findByText(/Hello/, {}, { timeout: 20000 });
    click(screen.getByRole("tab", { name: "Run & test" })); const st = await api("/code/status");
    if (st.execution_available) { click(await screen.findByLabelText(/I approve running/)); click(screen.getByRole("button", { name: "Run tests" })); await screen.findByText("ok", { selector: ".badge" }, { timeout: 40000 }); expect(document.body.textContent).toMatch(/exit 0/); } else await screen.findByText(/Execution is disabled/);
    click(screen.getByRole("tab", { name: "History" })); expect((await screen.findAllByText("main.py", { selector: "td" })).length).toBeGreaterThan(0); click(screen.getAllByRole("button", { name: "Diff" })[0]); expect((await screen.findAllByText(/^[+-]/, { selector: ".diff div" })).length).toBeGreaterThan(0);
  });

  it("Website Builder: creates static and React projects, previews only static ones inside a sandboxed iframe, and runs reference checks", async () => {
    mount("websites"); await heading("Website Builder"); type(screen.getByLabelText("Project name"), "Static Site"); click(screen.getByRole("button", { name: "Create" })); await screen.findByText(/references resolve/); click(await btn("Open preview"));
    const frame = (await screen.findByTitle("Website preview")) as HTMLIFrameElement; expect(frame.getAttribute("src")).toMatch(/^\/preview\//); expect(frame.getAttribute("sandbox")).toBe("allow-scripts allow-forms"); expect(frame.getAttribute("sandbox")).not.toContain("same-origin");
    const html = await (await fetch(frame.getAttribute("src")!)).text(); expect(html).toContain("Say hello");
    click(screen.getByRole("tab", { name: "Checks" })); await screen.findByText("No issues found.");
    cleanup(); mount("websites"); type(await screen.findByLabelText("Project name"), "React Site"); fireEvent.change(screen.getByLabelText("Template"), { target: { value: "react" } }); click(screen.getByRole("button", { name: "Create" })); await screen.findByText(/npm install && npm run dev/); expect(screen.queryByRole("button", { name: "Open preview" })).toBeNull();
  });

  it("Data Intelligence: uploads a CSV, shows quality, transforms into a new version, draws a real chart and exports", async () => {
    await dump("Data Intelligence", async () => {
    const r = mount("data"); await heading("Data Intelligence"); pick(r.container, file("staff.csv", "name,salary\nAda,100\nLin,120\nLin,120\nSam,\nBo,300\n"));
    await screen.findByRole("columnheader", { name: "salary" }); click(screen.getByRole("tab", { name: "Quality" })); await screen.findByText(/1 missing cells/); await screen.findByText(/1 duplicate rows/);
    click(screen.getByRole("tab", { name: "Statistics" })); await screen.findByText("Correlations");
    click(screen.getByRole("tab", { name: "Clean & transform" })); fireEvent.change(await screen.findByLabelText("Operation"), { target: { value: "drop_missing" } }); click(screen.getByRole("button", { name: "Add step" })); click(screen.getByRole("button", { name: "Apply & save as new dataset" }));
    await screen.findByText(/derived · 1 step/); await screen.findByRole("columnheader", { name: "salary" }); click(screen.getByRole("tab", { name: "Preview" })); await screen.findByText(/4 rows total/);
    click(screen.getByRole("tab", { name: "Charts" })); fireEvent.change(screen.getByLabelText("X column"), { target: { value: "salary" } }); click(screen.getByRole("button", { name: "Draw" })); const img = (await screen.findByAltText("Distribution of salary")) as HTMLImageElement; expect(decodeURIComponent(img.src)).toContain("<svg");
    click(screen.getByRole("tab", { name: "AI analysis" })); click(screen.getByRole("button", { name: "Analyse" })); await screen.findByText(/Data analysis text from the stub/, {}, { timeout: 20000 });
    });
  });

  it("Memory: adds, searches, edits-free delete flow, shows the real search mode, and the context inspector", async () => {
    await dump("Memory", async () => {
    mount("memory"); await heading("Memory"); expect(await screen.findByText(/Semantic search|Lexical fallback/)).toBeTruthy(); type(screen.getByLabelText("Memory text"), "I prefer metric units"); fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "preference" } }); click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("I prefer metric units"); type(screen.getByLabelText("Search memories"), "metric"); await screen.findByText(/score/); type(screen.getByLabelText("Search memories"), "");
    click(screen.getByRole("tab", { name: "Context inspector" })); type(screen.getByLabelText("Message"), "how far is a mile"); click(screen.getByRole("button", { name: "Inspect" })); await screen.findByText(/I prefer metric units/, { selector: "p" });
    click(screen.getByRole("tab", { name: "Memories" })); click(await screen.findByRole("button", { name: "Delete" })); await confirmDialog("Delete"); await screen.findByText("No memories yet.");
    });
  });

  it("Background Tasks: starts a task and watches it complete with logs", async () => {
    await dump("Background Tasks", async () => {
    mount("tasks"); await heading("Background Tasks"); await screen.findByRole("option", { name: /Re-embed memories/ }); fireEvent.change(screen.getByLabelText("Task type"), { target: { value: "reindex_memory" } });   // wait until the kinds have loaded
     click(screen.getByRole("button", { name: "Start" }));
    await screen.findByText(/Re-embed memories/, { selector: "a" }); await screen.findAllByText("completed", { selector: ".badge" }, { timeout: 20000 }); click(screen.getByRole("link", { name: /Re-embed memories/ })); await screen.findByText("Logs"); await screen.findByText("completed", { selector: "td" });
    });
  });

  it("Tools Registry: validates arguments, enforces the approval gate and shows the audit trail", async () => {
    mount("tools"); await heading("Tools Registry"); click(await screen.findByRole("link", { name: "calc" })); type(screen.getByLabelText("Arguments JSON"), '{"expression": "2+2"}'); click(screen.getByRole("button", { name: "Execute" })); await screen.findByText("4", { selector: "pre" });
    type(screen.getByLabelText("Arguments JSON"), '{"expression": 5}'); click(screen.getByRole("button", { name: "Execute" })); expect((await screen.findByRole("alert")).textContent).toMatch(/invalid arguments/);
    click(screen.getByRole("link", { name: "file_write" })); expect(screen.getByRole("button", { name: "Execute" }).hasAttribute("disabled")).toBe(true); click(screen.getByLabelText("I approve this action")); expect(screen.getByRole("button", { name: "Execute" }).hasAttribute("disabled")).toBe(false);
    click(screen.getByRole("tab", { name: "Audit log" })); await screen.findByText("invalid", { selector: ".badge" }); expect(screen.getAllByText("completed", { selector: ".badge" }).length).toBeGreaterThan(0);
  });

  it("Provider Settings: tests the connection and a real generation, lists installed models, never shows secrets", async () => {
    mount("providers"); await heading("Provider Settings"); click(await btn("Test connection")); await screen.findByText(/Connected in/); await screen.findByText(/model\(s\) installed/);
    click(screen.getByRole("button", { name: "Test Ollama" })); await screen.findByText(/answered in/); expect(screen.getByText("disabled", { selector: ".badge" })).toBeTruthy(); expect(screen.getByRole("button", { name: "Save server settings" })).toBeTruthy();
    type(document.querySelector("input[type=password]") as HTMLElement, "sk-ui-secret-12345678"); click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText(/key saved \(…5678\)/); expect(document.body.innerHTML).not.toContain("sk-ui-secret-12345678"); expect(JSON.stringify(await api("/providers/settings"))).not.toContain("sk-ui-secret");
    click(await screen.findByRole("button", { name: "Remove key" })); await confirmDialog("Remove"); await screen.findByText("no key");
  });

  it("Database Management: shows engine info and runs an integrity check", async () => {
    mount("database"); await heading("Database Management"); await screen.findByText(/schema revision 0006/); click(await btn("Run integrity check")); await screen.findByText(/Integrity OK/); await screen.findByRole("cell", { name: "users" });
  });

  it("Backup and Restore: creates, validates and trial-restores a backup; live restore demands the typed confirmation", async () => {
    mount("backups"); await heading("Backup and Restore"); click(await btn("Create backup")); await screen.findByText(/nexora-backup-/); click(screen.getByRole("button", { name: "Validate" })); await screen.findByText(/every checksum and row count matches/);
    click(screen.getByRole("button", { name: "Test restore" })); await screen.findByText(/Live database untouched/); click(screen.getByRole("button", { name: "Restore…" })); const dlg = await screen.findByRole("dialog"); const go = within(dlg).getByRole("button", { name: /Restore and sign out/ });
    expect(go.hasAttribute("disabled")).toBe(true); type(within(dlg).getByLabelText("confirmation text"), "wrong"); expect(go.hasAttribute("disabled")).toBe(true); click(within(dlg).getByRole("button", { name: "Cancel" }));
    expect((await api("/auth/me")).username).toBe("tester");                                                            // cancelling changed nothing
    click(screen.getByRole("button", { name: "Delete" })); await confirmDialog("Delete");
  });

  it("Account Settings: theme switching, password validation/change, sessions and data export", async () => {
    mount("account"); await heading("Account Settings"); fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "dark" } }); expect(document.documentElement.dataset.theme).toBe("dark"); fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } }); expect(document.documentElement.dataset.theme).toBe("light");
    await screen.findByText("this device"); const pw = screen.getAllByLabelText(/password/i); type(screen.getByLabelText("Current password"), "correct-horse-1"); type(screen.getByLabelText(/^New password/), "another-pass-22"); type(screen.getByLabelText("Repeat new password"), "different-pass-33"); click(screen.getByRole("button", { name: "Change password" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/do not match/); type(screen.getByLabelText("Repeat new password"), "another-pass-22"); click(screen.getByRole("button", { name: "Change password" })); await screen.findByText(/Password changed/); expect(pw.length).toBeGreaterThan(2);
    expect((await screen.findAllByText("login", { selector: "td" })).length).toBeGreaterThan(0);
  });

  it("Responsive navigation: the mobile menu toggles the drawer and is keyboard/ARIA accessible", async () => {
    mount("dashboard"); await heading("Dashboard"); const t = screen.getByRole("button", { name: "Toggle navigation" }); expect(t.getAttribute("aria-expanded")).toBe("false"); click(t); expect(t.getAttribute("aria-expanded")).toBe("true"); expect(document.querySelector("aside.side")?.className).toContain("open");
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeTruthy(); expect(document.querySelector("a[aria-current=page]")?.textContent).toBe("Dashboard"); click(screen.getByRole("link", { name: "Memory" })); await heading("Memory"); expect(document.querySelector("aside.side")?.className).not.toContain("open");
    click(await btn("Sign out")); await screen.findByText(/Sign in to continue/);
  });
});

describe("Research results rendering", () => {
  it("renders a completed report with the REAL backend report structure: labelled findings, evidence quotes, snippet-only sources, conflicts and limitations", async () => {
    // The report below was produced by the real evidence engine (scripts/make_ui_fixtures.py). Only /api/research* is served from it, because a real web search needs internet access.
    const fixture = JSON.parse((await import("node:fs")).readFileSync(new URL("./fixtures/research_project.json", import.meta.url), "utf8"));
    const real = globalThis.fetch; const fresh = await (await real(BASE + "/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "tester", password: "another-pass-22" }) })).json(); tok = fresh.token; w.localStorage.setItem("nexora_token", tok);   // password was changed by the Account test
    globalThis.fetch = (async (u: any, i?: any) => { const url = String(u); if (/\/api\/research\/providers/.test(url)) return real(u, i); if (/\/api\/research\/1\/?(\?.*)?$/.test(url)) return new Response(JSON.stringify(fixture), { status: 200, headers: { "Content-Type": "application/json" } }); if (/\/api\/research\/?(\?.*)?$/.test(url) && (!i || !i.method || i.method === "GET")) return new Response(JSON.stringify({ projects: [fixture] }), { status: 200, headers: { "Content-Type": "application/json" } }); return real(u, i); }) as typeof fetch;
    try {
      mount("research"); await heading("Research"); click(await screen.findByText(/How many schools did the programme serve\?/, { selector: ".convitem span" }));
      await screen.findByText(/model-written and/); expect((await screen.findAllByText("Direct evidence", { selector: ".badge" })).length).toBe(2);
      expect(screen.getByText("Inference (weak overlap)", { selector: ".badge" })).toBeTruthy(); expect(screen.getByText("Unsupported by retrieved text", { selector: ".badge" })).toBeTruthy();
      expect(document.body.textContent).toContain("The programme served 120 schools in 2025.");                           // an evidence quote with its source
      expect(screen.getAllByText(/source 1/).length).toBeGreaterThan(0);
      expect(screen.getByText(/possible numeric conflict/i)).toBeTruthy(); expect(document.body.textContent).toMatch(/sources 1 vs 2/);
      expect(screen.getAllByText("full page retrieved", { selector: ".badge" }).length).toBe(2); expect(screen.getByText(/search snippet only — not evidence/)).toBeTruthy(); expect(document.body.textContent).toContain("retrieval failed: HTTP 403 from the site");
      expect(screen.getByText("Limitations")).toBeTruthy(); expect(screen.getByRole("button", { name: "Markdown" })).toBeTruthy(); expect(screen.getByRole("button", { name: "PDF" })).toBeTruthy();
    } finally { globalThis.fetch = real; }
  });
});

describe("AI-assisted editing flows (model replies come from the protocol stub; everything else is real)", () => {
  const session = async () => { const r = await (await fetch(BASE + "/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "tester", password: "another-pass-22" }) })).json(); tok = r.token; w.localStorage.setItem("nexora_token", tok); };
  it("Coding Studio: autonomous build plans, generates, tests in the sandbox and reports an honest verdict with a downloadable ZIP", async () => {
    await session(); mount("coding"); await heading("Coding Studio"); const st = await api("/code/status");
    type(screen.getByLabelText("Build goal"), "A tiny calculator library with add and subtract plus unit tests");
    if (!st.execution_available) click(screen.getByLabelText(/allow unverified/));
    click(screen.getByRole("button", { name: "Build" }));
    await screen.findByText(st.execution_available ? "verified" : "unverified", { selector: ".badge" }, { timeout: 60000 });
    expect(await screen.findByRole("button", { name: "Download ZIP" })).toBeTruthy(); expect(screen.getByRole("button", { name: "Open project" })).toBeTruthy();
    if (st.execution_available) expect(document.body.textContent).toMatch(/2 test\(s\) in the last run · 0 repair attempt\(s\) · 2 sandbox run\(s\)/);
    else expect(document.body.textContent).toMatch(/NOT executed/);
    expect(document.body.textContent).toMatch(/Steps \(/);
  }, 90000);
  it("Coding Studio: shows model-proposed files with diffs, rejects an unsafe path, and applies only the selected valid file", async () => {
    await session(); mount("coding"); await heading("Coding Studio"); type(screen.getByLabelText("Project name"), "Proposal Demo"); click(screen.getByRole("button", { name: "Create" })); await screen.findByRole("treeitem", { name: /^📄 main\.py$/ });
    fireEvent.change(screen.getByLabelText("Action"), { target: { value: "generate" } }); type(screen.getByLabelText("Instruction"), "PROPOSEFILE please"); click(screen.getByRole("button", { name: "Run" }));
    await screen.findByText(/NOT applied/); expect(await screen.findByText("util.py", { selector: "b" })).toBeTruthy(); expect(screen.getByText(/invalid:/)).toBeTruthy();                  // ../escape.py was rejected by the server's path validation
    const boxes = screen.getAllByRole("checkbox").filter((c) => (c as HTMLInputElement).disabled); expect(boxes.length).toBe(1);                                                  // the invalid proposal cannot be selected
    click(screen.getAllByText("Diff", { selector: "summary" })[0]); await screen.findByText(/\+X = 1/); expect((await api("/code/projects")).projects.length).toBeGreaterThan(0);
    const p = (await api("/code/projects")).projects.find((x: any) => x.name === "Proposal Demo"); expect((await api(`/code/projects/${p.id}`)).files.map((f: any) => f.path)).not.toContain("util.py");   // nothing written yet
    click(screen.getByRole("button", { name: "Apply selected" })); await screen.findByRole("treeitem", { name: /^📄 util\.py$/ });
    expect((await api(`/code/projects/${p.id}`)).files.map((f: any) => f.path)).toEqual(expect.arrayContaining(["util.py", "main.py"])); expect((await api(`/code/projects/${p.id}`)).files.map((f: any) => f.path)).not.toContain("escape.py");
  });
  it("Website Builder: generates a site from a description, refuses unsafe model output, and regenerates a file through a reviewable diff", async () => {
    await session(); mount("websites"); await heading("Website Builder"); type(screen.getByLabelText("Website description"), "GENEVIL a landing page"); click(screen.getByRole("button", { name: "Generate" })); expect((await screen.findByRole("alert")).textContent).toMatch(/failed validation/);
    type(screen.getByLabelText("Website description"), "GENWEBSITE a bakery landing page"); click(screen.getByRole("button", { name: "Generate" })); await screen.findByText(/references resolve/); expect((await screen.findAllByText("Bakery")).length).toBeGreaterThan(0);
    click(await screen.findByText("📄 styles.css")); type(screen.getByLabelText("Editor for styles.css"), "h1{color:#a50}"); click(screen.getByRole("tab", { name: "Regenerate with AI" }));
    type(screen.getByLabelText("Regeneration instruction"), "make the background pink"); click(screen.getByRole("button", { name: "Propose rewrite" })); await screen.findByText(/\+body\{background:#fee\}/);
    const site = (await api("/websites")).projects.find((x: any) => x.name === "Bakery"); expect((await api(`/websites/${site.id}`)).files_content["styles.css"]).not.toContain("background");   // proposal is not applied yet
    click(screen.getByRole("button", { name: "Apply" })); await waitFor(async () => expect((await api(`/websites/${site.id}`)).files_content["styles.css"]).toContain("background:#fee"));
  });
});

describe("Chat message identity, streaming and deletion (regression: wrong/duplicate message ids, React duplicate keys)", () => {
  const session = async () => { const r = await (await fetch(BASE + "/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: "tester", password: "another-pass-22" }) })).json(); tok = r.token; w.localStorage.setItem("nexora_token", tok); };
  const errors: string[] = [];
  const spyConsole = () => { errors.length = 0; vi.spyOn(console, "error").mockImplementation((...a: unknown[]) => { errors.push(a.map(String).join(" ")); }); };
  const keyWarnings = () => errors.filter((e) => /same key|unique "key"|Encountered two children/i.test(e));   // act() warnings are test-environment noise and are not counted
  const ids = () => Array.from(document.querySelectorAll(".msg[data-message-id]")).map((e) => (e as HTMLElement).dataset.messageId || "");
  const serverIds = async (cid: number) => (await api(`/conversations/${cid}`)).messages.map((m: any) => String(m.id));
  const clean = async () => { for (const c of await api("/conversations")) await api(`/conversations/${c.id}`, { method: "DELETE" }); };
  const newChat = async () => { await waitFor(() => expect(document.querySelector(".chat-list .btn.primary")).toBeTruthy()); const before = (await api("/conversations")).length; click(document.querySelector(".chat-list .btn.primary") as HTMLElement); await waitFor(async () => expect((await api("/conversations")).length).toBe(before + 1)); };    // the list can also contain a conversation titled "New chat"
  const send = async (text: string, n: number) => { type(await screen.findByLabelText("Message"), text); click(await btn("Send")); await waitFor(() => expect(document.querySelectorAll(".msg.assistant").length).toBe(n)); await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).toBeNull()); await waitFor(() => expect(ids().every((x) => x !== "")).toBe(true)); };

  it("consecutive streamed replies, attachment, regenerate: every message shows its real persisted id, ids are unique and ordered, and no key warning is raised", async () => {
    await session(); await clean(); spyConsole(); mount("chat"); await newChat();
    const up = document.querySelector("input[type=file]") as HTMLInputElement; Object.defineProperty(up, "files", { value: [file("leave.txt", "Employees get 25 days of annual leave.")], configurable: true }); fireEvent.change(up); await screen.findByText(/📎 leave\.txt/);
    await send("How many days of leave do I get?", 1); await send("calc 6*7", 2); await send("Say hello once more", 3); await send("And one last time", 4);
    const conv = (await api("/conversations"))[0]; expect(ids()).toEqual(await serverIds(conv.id)); expect(new Set(ids()).size).toBe(8); expect(ids().map(Number)).toEqual([...ids().map(Number)].sort((a, b) => a - b));
    click(screen.getByRole("button", { name: "Regenerate" })); await waitFor(async () => expect(ids()).toEqual(await serverIds(conv.id))); expect(ids().length).toBe(8); expect(new Set(ids()).size).toBe(8);   // regenerate replaced the last answer, no duplicates
    expect(document.querySelectorAll(".msg.user").length).toBe(4); expect(keyWarnings(), errors.join("\n")).toEqual([]);
  });

  it("switching conversations and reloading the app show exactly the persisted messages and ids", async () => {
    await session(); await clean(); spyConsole(); const r = mount("chat"); await newChat(); await send("first chat message", 1);
    const a = (await api("/conversations"))[0]; await newChat(); await send("second chat message", 1); await send("calc 1+1", 2);
    const b = (await api("/conversations"))[0]; expect(b.id).not.toBe(a.id); expect(ids()).toEqual(await serverIds(b.id));
    click(screen.getAllByText(/first chat message/, { selector: ".convitem span" })[0]); await waitFor(async () => expect(ids()).toEqual(await serverIds(a.id))); expect(document.querySelector(".msgs")!.textContent).not.toContain("second chat message");
    click(screen.getAllByText(/second chat message/, { selector: ".convitem span" })[0]); await waitFor(async () => expect(ids()).toEqual(await serverIds(b.id))); expect(ids().length).toBe(4);
    r.unmount(); cleanup(); mount("chat"); click((await screen.findAllByText(/second chat message/, { selector: ".convitem span" }))[0]); await waitFor(async () => expect(ids()).toEqual(await serverIds(b.id)));   // a full re-mount = page reload
    expect(keyWarnings(), errors.join("\n")).toEqual([]);
  });

  it("Stop keeps one partial answer with its real id, and a following message gets the next distinct id", async () => {
    await session(); await clean(); spyConsole(); mount("chat"); await newChat(); type(await screen.findByLabelText("Message"), "SLOWSTREAM please"); click(await btn("Send")); const stop = await btn("Stop"); await screen.findByText(/slow/, {}, { timeout: 10000 }); click(stop);
    const cid = (await api("/conversations"))[0].id; await waitFor(async () => expect((await serverIds(cid)).length).toBe(2), { timeout: 10000 }); await waitFor(async () => expect(ids()).toEqual(await serverIds(cid)));
    await send("hello after stop", 2); expect(ids()).toEqual(await serverIds(cid)); expect(new Set(ids()).size).toBe(4); expect(keyWarnings(), errors.join("\n")).toEqual([]);
  });

  it("deleting a conversation WHILE its reply is streaming aborts cleanly: nothing is saved, nothing reappears, ids never collide afterwards", async () => {
    await session(); await clean(); spyConsole(); mount("chat"); await newChat(); await send("an earlier exchange", 1); const keep = (await api("/conversations"))[0];
    await newChat(); type(await screen.findByLabelText("Message"), "SLOWSTREAM please"); click(await btn("Send")); await screen.findByText(/slow/, {}, { timeout: 10000 });
    const doomed = (await api("/conversations")).find((c: any) => c.id !== keep.id).id; click(await btn("Delete")); await confirmDialog("Delete");
    await waitFor(async () => expect((await api("/conversations")).map((c: any) => c.id)).toEqual([keep.id])); await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).toBeNull());
    await new Promise((r) => setTimeout(r, 1500)); expect((await fetch(`/api/conversations/${doomed}`, { headers: { Authorization: "Bearer " + tok } })).status).toBe(404);      // nothing resurrected it
    expect(screen.queryAllByRole("alert").map((a) => a.textContent)).toEqual([]);                                                                                         // no error banner either
    await newChat(); await send("a fresh conversation", 1); const fresh = (await api("/conversations"))[0]; expect(ids()).toEqual(await serverIds(fresh.id)); expect(new Set(ids()).size).toBe(2);
    expect(keyWarnings(), errors.join("\n")).toEqual([]); await clean();
  });

  it("clicking New chat and Send back-to-back creates exactly ONE conversation (no stray empty chat)", async () => {
    await session(); await clean(); spyConsole(); mount("chat"); await waitFor(() => expect(document.querySelector(".chat-list .btn.primary")).toBeTruthy());
    click(document.querySelector(".chat-list .btn.primary") as HTMLElement); type(screen.getByLabelText("Message"), "quick message"); click(screen.getByRole("button", { name: "Send" }));       // no awaits in between on purpose
    await waitFor(() => expect(document.querySelectorAll(".msg.assistant").length).toBe(1)); await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).toBeNull()); await waitFor(() => expect(ids().every((x) => x !== "")).toBe(true));   // wait until the stored messages replaced the optimistic ones
    const convs = await api("/conversations"); expect(convs.length).toBe(1); expect(ids()).toEqual(await serverIds(convs[0].id)); expect(keyWarnings(), errors.join("\n")).toEqual([]); await clean();
  });
});
