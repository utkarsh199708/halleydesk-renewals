"""Walk the main journey over real HTTP against a running demo, for the check before a call.

    python scripts/demo_check.py                         # http://127.0.0.1:4300
    python scripts/demo_check.py http://127.0.0.1:4300
    python scripts/demo_check.py http://127.0.0.1:4300 --no-reset

What it does, in order, as Rohan Mehta (DL3CAB1234): reset the demo, read /healthz, send the
reminder as the operator, read it on the phone API, tap "View policy details", ask two
questions in free text, choose an insurer, confirm, type "I have paid" (nothing may be issued),
open the pay page, pay, check the receipt, the policy message and the PDF, check the six marks
on the console summary and print the time from reminder to policy. Last, it checks that a
reminder to Isha Sengupta, who replied STOP, is refused.

Every step prints its time. The first step that fails is named and the exit code is 1.
Exit code 0 means every step passed. Everything the demo holds is synthetic.

Standard library only. If the demo asks for an access code, put it in the environment variable
RENEWALS_ACCESS_CODE before you run this; the script never prints it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from typing import Any

DEFAULT_URL = "http://127.0.0.1:4300"
ROHAN_REGISTRATION = "DL3CAB1234"
ISHA_NAME = "Isha Sengupta"
QUESTIONS = ["why is SBI General cheaper, what do I lose?", "which one should I take?"]
CHOSEN_INSURER = "SBI General"
RESET_SECONDS = 120  # building sixty renewals takes a few seconds
REPLY_SECONDS = 60  # a model reply can be slow; the demo itself falls back before this
TOTAL_STEPS = 15


class StepFailed(Exception):
    """One step of the journey did not do what it should. The message says what, in plain words."""


class Demo:
    """A small HTTP client for one demo address. Keeps cookies, so an access code works."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def request(
        self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None,
        timeout: float = 30,
    ) -> tuple[int, dict[str, str], bytes]:
        """Send one request and return (status, headers, body). A 4xx or 5xx answer is returned, not raised."""
        url = path if path.startswith("http") else self.base + path
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
        except urllib.error.HTTPError as error:
            return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read()
        except (urllib.error.URLError, OSError) as error:
            raise StepFailed(f"Could not reach {self.base}: {getattr(error, 'reason', error)}. Is the demo running?") from None

    def json(self, method: str, path: str, data: Any = None, timeout: float = 30) -> Any:
        """Send JSON, expect a 2xx answer with a JSON body, and return the decoded body."""
        body = None if data is None else json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json"} if body is not None else {}
        status, _, raw = self.request(method, path, body, headers, timeout)
        if status >= 300:
            raise StepFailed(f"{method} {path.split('?')[0]} answered {status}: {raw[:200].decode('utf-8', 'replace')}")
        try:
            return json.loads(raw)
        except ValueError:
            raise StepFailed(f"{method} {path.split('?')[0]} did not answer with JSON.") from None

    def sign_in(self, code: str) -> None:
        """Post the access code to /login so later calls carry the cookie. Never prints the code."""
        status, _, _ = self.request("POST", "/login", urllib.parse.urlencode({"code": code}).encode(),
                                    {"Content-Type": "application/x-www-form-urlencoded"})
        if status >= 400:
            raise StepFailed("The access code in RENEWALS_ACCESS_CODE was not accepted.")


def bodies(messages: list[dict[str, Any]], direction: str = "out") -> list[dict[str, Any]]:
    """The message bodies going in one direction."""
    return [m["body"] for m in messages if m["direction"] == direction]


def find_body(messages: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    """The last outgoing body that has the given key (such as 'rows' or 'link_url')."""
    found = [b for b in bodies(messages) if key in b]
    return found[-1] if found else None


def button_ids(body: dict[str, Any] | None) -> list[str]:
    """The ids of the buttons on a body."""
    return [b["id"] for b in (body or {}).get("buttons", [])]


def minutes_seconds(seconds: float) -> str:
    """For example 252 seconds as '4 min 12 s'."""
    whole = int(round(seconds))
    return f"{whole // 60} min {whole % 60} s"


class Journey:
    """The fifteen steps. Each method is one step; the state it needs is kept on self."""

    def __init__(self, demo: Demo, reset: bool) -> None:
        self.demo = demo
        self.reset = reset
        self.rohan_id = 0
        self.isha_id = 0
        self.last_id = 0  # newest message id seen in Rohan's chat
        self.options: dict[str, Any] | None = None
        self.link_url = ""
        self.pay_token_path = ""
        self.assistant_mode = ""
        self.reminder_to_policy: float | None = None
        self.answered_by: list[str] = []

    # -- helpers ---------------------------------------------------------------------------------

    def chat(self) -> str:
        return f"/api/sim/conversations/{self.rohan_id}"

    def messages(self, after: int | None = None) -> list[dict[str, Any]]:
        """Rohan's messages after an id (default: after the last one this script has seen), oldest first."""
        after = self.last_id if after is None else after
        return self.demo.json("GET", f"{self.chat()}/messages?after={after}")

    def say(self, kind: str, value: str) -> list[dict[str, Any]]:
        """Send a tap or typed text as Rohan and return what the demo sent back."""
        data = {"kind": "text", "text": value} if kind == "text" else {"kind": kind, "id": value}
        sent = self.demo.json("POST", f"{self.chat()}/inbound", data, timeout=REPLY_SECONDS)
        if sent:
            self.last_id = max(self.last_id, *(m["id"] for m in sent))
        return sent

    # -- the steps -------------------------------------------------------------------------------

    def step_reset(self) -> str:
        if not self.reset:
            return "skipped (--no-reset)"
        result = self.demo.json("POST", "/api/demo/reset", timeout=RESET_SECONDS)
        if not result.get("ok"):
            raise StepFailed("The reset did not say ok.")
        return f"{result.get('renewals')} renewals built"

    def step_health(self) -> str:
        health = self.demo.json("GET", "/healthz")
        if health.get("status") != "ok":
            raise StepFailed(f"/healthz says {health.get('status')!r}, not 'ok'.")
        if health.get("problems"):
            raise StepFailed("/healthz lists problems: " + "; ".join(map(str, health["problems"])))
        self.assistant_mode = health["modes"]["assistant"]
        return f"Assistant: {self.assistant_mode}"

    def step_find_owners(self) -> str:
        book = self.demo.json("GET", "/api/console/renewals")
        for row in book["rows"]:
            if row["registration"] == ROHAN_REGISTRATION and not row["is_sample_history"]:
                self.rohan_id = row["id"]
            if row["owner_name"] == ISHA_NAME and not row["is_sample_history"]:
                self.isha_id = row["id"]
        if not self.rohan_id:
            raise StepFailed(f"Rohan Mehta ({ROHAN_REGISTRATION}) is not in the renewal book. Reset the demo.")
        if not self.isha_id:
            raise StepFailed(f"{ISHA_NAME} is not in the renewal book. Reset the demo.")
        return f"Rohan is renewal {self.rohan_id}, Isha is renewal {self.isha_id}"

    def step_remind(self) -> str:
        before = self.demo.json("GET", f"{self.chat()}/messages")
        self.last_id = max([m["id"] for m in before] or [0])
        result = self.demo.json("POST", f"/api/console/renewals/{self.rohan_id}/remind")
        if not result.get("sent"):
            raise StepFailed(f"The reminder was refused: {result.get('reason')}. Reset the demo, or run without --no-reset.")
        return f"template {result.get('template_name')}"

    def step_phone_reminder(self) -> str:
        new = self.messages()
        reminder = [m for m in new if m["direction"] == "out" and m["kind"] == "template"]
        if not reminder:
            raise StepFailed("The reminder is not in Rohan's chat on the phone API.")
        body = reminder[-1]["body"]
        if "see_options" not in button_ids(body):  # titled "View policy details"
            raise StepFailed("The reminder has no see_options (View policy details) button.")
        if "Rohan" not in body.get("text", ""):
            raise StepFailed("The reminder does not greet Rohan.")
        self.last_id = max(self.last_id, reminder[-1]["id"])
        return "reminder with three buttons"

    def step_see_options(self) -> str:
        sent = self.say("button", "see_options")
        body = find_body(sent, "rows")
        if body is None or not any(row["id"].startswith("choose:") for row in body["rows"]):
            raise StepFailed("Tapping 'View policy details' did not show a list of insurers to choose from.")
        if "₹" not in body.get("text", ""):
            raise StepFailed("The options card shows no price.")
        self.options = body
        count = sum(1 for row in body["rows"] if row["id"].startswith("choose:"))
        return f"{count} insurers to choose from"

    def step_free_text(self) -> str:
        notes = []
        for question in QUESTIONS:
            started = time.monotonic()
            sent = self.say("text", question)
            replies = [m for m in sent if m["direction"] == "out" and m["kind"] == "text" and m["body"].get("text")]
            if not replies:
                raise StepFailed(f"No answer came back to: {question!r}")
            self.answered_by.append(replies[-1]["answered_by"])
            notes.append(f"{replies[-1]['answered_by']} (by {replies[-1].get('answered_by_kind') or 'unknown'})"
                         f" {time.monotonic() - started:.1f} s")
        return "answered by " + ", ".join(notes)

    def step_choose(self) -> str:
        sent = self.say("list", self.row_id(CHOSEN_INSURER))
        body = find_body(sent, "buttons")
        if body is None or "confirm_pay" not in button_ids(body):
            raise StepFailed(f"Choosing {CHOSEN_INSURER} did not show the summary with 'Confirm and pay'.")
        if CHOSEN_INSURER not in body["text"]:
            raise StepFailed(f"The summary does not name {CHOSEN_INSURER}.")
        return "summary with Confirm and pay"

    def row_id(self, insurer: str) -> str:
        """The list-row id that chooses an insurer, from the options card."""
        for row in (self.options or {}).get("rows", []):
            if row["id"].startswith("choose:") and insurer in row["title"]:
                return row["id"]
        raise StepFailed(f"The options card has no row to choose {insurer}.")

    def step_confirm_pay(self) -> str:
        sent = self.say("button", "confirm_pay")
        body = find_body(sent, "link_url")
        if body is None or "/pay/" not in body["link_url"]:
            raise StepFailed("'Confirm and pay' did not give a payment link.")
        self.link_url = body["link_url"]
        return "payment link in the chat"

    def step_typed_claim(self) -> str:
        sent = self.say("text", "I have paid")
        replies = [m for m in sent if m["direction"] == "out"]
        if not replies:
            raise StepFailed("There was no answer to 'I have paid'.")
        if any("document_url" in m["body"] for m in replies) or any("policy is issued" in m["body"].get("text", "") for m in replies):
            raise StepFailed("A policy was issued because the owner typed 'I have paid'. Nothing should be issued.")
        live = self.demo.json("GET", "/api/console/summary")["live"]
        if live.get("issued"):
            raise StepFailed("The console shows the policy issued after the owner only typed 'I have paid'.")
        return "nothing issued"

    def step_pay_page(self) -> str:
        status, _, raw = self.demo.request("GET", self.link_url)
        text = raw.decode("utf-8", "replace")
        if status != 200:
            raise StepFailed(f"The pay page answered {status}.")
        if "No money moves" not in text:
            raise StepFailed("The pay page does not say that no money moves.")
        match = re.search(r'action="([^"]+/submit)"', text)
        if not match:
            raise StepFailed("The pay page has no button that submits the payment.")
        self.pay_token_path = match.group(1)
        return "simulated payment page"

    def step_pay(self) -> str:
        status, _, raw = self.demo.request(
            "POST", self.pay_token_path, urllib.parse.urlencode({"outcome": "paid"}).encode(),
            {"Content-Type": "application/x-www-form-urlencoded"})
        text = raw.decode("utf-8", "replace")
        if status != 200:
            raise StepFailed(f"Paying on the simulated page answered {status}.")
        if "Payment received" not in text:
            raise StepFailed("The page after paying does not say 'Payment received'.")
        return "payment received"

    def step_receipt_policy_pdf(self) -> str:
        deadline = time.monotonic() + 15
        new: list[dict[str, Any]] = []
        while time.monotonic() < deadline:
            new = self.messages()
            if any("document_url" in b for b in bodies(new)):
                break
            time.sleep(0.5)
        texts = [b.get("text", "") for b in bodies(new)]
        if not any("received" in t and "DEMO-PAY-" in t for t in texts):
            raise StepFailed("The receipt (payment received, with a DEMO-PAY reference) did not arrive in the chat.")
        policy = find_body(new, "document_url")
        if policy is None:
            raise StepFailed("The policy message with the document did not arrive in the chat.")
        number = re.search(r"DEMO-[A-Z_]+-\d{4}-\d{6}", policy["text"])
        if not number:
            raise StepFailed("The policy message has no policy number that starts with DEMO.")
        status, headers, raw = self.demo.request("GET", policy["document_url"])
        if status != 200 or "application/pdf" not in headers.get("content-type", "") or not raw.startswith(b"%PDF"):
            raise StepFailed(f"The policy link did not return a PDF (status {status}, type {headers.get('content-type')}).")
        return f"policy {number.group(0)}, PDF {len(raw)} bytes"

    def step_summary_marks(self) -> str:
        live = self.demo.json("GET", "/api/console/summary")["live"]
        if not live.get("active") or live.get("renewal_id") != self.rohan_id:
            raise StepFailed("The 'This renewal' strip is not showing Rohan Mehta.")
        if live.get("marks_reached") != 6 or len(live.get("marks", [])) != 6:
            raise StepFailed(f"The strip has {live.get('marks_reached')} of 6 marks.")
        seconds = live.get("reminder_to_policy_seconds")
        if seconds is None:
            raise StepFailed("The strip has no time from reminder to policy.")
        self.reminder_to_policy = float(seconds)
        return f"six marks; Reminder to policy: {minutes_seconds(seconds)}"

    def step_opted_out(self) -> str:
        result = self.demo.json("POST", f"/api/console/renewals/{self.isha_id}/remind")
        if result.get("sent"):
            raise StepFailed(f"A reminder was sent to {ISHA_NAME}, who replied STOP.")
        if not result.get("reason"):
            raise StepFailed("The refusal gives no reason.")
        return f"refused: {result['reason']}"

    # -- running -----------------------------------------------------------------------------------

    def steps(self) -> list[tuple[str, Any]]:
        return [
            ("Reset the demo", self.step_reset),
            ("Health check and assistant mode", self.step_health),
            ("Find Rohan Mehta and Isha Sengupta in the book", self.step_find_owners),
            ("Send the reminder to Rohan as the operator", self.step_remind),
            ("Read the reminder on the phone", self.step_phone_reminder),
            ("Tap 'View policy details'", self.step_see_options),
            ("Ask two questions in free text", self.step_free_text),
            (f"Tap 'Choose {CHOSEN_INSURER}'", self.step_choose),
            ("Tap 'Confirm and pay'", self.step_confirm_pay),
            ("Type 'I have paid' (nothing may be issued)", self.step_typed_claim),
            ("Open the payment page", self.step_pay_page),
            ("Payment: pay on the simulated page", self.step_pay),
            ("Receipt, policy message and PDF", self.step_receipt_policy_pdf),
            ("Console: six marks and the time to policy", self.step_summary_marks),
            ("Reminder to an opted-out owner is refused", self.step_opted_out),
        ]


def run(base: str, reset: bool = True) -> int:
    """Run every step. Returns 0 when all pass, 1 at the first failure."""
    demo = Demo(base)
    code = os.environ.get("RENEWALS_ACCESS_CODE", "")
    journey = Journey(demo, reset)
    steps = journey.steps()
    assert len(steps) == TOTAL_STEPS
    print(f"Demo check against {demo.base}", flush=True)
    started = time.monotonic()
    try:
        if code:
            demo.sign_in(code)
    except StepFailed as error:
        print(f"FAILED  {error}")
        return 1
    for number, (name, action) in enumerate(steps, start=1):
        begun = time.monotonic()
        try:
            detail = action()
        except StepFailed as error:
            print(f"[{number:>2}/{TOTAL_STEPS}] FAILED  {name} ({time.monotonic() - begun:.1f} s)")
            print(f"        {error}")
            print(f"The check stopped at step {number}: {name}.")
            return 1
        print(f"[{number:>2}/{TOTAL_STEPS}] passed  {name} ({time.monotonic() - begun:.1f} s): {detail}", flush=True)
    print()
    try:
        journey.step_health()  # read the mode again: it now says how the assistant's last reply went
    except StepFailed:
        pass
    print(f"Assistant: {journey.assistant_mode}")
    print(f"Reminder to policy: {minutes_seconds(journey.reminder_to_policy or 0)}")
    print(f"All {TOTAL_STEPS} steps passed in {time.monotonic() - started:.1f} s.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the main journey over HTTP against a running demo.")
    parser.add_argument("base_url", nargs="?", default=DEFAULT_URL, help=f"address of the demo (default {DEFAULT_URL})")
    parser.add_argument("--no-reset", action="store_true", help="do not reset the demo first")
    args = parser.parse_args(argv)
    return run(args.base_url, reset=not args.no_reset)


if __name__ == "__main__":
    sys.exit(main())
