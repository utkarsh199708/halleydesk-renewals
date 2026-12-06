"""The assistant's tools (PRD 11.6, rules R-1 and R-11, FR-17).

A ``ToolBox`` is bound to one renewal when it is made. No tool takes a renewal id, so a
tool call can only ever read the conversation's own renewal.

Six tools read: ``get_renewal``, ``get_quotes``, ``compare_quotes``, ``explain_price_change``,
``explain_term`` and ``get_status``. ``get_quotes`` (and the tools built on it) goes through
``app.quotes.store.current_quote_set``, which may store a quote set.

Two tools ask the engine for something and change nothing themselves: ``show_options`` (no
arguments: send the standard price card) and ``request_person(reason)`` (bring in a person).
They only record an intent on the ToolBox; the engine acts on it after the turn.

No tool chooses, confirms, pays, issues, opts out, changes a price or picks which insurers
are shown. Results never carry the owner's mobile number or email.
"""

from __future__ import annotations

from typing import Any, Callable

from app import audit, clock, db
from app.ai import kb
from app.config import get_settings
from app.quotes import catalog, compare, pricing, rules, store
from app.quotes.rules import as_record

COVER_TYPES = ["comprehensive", "own_damage", "third_party"]
ADDON_CODES = list(pricing.ADDON_ORDER)

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "get_renewal",
        "description": (
            "The facts of this owner's renewal: first name, vehicle, current insurer and cover, end date, days left, "
            "No Claim Bonus now and at renewal, claims in this policy year and the dealer. Never contact details."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_quotes",
        "description": (
            "Renewal prices from every insurer that answered, like for like: premium with its breakdown, insured value, "
            "add-ons, cashless at the dealer's workshop, claims-paid share and garages with their source labels, and the "
            "price-hold time. Leave both inputs out for the same cover as today."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "cover_type": {"type": "string", "enum": COVER_TYPES, "description": "Cover to price; default: today's cover."},
                "addons": {
                    "type": "array",
                    "items": {"type": "string", "enum": ADDON_CODES},
                    "description": "Add-ons to price; default: today's add-ons.",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "compare_quotes",
        "description": (
            "Computed comparison facts for the same cover as today: each option's premium, its rupee difference against "
            "the lowest premium and against the current insurer, cashless at the dealer's workshop, claims-paid share and "
            "garages, plus the lowest premium, highest claims-paid share and largest network overall. With no insurers "
            "given it compares the four shown first (the current insurer, then the three lowest premiums). Give sort "
            "(price, claims or garages) only when the owner said what matters most: the same options come back in that "
            "fixed order, none hidden."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "insurers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Insurer names as the owner wrote them, for example 'SBI General' or 'hdfc'.",
                },
                "sort": {
                    "type": "string",
                    "enum": ["price", "claims", "garages"],
                    "description": "What matters most: lowest price, claim service or garage network. Default: no re-order.",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "explain_price_change",
        "description": (
            "Why this year's premium from the current insurer differs from last year's, line by line (own damage, "
            "No Claim Bonus, add-ons, third party, GST). The line changes add up to the difference. generated is true "
            "when last year was estimated from the sample rate card; available is false when it cannot be worked out."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "explain_term",
        "description": (
            "A short knowledge note on an insurance term (for example IDV, NCB, zero dep, roadside assistance, third "
            "party, cashless garage, claims paid, or what happens when a policy lapses) in the reply language, with "
            "its source label and this owner's own figure for it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"term": {"type": "string", "description": "The term as the owner wrote it."}},
            "required": ["term"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_status",
        "description": (
            "Where this renewal stands: journey state, the insurer the owner chose (premium, breakdown, add-ons, insured "
            "value), the payment (status, amount, whether its link has expired), and the issued policy with its document "
            "link if there is one."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "show_options",
        "description": (
            "Ask the engine to send the standard price card (the fixed list of options) after this reply. Takes no "
            "input and selects nothing."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "request_person",
        "description": (
            "Ask the engine to hand this conversation to a person from the broker's team. Use it when the owner asks "
            "for one, mentions a claim the record does not show, or wants a change to the policy."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Why a person is needed, in a few plain words."}},
            "required": ["reason"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]
"""The eight tools as sent to the model: name, description, input_schema and strict."""

TOOL_NAMES = tuple(tool["name"] for tool in TOOL_SCHEMAS)
_SCHEMA_BY_NAME = {tool["name"]: tool["input_schema"] for tool in TOOL_SCHEMAS}
MAX_REASON = 200


class ToolError(Exception):
    """A tool was called with input it cannot use. Turned into an error dict by ``call``."""


def _check_input(name: str, args: Any) -> dict[str, Any]:
    """Validate input against the tool's schema: no unknown keys, required keys present, right types."""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ToolError("The input must be an object.")
    schema = _SCHEMA_BY_NAME[name]
    allowed = schema["properties"]
    unknown = [key for key in args if key not in allowed]
    if unknown:
        raise ToolError(f"Unknown input: {', '.join(sorted(unknown))}. This tool takes: {', '.join(allowed) or 'nothing'}.")
    missing = [key for key in schema["required"] if key not in args]
    if missing:
        raise ToolError(f"Missing input: {', '.join(missing)}.")
    for key, value in args.items():
        spec = allowed[key]
        if spec["type"] == "string":
            if not isinstance(value, str):
                raise ToolError(f"{key} must be text.")
            if "enum" in spec and value not in spec["enum"]:
                raise ToolError(f"{key} must be one of: {', '.join(spec['enum'])}.")
        elif spec["type"] == "array":
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ToolError(f"{key} must be a list of text values.")
            enum = spec["items"].get("enum")
            bad = [item for item in value if enum and item not in enum]
            if bad:
                raise ToolError(f"{key} has unknown values: {', '.join(bad)}. Allowed: {', '.join(enum)}.")
    return args


def _fmt_date(value: Any) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _figure(figure: Any) -> dict[str, Any] | None:
    if figure is None or figure.value is None:
        return None
    return {"value": figure.value, "label": figure.label or "sample figure"}


def find_insurers(text: str) -> list[str]:
    """Codes of every insurer named in free text, in the order they appear (longest alias wins on overlap)."""
    lowered = " " + "".join(ch if ch.isalnum() else " " for ch in (text or "").lower()) + " "
    hits: list[tuple[int, int, str]] = []
    for row in catalog.insurers():
        for alias in row["aliases"]:
            needle = " " + " ".join(alias.lower().split()) + " "
            start = lowered.find(needle)
            while start >= 0:
                hits.append((start, start + len(needle) - 1, row["code"]))
                start = lowered.find(needle, start + 1)
    hits.sort(key=lambda hit: (hit[0], -(hit[1] - hit[0])))
    codes: list[str] = []
    end = -1
    for start, stop, code in hits:
        if start < end:
            continue
        end = stop
        if code not in codes:
            codes.append(code)
    return codes


class ToolBox:
    """The tools for one renewal. Made per turn by the assistant; the engine reads the intents after.

    ``conn`` is the engine's autocommit connection (no transaction open). ``language`` is the
    reply language for knowledge notes. ``actor`` is the audit actor (``assistant`` for the
    model, ``simulated_assistant`` for the rule-based one).
    """

    def __init__(self, conn: Any, renewal_id: int, *, language: str = "en", actor: str = "assistant") -> None:
        self.conn = conn
        self.renewal_id = int(renewal_id)
        self.language = language
        self.actor = actor
        self.calls: list[dict[str, Any]] = []
        self.options_requested = False
        self.person_reason: str | None = None
        self._handlers: dict[str, Callable[..., dict[str, Any]]] = {
            "get_renewal": self.get_renewal,
            "get_quotes": self.get_quotes,
            "compare_quotes": self.compare_quotes,
            "explain_price_change": self.explain_price_change,
            "explain_term": self.explain_term,
            "get_status": self.get_status,
            "show_options": self.show_options,
            "request_person": self.request_person,
        }

    # ------------------------------------------------------------------ dispatch

    @property
    def intents(self) -> dict[str, Any]:
        """What the tools asked the engine for: ``{show_options, request_person}``."""
        return {"show_options": self.options_requested, "request_person": self.person_reason}

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        """Run one tool and return a JSON-ready dict; an unknown tool or bad input gives ``{"error": ...}``.

        Every call is recorded on ``self.calls`` as ``{name, input, result}`` and audited as ``tool_called``.
        """
        given = dict(args) if isinstance(args, dict) else ({} if args is None else {"_input": str(args)})
        handler = self._handlers.get(name)
        if handler is None:
            result: dict[str, Any] = {"error": f"Unknown tool {name!r}. Available tools: {', '.join(TOOL_NAMES)}."}
        else:
            try:
                checked = _check_input(name, args)
                result = handler(**checked)
            except ToolError as exc:
                result = {"error": str(exc)}
            except (LookupError, ValueError) as exc:
                result = {"error": f"The tool could not answer: {exc}"}
        result = _plain(result)
        from app.engine import cards_tata  # RR-12: with RENEWALS_TATA_FIT on, no figure without a source reaches the assistant

        result = cards_tata.for_the_assistant(result, self.language)
        self.calls.append({"name": str(name), "input": _plain(given), "result": result})
        audit.record(self.conn, self.renewal_id, self.actor, "tool_called",
                     {"name": str(name), "input": _plain(given), "ok": "error" not in result})
        return result

    # ------------------------------------------------------------------ shared reads

    def _row(self) -> Any:
        row = self.conn.execute("SELECT * FROM renewals WHERE id = ?", (self.renewal_id,)).fetchone()
        if row is None:
            raise LookupError("this conversation has no renewal record")
        return row

    def _record(self) -> Any:
        return as_record(db.from_json(self._row()["record"]))

    def _quote_set(self, cover_type: str | None = None, addons: list[str] | None = None) -> Any:
        with db.transaction(self.conn):
            return store.current_quote_set(self.conn, self.renewal_id, cover_type=cover_type, addons=addons)

    # ------------------------------------------------------------------ the six reads

    def get_renewal(self) -> dict[str, Any]:
        """The renewal's facts. Never the mobile number or email."""
        row = self._row()
        rec = as_record(db.from_json(row["record"]))
        today = clock.today()
        policy, vehicle = rec.policy, rec.vehicle
        return {
            "owner_first_name": row["owner_first_name"],
            "vehicle": {
                "make": vehicle.make, "model": vehicle.model, "variant": vehicle.variant, "fuel": vehicle.fuel,
                "manufacture_year": vehicle.manufacture_year, "registration_number": vehicle.registration_number,
            },
            "current_insurer": {"code": policy.insurer_code, "name": catalog.insurer_name(policy.insurer_code)},
            "cover_type": policy.cover_type,
            "addons": list(policy.addons),
            "insured_value_now": policy.idv,
            "end_date": policy.expiry_date.isoformat(),
            "days_left": (policy.expiry_date - today).days,
            "lapsed": rules.is_lapsed(rec, today),
            "ncb_percent_now": policy.ncb_percent,
            "ncb_percent_at_renewal": rules.renewal_ncb(rec, today),
            "claims_in_term": policy.claims_in_term,
            "last_claim_month": policy.last_claim_month,
            "financier_on_policy": policy.financier,
            "dealer_name": rec.dealer.dealer_name,
        }

    def get_quotes(self, cover_type: str | None = None, addons: list[str] | None = None) -> dict[str, Any]:
        """One row per insurer that answered, current insurer first, then premium low to high."""
        rec = self._record()
        quote_set = self._quote_set(cover_type, addons)
        show_facts = get_settings().show_service_facts
        rows = []
        for quote in compare.order(quote_set, rec.policy.insurer_code):
            item: dict[str, Any] = {
                "insurer_code": quote.insurer_code,
                "insurer_name": quote.insurer_name,
                "is_current_insurer": quote.insurer_code == rec.policy.insurer_code,
                "premium": int(quote.premium.total or 0),
                "breakdown": {
                    "own_damage": quote.premium.own_damage, "ncb_discount": quote.premium.ncb_discount,
                    "addons": quote.premium.addons, "third_party": quote.premium.third_party,
                    "net": quote.premium.net, "gst": quote.premium.gst, "total": quote.premium.total,
                    "addon_lines": dict(quote.premium.addon_lines),
                },
                "idv": quote.idv,
                "addons": list(quote.addons),
                "ncb_percent": quote.ncb_percent,
            }
            if quote.cashless_at_dealer_workshop is not None:
                item["cashless_at_dealer_workshop"] = bool(quote.cashless_at_dealer_workshop)
            if show_facts:
                for key, figure in (("claims_paid", quote.claims_paid), ("garages", quote.garages)):
                    view = _figure(figure)
                    if view is not None:
                        item[key] = view
            rows.append(item)
        lowest = min((row["premium"] for row in rows), default=None)
        return {
            "cover_type": quote_set.cover_type,
            "addons": list(quote_set.addons),
            "idv": quote_set.idv,
            "ncb_percent": quote_set.ncb_percent,
            "period_start": _fmt_date(quote_set.period_start),
            "period_end": _fmt_date(quote_set.period_end),
            "price_held_until": clock.iso(quote_set.valid_until) if quote_set.valid_until else None,
            "answered": len(rows),
            "panel_size": len(rows) + len(quote_set.unanswered),
            "unanswered": [catalog.insurer_name(code) for code in quote_set.unanswered],
            "lowest_label": compare.LABEL_LOWEST_ANSWERED if quote_set.unanswered else compare.LABEL_LOWEST,
            "lowest_premium": lowest,
            "dealer_name": rec.dealer.dealer_name,
            "prices_note": "Sample prices from the demo rate card, including GST.",
            "quotes": rows,
        }

    def compare_quotes(self, insurers: list[str] | None = None, sort: str | None = None) -> dict[str, Any]:
        """The facts of ``app.quotes.compare.compare`` for the named insurers, or the four shown first."""
        rec = self._record()
        quote_set = self._quote_set()
        unknown: list[str] = []
        if insurers:
            codes: list[str] = []
            for name in insurers:
                code = name if catalog.insurer(name) else None
                found = [code] if code else find_insurers(name)
                if not found:
                    unknown.append(name)
                for item in found:
                    if item not in codes:
                        codes.append(item)
            selection = "named"
        else:
            codes = [q.insurer_code for q in compare.shortlist(quote_set, rec.policy.insurer_code)]
            selection = "shortlist: your current insurer, then the three lowest premiums"
        facts = compare.compare(quote_set, rec, codes)
        for option in facts["options"]:
            option.pop("quote_id", None)
        answered_codes = {q.insurer_code for q in quote_set.quotes}
        facts["not_answered"] = [catalog.insurer_name(code) for code in codes if code not in answered_codes]
        facts["unknown_insurers"] = unknown
        facts["selection"] = selection
        facts["same_cover"] = True
        if sort is not None:  # RR-15: the owner's one answer; the same options in one fixed order, none dropped
            from app.engine import cards_choose

            position = {q.insurer_code: i for i, q in enumerate(cards_choose.sort_quotes(
                quote_set, sort, service_facts=facts["show_service_facts"]))}
            facts["options"].sort(key=lambda option: position[option["insurer_code"]])
            facts["sorted_by"] = sort if facts["show_service_facts"] else "price"

        overall = compare.compare(quote_set, rec)["options"]
        def leaders(label: str) -> list[dict[str, Any]]:
            out = []
            for option in overall:
                if label in option["labels"]:
                    view = {"insurer_name": option["insurer_name"], "premium": option["premium"]}
                    if label == compare.LABEL_CLAIMS and "claims_paid" in option:
                        view["claims_paid"] = option["claims_paid"]
                    if label == compare.LABEL_GARAGES and "garages" in option:
                        view["garages"] = option["garages"]
                    out.append(view)
            return out

        facts["lowest_overall"] = leaders(facts["lowest_label"])
        facts["highest_claims_paid_overall"] = leaders(compare.LABEL_CLAIMS)
        facts["largest_network_overall"] = leaders(compare.LABEL_GARAGES)
        if facts["workshop_list_known"]:
            facts["cashless_at_dealer_workshop_overall"] = [
                option["insurer_name"] for option in overall if option.get("cashless_at_dealer_workshop")
            ]
        if len(facts["options"]) == 2:
            first, second = facts["options"]
            facts["difference_between_the_two"] = {
                "cheaper": first["insurer_name"] if first["premium"] <= second["premium"] else second["insurer_name"],
                "amount": abs(first["premium"] - second["premium"]),
            }
        return facts

    def explain_price_change(self) -> dict[str, Any]:
        """Line items between last year and this year for the current insurer (``available`` false when unknown)."""
        rec = self._record()
        result = compare.explain_price_change(rec, self._quote_set())
        if result.get("available"):
            result["claims_in_term"] = rec.policy.claims_in_term
            result["last_claim_month"] = rec.policy.last_claim_month
            if result.get("generated"):
                result["note"] = "Last year's figures are estimated from the sample rate card."
        return result

    def explain_term(self, term: str) -> dict[str, Any]:
        """A knowledge note in the reply language, plus this owner's own figure for that term when there is one."""
        note = kb.explain(term, self.language)
        if not note.get("found"):
            return {"found": False, "term": term, "known_terms": list(kb.TERMS)}
        key = note["term"]
        result: dict[str, Any] = dict(note)
        rec = self._record()
        if key in pricing.ADDON_TABLE:
            quote_set = self._quote_set()
            current = next((q for q in quote_set.quotes if q.insurer_code == rec.policy.insurer_code), None)
            if current is not None and key in current.premium.addon_lines:
                result["your_figure"] = {
                    "addon": key, "insurer_name": current.insurer_name,
                    "price_before_gst": current.premium.addon_lines[key],
                }
            else:
                result["your_figure"] = {"addon": key, "included_in_your_quote": False}
        elif key == "idv":
            result["your_figure"] = {"insured_value_now": rec.policy.idv, "insured_value_at_renewal": self._quote_set().idv}
        elif key == "ncb":
            result["your_figure"] = {
                "ncb_percent_now": rec.policy.ncb_percent, "ncb_percent_at_renewal": rules.renewal_ncb(rec, clock.today()),
                "claims_in_term": rec.policy.claims_in_term,
            }
        elif key == "lapse":
            from app.quotes import ncb_rescue

            today = clock.today()
            view = ncb_rescue.facts(rec, today=today)
            result["your_figure"] = {
                "policy_end_date": rec.policy.expiry_date.isoformat(),
                "days_left": (rec.policy.expiry_date - today).days,
                "lapsed": rules.is_lapsed(rec, today),
                "bonus_kept_if_renewed_within_days_of_the_end_date": view["grace_days"],
                "days_until_ncb_loss": view["days_until_ncb_loss"],
                "ncb_rupees_at_stake": view["ncb_rupees_at_stake"],
                "vehicle_class": view["vehicle_class"],
                "ncb_loss_date": view["ncb_loss_date"],
            }
        return result

    def get_status(self) -> dict[str, Any]:
        """Journey state, the chosen insurer, payment status and the issued policy, if any."""
        row = self._row()
        result: dict[str, Any] = {
            "state": row["state"],
            "closed_reason": row["closed_reason"],
            "handled_by": row["handled_by"],
            "opted_out": row["opted_out_at"] is not None,
            "chosen": None,
            "payment": None,
            "policy": None,
        }
        if row["chosen_quote_id"]:
            quote = store.get_quote(self.conn, row["chosen_quote_id"])
            if quote is not None:
                result["chosen"] = {
                    "insurer_name": quote.insurer_name, "premium": int(quote.premium.total or 0),
                    "cover_type": quote.cover_type, "addons": list(quote.addons), "idv": quote.idv,
                    "ncb_percent": quote.ncb_percent,
                    "breakdown": {
                        "own_damage": quote.premium.own_damage, "ncb_discount": quote.premium.ncb_discount,
                        "addons": quote.premium.addons, "third_party": quote.premium.third_party,
                        "net": quote.premium.net, "gst": quote.premium.gst, "total": quote.premium.total,
                        "addon_lines": dict(quote.premium.addon_lines),
                    },
                }
        payment = self.conn.execute(
            "SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (self.renewal_id,)
        ).fetchone()
        if payment is not None:
            expires = clock.parse(payment["link_expires_at"])
            result["payment"] = {
                "status": payment["status"], "amount": payment["amount"],
                "insurer_name": catalog.insurer_name(payment["insurer_code"]), "attempts": payment["attempts"],
                "link_expires_at": payment["link_expires_at"], "paid_at": payment["paid_at"],
                "link_expired": payment["status"] != "paid" and expires is not None and expires <= clock.now(),
            }
        policy = self.conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (self.renewal_id,)).fetchone()
        if policy is not None:
            data = db.from_json(policy["policy"], {})
            view = {key: data.get(key) for key in ("policy_number", "insurer_name", "cover_type", "start_date", "end_date")}
            view["issued_at"] = policy["issued_at"]
            try:
                from app.api.policy import pdf_link

                view["document_link"] = pdf_link(policy["id"])
            except Exception:  # the link cannot be signed here; the owner already has the document
                view["document_link"] = None
            result["policy"] = view
        return result

    # ------------------------------------------------------------------ the two requests

    def show_options(self) -> dict[str, Any]:
        """Record a request for the standard price card. Changes nothing else."""
        self.options_requested = True
        return {"ok": True, "note": "The standard price card will be sent after your reply."}

    def request_person(self, reason: str) -> dict[str, Any]:
        """Record a request for a person, with the reason. Changes nothing else."""
        reason = " ".join(str(reason).split())[:MAX_REASON] or "the owner needs a person"
        self.person_reason = reason
        return {"ok": True, "note": "A person from the team will be asked to help.", "reason": reason}

    def withdraw_person(self, note: str) -> None:
        """Code decided that nobody is asked after all (the owner only asked a question): drop the request,
        and make the recorded ``request_person`` calls say so, because the console shows them with the reply."""
        self.person_reason = None
        for call in self.calls:
            if call["name"] == "request_person" and call["result"].get("ok") is True:
                call["result"] = {"ok": False, "note": note, "reason": call["result"].get("reason")}


def _plain(value: Any) -> Any:
    """A JSON-ready copy: dates and other objects become text."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float, str)):
        # A value that came out of a tracked result (app.ai.claims.track) goes back in as a plain one.
        return int(value) if isinstance(value, int) else (float(value) if isinstance(value, float) else str(value))
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)
