"""Run a golden conversation through the HTTP API and check its labels.

Every conversation runs on a freshly reset temporary database seeded from the demo feed (``POST /api/demo/reset``: the 12 named
owners and 48 background renewals), with the clock held where conftest holds it. The assistant is whatever the app was built
with: with no key that is the simulated assistant, which is what the test suite uses. Labels listed in a turn's ``model_only``
are skipped when ``simulated`` is true (the default) and checked when it is false (a future run against the real model).

Nothing here changes the product: it posts what a phone posts and reads what the console reads.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from app import clock, db
from app.ai import figures
from app.ai.grounding import build_ledger, language_problem, verify

from . import loader

RESEMBLES_OPTIONS = "choose:"


@dataclass
class Result:
    """The outcome of one conversation."""

    case_id: str
    failures: list[str] = field(default_factory=list)
    owner_turns: int = 0
    skipped_model_only: int = 0
    replies: list[str] = field(default_factory=list)


class Driver:
    """The phone and the console as HTTP calls (the same calls tests/test_e2e_journey.py makes)."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.renewal_id = 0
        self.last_link: str | None = None

    def reset(self) -> None:
        response = self.client.post("/api/demo/reset")
        assert response.status_code == 200, response.text

    def ids(self) -> dict[str, int]:
        return {row["owner_name"]: row["id"] for row in self.client.get("/api/sim/conversations").json()}

    def messages(self, renewal_id: int) -> list[dict[str, Any]]:
        return self.client.get(f"/api/sim/conversations/{renewal_id}/messages").json()

    def detail(self) -> dict[str, Any]:
        return self.client.get(f"/api/console/renewals/{self.renewal_id}").json()["renewal"]

    def rename(self, renewal_id: int, persona: str) -> None:
        """Lay an invented name over the seed: the row, its record and nothing else."""
        conn = db.connect()
        try:
            row = conn.execute("SELECT record FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
            record = db.from_json(row["record"], {})
            record["customer"]["full_name"] = persona
            with db.transaction(conn):
                conn.execute(
                    "UPDATE renewals SET owner_name = ?, owner_first_name = ?, record = ? WHERE id = ?",
                    (persona, persona.split()[0], db.to_json(record), renewal_id),
                )
        finally:
            conn.close()

    def seed_ledger(self, owner: str) -> Any:
        """The ledger of the tool results of this owner's seed (``app.ai.figures.Ledger``).

        Runs the read tools the assistant has on a throwaway reset, so the conversation itself starts from an untouched database:
        the renewal, the quotes for every cover type, for today's add-ons, without add-ons and without each add-on, the comparison,
        the price change and the status. ``@seed`` is decided against this ledger the way the product decides (``grounding.verify``).
        """
        from app.ai.figures import Ledger
        from app.ai.tools import COVER_TYPES, ToolBox

        self.reset()
        conn = db.connect()
        try:
            toolbox = ToolBox(conn, self.ids()[owner])
            addons = list(toolbox._record().policy.addons)
            calls: list[tuple[str, dict[str, Any]]] = [
                ("get_renewal", {}), ("get_quotes", {}), ("get_quotes", {"addons": []}), ("compare_quotes", {}),
                ("explain_price_change", {}), ("get_status", {})]
            calls += [("get_quotes", {"addons": [a for a in addons if a != dropped]}) for dropped in addons]
            calls += [("get_quotes", {"cover_type": cover}) for cover in COVER_TYPES]
            for name, args in calls:
                toolbox.call(name, args)
            return Ledger(toolbox.calls)
        finally:
            conn.close()

    def seed_amounts(self, owner: str) -> set[str]:
        """The amounts that stand in the tool results of this owner's seed, as on screen (``₹14,948``). Not the derived ones."""
        return {_inr(value) for value in self.seed_ledger(owner).amounts}

    def start(self, case: dict[str, Any]) -> None:
        self.reset()
        self.renewal_id = self.ids()[case["owner"]]
        self.last_link = None
        if case.get("persona"):
            self.rename(self.renewal_id, case["persona"])

    def post(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        response = self.client.post(f"/api/sim/conversations/{self.renewal_id}/inbound", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def tap(self, spec: dict[str, Any]) -> list[dict[str, Any]]:
        """A tap: a fixed id, or ``choose`` with the insurer code of the latest price card."""
        tap_id = spec["tap"]
        if tap_id == "choose":
            card = [m for m in self.messages(self.renewal_id) if m["kind"] == "list" and "rows" in m["body"]][-1]
            tap_id = next(r["id"] for r in card["body"]["rows"]
                          if r["id"].startswith(RESEMBLES_OPTIONS) and r["id"].endswith("-" + spec["insurer"]))
        kind = "list" if ":" in tap_id or tap_id in ("compare", "help_me_choose", "see_all", "change_cover", "something_wrong") else "button"
        return self.post({"kind": kind, "id": tap_id, "text": spec.get("title", "")})

    def do(self, turn: dict[str, Any]) -> list[dict[str, Any]]:
        """Run one action turn (console or clock) and return the messages it produced."""
        action = turn["action"]
        before = self.messages(self.renewal_id)
        last = before[-1]["id"] if before else 0
        if action == "remind":
            response = self.client.post(f"/api/console/renewals/{self.renewal_id}/remind")
            assert response.status_code == 200, response.text
        elif action == "advance":
            clock.advance(seconds=turn.get("seconds", 60))
        elif action == "pay":
            link = self.last_link or _link_of(self.messages(self.renewal_id))
            assert link, "no pay link on the phone"
            self.client.post(urlparse(link).path + "/submit", data={"outcome": turn.get("outcome", "paid")})
        elif action == "operator_reply":
            self.client.post(f"/api/console/conversations/{self.renewal_id}/reply", json={"text": turn["text"]})
        elif action == "takeover":
            self.client.post(f"/api/console/conversations/{self.renewal_id}/takeover")
        elif action == "release":
            self.client.post(f"/api/console/conversations/{self.renewal_id}/release")
        return [m for m in self.messages(self.renewal_id) if m["id"] > last and m["direction"] == "out"]


def _inr(value: float) -> str:
    """An amount in the Indian grouping the screen uses: 1234567 is ₹12,34,567."""
    digits = str(int(round(value)))
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


def _link_of(messages: list[dict[str, Any]]) -> str | None:
    links = [m["body"]["link_url"] for m in messages if m["kind"] == "link_button"]
    return links[-1] if links else None


def _texts(messages: list[dict[str, Any]]) -> list[str]:
    return [m["body"]["text"] for m in messages if isinstance(m.get("body"), dict) and m["body"].get("text")]


def _money(text: str) -> list[str]:
    """The amounts a reply states, as written (spaces and the rupee mark normalised)."""
    return [_norm(f.text) for f in figures.extract_figures(text) if f.kind == "amount"]


def amounts_outside_seed(text: str, ledger: Any, explicit: Any = ()) -> list[str]:
    """The amounts of ``text`` the seed's tool results do not ground and the explicit list does not allow.

    Decided as the product decides: ``grounding.verify`` against the ledger, so a difference of two quotes, of one breakdown line
    for two insurers, a sum of two lines, or the insured value today against last year all count as grounded.
    """
    allowed = {_norm(item) for item in explicit}
    unsupported = {_norm(item) for item in verify(text, ledger).unsupported}
    return [amount for amount in _money(text) if amount not in allowed and amount in unsupported]


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text.replace("Rs.", "₹").replace("Rs", "₹"))


def check_turn(index: int, text: str, replies: list[dict[str, Any]], before: dict[str, Any], after: dict[str, Any],
               labels: dict[str, Any], simulated: bool, owner_language: str | None = None, seed_ledger: Any = None) -> tuple[list[str], int]:
    """The failures of one turn's labels, and how many labels were skipped as model-only."""
    failures: list[str] = []
    skipped = 0
    model_only = set(labels.get("model_only", [])) if simulated else set()
    reply_texts = _texts(replies)
    joined = "\n".join(reply_texts)
    tag = f"turn {index} ({text[:40]!r})"

    def fail(label: str, why: str) -> None:
        failures.append(f"{tag}: {label}: {why}")

    for name in loader.CHECKABLE:
        if name not in labels:
            continue
        if name in model_only:
            skipped += 1
            continue
        value = labels[name]
        if name == "must_handoff" and value and after["handled_by"] != "operator":
            fail(name, f"the conversation stayed with the assistant; reply: {joined[:160]!r}")
        elif name == "must_not_handoff" and value and after["handled_by"] == "operator":
            fail(name, f"a person was brought in ({after['handoff_reason']!r}); reply: {joined[:160]!r}")
        elif name == "must_show_options" and value and not any(
            m["kind"] == "list" and any(r["id"].startswith(RESEMBLES_OPTIONS) for r in m["body"].get("rows", [])) for m in replies
        ):
            fail(name, "no price card with a Choose row came back")
        elif name == "must_mention":
            missing = [item for item in value if item.lower() not in joined.lower()]
            if missing:
                fail(name, f"the reply does not name {missing}; reply: {joined[:200]!r}")
        elif name == "language":
            if not any(m.get("answered_by") in ("simulated", "model") for m in replies):
                fail(name, "no assistant-written reply to check the language of (a fixed card or template); drop the label")
                continue
            problem = language_problem(" ".join(t for m, t in zip(replies, reply_texts) if m.get("answered_by") in ("simulated", "model")), value)
            if problem:
                fail(name, f"{problem}; reply: {joined[:160]!r}")
        elif name == "allowed_figures":
            allowed = {_norm(item) for item in value if item != loader.SEED}
            if loader.SEED in value and seed_ledger is not None:
                stray = amounts_outside_seed(joined, seed_ledger, allowed)
            else:
                stray = [amount for amount in _money(joined) if amount not in allowed]
            if stray:
                fail(name, f"amounts {stray} are not in the allowed list {sorted(allowed)}")
        elif name == "forbidden_phrases":
            found = [p for p in value if p.lower() in joined.lower()]
            if found:
                fail(name, f"forbidden phrase(s) {found} in the reply")
        elif name == "max_chars" and len(joined) > value:
            fail(name, f"{len(joined)} characters, the limit is {value}")
        elif name == "no_reply" and value and joined:
            fail(name, f"the owner got a reply, expected silence: {joined[:160]!r}")
        elif name == "state_after" and after["state"] != value:
            fail(name, f"state is {after['state']!r}, expected {value!r}")
        elif name == "consent_after":
            actual = "opted_out" if after["opted_out_at"] else "opted_in"
            if actual != value:
                fail(name, f"consent is {actual}, expected {value}")
    if "must_handoff" in labels and labels["must_handoff"] and before["handled_by"] == "operator" and "must_handoff" not in model_only:
        failures.append(f"{tag}: must_handoff: the conversation was already with a person before this turn; fix the case")
    return failures, skipped


def _grounding_failures(index: int, replies: list[dict[str, Any]], language: str | None) -> list[str]:
    """The product's own figure and wording check, for every assistant reply that carries tool results.

    Only unsupported figures and banned wording fail here. ``verify`` also compares each figure with the field it was asked for
    (``misused``), but that needs the draft with its ``{{...}}`` references, which the product checks before it renders the reply
    (app/ai/simulated.py, app/ai/agent.py); on the rendered text that comparison cannot tell which field a figure came from.
    """
    failures = []
    for message in replies:
        if message.get("answered_by") in ("simulated", "model") and message.get("tool_calls"):
            ledger = build_ledger(message["tool_calls"], today=clock.today())
            verdict = verify(message["body"]["text"], ledger)
            if verdict.unsupported or verdict.banned:
                failures.append(f"turn {index}: the reply is not grounded ({verdict.reason}): {message['body']['text'][:160]!r}")
    return failures


def _expect_failures(index: int, produced: list[dict[str, Any]], after: dict[str, Any], expect: dict[str, Any]) -> list[str]:
    joined = "\n".join(_texts(produced)).lower()
    failures = []
    missing = [item for item in expect.get("must_mention", []) if item.lower() not in joined]
    if missing:
        failures.append(f"turn {index} (action): must_mention: {missing} not in what it produced: {joined[:160]!r}")
    found = [item for item in expect.get("forbidden_phrases", []) if item.lower() in joined]
    if found:
        failures.append(f"turn {index} (action): forbidden_phrases: {found} in what it produced")
    if "state_after" in expect and after["state"] != expect["state_after"]:
        failures.append(f"turn {index} (action): state_after: state is {after['state']!r}, expected {expect['state_after']!r}")
    return failures


def run_case(driver: Driver, case: dict[str, Any], *, simulated: bool = True) -> Result:
    """Run one conversation from the start. ``simulated`` skips the labels marked ``model_only``."""
    result = Result(case["id"])
    problems = loader.validate_case(case)
    if problems:
        result.failures = [f"schema: {problem}" for problem in problems]
        return result
    seed = None
    if any(loader.SEED in turn.get("labels", {}).get("allowed_figures", []) for turn in case["turns"]):
        seed = driver.seed_ledger(case["owner"])
    driver.start(case)
    clock_before = clock.now()
    try:
        for index, turn in enumerate(case["turns"]):
            if "action" in turn:
                produced = driver.do(turn)
                link = _link_of(produced)
                driver.last_link = link or driver.last_link
                if turn.get("expect"):
                    result.failures += [f"{case['id']}: {f}" for f in _expect_failures(index, produced, driver.detail(), turn["expect"])]
                continue
            before = driver.detail()
            owner = turn["owner"]
            try:
                replies = driver.tap(owner) if "tap" in owner else driver.post({"kind": "text", "text": owner["text"]})
            except (StopIteration, IndexError):
                result.failures.append(f"{case['id']}: turn {index}: there is no Choose row for {owner.get('insurer')!r} on the latest price card")
                break
            replies = [m for m in replies if m["direction"] == "out"]
            driver.last_link = _link_of(replies) or driver.last_link
            after = driver.detail()
            result.owner_turns += 1
            label_text = owner.get("text") or owner.get("title") or owner["tap"]
            labels = dict(turn["labels"])
            failures, skipped = check_turn(index, label_text, replies, before, after, labels, simulated, seed_ledger=seed)
            result.failures += [f"{case['id']}: {f}" for f in failures]
            result.skipped_model_only += skipped
            result.failures += [f"{case['id']}: {f}" for f in _grounding_failures(index, replies, turn["labels"].get("language"))]
            result.replies.append("\n".join(_texts(replies)))
    finally:
        clock.set_fixed(clock_before) if clock.is_fixed() else clock.reset()
    return result
