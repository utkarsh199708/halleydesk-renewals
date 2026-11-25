"""Tests for run.py and the start scripts. They never start a server or install anything."""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location("run_launcher", ROOT / "run.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


def test_run_py_parses():
    ast.parse((ROOT / "run.py").read_text(encoding="utf-8"))


def test_old_python_is_refused_with_a_clear_message():
    message = launcher.version_problem((3, 9, 7))
    assert message and "3.11" in message and "3.9.7" in message


def test_current_python_is_accepted():
    assert launcher.version_problem((3, 11, 0)) is None
    assert launcher.version_problem((3, 13, 2)) is None


def test_main_stops_on_an_old_python(monkeypatch, capsys):
    monkeypatch.setattr(launcher, "version_problem", lambda *a, **k: "too old")
    assert launcher.main(["--check"]) == 1
    assert "too old" in capsys.readouterr().err


def test_requirements_fingerprint_changes_with_the_file(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("a==1\n")
    (tmp_path / "requirements-dev.txt").write_text("-r requirements.txt\nb==1\n")
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    first = launcher.requirements_fingerprint(False)
    (tmp_path / "requirements.txt").write_text("a==2\n")
    assert launcher.requirements_fingerprint(False) != first
    assert launcher.requirements_fingerprint(True) != launcher.requirements_fingerprint(False)


def test_scripts_pass_arguments_through():
    sh = (ROOT / "scripts" / "start.sh").read_text(encoding="utf-8")
    ps = (ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8")
    assert '"$@"' in sh and "run.py" in sh
    assert "@args" in ps and "run.py" in ps


def test_no_key_value_in_the_launcher_or_scripts():
    """The launcher may name the variable, but must never print it or hold a key."""
    key_shape = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}")
    for path in [ROOT / "run.py", ROOT / "scripts" / "start.sh", ROOT / "scripts" / "start.ps1", ROOT / "scripts" / "ui_smoke.py"]:
        text = path.read_text(encoding="utf-8")
        assert not key_shape.search(text), path
        for line in text.splitlines():
            if "ANTHROPIC_API_KEY" in line:
                assert "print" not in line and "say(" not in line, f"{path.name}: {line}"
    source = (ROOT / "run.py").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY" not in source or "environ.get(\"ANTHROPIC_API_KEY\")" not in source
