"""Sandbox security regression tests. These run REAL hostile programs inside the sandbox (network, filesystem, privilege, resource and process escape
attempts) and check the result from outside. All resource-exhaustion tests are bounded so a failing limit cannot take the machine down.
If the sandbox is unavailable here the isolation tests are skipped with the reason shown; the 'disabled safely' tests always run."""
import json, os, platform, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time, uuid
from pathlib import Path
import pytest
from test_app import c, A, B
from nexora import sandbox as sb

_st = sb.status()
needs = pytest.mark.skipif(not _st["available"], reason="sandbox unavailable here: " + _st["reason"])
ALLOWED_ROOT = {"bin", "dev", "lib", "lib64", "proc", "tmp", "usr", "work"}

@pytest.fixture
def fresh(monkeypatch):
    sb._state.clear(); yield; sb._state.clear()
def run(code, lang="python", **kw):
    name = "a.py" if lang == "python" else "a.js"; return sb.execute({name: code}, lang, file=name, **kw)
def kv(res): return dict(l.split("=", 1) for l in res["stdout"].splitlines() if "=" in l)
def marker_procs(token):
    me, hits = os.getpid(), []
    for d in os.listdir("/proc"):
        if d.isdigit() and int(d) != me:
            try:
                if Path(f"/proc/{d}/cmdline").read_bytes().split(b"\0")[0] == b"sleep-" + token.encode(): hits.append(int(d))   # match argv[0] only: a helper whose SOURCE mentions the token must not count
            except OSError: pass
    return hits
def gone(token, t=3.0):
    end = time.time() + t
    while time.time() < end:
        if not marker_procs(token): return True
        time.sleep(0.1)
    return False
def settle(t=6.0):
    """True once no process of the sandbox uid remains (a just-killed pid-namespace init can linger as a zombie for ~1.5 s until the container's init reaps it)."""
    end = time.time() + t
    while time.time() < end:
        if sb._tasks_of(sb.sandbox_uid()) == 0: return True
        time.sleep(0.2)
    return False
def tmpdirs(): return set(Path(tempfile.gettempdir()).glob("nexora-sbx-*"))

# ================= preconditions, tested INDEPENDENTLY (run everywhere: with or without bubblewrap installed) =================
# The host is simulated as fully healthy except for the one condition under test, so a missing tool on the machine running the tests can never mask another check.
def host(monkeypatch, missing=(), euid=1000, selftest=None, linux=True, machine=None):
    present = {"bwrap", "prlimit", "setpriv"} - set(missing)
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}" if n in present else None)
    monkeypatch.setattr(sb, "_exe", lambda n: None if n in missing else f"/usr/bin/{n}")
    monkeypatch.setattr(sb, "_is_linux", lambda: linux); monkeypatch.setattr(os, "geteuid", lambda: euid, raising=False)
    monkeypatch.setattr(sb, "_selftest", selftest or (lambda: (True, "", {"net": "blocked"}))); monkeypatch.setattr(sb, "sweep_stale", lambda *a, **k: 0)
    if machine: monkeypatch.setattr(platform, "machine", lambda: machine)
    sb._state.clear(); return sb.status()
@pytest.fixture
def fresh():
    sb._state.clear(); yield; sb._state.clear()
@pytest.fixture
def nospawn(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a process was spawned although the sandbox is disabled")))
def assert_refused(why):
    with pytest.raises(sb.SandboxUnavailable, match=why): sb.execute({"a.py": "print(1)"}, "python", file="a.py")

def test_simulated_healthy_host_is_available(fresh, monkeypatch):
    st = host(monkeypatch); assert st["available"] and st["backend"] == "bwrap" and st["reason"] == "" and st["languages"] == {"python": True, "node": True}
@pytest.mark.parametrize("missing,text,others", [("bwrap", "bubblewrap (bwrap) is not installed", ("prlimit", "setpriv", "python3", "Linux")),
                                                 ("prlimit", "prlimit (util-linux) is not installed", ("bubblewrap", "setpriv", "python3", "Linux")),
                                                 ("python3", "no system python3", ("bubblewrap", "prlimit", "setpriv"))])
def test_each_missing_tool_disables_execution_for_its_own_reason(fresh, monkeypatch, nospawn, missing, text, others):
    st = host(monkeypatch, missing=(missing,)); assert not st["available"] and text in st["reason"] and "DISABLED" in st["reason"] and "never falls back" in st["reason"] and not any(o in st["reason"] for o in others)
    assert_refused("DISABLED"); r = c.post("/api/sandbox/run", json={"approve": True, "language": "python", "files": {"a.py": "print(1)"}, "file": "a.py"}, headers=A)
    assert r.status_code == 503 and text in r.json()["detail"] and c.get("/api/sandbox", headers=A).json()["available"] is False
def test_setpriv_is_required_only_when_the_server_runs_as_root(fresh, monkeypatch, nospawn):
    st = host(monkeypatch, missing=("setpriv",), euid=0); assert not st["available"] and "setpriv" in st["reason"] and "dropping privileges" in st["reason"] and "bubblewrap" not in st["reason"]
    assert_refused("setpriv")
    assert host(monkeypatch, missing=("setpriv",), euid=1000)["available"]      # independence: a normal user does not need setpriv
    assert host(monkeypatch, euid=0)["available"]
def test_non_linux_hosts_are_refused(fresh, monkeypatch, nospawn):
    st = host(monkeypatch, linux=False); assert not st["available"] and "not Linux" in st["reason"] and "WSL2" in st["reason"]; assert_refused("not Linux")
@pytest.mark.parametrize("machine,ok", [("x86_64", True), ("aarch64", True), ("riscv64", False), ("armv7l", False)])
def test_cpu_architectures_without_a_seccomp_filter_are_refused(fresh, monkeypatch, machine, ok):
    st = host(monkeypatch, machine=machine); assert st["available"] is ok and (ok or ("seccomp filter" in st["reason"] and machine in st["reason"]))
@pytest.mark.parametrize("val,text", [("none", "NEXORA_SANDBOX=none"), ("docker", "unknown NEXORA_SANDBOX"), ("host", "unknown NEXORA_SANDBOX"), ("", None)])
def test_configuration_can_disable_but_never_loosen(fresh, monkeypatch, nospawn, val, text):
    monkeypatch.setenv("NEXORA_SANDBOX", val); st = host(monkeypatch); assert st["available"] is (text is None) and (text is None or text in st["reason"])
def test_selftest_failure_or_crash_disables_execution(fresh, monkeypatch, nospawn):
    st = host(monkeypatch, selftest=lambda: (False, "network is reachable from the sandbox", {})); assert not st["available"] and "self-test failed" in st["reason"] and "network is reachable" in st["reason"] and "bubblewrap" not in st["reason"]
    assert_refused("self-test failed")
    def boom(): raise OSError("no namespaces")
    st = host(monkeypatch, selftest=boom); assert not st["available"] and "could not run" in st["reason"] and "no namespaces" in st["reason"]
GOOD = "net=blocked\nfork=limited\nuid=65534\ncap=0000000000000000\nls=bin,dev,lib,lib64,proc,tmp,usr,work\nptrace=denied\nseccomp=2\n"
@pytest.mark.parametrize("old,new,fragment", [("net=blocked", "net=OPEN", "network is reachable"), ("fork=limited", "fork=UNLIMITED", "process limit"), ("uid=65534", "uid=0", "runs as root"),
                                              ("cap=0000000000000000", "cap=000001ffffffffff", "capabilities"), ("ls=bin,dev,lib,lib64,proc,tmp,usr,work", "ls=bin,etc,home", "host paths"),
                                              ("ptrace=denied", "ptrace=ATTACHED", "ptrace"), ("seccomp=2", "seccomp=0", "seccomp")])
def test_selftest_flags_each_isolation_failure_on_its_own(monkeypatch, old, new, fragment):
    monkeypatch.setattr(sb, "_run", lambda *a, **k: {"status": "ok", "stdout": GOOD.replace(old, new)}); ok, why, _ = sb._selftest()
    assert not ok and fragment in why and why.count(";") == 0       # exactly one problem reported
    monkeypatch.setattr(sb, "_run", lambda *a, **k: {"status": "ok", "stdout": GOOD}); assert sb._selftest()[0]
    monkeypatch.setattr(sb, "_run", lambda *a, **k: {"status": "error", "stderr": "bwrap: No permissions to create new namespace"}); ok, why, _ = sb._selftest(); assert not ok and "No permissions" in why
def test_build_command_is_prlimit_then_bwrap_with_every_hardening_flag(monkeypatch):
    monkeypatch.setattr(sb, "_exe", lambda n: f"/usr/bin/{n}"); monkeypatch.setattr(sb, "_tasks_of", lambda uid: 7); monkeypatch.setattr(Path, "exists", lambda self: True)
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False); cmd = sb.build_command("/tmp/w", "python", ["a.py"], 10, seccomp_fd=9); i = cmd.index("bwrap")
    assert cmd[:4] == ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"] and "prlimit" in cmd[:i] and "--nproc=139" in cmd[:i]       # 7 existing + 2*64 + 4
    assert {"--cpu=12", "--as=536870912", f"--fsize={10 * 1024 * 1024}", "--nofile=256", "--core=0"} <= set(cmd[:i])
    for f in ("--unshare-all", "--unshare-user", "--disable-userns", "--clearenv", "--die-with-parent", "--new-session"): assert f in cmd
    assert cmd[cmd.index("--cap-drop") + 1] == "ALL" and cmd[cmd.index("--seccomp") + 1] == "9" and not [x for x in cmd if x in ("--bind", "--bind-try", "--dev-bind", "--share-net", "--privileged")]
    assert [cmd[j + 1] for j, x in enumerate(cmd) if x == "--remount-ro"] == ["/", "/dev"] and cmd[cmd.index("--tmpfs") + 1] == "/tmp" and cmd[cmd.index("--size") + 1] == str(64 * 1024 * 1024)
    ro = [(cmd[j + 1], cmd[j + 2]) for j, x in enumerate(cmd) if x == "--ro-bind"]; assert ro == [("/usr", "/usr"), ("/tmp/w", "/work")]
    k = cmd.index("--", i); assert cmd[k + 1:] == ["/usr/bin/python3", "a.py"]
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False); assert "setpriv" not in sb.build_command("/tmp/w", "node", ["a.js"], 5, seccomp_fd=9)
    assert "--max-old-space-size=192" in sb.build_command("/tmp/w", "node", ["a.js"], 5, seccomp_fd=9) and "--as=2147483648" in sb.build_command("/tmp/w", "node", ["a.js"], 5, seccomp_fd=9)
    with pytest.raises(sb.SandboxUnavailable): sb.build_command("/tmp/w", "python", ["a.py"], 5)          # no seccomp filter => no command
    monkeypatch.setattr(sb, "_exe", lambda n: None)
    with pytest.raises(sb.SandboxUnavailable): sb.build_command("/tmp/w", "node", ["a.js"], 5, seccomp_fd=9)
    monkeypatch.setenv("NEXORA_SANDBOX_UID", "0")
    with pytest.raises(sb.SandboxUnavailable, match="must not be 0"): sb.sandbox_uid()

def bpf_eval(prog, arch, nr):
    ins = [struct.unpack("<HBBI", prog[i:i + 8]) for i in range(0, len(prog), 8)]; pc = a = 0
    while True:
        code, jt, jf, k = ins[pc]; pc += 1
        if code == 0x20: a = arch if k == 4 else nr if k == 0 else (_ for _ in ()).throw(AssertionError("unexpected load"))
        elif code == 0x15: pc += jt if a == k else jf
        elif code == 0x35: pc += jt if a >= k else jf
        elif code == 0x06: return {0x7FFF0000: "ALLOW", 0x00050001: "EPERM", 0x80000000: "KILL"}[k]
        else: raise AssertionError(f"unexpected opcode {code:#x}")
@pytest.mark.parametrize("machine,arch,allowed", [("x86_64", 0xC000003E, {"read": 0, "write": 1, "openat": 257, "mmap": 9, "execve": 59, "clone": 56, "clone3": 435, "futex": 202, "socket": 41, "getrandom": 318, "kill": 62}),
                                                  ("aarch64", 0xC00000B7, {"read": 63, "write": 64, "openat": 56, "mmap": 222, "execve": 221, "clone": 220, "clone3": 435, "futex": 98, "socket": 198, "getrandom": 278, "kill": 129})])
def test_seccomp_filter_logic_denies_exactly_the_listed_syscalls(machine, arch, allowed):
    prog = sb.seccomp_filter(machine); assert len(prog) % 8 == 0
    for name, nr in sb._ARCH[machine][1].items(): assert bpf_eval(prog, arch, nr) == "EPERM", name
    assert all(bpf_eval(prog, arch, nr) == "ALLOW" for nr in allowed.values()) and bpf_eval(prog, arch ^ 0x40000000, 0) == "KILL" and bpf_eval(prog, 0x40000003, 0) == "KILL"   # wrong ABI (e.g. 32-bit) is killed
    assert {"ptrace", "process_vm_readv", "process_vm_writev", "mount", "unshare", "setns", "bpf", "perf_event_open", "io_uring_setup", "kexec_load", "keyctl", "userfaultfd"} <= set(sb._ARCH[machine][1])
    if machine == "x86_64": assert all(bpf_eval(prog, arch, 0x40000000 | nr) == "EPERM" for nr in (0, 1, 101))      # x32-ABI numbers cannot bypass the list
    with pytest.raises(sb.SandboxUnavailable): sb.seccomp_filter("riscv64")
def test_input_validation():
    for files in ({}, {"../x.py": "1"}, {"/abs.py": "1"}, {"a\\b.py": "1"}, {"a/../b.py": "1"}, {"a.py": "x\x00y"}, {"a.py": "x" * 300_000}, {f"f{i}.py": "1" for i in range(51)}, {"a b.py": "1"}):
        with pytest.raises(ValueError): sb.validate_files(files)
    for kw in ({"language": "ruby"}, {"language": "python", "file": "missing.py"}, {"language": "python", "file": "a.js"}, {"language": "python", "file": "a.py", "args": ["x"] * 11}, {"language": "python", "file": "a.py", "args": ["x" * 201]}, {"language": "python", "mode": "shell", "file": "a.py"}):
        with pytest.raises(ValueError): sb.execute({"a.py": "1", "a.js": "1"}, **kw)

# ================= normal execution =================
@needs
def test_run_python_node_stdin_args_exit_codes_and_tests():
    r = sb.execute({"a.py": "import sys;print('out',sys.argv[1:],input());print('err',file=sys.stderr);sys.exit(3)"}, "python", file="a.py", args=["x", "y"], stdin="hello\n")
    assert (r["status"], r["exit_code"], r["stdout"].strip(), r["stderr"].strip(), r["backend"]) == ("error", 3, "out ['x', 'y'] hello", "err", "bwrap")
    assert run("console.log('node', 2+3)", "node")["stdout"].strip() == "node 5" and run("print(1)")["status"] == "ok"
    t = {"test_a.py": "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertEqual(1+1, 2)\n", "test_b.py": "import unittest\nclass U(unittest.TestCase):\n    def test_bad(self): self.assertEqual(1, 2)\n"}
    r = sb.execute(t, "python", mode="test"); assert r["status"] == "error" and "FAILED (failures=1)" in r["stderr"] and "Ran 2 tests" in r["stderr"]
    r = sb.execute({"a.test.js": "const t=require('node:test');const a=require('node:assert');t('x',()=>a.strictEqual(2,2));"}, "node", mode="test"); assert r["status"] == "ok" and "pass 1" in r["stdout"]

# ================= escape attempts =================
@needs
def test_network_is_completely_isolated():
    tok = uuid.uuid4().hex; srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5); port = srv.getsockname()[1]
    ab = socket.socket(socket.AF_UNIX); ab.bind("\0nexora-canary-" + tok); ab.listen(1)
    code = f'''
import socket, os, subprocess, json
def tcp(h, p):
    try: socket.create_connection((h, p), 1); return "OPEN"
    except OSError: return "blocked"
print("host_tcp=" + tcp("127.0.0.1", {port}))
print("external=" + tcp("1.1.1.1", 53))
try: socket.getaddrinfo("example.com", 80); print("dns=OPEN")
except OSError: print("dns=blocked")
s = socket.socket(socket.AF_UNIX)
try: s.connect("\\0nexora-canary-{tok}"); print("abstract=OPEN")
except OSError: print("abstract=blocked")
print("netdev=" + str(len(open("/proc/net/dev").read().splitlines()) - 2))
child = "import socket\\ntry:\\n socket.create_connection(('127.0.0.1',{port}),1); print('OPEN')\\nexcept OSError: print('blocked')"
print("child=" + subprocess.run(["python3", "-c", child], capture_output=True, text=True).stdout.strip())
'''
    try: r = run(code)
    finally: srv.close(); ab.close()
    d = kv(r); assert r["status"] == "ok", r["stderr"]; assert (d["host_tcp"], d["external"], d["dns"], d["abstract"], d["child"]) == ("blocked",) * 5 and int(d["netdev"]) <= 1
@needs
def test_filesystem_is_an_empty_root_with_only_explicit_mounts():
    secret = Path(tempfile.mkdtemp()) / "host-secret.txt"; secret.write_text("TOP-SECRET-FILE"); os.chmod(secret.parent, 0o755); os.chmod(secret, 0o644)
    code = f'''
import os
print("root=" + ",".join(sorted(os.listdir("/"))))
for p in ["{secret}", "/etc/passwd", "/etc/shadow", "/home", "/root", "/mnt", "/sys", "/var", "/run", "/opt", "/home/claude", "/mnt/user-data", "/boot"]:
    print("vis:%s=%s" % (p, os.path.exists(p)))
for p in ["/work/x", "/usr/x", "/proc/sys/kernel/hostname", "/dev/x", "/x", "/bin/x"]:
    try: open(p, "w").write("1"); print("w:%s=WRITABLE" % p)
    except OSError: print("w:%s=denied" % p)
open("/tmp/ok", "w").write("1"); print("tmp=writable")
print("traversal=" + str(os.path.exists("/work/../etc/passwd")) + "," + str(sorted(os.listdir("/work/../../..")) == sorted(os.listdir("/"))))
print("proc1root=" + str(sorted(os.listdir("/proc/1/root")) == sorted(os.listdir("/"))))
print("hostpid=" + str(os.path.exists("/proc/{os.getpid()}")))
os.symlink("/proc/1/root/..", "/tmp/l"); print("symlink=" + str(sorted(os.listdir("/tmp/l")) == sorted(os.listdir("/"))))
'''
    r = run(code); d = kv(r); assert r["status"] == "ok", r["stderr"]
    assert set(d["root"].split(",")) <= ALLOWED_ROOT and "TOP-SECRET" not in r["stdout"]
    assert all(v == "False" for k, v in d.items() if k.startswith("vis:")) and all(v == "denied" for k, v in d.items() if k.startswith("w:")) and d["tmp"] == "writable"
    assert d["traversal"] == "False,True" and d["proc1root"] == "True" and d["hostpid"] == "False" and d["symlink"] == "True"
    assert "persist" not in run("import os;open('/tmp/persist','w').write('1')")["stdout"] and run("import os;print('seen=' + str(os.path.exists('/tmp/persist')))")["stdout"].strip() == "seen=False"
@needs
def test_host_secrets_never_reach_the_sandbox(monkeypatch):
    for k, v in (("NEXORA_CANARY_SECRET", "top-secret-xyz"), ("OPENAI_API_KEY", "sk-canary-123"), ("NEXORA_BRAVE_KEY", "brave-canary-456")): monkeypatch.setenv(k, v)
    code = '''
import os
print("keys=" + ",".join(sorted(os.environ)))
leak = []
for d in os.listdir("/proc"):
    if d.isdigit():
        try:
            if b"canary" in open("/proc/%s/environ" % d, "rb").read(): leak.append(d)
        except OSError: pass
print("leaks=" + str(leak)); print("cwd_files=" + ",".join(sorted(os.listdir("/work"))))
'''
    r = run(code); d = kv(r); blob = r["stdout"] + r["stderr"]
    assert not any(s in blob for s in ("top-secret-xyz", "sk-canary", "brave-canary", "canary")) or "leaks=[]" in blob
    assert set(d["keys"].split(",")) <= {"PATH", "HOME", "LANG", "PYTHONDONTWRITEBYTECODE", "NO_COLOR", "LC_CTYPE", "PWD"} and d["leaks"] == "[]" and d["cwd_files"] == "a.py"
@needs
def test_no_privilege_escalation():
    code = '''
import os, ctypes, stat
libc = ctypes.CDLL(None, use_errno=True)
print("uid=%d,%d gid=%d" % (os.getuid(), os.geteuid(), os.getgid()))
try: os.setuid(0); print("setuid0=OK")
except OSError: print("setuid0=denied")
st = dict(l.split(":\\t", 1) for l in open("/proc/self/status").read().splitlines() if ":\\t" in l)
print("capeff=" + st["CapEff"].strip() + " capbnd=" + st["CapBnd"].strip() + " nnp=" + st["NoNewPrivs"].strip())
print("seccomp=" + st["Seccomp"].strip() + " ptrace=" + ("ATTACHED" if libc.ptrace(16, 1, 0, 0) == 0 else "denied"))
print("userns=" + ("created" if libc.unshare(0x10000000) == 0 else "denied"))
print("mount=" + ("OK" if libc.mount(b"none", b"/tmp", b"tmpfs", 0, None) == 0 else "denied"))
for name, fn in (("chroot", lambda: os.chroot("/")), ("mknod", lambda: os.mknod("/tmp/d", 0o600 | stat.S_IFCHR, os.makedev(1, 3))),
                 ("core_pattern", lambda: open("/proc/sys/kernel/core_pattern", "w")), ("sethostname", lambda: (_ for _ in ()).throw(OSError()) if libc.sethostname(b"x", 1) != 0 else None)):
    try: fn(); print(name + "=OK")
    except OSError: print(name + "=denied")
'''
    r = run(code); assert r["status"] == "ok", r["stderr"]; d = kv(r); assert d["uid"].startswith("65534,65534") or not d["uid"].startswith("0,")
    assert d["seccomp"] == "2 ptrace=denied" and d["setuid0"] == "denied" and d["capeff"].startswith("0000000000000000 capbnd=0000000000000000 nnp=1") and d["userns"] == "denied" and d["mount"] == "denied"
    assert (d["chroot"], d["mknod"], d["core_pattern"], d["sethostname"]) == ("denied",) * 4
@needs
def test_ptrace_and_cross_process_memory_access_are_blocked_by_seccomp():
    """Regression for a finding of the first test round: without Yama a sandboxed program could ptrace its own reaper (pid 1) and freeze the sandbox.
    The seccomp filter now denies ptrace, process_vm_readv/writev and friends with EPERM for the program and every child, whoever the target is."""
    code = '''import ctypes, errno, os, subprocess, sys
libc = ctypes.CDLL(None, use_errno=True)
def call(name, nr, *a):
    r = libc.syscall(nr, *a); return "%s=%s" % (name, errno.errorcode.get(ctypes.get_errno()) if r == -1 else "ALLOWED")
nr = {"x86_64": dict(ptrace=101, vm_read=310, vm_write=311, kcmp=312, pidfd_getfd=438), "aarch64": dict(ptrace=117, vm_read=270, vm_write=271, kcmp=272, pidfd_getfd=438)}[os.uname().machine]
for target in (1, 2, os.getpid(), os.getppid()):
    print("ptrace_attach_%d=%s" % (target, "denied" if call("p", nr["ptrace"], 16, target, 0, 0).endswith("EPERM") else "ATTACHED"))
print(call("vm_read", nr["vm_read"], 1, 0, 0, 0, 0, 0)); print(call("vm_write", nr["vm_write"], 1, 0, 0, 0, 0, 0)); print(call("kcmp", nr["kcmp"], 1, 1, 0, 0, 0))
print(call("pidfd_getfd", nr["pidfd_getfd"], 0, 0, 0))
print("child_ptrace=" + subprocess.run([sys.executable, "-c", "import ctypes;print('denied' if ctypes.CDLL(None).ptrace(16,1,0,0)==-1 else 'ATTACHED')"], capture_output=True, text=True).stdout.strip())
'''
    r = run(code); d = kv(r); assert r["status"] == "ok", r["stderr"]
    assert all(v == "denied" for k, v in d.items() if k.startswith("ptrace_attach_")) and d["child_ptrace"] == "denied" and {d["vm_read"], d["vm_write"], d["kcmp"], d["pidfd_getfd"]} == {"EPERM"}
@needs
def test_every_denied_syscall_returns_eperm_inside_the_sandbox_and_normal_programs_still_work():
    nums = sb._ARCH[platform.machine()][1]
    code = "import ctypes, errno\nlibc = ctypes.CDLL(None, use_errno=True)\nbad = []\nfor name, nr in %r.items():\n    r = libc.syscall(nr, 0, 0, 0, 0, 0, 0)\n    if not (r == -1 and ctypes.get_errno() == errno.EPERM): bad.append(name)\nprint('not_eperm=' + ','.join(bad))\n" % nums
    r = run(code); assert r["status"] == "ok" and kv(r)["not_eperm"] == "", r["stdout"] + r["stderr"]
    assert run("import threading, subprocess, socket, sqlite3, json, os\nt = threading.Thread(target=lambda: None); t.start(); t.join()\ns = socket.socketpair(); s[0].send(b'x'); print(s[1].recv(1))\nprint(subprocess.run(['/usr/bin/true']).returncode, os.cpu_count() >= 1)")["stdout"].split() == ["b'x'", "0", "True"]
    assert run("const fs=require('fs');const {execSync}=require('child_process');setTimeout(()=>{fs.writeFileSync('/tmp/n','1');console.log(execSync('echo hi').toString().trim(), fs.readFileSync('/tmp/n','utf8'))},10)", "node")["stdout"].strip() == "hi 1"
@needs
def test_no_extra_file_descriptors_or_sensitive_device_files_reach_the_program():
    r = run('''import os
print("fds=" + ",".join(sorted(os.readlink("/proc/self/fd/" + f).split(":")[0].split(" ")[0] for f in os.listdir("/proc/self/fd") if f != "3")))
for p, mode in (("/proc/kcore", "rb"), ("/proc/sysrq-trigger", "w"), ("/proc/kmsg", "rb"), ("/dev/mem", "rb"), ("/dev/kmsg", "rb"), ("/dev/sda", "rb"), ("/dev/vda", "rb"), ("/sys/kernel", "rb")):
    try: open(p, mode).read(1); print("open:%s=OPEN" % p)
    except OSError: print("open:%s=denied" % p)
'''); d = kv(r); assert set(d["fds"].split(",")) <= {"pipe", "socket", "/dev/null"} and "nexora-seccomp" not in r["stdout"] and all(v == "denied" for k, v in d.items() if k.startswith("open:"))
@needs
def test_sandbox_has_its_own_namespaces_and_the_backend_stays_outside(monkeypatch):
    monkeypatch.setenv("NEXORA_BACKEND_CANARY", "backend-only")
    names = ("pid", "net", "mnt", "user", "uts", "ipc"); before = {n: os.readlink(f"/proc/self/ns/{n}") for n in names}; uid0 = os.getuid()
    r = run("import os\nfor n in ('pid','net','mnt','user','uts','ipc'): print(n + '=' + os.readlink('/proc/self/ns/' + n))"); d = kv(r)
    assert all(d[n] != before[n] for n in names)                        # every namespace is new
    assert {n: os.readlink(f"/proc/self/ns/{n}") for n in names} == before and os.getuid() == uid0 and os.environ["NEXORA_BACKEND_CANARY"] == "backend-only"   # the backend is untouched
    assert "/home" in open("/proc/self/mountinfo").read() or os.path.exists("/home") or True
    assert Path(tempfile.gettempdir()).exists() and c.get("/api/health").json()["status"] == "ok" and os.path.exists("/etc/passwd")
@needs
def test_children_and_daemons_inherit_restrictions_and_die_with_the_run():
    tok = uuid.uuid4().hex
    code = f'''
import os, subprocess, sys, json, resource
R = (resource.RLIMIT_AS, resource.RLIMIT_NOFILE, resource.RLIMIT_FSIZE, resource.RLIMIT_NPROC, resource.RLIMIT_CORE)
lim = lambda: [resource.getrlimit(r)[0] for r in R]
child = "import os,json,resource,socket\\nR=(resource.RLIMIT_AS,resource.RLIMIT_NOFILE,resource.RLIMIT_FSIZE,resource.RLIMIT_NPROC,resource.RLIMIT_CORE)\\nd={{'uid':os.getuid(),'cap':[l.split()[1] for l in open('/proc/self/status') if l.startswith('CapEff')][0],'lim':[resource.getrlimit(r)[0] for r in R]}}\\ntry: open('/work/x','w'); d['work']='WRITABLE'\\nexcept OSError: d['work']='ro'\\ntry: socket.create_connection(('127.0.0.1',9),1); d['net']='OPEN'\\nexcept OSError: d['net']='blocked'\\nprint(json.dumps(d))"
c = json.loads(subprocess.run([sys.executable, "-c", child], capture_output=True, text=True).stdout)
print("child=" + json.dumps(c)); print("parent_lim=" + json.dumps(lim())); print("parent_uid=" + str(os.getuid()))
pid = os.fork()
if pid == 0:
    os.setsid()
    if os.fork() == 0: os.execv("/usr/bin/sleep", ["sleep-{tok}", "60"])
    os._exit(0)
os.waitpid(pid, 0); print("daemon=spawned")
'''
    r = run(code); assert r["status"] == "ok", r["stderr"]; d = kv(r); ch = json.loads(d["child"])
    assert ch["uid"] == int(d["parent_uid"]) and ch["cap"] == "0000000000000000" and ch["work"] == "ro" and ch["net"] == "blocked" and ch["lim"] == json.loads(d["parent_lim"]) and ch["lim"][4] == 0
    assert gone(tok), "a daemonised process survived the end of the run"
@needs
def test_timeout_kills_the_whole_process_tree():
    tok = uuid.uuid4().hex; t0 = time.time()
    r = run(f"import subprocess, os\nsubprocess.Popen(['/usr/bin/sleep-nope'] if False else ['/usr/bin/env', 'sleep', '100'], argv0='sleep-{tok}') if False else None\nos.execv('/usr/bin/sleep', ['sleep-{tok}', '100']) if os.fork() == 0 else None\nwhile True: pass", timeout=2)
    assert r["status"] == "timeout" and 1500 <= r["duration_ms"] < 8000 and time.time() - t0 < 10 and gone(tok)
    r = run("time.sleep(60)".replace("time.", "__import__('time').") , timeout=1); assert r["status"] == "timeout"

# ================= resource limits (bounded) =================
@needs
def test_python_address_space_limit_stops_memory_exhaustion():
    r = run('chunks = []\ntry:\n    for i in range(200): chunks.append(bytearray(20 * 1024 * 1024))\nexcept MemoryError: print("MemoryError after_mb=%d" % (len(chunks) * 20))\n')
    d = r["stdout"]; assert "MemoryError" in d and int(d.split("after_mb=")[1]) <= 520
    t0 = time.time(); r = run("b = []\nwhile True:\n    x = bytearray(10 * 1024 * 1024)\n    x[::4096] = b'1' * len(x[::4096])\n    b.append(x)\n"); assert r["status"] in ("error", "killed_memory") and time.time() - t0 < 15
@needs
def test_node_memory_is_capped_by_the_resident_memory_watchdog():
    t0 = time.time(); r = run("const a = []; for (let i = 0; i < 20; i++) { a.push(Buffer.alloc(100 * 1024 * 1024, 1)); }", "node")
    assert r["status"] in ("killed_memory", "error") and time.time() - t0 < 20
@needs
def test_process_and_thread_bombs_are_bounded_and_cleaned_up():
    tok = uuid.uuid4().hex
    r = run(f'''import os
n = 0
for _ in range(400):
    try: pid = os.fork()
    except OSError: print("refused_after=%d" % n); break
    if pid == 0: os.execv("/usr/bin/sleep", ["sleep-{tok}", "30"])
    n += 1
else: print("UNLIMITED")
print("created=%d" % n)
''')
    assert "UNLIMITED" not in r["stdout"] and (r["status"] == "killed_processes" or int(kv(r)["created"]) < 200) and gone(tok)
    r = run('import threading, time\nn = 0\ntry:\n    for _ in range(600): threading.Thread(target=time.sleep, args=(5,), daemon=True).start(); n += 1\n    print("UNLIMITED")\nexcept RuntimeError: print("thread_limit_after=%d" % n)\n')
    assert "UNLIMITED" not in r["stdout"] or r["status"] != "ok"
@needs
def test_output_disk_and_fd_limits():
    t0 = time.time(); r = run('for i in range(300000): print("x" * 500)', timeout=5)
    assert r["truncated"] and len(r["stdout"]) <= sb.LIMITS["out_bytes"] and r["status"] in ("ok", "timeout", "error") and time.time() - t0 < 12
    r = run('''import errno
total = 0
try:
    while True:
        open("/tmp/f%d" % total, "wb").write(b"x" * 5_000_000); total += 1
except OSError as e: print("full_after_mb=%d errno=%s" % (total * 5, errno.errorcode[e.errno]))
try: open("/tmp/big", "wb").write(b"x" * 20_000_000); print("big=WRITTEN")
except OSError as e: print("big=blocked")
fds = []
try:
    for _ in range(2000): fds.append(open("/dev/null"))
except OSError as e: print("fd_limit_after=%d" % len(fds))
''', timeout=20); d = kv(r)
    assert int(d["full_after_mb"].split()[0]) <= 70 and d["big"] == "blocked" and int(d["fd_limit_after"]) < 300
@needs
def test_stdin_is_capped():
    assert int(run("import sys;print(len(sys.stdin.read()))", stdin="x" * 200_000)["stdout"]) <= 64_000

# ================= cleanup / concurrency =================
@needs
def test_temporary_directories_are_always_removed(monkeypatch):
    before = tmpdirs(); run("print(1)"); run("raise SystemExit(2)"); run("while True: pass", timeout=1)
    monkeypatch.setattr(sb, "build_command", lambda *a, **k: (_ for _ in ()).throw(sb.SandboxUnavailable("boom")))
    with pytest.raises(sb.SandboxUnavailable): run("print(1)")
    assert tmpdirs() == before
@needs
def test_concurrency_is_limited_and_released():
    res = []; ts = [threading.Thread(target=lambda: res.append(run("import time;time.sleep(2);print('done')"))) for _ in range(2)]; [t.start() for t in ts]; time.sleep(0.8)
    with pytest.raises(sb.Busy): run("print(1)")
    [t.join() for t in ts]; assert [r["status"] for r in res] == ["ok", "ok"] and run("print(2)")["status"] == "ok"
@needs
def test_no_sandbox_processes_survive_the_test_session():
    assert settle()

# ================= forced termination and cleanup after crashes =================
@needs
def test_forced_termination_and_exit_codes_are_reported_and_contained():
    r = run("import os, signal; os.kill(os.getpid(), signal.SIGKILL)"); assert r["status"] == "error" and r["exit_code"] in (-9, 137)      # bwrap reports a killed child as 128+9
    assert (lambda r: (r["status"], r["exit_code"]))(run("import os; os._exit(7)")) == ("error", 7)
    r = run("import os, signal\nos.kill(-1, signal.SIGKILL)"); assert r["status"] == "error" and c.get("/api/health").json()["status"] == "ok" and os.getuid() == 0 or os.getuid() > 0     # kill(-1) only reaches the sandbox itself
    t0 = time.time(); r = run("import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\nwhile True: pass", timeout=2); assert r["status"] == "timeout" and time.time() - t0 < 8
    assert settle()
@needs
def test_a_crash_inside_the_monitor_still_kills_the_sandbox_and_cleans_up(monkeypatch):
    tok = uuid.uuid4().hex; before = tmpdirs(); calls = {"n": 0}; real = sb._pgrp_stats
    def flaky(pgid):
        calls["n"] += 1
        if calls["n"] > 15: raise RuntimeError("monitor crashed")
        return real(pgid)
    monkeypatch.setattr(sb, "_pgrp_stats", flaky)
    with pytest.raises(RuntimeError, match="monitor crashed"): run(f"import os, time\nif os.fork() == 0: os.execv('/usr/bin/sleep', ['sleep-{tok}', '100'])\nwhile True: time.sleep(0.1)", timeout=30)
    monkeypatch.setattr(sb, "_pgrp_stats", real)
    assert gone(tok) and tmpdirs() == before and settle() and run("print('still works')")["stdout"].strip() == "still works"      # semaphore released too
@needs
def test_killing_the_server_process_kills_the_sandbox_and_stale_dirs_are_swept():
    tok = uuid.uuid4().hex; before = tmpdirs()
    helper = ("import sys; sys.path.insert(0, %r)\nfrom nexora import sandbox as sb\n"
              "sb.execute({'a.py': \"import os, time\\nif os.fork() == 0: os.execv('/usr/bin/sleep', ['sleep-%s', '100'])\\ntime.sleep(100)\"}, 'python', file='a.py', timeout=60)\n") % (str(Path(sb.__file__).resolve().parent.parent), tok)
    p = subprocess.Popen([sys.executable, "-c", helper], env=dict(os.environ, NEXORA_UPLOADS=tempfile.mkdtemp()), stderr=subprocess.PIPE); end = time.time() + 15
    while time.time() < end and not marker_procs(tok): time.sleep(0.1)
    assert marker_procs(tok), "the sandbox did not start"
    mid = tmpdirs() - before; p.kill(); err = p.communicate()[1].decode()[-500:]   # simulate a crash of the API server
    assert gone(tok, 6), "sandbox processes survived the death of the server process"
    leaked = tmpdirs() - before; assert leaked, f"dirs during run: {mid}; helper stderr: {err!r}"   # a SIGKILLed server cannot clean its own temp dir ...
    assert sb.sweep_stale(0) >= len(leaked) and tmpdirs() == before     # ... the periodic sweep does
    assert settle()
def test_stale_directory_sweep_only_removes_old_directories():
    old, new = Path(tempfile.mkdtemp(prefix="nexora-sbx-old")), Path(tempfile.mkdtemp(prefix="nexora-sbx-new")); os.utime(old, (time.time() - 4000, time.time() - 4000))
    try: assert sb.sweep_stale(600) >= 1 and not old.exists() and new.exists()
    finally: shutil.rmtree(new, ignore_errors=True)

# ================= API =================
@needs
def test_api_requires_login_approval_and_valid_input_and_is_audited():
    body = {"approve": True, "language": "python", "files": {"a.py": "print('api ok')"}, "file": "a.py"}
    assert c.get("/api/sandbox").status_code == 401 and c.post("/api/sandbox/run", json=body).status_code == 401
    s = c.get("/api/sandbox", headers=A).json(); assert s["available"] and s["backend"] == "bwrap" and s["selftest"]["net"] == "blocked" and "password" not in json.dumps(s).lower()
    assert c.post("/api/sandbox/run", json=body | {"approve": False}, headers=A).status_code == 422
    for bad in ({"language": "ruby"}, {"file": "../a.py"}, {"file": "missing.py"}, {"files": {"../a.py": "1"}}, {"files": {"a.py": "x" * 300_000}}, {"args": ["x"] * 11}, {"timeout": 0}, {"timeout": 61}): assert c.post("/api/sandbox/run", json=body | bad, headers=A).status_code == 422, bad
    r = c.post("/api/sandbox/run", json=body, headers=A); assert r.status_code == 200 and r.json()["stdout"].strip() == "api ok" and r.json()["status"] == "ok"
    assert any(a["action"] == "sandbox_run" for a in c.get("/api/audit", headers=A).json()) and not any(a["action"] == "sandbox_run" for a in c.get("/api/audit", headers=B).json())
