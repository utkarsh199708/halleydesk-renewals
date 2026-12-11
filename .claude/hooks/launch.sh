# RR-58: start one guard hook with the first working Python 3.10 or later.
# Usage (from .claude/settings.json): sh "<hooks dir>/launch.sh" guard_git.py
#
# On Windows, "python3" is often the Microsoft Store alias: it exists on PATH but only prints a message and fails. So every
# candidate is first asked to run a tiny version check (which reads no stdin), and only a candidate that passes gets the
# hook, which then reads the hook document from stdin. Order: python3, python, py -3 (the Windows launcher).
# When no candidate works, exit 2 with a fixed message: Claude Code blocks the tool call (fail closed), it never allows it.
# The guard runs with -I (no user site-packages, no PYTHON* variables, no current directory on the path) and -X utf8 (the hook
# document is read as UTF-8 whatever the code page). A .pth file in the interpreter's own site-packages still loads.

dir=${0%/*}
[ "$dir" = "$0" ] && dir=.
script=$1
case "$script" in
  guard_*.py) ;;
  *) echo "Blocked: the guardrail launcher was given no guard to run. Ask the orchestrator." >&2; exit 2 ;;
esac
check='import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'
for python in python3 python; do
  if "$python" -c "$check" </dev/null >/dev/null 2>&1; then
    exec "$python" -I -X utf8 "$dir/$script"
  fi
done
if py -3 -c "$check" </dev/null >/dev/null 2>&1; then
  exec py -3 -I -X utf8 "$dir/$script"
fi
echo "Blocked: no working Python 3.10 or later (python3, python or py -3) was found to run the guardrail hooks, so the call was stopped. Install Python or fix PATH." >&2
exit 2
