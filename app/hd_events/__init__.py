"""Outcome events for the Halley Desk collector (X-10, RR-155). Off unless ``HD_EVENTS`` is ``on``.

The engine calls one function here at each place a fact becomes true, with the connection it is
writing on, so the event is stored in the same transaction as the fact:

==============================  ==========================================  =============================
called from                     when                                        event
==============================  ==========================================  =============================
``app.v2.importer``             a due policy is imported and placed         ``renewal.assigned``
``app.engine.reminders``        the first reminder is sent                  ``renewal.contacted``
                                a person sends a reminder from the console  ``case.person_action``
``app.policy.issue``            the policy is issued                        ``renewal.completed``,
                                                                            ``case.finished``
``conversation.close_renewal``  the owner closes the renewal                ``renewal.closed``,
                                                                            ``case.finished``
``conversation.opt_out``        the owner opts out                          ``renewal.closed``
``conversation.raise_handoff``  the conversation goes to a person           ``renewal.closed``
``conversation.takeover``,      a person takes the conversation, writes     ``case.person_action``
``conversation.operator_reply`` to the owner, or hands the conversation
``conversation.release``        back
``grievance.open_grievance``    a complaint opens a ticket on a renewal     ``case.reopened``
                                that had finished (issued or closed)
``grievance.update_grievance``  a person resolves, reopens or notes a       ``case.person_action``
                                ticket on the console
``hd_events.outside_feed``      the customer's outcome feed lists a         ``renewal.completed``
                                renewal made by its own process             (``customer_process``)
==============================  ==========================================  =============================

Whether a person was involved (``person_involved``) is this module's own rule (``_person_involved``),
stricter than the renewed-policy write-back's: any action of a person on the renewal counts.

Rules every function here keeps:

* With ``HD_EVENTS`` off it returns at once: nothing is read, built, stored or sent.
* It never raises. A failure is logged (the event name, never a value) and the step that called it
  goes on exactly as it would have.
* The tenant comes from the database the record is in, never from a request header. A tenant with
  no hash secret writes nothing; that is logged once. (The start-up refuses a missing secret for a
  tenant this deployment reports for: ``settings.reporting_tenants``.)
* Nothing personal goes into an event: a policy or a case is named only by its keyed hash.

Sending is separate (``app.hd_events.sender``): a background loop reads the outbox.
``docs/outcome-events.md`` says where every field comes from.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable, Iterator, Mapping

from app import clock, db, tenancy
from app.hd_events import contract, outbox, settings
from app.hd_events.settings import check_settings, enabled

__all__ = [
    "HOLDOUT_REASON", "acting_as", "check_settings", "enabled", "holdout_reason", "on_grievance_opened",
    "on_handed_to_person", "on_opted_out", "on_person_action", "on_policy_issued", "on_reminder_sent",
    "on_renewal_closed", "on_renewal_imported", "record_outside_renewal",
]

log = logging.getLogger("renewals.hd_events")

HOLDOUT_REASON = "Hold-out group: this policy keeps today's process, so no reminder is sent"

RULE_BY_KEY = "key-mod100.v1"
"""The assignment rule: the first 8 hex characters of the policy key, as a number, modulo 100. A
policy is in the hold-out group when that is below RENEWALS_HOLDOUT_PERCENT. The rule code sent with
the event also carries the percent (``key-mod100.v1:h20``)."""
RULE_SAMPLE_BOOK = "sample-book.v1"
"""The rule while the demo seeder builds its sample book: every policy is in the ``ria`` group,
because the demo script needs its named cast to be contacted."""

CLOSE_REASON_FOR = {"not_my_car": "wrong_person", "sold": "sold", "renewed_elsewhere": "renewed_elsewhere"}
"""The owner's own closing taps as the contract's reasons."""

DEFAULT_ROLE = "operator"
"""The role taken for a person's action when console sign-in is off: the routes for it need an operator."""

PERSON_ACTOR = "operator"
"""The audit actor of a person working in the console."""
HANDOFF_ACTION = "handoff_raised"
"""The audit action of a conversation handed to a person, whoever asked for one."""

_FINAL_STATES = ("issued", "closed")
_HOLDOUT_CACHE_SECONDS = 5.0

_acting_role: contextvars.ContextVar[str | None] = contextvars.ContextVar("hd_events_acting_role", default=None)
_holdout_cache: dict[str, tuple[float, frozenset[str]]] = {}


@dataclass(frozen=True)
class _Scope:
    """Who an event is for: the Halley Desk tenant id and that tenant's hash secret."""

    tenant_id: str
    secret: str


@contextlib.contextmanager
def acting_as(role: str | None) -> Iterator[None]:
    """Inside this block a person's action is reported with this console role (None: the default)."""
    token = _acting_role.set(role)
    try:
        yield
    finally:
        _acting_role.reset(token)


# ---------------------------------------------------------------------------------------- plumbing


def _product_tenant(conn: Any) -> str | None:
    """The product tenant that owns the database behind ``conn``.

    A SQLite file is bound to one tenant by its application id (``app.db.connect``), so the tenant is
    read from the file itself. Another backend holds one book: that is the deployment's own tenant.
    """
    if isinstance(conn, sqlite3.Connection):
        scope = int(conn.execute("PRAGMA application_id").fetchone()[0])
        for tenant_id in tenancy.configured_tenant_ids():
            if db._tenant_application_id(tenant_id) == scope:
                return tenant_id
        return None
    return tenancy.deployment_tenant_id()


def _scope(conn: Any) -> _Scope | None:
    """The tenant and secret for events about records in this database, or None when it sends nothing."""
    product_tenant = _product_tenant(conn)
    if product_tenant is None:
        return None
    tenant_id = settings.hd_tenant_id(product_tenant)
    if tenant_id is None:
        settings.log_once(f"tenant:{product_tenant}",
                          "Outcome events: the tenant %s has no valid Halley Desk tenant id, so it sends nothing.",
                          product_tenant)
        return None
    secret = settings.hash_secret(tenant_id)
    if secret is None:
        settings.log_once(f"secret:{tenant_id}",
                          "Outcome events: %s is not set, so the tenant %s sends nothing.",
                          settings.hash_secret_name(tenant_id), tenant_id)
        return None
    return _Scope(tenant_id, secret)


def _guarded(what: str, conn: Any, work: Callable[[], Any], default: Any = None) -> Any:
    """Run ``work`` so that its own writes land together or not at all, and nothing it raises gets out."""
    try:
        with outbox.all_or_nothing(conn):
            return work()
    except Exception as error:  # noqa: BLE001 - an event must never fail the step it describes
        log.error("Outcome events: %s could not be written (%s). The step itself is not affected.",
                  what, type(error).__name__)
        return default


def _renewal(conn: Any, renewal_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (int(renewal_id),)).fetchone()
    return dict(row) if row is not None else None


def _policy_key(scope: _Scope, renewal: Mapping[str, Any]) -> str | None:
    """The keyed hash of the policy number of the policy that is up for renewal, or None when it has none."""
    record = db.from_json(renewal["record"], {}) or {}
    number = (record.get("policy") or {}).get("policy_number")
    if not isinstance(number, str) or not contract.normalise(number):
        settings.log_once("no-policy-number", "Outcome events: a renewal has no policy number, so nothing is sent for it.")
        return None
    return contract.keyed_hash(scope.secret, number)


def _case_key(scope: _Scope, renewal: Mapping[str, Any]) -> str:
    """The keyed hash of this product's case id: one follow-up case per renewal."""
    return contract.keyed_hash(scope.secret, f"renewals:{renewal['v2_renewal_id']}")


def _emit(conn: Any, scope: _Scope, event_name: str, record_id: str, occurred_at: datetime,
          data: dict[str, Any]) -> bool:
    """Check one event and store it for sending. False when it was stored before, or is not fit to send."""
    event = contract.build(event_name, scope.tenant_id, record_id, occurred_at, data)
    wrong = contract.problems(event)
    if wrong:
        log.error("Outcome events: %s was not stored; these fields would be refused: %s.", event_name, ", ".join(wrong))
        return False
    stored = outbox.write(conn, event)
    if stored:
        log.info("Outcome event %s %s stored for sending.", event_name, event["event_id"])
    return stored


def _person_involved(conn: Any, renewal_id: int) -> bool:
    """Was a person involved in this case? The events' own rule, strict on purpose: a case reported with
    no person is credited as hours saved, so "no person" must be true.

    True when any audit row of the renewal was written by a person in the console (``PERSON_ACTOR``: a
    takeover, a reply, a hand-back, a reminder sent or queued from the console, a refused attempt, a
    grievance acted on, a check cleared), or when the conversation was ever handed to a person
    (``HANDOFF_ACTION``, whoever asked; the platform's metrics count ``handoff_at`` set). Broader than
    ``app.v2.builders.PERSON_ACTIONS``, which the renewed-policy write-back keeps as it is.
    """
    row = conn.execute(
        "SELECT 1 FROM audit_log WHERE renewal_id = ? AND (actor = ? OR action = ?) LIMIT 1",
        (int(renewal_id), PERSON_ACTOR, HANDOFF_ACTION),
    ).fetchone()
    return row is not None


def _person_action(conn: Any, scope: _Scope, renewal: Mapping[str, Any], action: str, moment: datetime,
                   fact: str | None = None) -> None:
    """Store ``case.person_action``. The record id is the reference, the action and the time, and
    ``fact`` when one moment can hold two different actions of the same kind."""
    role = contract.ROLE_FOR.get(_acting_role.get() or DEFAULT_ROLE, contract.ROLE_FOR[DEFAULT_ROLE])
    record_id = f"{renewal['v2_renewal_id']}|{action}|{clock.iso(moment)}" + (f"|{fact}" if fact else "")
    _emit(conn, scope, "case.person_action", record_id, moment,
          {"case_key": _case_key(scope, renewal), "action": action, "actor_role": role})


def _completed_elsewhere(conn: Any, renewal: Mapping[str, Any]) -> str | None:
    """Who completed this renewal, when it is known to be completed; else None."""
    facts = outbox.facts_of(conn, str(renewal["v2_renewal_id"]))
    return str(facts["completed_by"]) if facts and facts["completed_by"] else None


def _case_finished(conn: Any, scope: _Scope, renewal: Mapping[str, Any], outcome: str, finished_at: datetime) -> None:
    ref = str(renewal["v2_renewal_id"])
    started = outbox.occurred_at(conn, contract.event_id(scope.tenant_id, "renewal.contacted", ref))
    _emit(conn, scope, "case.finished", ref, finished_at, {
        "case_key": _case_key(scope, renewal),
        "case_type": contract.CASE_TYPE,
        "finished_at": contract.timestamp(finished_at),
        "outcome": outcome,
        "person_involved": _person_involved(conn, int(renewal["id"])),
        "corrected": False,  # this product has no step in which a person corrects a finished renewal
        "started_at": started,
    })


# ---------------------------------------------------------------------------------------- the hold-out group


def _place(policy_key: str) -> tuple[str, str]:
    """The group of a newly imported policy and the code of the rule that placed it."""
    from app.engine import rm_route

    if rm_route._SEEDING.get():
        return "ria", RULE_SAMPLE_BOOK
    percent = settings.holdout_percent()
    group = "holdout" if int(policy_key[:8], 16) % 100 < percent else "ria"
    return group, f"{RULE_BY_KEY}:h{percent}"


def _database_name() -> str:
    from app import storage
    from app.config import get_settings

    return storage.database_url() or str(get_settings().db_path)


def _holdout_refs_now() -> frozenset[str]:
    """The hold-out references of the current tenant's database, re-read at most every few seconds."""
    from app import storage
    from app.config import get_settings

    name = _database_name()
    cached = _holdout_cache.get(name)
    if cached is not None and time.monotonic() - cached[0] < _HOLDOUT_CACHE_SECONDS:
        return cached[1]
    if storage.database_url() is None and not get_settings().db_path.is_file():
        return frozenset()
    conn = db.connect()
    try:
        refs = outbox.holdout_refs(conn)
    finally:
        conn.close()
    _holdout_cache[name] = (time.monotonic(), refs)
    return refs


def holdout_reason(renewal_row: Mapping[str, Any], conn: Any = None) -> str | None:
    """The reason a reminder may not be sent to a policy in the hold-out group, or None.

    With ``conn`` the stored group is read there and then (the sender asks this way, inside its
    transaction). Without one the answer comes from a list that is re-read every few seconds (the
    gate asks this way for every row it shows). Events off, or anything going wrong: None.
    """
    if not enabled():
        return None
    try:
        ref = str(renewal_row["v2_renewal_id"])
        if conn is not None:
            facts = outbox.facts_of(conn, ref)
            held = bool(facts) and facts["assigned_group"] == "holdout"
        else:
            held = ref in _holdout_refs_now()
    except Exception as error:  # noqa: BLE001 - the gate must answer whatever happens here
        log.error("Outcome events: the hold-out group could not be read (%s).", type(error).__name__)
        return None
    return HOLDOUT_REASON if held else None


# ---------------------------------------------------------------------------------------- the hooks


def on_renewal_imported(conn: Any, renewal_id: int) -> None:
    """A due policy was imported: place it in a group and store ``renewal.assigned``."""
    if not enabled():
        return

    def work() -> None:
        renewal = _renewal(conn, renewal_id)
        scope = _scope(conn)
        if renewal is None or scope is None:
            return
        policy_key = _policy_key(scope, renewal)
        if policy_key is None:
            return
        ref = str(renewal["v2_renewal_id"])
        group, rule = _place(policy_key)
        outbox.set_group(conn, ref, group, rule)
        _holdout_cache.pop(_database_name(), None)
        _emit(conn, scope, "renewal.assigned", ref, clock.now(), {
            "policy_key": policy_key,
            "end_date": str(renewal["expiry_date"])[:10],
            "group": group,
            "assignment_rule_version": rule,
        })

    _guarded("renewal.assigned", conn, work)


def on_reminder_sent(conn: Any, renewal: Mapping[str, Any], sent_at: datetime, actor: str = "system") -> None:
    """A reminder went out. ``renewal`` is the row as it was before the send.

    The first reminder is reported as the contact (``renewal.contacted``). A reminder a person sent
    from the console (``actor`` ``operator``, also when the scheduler releases one a person queued in
    quiet hours) is that person's action on the case: ``case.person_action`` with ``manual_message``.
    """
    if not enabled():
        return
    number = int(renewal["reminders_sent"] or 0) + 1
    first, by_person = number == 1, actor == PERSON_ACTOR
    if not first and not by_person:
        return

    def work() -> None:
        scope = _scope(conn)
        if scope is None:
            return
        policy_key = _policy_key(scope, renewal) if first else None
        if policy_key is not None:
            _emit(conn, scope, "renewal.contacted", str(renewal["v2_renewal_id"]), sent_at,
                  {"policy_key": policy_key, "channel": contract.CHANNEL})
        if by_person:
            _person_action(conn, scope, renewal, "manual_message", sent_at, fact=f"reminder:{number}")

    _guarded("renewal.contacted" if first else "case.person_action", conn, work)


def on_policy_issued(conn: Any, renewal_id: int, policy: Mapping[str, Any]) -> None:
    """The policy was issued here: store ``renewal.completed`` (unless the renewal is known to have
    been completed elsewhere) and ``case.finished``."""
    if not enabled():
        return

    def work() -> None:
        renewal = _renewal(conn, renewal_id)
        scope = _scope(conn)
        policy_key = _policy_key(scope, renewal) if scope is not None and renewal is not None else None
        if renewal is None or scope is None or policy_key is None:
            return
        ref = str(renewal["v2_renewal_id"])
        issued_at = clock.parse(policy["issued_at"]) or clock.now()
        if outbox.mark_completed(conn, ref, "whatsapp", clock.iso(issued_at)):
            premium = policy.get("premium") or {}
            days_after = (issued_at.date() - date.fromisoformat(str(renewal["expiry_date"])[:10])).days
            _emit(conn, scope, "renewal.completed", ref, issued_at, {
                "policy_key": policy_key,
                "closed_by": "whatsapp",
                "completed_at": contract.timestamp(issued_at),
                "basis": "issued",
                "person_involved": _person_involved(conn, int(renewal_id)),
                "net_premium_inr": premium.get("net") if premium.get("net") else None,
                "total_premium_inr": premium.get("total") if premium.get("total") else None,
                # Left out when the policy was issued before the old one ended, or later than the contract's
                # range allows (the collector works lateness out itself from completed_at and the end date).
                "days_after_end_date": days_after if 0 <= days_after <= contract.DAYS_AFTER_END_DATE[1] else None,
                "payment_confirmed_by": "gateway",  # a policy is issued only for a payment the provider confirmed
            })
        else:
            log.info("Outcome events: a renewal already reported as completed elsewhere was issued here; "
                     "no second renewal.completed is stored.")
        _case_finished(conn, scope, renewal, "done", issued_at)

    _guarded("renewal.completed", conn, work)


def on_renewal_closed(conn: Any, renewal_id: int, reason: str) -> None:
    """The renewal was closed with one of the product's reasons (not my car, sold, renewed elsewhere)."""
    if not enabled():
        return

    def work() -> None:
        renewal = _renewal(conn, renewal_id)
        scope = _scope(conn)
        policy_key = _policy_key(scope, renewal) if scope is not None and renewal is not None else None
        if renewal is None or scope is None or policy_key is None:
            return
        now = clock.now()
        mapped = CLOSE_REASON_FOR.get(reason)
        if mapped is not None and _completed_elsewhere(conn, renewal) is None:
            _emit(conn, scope, "renewal.closed", f"{renewal['v2_renewal_id']}|{mapped}", now,
                  {"policy_key": policy_key, "reason": mapped})
        _case_finished(conn, scope, renewal, "closed", now)

    _guarded("renewal.closed", conn, work)


def _closed_by_flag(conn: Any, renewal_id: int, reason: str, column: str) -> None:
    """``renewal.closed`` for a flag on the renewal (an opt-out, a hand-off), timed by the flag's own column."""
    renewal = _renewal(conn, renewal_id)
    scope = _scope(conn)
    if renewal is None or scope is None or not renewal[column]:
        return
    # After the policy is issued, or the renewal is closed, the journey has ended already.
    if renewal["state"] in _FINAL_STATES or _completed_elsewhere(conn, renewal) is not None:
        return
    policy_key = _policy_key(scope, renewal)
    if policy_key is None:
        return
    _emit(conn, scope, "renewal.closed", f"{renewal['v2_renewal_id']}|{reason}|{renewal[column]}",
          clock.parse(renewal[column]) or clock.now(), {"policy_key": policy_key, "reason": reason})


def on_opted_out(conn: Any, renewal_id: int) -> None:
    """The owner opted out of messages."""
    if not enabled():
        return
    _guarded("renewal.closed", conn, lambda: _closed_by_flag(conn, renewal_id, "opted_out", "opted_out_at"))


def on_handed_to_person(conn: Any, renewal_id: int) -> None:
    """The conversation went to a person (the assistant, the owner or the console asked for one)."""
    if not enabled():
        return
    _guarded("renewal.closed", conn, lambda: _closed_by_flag(conn, renewal_id, "handed_to_person", "handoff_at"))


def on_person_action(conn: Any, renewal_id: int, action: str, *, fact: str | None = None) -> None:
    """A person acted on the case from the console: ``takeover`` (took the conversation),
    ``manual_message`` (wrote to the owner) or ``approval`` (handed the conversation back, which lets
    the journey go on and issues a policy paid for while the person held it). ``fact`` tells apart two
    actions of the same kind at the same second."""
    if not enabled():
        return

    def work() -> None:
        renewal = _renewal(conn, renewal_id)
        scope = _scope(conn)
        if renewal is None or scope is None:
            return
        _person_action(conn, scope, renewal, action, clock.now(), fact)

    _guarded("case.person_action", conn, work)


def on_grievance_opened(conn: Any, renewal_id: int, grievance_id: int, opened_at: datetime) -> None:
    """A complaint opened a grievance ticket (not a repeat of one that is open).

    On a renewal that had finished (issued or closed) the case is open again: ``case.reopened`` with
    the reason ``complaint``, once per ticket, so the collector takes back a credit it gave. On a renewal
    still under way nothing is stored here: the complaint hands the conversation to a person, which is
    reported as before, and the renewal can then finish only after a person hands it back.
    """
    if not enabled():
        return

    def work() -> None:
        renewal = _renewal(conn, renewal_id)
        scope = _scope(conn)
        if renewal is None or scope is None or renewal["state"] not in _FINAL_STATES:
            return
        record_id = f"{renewal['v2_renewal_id']}|complaint|grievance:{int(grievance_id)}|{clock.iso(opened_at)}"
        _emit(conn, scope, "case.reopened", record_id, opened_at,
              {"case_key": _case_key(scope, renewal), "reason": "complaint"})

    _guarded("case.reopened", conn, work)


def record_outside_renewal(
    conn: Any, renewal_id: int, *, closed_by: str, completed_at: datetime, person_involved: bool,
    basis: str = "issued", payment_confirmed_by: str | None = None,
) -> bool:
    """This product has learned that the policy was renewed outside this WhatsApp journey.

    ``closed_by`` says where: ``customer_process`` (the customer's own process; this product relays
    it as ``renewal.completed``) or ``voice`` (Ria Voice closed it on a call and reports it itself, so
    nothing is stored here). Either way the renewal is remembered as completed, so nothing this
    product does later reports it a second time. Returns True when this call recorded the completion;
    False when the renewal was already known to be completed, or events are off.

    The customer's outcome feed (``app.hd_events.outside_feed``, RR-155) calls it for every renewal its
    file lists, with ``customer_process``. It is the one entry point for that news.
    """
    if closed_by not in ("voice", "customer_process"):
        raise ValueError("closed_by must be voice or customer_process.")
    if not enabled():
        return False

    def work() -> bool:
        renewal = _renewal(conn, renewal_id)
        scope = _scope(conn)
        policy_key = _policy_key(scope, renewal) if scope is not None and renewal is not None else None
        if renewal is None or scope is None or policy_key is None:
            return False
        if conn.execute("SELECT 1 FROM policies WHERE renewal_id = ?", (int(renewal_id),)).fetchone():
            return False  # issued here: this product has reported it, or will not report it twice
        ref = str(renewal["v2_renewal_id"])
        moment = clock.to_ist(completed_at)
        if not outbox.mark_completed(conn, ref, closed_by, clock.iso(moment)):
            return False
        if closed_by == "customer_process":
            _emit(conn, scope, "renewal.completed", ref, moment, {
                "policy_key": policy_key,
                "closed_by": "customer_process",
                "completed_at": contract.timestamp(moment),
                "basis": basis,
                "person_involved": bool(person_involved),
                "payment_confirmed_by": payment_confirmed_by,
            })
        return True

    return bool(_guarded("renewal.completed", conn, work, False))
