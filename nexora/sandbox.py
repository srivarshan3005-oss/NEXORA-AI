"""Isolated code execution with Bubblewrap. Untrusted code NEVER runs in the API process and is NEVER run unrestricted.

Layers (all verified by tests/test_sandbox.py and by a self-test the server runs before it will execute anything):
  * privilege drop   - when the server is root the sandbox is started as an unprivileged uid (setpriv). This matters: RLIMIT_NPROC is not enforced for uid 0,
                       so a root-run fork bomb is unbounded (it crashed the build container once). If the drop is impossible, execution is DISABLED.
  * namespaces       - bwrap --unshare-all: new user/pid/net/ipc/uts/cgroup namespaces; nested user namespaces disabled; no network at all.
  * filesystem       - empty root: read-only /usr (+ symlinks), minimal /dev and /proc of the new pid namespace, the project mounted READ-ONLY at /work,
                       a 64 MB tmpfs at /tmp (the only writable place). No /etc, /home, /root, /mnt, no host secrets. Environment is cleared.
  * seccomp          - a syscall deny-list (ptrace, process_vm_*, mount family, kexec, bpf, perf, keyctl, io_uring, unshare/setns, module loading, clock/hostname setters...) returns EPERM;
                       foreign-ABI syscalls kill the process. Unsupported CPU architectures => execution disabled.
  * capabilities     - all dropped; no_new_privs; setuid binaries cannot be reached (nothing writable+executable that is not tmpfs; /usr is read-only).
  * resource limits  - prlimit: CPU seconds, address space, file size, open files, process count (per-uid); plus a watchdog for wall-clock, resident memory
                       and process-group size; output capped at 64 KB per stream.
  * lifetime         - own session/process group, SIGKILL of the group at the end; pid-namespace teardown kills anything that escaped the group;
                       --die-with-parent; the temporary project directory is always removed.
If bwrap/prlimit/namespaces are unavailable, or the self-test fails, `status()["available"]` is False and `execute` raises SandboxUnavailable."""
import os, platform, re, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from .core import E

LIMITS = {"wall_s": 10, "max_wall_s": 60, "mem_mb": 256, "out_bytes": 64_000, "procs": 64, "tmp_mb": 64, "fsize_mb": 10, "nofile": 256, "stdin_bytes": 64_000,
          "max_files": 50, "max_file_bytes": 200_000, "max_total_bytes": 1_000_000}
LANGS = {"python": {"ext": ".py", "exe": "python3", "test": ["-m", "unittest", "discover", "-s", ".", "-p", "test*.py"], "as_mb": 512},
         "node": {"ext": ".js", "exe": "node", "test": ["--test"], "as_mb": 2048}}   # V8 needs a large virtual reservation; its heap is capped by flag + RSS watchdog
class SandboxUnavailable(Exception): pass
class Busy(Exception): pass
_sem, _state, _slock = threading.BoundedSemaphore(2), {}, threading.Lock()
PATH_RE = re.compile(r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+)*$")

def _is_linux(): return sys.platform.startswith("linux")

# x86_64 / aarch64 syscall numbers denied with EPERM (defence in depth on top of namespaces and dropped capabilities)
_ARCH = {"x86_64": (0xC000003E, dict(ptrace=101, process_vm_readv=310, process_vm_writev=311, kexec_load=246, kexec_file_load=320, perf_event_open=298, bpf=321, keyctl=250, add_key=248,
         request_key=249, userfaultfd=323, io_uring_setup=425, io_uring_enter=426, io_uring_register=427, unshare=272, setns=308, mount=165, umount2=166, pivot_root=155, chroot=161,
         open_by_handle_at=304, name_to_handle_at=303, reboot=169, swapon=167, swapoff=168, init_module=175, finit_module=313, delete_module=176, acct=163, settimeofday=164,
         clock_settime=227, clock_adjtime=305, adjtimex=159, sethostname=170, setdomainname=171, iopl=172, ioperm=173, quotactl=179, lookup_dcookie=212, move_pages=279,
         migrate_pages=256, kcmp=312, pidfd_getfd=438, process_madvise=440, fsopen=430, fsmount=432, fsconfig=431, move_mount=429, open_tree=428, mount_setattr=442, fspick=433,
         uselib=134, vhangup=153, modify_ldt=154, syslog=103)),
         "aarch64": (0xC00000B7, dict(ptrace=117, process_vm_readv=270, process_vm_writev=271, kexec_load=104, kexec_file_load=294, perf_event_open=241, bpf=280, keyctl=219, add_key=217,
         request_key=218, userfaultfd=282, io_uring_setup=425, io_uring_enter=426, io_uring_register=427, unshare=97, setns=268, mount=40, umount2=39, pivot_root=41, chroot=51,
         open_by_handle_at=265, name_to_handle_at=264, reboot=142, swapon=224, swapoff=225, init_module=105, finit_module=273, delete_module=106, acct=89, settimeofday=170,
         clock_settime=112, clock_adjtime=266, adjtimex=171, sethostname=161, setdomainname=162, quotactl=60, lookup_dcookie=18, move_pages=239, migrate_pages=238, kcmp=272,
         pidfd_getfd=438, process_madvise=440, fsopen=430, fsmount=432, fsconfig=431, move_mount=429, open_tree=428, mount_setattr=442, fspick=433, vhangup=58, syslog=116))}
def seccomp_filter(machine=None):
    """Classic-BPF program: wrong ABI -> KILL_PROCESS; x32 range (x86_64) and every denied syscall -> ERRNO(EPERM); everything else allowed."""
    m = machine or platform.machine(); arch, nums = _ARCH.get(m, (None, None))
    if not arch: raise SandboxUnavailable(f"no seccomp filter is available for CPU architecture '{m}'; refusing to run code without one")
    nrs = sorted(set(nums.values())); x32 = m == "x86_64"; n = len(nrs)
    first = 4 + (1 if x32 else 0); allow = first + n; err = allow + 1
    ins = [(0x20, 0, 0, 4), (0x15, 1, 0, arch), (0x06, 0, 0, 0x80000000), (0x20, 0, 0, 0)]
    if x32: ins.append((0x35, err - (4 + 1), 0, 0x40000000))   # BPF_JGE: syscall numbers >= 0x40000000 (x32 ABI) are refused
    ins += [(0x15, err - (first + i + 1), 0, nr) for i, nr in enumerate(nrs)] + [(0x06, 0, 0, 0x7FFF0000), (0x06, 0, 0, 0x00050001)]
    return b"".join(struct.pack("<HBBI", *i) for i in ins)

def sandbox_uid():
    u = int(E("NEXORA_SANDBOX_UID") or 65534)
    if u <= 0: raise SandboxUnavailable("NEXORA_SANDBOX_UID must not be 0")
    return u
def _exe(name):
    for d in ("/usr/bin", "/usr/local/bin"):
        if (Path(d) / name).exists(): return str(Path(d) / name)
    return None
def _tasks_of(uid):
    n = 0
    for d in os.listdir("/proc"):
        if d.isdigit():
            try: n += os.stat(f"/proc/{d}").st_uid == uid
            except OSError: pass
    return n

def validate_files(files):
    if not isinstance(files, dict) or not files: raise ValueError("files must be a non-empty object")
    if len(files) > LIMITS["max_files"]: raise ValueError(f"at most {LIMITS['max_files']} files")
    total = 0
    for p, c in files.items():
        if not isinstance(p, str) or not PATH_RE.match(p) or len(p) > 200 or any(s in ("", ".", "..") for s in p.split("/")): raise ValueError(f"invalid path {p!r}")
        if not isinstance(c, str) or len(c.encode()) > LIMITS["max_file_bytes"] or "\x00" in c: raise ValueError(f"file {p!r} is too large or not text")
        total += len(c.encode())
    if total > LIMITS["max_total_bytes"]: raise ValueError("project is too large to run")

def build_command(workdir, lang, argv, wall_s, procs=None, nproc_base=None, seccomp_fd=None):
    """The ONLY way commands are built: always prlimit -> bwrap. Returns the argv list (also used by tests to audit the flags)."""
    exe = _exe(LANGS[lang]["exe"])
    if not exe: raise SandboxUnavailable(f"{lang} is not installed on this server")
    procs = procs or LIMITS["procs"]; uid = sandbox_uid()
    base = _tasks_of(uid) if nproc_base is None else nproc_base
    pre = []
    if os.geteuid() == 0: pre = ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups"]
    pr = ["prlimit", f"--cpu={int(wall_s) + 2}", f"--as={LANGS[lang]['as_mb'] * 1024 * 1024}", f"--fsize={LIMITS['fsize_mb'] * 1024 * 1024}", f"--nofile={LIMITS['nofile']}", "--core=0", f"--nproc={base + procs * 2 + 4}", "--"]
    if seccomp_fd is None: raise SandboxUnavailable("internal error: no seccomp filter supplied")
    bw = ["bwrap", "--unshare-all", "--unshare-user", "--disable-userns", "--hostname", "sandbox", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--seccomp", str(seccomp_fd), "--clearenv",
          "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib"]
    if Path("/lib64").exists(): bw += ["--symlink", "usr/lib64", "/lib64"]
    bw += ["--proc", "/proc", "--dev", "/dev", "--size", str(LIMITS["tmp_mb"] * 1024 * 1024), "--tmpfs", "/tmp", "--ro-bind", str(workdir), "/work", "--remount-ro", "/", "--remount-ro", "/dev", "--chdir", "/work"]   # root and /dev are tmpfs: make them read-only so they cannot be used as an unlimited RAM disk
    for k, v in (("PATH", "/usr/local/bin:/usr/bin:/bin"), ("HOME", "/tmp"), ("LANG", "C.UTF-8"), ("PYTHONDONTWRITEBYTECODE", "1"), ("NO_COLOR", "1")): bw += ["--setenv", k, v]
    flags = [f"--max-old-space-size={max(32, LIMITS['mem_mb'] - 64)}"] if lang == "node" else []
    return pre + pr + bw + ["--", exe] + flags + argv

def _pgrp_stats(pgid):
    n, rss = 0, 0
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                f = Path(f"/proc/{d}/stat").read_text(); f = f[f.rindex(")") + 2:].split()
                if int(f[2]) == pgid: n += 1; rss += int(f[21]) * os.sysconf("SC_PAGE_SIZE")
            except (OSError, ValueError, IndexError): continue
    return n, rss

def sweep_stale(max_age=600):
    """Remove temp project directories left behind by a crashed/killed server (runs last at most 60 s)."""
    n = 0
    for d in Path(tempfile.gettempdir()).glob("nexora-sbx-*"):
        try:
            if time.time() - d.stat().st_mtime > max_age: shutil.rmtree(d, ignore_errors=True); n += 1
        except OSError: pass
    return n

def _run(files, lang, argv, wall, stdin="", procs=None):
    """Spawn, watch, kill, clean. Whatever happens (timeout, limits, an exception in this process) the sandbox process group is killed and the directory removed."""
    if not _sem.acquire(blocking=False): raise Busy("the sandbox is busy; try again shortly")
    t0 = time.time(); res = {"backend": "bwrap", "language": lang, "limits": {"wall_s": wall, "mem_mb": LIMITS["mem_mb"], "procs": procs or LIMITS["procs"], "network": False, "tmp_mb": LIMITS["tmp_mb"]}}
    mfd = None
    try:
        mfd = os.memfd_create("nexora-seccomp"); os.write(mfd, seccomp_filter()); os.lseek(mfd, 0, os.SEEK_SET)
        with tempfile.TemporaryDirectory(prefix="nexora-sbx-") as d:
            root = Path(d).resolve(); os.chmod(root, 0o755)
            for p, content in files.items():
                t = (root / p).resolve()
                if root not in t.parents: raise ValueError("unsafe path")
                t.parent.mkdir(parents=True, exist_ok=True); t.write_text(content, encoding="utf-8")
            for p in root.rglob("*"): os.chmod(p, 0o755 if p.is_dir() else 0o644)
            cmd = build_command(root, lang, argv, wall, procs, seccomp_fd=mfd)
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, pass_fds=(mfd,), env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
            os.close(mfd); mfd = None
            out, why = {"o": b"", "e": b"", "trunc": False}, {"v": None}
            def kill(reason=None):
                why["v"] = why["v"] or reason
                try: os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError): pass
            try:
                def pump(stream, key):
                    while True:
                        chunk = stream.read(4096)
                        if not chunk: break
                        if len(out[key]) < LIMITS["out_bytes"]: out[key] += chunk[: LIMITS["out_bytes"] - len(out[key])]
                        else: out["trunc"] = True
                ths = [threading.Thread(target=pump, args=(proc.stdout, "o"), daemon=True), threading.Thread(target=pump, args=(proc.stderr, "e"), daemon=True)]; [t.start() for t in ths]
                def feed():
                    try: proc.stdin.write(stdin.encode()[: LIMITS["stdin_bytes"]]); proc.stdin.close()
                    except OSError: pass
                threading.Thread(target=feed, daemon=True).start()
                while proc.poll() is None:
                    if time.time() - t0 > wall: kill("timeout"); break
                    n, rss = _pgrp_stats(proc.pid)
                    if rss > LIMITS["mem_mb"] * 1024 * 1024: kill("memory"); break
                    if n > (procs or LIMITS["procs"]): kill("processes"); break
                    time.sleep(0.02)
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired: kill("timeout"); proc.wait(timeout=10)
                [t.join(timeout=5) for t in ths]
            finally:
                kill()                      # also on exceptions in this process: nothing may keep running
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired: pass
            code = proc.returncode; st = {"timeout": "timeout", "memory": "killed_memory", "processes": "killed_processes"}.get(why["v"]) or ("ok" if code == 0 else "error")
            res.update(status=st, exit_code=code, stdout=out["o"].decode("utf-8", "replace"), stderr=out["e"].decode("utf-8", "replace"), truncated=out["trunc"])
    finally:
        if mfd is not None: os.close(mfd)
        _sem.release(); res["duration_ms"] = int((time.time() - t0) * 1000)
    return res

SELFTEST = '''import os, socket, time
try:
    socket.create_connection(("127.0.0.1", PORT), 1); print("net=OPEN")
except OSError: print("net=blocked")
n = 0
for _ in range(80):
    try: pid = os.fork()
    except OSError: print("fork=limited"); break
    if pid == 0: time.sleep(3); os._exit(0)
    n += 1
else: print("fork=UNLIMITED")
print("uid=%d" % os.getuid())
print("cap=" + [l.split()[1] for l in open("/proc/self/status") if l.startswith("CapEff")][0])
print("ls=" + ",".join(sorted(os.listdir("/"))))
import ctypes
libc = ctypes.CDLL(None, use_errno=True)
print("ptrace=" + ("ATTACHED" if libc.ptrace(16, 1, 0, 0) == 0 else "denied"))
print("seccomp=" + [l.split()[1] for l in open("/proc/self/status") if l.startswith("Seccomp:")][0])
'''
def _selftest():
    """Runs a real sandboxed program and checks the guarantees the server depends on. Any doubt => (False, reason)."""
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    try:
        r = _run({"t.py": SELFTEST.replace("PORT", str(srv.getsockname()[1]))}, "python", ["t.py"], 15, procs=8)
    finally: srv.close()
    kv = dict(l.split("=", 1) for l in r.get("stdout", "").splitlines() if "=" in l)
    if r.get("status") != "ok": return False, f"self-test program failed: {(r.get('stderr') or r.get('status'))[:200]}", kv
    bad = [m for m, c in (("network is reachable from the sandbox", kv.get("net") != "blocked"), ("process limit is not enforced", kv.get("fork") != "limited"),
                          ("sandbox runs as root", kv.get("uid") in (None, "0")), ("capabilities not dropped", kv.get("cap") != "0000000000000000"),
                          ("host paths visible", not set(kv.get("ls", "").split(",")) <= {"bin", "dev", "lib", "lib64", "proc", "tmp", "usr", "work"}),
                          ("ptrace is not blocked", kv.get("ptrace") != "denied"), ("seccomp filter is not active", kv.get("seccomp") != "2")) if c]
    return (not bad), "; ".join(bad), kv

def status(refresh=False):
    want = (E("NEXORA_SANDBOX") or "auto").lower()
    with _slock:
        if not refresh and _state.get("want") == want and time.time() - _state.get("t", 0) < 300: return _state["v"]
        v = {"available": False, "backend": "none", "reason": "", "requested": want, "languages": {}, "limits": dict(LIMITS), "selftest": None, "run_as_uid": None}
        why = None; sweep_stale()
        if want == "none": why = "disabled by NEXORA_SANDBOX=none"
        elif want not in ("auto", "bwrap"): why = f"unknown NEXORA_SANDBOX value '{want}' (use auto, bwrap or none)"
        elif not _is_linux(): why = "this is not Linux (bubblewrap needs Linux namespaces; on Windows 11 use WSL2)"
        elif not shutil.which("bwrap"): why = "bubblewrap (bwrap) is not installed"
        elif not shutil.which("prlimit"): why = "prlimit (util-linux) is not installed"
        elif os.geteuid() == 0 and not shutil.which("setpriv"): why = "running as root and setpriv is missing: refusing to execute code without dropping privileges"
        elif not _exe("python3"): why = "no system python3 to run the self-test"
        else:
            try: seccomp_filter()
            except SandboxUnavailable as e: why = str(e)
        if why is None:
            try:
                ok, bad, kv = _selftest(); v["selftest"] = kv
                if not ok: why = "isolation self-test failed: " + bad
            except (SandboxUnavailable, Busy, OSError, ValueError) as e: why = f"isolation self-test could not run: {e}"
        if why is None:
            v.update(available=True, backend="bwrap", run_as_uid=sandbox_uid(), languages={l: bool(_exe(d["exe"])) for l, d in LANGS.items()})
        else: v["reason"] = why + ". Code execution is DISABLED (it never falls back to unrestricted execution). See SECURITY.md."
        _state.update(want=want, t=time.time(), v=v); return v

def execute(files, language, mode="run", file=None, args=(), stdin="", timeout=None):
    """Runs files in the sandbox. Returns a result dict. Raises SandboxUnavailable (disabled), Busy, or ValueError (bad input)."""
    if language not in LANGS: raise ValueError("language must be python or node")
    validate_files(files)
    if mode not in ("run", "test"): raise ValueError("mode must be run or test")
    args = list(args)
    if len(args) > 10 or any(not isinstance(a, str) or len(a) > 200 or "\x00" in a for a in args): raise ValueError("at most 10 arguments of up to 200 characters")
    if mode == "run":
        if not file or file not in files or not file.endswith(LANGS[language]["ext"]): raise ValueError(f"'file' must be one of the project files and end with {LANGS[language]['ext']}")
        argv = [file] + args
    else: argv = list(LANGS[language]["test"])
    st = status()
    if not st["available"]: raise SandboxUnavailable(st["reason"])
    if not st["languages"].get(language): raise SandboxUnavailable(f"{language} is not installed on this server")
    res = _run(files, language, argv, float(min(timeout or LIMITS["wall_s"], LIMITS["max_wall_s"])), stdin)
    res["mode"] = mode; return res
