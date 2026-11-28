"""RR-81: the operations pack in docs/ops exists, every runbook has the six required headings, and everything it cites is real.

Docs only. These checks read Markdown files and, for citations, the repository's own source as text; they import no app code.
A citation is one of:

* a backticked path (``scripts/demo_check.py``, ``app/audit.py``): the file or folder must exist;
* a backticked route (``/healthz``, ``GET /api/console/summary``): a route with that path must be declared in ``app/api``;
* a backticked audit action written ``audit:reminder_sent``: the name must be an action in ``app/audit.py``;
* a backticked environment variable (``RENEWALS_LLM``): it must be read in ``app/config.py`` (or ``run.py``);
* a line in a fenced ``bash`` block: every path in it must exist, every route must be declared, every URL must be local.

Each check is a function over text, and each has a test that plants a bad case and sees the check catch it.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OPS = ROOT / "docs" / "ops"

RUNBOOK_HEADINGS = (
    "## Symptom",
    "## How to confirm",
    "## Immediate action",
    "## Who decides",
    "## How to resume",
    "## What to record",
)

RUNBOOKS = (
    "model-outage.md",
    "channel-outage.md",
    "v2-outage.md",
    "payment-mismatch.md",
    "opt-out-incident.md",
    "data-incident.md",
    "stuck-scheduler.md",
)

REQUIRED = {
    "README.md": ["slos.md", "alerting.md", "oncall.md", "release.md", "support-desk.md"]
    + [f"runbooks/{name}" for name in RUNBOOKS],
    "slos.md": ["to agree with the customer", "## Instrumentation to add", "/healthz", "audit:"],
    "alerting.md": ["proposal", "to agree with the customer", "Page", "Ticket"],
    "oncall.md": ["placeholder", "[NAME", "[PHONE]", "Primary", "Secondary"],
    "release.md": ["## Staged release", "## Rollback", "## Checklist", "scripts/demo_check.py"],
    "support-desk.md": ["broker", "## Escalation", "Severity"],
}

BACKTICK = re.compile(r"`([^`\n]+)`")
# A fenced block, at column 0 or indented (inside a list item); the closing fence may be indented too.
# Backtick (three or more) and tilde fences; the closing fence uses the same characters and is at least as long.
FENCE = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>\w*)[^\n]*\n(?P<body>.*?)^[ \t]*(?P=fence)[`~]*[ \t]*$",
                   re.M | re.S)
COMMAND_FENCES = {"bash", "sh", "shell", "console", ""}
ROUTE = re.compile(r"(?:^|\s|(?<=[\w:]))(/(?:healthz|api/[A-Za-z0-9_{}./-]*|pay/[A-Za-z0-9_{}./-]*|login|console|phone)[A-Za-z0-9_{}./-]*)")
URL = re.compile(r"\b(?:https?|ftp|wss?)://([A-Za-z0-9.-]+)(?::\d+)?([^\s`'\")>]*)", re.I)
# A reference-style link definition: "[1]: target".
REF_DEF = re.compile(r"^[ \t]{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)", re.M)
# A host written without a scheme, as a command argument: "status.vendor.test/api", "www.x.test".
BARE_HOST = re.compile(r"(?<![\w./$@-])((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})(?=[/:]|\s|$)")
BARE_IP = re.compile(r"(?<![\w./$@-])(\d{1,3}(?:\.\d{1,3}){3})(?=[/:]|\s|$)")
# "python -m name": third-party tools the pack may run; anything else must be a module in this repository.
MODULE = re.compile(r"(?:^|\s)-m\s+([A-Za-z_][\w.]*)")
TOOL_MODULES = {"pytest", "pip", "venv"}
FILE_EXT = {"py", "md", "json", "sh", "db", "txt", "csv", "yaml", "yml", "toml", "html", "js", "css", "log", "pdf", "ps1"}
PATH_TOKEN = re.compile(r"(?<![\w/.:-])((?:\./)?(?:\.venv/bin/)?(?:app|scripts|tests|docs|web|migrations)/[A-Za-z0-9_./-]*[A-Za-z0-9_/])")
# A bare script name in a command ("python fake.py", "sh start.sh"), checked against the directory the line runs in.
SCRIPT_WORD = re.compile(r"(?<![\w/.-])([\w.-]+\.(?:py|sh|ps1))\b")
THEMATIC_BREAK = re.compile(r"^\s*(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
KNOWN_EXT = ("py", "md", "json", "sh", "ps1", "txt", "csv", "yaml", "yml", "toml", "html", "js", "css", "cfg", "ini", "sql")
LINE_REF = re.compile(r":\d+(?:-\d+)?$")
TOP_FILES = {"run.py", "Dockerfile", "requirements.txt", "requirements-dev.txt", "pyproject.toml", "README.md"}
ENV = re.compile(r"^(RENEWALS_[A-Z0-9_]+)(?:=\S*)?$")
ENV_IN_COMMAND = re.compile(r"(?<![\w$])(RENEWALS_[A-Z0-9_]+)=")
AUDIT = re.compile(r"^audit:([a-z0-9_]+)$")
METHOD = re.compile(r"^(?:GET|POST|HEAD|PUT|PATCH|DELETE|OPTIONS)\s+(/\S*)$")
ROUTE_SHAPE = re.compile(r"^/[A-Za-z0-9_{}./-]*$")
LOCAL_HOSTS = {"127.0.0.1", "localhost"}

# Things that must never be in an ops doc: secrets, non-example emails, real-looking mobiles, prices, the demo port.
KEY_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    re.compile(r"\b(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}", re.I),
]
EMAIL = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
MOBILE = re.compile(r"(?<![\d+.])(?:\+\s?91[\s.-]?)?[6-9](?:[\s.-]?\d){9}(?![\d])")
# Any number written with a country code (+1, +44, +91 ...), and a landline with a leading 0 and an area code.
INTL_PHONE = re.compile(r"(?<![\w+])\+\s?\d{1,3}(?:[\s-]?\d){6,13}(?!\d)")
LANDLINE = re.compile(r"(?<![\d+])(?:\(0\d{2,4}\)|0\d{2,4})[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)")
SYNTHETIC_PHONE = re.compile(r"^\+9100000001\d{2}$")
MONEY = re.compile(r"(?:₹|€|£|¥|\d\s*/-|\bINR\b|\bRs\.?\s*\d|\$\s*\d|\bUSD\b|\bEUR\b|\bGBP\b|\brupees?\b|\blakhs?\b|"
                   r"\bper (?:month|year|annum|seat|user|policy)\b|/\s?(?:month|mo|year|yr|seat|user)\b|\bsubscription fee\b|"
                   r"\bservice credits?\b|\bpenalt(?:y|ies)\b|\brefund of fees\b)", re.I)
DEMO_PORT = re.compile(r"(?<!\d)4300(?!\d)")
PROMISE = re.compile(r"\b(?:guarantee[sd]?|we promise|contractual(?:ly)? (?:committed|binding)|we commit to|"
                     r"we (?:will|shall) (?:always )?(?:meet|deliver|maintain) \d)\b", re.I)


def ops_files() -> list[Path]:
    return sorted(OPS.rglob("*.md"))


# ------------------------------------------------------------------------------------------------ what the repo declares

def declared_routes() -> set[str]:
    """Every route path declared in app/api, with its router prefix, as written (``{param}`` kept)."""
    routes: set[str] = set()
    for source in sorted((ROOT / "app" / "api").glob("*.py")):
        text = source.read_text(encoding="utf-8")
        prefix = re.search(r"APIRouter\([^)]*prefix\s*=\s*\"([^\"]+)\"", text)
        base = prefix.group(1) if prefix else ""
        for path in re.findall(r"@router\.(?:get|post|put|delete|head|api_route)\(\s*\"([^\"]*)\"", text):
            routes.add(base + path)
    main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    routes.update(re.findall(r"@\w+\.(?:get|post|api_route)\(\s*\"([^\"]+)\"", main))
    routes.update(re.findall(r"\.mount\(\s*\"([^\"]+)\"", main))
    return routes


@functools.lru_cache(maxsize=1)
def declared_endpoints() -> frozenset[tuple[str, str]]:
    """Every (METHOD, path) declared in app/api and app/main.py; ``api_route`` takes its ``methods`` list."""
    found: set[tuple[str, str]] = set()
    sources = sorted((ROOT / "app" / "api").glob("*.py")) + [ROOT / "app" / "main.py"]
    for source in sources:
        text = source.read_text(encoding="utf-8")
        prefix = re.search(r"APIRouter\([^)]*prefix\s*=\s*\"([^\"]+)\"", text)
        base = prefix.group(1) if prefix and source.name != "main.py" else ""
        for verb, path, rest in re.findall(r"@\w+\.(get|post|put|patch|delete|head|api_route)\(\s*\"([^\"]*)\"([^)]*)\)", text):
            verbs = re.findall(r"\"([A-Z]+)\"", rest) if verb == "api_route" else [verb.upper()]
            found.update((v, base + path) for v in verbs or ["GET"])
    return frozenset(found)


def endpoint_exists(method: str, cited: str) -> bool:
    """A cited ``METHOD /path`` matches a declared endpoint with that method (HEAD is served wherever GET is)."""
    routes = {path for verb, path in declared_endpoints() if verb == method or (method == "HEAD" and verb == "GET")}
    return bool(routes) and route_exists(cited, routes)


@functools.lru_cache(maxsize=1)
def declared_mounts() -> tuple[str, ...]:
    """The paths given to ``.mount(...)`` in app/main.py."""
    return tuple(re.findall(r"\.mount\(\s*\"([^\"]+)\"", (ROOT / "app" / "main.py").read_text(encoding="utf-8")))


def _route_pattern(route: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}]+\})", route)
    return re.compile("^" + "".join("[^/]+" if p.startswith("{") else re.escape(p) for p in parts) + "/?$")


def route_exists(cited: str, routes: set[str]) -> bool:
    """A cited route matches a declared one, literally or with ``{param}`` or concrete values in place of params."""
    cited = cited.split("?")[0].rstrip(".,;:")
    if cited in routes or cited.rstrip("/") in routes:
        return True
    cited_shape = re.sub(r"\{[^}]+\}", "X", cited)
    for route in routes:
        if _route_pattern(route).match(cited) or _route_pattern(route).match(cited_shape):
            return True
    for mount in declared_mounts():
        if mount != "/" and cited.startswith(mount.rstrip("/") + "/"):
            return True  # a static mount such as /static serves everything under it; "/" is not a catch-all
    return False


def audit_actions() -> set[str]:
    text = (ROOT / "app" / "audit.py").read_text(encoding="utf-8")
    start, end = text.index("FUNNEL_ACTIONS = ("), text.index("ACTIONS = FUNNEL_ACTIONS")
    return set(re.findall(r"^\s*\"([a-z0-9_]+)\",", text[start:end], flags=re.M))


def known_env_vars() -> set[str]:
    text = "".join((ROOT / name).read_text(encoding="utf-8") for name in ("app/config.py", "run.py"))
    return set(re.findall(r"RENEWALS_[A-Z_]+", text))


# ------------------------------------------------------------------------------------------------------- checks over text

def text_problems(text: str) -> list[str]:
    """Secrets, non-example emails, phone numbers, prices or penalties, the demo port and uptime promises in ``text``."""
    problems = [f"secret-shaped {p.pattern}" for p in KEY_PATTERNS if p.search(text)]
    problems += [f"email {e}" for e in EMAIL.findall(text) if not e.lower().endswith("@example.com")]
    problems += [f"phone {m.group()!r}" for m in MOBILE.finditer(text)]
    problems += [f"phone {m.group()!r}" for m in INTL_PHONE.finditer(text)
                 if not SYNTHETIC_PHONE.match(re.sub(r"[\s-]", "", m.group()))]
    problems += [f"phone {m.group()!r}" for m in LANDLINE.finditer(text)]
    problems += [f"pricing {m.group()!r}" for m in MONEY.finditer(text)]
    problems += [f"demo port {m.group()!r}" for m in DEMO_PORT.finditer(text)]
    problems += [f"promise {m.group()!r}" for m in PROMISE.finditer(text)]
    return problems


def heading_problems(text: str) -> list[str]:
    """The six runbook headings, each exactly once, in order, each followed by some text."""
    # A heading inside a code block is not a heading, and an HTML comment is not text.
    lines = FENCE.sub("", re.sub(r"<!--.*?-->", "", text, flags=re.S)).splitlines()
    problems, positions = [], []
    for heading in RUNBOOK_HEADINGS:
        found = [i for i, line in enumerate(lines) if line.strip() == heading]
        if len(found) != 1:
            problems.append(f"{heading!r} appears {len(found)} times, expected once")
            continue
        positions.append(found[0])
        body = []
        for line in lines[found[0] + 1:]:
            if line.startswith("## "):
                break
            if line.strip() and not line.lstrip().startswith("#") and not THEMATIC_BREAK.match(line):
                body.append(line)  # a sub-heading or an HTML comment alone is not text
        if not body:
            problems.append(f"{heading!r} has no text under it")
    if positions != sorted(positions):
        problems.append("the runbook headings are out of order")
    if not text.startswith("# "):
        problems.append("a runbook must start with a '# ' title")
    return problems


def _path_problem(cited: str, doc: Path, cwd: Path | None = None) -> str | None:
    cited = LINE_REF.sub("", cited.rstrip(".,;")).rstrip(":")
    if cited.startswith("./"):
        cited = cited[2:]
    if cited.startswith(".venv/"):
        return None if cited in {".venv/bin/python", ".venv/bin/pip"} else f"unknown venv path {cited}"
    for base in (cwd or ROOT, ROOT, doc.parent):
        if (base / cited).exists():
            return None
    return f"cited path does not exist: {cited}"


def looks_like_path(cited: str) -> bool:
    cited = LINE_REF.sub("", cited)
    if re.search(r"\s", cited) or "://" in cited:
        return False
    return (bool(PATH_TOKEN.fullmatch(cited)) or cited in TOP_FILES or "/" in cited
            or bool(re.fullmatch(r"[\w./-]+\.(?:%s)" % "|".join(KNOWN_EXT), cited)))


def citation_problems(text: str, doc: Path, routes: set[str], actions: set[str], env: set[str]) -> list[str]:
    """Every backticked citation and every fenced-bash line names something that exists in the repository."""
    problems: list[str] = external_problems(text, doc)
    prose = FENCE.sub("", text)
    for cited in BACKTICK.findall(prose):
        cited = cited.strip()
        if cited.startswith("audit:"):
            if not (m := AUDIT.match(cited)) or m.group(1) not in actions:
                problems.append(f"audit action not in app/audit.py: {cited}")
        elif m := ENV.match(cited):
            if m.group(1) not in env:
                problems.append(f"environment variable not read by app/config.py or run.py: {cited}")
        elif m := METHOD.match(cited):
            method = cited.split()[0]
            if not route_exists(m.group(1), routes):
                problems.append(f"route not declared in app/api: {m.group(1)}")
            elif not endpoint_exists(method, m.group(1)):
                problems.append(f"route not declared for {method} in app/api: {m.group(1)}")
        elif ROUTE_SHAPE.match(cited):
            if not route_exists(cited, routes):
                problems.append(f"route not declared in app/api: {cited}")
        elif looks_like_path(cited):
            if problem := _path_problem(cited, doc):
                problems.append(problem)
        elif " " in cited or cited.startswith(("python", "curl", ".venv")):
            problems += command_problems(cited, doc, routes, env)
    for fence in FENCE.finditer(text):
        if fence["lang"].lower() in COMMAND_FENCES:
            for line in fence["body"].splitlines():
                problems += command_problems(line.strip(), doc, routes, env)
    return problems


def external_problems(text: str, doc: Path) -> list[str]:
    """One scan of the whole file, code blocks included: no URL to a host that is not local, and no reference-style
    link definition that points outside the repository or at a file that does not exist."""
    problems = [f"external host: {host}" for host, _ in URL.findall(text) if host.lower() not in LOCAL_HOSTS]
    problems += [f"autolink: {m}" for m in re.findall(r"<((?:www\.)[^>\s]+)>", text)]
    for target in REF_DEF.findall(text):
        target = target.split("#", 1)[0]
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or BARE_HOST.fullmatch(target.split("/", 1)[0]) and \
                target.rsplit(".", 1)[-1].lower() not in FILE_EXT:
            problems.append(f"reference link outside the repository: {target}")
        elif target and not (doc.parent / target).exists():
            problems.append(f"broken reference link: {target}")
    return problems


def command_problems(line: str, doc: Path, routes: set[str], env: set[str] | None = None) -> list[str]:
    """One shell line: its paths and scripts exist (after any ``cd``), its URLs and hosts are local and name declared
    routes, and every ``RENEWALS_*=`` it sets is a variable the app reads."""
    problems: list[str] = []
    line = line.strip()
    line = "" if line.startswith("#") else re.split(r"\s#", line, maxsplit=1)[0]
    for host, path in URL.findall(line):
        if host not in LOCAL_HOSTS:
            problems.append(f"command reaches a host that is not local: {host}")
        elif path and path != "/" and not route_exists(path, routes):
            problems.append(f"route not declared in app/api: {path}")
    without_urls = URL.sub(" ", line)
    for host in BARE_HOST.findall(without_urls):
        if host.lower() not in LOCAL_HOSTS and host.rsplit(".", 1)[-1].lower() not in FILE_EXT:
            problems.append(f"command reaches a host that is not local: {host}")
    for ip in BARE_IP.findall(without_urls):
        if ip not in LOCAL_HOSTS:
            problems.append(f"command reaches a host that is not local: {ip}")
    if env is not None:
        problems += [f"environment variable not read by app/config.py or run.py: {name}"
                     for name in ENV_IN_COMMAND.findall(without_urls) if name not in env]
    cwd = ROOT
    for part in re.split(r"&&|;|\|\|", without_urls):
        if m := re.match(r"^\s*cd\s+(\S+)\s*$", part):
            target = m.group(1)
            if target.startswith(("$", "~", "/")):
                continue
            cwd = (cwd / target).resolve()
            if not cwd.is_dir():
                problems.append(f"cd to a folder that does not exist: {target}")
            continue
        for token in PATH_TOKEN.findall(part):
            if problem := _path_problem(token, doc, cwd):
                problems.append(problem)
        for module in MODULE.findall(part):
            if module in TOOL_MODULES:
                continue
            base = cwd / Path(*module.split("."))
            if not (base.with_suffix(".py").is_file() or (base / "__init__.py").is_file()):
                problems.append(f"module does not exist in this repository: {module}")
        for word in SCRIPT_WORD.findall(part):
            if not (cwd / word).exists():
                problems.append(f"script does not exist in {cwd.relative_to(ROOT) if cwd != ROOT else '.'}: {word}")
    return problems


def link_problems(text: str, doc: Path) -> list[str]:
    """Every relative Markdown link resolves to a file."""
    problems = []
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", text):
        if re.match(r"^[a-z]+:", target):
            problems.append(f"external link: {target}")
        elif not (doc.parent / target).exists():
            problems.append(f"broken link: {target}")
    return problems


# --------------------------------------------------------------------------------------------------- checks on the pack

@pytest.mark.parametrize("name", sorted(REQUIRED))
def test_required_file_exists_and_says_what_it_must(name):
    path = OPS / name
    assert path.is_file(), f"missing docs/ops/{name}"
    text = path.read_text(encoding="utf-8")
    for phrase in REQUIRED[name]:
        assert phrase in text, f"docs/ops/{name} must contain {phrase!r}"


@pytest.mark.parametrize("name", RUNBOOKS)
def test_every_runbook_has_the_six_headings_in_order(name):
    path = OPS / "runbooks" / name
    assert path.is_file(), f"missing docs/ops/runbooks/{name}"
    problems = heading_problems(path.read_text(encoding="utf-8"))
    assert not problems, f"runbooks/{name}: {problems}"


def test_no_runbook_is_missing_from_the_list():
    found = {p.name for p in (OPS / "runbooks").glob("*.md")} - {"README.md"}
    assert found == set(RUNBOOKS), f"runbooks on disk and in RUNBOOKS differ: {sorted(found ^ set(RUNBOOKS))}"


def test_the_pack_is_markdown_only():
    assert OPS.is_dir()
    others = [p for p in OPS.rglob("*") if p.is_file() and p.suffix != ".md"]
    assert not others, f"docs/ops holds non-Markdown files: {others}"


def test_every_citation_and_command_names_something_that_exists():
    routes, actions, env = declared_routes(), audit_actions(), known_env_vars()
    problems = {}
    for path in ops_files():
        found = citation_problems(path.read_text(encoding="utf-8"), path, routes, actions, env)
        if found:
            problems[str(path.relative_to(ROOT))] = found
    assert not problems, problems


def test_every_link_in_the_pack_resolves():
    problems = {p.name: link_problems(p.read_text(encoding="utf-8"), p) for p in ops_files()}
    problems = {k: v for k, v in problems.items() if v}
    assert not problems, problems


def test_no_secret_contact_price_or_demo_port_in_the_pack():
    for path in ops_files():
        problems = text_problems(path.read_text(encoding="utf-8"))
        assert not problems, f"{path.name}: {problems}"


def test_every_slo_target_is_a_proposal():
    """Each row of the SLO table carries a 'Proposed' target and names the source it is measured from."""
    text = (OPS / "slos.md").read_text(encoding="utf-8")
    rows = [r for r in text.splitlines() if r.startswith("| SLO-")]
    assert len(rows) >= 5, "expected at least five SLO rows"
    for row in rows:
        assert "Proposed" in row, f"SLO target not marked as a proposal: {row}"
        assert "`" in row, f"SLO row cites no source in the repository: {row}"


def test_every_alert_threshold_is_a_proposal():
    text = (OPS / "alerting.md").read_text(encoding="utf-8")
    rows = [r for r in text.splitlines() if r.startswith("| AL-")]
    assert len(rows) >= 6, "expected at least six alert rows"
    for row in rows:
        assert "Proposed" in row, f"alert threshold not marked as a proposal: {row}"


# ------------------------------------------------------------------------------- the checks catch planted bad cases

@pytest.mark.parametrize("planted", [
    "Call +91 98765 43210 for help.",
    "Call 9876543210.",
    "Write to someone@realmail.in",
    "The fee is ₹999 per month.",
    "Missed SLOs earn service credits.",
    "Run demo_check against port 4300.",
    "We guarantee 99.9% uptime.",
    "api_key = abcdefghijklmnopqrstuvwxyz",
    "Call +1 415 555 0100.",
    "Call +44 20 7946 0000.",
    "Call 022 2345 6789.",
    "Call 080-2345-6789.",
    "It costs €50.",
    "It costs 40 GBP.",
    "It costs 500 rupees.",
    "Billed at 10/month.",
    "We commit to 99.9% uptime.",
    "Call 98765.43210.",
    "Call (022) 2345 6789.",
    "It is 999/- monthly.",
    "We promise 99.9% availability.",
    "Uptime is guaranteed at 99.9%.",
])
def test_text_check_catches(planted):
    assert text_problems(planted), planted


def test_text_check_passes_placeholders():
    assert not text_problems("Primary: [NAME A], [PHONE], oncall-a@example.com, test owner +910000000101, port 4601.")


GOOD_RUNBOOK = "# X\n\n" + "\n\n".join(f"{h}\n\ntext" for h in RUNBOOK_HEADINGS) + "\n"


def test_heading_check_passes_a_good_runbook():
    assert not heading_problems(GOOD_RUNBOOK)


@pytest.mark.parametrize("broken", [
    GOOD_RUNBOOK.replace("## Who decides", "## Who chooses"),
    GOOD_RUNBOOK.replace("## Symptom\n\ntext", "## Symptom\n"),
    GOOD_RUNBOOK + "\n## Symptom\n\nagain\n",
    "# X\n\n" + "\n\n".join(f"{h}\n\ntext" for h in reversed(RUNBOOK_HEADINGS)),
    GOOD_RUNBOOK.replace("# X\n\n", "", 1),
    GOOD_RUNBOOK.replace("## Symptom\n\ntext", "## Symptom\n\n### Only a sub-heading"),
    GOOD_RUNBOOK.replace("## Symptom\n\ntext", "## Symptom\n\n<!-- to write -->"),
    GOOD_RUNBOOK.replace("## Symptom\n\ntext", "## Symptom\n\n---"),
    # The only "## Symptom" is inside a code block, so the runbook has no Symptom heading.
    GOOD_RUNBOOK.replace("## Symptom\n\ntext", "```text\n## Symptom\n```\n\ntext"),
])
def test_heading_check_catches(broken):
    assert heading_problems(broken)


@pytest.fixture(scope="module")
def repo_facts():
    return declared_routes(), audit_actions(), known_env_vars()


def test_the_repo_facts_are_read(repo_facts):
    routes, actions, env = repo_facts
    assert "/healthz" in routes and "/api/console/summary" in routes and "/api/payments/callback" in routes
    assert {"reminder_sent", "assistant_fallback", "payment_event_rejected", "opted_out", "v2_push_failed"} <= actions
    assert {"RENEWALS_LLM", "RENEWALS_DB_PATH", "RENEWALS_ACCESS_CODE"} <= env


def test_citation_check_passes_real_module_and_fence_forms(repo_facts):
    text = ("```bash\nenv -u ANTHROPIC_API_KEY .venv/bin/python -m pytest -q\n.venv/bin/python -m app\n```\n\n"
            "~~~bash\ncurl -s http://127.0.0.1:4601/healthz\n~~~\n\nSee `requirements-dev.txt` and `app/data/reminder_schedule.json`.\n")
    assert not citation_problems(text, OPS / "x.md", *repo_facts)


def test_citation_check_passes_real_citations(repo_facts):
    text = (
        "See `scripts/demo_check.py`, `app/audit.py`, `GET /api/console/summary`, `/healthz`,"
        " `/api/console/renewals/12`, `audit:assistant_fallback`, `RENEWALS_LLM`.\n\n"
        "```bash\ncurl -s http://127.0.0.1:4601/healthz\n"
        ".venv/bin/python scripts/demo_check.py http://127.0.0.1:4601\n```\n"
    )
    assert not citation_problems(text, OPS / "x.md", *repo_facts)


@pytest.mark.parametrize("planted", [
    "See `scripts/no_such_restart.py`.",
    "See `app/no_such_dir/tick.py`.",
    "Call `GET /api/console/no_such_route`.",
    "Look for `audit:no_such_action`.",
    "Look for `audit:v2_made_up_action`.",
    "Look for `audit:Made-Up-Name`.",
    "Set `RENEWALS_NO_SUCH_SETTING`.",
    "```bash\n.venv/bin/python scripts/no_such_script.py\n```\n",
    "```bash\ncurl -s https://status.vendor.test/api\n```\n",
    "```bash\ncurl -s http://127.0.0.1:4601/api/console/no_such_route\n```\n",
    # Gate round 1: indented fences, every kind of external link, and the skipped citation shapes.
    "1. Run:\n\n   ```bash\n   curl -s https://status.vendor.test/api\n   ```\n",
    "1. Run:\n\n   ```bash\n   .venv/bin/python scripts/no_such_script.py\n   ```\n",
    "See [status][1].\n\n[1]: https://status.vendor.test\n",
    "See [status][1].\n\n  [1]: status.vendor.test/page\n",
    "See <https://status.vendor.test>.\n",
    "See https://status.vendor.test/page for news.\n",
    "```bash\ncurl -s status.vendor.test/api\n```\n",
    "```\ncurl -s https://status.vendor.test/api\n```\n",
    "```text\nhttps://status.vendor.test/api\n```\n",
    "See `app/no_such_dir/`.",
    "See `app/no_such_module.py:12`.",
    "Call `PATCH /api/console/renewals/1`.",  # a real path, but no PATCH is declared for it
    "Read `/no_such_metrics`.",
    "```bash\n./scripts/no_such_script.sh\n```\n",
    "```bash\ncd scripts && python no_such_fake.py\n```\n",
    "Set `RENEWALS_NO_SUCH_SETTING=1`.",
    # Gate round 3: sub-paths of non-/api routes, module form, bare IPs, other fences, paths outside the known folders.
    "See `/healthz/no_such_thing`.",
    "See `/console/no_such_page`.",
    "See `/login/no_such`.",
    "```bash\ncurl -s http://127.0.0.1:4601/healthz/no_such_thing\n```\n",
    "```bash\n.venv/bin/python -m app.no_such_module\n```\n",
    "```bash\n.venv/bin/python -m no_such_tool\n```\n",
    "```bash\ncurl -s 10.1.2.3:8080/x\n```\n",
    "````bash\n.venv/bin/python scripts/no_such.py\n````\n",
    "~~~bash\n.venv/bin/python scripts/no_such.py\n~~~\n",
    "See `config/no_such.yaml`.",
    "See `requirements-no-such.txt`.",
])
def test_citation_check_catches(planted, repo_facts):
    assert citation_problems(planted, OPS / "x.md", *repo_facts), planted


def test_link_check_catches_a_broken_and_an_external_link():
    assert link_problems("[a](no_such_page.md)", OPS / "README.md")
    assert link_problems("[a](https://status.vendor.test)", OPS / "README.md")


def test_unmeasured_alerts_say_so_and_are_listed_as_instrumentation():
    """AL-12 has no product signal today (failed logins are not recorded); it must say so and be in the list to add."""
    rows = [r for r in (OPS / "alerting.md").read_text(encoding="utf-8").splitlines() if r.startswith("| AL-12 ")]
    assert len(rows) == 1 and "Not measured today" in rows[0], rows
    slos = (OPS / "slos.md").read_text(encoding="utf-8")
    listed = slos.split("## Instrumentation to add", 1)[1].split("\n## ", 1)[0]
    assert re.search(r"^\d+\. \*\*Failed-login and rate-limit counts", listed, flags=re.M), "failed logins not listed"


def test_the_in_process_assistant_counters_are_described_as_such():
    """/healthz replies and fallbacks reset on a restart; the pack must say to take deltas and that audit rows are durable."""
    for name in ("slos.md", "alerting.md", "runbooks/model-outage.md"):
        text = (OPS / name).read_text(encoding="utf-8")
        assert "reset to zero on every restart" in text, f"{name} must say the counters reset on a restart"
    slos = (OPS / "slos.md").read_text(encoding="utf-8")
    assert "deltas between probes" in slos and "durable source" in slos


ALLOWED_AFTER_OPT_OUT = "payment receipt and policy messages for a confirmed payment"


def test_every_opt_out_breach_rule_names_all_three_allowed_exceptions():
    """app/engine/send.py allows three kinds of message after an opt-out; every rule that defines a breach names all three."""
    runbook = (OPS / "runbooks" / "opt-out-incident.md").read_text(encoding="utf-8")
    confirm = runbook.split("## How to confirm", 1)[1].split("\n## ", 1)[0]
    step3 = re.search(r"^3\. (.*?)(?=^\d+\. |\Z)", confirm, flags=re.M | re.S)
    al9 = [r for r in (OPS / "alerting.md").read_text(encoding="utf-8").splitlines() if r.startswith("| AL-9 ")]
    slo9 = [r for r in (OPS / "slos.md").read_text(encoding="utf-8").splitlines() if r.startswith("| SLO-9 ")]
    assert step3 and len(al9) == 1 and len(slo9) == 1
    for name, text in (("runbook step 3", step3.group(1)), ("AL-9", al9[0]), ("SLO-9", slo9[0])):
        flat = " ".join(text.split())
        assert ALLOWED_AFTER_OPT_OUT in flat, f"{name} must allow {ALLOWED_AFTER_OPT_OUT!r}"
        assert "confirmation" in flat and "stopped" in flat, f"{name} must name the confirmation and the stopped line"
