# NEXORA AI — Security Audit

Date: 2026-11-26  
Scope: recovered Phase 1 source plus Phase 2 changes in this checkpoint. This is a code review and regression-test summary, not a third-party penetration test.

## Preserved controls

- PBKDF2-HMAC-SHA256 password hashing with per-password salt and constant-time hash comparison.
- Server-side sessions store only SHA-256 token hashes; bearer authentication and expiry checks are retained.
- Login failure throttling exists (in-process; not distributed).
- User ownership is applied to conversations, documents, memory, agent jobs, research projects and new studio files.
- SQL values use bound parameters through the existing core layer.
- Research Engine SSRF controls, DNS validation/pinning, redirect revalidation and private-address rejection were preserved.
- Sandbox refuses execution when Bubblewrap isolation is unavailable; no unrestricted fallback was added.

## Phase 2 security controls

- Data uploads are restricted to CSV/XLSX, 8 MiB, stored under a user-specific workspace path and validated by parser.
- Dataset IDs are strict 32-character lowercase hex identifiers.
- Website files are stored under user-specific directories; resolved paths must remain beneath the project root.
- Website file content has a 500 KiB per-file limit; project source ZIP excludes project metadata.
- Website preview uses a sandboxed iframe without `allow-same-origin`; CSP blocks network fetch/connect, forms, base URL changes and remote resources. Preview scripts are allowed so generated local JavaScript can run; an opaque-origin iframe is not a complete process isolation boundary.
- Tool file writes require explicit approval; sandbox code execution still requires explicit approval and OS isolation.
- Tool execution is authenticated and audited.

## Findings / residual risks

| Severity | Finding | Status / recommendation |
|---|---|---|
| High (deployment) | No general API rate limiter; only login failure throttling exists | Restrict network exposure; add tested per-user/IP throttling before public deployment |
| High (feature gap) | Native Windows sandbox is not available; Bubblewrap tests skipped here | Keep code execution disabled unless supported isolation is verified |
| Medium | Login throttling state is process-local and resets on restart | Use persistent/shared limiter if multi-worker or exposed deployment is required |
| Medium | Optional external-provider secrets are environment variables, not an encrypted credential vault | Keep external provider disabled by default; secure OS environment and logs; implement secret store before enabling for multi-user hosts |
| Medium | No formal browser security test of generated-site iframe or adversarial JS resource exhaustion | Review generated code; consider preview time/resource controls and dedicated origin/process |
| Medium | Upload support does not include PDF/DOCX/OCR; current docs endpoint accepts only UTF-8 TXT/MD/CSV | Do not claim broader extraction |
| Medium | General CORS policy is not configurable; app currently serves same-origin frontend and does not add permissive CORS middleware | Keep same-origin deployment; define explicit allowlist if separate frontend origin is introduced |
| Low | New CSV parser materializes dataset rows in memory, capped at 100,000 rows and 8 MiB upload | For larger data, use streaming/columnar processing with resource quotas |
| Low | Website generated content is model output and remains untrusted | Preview sandbox and inspect source before exporting/running outside preview |

## Tests

`python -m pytest -q`: 112 passed, 30 skipped, 0 failed. New tests cover cross-user dataset/project isolation, upload extension rejection, path traversal, explicit tool-write approval and sandbox execution rejection. Live PostgreSQL, Ollama, browser and Windows checks remain unverified.

## Release decision

Do not label this checkpoint production-ready or expose it to untrusted networks. No critical regression was observed in the executed test suite, but the residual high-severity deployment/feature gaps above must be addressed and verified before public deployment.
