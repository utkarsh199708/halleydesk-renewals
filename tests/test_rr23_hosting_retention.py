"""RR-23 (T-45) retention: 180-day logs and backups, and a pruning script that cannot delete anything younger.

The script only ever runs on a temporary folder here. Nothing is provisioned.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RETENTION = ROOT / "deploy" / "retention"
CONFIG = RETENTION / "retention.json"
SCRIPT = RETENTION / "prune.py"
DAY = 86400


def _config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def _make(folder: Path, name: str, age_days: float, now: float) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("synthetic\n", encoding="utf-8")
    os.utime(path, (now - age_days * DAY, now - age_days * DAY))
    return path


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60)


def test_the_config_keeps_logs_and_backups_for_at_least_180_days():
    cfg = _config()
    assert cfg["minimum_days"] == 180
    classes = {c["name"]: c for c in cfg["classes"]}
    assert {"app-logs", "audit-export", "backups"} <= set(classes)
    for c in classes.values():
        assert c["keep_days"] >= 180, c
        assert c["region"] == "${INDIA_REGION}"
        assert c["patterns"] and all("/" not in p and ".." not in p for p in c["patterns"])
        assert c["root_env"].startswith("RENEWALS_")


def test_dry_run_is_the_default_and_deletes_nothing(tmp_path: Path):
    now = time.time()
    old = _make(tmp_path, "app-2026-01-01.log.gz", 300, now)
    result = _run("--root", str(tmp_path), "--class", "app-logs", "--now", str(now))
    assert result.returncode == 0, result.stderr
    assert old.exists()
    assert "would delete" in result.stdout and old.name in result.stdout


def test_apply_deletes_only_matching_files_older_than_the_window(tmp_path: Path):
    now = time.time()
    old = _make(tmp_path, "app-2026-01-01.log.gz", 200, now)
    edge = _make(tmp_path, "app-2026-06-01.log.gz", 179.5, now)
    young = _make(tmp_path, "app-2026-11-01.log.gz", 10, now)
    other = _make(tmp_path, "renewals.db", 400, now)
    nested = _make(tmp_path, "sub/app-2025-01-01.log.gz", 400, now)
    result = _run("--root", str(tmp_path), "--class", "app-logs", "--now", str(now), "--apply")
    assert result.returncode == 0, result.stderr
    assert not old.exists()
    assert edge.exists() and young.exists() and other.exists()
    assert nested.exists(), "the script must not walk into sub-folders"


def test_a_window_shorter_than_180_days_is_refused(tmp_path: Path):
    now = time.time()
    keep = _make(tmp_path, "app-x.log.gz", 100, now)
    result = _run("--root", str(tmp_path), "--class", "app-logs", "--keep-days", "90", "--now", str(now), "--apply")
    assert result.returncode == 2
    assert "180" in result.stderr
    assert keep.exists()


def test_a_longer_window_is_allowed(tmp_path: Path):
    now = time.time()
    keep = _make(tmp_path, "app-x.log.gz", 200, now)
    result = _run("--root", str(tmp_path), "--class", "app-logs", "--keep-days", "365", "--now", str(now), "--apply")
    assert result.returncode == 0, result.stderr
    assert keep.exists()


def _system_folders() -> list[str]:
    """Folders that exist on this platform and must be refused: the drive or file-system root and a system folder."""
    anchor = Path(ROOT.anchor)  # "/" on POSIX, the repository's drive root (for example C:\\) on Windows
    if os.name == "nt":
        system = os.environ.get("SystemRoot") or os.environ.get("windir")
        return [str(anchor)] + ([system] if system and Path(system).is_dir() else [])
    return [str(anchor), "/etc"]


@pytest.mark.parametrize("root", _system_folders())
def test_a_system_folder_or_the_repository_is_refused(root: str):
    assert Path(root).is_dir(), f"{root} should exist on this platform"
    result = _run("--root", root, "--class", "app-logs", "--apply")
    assert result.returncode == 2 and "refused" in result.stderr


def test_the_repository_itself_is_refused():
    result = _run("--root", str(ROOT), "--class", "backups", "--apply")
    assert result.returncode == 2 and "inside the repository" in result.stderr


def test_symlinks_are_never_followed_or_deleted(tmp_path: Path):
    now = time.time()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = _make(outside, "precious.log.gz", 400, now)
    logs = tmp_path / "logs"
    logs.mkdir()
    link = logs / "app-link.log.gz"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError) as error:  # Windows without symlink rights
        pytest.skip(f"cannot create a symbolic link here: {error}")
    result = _run("--root", str(logs), "--class", "app-logs", "--now", str(now), "--apply")
    assert result.returncode == 0, result.stderr
    assert target.exists() and link.is_symlink()


def test_an_unknown_class_or_missing_root_is_an_error(tmp_path: Path):
    unknown = _run("--root", str(tmp_path), "--class", "nope")
    missing = _run("--root", str(tmp_path / "missing"), "--class", "app-logs")
    assert unknown.returncode == 2 and "unknown class" in unknown.stderr
    assert missing.returncode == 2 and "not an existing folder" in missing.stderr


def test_a_future_now_cannot_defeat_the_180_day_floor(tmp_path: Path):
    """--now later than the real clock would make a young file look old; it is refused."""
    now = time.time()
    young = _make(tmp_path, "app-2026-11-27.log", 1, now)
    result = _run("--root", str(tmp_path), "--class", "app-logs", "--now", "99999999999", "--apply")
    assert result.returncode == 2 and "--now" in result.stderr
    assert young.exists()
