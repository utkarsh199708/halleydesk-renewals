"""RR-82: importing the settings must not pull in asyncio.

Windows cannot import asyncio in a process started without SYSTEMROOT (WinError 10106), and
scripts such as scripts/usage_report.py are run that way by their tests. Tenancy is imported by
app.config, so it must load the web framework only where a request is refused. Here asyncio is
blocked outright, which fails the same way on every platform.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NO_ASYNCIO = "import sys; sys.modules['asyncio'] = None; "


def _run(code: str, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", NO_ASYNCIO + code, *args], capture_output=True, text=True, cwd=ROOT, env=env)


def test_the_settings_do_not_load_the_web_framework() -> None:
    # On Python 3.11 starlette.responses imports asyncio; on newer versions it may not, so check starlette itself.
    code = "import sys, app.config, app.tenancy; print(sorted(m for m in ('asyncio', 'starlette') if m in sys.modules))"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_the_settings_and_tenancy_import_without_asyncio() -> None:
    result = _run("import app.config, app.tenancy; print(app.config.get_settings().tenant_id)")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "demo"


def test_the_usage_report_script_runs_without_asyncio(db_path, conn, tmp_path) -> None:
    out = tmp_path / "out"
    env = {"PATH": "/usr/bin:/bin", "RENEWALS_DB_PATH": str(db_path)}
    script = ROOT / "scripts" / "usage_report.py"
    code = ("import runpy; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
    result = _run(code, str(script), "--month", "2026-11", "--tenant", "demo", "--out", str(out), env=env)
    assert result.returncode == 0, result.stderr
    assert any(out.iterdir())
