# Security: code-execution sandbox (v0.2.1)

Every guarantee is tied to automated tests in `tests/test_sandbox.py` (50 tests). Environment of the recorded results: Linux 6.18, bubblewrap 0.9.0, Python 3.12.3, Node 22; server as root (sandbox dropped to uid 65534) and, manually, as uid 1001.
The rest of the platform's security (accounts, per-user isolation, audit, throttling) is described in README/KNOWN_ISSUES and is basic (no CSRF/CORS review, local use only).

## Threat model
Hostile code (from a user or a model) is executed to run/test projects. It must not reach the network, host filesystem or secrets, or the API process; must not gain privileges; must not exhaust the machine. A Linux kernel vulnerability is out of scope (shared kernel).

## Execution path (`nexora/sandbox.py`)
`POST /api/sandbox/run` (login + `approve: true`) -> validate files (<= 50 files, 200 KB each, 1 MB total, safe relative paths, text) -> private temp dir -> `[setpriv (root only)] -> prlimit -> bwrap (+ seccomp fd) -> interpreter`. `build_command` is the only command builder; with any missing layer nothing runs.

## Guarantees and tests
| Guarantee | Mechanism | Tests |
|---|---|---|
| **Disabled safely, never unrestricted**: missing bwrap / prlimit / python3, root without setpriv, non-Linux, CPU architecture without a seccomp filter, `NEXORA_SANDBOX=none|unknown`, self-test failure or crash => 503, no process spawned. Each condition is tested on its own against a simulated healthy host (identical results with or without bubblewrap installed) | `status()` probes before use and runs a real hostile self-test (network blocked, process limit enforced, non-root, no capabilities, empty root, ptrace denied, seccomp active), cached 5 min | `test_simulated_healthy_host_*`, `test_each_missing_tool_*`, `test_setpriv_is_required_only_when_root`, `test_non_linux_*`, `test_cpu_architectures_*`, `test_configuration_*`, `test_selftest_*` (7 single-failure cases) |
| Hardened command | prlimit -> bwrap: `--unshare-all --disable-userns --cap-drop ALL --clearenv --die-with-parent --new-session --seccomp`, only `--ro-bind` + one sized tmpfs, `--remount-ro` on `/` and `/dev` | `test_build_command_*` |
| **Network: none** (host TCP port, external IP, DNS, host abstract unix socket, child process; only `lo`) | new net namespace | `test_network_is_completely_isolated` |
| **Filesystem**: only bin/dev/lib/lib64/proc/tmp/usr/work; no /etc /home /root /mnt /sys /var; host files invisible; project read-only; `/`, `/dev`, `/usr`, `/proc/sys` read-only; 64 MB tmpfs `/tmp`, empty each run; traversal/symlinks stay inside; no leaked fds; /proc/kcore, sysrq, /dev/mem, kmsg, disks unusable | read-only binds, tmpfs size, remount-ro | `test_filesystem_*`, `test_no_extra_file_descriptors_*` |
| **Host secrets**: empty environment (PATH, HOME, LANG, PWD); API-key canaries and `/proc/*/environ` leak nothing; host processes invisible | `--clearenv`, pid namespace | `test_host_secrets_never_reach_the_sandbox` |
| **No privilege escalation**: non-root uid, `setuid(0)`, mount, chroot, mknod, nested userns, sethostname, core_pattern denied; no capabilities; no_new_privs; seccomp mode 2 | uid drop, userns, cap-drop, seccomp | `test_no_privilege_escalation` |
| **ptrace and cross-process memory blocked** (ptrace on init/self/parent/other pids, process_vm_readv/writev, kcmp, pidfd_getfd -> EPERM, also in children); **every denied syscall returns EPERM**, normal Python/Node programs (threads, fork, sockets, sqlite, child processes) still work; BPF logic verified by an interpreter (x86_64 and aarch64, x32-ABI bypass, wrong ABI killed) | seccomp deny-list | `test_ptrace_and_cross_process_memory_*`, `test_every_denied_syscall_*`, `test_seccomp_filter_logic_*` |
| **Backend stays outside**: all six namespaces differ from the API process; its namespaces, uid, environment and filesystem view are unchanged; API keeps serving | separate processes | `test_sandbox_has_its_own_namespaces_and_the_backend_stays_outside` |
| **Children inherit** uid, empty capabilities, read-only /work, no network, identical rlimits; double-forked `setsid` daemons die with the run | inherited rlimits/namespaces/seccomp, pid-namespace teardown | `test_children_and_daemons_*` |
| **Limits**: wall clock (10 s default, 60 max, whole tree killed, SIGTERM-ignoring programs killed), CPU (wall+2 s), Python address space 512 MB (MemoryError at <= 520 MB), Node/other resident-memory watchdog 256 MB (2 GB address-space backstop), 64 processes/threads (400-fork and 600-thread bombs bounded), 64 KB output, 64 MB disk (ENOSPC), 10 MB per file, 256 fds, 64 KB stdin | prlimit + watchdog | `test_timeout_*`, `test_python_address_space_*`, `test_node_memory_*`, `test_process_and_thread_bombs_*`, `test_output_disk_and_fd_limits`, `test_stdin_is_capped` |
| **Forced termination and cleanup after crashes**: SIGKILL/exit codes reported; `kill(-1)` stays inside; an exception in the monitor kills the sandbox and removes the temp dir; **SIGKILL of the server process kills the sandbox** (die-with-parent) and the leaked temp dir is removed by the sweep; stale dirs only removed when old; no processes survive; concurrency capped at 2 (429) and released | `try/finally` kill, PDEATHSIG, `sweep_stale` | `test_forced_termination_*`, `test_a_crash_inside_the_monitor_*`, `test_killing_the_server_process_*`, `test_stale_directory_sweep_*`, `test_temporary_directories_*`, `test_concurrency_*`, `test_no_sandbox_processes_survive_*` |
| API: login, explicit approval, validation, audit entry | FastAPI | `test_api_requires_login_approval_and_valid_input_and_is_audited` |

## Findings made by testing (all fixed)
1. `/` and `/dev` inside the sandbox were writable, unsized tmpfs (RAM disks): fixed with `--remount-ro`.
2. RLIMIT_NPROC is not enforced for uid 0: a root-run fork bomb is unbounded (it crashed the original build container). The sandbox now refuses to run as root without dropping to an unprivileged uid, and the self-test proves the limit works before enabling execution.
3. Without Yama a sandboxed program could ptrace its own reaper and freeze the sandbox (self-DoS only): fixed with the seccomp filter; regression test requires EPERM.
4. An exception in the monitoring loop left the sandbox running: fixed (kill in `finally`) and tested; temp dirs leaked by a killed server are swept.
Also: the first version of the precondition tests were coupled to the host (4 failures on machines without bubblewrap) - redesigned.

## Remaining limitations
- Shared kernel: namespaces/seccomp are not a hardware boundary; a kernel bug could escape them. The seccomp filter is a deny-list (not an allow-list) and exists only for x86_64 and aarch64 (other CPUs are refused). Keep the kernel patched; for hostile multi-tenant use run the server in a VM.
- Linux only (WSL2 on Windows 11 with `bubblewrap`); some hosts forbid unprivileged user namespaces (e.g. certain Ubuntu 24.04 AppArmor setups) and then fail the self-test (disabled). No Docker backend.
- No cgroups: memory/process accounting uses rlimits + a 20 ms polling watchdog (brief overshoot possible, bounded by the address-space limits); the kernel process limit is a per-uid pool shared by concurrent runs and, for a non-root server, by that user's other processes (computed from the current task count).
- A just-killed sandbox can leave a zombie for ~1.5 s until the container's init reaps it (tests poll for this).
- Only host `python3` and `node` under `/usr` (no packages, network or pip/npm); interpreters elsewhere (nvm, pyenv) are not mounted. Global concurrency cap only; no per-user quota.
- Used by the Coding Studio and the tool registry; both refuse to run code when the self-test fails. Verified with bubblewrap 0.9.0 on one kernel/distro (all sandbox, coding and tool tests pass). On a machine without bubblewrap the sandbox tests skip (reason printed) - run them on Linux before relying on the sandbox.

## Agent tool boundary (orchestration milestone)

Agent tool permissions are default-deny and defined in the specialist catalog (`nexora/agents.py`). `tool_allowed()` gates dispatch; `invoke_tool()` validates the supported sandbox arguments and delegates to the existing `sandbox.execute()` implementation. Security and Tester receive a read-only sandbox capability status. **Model-generated text is never parsed as executable code or automatically passed to the sandbox.** Sandbox execution requires an explicit, validated server-side invocation. This prevents prompt injection from becoming arbitrary tool execution, but full model-initiated tool-calling workflows have not yet been implemented or security-reviewed.

## Research Engine outbound retrieval

The Research Engine only accepts absolute HTTP(S) URLs on ports 80/443, rejects URL credentials and local hostnames, resolves DNS and rejects non-global IP addresses, disables automatic redirects and validates each redirect target, restricts response content types, applies request timeouts, caps response bodies, and strips script/style/form/navigation-like content from extracted text. Source records and report exports are scoped to the authenticated owner. Search-provider URLs are validated before they are persisted as usable source records.

Residual limitations and current implementation details are documented in the upgraded section below. Research cancellation is cooperative. The default public search adapter is subject to the provider's availability and terms. Do not expose this service as an unrestricted public URL-fetch proxy; add rate limits, egress firewall policy and operational monitoring before public deployment.

## Research Engine outbound retrieval — upgraded

User-controlled source-page URLs are parsed strictly and restricted to HTTP/HTTPS on the scheme's default port. Credentials, control characters, malformed hostnames and local-only suffixes are rejected. DNS is resolved with a bounded wait; every returned address must be globally routable (mixed public/private DNS answers fail closed). The retrieval transport connects directly to a validated IP address instead of resolving the hostname again. HTTPS certificate verification and SNI continue to use the original hostname.

Redirects are not followed automatically. Each redirect target is resolved and validated afresh and is subject to the same IP pinning. Retrieval has a redirect cap, a 1.5 MB response cap, supported text content types, bounded DNS/connect/read/total timeout, and no automatic decompression. HTML extraction omits script, style, template, iframe, form, navigation and similar elements. Search snippets remain discovery leads and cannot support claims.

Retrieved page text is treated as untrusted data in an explicitly bounded Ollama prompt; model-authored citation IDs are discarded. Claim evidence links are attached by application code only when a full page was retrieved and independently matched. These controls reduce SSRF and prompt-injection risk but do not guarantee model immunity or prove factual truth. Add network-level egress restrictions, provider rate limits, observability and security review before exposing the service publicly.


## Windows 11 integration and operational safety

The Windows integration scripts do not require Docker or administrator privileges for the core application. PostgreSQL+pgvector is optional and can run as a native Windows service. Use only a disposable database for migration/integration tests; the PostgreSQL test suite migrates the configured database to Alembic head and creates test data. Never supply a production database URL.

The live 12-agent/Research workflow uses a temporary SQLite database and a diagnostic-only user, not the normal NEXORA database. Ollama inference can consume significant RAM/VRAM and may take several minutes. The script applies bounded HTTP timeouts, but model generation and full orchestration can take up to the configured workflow timeout.

The diagnostic report should be reviewed before sharing; redact database URLs, API keys and any environment-specific details. Native Windows code sandbox execution remains disabled unless a supported isolated Linux/WSL2 backend is available. Do not weaken fail-closed sandbox settings to obtain a passing test.

## Data and website storage

New data and website storage is scoped by authenticated user ID and resolved paths must remain under the user's workspace. Upload size/format validation and website project path traversal checks are covered by tests. Website preview uses a sandboxed iframe (`allow-scripts` only, no same-origin permission) with CSP blocking network connections and form submission. It is a browser-origin boundary, not a process sandbox. Tool file writes require explicit approval; code execution still depends on the existing fail-closed OS sandbox. Rate limiting and encrypted provider credentials are described under Platform controls below. NEXORA is designed for local/trusted-network use: do not expose it directly to the public internet without a reverse proxy, TLS and `NEXORA_ALLOW_REGISTRATION=false`.

## Public deployment review (Render Free + Neon Free)

Reviewed in code and tests; not a third-party penetration test. Nothing was weakened; additions only apply with `NEXORA_ENV=production` unless noted.

- **Secrets:** none are committed (`.env*` ignored; the repo contains placeholders only). Production refuses to start without `NEXORA_SECRET_KEY` (otherwise the Fernet key would live on an ephemeral disk) and never prints secret values in errors (tested). Provider keys are encrypted in the database; the browser never receives them; administrators alone see the last four characters; non-admins cannot read or change them (tested).
- **Admin bootstrap:** the first administrator comes from `NEXORA_ADMIN_USERNAME`/`NEXORA_ADMIN_PASSWORD` (8-200 characters), only when no account exists, never overwrites anything, and the password never reaches logs (tested). "First visitor becomes administrator" is refused in production unless `NEXORA_ALLOW_FIRST_VISITOR_ADMIN=true`.
- **Registration policy:** defaults to closed on Render. There is no admin "create user" screen; to invite someone, open registration temporarily. Open registration plus a shared cloud AI key lets any visitor spend that key's quota and server CPU - the main abuse risk of a public deployment.
- **Passwords and sessions:** unchanged - PBKDF2-SHA256 (600,000 iterations), per-username and per-address login throttling, signed expiring sessions (default 7 days, optional idle timeout), session list and revoke. HSTS is added when `NEXORA_HSTS=true`.
- **Client address:** `NEXORA_CLIENT_IP_HEADER=cf-connecting-ip` makes limits use the edge-set address; a missing/malformed header falls back to the TCP peer, never to a client-controlled value. uvicorn's X-Forwarded-For trust is disabled in production because Render sets `FORWARDED_ALLOW_IPS=*`; with it enabled a forged header evaded the per-address limit (reproduced). Whether Render's edge really sets `cf-connecting-ip` is **not verified**.
- **API surface:** `/docs`, `/redoc`, `/openapi.json` are disabled in production; `/api/health` is DB-free and unauthenticated; `/api/health/ready` and `/api/deployment` need sign-in.
- **Uploads:** 2 MB text / 25 MB binary caps enforced (413 verified), extracted text and chunk caps unchanged.
- **User isolation:** the route-sweep test (every route rejects missing/invalid credentials) and cross-user isolation tests pass on SQLite and on local PostgreSQL.
- **Rate limits:** per-process memory; reset on restart; fine for a single instance.
- **Website preview:** user HTML is served only in a CSP-sandboxed opaque origin; this is browser isolation, not OS isolation.
- **Code execution:** disabled on Render (no bubblewrap); it never falls back to unrestricted execution.

## Platform controls (0.6.0, unchanged in 0.7.0)

* **Secrets**: provider API keys are stored encrypted (Fernet; `NEXORA_SECRET_KEY`, or a key file created next to the database with owner-only permissions) and are never returned by the API. Backups blank them.
* **Request hardening**: per-client rate limits (`NEXORA_RATE_LIMIT`, `NEXORA_AUTH_RATE_LIMIT`, `NEXORA_HEAVY_RATE_LIMIT`; HTTP 429 with `Retry-After`; per process), security headers including a strict CSP
  (`script-src 'self'`, no `unsafe-eval`, `frame-ancestors 'none'`), CORS limited to explicit origins (`*` is refused), generic error bodies without stack traces.
* **Sessions**: hashed tokens, configurable lifetime and optional idle timeout; revoking a session signs the UI out.
* **Backups**: restore is admin-only, requires typed confirmation, validates the archive, takes a safety backup first and rolls back on failure.
* **Tools**: typed registry with per-tool permissions, approval for risky tools, rate limits and an audit trail.
* Not covered: no third-party penetration test or production deployment review. See KNOWN_ISSUES.md.

## Autonomous builds and agent tools (0.7.0)

* Generated code only ever runs in the OS sandbox; there is no host fallback. Without the sandbox a build is refused unless the user explicitly requests an unverified (never executed) build.
* Generated files pass the same path validation as manual edits (no traversal, size/count limits) and are recorded in the revertable change history. A deterministic quality gate flags syntax errors and secret-like tokens.
* A repair that reduces the number of executed tests cannot produce a `verified` result.
* Agent tool calls are default-deny, read-only, owner-scoped, rate-limited by the registry and written to the tool audit log. Tool output is treated as untrusted data.
* Dependency status at release: `pip-audit` on `requirements.txt` and `requirements-dev.txt` reported no known vulnerabilities; `npm audit --omit=dev` reported none. Three advisories remain in the dev-only vitest toolchain (not shipped, not executed in production).
