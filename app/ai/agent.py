"""The Claude assistant: our own tool loop on the Anthropic Messages API (PRD 11.6, D-14, FR-18, FR-25, FR-60).

One turn, in order:

1. Load the stored history of this renewal. If it was made under another prompt, tool list or
   model (its key differs from ``prompt.history_key()``), drop it and start fresh.
2. Send the history, the owner's message and a system message with the turn context. The system
   prompt and the tool list are the same objects on every request, so the cached prefix and the
   model's stored reasoning stay valid.
3. While the model asks for tools, run every requested tool through the ``ToolBox`` (bound to
   this renewal) and return all results in one user message. At most six tool rounds. When the
   model has written its reply and, in the same step, asked only for the price card or a person
   (those two tools return nothing it needs), the turn ends there: the results are stored with
   the history and no further model call is made.
4. Check the draft with ``grounding.verify`` (figures, wording, and the language of the turn).
   The draft may state a figure by reference (``{{get_quotes[SBI General].premium}}``): code fills
   it in from the tool results of this conversation, and what the owner is sent is the filled-in
   text (``Verdict.text``), never the draft with its braces. A failed draft gets one retry that
   names the offending text. A second failure is replaced by the simulated assistant's reply; when
   the figures or the wording failed, a person is asked to help as well (PRD 4.8).
5. A refusal, a cut-off reply, any SDK error or a timeout gives the simulated assistant's reply
   for the same message, labelled as such. Nothing is ever sent to the owner before the turn
   ends, so a fallback is always clean.

A reply that tells the owner the price card is "just below" counts as the request for it, whether
or not the model also called ``show_options``: the engine then sends the card, so the sentence the
owner reads is true. (The live rehearsal of 26 Nov 2026 produced such a reply with no tool call.)
This is the same request rule R-1 already allows, and it is skipped when a person was asked for.

The same holds for a person. A reply that tells the owner a person has been asked counts as the
request for one, whether or not the model called ``request_person``: the owner must never be told
that somebody is coming when nobody was asked (a live check of 26 Nov 2026 produced such a reply
on the demo's loan message, one time in five). A sentence that says what a tap would do ("Tap Talk
to a person and a member of the team will call you") is an instruction, not such a reply; a
handoff that is said to be done stays one when the sentence goes on about a tap or a later time
("I've asked a member of the team to call you, so there is no need to tap anything", "... they
will call you once you are free"). And a
message that ASKS FOR a change to the policy itself (the bank's name, an endorsement, a refund: an
instruction or a wish, read by ``simulated.policy_change_reason``) hands the conversation to a
person whoever answered, as PRD 4.8 lists it; the model's own sentence explains why. When code
makes that handoff and the draft offers a person or asks whether the owner wants one, the draft is
not sent: the owner would read an offer and, right after it, "I've asked a member of the team".
The fixed reply that says why this needs a person goes out instead (``_replace_offer``).

A question that only mentions such a thing ("Can the bank's name be removed later, after
renewal?", "Is a refund possible if I cancel my policy?"; read by
``simulated.only_asks_about_a_change``) asks for nothing, so nothing is handed over on it, by
code or by the model: the owner made no request, and a handoff pauses the buttons and the pay
link. A draft that asks for a person there, or says that one was asked, is sent back once like
any failed draft, with a note that says so, and the request is withdrawn (the recorded tool call
then reads "not passed on"). A second such draft is replaced by the fixed reply that says a person
can answer and how to ask for one (``_answer_without_handoff``). A live check of 26 Nov 2026 saw
the model hand over five of six such questions, one of them with the reason "Owner asks to remove
the bank's name".

Before the first request code reads two things for the model, as ordinary tool calls of the
turn, and states them in the turn context: once an insurer is chosen, ``get_status`` (the chosen
quote and the payment), so that a question about "this" is answered about the chosen quote; and
for "which one should I take?", ``compare_quotes`` for the options on the price card. A reply to
that question that names the options that are cashless at the dealer's workshop must name every
such option on the card; a draft that leaves one out is sent back once like any failed draft,
and a second such draft is replaced by the fixed reply (no person is asked for that alone).

One rolling cache breakpoint covers the messages of every request (RR-92), next to the marker on the system
block: the stored history and the tool results of the turn so far are read from the cache, and only what is new is
sent as uncached input. The second request of a turn starts with the first one's messages, so it reads their prefix.
By default (``HISTORY_CACHE = "automatic"``) it is the service's own top-level ``cache_control``, which marks the last
cacheable block of whatever is sent, so no message is touched. ``"blocks"`` puts the marker on the last content block
of a copy of the messages instead (``_with_history_marker``). Either way the marker is never stored (a save strips any
that got in) and ``history_key()`` does not change. At most four markers go out (two do). If the service refuses a
request that carries it and the refusal names ``cache_control``, no marker is sent again until the process restarts
(``_history_cache_refused``), so that refusal costs one reset of the history at most and never a conversation that
cannot continue; any other 400 is handled as before and leaves the marker on. Markers found in stored messages are
not sent. The share of the prompt read from the cache is recorded with each turn, as numbers.

The history is append-only: what is stored only ever grows, and the assistant's content blocks
are stored exactly as returned, thinking blocks included. Two things are never stored because
they could not be sent back: a final response that holds no text (only thinking), and the
in-flight messages of a turn that fell back (that turn is noted instead as the owner's message
and the reply the owner was given). Every turn ends with
``app.ai.record_outcome``. Logs carry renewal ids, token counts and latency: never message text,
phone numbers or the key. The key is read by the SDK from ``ANTHROPIC_API_KEY`` and nowhere else.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Callable

import anthropic

from app import ai, audit, db
from app.ai import grounding, prompt
from app.ai.tools import TOOL_SCHEMAS, ToolBox
from app.config import get_settings
from app.models import AssistantReply, TurnContext

log = logging.getLogger("renewals.assistant")

MAX_TOKENS = 8000          # thinking counts toward this
MAX_TOOL_ROUNDS = 6
REQUEST_TIMEOUT_S = 20.0
SDK_RETRIES = 1
TURN_TIMEOUT_S = 40.0
MAX_TURNS = 60             # no old turns are cut, so a very long chat goes to a person
EFFORTS = ("low", "medium", "high", "xhigh", "max")
AUDIT_ACTOR = "assistant"
MAX_CACHE_MARKERS = 4      # the service's limit on cache_control markers in one request
HISTORY_CACHE = "automatic"   # "automatic": top-level cache_control, messages untouched; "blocks": marker on the last block
CACHE_MARK = {"type": "ephemeral"}   # the default 5-minute lifetime: owners reply within minutes in a live chat
UNCACHEABLE_BLOCKS = ("thinking", "redacted_thinking")

SYSTEM_BLOCKS: list[dict[str, Any]] = [
    {"type": "text", "text": prompt.SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
]
"""The demo tenant's system prompt, retained as the compatibility default."""


def _system_blocks() -> list[dict[str, Any]]:
    """The active tenant's prompt as one cacheable text block."""
    system_prompt = prompt.build_system_prompt(get_settings().partner_name)
    if system_prompt == prompt.SYSTEM_PROMPT:
        return SYSTEM_BLOCKS
    return [{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}]

REQUEST_TOOLS = ("show_options", "request_person")
"""The two tools that only pass a request to the engine; their results carry nothing the model needs."""

CARD_BELOW = re.compile(
    r"\b(card|list)\b[^.?!\n]{0,60}\b(below|neeche|niche)\b|\b(below|neeche|niche)\b[^.?!\n]{0,60}\b(card|list)\b",
    re.I,
)
"""A sentence that tells the owner the price card or list is below this reply, in English or Hinglish."""

_GAVE = r"d[i]y[ae]"  # a Hindi past-tense form, written as a pattern: see app/engine/consent.py
PERSON_ASKED = re.compile(
    # "I've asked a person from the team", "I have passed this on to the team", "I'm bringing in a colleague"
    r"\bI(?:'ve|’ve| have)\s+(?:now\s+|just\s+|already\s+|also\s+)?(?:asked|requested|flagged|alerted|notified|informed|"
    r"looped\s+in|brought\s+in|passed|sent|forwarded|raised|escalated|handed|let|told|contacted)\b[^.?!\n]{0,80}"
    r"\b(?:person|someone|somebody|team|member|colleague|agent|executive|human|staff|on)\b"
    r"|\bI(?:'m|’m| am)\s+(?:now\s+)?(?:asking|bringing\s+in|looping\s+in|passing|handing|connecting|transferring|getting)\b"
    r"[^.?!\n]{0,60}\b(?:person|someone|somebody|team|member|colleague|human|staff)\b"
    r"|\bI(?:'ll|’ll| will)\s+(?:now\s+)?(?:ask|get|bring\s+in|loop\s+in|pass|hand|connect|transfer)\b[^.?!\n]{0,60}"
    r"\b(?:person|someone|somebody|team|member|colleague|human|staff)\b"
    # "A person from the team will contact you", "someone from the team has been asked"
    r"|\b(?:person|someone|somebody|member|colleague|team)\b[^.?!\n]{0,40}\b(?:has\s+been\s+(?:asked|notified|informed|told)|"
    r"is\s+being\s+asked|will\s+(?:now\s+)?(?:contact|call|message|reach|get\s+back|be\s+in\s+touch|help|take\s+(?:it|this|over)|"
    r"pick\s+(?:it|this)\s+up|reply))\b"
    r"|\b(?:passed|handed|forwarded|escalated)\s+(?:it|this|you|your\s+request|the\s+conversation|the\s+chat)\s+(?:on\s+|over\s+)?to\b"
    # the same in Roman-script Hindi: "maine team ke ek person ko bola hai", "maine aapki request team ko bhej di hai"
    # (the sentence must name the team or a person: "maine aapko price card bhej di hai" is no handoff)
    r"|\bmaine\b(?=[^.?!\n]{0,90}\b(?:team|person|member|colleague|executive|agent|staff|insaan|vyakti)\b)[^.?!\n]{0,90}"
    r"\b(?:bola\s+hai|kaha\s+hai|bula\s+liya|bulaya\s+hai|request\s+ki\s+hai|madad\s+maang\w*|"
    r"(?:bol|keh|bata|bhej|pahuncha|forward\s+kar|inform\s+kar|request\s+kar)\s+(?:de\s+)?(?:di|" + _GAVE + r")\b|"
    r"(?:request|baat|sawaal|sawal|message|jaankari)\s+de\s+(?:di|" + _GAVE + r")\b)"  # "... ko aapki request de di hai"
    # "team ka koi member aapse baat karega", "team aapko call karegi"
    r"|\b(?:person|team|member|vyakti)\b[^.?!\n]{0,40}\b(?:(?:sampark|contact|call|phone|message|madad|baat|reply)\s+"
    r"kar(?:enge|egi|ega|engi)|(?:jawab|reply)\s+d(?:enge|egi|ega|engi))\b",
    re.I,
)
"""A sentence that tells the owner a person has been asked, or will be in touch. An offer is not one."""
ONLY_AN_OFFER = re.compile(
    r"\bif\b|\bwould\s+you\b|\bshall\s+I\b|\bshould\s+I\b|\bdo\s+you\s+want\b|\bwant\s+me\s+to\b|\blet\s+me\s+know\b|"
    r"\bjust\s+(?:say|ask|type)\b|\bchah(?:ein|en|e|te|ti)\b|\bagar\b|\?|"
    # an instruction to the owner: "Tap Talk to a person and ...", "... once you tap ...", "When you tap ..., I'll ask ..."
    r"\btap\b|\bpress\b|\bbutton\b|\b(?:when|once|after|as\s+soon\s+as)\s+you\b|\bjab\s+aap\b|"
    # the same in Roman-script Hindi
    r"\bagr\b|\byadi\b",
    re.I,
)
"""Words that make such a sentence an offer ("If you'd like, I'll ask a person"), a question, or an
instruction that says what a tap would do ("Tap Talk to a person and a member of the team will call you")."""
ONLY_IF_HINGLISH = re.compile(
    # a clause that ends in "toh" after a word that states a wish or a condition: "aap chaho toh", "zaroorat ho toh",
    # "aap kahein toh", "zaroorat pade toh" (not "kaam ho to jayega", and not "..., toh maine team ko bol di hai")
    r"\b(?:chah(?:ein|en|e|te|ti|o|iye|enge|oge)|ho|hon|pade|kah(?:ein|en|enge|o|iye)|bol(?:ein|en|enge|o|iye)|"
    r"bata(?:iye|yiye|yein)|likh(?:iye|ein|enge)|bhej(?:iye|ein|enge))\s+toh?\b"
    r"(?!\s+(?:maine|ja\w*|gay\w*|chuk\w*|rah\w*|sakt\w*)\b)"
    # an instruction to the owner: "Talk to a person dabaiye aur ...", "... dabane par ...", "person likhiye",
    # "likh kar bhejiye", "bataiye" (not "dabaya hai", "dabaav", "likh kar bhej di hai")
    r"|\bdaba(?:iye|yein|ein|o|yenge|enge|ne\s+par|ne\s+se|kar)\b"
    r"|\blikh(?:iye|ein|\s+kar\s+bhej(?:iye|ein|o|na))\b|\bbata(?:iye|yiye|yein)\b|\bboliye\b|\bkahiye\b",
    re.I,
)
"""A condition or an instruction in Roman-script Hindi with no "agar". It makes an offer of what comes AFTER it:
"Aap chaho toh team ka ek person aapko call karega", "Talk to a person dabaiye aur team ka ek member aapko
call karega". So it is read only up to the end of the words that say a person is coming: after them it is about
something else ("Team ka ek person aapko call karega, kuch aur ho toh bataiye")."""
THEREFORE_HINGLISH = re.compile(r"\b(?:isliye|isiliye|is\s+liye|is\s+wajah\s+se|maine)\b", re.I)
"""After the condition, a word that states the handoff as a fact: "Claim ka sawaal ho toh team hi bata sakti hai,
isliye team ka ek person aapko call karega", "..., maine team ke ek person ko bol di hai"."""
NOT_AN_INSTRUCTION = re.compile(
    # "so there is no need to tap anything", "you do not need to press any button", "nothing to tap for now"
    r"\b(?:no\s+need|nothing|not\s+need|n't\s+need|n’t\s+need|need\s+not|not\s+have|n't\s+have|n’t\s+have|without)\b"
    r"[^.?!\n,;:]{0,25}\b(?:tap\w*|press\w*|buttons?)\b(?:\s+(?:any|a|the)\s+buttons?\b)?"
    # "once you are free", "after you renew": a later time, not something the owner has to do in the chat
    r"|\b(?:when|once|after|as\s+soon\s+as)\s+you\s+(?!(?:tap|press|click|choose|select|type|reply|say|ask|send|use|hit)\b)"
    # "aapko kuch dabane ki zaroorat nahi hai"
    r"|\bdaba\w*(?:\s+ki)?\s+(?:zaroorat|zarurat|jarurat)\s+nah(?:i|in)\b",
    re.I,
)
"""Words that only look like such an instruction. A handoff that is said to be done stays one when the sentence
goes on with them: "I've asked a member of the team to call you, so there is no need to tap anything", "I've
asked a person from the team, and they will call you once you are free"."""
_BRING_IN = r"(?:ask|request|get|bring\s+in|connect|loop\s+in|arrange|contact|call|have)"
OFFER_OF_A_PERSON = re.compile(
    r"^(?=.*\b(?:person|someone|somebody|team|member|colleague|agent|executive|human|staff|them|they)\b)(?:.*\b(?:"
    # "Would you like me to ask them ...?", "Shall I ask a person ...?", "I can ask a person from the team"
    r"(?:would\s+you\s+like|do\s+you\s+want|want)\s+me\s+to\s+" + _BRING_IN + r"\b"
    r"|(?:shall|should)\s+I\s+" + _BRING_IN + r"\b"
    r"|I\s+(?:can|could)\s+(?:also\s+|always\s+|still\s+)?" + _BRING_IN + r"\b"
    r"|if\s+you(?:'d|’d|\s+would)?\s+(?:like|want|prefer|wish)\b[^.?!\n]{0,40}\b" + _BRING_IN + r"\b"
    r"|would\s+you\s+like\s+(?:a\s+person|someone|somebody|the\s+team|a\s+call|to\s+(?:talk|speak))\b"
    # "Chahein toh main team ke ek person ko bula sakti hoon"
    r"|(?:chah(?:ein|en|e|te|ti)|agar)\b[^.?!\n]{0,70}\b(?:bula\w*|baat|call|connect)\b"
    r"|\b(?:bula|baat\s+kar(?:a|wa)|connect\s+kar(?:a|wa)?)\w*\s+sakt[ie]\s+h(?:oon|un|u|ai|ain)\b"
    r"))",
    re.I | re.S,
)
"""A sentence that offers to bring a person in ("Would you like me to ask them to contact you?", "If you'd
like, I can ask a person from the team"). "Outside what I can do here, so I've passed your request to a
person" is not one: the words that offer must be the ones that ask."""

RETRY_NOTE = "(Automatic check: the draft above was not sent to the owner.)"
REASON_BLOCKED = "the assistant's answer failed the figure check twice"
REASON_SAID_SO = "the assistant told the owner that a person has been asked"
REASON_OFFER = "the draft offered a person where the owner's request already goes to one"
REASON_QUESTION = "the draft handed a question to a person, and the owner had asked for nothing"
QUESTION_WHY = (
    "The owner asked a question. They did not ask for a change to the policy and did not ask for a person, so the "
    "conversation is not handed over: no person has been asked, and a request_person call in this turn was not passed on."
)
QUESTION_HOW = (
    "Answer with what your tools hold. Say plainly what you cannot answer here and that a person from the team can "
    'answer it, and offer one ("I can ask a person from the team if you\'d like"). Do not call request_person. Do not '
    "write that a person has been asked or will be in touch, or that anything was passed on, and do not call the "
    "question a request."
)
QUESTION_FEEDBACK = "\n".join([
    "Your draft was not sent to the owner, because it did not pass the automatic check.",
    QUESTION_WHY,
    "Write the reply again as one chat message, in the language the turn context names. " + QUESTION_HOW,
])
NOT_PASSED_ON = "Not passed on: the owner asked a question and asked for no change and no person."
FINISHED_STATES = ("paid", "issued", "closed")
REASON_TOO_LONG = f"the conversation reached {MAX_TURNS} assistant turns"
PERSON_OFFER = {
    "en": "If you'd like, I can ask a person from the team to help.",
    "hinglish": "Chahein toh main team ke ek person ko madad ke liye bula sakti hoon.",
}

_history_cache_refused = False
"""Set when the service answered 400 to a request that carried the history marker: none is sent after that."""

# One SDK client per event loop: the web app has one loop, tests and scripts bring their own.
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Any]" = weakref.WeakKeyDictionary()
_fallback_assistant: Any = None


def default_client_factory() -> Any:
    """The SDK client for the running event loop. The SDK reads ``ANTHROPIC_API_KEY`` itself."""
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None:
        client = anthropic.AsyncAnthropic(timeout=REQUEST_TIMEOUT_S, max_retries=SDK_RETRIES)
        _clients[loop] = client
    return client


def _effort() -> str:
    """The effort level to send: the setting when it is a real level, else ``low``."""
    effort = get_settings().llm_effort
    return effort if effort in EFFORTS else "low"


async def warm_up(client_factory: Callable[[], Any] | None = None) -> bool:
    """Open the connection to the model and write the prompt cache before an owner is waiting.

    Sends the frozen system prompt and tool list with ``max_tokens=0``: the service stores the
    cached prefix and returns at once, with no reply and no output tokens. The first real turn
    after a quiet spell is several seconds slower without this. Returns False, and never raises,
    when the call fails. Nothing here is required for a turn to work.
    """
    started = time.monotonic()
    try:
        client = (client_factory or default_client_factory)()
        response = await asyncio.wait_for(
            client.messages.create(
                model=get_settings().llm_model,
                max_tokens=0,
                output_config={"effort": _effort()},
                system=_system_blocks(),
                tools=TOOL_SCHEMAS,
                messages=[{"role": "user", "content": "Hello"}],
            ),
            timeout=REQUEST_TIMEOUT_S,
        )
    except Exception as error:
        log.warning("assistant warm-up failed: reason=%s", _error_reason(error))
        return False
    usage = getattr(response, "usage", None)
    log.info(
        "assistant warm-up: cache_read_tokens=%s cache_write_tokens=%s latency_ms=%s",
        int(getattr(usage, "cache_read_input_tokens", 0) or 0), int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
        int((time.monotonic() - started) * 1000),
    )
    return True


def _simulated() -> Any:
    """The rule-based assistant that answers when the model cannot."""
    global _fallback_assistant
    if _fallback_assistant is None:
        from app.ai.simulated import SimulatedAssistant

        _fallback_assistant = SimulatedAssistant()
    return _fallback_assistant


@dataclass
class _Stats:
    """What one turn cost. Numbers only: this is what gets logged."""

    requests: int = 0
    tool_rounds: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_markers: int = 0   # cache_control markers in the last request sent (system block included)
    draft_retried: bool = False
    history_reset: bool = False
    model: str | None = None
    drafts: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)  # per request: the stop reason and the block types

    def add(self, response: Any) -> None:
        self.requests += 1
        kinds = ",".join(str(getattr(block, "type", "?")) for block in (getattr(response, "content", None) or []))
        self.trace.append(f"{getattr(response, 'stop_reason', None)}[{kinds}]")
        self.model = getattr(response, "model", None) or self.model
        usage = getattr(response, "usage", None)
        self.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
        self.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
        self.cache_read_tokens += int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        self.cache_write_tokens += int(getattr(usage, "cache_creation_input_tokens", 0) or 0)


def cache_read_share(input_tokens: int, cache_read_tokens: int) -> float:
    """The share of the prompt read from the cache: read / (uncached input + read). Numbers only; 0.0 when none."""
    total = int(input_tokens) + int(cache_read_tokens)
    return round(int(cache_read_tokens) / total, 4) if total > 0 else 0.0


def cache_read_share_all(input_tokens: int, cache_read_tokens: int, cache_write_tokens: int) -> float:
    """The same share with cache writes counted as prompt too: read / (uncached input + read + written)."""
    return cache_read_share(int(input_tokens) + int(cache_write_tokens), cache_read_tokens)


def _names_cache_control(error: BaseException) -> bool:
    """Does a refusal say that the cache marker is the problem? Looks at the message and the error body only."""
    parts = [str(getattr(error, "message", "") or ""), json.dumps(getattr(error, "body", None), default=str)]
    return any("cache_control" in part for part in parts)


def _count_cache_markers(value: Any) -> int:
    """How many ``cache_control`` markers a request part holds, wherever they sit."""
    if isinstance(value, dict):
        return int("cache_control" in value) + sum(_count_cache_markers(item) for item in value.values())
    if isinstance(value, list):
        return sum(_count_cache_markers(item) for item in value)
    return 0


def _strip_block(block: Any) -> Any:
    """A content block without its ``cache_control``. Only the block itself and the blocks inside a tool result are
    looked at: a tool call's ``input`` is the model's own and is kept exactly as it was."""
    if not isinstance(block, dict):
        return block
    clean = {key: item for key, item in block.items() if key != "cache_control"}
    if clean.get("type") == "tool_result" and isinstance(clean.get("content"), list):
        clean["content"] = [_strip_block(item) for item in clean["content"]]
    return clean


def _strip_cache_control(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A copy of a message list with every content block's ``cache_control`` removed. The marker is a property of
    one request, never of the history; clean messages come back equal, so stored text does not change."""
    return [
        {**item, "content": [_strip_block(block) for block in item["content"]]}
        if isinstance(item, dict) and isinstance(item.get("content"), list) else item
        for item in messages
    ]


def _with_history_marker(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The messages as sent: a copy whose last cacheable content block carries the rolling cache marker.

    Only the last message is rebuilt (a string becomes one text block, a list gets a marked copy of its block);
    every other message is the same object, and nothing the turn keeps is changed. A thinking block or an empty
    text block cannot carry a marker, so the one before it does. With nothing to mark the list comes back as it was.
    """
    sent = list(messages)
    if not sent:
        return sent
    last = sent[-1]
    content = last.get("content")
    if isinstance(content, str):
        blocks: list[dict[str, Any]] = [{"type": "text", "text": content}] if content.strip() else []
    elif isinstance(content, list):
        blocks = [dict(block) if isinstance(block, dict) else block for block in content]
    else:
        return sent
    for index in range(len(blocks) - 1, -1, -1):
        block = blocks[index]
        if not isinstance(block, dict) or block.get("type") in UNCACHEABLE_BLOCKS:
            continue
        if block.get("type") == "text" and not str(block.get("text") or "").strip():
            continue
        block["cache_control"] = dict(CACHE_MARK)
        sent[-1] = {**last, "content": blocks}
        return sent
    return list(messages)


def _block_dict(block: Any) -> dict[str, Any]:
    """A content block as plain data, exactly as the API returned it (the SDK's own request form)."""
    if isinstance(block, dict):
        return dict(block)
    dump = getattr(block, "model_dump", None)
    if callable(dump):
        return dump(mode="json", exclude_unset=True, by_alias=True)
    return dict(vars(block))


def _reply_text(blocks: list[dict[str, Any]]) -> str:
    """The text of a reply, from its text blocks (found by type, wherever they sit)."""
    parts = [str(block.get("text") or "").strip() for block in blocks if block.get("type") == "text"]
    return "\n".join(part for part in parts if part)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def says_person_asked(text: str | None) -> bool:
    """Does the reply tell the owner that a person has been asked or will be in touch (not merely offer one)?"""
    from app.ai.binding import sentences

    text = text or ""
    for start, end in sentences(text):
        sentence = text[start:end]
        asked = PERSON_ASKED.search(sentence)
        if asked is None or ONLY_AN_OFFER.search(NOT_AN_INSTRUCTION.sub(" ", sentence)):
            continue
        lead = NOT_AN_INSTRUCTION.sub(" ", sentence[:asked.end()])
        found = list(ONLY_IF_HINGLISH.finditer(lead))
        if found and not THEREFORE_HINGLISH.search(lead[found[-1].end():]):
            continue  # the condition or the instruction stands before what it offers
        return True
    return False


def offers_a_person(text: str | None) -> bool:
    """Does the reply offer to bring a person in, or ask whether the owner wants one?"""
    from app.ai.binding import sentences

    text = text or ""
    return any(OFFER_OF_A_PERSON.search(text[start:end]) for start, end in sentences(text))


def cashless_left_out(text: str | None, comparison: dict[str, Any] | None) -> list[str]:
    """The options on the price card that are cashless at the dealer's workshop and that a reply about
    cashless options does not name. Empty when the reply names them all, or says nothing about cashless."""
    from app.ai.binding import mentions
    from app.quotes import catalog

    text = text or ""
    if not comparison or not comparison.get("workshop_list_known") or not re.search(r"\bcashless\b", text, re.I):
        return []
    named = {code for code, _, _ in mentions(text)}
    missing = []
    for option in comparison.get("options") or []:
        code = option.get("insurer_code") or catalog.insurer_by_alias(str(option.get("insurer_name") or ""))
        if option.get("cashless_at_dealer_workshop") is True and code and code not in named:
            missing.append(str(option.get("insurer_name") or code))
    return missing


def _incomplete_feedback(missing: list[str], comparison: dict[str, Any]) -> str:
    every = [str(o.get("insurer_name")) for o in comparison.get("options") or [] if o.get("cashless_at_dealer_workshop") is True]
    return "\n".join([
        "Your draft was not sent to the owner, because it did not pass the automatic check.",
        f"It leaves out an option on the price card that is cashless at the dealer's workshop: {', '.join(missing)}. "
        f"When you say which options are cashless, name every one the comparison marks: {', '.join(every)}.",
        "Write the reply again as one chat message, in the language the turn context names.",
    ])


def _turn_count(history: list[dict[str, Any]]) -> int:
    """How many turns a stored history holds: each began with one turn-context message."""
    return sum(
        1 for message in history
        if message.get("role") == "system" and str(message.get("content", "")).startswith(prompt.TURN_CONTEXT_HEADING)
    )


def _error_reason(error: BaseException) -> str:
    """A short reason for the audit trail and the console header. Never the error's own text."""
    if isinstance(error, (asyncio.TimeoutError, anthropic.APITimeoutError)):
        return "timeout"
    if isinstance(error, anthropic.RateLimitError):
        return "rate limited (429)"
    if isinstance(error, anthropic.AuthenticationError):
        return "the API key was refused (401)"
    if isinstance(error, anthropic.APIStatusError):
        return f"API error {error.status_code}"
    if isinstance(error, anthropic.APIConnectionError):
        return "connection error"
    return f"assistant error ({type(error).__name__})"


def _keeps_turn(error: BaseException) -> bool:
    """Should a turn that failed this way be noted in the history? Not when the request itself was refused."""
    if isinstance(error, anthropic.RateLimitError):
        return True
    if isinstance(error, anthropic.APIStatusError):
        return error.status_code >= 500
    return isinstance(error, (asyncio.TimeoutError, anthropic.APIConnectionError))


def _load_history(conn: Any, renewal_id: int) -> tuple[list[dict[str, Any]], str | None, bool]:
    """(history, the key it was stored under, whether the stored text could be read)."""
    row = conn.execute("SELECT llm_history, llm_history_key FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise LookupError("this conversation has no renewal record")
    raw = row["llm_history"]
    if not raw:
        return [], row["llm_history_key"], True
    try:
        history = json.loads(raw)
    except ValueError:
        return [], row["llm_history_key"], False
    if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
        return [], row["llm_history_key"], False
    return history, row["llm_history_key"], True


def _save_history(conn: Any, renewal_id: int, history: list[dict[str, Any]], key: str) -> None:
    """Store the history. A cache marker is never stored: it would sit in every later request as a stale breakpoint."""
    conn.execute(
        "UPDATE renewals SET llm_history = ?, llm_history_key = ? WHERE id = ?",
        (_json(_strip_cache_control(history)), key, renewal_id),
    )


def _stored_tool_calls(conn: Any, renewal_id: int) -> list[dict[str, Any]]:
    """Every tool call stored with the earlier assistant replies of this conversation."""
    rows = conn.execute(
        "SELECT tool_calls FROM messages WHERE renewal_id = ? AND direction = 'out' AND tool_calls IS NOT NULL ORDER BY id",
        (renewal_id,),
    ).fetchall()
    calls: list[dict[str, Any]] = []
    for row in rows:
        stored = db.from_json(row["tool_calls"], []) or []
        calls.extend(item for item in stored if isinstance(item, dict) and "result" in item)
    return calls


class ClaudeAssistant:
    """Implements ``app.interfaces.Assistant`` with the Anthropic Messages API.

    ``client_factory`` returns the SDK client (tests pass a scripted fake). ``fallback`` is the
    assistant that answers when the model cannot; the simulated one unless given. After each
    turn ``last_turn`` holds its outcome and cost, for the smoke script.
    """

    answered_by = "model"

    def __init__(
        self,
        client_factory: Callable[[], Any] | None = None,
        *,
        fallback: Any = None,
        turn_timeout: float = TURN_TIMEOUT_S,
    ) -> None:
        self._client_factory = client_factory or default_client_factory
        self._fallback = fallback
        self._turn_timeout = float(turn_timeout)
        self.last_turn: dict[str, Any] = {}
        self.last_error: BaseException | None = None  # kept in memory for the smoke script; never logged

    async def reply(self, ctx: TurnContext) -> AssistantReply:
        """One reply to one owner message. Called with no transaction open, and leaves none open."""
        if ctx.conn is not None:
            return await self._turn(ctx.conn, ctx)
        conn = db.connect()
        try:
            return await self._turn(conn, ctx.model_copy(update={"conn": conn}))
        finally:
            conn.close()

    # ------------------------------------------------------------------ the request

    async def _request(self, client: Any, messages: list[dict[str, Any]], deadline: float, *,
                       stats: _Stats | None = None) -> Any:
        """One Messages API call, cut off when the turn's time is up.

        The request carries the rolling cache marker (see ``HISTORY_CACHE``; ``messages`` itself is never changed)
        unless the service has refused it. The system block keeps its own.
        """
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise asyncio.TimeoutError()
        # A marker in a stored message is not sent: the budget is the service's four, and ours is one rolling marker.
        sent = _strip_cache_control(messages) if _count_cache_markers(messages) else list(messages)
        extra: dict[str, Any] = {}
        if not _history_cache_refused and _count_cache_markers([SYSTEM_BLOCKS, TOOL_SCHEMAS]) < MAX_CACHE_MARKERS:
            if HISTORY_CACHE == "blocks":
                sent = _with_history_marker(sent)
            else:
                extra["cache_control"] = dict(CACHE_MARK)  # the service marks the last cacheable block of the request
        if stats is not None:
            stats.cache_markers = _count_cache_markers([SYSTEM_BLOCKS, TOOL_SCHEMAS, sent, extra])
        # No temperature, top_p, top_k, thinking, prefill or fallbacks: this model refuses or ignores them.
        call = client.messages.create(
            model=get_settings().llm_model,
            max_tokens=MAX_TOKENS,
            output_config={"effort": _effort()},
            system=_system_blocks(),
            tools=TOOL_SCHEMAS,
            messages=sent,
            **extra,
        )
        return await asyncio.wait_for(call, timeout=remaining)

    # ------------------------------------------------------------------ the turn

    async def _turn(self, conn: Any, ctx: TurnContext) -> AssistantReply:
        started = time.monotonic()
        stats = _Stats()
        self.last_error = None
        renewal_id = int(ctx.renewal_id)
        language = "hinglish" if ctx.language == "hinglish" else "en"
        system_prompt = prompt.build_system_prompt(get_settings().partner_name)
        key = prompt.history_key(system_prompt=system_prompt)

        history, stored_key, readable = _load_history(conn, renewal_id)
        if not readable or (history and stored_key != key):
            why = "the prompt, the tools or the model changed" if readable else "the stored history could not be read"
            history = self._reset_history(conn, renewal_id, key, why, stats)

        def done(outcome: str, reason: str | None, reply: AssistantReply, calls: list[dict[str, Any]]) -> AssistantReply:
            return self._finish(ctx, stats, started, outcome, reason, reply, calls)

        if _turn_count(history) >= MAX_TURNS:
            reply = await self._fall_back(conn, ctx, f"{MAX_TURNS} turns", history, key, keep_turn=False,
                                          handoff=REASON_TOO_LONG)
            return done("fallback", f"{MAX_TURNS} turns", reply, [])

        tools = ToolBox(conn, renewal_id, language=language, actor=AUDIT_ACTOR)
        from app.ai.simulated import _last_assistant_text, asks_which_to_take, only_asks_about_a_change, policy_change_reason

        # What the conversation was last speaking of: the assistant's last reply and the owner's message. An
        # insurer named there is the one a reply means when it opens with "It is ₹x" and names nobody.
        spoken_of = "\n".join(part for part in (_last_assistant_text(conn, renewal_id), ctx.text) if part)

        # What code reads for the model before it starts (see the module notes). Both are tool calls of this turn.
        chosen = tools.call("get_status") if ctx.state in ("insurer_chosen", "payment_pending") else None
        comparison = None
        if asks_which_to_take(ctx.text) and ctx.state not in FINISHED_STATES:
            comparison = tools.call("compare_quotes")
            if "error" in comparison:
                comparison = None
        opening = [
            {"role": "user", "content": ctx.text},
            {"role": "system", "content": prompt.turn_context(ctx, chosen=chosen, comparison=comparison)},
        ]
        messages = history + opening
        prior_calls = _stored_tool_calls(conn, renewal_id)
        deadline = started + self._turn_timeout
        retried = False
        earlier_text = ""  # what the model wrote next to its tool calls in this turn
        # A question that only mentions the loan or a change to the policy: nothing is handed over on it.
        only_a_question = only_asks_about_a_change(ctx.text)

        async def fall_back(reason: str, keep_turn: bool) -> AssistantReply:
            if only_a_question and tools.person_reason is not None:
                tools.withdraw_person(NOT_PASSED_ON)
            reply = await self._fall_back(conn, ctx, reason, history, key, keep_turn=keep_turn,
                                          handoff=tools.person_reason, opening=opening)
            return done("fallback", reason, reply, prior_calls + tools.calls)

        async def settle(draft: str, after_assistant: bool) -> AssistantReply | None:
            """Check a draft. A reply when the turn is over (sent or replaced); None when the model gets its one retry."""
            nonlocal retried, earlier_text
            stats.drafts.append(draft)
            ledger_calls = prior_calls + tools.calls
            verdict = grounding.verify(draft, grounding.build_ledger(ledger_calls, today=ctx.now), language=language,
                                       asked=spoken_of)
            # What the owner would read: code has written in every figure the draft stated by reference. The
            # draft itself, braces and all, stays in the model's history and never reaches the owner.
            text = verdict.text or draft
            missing = cashless_left_out(text, comparison) if verdict.ok else []
            # The owner only asked a question, and the draft asks for a person or says one was asked: the request
            # is withdrawn whatever else is wrong with the draft, and a draft that is otherwise fine is sent back.
            handed_over = only_a_question and (tools.person_reason is not None or says_person_asked(text))
            if handed_over:
                tools.withdraw_person(NOT_PASSED_ON)
            unasked = verdict.ok and not missing and handed_over
            # RR-139 behind the answer library: a draft that failed only on what the assistant never says, on a
            # library question whose every free reply the library replaces, goes on to the library, which sends its
            # own answer in its place (``approved.bound``). Never when a person is asked for or owed: the library
            # leaves such a reply alone, so the draft would be sent as written.
            to_library = (not verdict.ok and verdict.only_never_said and not handed_over
                          and tools.person_reason is None and not says_person_asked(text)
                          and not policy_change_reason(ctx.text) and _library_takes_every_reply(ctx))
            if to_library:
                log.info("draft left to the answer library: renewal=%s kinds=%s", renewal_id,
                         ",".join(verdict.never_said_kinds) or "-")
            if (verdict.ok and not missing and not unasked) or to_library:
                # The owner's message asks for a change to the policy itself: code hands over whatever the model wrote.
                forced = policy_change_reason(ctx.text)
                if forced and offers_a_person(text):
                    # "Would you like me to ask a person?" must never stand right before "I've asked a member of the team".
                    reply = await self._replace_offer(conn, ctx, history, key, opening, forced)
                    return done("blocked", REASON_OFFER, reply, ledger_calls)
                with db.transaction(conn):
                    _save_history(conn, renewal_id, messages, key)
                ai.record_outcome("ok")
                # A person: asked for by the model, promised in its words, or owed for a change the owner asked for.
                handoff = tools.person_reason
                if handoff is None and says_person_asked(text):
                    handoff = REASON_SAID_SO
                handoff = handoff or forced
                promised = handoff is None and bool(CARD_BELOW.search(text))
                reply = AssistantReply(
                    text=text, language=language, answered_by="model", tool_calls=tools.calls,
                    sources=verdict.sources, show_options=handoff is None and (tools.options_requested or promised),
                    handoff_reason=handoff,
                )
                return done("ok", None, reply, ledger_calls)
            if retried:
                if unasked:
                    reply = await self._answer_without_handoff(conn, ctx, history, key, opening, tools.calls)
                    return done("blocked", REASON_QUESTION, reply, ledger_calls)
                reply = await self._block(conn, ctx, verdict, history, key, opening, tools.person_reason, missing=missing)
                return done("blocked", verdict.reason if not verdict.ok else "incomplete", reply, ledger_calls)
            retried = stats.draft_retried = True
            earlier_text = ""
            if after_assistant:  # a system message must follow a user message
                messages.append({"role": "user", "content": RETRY_NOTE})
            if unasked:
                feedback = QUESTION_FEEDBACK
            else:
                feedback = verdict.feedback() if not verdict.ok else _incomplete_feedback(missing, comparison or {})
                if handed_over:
                    feedback = f"{feedback}\nAlso: {QUESTION_WHY} {QUESTION_HOW}"
            messages.append({"role": "system", "content": feedback})
            return None

        try:
            client = self._client_factory()
        except Exception as error:  # no credentials, or the SDK could not start
            return await fall_back(_error_reason(error), False)

        while True:
            try:
                response = await self._request(client, messages, deadline, stats=stats)
            except anthropic.BadRequestError as error:
                if stats.cache_markers > _count_cache_markers(SYSTEM_BLOCKS) and _names_cache_control(error):
                    # The service said the marker is what it refused: it is not sent again, whatever else is done.
                    global _history_cache_refused
                    _history_cache_refused = True
                    log.warning("assistant request refused with a history cache marker: renewal=%s", renewal_id)
                if history and not stats.history_reset:
                    # The stored history may no longer be valid for this account or model: start fresh, once.
                    history = self._reset_history(conn, renewal_id, key, "the service refused the stored history", stats)
                    messages = list(opening)
                    stats.tool_rounds = 0
                    retried = False
                    earlier_text = ""
                    continue
                self.last_error = error
                return await fall_back(_error_reason(error), False)
            except Exception as error:  # SDK errors, timeouts, anything unexpected from the client
                self.last_error = error
                return await fall_back(_error_reason(error), _keeps_turn(error))

            stats.add(response)
            stop = getattr(response, "stop_reason", None)
            blocks = [_block_dict(block) for block in (getattr(response, "content", None) or [])]
            text = _reply_text(blocks)

            if stop == "tool_use":
                uses = [block for block in blocks if block.get("type") == "tool_use"]
                if not uses:
                    return await fall_back("a tool request with no tool in it", True)
                if stats.tool_rounds >= MAX_TOOL_ROUNDS:
                    return await fall_back("too many tool rounds", True)
                stats.tool_rounds += 1
                results = [self._run_tool(tools, use) for use in uses]
                messages.append({"role": "assistant", "content": blocks})
                messages.append({"role": "user", "content": results})
                earlier_text = text or earlier_text
                only_requests = all(use.get("name") in REQUEST_TOOLS for use in uses)
                if text and only_requests and not any(item.get("is_error") for item in results):
                    # The reply is written and the tools only passed a request on: no further model call is needed.
                    reply = await settle(text, after_assistant=False)
                    if reply is not None:
                        return reply
                continue

            if stop == "end_turn":
                if text:
                    messages.append({"role": "assistant", "content": blocks})
                    reply = await settle(text, after_assistant=True)
                elif earlier_text:
                    # The model wrote its reply before its last tool step and added nothing after it. The empty
                    # response is not stored: a message that holds only thinking cannot be sent back.
                    reply = await settle(earlier_text, after_assistant=False)
                else:
                    return await fall_back("empty reply", True)
                if reply is not None:
                    return reply
                continue

            if stop in ("refusal", "max_tokens"):
                # A refused message is not kept: replaying it would be refused again on every later turn.
                return await fall_back(str(stop), stop == "max_tokens")
            return await fall_back(f"unexpected stop ({stop})", False)

    def _run_tool(self, tools: ToolBox, use: dict[str, Any]) -> dict[str, Any]:
        """Run one requested tool and build its tool_result block (``is_error`` when it failed)."""
        try:
            result = tools.call(str(use.get("name")), use.get("input"))
        except Exception as error:  # a tool must never end the turn
            log.warning("tool failed: renewal=%s tool=%s error=%s", tools.renewal_id, use.get("name"), type(error).__name__)
            result = {"error": "The tool could not answer."}
        block: dict[str, Any] = {"type": "tool_result", "tool_use_id": use.get("id"), "content": _json(result)}
        if isinstance(result, dict) and "error" in result:
            block["is_error"] = True
        return block

    # ------------------------------------------------------------------ history

    def _reset_history(self, conn: Any, renewal_id: int, key: str, why: str, stats: _Stats) -> list[dict[str, Any]]:
        """Drop the stored history, start a fresh one under the current key and audit it."""
        with db.transaction(conn):
            _save_history(conn, renewal_id, [], key)
            audit.record(conn, renewal_id, AUDIT_ACTOR, "assistant_history_reset", {"reason": why})
        stats.history_reset = True
        return []

    def _note_turn(self, conn: Any, renewal_id: int, history: list[dict[str, Any]], key: str,
                   opening: list[dict[str, Any]] | None, text: str) -> None:
        """Append a turn the model did not answer, with what the owner was told, so later turns know of it."""
        if opening is None:
            return
        told = {"role": "assistant", "content": [{"type": "text", "text": text}]}
        _save_history(conn, renewal_id, history + opening + [told], key)

    # ------------------------------------------------------------------ when the model's reply is not used

    async def _simulated_reply(self, ctx: TurnContext) -> AssistantReply:
        fallback = self._fallback or _simulated()
        answer = await fallback.reply(ctx)
        return answer if isinstance(answer, AssistantReply) else AssistantReply.model_validate(answer)

    async def _fall_back(self, conn: Any, ctx: TurnContext, reason: str, history: list[dict[str, Any]], key: str, *,
                         keep_turn: bool, handoff: str | None = None,
                         opening: list[dict[str, Any]] | None = None) -> AssistantReply:
        """The simulated assistant's reply for the same message, audited with the reason (FR-25)."""
        with db.transaction(conn):
            audit.record(conn, int(ctx.renewal_id), AUDIT_ACTOR, "assistant_fallback", {"reason": reason})
        ai.record_outcome("fallback", reason)
        sim = await self._simulated_reply(ctx)
        text = sim.text
        if reason == "refusal" and not sim.handoff_reason and "person" not in text.lower():
            text = f"{text}\n{PERSON_OFFER['hinglish' if sim.language == 'hinglish' else 'en']}"
        if keep_turn:
            with db.transaction(conn):
                self._note_turn(conn, int(ctx.renewal_id), history, key, opening, text)
        return AssistantReply(
            text=text, language=sim.language, answered_by="simulated", tool_calls=sim.tool_calls, sources=sim.sources,
            show_options=sim.show_options, handoff_reason=sim.handoff_reason or handoff,
        )

    async def _block(self, conn: Any, ctx: TurnContext, verdict: grounding.Verdict, history: list[dict[str, Any]],
                     key: str, opening: list[dict[str, Any]], person_reason: str | None, *,
                     missing: list[str] | None = None) -> AssistantReply:
        """Two drafts failed the check: send the simulated reply instead.

        When the figures, the claims or the wording failed, a person is asked to help as well
        (PRD 4.8). A draft that was only in the wrong language, or that only left out a cashless
        option (``missing``), is replaced and nothing more.
        """
        detail = {
            "reason": verdict.reason if not verdict.ok else "incomplete",
            "unsupported": verdict.unsupported[: grounding.MAX_LISTED],
            "misused": verdict.misused[: grounding.MAX_LISTED],
            "banned": verdict.banned[: grounding.MAX_LISTED],
        }
        if missing:
            detail["left_out"] = missing[: grounding.MAX_LISTED]
        with db.transaction(conn):
            audit.record(conn, int(ctx.renewal_id), AUDIT_ACTOR, "reply_blocked", detail)
        which = "figure check" if not verdict.grounded else ("language check" if not verdict.ok else "completeness check")
        ai.record_outcome("blocked", which)
        sim = await self._simulated_reply(ctx)
        with db.transaction(conn):
            self._note_turn(conn, int(ctx.renewal_id), history, key, opening, sim.text)
        handoff = sim.handoff_reason or person_reason or (None if verdict.grounded else REASON_BLOCKED)
        return AssistantReply(
            text=sim.text, language=sim.language, answered_by="simulated", tool_calls=sim.tool_calls,
            sources=sim.sources, show_options=sim.show_options, handoff_reason=handoff,
        )

    async def _replace_offer(self, conn: Any, ctx: TurnContext, history: list[dict[str, Any]], key: str,
                             opening: list[dict[str, Any]], forced: str) -> AssistantReply:
        """The owner asked for a change to the policy, so code hands the conversation over, and the model's
        draft offered a person or asked whether the owner wants one. The draft is not sent: the fixed reply
        that says why this needs a person goes out instead, labelled as the simulated assistant's, and the
        standard handoff message follows it. The reason on the console is the one read from the owner's message."""
        with db.transaction(conn):
            audit.record(conn, int(ctx.renewal_id), AUDIT_ACTOR, "reply_blocked", {"reason": REASON_OFFER})
        ai.record_outcome("blocked", "handoff wording")
        sim = await self._simulated_reply(ctx)
        with db.transaction(conn):
            self._note_turn(conn, int(ctx.renewal_id), history, key, opening, sim.text)
        return AssistantReply(
            text=sim.text, language=sim.language, answered_by="simulated", tool_calls=sim.tool_calls,
            sources=sim.sources, show_options=False, handoff_reason=forced,
        )

    async def _answer_without_handoff(self, conn: Any, ctx: TurnContext, history: list[dict[str, Any]], key: str,
                                      opening: list[dict[str, Any]], calls: list[dict[str, Any]]) -> AssistantReply:
        """The owner only asked a question that mentions the loan or a change to the policy, and two drafts
        handed it to a person or said one was asked. Neither draft is sent and nobody is asked: the fixed
        reply goes out, labelled as the simulated assistant's. It says that a person can answer the question
        and how to ask for one. The buttons stay live."""
        from app.ai import render

        language = "hinglish" if ctx.language == "hinglish" else "en"
        text = render.a_person_can_answer(get_settings().partner_name, language)
        with db.transaction(conn):
            audit.record(conn, int(ctx.renewal_id), AUDIT_ACTOR, "reply_blocked", {"reason": REASON_QUESTION})
        ai.record_outcome("blocked", "handoff on a question")
        with db.transaction(conn):
            self._note_turn(conn, int(ctx.renewal_id), history, key, opening, text)
        return AssistantReply(
            text=text, language=language, answered_by="simulated", tool_calls=calls, sources=[],
            show_options=False, handoff_reason=None,
        )

    # ------------------------------------------------------------------ the end of every turn

    def _finish(self, ctx: TurnContext, stats: _Stats, started: float, outcome: str, reason: str | None,
                reply: AssistantReply, ledger_calls: list[dict[str, Any]]) -> AssistantReply:
        """Log the numbers of the turn (never its text) and keep them for the smoke script."""
        latency_ms = int((time.monotonic() - started) * 1000)
        self.last_turn = {
            "renewal_id": int(ctx.renewal_id), "outcome": outcome, "reason": reason, "requests": stats.requests,
            "tool_rounds": stats.tool_rounds, "draft_retried": stats.draft_retried, "history_reset": stats.history_reset,
            "input_tokens": stats.input_tokens, "output_tokens": stats.output_tokens,
            "cache_read_tokens": stats.cache_read_tokens, "cache_write_tokens": stats.cache_write_tokens,
            "cache_read_share": cache_read_share(stats.input_tokens, stats.cache_read_tokens),
            "cache_read_share_all": cache_read_share_all(stats.input_tokens, stats.cache_read_tokens, stats.cache_write_tokens),
            "cache_markers": stats.cache_markers, "latency_ms": latency_ms, "model": stats.model, "drafts": list(stats.drafts), "trace": list(stats.trace),
            "ledger_calls": ledger_calls, "today": ctx.now.date().isoformat(),
        }
        log.info(
            "assistant turn: renewal=%s outcome=%s reason=%s requests=%s tool_rounds=%s input_tokens=%s "
            "output_tokens=%s cache_read_tokens=%s cache_write_tokens=%s cache_read_share=%s cache_read_share_all=%s cache_markers=%s latency_ms=%s",
            ctx.renewal_id, outcome, reason, stats.requests, stats.tool_rounds, stats.input_tokens,
            stats.output_tokens, stats.cache_read_tokens, stats.cache_write_tokens,
            cache_read_share(stats.input_tokens, stats.cache_read_tokens),
            cache_read_share_all(stats.input_tokens, stats.cache_read_tokens, stats.cache_write_tokens),
            stats.cache_markers, latency_ms,
        )
        self._store_cost(ctx, stats, outcome)
        return reply

    @staticmethod
    def _store_cost(ctx: TurnContext, stats: _Stats, outcome: str) -> None:
        """Keep the turn's token counts for the console cost panel (RR-100): numbers and a model name, no text."""
        conn = ctx.conn
        if conn is None or not stats.requests:
            return
        try:
            if conn.in_transaction:
                return
            with db.transaction(conn):
                audit.record(conn, int(ctx.renewal_id), AUDIT_ACTOR, "assistant_turn_cost", {
                    "model": stats.model, "outcome": outcome, "requests": stats.requests,
                    "input_tokens": stats.input_tokens, "output_tokens": stats.output_tokens,
                    "cache_read_tokens": stats.cache_read_tokens, "cache_write_tokens": stats.cache_write_tokens,
                })
        except Exception:
            log.exception("The cost of a turn could not be stored for renewal %s.", ctx.renewal_id)


def _library_takes_every_reply(ctx: TurnContext) -> bool:
    """``approved.takes_every_reply`` (RR-78, RR-139), read late; False if the library cannot be read. Never raises."""
    try:
        from app.ai import approved

        return approved.takes_every_reply(ctx)
    except Exception:
        return False

