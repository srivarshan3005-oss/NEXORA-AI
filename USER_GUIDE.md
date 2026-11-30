# User Guide — NEXORA AI

## Sign in

Register or sign in through the local web interface. The first registered user receives the administrator role under the current account bootstrap logic. Do not expose an unprotected instance to a public network.

## Research Engine

Open the Research Engine view, enter a specific question, choose the available search provider and start a project. Review the report's claim labels, evidence excerpts, source retrieval status, conflicts and limitations. Search snippets are leads, not citation-eligible full-page evidence. Export a completed report as Markdown or PDF. Retry and cancel controls depend on persisted job state and cooperative cancellation.

## Agent jobs

Open the 12-agent workspace, submit a task and monitor its status, progress and current specialist. Pause/resume/cancel/retry are state controls; cancellation is cooperative and cannot instantly interrupt an in-flight model/network request. Review the final synthesis and structural verification note. Structural checks are not proof of factual correctness.

## Chat and data

Chat supports model selection, attachments, project context, regenerate, Stop (the partial answer is kept) and conversation rename/pin/archive/export/delete. With no model connected NEXORA says so; its built-in tools (for example `calc 12*(3+4)`, `note: buy milk`) still work.

## Memory and privacy

Memory can be enabled/disabled per account and entries can be listed, searched, edited and deleted through the API. Do not save secrets or sensitive personal information. User-scoped records must remain private; report suspected isolation failures immediately.

## Local model

Ollama is preferred. When Ollama is unavailable, the app must report that no language model is connected rather than fabricate an AI answer. Built-in deterministic tools are not an LLM.

## Workspace pages

After signing in, the sidebar offers 15 pages: Dashboard, Chat, Agent Workspace, Research, Document Studio, Coding Studio, Website Builder, Data Intelligence, Memory, Background Tasks, Tools Registry, Provider Settings, Database Management, Backup and Restore and Account Settings.

* **Document Studio**: upload PDF, DOCX, TXT, MD, CSV, XLSX or images; search, ask questions with page citations, summarise, compare, extract. Scanned files need Tesseract, otherwise they are marked `ocr_unavailable`.
* **Coding Studio**: edit project files, review diffs, revert, ask the model for a proposal (you apply it), run tests/code in the sandbox when it is available (Linux + bubblewrap).
* **Website Builder**: static or React scaffolds, AI generation/regeneration (needs a model), assets, sandboxed preview, ZIP export.
* **Data Intelligence**: upload CSV/XLSX, check quality, transform into a new version, chart, export CSV/XLSX.
* **Backup and Restore** (admin): create, validate, trial-restore, and live-restore a backup (you must type the confirmation text).
* **Provider Settings**: test the Ollama connection and a real generation, list installed models; API keys are stored encrypted and never shown.

## Autonomous build (Coding Studio)

Type what you want built (for example "a Python library that parses ISO-8601 durations, with unit tests"), choose Python or Node.js and the number of repair attempts (0-5), and press **Build**.
NEXORA plans the project, writes the files, runs the tests **inside the sandbox**, feeds failures back to the model for repair (never deleting tests to get a pass), runs the tests a second time,
writes a build-report file and offers **Open project** and **Download ZIP**. You can pause, resume or cancel; a restart of the server resumes the build from its last checkpoint.

* **verified** = at least one real test case ran and passed twice, and the number of tests never dropped. The tests are written by the same model, so this shows the code agrees with *its own* tests, not that they capture your intent: read the code.
* **failed** = the repair budget ran out or the model produced nothing usable. The partial project is kept and labelled.
* **unverified** = you ticked *allow unverified* because the sandbox is unavailable (native Windows): files were generated but **never executed**.
* A language model is required. With none connected, the build stops with that reason and fabricates nothing.
