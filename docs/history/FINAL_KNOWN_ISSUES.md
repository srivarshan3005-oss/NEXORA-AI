# NEXORA AI — Known Issues

1. Frontend `package-lock.json` is absent. npm install timed out after 300 seconds in this environment; `npm ci` and production build are not verified.
2. The React application still lacks full conversation management, all 15 requested pages, account settings and complete responsive/browser accessibility verification.
3. Requested 12-specialist role taxonomy has not been mapped to persisted legacy agent IDs.
4. Live Ollama, embeddings and all-specialist real-model execution were not tested; this environment has no Ollama executable/service.
5. PostgreSQL and pgvector were not tested; no `NEXORA_TEST_DATABASE_URL`, PostgreSQL client or server was present.
6. 23 sandbox tests remain skipped because Bubblewrap is not installed; execution remains fail-closed.
7. Live external research provider/search and browser E2E were not verified.
8. Document Studio supports only existing UTF-8 TXT/MD/CSV ingestion; PDF, DOCX, document XLSX, OCR, page citations and model Q&A remain incomplete.
9. Data Intelligence XLSX parsing depends on pinned `openpyxl`; dedicated XLSX fixture test, chart rendering, data cleaning/transforms, XLSX export and AI analysis are incomplete.
10. Website generation requires real Ollama. React app generation, asset management and performance isolation are incomplete. Preview is a browser sandbox, not a process/OS sandbox.
11. General API rate limiting is absent; only login failure throttling is present and is process-local.
12. External-provider credentials are configured through server environment variables; no encrypted multi-user credential vault is implemented. External providers remain disabled by default.
13. Database backup/restore and safe live restore workflow are not implemented.
14. Generic scheduled automation and distributed worker coordination are not implemented; do not claim distributed execution.
15. Native Windows 11 PowerShell execution and clean installation were not tested because no Windows/PowerShell host is available.
16. No production deployment review or third-party penetration test was performed.

See `FINAL_TEST_RESULTS.md` and `FINAL_SECURITY_AUDIT.md` for exact classifications and commands.
