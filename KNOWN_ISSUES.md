# Known issues and limitations - NEXORA AI 0.7.0

## Not verified in the build environment

0. **Windows 11 + Application Control with the DOCX fix.** The lxml-free DOCX path and the per-package checker were verified on Linux (including a simulated lxml block and a PowerShell 7 parse/run of the changed script block) but NOT on a real Windows 11 host under the blocking policy. Other unsigned native files (Pillow, cryptography, pypdfium2, psycopg) loaded for the reporter but were not re-tested by us; run `.\check-environment.ps1` on the target PC.
1. **Native Windows 11 execution.** All PowerShell scripts parse cleanly under PowerShell 7.4 and the Python they call was exercised on Linux, but no Windows host was available.
   Run `.\check-environment.ps1` and `.\windows-integration.ps1` on the target PC and keep its report.
2. **Real model output.** No Ollama model could be downloaded in the build environment. Everything model-backed (chat, the 12 agents, the autonomous build) was verified against protocol stubs;
   answer quality, embedding quality and `windows-live-workflows.ps1` are untested with a real model.
3. **Live web search** (DuckDuckGo HTML, optional Brave) was not reachable from the build environment; research was verified with local fixtures. Real-browser checks used Chromium on Linux; Edge/Chrome on Windows were not run.
4. No production deployment review or third-party penetration test was done.
5. Three advisories remain in the dev-only vitest toolchain (`npm audit`); they are not shipped and not used in production.

## DOCX reader limitations (same as the python-docx behaviour it replaced)

* Text inside tracked insertions (`w:ins`), content controls (`w:sdt`), text boxes, headers/footers, footnotes and comments is not extracted; only direct runs and hyperlinks of body paragraphs and table cells are read. A document made only of such content is reported as `empty`.
* Only the standard (Transitional) .docx format is supported. "Strict Open XML" documents are rejected with a clear 422 message; re-save them as a regular .docx.
* Nested tables are not read (a table inside a table cell is ignored, as before). There is no DOCX export feature.

## By design

6. **Code execution requires Linux + bubblewrap.** On native Windows it is disabled (use WSL2). It never falls back to unrestricted execution. See SECURITY.md.
7. **Website preview** is a browser sandbox (iframe without same-origin), not an OS-level sandbox.
8. **Research evidence and conflict detection are heuristic**; they do not prove truth or source credibility. Prompt injection is mitigated, not eliminated.
9. **Workers are in-process** with database leases. Background tasks and research jobs coordinate across API processes on one database, but this is not a distributed queue.
10. **Cancellation is cooperative**: an in-flight model or network call finishes or times out first.
11. **Search provider availability and terms may change**; Brave may incur charges under its plan. External model providers are disabled by default.
12. Rate limiting counters and login throttling are per process. Set `NEXORA_TRUST_PROXY=true` only behind a reverse proxy you control.
13. The seccomp filter is a deny-list for x86_64/aarch64 and namespaces share the host kernel; for hostile multi-tenant use run the server in a VM.
14. `HEAD /` returns 405 (GET works); cosmetic.
15. **Autonomous builds** verify generated code only against tests written by the same model; the sandbox is Linux-only, so on native Windows a build can only be `unverified` (use WSL2). Builds support Python and Node.js, standard library only, up to 20 files.
16. **Agent tool use** is a single bounded round of read-only registry tools per agent; there is no multi-step tool loop.
17. The 12 requested role names are mapped onto the original 12 agents through role-specific prompts, not separate implementations. Voice capabilities were not part of the preserved codebase.
