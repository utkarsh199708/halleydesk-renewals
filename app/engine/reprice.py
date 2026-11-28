"""Re-pricing when a price hold ends (FR-14; docs/KNOWN_ISSUES.md item 20). Rules decide, not the assistant.

A price is held for RENEWALS_QUOTE_VALID_HOURS (7 days). From the second the hold ends
(``app.quotes.store.hold_ended``) a choose or confirm tap on it changes nothing and gets the fixed
line of PRD 4.9, whose button is View policy details. That tap, Compare and See all on an old card,
and the assistant's request for the price card (rule R-1) then come here:

* ``ended_hold`` finds the quote set of the last card with Choose rows (or of the open payment) and
  returns it only when its hold has ended. A card of a set that is still held is never re-priced, so
  a double tap prices once.
* ``reprice`` gives today's prices in a set other than the expired one (``store.fresh_quote_set``): the
  held set of the same inputs that the assistant's price tools already stored after it, if there is one,
  else a new set priced through the standard quote path with a new hold. So one ended hold leads to one
  new set, and the assistant's figures and the card's rows come from it. The expired set is never reused
  or changed, and its rows stay refused. It sends the standard prices card with one extra line that gives the earlier figure and
  today's (``cards_reprice.price_change_note``), and audits ``quotes_shown`` with ``repriced_from``.
  The state does not move: a choice is still made with a new Choose tap.
* ``restart_after_payment`` is the same from an open payment whose link ran out with its hold. It moves
  ``payment_pending`` back to ``quotes_shown`` with the ``reprice`` event of the state table (owner only);
  without that row (``restart_after_payment_allowed``) the way on would be a person.
  The old payment row is left as it was and its link stays refused (``payments.service.link_refusal``);
  the platform is told ``quote_viewed``. A signed payment that still arrives on the old link is recorded
  (the money has moved) and a person takes the renewal; no policy is issued on that price.

When the owner's earlier choice (or the insurer of the expired payment) is no longer one of the
shortlist, the new card adds it as one extra row and its footer says so.

A lapsed policy gets a person, never a price. Functions take ``conn``, run inside the engine's
transaction and never commit.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app import audit, db
from app.engine import cards, cards_reprice, state
from app.engine import send as outbound
from app.models import QuoteSet, parse_quote_id
from app.quotes import catalog, compare, rules, store

REPRICE_EVENT = "reprice"
"""The state-table event that moves ``payment_pending`` back to ``quotes_shown`` (owner only)."""

REASON = "price_hold_ended"
REPRICE_STATES = ("quotes_shown", "insurer_chosen")
_LAST_CARDS = 20


def restart_after_payment_allowed() -> bool:
    """Can an open payment whose hold has ended go back to the prices? Only with the state-table row."""
    return state.can("payment_pending", REPRICE_EVENT)


def _renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any]:
    renewal = outbound.get_renewal(conn, renewal_id)
    if renewal is None:
        raise LookupError(f"There is no renewal {renewal_id}.")
    return renewal


def _open_payment(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM payments WHERE renewal_id = ? AND status != 'paid' ORDER BY id DESC LIMIT 1", (renewal_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def _last_card_set(conn: sqlite3.Connection, renewal_id: int) -> QuoteSet | None:
    """The quote set of the most recent card this conversation sent with Choose rows, or None."""
    rows = conn.execute(
        "SELECT body FROM messages WHERE renewal_id = ? AND direction = 'out' AND kind = 'list' ORDER BY id DESC LIMIT ?",
        (renewal_id, _LAST_CARDS),
    ).fetchall()
    for row in rows:
        for item in db.from_json(row["body"], {}).get("rows", []):
            tap_id = str(item.get("id", ""))
            if not tap_id.startswith("choose:"):
                continue
            parsed = parse_quote_id(tap_id[len("choose:"):])
            quote_set = store.get_quote_set(conn, parsed[0]) if parsed else None
            return quote_set if quote_set is not None and quote_set.renewal_id == renewal_id else None
    return None


def ended_hold(conn: sqlite3.Connection, renewal_id: int) -> QuoteSet | None:
    """The quote set the owner is on, when its hold has ended; None when there is nothing to re-price.

    In ``payment_pending`` that is the open payment's set once its link has expired; in
    ``quotes_shown`` and ``insurer_chosen`` the set of the last card with Choose rows. Any other state
    (no prices yet, or finished) has none.
    """
    from app.payments.service import link_refusal

    renewal = _renewal(conn, renewal_id)
    if renewal["state"] == "payment_pending":
        payment = _open_payment(conn, renewal_id)
        if payment is None or link_refusal(conn, payment) != "expired":
            return None
        return store.get_quote_set(conn, payment["quote_set_id"])
    if renewal["state"] not in REPRICE_STATES:
        return None
    shown = _last_card_set(conn, renewal_id)
    return shown if shown is not None and store.hold_ended(shown.valid_until) else None


def _focus(conn: sqlite3.Connection, renewal: dict[str, Any], old: QuoteSet) -> dict[str, Any] | None:
    """Whose old and new figure the card states: the owner's choice from the old prices, else the current insurer."""
    by_code = {quote.insurer_code: quote for quote in old.quotes}
    chosen = renewal.get("chosen_quote_id")
    if not chosen:
        latest = audit.list(conn, renewal["id"], action="insurer_chosen", newest_first=True, limit=1)
        chosen = latest[0]["detail"].get("quote_id") if latest else None
    parsed = parse_quote_id(chosen or "")
    if parsed is not None and parsed[0] == old.id and parsed[1] in by_code:
        quote = by_code[parsed[1]]
        return {"insurer_code": quote.insurer_code, "insurer_name": quote.insurer_name,
                "old_total": int(quote.premium.total or 0), "role": "choice"}
    current = rules.as_record(db.from_json(renewal["record"], {})).policy.insurer_code
    if current in by_code:
        quote = by_code[current]
        return {"insurer_code": quote.insurer_code, "insurer_name": quote.insurer_name,
                "old_total": int(quote.premium.total or 0), "role": "current"}
    return None


def _earlier_choice_row(new: QuoteSet, shown: list[Any], focus: dict[str, Any] | None) -> Any | None:
    """The new quote of the insurer the owner chose (or was paying), when it answered and is not on the shortlist."""
    if not focus or focus.get("role") not in ("choice", "payment"):
        return None
    if any(quote.insurer_code == focus["insurer_code"] for quote in shown):
        return None
    return next((quote for quote in new.quotes if quote.insurer_code == focus["insurer_code"]), None)


def _hand_off_if_lapsed(conn: sqlite3.Connection, renewal: dict[str, Any]) -> bool:
    from app.engine import handlers

    return handlers._hand_off_if_lapsed(conn, renewal)


def _send_new_prices(
    conn: sqlite3.Connection,
    renewal: dict[str, Any],
    old: QuoteSet,
    *,
    via: str,
    actor: str,
    also: str | None = None,
    focus: dict[str, Any] | None = None,
) -> tuple[bool, QuoteSet]:
    """Price again into a new set and send the standard card with the old and the new figure."""
    from app.engine import handlers

    new = store.fresh_quote_set(conn, renewal["id"], old)
    current = rules.as_record(db.from_json(renewal["record"], {})).policy.insurer_code
    shown = compare.shortlist(new, current, also=also)
    lang = cards.language_of(renewal)
    note = cards_reprice.price_change_note(old, new, focus, lang)
    optional = handlers._optional_rows()
    card = None
    earlier = _earlier_choice_row(new, shown, focus) if also is None else None
    if earlier is not None:  # the owner's earlier choice left the shortlist: one extra row, and the footer says why
        built = cards.prices_card(renewal, new, [*shown, earlier], lang, optional_rows=optional, note=note)
        card = cards_reprice.with_earlier_choice(built, new, len(shown) + 1, earlier.insurer_name, lang)
    if card is None:
        card = cards.prices_card(renewal, new, shown, lang, also=also, optional_rows=optional, note=note)
    if not all(outcome.ok for outcome in outbound.send_all(conn, renewal["id"], card)):
        return False, new
    audit.record(
        conn, renewal["id"], actor, "quotes_shown",
        {"quote_set_id": new.id, "via": via, "repriced_from": old.id, "reason": REASON},
    )
    return True, new


def reprice(
    conn: sqlite3.Connection, renewal_id: int, *, via: str = "tap", actor: str = "owner", also: str | None = None
) -> bool | None:
    """Today's prices in a new quote set, when the prices the owner is on are no longer held.

    Returns None when there is nothing to re-price (no ended hold, or a state with no prices to
    re-price): the caller goes on as before. Otherwise True when the new card was sent, False when it
    could not be sent or the policy has lapsed (a person was asked instead). The state does not move.
    """
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] not in REPRICE_STATES:
        return None
    old = ended_hold(conn, renewal_id)
    if old is None:
        return None
    if _hand_off_if_lapsed(conn, renewal):
        return False
    sent, _ = _send_new_prices(conn, renewal, old, via=via, actor=actor, also=also, focus=_focus(conn, renewal, old))
    return sent


def restart_after_payment(conn: sqlite3.Connection, renewal_id: int, *, actor: str = "owner") -> bool:
    """View policy details on an open payment whose link ran out with its hold: back to today's prices.

    Runs only when ``restart_after_payment_allowed()``. The new card is sent first; then the renewal
    moves ``payment_pending`` -> ``quotes_shown`` (event ``reprice``), the choice is cleared and the old
    link is audited as ``payment_link_cancelled``. The old payment row is not changed. True when this
    answered the tap; False leaves the tap to the usual handlers.
    """
    from app.payments.service import link_refusal

    if not restart_after_payment_allowed():
        return False
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] != "payment_pending":
        return False
    payment = _open_payment(conn, renewal_id)
    if payment is None or link_refusal(conn, payment) != "expired":
        return False
    old = store.get_quote_set(conn, payment["quote_set_id"])
    if old is None:
        return False
    if _hand_off_if_lapsed(conn, renewal):
        return True
    focus = {
        "insurer_code": payment["insurer_code"], "insurer_name": catalog.insurer_name(payment["insurer_code"]),
        "old_total": int(payment["amount"]), "role": "payment",
    }
    sent, new = _send_new_prices(conn, renewal, old, via="tap", actor=actor, focus=focus)
    if not sent:
        return True
    state.transition(conn, renewal_id, REPRICE_EVENT, actor, {"payment_id": payment["id"], "quote_set_id": new.id})
    conn.execute("UPDATE renewals SET chosen_quote_id = NULL WHERE id = ?", (renewal_id,))
    audit.record(
        conn, renewal_id, actor, "payment_link_cancelled",
        {"payment_id": payment["id"], "amount": payment["amount"], "reason": REASON},
    )
    # The platform last heard payment_pending: tell it the owner is back at the prices.
    outbound.push_status(conn, renewal_id, "quote_viewed", {"quote_set_id": new.id, "repriced_from": old.id, "reason": REASON})
    return True


def offer(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Send the fixed line of FR-14 (with View policy details) when the owner's prices are no longer held.

    The hook for the assistant: it may offer today's prices, never re-price or choose. True when sent.
    """
    if ended_hold(conn, renewal_id) is None:
        return False
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] == "payment_pending" and not restart_after_payment_allowed():
        return False
    return outbound.send(conn, renewal_id, cards.expired_price(cards.language_of(renewal))).ok
