"""The taps of the main journey (PRD 4.4 and 4.5): fixed cards, built in code, with no model call.

Each handler takes ``(conn, renewal_id, tap_id)``, runs inside the engine's transaction and
answers through ``app.engine.send``. The journey moves only through
``app.engine.state.transition``, so a tap that is not allowed at this step changes nothing.

``show_options`` is also what the engine runs when the assistant asks for the standard price
card (rule R-1): the same code, with the assistant as the actor.

When a price hold has ended (FR-14), a choose or confirm tap on it gets the fixed line, and View
policy details, Compare, See all and the assistant's card request re-price through
``app.engine.reprice`` into a new quote set. Every expiry check here uses ``store.hold_ended``.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app import audit, clock, db
from app.engine import cards, cards_reprice, conversation, registry, reprice, state
from app.engine import send as outbound
from app.engine.registry import on_tap
from app.models import Quote, QuoteSet, parse_quote_id
from app.policy import checks as preissue  # RR-73 pre-issue checks, behind RENEWALS_PREISSUE_CHECKS (default off)
from app.quotes import catalog, compare, rules, store

REASON_LAPSED = "lapsed policy"
REASON_WRONG = "the owner says something is wrong with the record"
SHORTLIST_ROWS_MAX = 5  # the four of the fixed rule, plus one insurer the owner named


def _renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any]:
    renewal = outbound.get_renewal(conn, renewal_id)
    if renewal is None:
        raise LookupError(f"There is no renewal {renewal_id}.")
    return renewal


def _optional_rows() -> list[str]:
    """The later-path rows (Help me choose, Change cover) that have a handler in this build."""
    return [tap_id for tap_id in cards.OPTIONAL_ROW_IDS if registry.is_registered(tap_id)]


def _expired(quote_set: QuoteSet) -> bool:
    return store.hold_ended(quote_set.valid_until)


def _own_quote(conn: sqlite3.Connection, renewal_id: int, quote_id: str | None) -> tuple[Quote, QuoteSet] | None:
    """A stored quote of this renewal with its quote set, or None (also for another renewal's quote)."""
    parsed = parse_quote_id(quote_id or "")
    if parsed is None:
        return None
    quote_set = store.get_quote_set(conn, parsed[0])
    if quote_set is None or quote_set.renewal_id != renewal_id:
        return None
    quote = next((item for item in quote_set.quotes if item.quote_id == quote_id), None)
    return (quote, quote_set) if quote is not None else None


def _open_payment(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM payments WHERE renewal_id = ? AND status != 'paid' ORDER BY id DESC LIMIT 1", (renewal_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def _link_expired(payment: dict[str, Any]) -> bool:
    """Has the payment link run out (it lives as long as the price hold)?"""
    return store.hold_ended(payment["link_expires_at"])


def _expired_link_card(payment: dict[str, Any], lang: str) -> list[Any]:
    """The card for a payment link that ran out with its hold: View policy details when the engine can
    re-price from an open payment (``reprice.restart_after_payment_allowed``), else a person (PRD 4.9)."""
    name = catalog.insurer_name(payment["insurer_code"])
    if reprice.restart_after_payment_allowed():
        return cards_reprice.payment_link_expired_restart(payment["amount"], name, lang)
    return cards.payment_link_expired(payment["amount"], name, lang)


def _was_offered(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> bool:
    """Was this Choose row on a list the engine sent in this conversation?

    A quote can be stored without ever being offered: the assistant's tools store the
    third-party prices they read, for information only. Such a quote cannot be chosen.
    """
    rows = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND direction = 'out' AND kind = 'list' ORDER BY id DESC",
        (renewal_id,),
    ).fetchall()
    return any(item.get("id") == tap_id for row in rows for item in db.from_json(row["body"], {}).get("rows", []))


def _policy_number(conn: sqlite3.Connection, renewal_id: int) -> str | None:
    row = conn.execute("SELECT policy_number FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone()
    return row["policy_number"] if row is not None else None


def _not_available(conn: sqlite3.Connection, renewal: dict[str, Any]) -> None:
    """The answer to a tap that cannot do anything at this step. Nothing changes."""
    lang = cards.language_of(renewal)
    current = renewal["state"]
    if current == "payment_pending":
        payment = _open_payment(conn, renewal["id"])
        if payment is not None:
            name = catalog.insurer_name(payment["insurer_code"])
            if _link_expired(payment):  # never say a dead link is open
                outbound.send_all(conn, renewal["id"], _expired_link_card(payment, lang))
            else:
                outbound.send_all(conn, renewal["id"], cards.payment_open(payment["amount"], name, lang))
            return
    if current in ("paid", "issued"):
        outbound.send_all(conn, renewal["id"], cards.already_issued(_policy_number(conn, renewal["id"]), lang))
    elif current == "closed":
        outbound.send(conn, renewal["id"], cards.closed_line(lang))
    else:
        outbound.send(conn, renewal["id"], cards.unknown_option(lang))


def show_current_step(conn: sqlite3.Connection, renewal_id: int, *, via: str) -> None:
    """The card of the owner's step, sent again for typed text (RR-119): the summary of the chosen insurer,
    or the standard price card. Changes no state and chooses nothing."""
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] == "insurer_chosen":
        found = _own_quote(conn, renewal_id, renewal["chosen_quote_id"])
        if found is not None and not _expired(found[1]):
            quote, quote_set = found
            outbound.send_all(conn, renewal_id, cards.summary_card(renewal, quote, quote_set, cards.language_of(renewal)))
            return
    show_options(conn, renewal_id, via=via, actor="owner")


def not_available(conn: sqlite3.Connection, renewal: dict[str, Any]) -> None:
    """The fixed answer to a tap that may not act at this step (the engine's refusal of a tap, RR-102)."""
    _not_available(conn, renewal)


def _link_has_run_out(conn: sqlite3.Connection, renewal: dict[str, Any]) -> bool:
    """While a payment is open and its link has run out with the price hold, every tap gets the one fixed
    card (PRD 4.9): the prices on the old cards are no longer held. True when that card was sent."""
    if renewal["state"] != "payment_pending":
        return False
    payment = _open_payment(conn, renewal["id"])
    if payment is None or not _link_expired(payment):
        return False
    _not_available(conn, renewal)
    return True


def _hand_off_if_lapsed(conn: sqlite3.Connection, renewal: dict[str, Any]) -> bool:
    """A lapsed policy normally gets a person, never a price (PRD 4.9).

    RR-169 rescue: while the No Claim Bonus can still be kept, offer the break-in
    self-inspection link when needed (RR-73), otherwise allow prices and the payment
    link so the owner can renew. Past the NCB window, hand off as before.
    """
    from app.quotes import ncb_rescue

    record = db.from_json(renewal["record"], {})
    if not rules.is_lapsed(record):
        return False
    lang = cards.language_of(renewal)
    if ncb_rescue.still_keepable(record):
        # Break-in self-inspection first when the lapse is past the threshold.
        if preissue.lapsed_handoff(conn, renewal, lang):
            return True
        return False  # rescue path: prices and one-tap pay link are allowed
    if preissue.lapsed_handoff(conn, renewal, lang):
        return True
    conversation.raise_handoff(conn, renewal["id"], REASON_LAPSED, message=cards.lapsed_handoff(renewal, lang))
    return True


def _last_shown(conn: sqlite3.Connection, renewal_id: int) -> tuple[QuoteSet, list[Quote]] | None:
    """The quote set and the insurers of the most recent prices card, read from its Choose rows."""
    rows = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND direction = 'out' AND kind = 'list' ORDER BY id DESC LIMIT 20",
        (renewal_id,),
    ).fetchall()
    for row in rows:
        ids = [
            item.get("id", "")[len("choose:"):]
            for item in db.from_json(row["body"], {}).get("rows", [])
            if str(item.get("id", "")).startswith("choose:")
        ]
        if not ids:
            continue
        first = _own_quote(conn, renewal_id, ids[0])
        if first is None or _expired(first[1]):
            return None
        quote_set = first[1]
        by_id = {quote.quote_id: quote for quote in quote_set.quotes}
        shown = [by_id[quote_id] for quote_id in ids if quote_id in by_id]
        if len(shown) > SHORTLIST_ROWS_MAX:  # that was the all-insurers card: fall back to the fixed rule
            current = rules.as_record(db.from_json(_renewal(conn, renewal_id)["record"], {})).policy.insurer_code
            shown = compare.shortlist(quote_set, current)
        return quote_set, shown
    return None


def _current_view(conn: sqlite3.Connection, renewal: dict[str, Any]) -> tuple[QuoteSet, list[Quote]]:
    """What the owner is looking at: the last prices card, or today's prices by the fixed rule."""
    seen = _last_shown(conn, renewal["id"])
    if seen is not None:
        return seen
    quote_set = store.current_quote_set(conn, renewal["id"])
    current = rules.as_record(db.from_json(renewal["record"], {})).policy.insurer_code
    return quote_set, compare.shortlist(quote_set, current)


# --------------------------------------------------------------------------
# The standard price card
# --------------------------------------------------------------------------


def show_options(
    conn: sqlite3.Connection,
    renewal_id: int,
    *,
    via: str = "tap",
    actor: str = "owner",
    also: str | None = None,
    addons: list[str] | None = None,
    note: str | None = None,
) -> bool:
    """Send the standard prices card. Returns True when it was sent.

    The insurers shown are picked by the fixed rule of ``app.quotes.compare.shortlist``; ``also``
    (an insurer code matched in code from the owner's words) adds that one row. ``via`` is
    ``"tap"`` or ``"assistant"``. Sending the card moves ``engaged`` to ``quotes_shown``, audits
    ``quotes_shown`` and pushes the status ``quote_viewed``; in any later state the card is
    information only and the state stays as it is. A lapsed policy gets a person, not prices.
    ``addons`` and ``note`` let a later path show the same card for another cover.
    """
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] in ("payment_pending", *state.FINISHED_STATES):
        _not_available(conn, renewal)
        return False
    if _hand_off_if_lapsed(conn, renewal):
        return False
    if addons is None and note is None:
        repriced = reprice.reprice(conn, renewal_id, via=via, actor=actor, also=also)  # FR-14: the hold has ended
        if repriced is not None:
            return repriced

    record = rules.as_record(db.from_json(renewal["record"], {}))
    quote_set = store.current_quote_set(conn, renewal_id, addons=addons)
    shown = compare.shortlist(quote_set, record.policy.insurer_code, also=also)
    lang = cards.language_of(renewal)
    card = cards.prices_card(renewal, quote_set, shown, lang, also=also, optional_rows=_optional_rows(), note=note)
    if not all(outcome.ok for outcome in outbound.send_all(conn, renewal_id, card)):
        return False

    detail = {"quote_set_id": quote_set.id, "via": via}
    if state.can(renewal["state"], "options_shown"):
        state.transition(conn, renewal_id, "options_shown", actor, detail)  # engaged -> quotes_shown, audited
        outbound.push_status(conn, renewal_id, "quote_viewed", {"quote_set_id": quote_set.id})
    else:
        audit.record(conn, renewal_id, actor, "quotes_shown", detail)
    return True


@on_tap("see_options")
def see_options(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'View policy details': the prices card. From the summary it also undoes the choice, like 'Change something'.

    On an open payment whose link ran out with its hold, it re-prices when the state table allows it (FR-14).
    """
    if reprice.restart_after_payment(conn, renewal_id, actor="owner"):
        return
    if state.get_state(conn, renewal_id) == "insurer_chosen":
        change(conn, renewal_id, tap_id)
        return
    show_options(conn, renewal_id, via="tap", actor="owner")


@on_tap("compare")
def compare_shown(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Compare these N': the comparison in plain words for the insurers on the last prices card."""
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] in state.FINISHED_STATES:
        _not_available(conn, renewal)
        return
    if _link_has_run_out(conn, renewal):
        return
    if renewal["state"] == "engaged":  # no prices seen yet: the standard card comes first
        show_options(conn, renewal_id, via="tap", actor="owner")
        return
    if _hand_off_if_lapsed(conn, renewal):
        return
    if reprice.reprice(conn, renewal_id, via="tap", actor="owner") is not None:
        return  # the prices on that card are no longer held: today's prices first (FR-14)
    quote_set, shown = _current_view(conn, renewal)
    card = cards.comparison_card(renewal, quote_set, shown, cards.language_of(renewal), optional_rows=_optional_rows())
    outbound.send_all(conn, renewal_id, card)


@on_tap("see_all")
def see_all(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'See all insurers': the full panel, one Choose row each."""
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] in state.FINISHED_STATES:
        _not_available(conn, renewal)
        return
    if _link_has_run_out(conn, renewal):
        return
    if renewal["state"] == "engaged":
        show_options(conn, renewal_id, via="tap", actor="owner")
        return
    if _hand_off_if_lapsed(conn, renewal):
        return
    if reprice.reprice(conn, renewal_id, via="tap", actor="owner") is not None:
        return  # the prices on that card are no longer held: today's prices first (FR-14)
    quote_set, _ = _current_view(conn, renewal)
    outbound.send_all(conn, renewal_id, cards.all_insurers_card(renewal, quote_set, cards.language_of(renewal)))


# --------------------------------------------------------------------------
# Choose, confirm, change
# --------------------------------------------------------------------------


@on_tap("choose:")
def choose(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Choose <insurer>': the only way an insurer is chosen. Sends the summary to confirm.

    The row must be one the engine offered on a card of this conversation. A quote id that was
    never on a list (made up, or from prices the assistant only read out) chooses nothing.
    """
    renewal = _renewal(conn, renewal_id)
    lang = cards.language_of(renewal)
    found = _own_quote(conn, renewal_id, tap_id.split(":", 1)[1])
    if found is None or not _was_offered(conn, renewal_id, tap_id):
        audit.record(conn, renewal_id, "owner", "unknown_tap", {"tap_id": tap_id[:120]})
        outbound.send(conn, renewal_id, cards.unknown_option(lang, offer_options=renewal["state"] not in state.FINISHED_STATES))
        return
    quote, quote_set = found
    if renewal["state"] in ("payment_pending", *state.FINISHED_STATES):
        _not_available(conn, renewal)
        return
    if _expired(quote_set):
        outbound.send(conn, renewal_id, cards.expired_price(lang))  # FR-14: nothing changes
        return
    if _hand_off_if_lapsed(conn, renewal):
        return

    if renewal["state"] == "insurer_chosen":
        if renewal["chosen_quote_id"] == quote.quote_id:
            outbound.send_all(conn, renewal_id, cards.summary_card(renewal, quote, quote_set, lang))
            return
        state.transition(conn, renewal_id, "change", "owner")  # a new tap replaces the earlier choice
        conn.execute("UPDATE renewals SET chosen_quote_id = NULL WHERE id = ?", (renewal_id,))

    record = rules.as_record(db.from_json(renewal["record"], {}))
    premium = int(quote.premium.total or 0)
    detail = {
        "quote_id": quote.quote_id,
        "insurer_code": quote.insurer_code,
        "current_insurer_code": record.policy.insurer_code,
        "premium": premium,
    }
    if state.try_transition(conn, renewal_id, "choose", "owner", detail) is None:
        outbound.send(conn, renewal_id, cards.unknown_option(lang))
        return
    conn.execute("UPDATE renewals SET chosen_quote_id = ? WHERE id = ?", (quote.quote_id, renewal_id))
    outbound.push_status(conn, renewal_id, "insurer_chosen", {"insurer_code": quote.insurer_code, "premium": premium})
    outbound.send_all(conn, renewal_id, cards.summary_card(renewal, quote, quote_set, lang))


@on_tap("confirm_pay")
def confirm_pay(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Confirm and pay': the only way a payment and its link are created."""
    from app.payments import get_provider
    from app.payments.service import create_payment

    renewal = _renewal(conn, renewal_id)
    lang = cards.language_of(renewal)

    if renewal["state"] == "payment_pending":
        # The link is already there: send it again. No second payment is created.
        payment = _open_payment(conn, renewal_id)
        if payment is None:
            outbound.send(conn, renewal_id, cards.unknown_option(lang, offer_options=False))
            return
        name = catalog.insurer_name(payment["insurer_code"])
        if _link_expired(payment):
            # The link ran out with its hold: no second link. View policy details re-prices only when the
            # state table lets an open payment go back to the prices; otherwise the way on is a person.
            outbound.send_all(conn, renewal_id, _expired_link_card(payment, lang))
            return
        url = get_provider().create_link(payment["id"])
        expires = clock.parse(payment["link_expires_at"])
        outbound.send_all(conn, renewal_id, cards.pay_link_message(payment["amount"], name, url, expires, lang))
        return

    if not state.can(renewal["state"], "confirm_pay"):
        state.try_transition(conn, renewal_id, "confirm_pay", "owner")  # refused and audited; nothing changes
        _not_available(conn, renewal)
        return
    found = _own_quote(conn, renewal_id, renewal["chosen_quote_id"])
    if found is None:
        outbound.send(conn, renewal_id, cards.unknown_option(lang))
        return
    quote, quote_set = found
    if _expired(quote_set):
        outbound.send(conn, renewal_id, cards.expired_price(lang))  # FR-14: nothing changes
        return
    if _hand_off_if_lapsed(conn, renewal):
        return
    if preissue.hold_pay_link(conn, renewal, quote.insurer_code, lang, quote.cover_type):  # RR-73: a failed check gets a person
        return

    try:
        payment = create_payment(conn, renewal_id, quote, quote_set.valid_until or clock.now())
    except ValueError:
        if not store.hold_ended(quote_set.valid_until):
            raise
        # The hold ended between the check above and this moment: the same fixed line, nothing changes (FR-14).
        outbound.send(conn, renewal_id, cards.expired_price(lang))
        return
    url = get_provider().create_link(payment["id"])
    detail = {
        "payment_id": payment["id"],
        "quote_id": quote.quote_id,
        "insurer_code": quote.insurer_code,
        "amount": payment["amount"],
        "link_expires_at": payment["link_expires_at"],
    }
    state.transition(conn, renewal_id, "confirm_pay", "owner", detail)
    outbound.push_status(
        conn, renewal_id, "payment_pending", {"insurer_code": quote.insurer_code, "amount": payment["amount"]}
    )
    outbound.send_all(
        conn, renewal_id,
        cards.pay_link_message(payment["amount"], quote.insurer_name, url, payment["link_expires_at"], lang),
    )


@on_tap("change")
def change(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Change something': back to the list. The choice is cleared and a new Choose tap is needed."""
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] == "insurer_chosen":
        state.transition(conn, renewal_id, "change", "owner")
        conn.execute("UPDATE renewals SET chosen_quote_id = NULL WHERE id = ?", (renewal_id,))
    show_options(conn, renewal_id, via="tap", actor="owner")


@on_tap("check_again")
def check_again(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Check again': the payment status, read from what the payment provider has confirmed."""
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] == "payment_pending" and conversation.answer_late_paid(conn, renewal_id):
        return  # RR-105: the payment is recorded after the hold ended; never "I do not see a payment"
    if renewal["state"] == "payment_pending":
        from app.engine import payment_resume

        if payment_resume.hold_for_a_person(conn, renewal_id):
            return  # RR-333: confirmed and never finished (a crash): the receipt, the truth and a person
    payment = _open_payment(conn, renewal_id) if renewal["state"] == "payment_pending" else None
    if payment is not None and not _link_expired(payment):
        outbound.send_all(conn, renewal_id, cards.payment_not_seen(cards.language_of(renewal)))
    else:
        _not_available(conn, renewal)


# --------------------------------------------------------------------------
# A person, and the closures
# --------------------------------------------------------------------------


@on_tap("talk_to_person")
def talk_to_person(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    conversation.raise_handoff(conn, renewal_id, conversation.REASON_ASKED, actor="owner")


@on_tap("something_wrong")
def something_wrong(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    conversation.raise_handoff(conn, renewal_id, REASON_WRONG, actor="owner")


@on_tap(conversation.CONFIRM_YES_TAP_ID)
@on_tap(conversation.CONFIRM_NO_TAP_ID)
def opt_out_confirm(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """A tap on a row of the confirm card (PRD 4.8): "Yes, stop all messages" or "No, keep them".

    The engine answers these before anything else while the card is open, so this handler normally
    sees only the taps that must not act: a row of a card that is already answered, or an id this
    conversation was never offered. Those change nothing and are audited as ``unknown_tap``.
    """
    if conversation.answer_opt_out_confirm(conn, renewal_id, tap_id):
        return
    renewal = _renewal(conn, renewal_id)
    audit.record(conn, renewal_id, "owner", "unknown_tap", {"tap_id": tap_id, "reason": "no confirm card is open"})
    offer = renewal["state"] not in state.FINISHED_STATES
    outbound.send(conn, renewal_id, cards.unknown_option(cards.language_of(renewal), offer_options=offer))


def _close(conn: sqlite3.Connection, renewal_id: int, reason: str) -> None:
    if not conversation.close_renewal(conn, renewal_id, reason, "owner"):
        _not_available(conn, _renewal(conn, renewal_id))


@on_tap("not_my_car")
def not_my_car(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    _close(conn, renewal_id, "not_my_car")


@on_tap("sold")
def sold(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    _close(conn, renewal_id, "sold")


@on_tap("renewed_elsewhere")
def renewed_elsewhere(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    _close(conn, renewal_id, "renewed_elsewhere")
