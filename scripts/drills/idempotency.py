"""Drill 3 (RR-27): duplicate and out-of-order payment and channel events (idempotency).

Payment events are built and signed the way the simulated provider builds them (``build_event``), or,
where a check needs a retried event that keeps its first ``occurred_at``, signed by hand in the same
format (``X-Demo-Timestamp`` and an HMAC over ``"<timestamp>." + body``, with the drill's throwaway
secret). Every event goes through the product's one callback path (``app.api.pay.process_callback``).
Concurrent deliveries run in threads, each with its own event loop and database connection, as two
web workers (or two processes) would.

Channel events are the owner's taps and messages through ``handle_inbound``, repeated or out of turn.

    python scripts/drills/idempotency.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402
from _common import Check, DrillResult, Finding  # noqa: E402

ENV = {"RENEWALS_PORT": "4650"}


def crafted_event(payment: dict[str, Any], outcome: str, provider_ref: str, occurred_at: str) -> tuple[dict[str, str], bytes]:
    """A signed event in the provider's format, with a chosen reference and ``occurred_at``; signed now."""
    from app import clock
    from app.payments.provider import SIGNATURE_HEADER, TIMESTAMP_HEADER
    from app.security import hmac_sign

    body = {"event_id": provider_ref, "payment_id": int(payment["id"]), "provider_ref": provider_ref, "status": outcome,
            "amount": int(payment["amount"]), "occurred_at": occurred_at, "method": "simulated"}
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    timestamp = str(int(clock.now().timestamp()))
    signature = hmac_sign(timestamp.encode("ascii") + b"." + raw)
    return {TIMESTAMP_HEADER: timestamp, SIGNATURE_HEADER: signature, "Content-Type": "application/json"}, raw


def in_threads(jobs: list[tuple[dict[str, str], bytes]]) -> list[dict[str, Any]]:
    """Deliver each event from its own thread, all released at the same instant."""
    barrier = threading.Barrier(len(jobs))
    out: list[Any] = [None] * len(jobs)

    def worker(index: int, headers: dict[str, str], raw: bytes) -> None:
        barrier.wait()
        try:
            out[index] = c.deliver_event(headers, raw)
        except Exception as error:  # reported as observed
            out[index] = {"outcome": f"error {type(error).__name__}: {error}"}

    threads = [threading.Thread(target=worker, args=(index, *job)) for index, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return out


def _paid_once(got: dict[str, Any]) -> bool:
    return (got["state"] == "issued" and got["paid_payments"] == 1 and got["policies"] == 1
            and got["payment_confirmed"] == 1 and got["policy_issued"] == 1 and got["receipts"] == 1
            and got["policy_messages"] == 1 and got["renewed_policy_pushes"] == 1)


def _one_pending() -> tuple[int, dict[str, Any]]:
    conn = c.connect()
    renewal_id = c.insert_renewal(conn, 1)
    conn.close()
    return renewal_id, c.to_payment_pending(renewal_id)


def run(fast: bool = False) -> DrillResult:
    from app import clock

    result = DrillResult("idempotency", "Drill 3: duplicate and out-of-order payment and channel events",
                         "fast" if fast else "full")
    started = time.perf_counter()
    setup = "One synthetic renewal driven through the real engine to payment_pending (simulated provider)."
    once = ("paid once, one policy, one payment_confirmed and policy_issued row, one receipt, one policy message, "
            "one renewed-policy push")

    def replay(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            headers, raw = c.signed_event(journey["payment"])
            outcomes = [c.deliver_event(headers, raw)["outcome"] for _ in range(3)]
            got = c.facts(renewal_id)
            check.judge(outcomes == ["applied", "duplicate", "duplicate"] and _paid_once(got),
                        f"outcomes {outcomes}; {c.compact(got)}")

    c.guarded(result, Check("I1", "The same paid event three times", setup,
                            "deliver one signed paid event three times in a row",
                            f"applied, duplicate, duplicate; {once}"), replay)

    def replay_at_once(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            headers, raw = c.signed_event(journey["payment"])
            outcomes = sorted(r["outcome"] for r in in_threads([(headers, raw)] * 4))
            got = c.facts(renewal_id)
            check.judge(outcomes == ["applied", "duplicate", "duplicate", "duplicate"] and _paid_once(got),
                        f"outcomes {outcomes}; {c.compact(got)}")

    c.guarded(result, Check("I2", "The same paid event four times at the same instant", setup,
                            "four threads deliver the same signed event at once (each its own loop and connection)",
                            f"one applied, three duplicate; {once}"), replay_at_once)

    def two_refs(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            first = c.signed_event(journey["payment"])
            second = c.signed_event(journey["payment"])  # a new reference: a second charge for the same payment
            outcomes = sorted(r["outcome"] for r in in_threads([first, second]))
            got = c.facts(renewal_id)
            rejected = [row["detail"].get("reason") for row in c.audit_actions(renewal_id, "payment_event_rejected")]
            check.judge(outcomes == ["applied", "rejected"] and rejected == ["already_paid"] and _paid_once(got),
                        f"outcomes {outcomes}; rejection reasons {rejected}; {c.compact(got)}")

    c.guarded(result, Check("I3", "Two different paid events for one payment, at the same instant", setup,
                            "two threads deliver paid events with different provider references for the same payment",
                            f"one applied, one rejected 'already_paid' and audited; {once}"), two_refs)

    def paid_then_late_failed(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            payment = journey["payment"]
            earlier = clock.iso()
            clock.advance(seconds=20)
            paid = c.signed_event(payment, "paid")
            outcome_paid = c.deliver_event(*paid)["outcome"]
            late_failed = crafted_event(payment, "failed", "DEMO-PAY-0AF001", earlier)  # an earlier attempt's event
            outcome_failed = c.deliver_event(*late_failed)
            got = c.facts(renewal_id)
            check.judge(outcome_paid == "applied" and outcome_failed["outcome"] == "rejected"
                        and outcome_failed["reason"] == "already_paid" and got["failure_messages"] == 0 and _paid_once(got),
                        f"paid {outcome_paid}; late failed {outcome_failed['outcome']} ({outcome_failed['reason']}); "
                        f"failure messages {got['failure_messages']}; {c.compact(got)}")

    c.guarded(result, Check("I4", "Out of order: a failed event for an earlier attempt arrives after the paid one", setup,
                            "deliver paid (ref B), then failed (ref A, occurred 20 s earlier)",
                            "the late failure is rejected 'already_paid'; no 'payment failed' message; " + once),
              paid_then_late_failed)

    def failed_then_paid(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            payment = journey["payment"]
            failed = c.signed_event(payment, "failed")
            first = c.deliver_event(*failed)["outcome"]
            again = c.deliver_event(*failed)["outcome"]
            clock.advance(seconds=30)
            paid = c.signed_event(payment, "paid")
            then = c.deliver_event(*paid)["outcome"]
            replayed_failure = c.deliver_event(*failed)
            got = c.facts(renewal_id)
            check.judge([first, again, then] == ["applied", "duplicate", "applied"]
                        and replayed_failure["outcome"] in ("duplicate", "rejected")
                        and got["failure_messages"] == 1 and _paid_once(got),
                        f"failed {first}, failed again {again}, paid {then}, old failure replayed "
                        f"{replayed_failure['outcome']}; failure messages {got['failure_messages']}; {c.compact(got)}")

    c.guarded(result, Check("I5", "A failed attempt, its replay, then the paid one, then the old failure again", setup,
                            "deliver failed (A) twice, paid (B), then failed (A) once more",
                            "one 'payment failed' message; the replays change nothing; " + once), failed_then_paid)

    def stale(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            event = c.signed_event(journey["payment"])
            clock.advance(minutes=6)
            outcome = c.deliver_event(*event)
            got = c.facts(renewal_id)
            rejected = [row["detail"] for row in c.audit_actions(renewal_id, "payment_event_rejected")]
            check.judge(outcome["outcome"] == "rejected" and outcome["reason"] == "stale_timestamp"
                        and got["paid_payments"] == 0 and rejected,
                        f"{outcome['outcome']} ({outcome['reason']}); paid {got['paid_payments']}; audited {rejected}")

    c.guarded(result, Check("I6", "A captured event replayed six minutes later", setup,
                            "deliver a signed event 6 minutes after it was signed (the limit is 5)",
                            "rejected 'stale_timestamp', audited; nothing paid"), stale)

    def late_retry(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            payment = journey["payment"]
            occurred = clock.iso()  # paid now, inside the price hold
            clock.advance(hours=2)  # the provider's first deliveries failed; it retries, re-signed
            outcome = c.deliver_event(*crafted_event(payment, "paid", "DEMO-PAY-0AF002", occurred))
            got = c.facts(renewal_id)
            check.judge(outcome["outcome"] == "applied" and _paid_once(got),
                        f"{outcome['outcome']}; {c.compact(got)}")

    c.guarded(result, Check("I7", "A paid event retried two hours later, re-signed, with its first occurred_at", setup,
                            "deliver a freshly signed event whose occurred_at is two hours ago (inside the hold)",
                            "applied; " + once), late_retry)

    def after_hold(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            payment = journey["payment"]
            ends = payment["link_expires_at"]
            clock.set_fixed(c.clock.parse(ends) + c.timedelta_minutes(30))
            outcome = c.deliver_event(*crafted_event(payment, "paid", "DEMO-PAY-0AF003", clock.iso()))
            got = c.facts(renewal_id)
            handoffs = [row["detail"].get("reason") for row in c.audit_actions(renewal_id, "handoff_raised")]
            ok = got["paid_payments"] == 1 and got["policies"] == 0 and bool(handoffs)
            check.judge(ok, f"{outcome['outcome']}; state {got['state']}, paid {got['paid_payments']}, policies "
                            f"{got['policies']}, handoffs {handoffs}. The event's occurred_at is 30 minutes after the "
                            "price hold ended; the pay page refuses such a payment (410), but the callback path applies "
                            "it and issues the policy at the expired price.",
                        f"link_expires_at {ends}", finding="F-IDEM-1")

    c.guarded(result, Check("I8", "A paid event whose occurred_at is after the price hold ended", setup,
                            "deliver a signed paid event with occurred_at 30 minutes after link_expires_at",
                            "the money is recorded (it moved), but no policy is issued at a price no longer held "
                            "(FR-14); a person is brought in"), after_hold)
    if result.by_id("I8").status == c.FAIL:
        result.findings.append(Finding(
            "F-IDEM-1", "low",
            "A signed paid event that happened after the price hold ended is applied and the policy is issued at the "
            "expired price; FR-14 is enforced only on the pay page",
            "Payments follow-up: on a paid event whose occurred_at is after link_expires_at (or the quote set's "
            "valid_until), record the payment but hold the issue for a person",
            "In a sandbox drive a renewal to payment_pending, move the clock 30 minutes past payments.link_expires_at, "
            "and deliver a signed paid event with occurred_at = now (scripts/drills/idempotency.py crafted_event): "
            "applied, state issued. `apply_event` and `_on_paid` never compare occurred_at with the hold. Low: the "
            "simulated provider's page refuses such payments, and in the pilot v2.0 owns the link; it is defence in "
            "depth against a provider that takes a payment late. `python scripts/drills/idempotency.py` check I8.",
            "app/payments/service.py (apply_event), app/engine/conversation.py (_on_paid)",
        ))

    def double_click(check: Check) -> None:
        from urllib.parse import urlparse

        from fastapi.testclient import TestClient

        from app.main import create_app

        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            path = urlparse(journey["link"]).path + "/submit"
            with TestClient(create_app(seed_on_start=False), base_url="http://127.0.0.1", follow_redirects=False) as client:
                barrier = threading.Barrier(2)
                pages: list[Any] = [None, None]

                def press(index: int) -> None:
                    barrier.wait()
                    pages[index] = client.post(path, data={"outcome": "paid"})

                threads = [threading.Thread(target=press, args=(index,)) for index in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                third = client.post(path, data={"outcome": "paid"})
            got = c.facts(renewal_id)
            statuses = [page.status_code for page in pages] + [third.status_code]
            headings = [("Payment received" if "<h1>Payment received</h1>" in page.text else
                         "Already paid" if "<h1>Already paid</h1>" in page.text else "other") for page in pages + [third]]
            said_paid = "other" not in headings
            check.judge(statuses == [200, 200, 200] and said_paid and _paid_once(got),
                        f"HTTP {statuses}; pages {headings}; {c.compact(got)}")

    c.guarded(result, Check("I9", "A double click on Pay, then a third press", setup,
                            "two POST /pay/<token>/submit at the same instant, then one more (TestClient)",
                            "every page answers 200 with 'Payment received' or 'Already paid'; " + once), double_click)

    # ---------------------------------------------------------------- channel events

    def taps_twice(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            conn.close()
            from app.engine import reminders

            reminders.send_reminder(renewal_id, "operator")
            first = c.choose_ids(c.tap(renewal_id, "see_options", "View policy details"))
            second = c.choose_ids(c.tap(renewal_id, "see_options", "View policy details"))
            c.tap(renewal_id, first[0], "Choose", kind="list")
            c.tap(renewal_id, second[0], "Choose", kind="list")
            links = [c.tap(renewal_id, "confirm_pay", "Confirm and pay") for _ in range(3)]
            got = c.facts(renewal_id)
            link_urls = {item["body"]["link_url"] for answer in links for item in answer if item["kind"] == "link_button"}
            conn = c.connect()
            payment_ids = [r[0] for r in conn.execute("SELECT id FROM payments WHERE renewal_id = ?", (renewal_id,))]
            conn.close()
            check.judge(got["payments"] == 1 and got["state"] == "payment_pending" and len(payment_ids) == 1,
                        f"payments {got['payments']}; distinct links handed out {len(link_urls)}; state {got['state']}",
                        f"first and second lists share rows: {first == second}")

    c.guarded(result, Check("I10", "Taps repeated: View policy details twice, Choose twice, Confirm and pay three times",
                            "One renewal after its first reminder.",
                            "the owner taps each button again, as a slow phone or an impatient owner would",
                            "one payment row; state payment_pending; every Confirm and pay hands out the same open link"),
              taps_twice)

    def stale_taps(check: Check) -> None:
        with c.sandbox(ENV):
            renewal_id, journey = _one_pending()
            answers = [
                c.tap(renewal_id, journey["choose_rows"][1], "Choose", kind="list"),  # a row of the old list
                c.tap(renewal_id, "see_options", "View policy details"),  # a button of the first reminder
            ]
            headers, raw = c.signed_event(journey["payment"])
            c.deliver_event(headers, raw)
            answers.append(c.tap(renewal_id, "confirm_pay", "Confirm and pay"))  # after the policy is issued
            answers.append(c.tap(renewal_id, journey["choose_rows"][0], "Choose", kind="list"))
            got = c.facts(renewal_id)
            kinds = [[item["kind"] for item in answer] for answer in answers]
            check.judge(_paid_once(got) and got["payments"] == 1,
                        f"answers {kinds}; {c.compact(got)}",
                        *(str(item["body"].get("text", ""))[:90] for answer in answers for item in answer[:1]))

    c.guarded(result, Check("I11", "Out-of-turn taps: an old price row, an old reminder button, Pay after the policy",
                            setup, "tap a row of the first price list, the first reminder's button; pay; then tap "
                            "Confirm and pay and an old row again",
                            "no second payment, no second policy; each tap gets a plain answer"), stale_taps)

    def stop_twice(check: Check) -> None:
        with c.sandbox(ENV):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            conn.close()
            from app.engine import reminders

            reminders.send_reminder(renewal_id, "operator")
            first = c.say(renewal_id, "STOP")
            second = c.say(renewal_id, "STOP")
            third = c.say(renewal_id, "stop")
            confirmations = [row for row in c.audit_actions(renewal_id, "message_out")
                             if row["detail"].get("purpose") == "opt_out_confirmation"]
            opted = c.audit_actions(renewal_id, "opted_out")
            refused = reminders.send_reminder(renewal_id, "operator")
            check.judge(len(confirmations) == 1 and len(opted) == 1 and not refused.sent,
                        f"replies {[len(first), len(second), len(third)]}; opt-out confirmations {len(confirmations)}; "
                        f"opted_out rows {len(opted)}; a reminder afterwards sent={refused.sent} ({refused.reason})")

    c.guarded(result, Check("I12", "STOP sent three times", "One renewal after its first reminder.",
                            "the owner sends STOP, STOP, stop",
                            "one opt-out, one confirmation; the repeats get the fixed 'messages are stopped' line at "
                            "most; no reminder afterwards"), stop_twice)

    _cloud_channel(result)
    result.seconds = time.perf_counter() - started
    return result


# --------------------------------------------------------------------------
# The WhatsApp Cloud channel (RR-18): webhook redelivery and status events out of order
# --------------------------------------------------------------------------

APP_SECRET = "drill-app-secret-placeholder"  # throwaway values, set only for the length of a check
CLOUD_TOKEN = "drill-token-placeholder"


def _webhook(value: dict[str, Any]) -> bytes:
    """A Cloud API webhook body in the shape of the recorded fixtures (tests/fixtures/whatsapp_cloud)."""
    return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "000000000000002", "changes": [
        {"field": "messages", "value": {"messaging_product": "whatsapp",
                                        "metadata": {"display_phone_number": "910000000199",
                                                     "phone_number_id": "000000000000001"}, **value}}]}]},
                      separators=(",", ":")).encode("utf-8")


def _signed(body: bytes) -> dict[str, str]:
    import hashlib
    import hmac

    return {"X-Hub-Signature-256": "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()}


def _deliver_webhook(body: bytes) -> tuple[Any, list[list[dict[str, Any]]]]:
    """``process_webhook`` (RR-18), then each new owner message to the engine, as a webhook route would do."""
    from app.channel import whatsapp_cloud as wc
    from app.engine.conversation import handle_inbound

    conn = c.connect()
    try:
        outcome = wc.process_webhook(conn, _signed(body), body)
    finally:
        conn.close()
    answers = [c.run(handle_inbound(event.renewal_id, event.message)) for event in outcome.inbound if event.message]
    return outcome, answers


def timedelta_hours(hours: float) -> Any:
    from datetime import timedelta

    return timedelta(hours=hours)


def _cloud_channel(result: DrillResult) -> None:
    from app import clock

    env = {**ENV, "RENEWALS_WA_APP_SECRET": APP_SECRET}

    def redelivery(check: Check) -> None:
        with c.sandbox(env):
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1)
            number = conn.execute("SELECT mobile FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0].lstrip("+")
            conn.close()
            from app.engine import reminders

            reminders.send_reminder(renewal_id, "operator")
            at = str(int(clock.now().timestamp()))
            text = _webhook({"contacts": [{"profile": {"name": "Drill Owner"}, "wa_id": number}],
                             "messages": [{"from": number, "id": "wamid.DRILL-IN-000001", "timestamp": at,
                                           "type": "text", "text": {"body": "what is zero depreciation cover?"}}]})
            tap = _webhook({"messages": [{"from": number, "id": "wamid.DRILL-IN-000002", "timestamp": at,
                                          "type": "button", "button": {"payload": "see_options",
                                                                       "text": "View policy details"}}]})
            first, first_answers = _deliver_webhook(text)
            again, again_answers = _deliver_webhook(text)
            tapped, _ = _deliver_webhook(tap)
            late, late_answers = _deliver_webhook(text)  # out of order: the old message comes back after the tap
            conn = c.connect()
            try:
                inbound = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'in'",
                                       (renewal_id,)).fetchone()[0]
            finally:
                conn.close()
            ok = (len(first.inbound) == 1 and bool(first_answers and first_answers[0])
                  and not again.inbound and again.duplicates == 1 and not again_answers
                  and len(tapped.inbound) == 1 and not late.inbound and late.duplicates == 1 and inbound == 2)
            check.judge(ok, f"first delivery: {len(first.inbound)} new, {len(first_answers[0]) if first_answers else 0} "
                            f"replies; again: {len(again.inbound)} new, {again.duplicates} duplicate; the tap: "
                            f"{len(tapped.inbound)} new; the first message once more after the tap: {len(late.inbound)} "
                            f"new, {late.duplicates} duplicate; owner messages stored {inbound}")

    c.guarded(result, Check(
        "I13", "The Cloud API webhook delivers the same owner message again, also after a later one",
        "One renewal after its first reminder; RR-18's webhook handling (app.channel.whatsapp_cloud.process_webhook) "
        "with a throwaway app secret; each new message handed to the engine as a webhook route would.",
        "deliver a signed text message, the same delivery again, a button tap, then the first delivery once more",
        "each channel message id reaches the engine once: two owner messages stored, one answer each; the "
        "redeliveries are counted as duplicates and answered nothing",
    ), redelivery)

    def statuses(check: Check) -> None:
        from app import db
        from app.channel import whatsapp_cloud as wc
        from app.channel.mock_cloud_server import MockCloudServer
        from app.models import OutboundMessage

        port = c.free_drill_port()
        with c.sandbox(env), MockCloudServer(port=port, expected_token=CLOUD_TOKEN) as server:
            os.environ.update({wc.TOKEN_ENV: CLOUD_TOKEN, wc.PHONE_NUMBER_ID_ENV: "000000000000001",
                               wc.BUSINESS_ACCOUNT_ID_ENV: "000000000000002", wc.API_BASE_ENV: server.base_url,
                               wc.API_VERSION_ENV: "vTEST", wc.TIMEOUT_ENV: "2",
                               "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
            conn = c.connect()
            renewal_id = c.insert_renewal(conn, 1, window_expires_at=clock.iso(clock.now() + timedelta_hours(5)))
            number = conn.execute("SELECT mobile FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0].lstrip("+")
            with db.transaction(conn):
                message_id = wc.WhatsAppCloudChannel().send(conn, renewal_id, OutboundMessage(text="Hello"))
            wamid = conn.execute("SELECT wamid FROM wa_cloud_outbound WHERE message_id = ?", (message_id,)).fetchone()[0]
            conn.close()
            base = int(clock.now().timestamp())

            def status(name: str, offset: int) -> bytes:
                return _webhook({"statuses": [{"id": wamid, "status": name, "timestamp": str(base + offset),
                                               "recipient_id": number, "biz_opaque_callback_data": f"msg:{message_id}"}]})

            seen = []
            for name, offset in (("delivered", 20), ("sent", 10), ("read", 30), ("read", 30), ("delivered", 20)):
                outcome, _ = _deliver_webhook(status(name, offset))
                conn = c.connect()
                current = conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()[0]
                conn.close()
                seen.append((name, outcome.statuses, outcome.duplicates, current))
            final = seen[-1][3]
            ok = [row[3] for row in seen] == ["delivered", "delivered", "read", "read", "read"] and seen[3][2] == 1
            check.judge(ok, f"(event, new, duplicate, message status after): {seen}; final {final}; mock port {port}")

    c.guarded(result, Check(
        "I14", "Cloud API delivery statuses out of order and repeated",
        "One session message sent through RR-18's WhatsAppCloudChannel to the Cloud mock server "
        "(app.channel.mock_cloud_server) on 127.0.0.1:4650-4699; throwaway token and app secret.",
        "status webhooks: delivered, then a late sent, read, read again, then a late delivered",
        "the message status only moves forward (delivered, delivered, read, read, read); the repeated read is a duplicate",
    ), statuses)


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
