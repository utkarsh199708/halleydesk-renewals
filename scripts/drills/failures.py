"""Drill 2 (RR-27): the model, the channel and v2.0 down. Injected failures; the product code is unchanged.

Each failure is injected by replacing one object for the length of a check and putting it back:

* the model: a ``ClaudeAssistant`` whose (scripted, fake) SDK client raises the errors a real outage
  raises: connection error, timeout, HTTP 500, HTTP 429; and an assistant that raises outright;
* the channel: ``app.channel._channel`` replaced by one whose ``send`` raises ``ConnectionError``;
* v2.0: ``app.v2.get_adapter`` replaced by (a) an adapter that raises, and (b) the real RR-19
  ``V2Client`` over the contract stub (``app.v2.transport_stub``, in process, no socket), told to fail.

What should hold: the owner gets the simulated assistant's labelled reply and the fallback is audited;
a refused send is audited and never undoes the step before it; a confirmed payment stands, its policy
is issued once, and nothing is sent twice when the failed part comes back.

    python scripts/drills/failures.py
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402
from _common import Check, DrillResult, Finding  # noqa: E402

ENV = {"RENEWALS_PORT": "4650"}


# --------------------------------------------------------------------------
# Injected failures
# --------------------------------------------------------------------------


class AlwaysFailingMessages:
    """A fake ``client.messages`` that fails every request the same way (or stalls past the turn timeout)."""

    def __init__(self, make_error: Any, stall: float | None = None) -> None:
        self.make_error = make_error
        self.stall = stall
        self.calls = 0

    async def create(self, **_: Any) -> Any:
        self.calls += 1
        if self.stall is not None:
            await asyncio.sleep(self.stall)
        raise self.make_error()


class FakeClient:
    def __init__(self, messages: AlwaysFailingMessages) -> None:
        self.messages = messages


class BrokenAssistant:
    """An assistant whose reply raises, as a broken model module would."""

    answered_by = "model"

    async def reply(self, ctx: Any) -> Any:
        raise RuntimeError("drill: the assistant is broken")


class DownChannel:
    """A channel whose every send fails the way a network outage does."""

    def __init__(self) -> None:
        self.calls = 0

    def send(self, conn: Any, renewal_id: int, message: Any) -> int:
        self.calls += 1
        raise ConnectionError("drill: the channel is down")


class DownAdapter:
    """A v2.0 adapter whose pushes raise, as an unreachable platform would."""

    def __init__(self) -> None:
        self.calls = 0

    def push_status(self, conn: Any, update: Any) -> Any:
        self.calls += 1
        raise ConnectionError("drill: v2.0 is down")

    def push_renewed_policy(self, conn: Any, policy: Any) -> Any:
        self.calls += 1
        raise ConnectionError("drill: v2.0 is down")

    def fetch_renewals_due(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        raise ConnectionError("drill: v2.0 is down")


def _api_errors() -> dict[str, Any]:
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.invalid/v1/messages")  # never sent: a fake client

    def status(code: int) -> Any:
        kind = {429: anthropic.RateLimitError, 500: anthropic.InternalServerError}[code]
        return lambda: kind("drill", response=httpx2.Response(code, request=request), body=None)

    return {
        "connection error": (lambda: anthropic.APIConnectionError(request=request), None),
        "timeout": (lambda: RuntimeError("never raised: the turn times out first"), 5.0),
        "API error 500": (status(500), None),
        "rate limited (429)": (status(429), None),
    }


# --------------------------------------------------------------------------
# The drill
# --------------------------------------------------------------------------


def run(fast: bool = False) -> DrillResult:
    result = DrillResult("failures", "Drill 2: model down, channel down, v2.0 down", "fast" if fast else "full")
    started = time.perf_counter()
    _model_down(result)
    _channel_down(result)
    _v2_down(result)
    result.add(Check(
        "V6", "v2.0 prices, payment link and issuance down",
        "-", "-", "the journey refuses to quote or issue on a price it does not hold, and says so",
    ).skip("SKIPPED: the v2.0 pricing, payment-link and issuance clients are PR #55 (rr-20-v2-pricing-issuance), "
           "not on main. Prices, link and issuance on main are the labelled stand-ins, which have no network to lose."))
    result.seconds = time.perf_counter() - started
    return result


def _model_down(result: DrillResult) -> None:
    from app import ai
    from app.ai.agent import ClaudeAssistant

    for index, (reason, (make_error, stall)) in enumerate(_api_errors().items(), start=1):
        def body(check: Check, reason: str = reason, make_error: Any = make_error, stall: float | None = stall) -> None:
            with c.sandbox(ENV):
                conn = c.connect()
                renewal_id = c.insert_renewal(conn, 1)
                conn.close()
                from app.engine import reminders

                reminders.send_reminder(renewal_id, "operator")
                c.tap(renewal_id, "see_options", "View policy details")
                messages = AlwaysFailingMessages(make_error, stall)
                assistant = ClaudeAssistant(lambda: FakeClient(messages), turn_timeout=0.2 if stall else 40.0)
                answer = c.say(renewal_id, "what is zero depreciation cover?", assistant=assistant)
                texts = [item for item in answer if item["kind"] == "text"]
                fallbacks = c.audit_actions(renewal_id, "assistant_fallback")
                status = ai.assistant_status()
                conn = c.connect()
                try:
                    open_txn = conn.in_transaction
                finally:
                    conn.close()
                ok = (bool(texts) and all(item["answered_by"] == "simulated" for item in texts)
                      and any(row["detail"].get("reason") == reason for row in fallbacks)
                      and status["last"] == "fallback" and status["reason"] == reason and not open_txn)
                check.judge(ok, f"{len(texts)} text repl(ies) answered_by {[t['answered_by'] for t in texts]}; "
                                f"assistant_fallback reasons {[row['detail'].get('reason') for row in fallbacks]}; "
                                f"status last={status['last']} reason={status['reason']}; model requests {messages.calls}",
                            f"first reply: {texts[0]['body']['text'][:120] if texts else None}")

        c.guarded(result, Check(
            f"M{index}", f"Model down ({reason}): the simulated assistant answers, labelled, and the fallback is audited",
            "One renewal at quotes_shown; the Claude assistant with a fake SDK client that fails every request.",
            "The owner types a question.",
            f"a reply answered_by 'simulated'; audit assistant_fallback with reason '{reason}'; the header status says "
            "fallback with that reason",
        ), body)

    def broken(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            conn.close()
            from app.engine import reminders

            reminders.send_reminder(renewal_id, "operator")
            c.tap(renewal_id, "see_options", "View policy details")
            answer = c.say(renewal_id, "what is zero depreciation cover?", assistant=BrokenAssistant())
            fallbacks = c.audit_actions(renewal_id, "assistant_fallback")
            ok = bool(answer) and any(row["detail"].get("reason") == "no assistant reply" for row in fallbacks)
            check.judge(ok, f"{len(answer)} message(s) back: {[item['kind'] for item in answer]}; fallback rows "
                            f"{[row['detail'] for row in fallbacks]}",
                        f"reply: {answer[0]['body'].get('text', '')[:120] if answer else None}")

    c.guarded(result, Check(
        "M5", "No assistant at all: the engine sends its fixed card and audits it",
        "One renewal at quotes_shown; an assistant whose reply() raises.", "The owner types a question.",
        "the fixed 'no assistant' card goes out; audit assistant_fallback 'no assistant reply'; no error to the owner",
    ), broken)


def _channel_down(result: DrillResult) -> None:
    import importlib

    import app.channel as channel
    from app import clock
    from app.engine import reminders

    tick_module = importlib.import_module("app.scheduler.tick")
    expiry_days = 30

    def scheduled(check: Check) -> None:
        with c.sandbox(ENV):
            ids = c.insert_many(5, expires_in_days=expiry_days)
            down = DownChannel()
            with c.replaced(channel, "_channel", down):
                outage = tick_module.tick()
            refused = c.audit_actions(None, "send_refused")
            conn = c.connect()
            try:
                counts = [int(r["reminders_sent"]) for r in conn.execute("SELECT reminders_sent FROM renewals")]
                messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            finally:
                conn.close()
            ok = (not outage.sent and outage.errors == 0 and len(refused) == len(ids)
                  and all("channel failed" in row["detail"]["reason"] for row in refused)
                  and counts == [0] * len(ids) and messages == 0)
            check.judge(ok, f"sent {len(outage.sent)}, dropped {len(outage.dropped)}, waiting for a retry "
                            f"{len(outage.retrying)}, errors {outage.errors}; "
                            f"send_refused rows {len(refused)}; reminders_sent {counts}; stored messages {messages}",
                        f"tick: {outage.as_dict()}", f"refusal: {refused[0]['detail'] if refused else None}")

    c.guarded(result, Check(
        "C1", "Channel down during a scheduler tick: nothing is sent, nothing is counted, every refusal is audited",
        "5 renewals with step 1 due now; the channel raises ConnectionError on every send.",
        "tick() at 10:00", "0 sent; a send_refused row per renewal naming the channel failure; reminders_sent still 0; "
        "no stored message; no tick error",
    ), scheduled)

    def recovers(check: Check) -> None:
        with c.sandbox(ENV):
            ids = c.insert_many(5, expires_in_days=expiry_days)
            with c.replaced(channel, "_channel", DownChannel()):
                outage = tick_module.tick()
            clock.advance(minutes=5)
            back = tick_module.tick()
            clock.advance(days=1)
            next_day = tick_module.tick()
            clock.set_fixed(c.START + timedelta(days=15))  # day -15, step 2's day
            day_15 = tick_module.tick()
            sent_rows = c.audit_actions(None, "reminder_sent")
            first_template = sorted({row["detail"].get("template") for row in sent_rows})
            step_1_each = sorted(sum(1 for row in sent_rows if row["renewal_id"] == renewal_id
                                     and row["detail"].get("step") == 1) for renewal_id in ids)
            # RR-334: the reminders wait for a retry, go out at +5 minutes, once each, and step 2 keeps its own day.
            ok = (sorted(back.sent) == sorted((renewal_id, 1) for renewal_id in ids)
                  and step_1_each == [1] * len(ids) and not next_day.sent
                  and sorted(day_15.sent) == sorted((renewal_id, 2) for renewal_id in ids))
            check.judge(
                ok,
                f"during the outage: waiting for a retry {len(outage.retrying)}, dropped {len(outage.dropped)}; "
                f"5 minutes after the outage: sent {len(back.sent)} as steps {sorted({s for _, s in back.sent})}; "
                f"step-1 reminders per renewal {step_1_each}; next day: sent {len(next_day.sent)}; on day -15 "
                f"(step 2's day): sent {len(day_15.sent)}, as steps {sorted({s for _, s in day_15.sent})} with "
                f"templates {first_template}.",
                f"dropped rows: {len(c.audit_actions(None, 'reminder_dropped'))}; "
                f"retry rows: {len(c.audit_actions(None, 'reminder_retry'))}",
                finding="F-FAIL-1",
            )

    c.guarded(result, Check(
        "C2", "Channel back after a short outage: the day's reminder still goes out",
        "As C1: the 10:00 tick met a channel outage. The channel is back at 10:05.",
        "tick() at 10:05, the next day, and on day -15",
        "the owed step-1 reminders go out once the channel is back (the same day), once each; step 2 on its own day",
    ), recovers)
    if result.by_id("C2").status == c.FAIL:
        result.findings.append(Finding(
            "F-FAIL-1", "medium",
            "A transient channel failure at the scheduled time drops that day's reminder; it is not retried when the "
            "channel comes back, and the whole schedule then runs one step late",
            "RR-16 follow-up: retry a reminder the channel failed to take (an exception, not a policy refusal) on a "
            "later tick the same day, with a cap",
            "In a sandbox: insert a renewal ending in 30 days, replace app.channel._channel with an object whose send "
            "raises ConnectionError, run app.scheduler.tick.tick() at 10:00, put the channel back, tick at 10:05: "
            "nothing is sent. `_send_one` calls `queue.record_dropped` for any refusal, and `due.due_step` then treats "
            "the day as dealt with. A refusal by rule (24-hour window, size) should stay dropped; a channel exception "
            "is transient. `python scripts/drills/failures.py` check C2 shows it.",
            "app/scheduler/tick.py (_send_one), app/scheduler/due.py (due_step)",
        ))

    def payment(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            conn.close()
            journey = c.to_payment_pending(renewal_id)
            headers, raw = c.signed_event(journey["payment"])
            down = DownChannel()
            with c.replaced(channel, "_channel", down):
                outcome = c.deliver_event(headers, raw)
            during = c.facts(renewal_id)
            refused = [row["detail"].get("template_name") for row in c.audit_actions(renewal_id, "send_refused")]
            # The channel is back; the provider retries the same event; the owner asks.
            retried = c.deliver_event(headers, raw)
            clock.advance(minutes=10)
            asked = c.say(renewal_id, "where is my policy?")
            after = c.facts(renewal_id)
            got_link = any("/api/policies/" in str(item["body"]) for item in asked)
            ok_money = (outcome["outcome"] == "applied" and during["paid_payments"] == 1 and during["policies"] == 1
                        and during["state"] == "issued" and "payment_received" in refused and "policy_issued" in refused
                        and after["policies"] == 1 and after["paid_payments"] == 1 and retried["outcome"] == "duplicate")
            ok_owner = after["receipts"] >= 1 and after["policy_messages"] >= 1 or got_link
            check.judge(
                ok_money and ok_owner,
                f"payment {outcome['outcome']}; during the outage state {during['state']}, policies {during['policies']}, "
                f"paid {during['paid_payments']}, refused sends {refused}; the retried event: {retried['outcome']}; "
                f"after the channel is back: receipts {after['receipts']}, policy messages {after['policy_messages']}, "
                f"owner asked and got a document link: {got_link}",
                f"facts during: {c.compact(during)}", f"facts after: {c.compact(after)}",
                f"reply to 'where is my policy?': {[str(item['body'].get('text', ''))[:100] for item in asked]}",
                finding="F-FAIL-2" if ok_money else None,
            )
            if ok_money and not ok_owner:
                check.observed += (" The money and the policy are safe (PASS on R-13), but the receipt and the policy "
                                   "document never reach the owner after the outage.")

    c.guarded(result, Check(
        "C3", "Channel down when the payment is confirmed: the payment stands, the policy is issued once, and the "
        "owner can still get the receipt and the document",
        "One renewal at payment_pending; the channel raises on every send.",
        "A signed paid event; then the channel comes back, the provider retries the event, the owner asks for the policy.",
        "paid once, one policy, state issued; the refused receipt and policy message audited; the retry is a "
        "duplicate; once the channel is back the owner gets the receipt and policy message, or the document link "
        "when they ask",
    ), payment)
    if result.by_id("C3").finding == "F-FAIL-2":
        result.findings.append(Finding(
            "F-FAIL-2", "medium",
            "A receipt or policy message the channel failed to send is never sent again; after the outage the owner "
            "has paid and has a policy but has no document in the chat",
            "Engine follow-up: keep refused payment_received / policy_issued sends owed and resend them when the "
            "channel takes messages again (or answer 'where is my policy' with the document link)",
            "In a sandbox: drive a renewal to payment_pending (scripts/drills/_common.py to_payment_pending), replace "
            "app.channel._channel with one that raises, deliver the signed paid event: state issued, send_refused for "
            "payment_received and policy_issued. Put the channel back and deliver the same event again: 'duplicate', "
            "nothing sent. `python scripts/drills/failures.py` check C3.",
            "app/engine/conversation.py (_announce_issue, _send_receipt, handle_payment_event)",
        ))

    def reply(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            conn.close()
            reminders.send_reminder(renewal_id, "operator")
            c.tap(renewal_id, "see_options", "View policy details")
            before = c.facts(renewal_id)
            with c.replaced(channel, "_channel", DownChannel()):
                answer = c.say(renewal_id, "what is zero depreciation cover?")
            after = c.facts(renewal_id)
            inbound = c.scalar("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'in'", renewal_id)
            refused = c.audit_actions(renewal_id, "send_refused")
            ok = answer == [] and after["messages_out"] == before["messages_out"] and inbound == 2 and refused
            check.judge(bool(ok), f"messages back {len(answer)}; stored inbound {inbound}; send_refused rows {len(refused)}; "
                                  f"state {after['state']}", f"refusal: {refused[-1]['detail'] if refused else None}")

    c.guarded(result, Check(
        "C4", "Channel down while the assistant answers: the owner's message is kept and the refusal audited",
        "One renewal at quotes_shown; the channel raises on every send.", "The owner types a question.",
        "no error; the inbound message is stored; the reply is refused and audited send_refused; nothing half-sent",
    ), reply)


def _v2_down(result: DrillResult) -> None:
    import app.v2 as v2
    from app.v2.client import V2Client, V2Unavailable
    from app.v2.transport_stub import ContractStub, FakeClock, InProcessTransport

    def mock_down(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            conn.close()
            journey = c.to_payment_pending(renewal_id)
            headers, raw = c.signed_event(journey["payment"])
            down = DownAdapter()
            with c.replaced(v2, "get_adapter", lambda: down):
                outcome = c.deliver_event(headers, raw)
            got = c.facts(renewal_id)
            failed = c.audit_actions(renewal_id, "v2_push_failed")
            ok = (outcome["outcome"] == "applied" and got["state"] == "issued" and got["policies"] == 1
                  and got["paid_payments"] == 1 and got["receipts"] == 1 and got["policy_messages"] == 1
                  and len(failed) >= 3)
            check.judge(ok, f"payment {outcome['outcome']}; state {got['state']}; policies {got['policies']}; receipts "
                            f"{got['receipts']}; policy messages {got['policy_messages']}; v2_push_failed rows "
                            f"{[(row['detail'].get('kind'), row['detail'].get('event')) for row in failed]}",
                        f"facts: {c.compact(got)}")

    c.guarded(result, Check(
        "V1", "v2.0 down when the payment is confirmed: payment, policy and owner messages are unaffected",
        "One renewal at payment_pending; the platform adapter raises on every push.", "A signed paid event.",
        "paid once, one policy, receipt and policy message sent; each failed push (paid, issued, renewed policy) "
        "audited v2_push_failed",
    ), mock_down)

    def no_person(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1, qualified=False)  # the dealer's person must come from v2.0
            conn.close()
            journey = c.to_payment_pending(renewal_id)
            headers, raw = c.signed_event(journey["payment"])
            with c.replaced(v2, "get_adapter", lambda: DownAdapter()):
                outcome = c.deliver_event(headers, raw)
            got = c.facts(renewal_id)
            handoffs = [row["detail"].get("reason") for row in c.audit_actions(renewal_id, "handoff_raised")]
            last = c.scalar("SELECT body FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id DESC LIMIT 1", renewal_id)
            rule_held = (outcome["outcome"] == "applied" and got["paid_payments"] == 1 and got["policies"] == 0
                         and any("could not be issued" in str(reason) for reason in handoffs))
            check.judge(
                rule_held and got["receipts"] == 1,
                f"payment {outcome['outcome']}, paid {got['paid_payments']}, policies {got['policies']}, state "
                f"{got['state']}; handoff reasons {handoffs}; receipts {got['receipts']}. The rule held (no qualified "
                "person, no policy; a person is brought in), but the owner, whose money has moved, is sent only the "
                "general hand-off line, with no receipt and no word that the payment was received.",
                f"last message to the owner: {last[:160]}", f"facts: {c.compact(got)}",
                finding="F-FAIL-3" if rule_held else None,
            )

    c.guarded(result, Check(
        "V1b", "v2.0 down and the record names no qualified person: no policy, the payment stands, the owner gets a receipt",
        "One renewal at payment_pending whose record has no qualified_person block (the dealer's person must be asked "
        "of v2.0, RR-68); the adapter is down.",
        "A signed paid event.",
        "the payment stands; no policy is issued (the rule: no qualified person, no policy); a person is brought in; "
        "the owner gets the receipt for the money (R-13, FR-61: the receipt is owed whatever else happens)",
    ), no_person)
    if result.by_id("V1b").finding == "F-FAIL-3":
        result.findings.append(Finding(
            "F-FAIL-3", "medium",
            "When the policy cannot be issued after a confirmed payment, the owner gets no receipt: only the general "
            "hand-off line",
            "Engine follow-up: send the payment_received receipt (guarded) on the 'paid but not issued' path of _on_paid "
            "and _issue_held_policy, before the hand-off",
            "In a sandbox: insert a renewal whose record has no qualified_person block, drive it to payment_pending, "
            "replace app.v2.get_adapter with an adapter that has no answer (or set a dealer code the mock does not know, "
            "e.g. DLR-999), deliver the signed paid event: payment paid, policy 0, handoff_raised 'payment confirmed but "
            "the policy could not be issued', and no payment_received message. `_on_paid` returns after "
            "`_needs_person_after_payment` without `_send_receipt`, although `_send_receipt` says the receipt is owed "
            "whatever else happens. `python scripts/drills/failures.py` check V1b.",
            "app/engine/conversation.py (_on_paid, the except branch; _issue_held_policy)",
        ))
        result.notes.append(
            "V1b also shows that the RR-19 V2Client has no qualified_person_for: with it as the adapter, a record that "
            "carries no qualified_person block is never issued (the contract says so: 'no, but no policy is issued "
            "without it'). That is the rule working, fail-closed; it is listed for the pilot wiring.")

    def client_retry(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            v2_id = conn.execute("SELECT v2_renewal_id FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0]
            conn.close()
            stub = ContractStub(items=[{"renewal_id": v2_id}])
            client = V2Client(InProcessTransport(stub), clock=FakeClock())
            with c.replaced(v2, "get_adapter", lambda: client):
                journey = c.to_payment_pending(renewal_id)
                before_keys = set(stub.stored())
                headers, raw = c.signed_event(journey["payment"])
                stub.fail_next(200, "unavailable")
                outcome = c.deliver_event(headers, raw)
                pending = c.scalar("SELECT COUNT(*) FROM v2_outbox WHERE renewal_id = ? AND ack IS NULL", renewal_id)
                failed = c.audit_actions(renewal_id, "v2_push_failed")
                stub.take_failure()
                while stub.take_failure() is not None:
                    pass  # v2.0 is back
                conn = c.connect()
                try:
                    from app import db

                    with db.transaction(conn):
                        first = client.retry_pending(conn)
                    with db.transaction(conn):
                        second = client.retry_pending(conn)
                    left = conn.execute("SELECT COUNT(*) FROM v2_outbox WHERE ack IS NULL").fetchone()[0]
                finally:
                    conn.close()
            new_keys = set(stub.stored()) - before_keys
            counts = {key: stub.stored_count(key) for key in new_keys}
            got = c.facts(renewal_id)
            ok = (outcome["outcome"] == "applied" and got["policies"] == 1 and pending >= 3 and len(failed) >= 3
                  and len(first) == pending and all(ack.accepted for _, ack in first) and second == [] and left == 0
                  and counts and all(n == 1 for n in counts.values()))
            check.judge(ok, f"payment {outcome['outcome']}, policies {got['policies']}; while down: {pending} outbox rows "
                            f"pending, {len(failed)} v2_push_failed rows; retry_pending sent {len(first)} "
                            f"(accepted {[a.accepted for _, a in first]}); a second retry_pending sent {len(second)}; "
                            f"stored at v2.0 once each: {sorted(counts.values())}",
                        f"kinds pending: {[row['detail'].get('kind') for row in failed]}")

    c.guarded(result, Check(
        "V2", "v2.0 down with the real RR-19 client: pushes wait in the outbox and go once when v2.0 is back",
        "The RR-19 V2Client over the in-process contract stub (fake clock, no sleeping), standing in for "
        "get_adapter(); one renewal at payment_pending.",
        "The stub fails every call; a signed paid event; then the stub recovers and retry_pending() runs twice.",
        "payment and policy unaffected; the paid/issued/renewed-policy pushes stay pending (ack NULL) with a "
        "v2_push_failed row each; the first retry delivers each once, the second sends nothing; v2.0 stores each key once",
    ), client_retry)

    def lost_ack(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            v2_id = conn.execute("SELECT v2_renewal_id FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0]
            conn.close()
            stub = ContractStub(items=[{"renewal_id": v2_id}])
            clock_ = FakeClock()
            client = V2Client(InProcessTransport(stub), clock=clock_)
            with c.replaced(v2, "get_adapter", lambda: client):
                journey = c.to_payment_pending(renewal_id)
                before = set(stub.stored())
                headers, raw = c.signed_event(journey["payment"])
                stub.fail_next(1, "lose_ack")  # the first push is stored by v2.0 but the answer is lost
                outcome = c.deliver_event(headers, raw)
            new = set(stub.stored()) - before
            counts = sorted(stub.stored_count(key) for key in new)
            pushed = c.audit_actions(renewal_id, "v2_status_pushed", "v2_policy_pushed")
            duplicates = [row for row in pushed if row["detail"].get("duplicate")]
            ok = outcome["outcome"] == "applied" and counts and all(n == 1 for n in counts) and len(duplicates) == 1
            check.judge(ok, f"stored at v2.0 per key: {counts}; pushes audited {len(pushed)}, of which marked duplicate "
                            f"{len(duplicates)}; client waits {clock_.sleeps}",
                        f"duplicate row: {duplicates[0]['detail'] if duplicates else None}")

    c.guarded(result, Check(
        "V3", "v2.0 stores a push but the answer is lost: the retry is recognised, nothing is stored twice",
        "As V2; the stub's first push answer is lost after it stored the push.", "A signed paid event.",
        "every key stored once at v2.0; the retried push comes back DUPLICATE and is audited once, marked duplicate",
    ), lost_ack)

    def fetch_down(check: Check) -> None:
        from app.v2 import importer

        with c.sandbox(ENV):
            conn = c.connect()
            c.insert_renewal(conn, 1)
            before = conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
            stub = ContractStub(items=[c.synthetic_record(2)])
            stub.fail_next(50, "timeout")
            fake = FakeClock()
            client = V2Client(InProcessTransport(stub), clock=fake)
            raised = None
            try:
                from app import db

                with db.transaction(conn):
                    importer.import_due(conn, adapter=client)
            except V2Unavailable as error:
                raised = f"V2Unavailable after {error.attempts} attempts"
            except Exception as error:  # reported as observed
                raised = f"{type(error).__name__}: {error}"
            after = conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
            conn.close()
            ok = raised is not None and raised.startswith("V2Unavailable") and after == before
            check.judge(ok, f"import raised {raised}; renewals before {before}, after {after}; waited {fake.sleeps} "
                            f"(fake clock, total {sum(fake.sleeps):.0f} s)", f"fetch calls: {stub.fetch_calls}")

    c.guarded(result, Check(
        "V4", "v2.0 down for the renewals-due feed: the import stops cleanly and the book is untouched",
        "A book of one renewal; the RR-19 client over a stub that times out on every fetch.",
        "importer.import_due(conn, adapter=client)",
        "V2Unavailable after the retry budget (backoff on the fake clock); no renewal added or changed",
    ), fetch_down)

    def mock_fetch_down(check: Check) -> None:
        from app.v2 import importer

        with c.sandbox(ENV):
            conn = c.connect()
            c.insert_renewal(conn, 1)
            raised = None
            try:
                from app import db

                with db.transaction(conn):
                    importer.import_due(conn, adapter=DownAdapter())
            except Exception as error:
                raised = type(error).__name__
            after = conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
            conn.close()
            check.judge(raised is not None and after == 1, f"import raised {raised}; renewals after {after}")

    c.guarded(result, Check(
        "V5", "Platform unreachable during an import (any adapter): nothing half-imported",
        "A book of one renewal; an adapter whose fetch raises ConnectionError.", "importer.import_due",
        "the error reaches the caller; the transaction is rolled back; the book still holds one renewal",
    ), mock_fetch_down)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true")
    args = parser.parse_args(argv)
    result = run(fast=args.fast)
    print(c.render_drill(result))
    print(c.outcome_line(result))
    return c.exit_code(result)  # 0 when every FAIL is a listed defect; 1 for a drill error


if __name__ == "__main__":
    raise SystemExit(main())
