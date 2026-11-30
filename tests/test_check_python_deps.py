"""scripts/check_python_deps.py must test every package independently and name the package that actually fails."""
import json, os, shutil, subprocess, sys, textwrap, pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_python_deps.py"
REQUIRED_SIX = {"fastapi", "sqlalchemy", "pdfplumber", "pillow", "cryptography", "docx-reader"}


def run_checker(tmp_path, sitecustomize=None):
    env = {**os.environ}
    if sitecustomize:
        (tmp_path / "sitecustomize.py").write_text(textwrap.dedent(sitecustomize)); env["PYTHONPATH"] = str(tmp_path) + os.pathsep + env.get("PYTHONPATH", "")
    p = subprocess.run([sys.executable, str(SCRIPT), "--json"], capture_output=True, text=True, timeout=300, env=env, cwd=str(ROOT))
    return p.returncode, {r["key"]: r for r in json.loads(p.stdout.strip().splitlines()[-1])["results"]}, p


def test_all_required_packages_pass_in_a_healthy_environment(tmp_path):
    code, res, p = run_checker(tmp_path)
    assert code == 0, p.stdout[-2000:]
    assert REQUIRED_SIX <= set(res) and all(res[k]["ok"] for k in REQUIRED_SIX)
    assert res["docx-reader"]["required"] is True and res["lxml"]["required"] is False


def test_a_blocked_native_library_fails_only_the_packages_that_need_it(tmp_path):
    code, res, _ = run_checker(tmp_path, '''
        import sys, importlib.abc
        class B(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name == "PIL" or name.startswith("PIL."):
                    raise ImportError("DLL load failed while importing _imaging: An Application Control policy has blocked this file.", name="PIL._imaging", path=r"C:\\venv\\PIL\\_imaging.pyd")
        sys.meta_path.insert(0, B())''')
    assert code == 1
    assert res["pillow"]["ok"] is False and res["pillow"]["blocked_by_policy"] is True and res["pillow"]["file"].endswith("_imaging.pyd")
    for healthy in ("fastapi", "sqlalchemy", "pdfplumber", "cryptography", "docx-reader", "alembic", "httpx"):
        assert res[healthy]["ok"] is True, healthy      # one failure must NOT mark the others missing


def test_a_blocked_lxml_is_informational_and_does_not_fail_anything(tmp_path):
    code, res, _ = run_checker(tmp_path, '''
        import sys, importlib.abc
        class B(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name == "lxml" or name.startswith("lxml."): raise ImportError("DLL load failed while importing etree: An Application Control policy has blocked this file.")
        sys.meta_path.insert(0, B())''')
    assert code == 0 and res["docx-reader"]["ok"] and res["openpyxl"]["ok"] and res["lxml"]["ok"] and res["lxml"]["required"] is False


def test_a_package_whose_import_kills_the_process_is_reported_without_killing_the_checker(tmp_path):
    code, res, _ = run_checker(tmp_path, '''
        import sys, os, importlib.abc
        class B(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path=None, target=None):
                if name == "cryptography.fernet": os._exit(3)     # simulates a hard crash in a native extension
        sys.meta_path.insert(0, B())''')
    assert code == 1 and res["cryptography"]["ok"] is False and "died" in res["cryptography"]["error"]
    assert res["fastapi"]["ok"] and res["pillow"]["ok"] and res["docx-reader"]["ok"]


def test_environment_scripts_use_the_checker_and_no_longer_import_python_docx():
    env_ps1 = (ROOT / "check-environment.ps1").read_text(encoding="utf-8"); setup_ps1 = (ROOT / "setup.ps1").read_text(encoding="utf-8")
    assert "check_python_deps.py" in env_ps1 and "check_python_deps.py" in setup_ps1
    assert "import fastapi, sqlalchemy, pdfplumber, docx" not in env_ps1


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell (pwsh) is not installed - .ps1 syntax not checked by this test")
def test_powershell_scripts_parse_without_errors():
    script = "$e=0; foreach($f in Get-ChildItem -Filter *.ps1){ $t=$null;$er=$null; [System.Management.Automation.Language.Parser]::ParseFile($f.FullName,[ref]$t,[ref]$er)|Out-Null; if($er.Count){ $e++; Write-Host $f.Name; $er|%{$_.Message} } }; exit $e"
    p = subprocess.run(["pwsh", "-NoProfile", "-Command", script], capture_output=True, text=True, cwd=str(ROOT), timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
