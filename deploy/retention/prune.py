"""Delete log and backup files older than their retention window (RR-23, T-45). Dry run unless --apply.

    python deploy/retention/prune.py --class app-logs              # root from RENEWALS_LOG_DIR, dry run
    python deploy/retention/prune.py --class backups --root DIR --apply

Safety rules, each tested in tests/test_rr23_hosting_retention.py:

* a window shorter than ``minimum_days`` in retention.json (180) is refused, so nothing younger is ever deleted;
  ``--now`` (for tests) may only move the clock back, never forward;
* only regular files directly in the root that match the class patterns are touched; sub-folders are not walked
  and symbolic links are neither followed nor deleted;
* the root must be an existing folder that is not a system folder and not inside this repository.

Exit codes: 0 done, 2 refused or wrong arguments. Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CONFIG = HERE / "retention.json"
DAY = 86400
SYSTEM = {Path(p) for p in ("/", "/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/root", "/sbin", "/sys", "/usr",
                            "/var", "/home", "/tmp")}


def _windows_system() -> set[Path]:
    """Windows system folders (empty elsewhere): the Windows folder, Program Files and ProgramData."""
    if os.name != "nt":
        return set()
    names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
    return {Path(os.environ[n]).resolve() for n in names if os.environ.get(n)}


class Refused(Exception):
    pass


def load(config: Path = CONFIG) -> dict:
    return json.loads(config.read_text(encoding="utf-8"))


def _check_root(root: Path) -> Path:
    if not root.is_dir():
        raise Refused(f"root {root} is not an existing folder")
    real = root.resolve()
    if real == Path(real.anchor) or real.parent == real:
        raise Refused(f"root {real} is the root of a drive or file system")
    if real in SYSTEM or real in _windows_system():
        raise Refused(f"root {real} is a system folder")
    if real == REPO or REPO in real.parents:
        raise Refused(f"root {real} is inside the repository")
    return real


def candidates(root: Path, patterns: list[str], keep_days: int, now: float) -> list[Path]:
    """Regular files directly in root, matching a pattern, last changed more than keep_days ago."""
    cutoff = now - keep_days * DAY
    found = []
    for entry in sorted(os.scandir(root), key=lambda e: e.name):
        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
            continue
        if not any(fnmatch.fnmatchcase(entry.name, p) for p in patterns):
            continue
        if entry.stat(follow_symlinks=False).st_mtime < cutoff:
            found.append(Path(entry.path))
    return found


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--class", dest="cls", required=True, help="a class name from retention.json")
    parser.add_argument("--root", help="folder to prune (default: the folder named by the class's root_env)")
    parser.add_argument("--keep-days", type=int, help="override the class window (never below minimum_days)")
    parser.add_argument("--now", type=float, help="epoch seconds to treat as now (for tests; never later than the real clock)")
    parser.add_argument("--apply", action="store_true", help="delete; without it the script only lists")
    args = parser.parse_args(argv)

    cfg = load()
    classes = {c["name"]: c for c in cfg["classes"]}
    try:
        if args.cls not in classes:
            raise Refused(f"unknown class {args.cls!r}; known: {', '.join(sorted(classes))}")
        cls = classes[args.cls]
        keep = args.keep_days if args.keep_days is not None else cls["keep_days"]
        if keep < cfg["minimum_days"]:
            raise Refused(f"keep-days {keep} is below the {cfg['minimum_days']}-day minimum")
        root_text = args.root or os.environ.get(cls["root_env"], "")
        if not root_text:
            raise Refused(f"no --root and {cls['root_env']} is not set")
        root = _check_root(Path(root_text))
        if args.now is not None and args.now > time.time() + 60:
            raise Refused("--now is later than the real clock; that would make young files look old")
    except Refused as error:
        print(f"prune: refused: {error}", file=sys.stderr)
        return 2

    now = args.now if args.now is not None else time.time()
    verb = "deleted" if args.apply else "would delete"
    files = candidates(root, cls["patterns"], keep, now)
    for path in files:
        if args.apply:
            path.unlink()
        print(f"{verb} {path.name}")
    print(f"{args.cls}: {len(files)} file(s) {verb}, window {keep} days, root {root}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
