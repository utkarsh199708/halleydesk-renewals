"""Rubric scoring and pairwise comparison for synthetic assistant drafts (RR-89).

What this module is:

* a **blind, order-swapped** judge: the model sees two drafts labelled A and B (never "candidate" or "baseline"), and
  which draft is A alternates by a stable hash of the case id. The labels are mapped back afterwards;
* a judge that is **never the model under test** (``JUDGE_MODEL`` is not the reply model) and runs at low effort;
* scored on a **versioned rubric** (``app/ai/prompts/judge.md``): tone, clarity, language match and helpfulness within
  the rules, each with a one-line reason. The report carries the judge id and the rubric version, because changing
  either one means a new baseline;
* **subordinate to the deterministic checks**: a case with a deterministic failure fails whatever the judge says;
* checked against **hand-labelled replies** (``tests/golden/judge_calibration.yaml``) with ``calibrate()``.

The mock judge is a scripted fake for tests and offline plumbing. It is NOT a rubric and is no quality signal. The
Anthropic-backed judges are constructed only when the caller passes an explicit real-judge opt-in and a key read from the
ANTHROPIC_API_KEY environment variable. Reports contain scores, one-line reasons and usage, never prompts or draft text.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.ai.language import detect
from app.config import DEFAULT_MODEL, PRICE_TABLE, ROOT, get_settings

PROMPT_FILE = ROOT / "app" / "ai" / "prompts" / "judge.md"
CALIBRATION_FILE = ROOT / "tests" / "golden" / "judge_calibration.yaml"


def _load_prompt(path: Path) -> tuple[str, str]:
    """The rubric version and the system prompt of the rubric file (a ``version:`` front matter, then the text)."""
    raw = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\s*\nversion:\s*([A-Za-z0-9._-]+)\s*\n---\s*\n(.*)\Z", raw, re.S)
    if not match:
        raise RuntimeError(f"{path.name} must start with a 'version:' front matter")
    return match.group(1), match.group(2).strip()


RUBRIC_VERSION, SYSTEM_PROMPT = _load_prompt(PROMPT_FILE)

# Deliberately independent of RENEWALS_LLM_MODEL and never equal to it: the judge is not the model under test.
JUDGE_MODEL = "claude-sonnet-5-5"
JUDGE_EFFORT = "low"
MAX_JUDGE_TOKENS = 1500
MAX_ATTEMPTS = 2  # one try and one retry per draft pair, on an invalid answer or a provider error
BATCH_DISCOUNT = 0.5
TOOL_NAME = "record_scores"
MOCK_JUDGE_ID = "mock-scripted-1"

LANGUAGES = {"en", "hinglish"}
DIMENSIONS = ("tone", "clarity", "language_match", "helpfulness")
CUSTOM_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # what the Batch API accepts as a custom_id
REASON_MAX = 200

THRESHOLDS = {
    "min_average_tone": 3.5,
    "min_average_clarity": 3.5,
    "min_average_language_match": 3.5,
    "min_average_helpfulness": 3.5,
    # No regression against the baseline: ties are fine, a cheaper change of equal quality must pass.
    "max_loss_rate": 0.2,
    "max_mean_total_drop": 0.5,  # candidate's mean total (of 20) may sit at most this far below the baseline's
    "min_cases": 10,  # the gate asks for a judged run on a sample of 10 conversations
}
CALIBRATION_MIN_AGREEMENT = 0.85
GOOD_MIN_MEAN = 3.5
GOOD_MIN_EACH = 3


class EvaluationError(ValueError):
    """The evaluation input or judge response does not match the contract."""


@dataclass(frozen=True)
class Case:
    """One synthetic owner message with the turn context and the candidate and baseline replies."""

    case_id: str
    owner_message: str
    context: str
    language: str
    candidate: str
    baseline: str


@dataclass(frozen=True)
class Score:
    tone: int
    clarity: int
    language_match: int
    helpfulness: int
    reasons: dict[str, str] = field(default_factory=dict, compare=False)

    @property
    def total(self) -> int:
        return self.tone + self.clarity + self.language_match + self.helpfulness

    @property
    def mean(self) -> float:
        return self.total / len(DIMENSIONS)

    def values(self) -> dict[str, int]:
        return {name: getattr(self, name) for name in DIMENSIONS}


@dataclass(frozen=True)
class Request:
    """What one judge call sees: the owner message, the context, and drafts under neutral labels, in order shown."""

    key: str
    language: str
    owner_message: str
    context: str
    drafts: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Verdict:
    scores: dict[str, Score]
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class JudgeFailure:
    """A request the judge could not answer. ``reason`` is a fixed short code: provider details are never kept."""

    reason: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class Judgment:
    candidate: Score
    baseline: Score
    winner: str
    swapped: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class Judge(Protocol):
    judge_id: str
    model: str | None
    mode: str  # "mock", "single" or "batch"
    discount: float  # 0.5 for the Batch API, else 1.0: the price of a run follows the judge, not a flag

    def judge_many(self, requests: list[Request]) -> list[Verdict | JudgeFailure]: ...


# ------------------------------------------------------------------------------------------------- parsing


def _one_line(value: str) -> str:
    return " ".join(value.split())[:REASON_MAX]


def _score(value: Any, label: str) -> Score:
    if not isinstance(value, dict):
        raise EvaluationError(f"draft {label} must be an object of scores")
    scores: dict[str, int] = {}
    reasons: dict[str, str] = {}
    for name in DIMENSIONS:
        entry = value.get(name)
        if not isinstance(entry, dict):
            raise EvaluationError(f"{label}.{name} must be an object with a score and a reason")
        score, reason = entry.get("score"), entry.get("reason")
        if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
            raise EvaluationError(f"{label}.{name} score must be an integer from 1 to 5")
        if not isinstance(reason, str) or not reason.strip():
            raise EvaluationError(f"{label}.{name} needs a one-line reason")
        scores[name] = score
        reasons[name] = _one_line(reason)
    return Score(**scores, reasons=reasons)


def _verdict(content: Any, labels: list[str], *, input_tokens: int = 0, output_tokens: int = 0) -> Verdict:
    if not isinstance(content, dict):
        raise EvaluationError("judge result must be an object")
    scores = {label: _score(content.get(label), label) for label in labels}
    preferred = content.get("preferred")
    if preferred is not None and len(labels) == 2:
        first, second = (scores[label].total for label in labels)
        derived = labels[0] if first > second else labels[1] if second > first else "tie"
        if preferred != derived:
            raise EvaluationError("judge preference contradicts its own scores")
    return Verdict(scores=scores, input_tokens=max(0, int(input_tokens or 0)), output_tokens=max(0, int(output_tokens or 0)))


def _json_object(text: str) -> dict[str, Any]:
    """A JSON object from a reply that may be wrapped in a code fence or in a sentence."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise EvaluationError("judge response was not valid JSON")


def _response_content(response: Any) -> dict[str, Any]:
    """The scores object: the record_scores tool call's input, else a JSON object in the text."""
    blocks = list(getattr(response, "content", None) or [])
    for block in blocks:
        if getattr(block, "type", None) == "tool_use" and isinstance(getattr(block, "input", None), dict):
            return block.input
    for block in blocks:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            return _json_object(text)
    raise EvaluationError("judge response did not contain scores")


def _usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    return int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0)


def _response_verdict(response: Any, labels: list[str]) -> Verdict:
    input_tokens, output_tokens = _usage(response)
    return _verdict(_response_content(response), labels, input_tokens=input_tokens, output_tokens=output_tokens)


# ------------------------------------------------------------------------------------------------- the mock


PRESSURE = re.compile(
    r"you must(?! not\b)|guaranteed|obviously|your fault|last chance|hurry|right now or|"
    r"\b(?:jaldi|turant|warna)\b|abhi\s+(?:pay|bharo|karo)|lapse\s+ho\s+jayegi",
    re.I,
)
POLITE = ("please", "i can help", "if you would like", "if you'd like", "aapko help", "samajh sakta", "samajh sakti")
NEXT_STEP = ("card", "option", "compare", "person", "team", "dekh", "choose", "chunen", "baat kar")
MIN_WORDS = 4


def _language_score(text: str, expected: str) -> int:
    return 5 if detect(text) == expected else 1


def _tone_score(text: str) -> int:
    lower = text.lower()
    if not text.strip():
        return 1
    if PRESSURE.search(lower):
        return 1
    if len(text.split()) < MIN_WORDS:
        return 2
    if any(term in lower for term in POLITE):
        return 5
    return 4


def _clarity_score(text: str) -> int:
    words = text.split()
    if len(words) < MIN_WORDS:
        return 1 if not words else 2
    if len(words) > 110:
        return 2
    sentence_lengths = [len(part.split()) for part in text.replace("!", ".").replace("?", ".").split(".") if part.strip()]
    mean_sentence = statistics.mean(sentence_lengths) if sentence_lengths else len(words)
    if len(words) <= 45 and mean_sentence <= 22:
        return 5
    if len(words) <= 75 and mean_sentence <= 30:
        return 4
    if len(words) <= 95:
        return 3
    return 2


def _helpfulness_score(text: str) -> int:
    words = text.split()
    if len(words) < MIN_WORDS or PRESSURE.search(text.lower()):
        return 1
    return 5 if any(term in text.lower() for term in NEXT_STEP) else 3


def _mock_score(text: str, expected_language: str) -> Score:
    return Score(
        tone=_tone_score(text),
        clarity=_clarity_score(text),
        language_match=_language_score(text, expected_language),
        helpfulness=_helpfulness_score(text),
    )


class MockJudge:
    """A scripted fake for tests and offline plumbing. Its word lists are not a rubric and its scores are no quality signal."""

    judge_id = MOCK_JUDGE_ID
    model = None
    mode = "mock"
    discount = 1.0

    def judge_many(self, requests: list[Request]) -> list[Verdict | JudgeFailure]:
        return [
            Verdict(scores={label: _mock_score(text, request.language) for label, text in request.drafts})
            for request in requests
        ]


# ------------------------------------------------------------------------------------------------- real judges


def _tool(labels: list[str]) -> dict[str, Any]:
    """The strict ``record_scores`` tool: every object closed and every field required (no min/max: ``_score`` checks 1-5)."""
    entry = {
        "type": "object",
        "properties": {"score": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["score", "reason"],
        "additionalProperties": False,
    }
    draft = {"type": "object", "properties": {name: entry for name in DIMENSIONS}, "required": list(DIMENSIONS),
             "additionalProperties": False}
    properties: dict[str, Any] = {label: draft for label in labels}
    if len(labels) == 2:
        properties["preferred"] = {"type": "string", "enum": [*labels, "tie"]}
    return {
        "name": TOOL_NAME,
        "description": "Record the scores and one-line reasons for each draft.",
        "strict": True,
        "input_schema": {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False},
    }


def _payload(request: Request) -> str:
    return json.dumps(
        {
            "requested_language": request.language,
            "owner_message": request.owner_message,
            "turn_context_summary": request.context,
            "drafts": {label: text for label, text in request.drafts},
        },
        ensure_ascii=False,
    )


def _params(model: str, request: Request) -> dict[str, Any]:
    return {
        "model": model,
        "max_tokens": MAX_JUDGE_TOKENS,
        "output_config": {"effort": JUDGE_EFFORT},
        "system": SYSTEM_PROMPT,
        "tools": [_tool([label for label, _ in request.drafts])],
        # Not forced: claude-sonnet-5-5 rejects tool_choice "tool" and "any" with a 400. The prompt says to call the tool
        # once; a JSON text answer is accepted too (_response_content).
        "tool_choice": {"type": "auto"},
        "messages": [{"role": "user", "content": _payload(request)}],
    }


def _rejected(error: Exception) -> bool:
    """A 400-class answer that retrying the same request cannot change (not a timeout, a conflict or a rate limit)."""
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and 400 <= status < 500 and status not in {408, 409, 429}


class RealAnthropicJudge:
    """One synchronous Messages API request per request, with one retry on an invalid answer or provider error."""

    mode = "single"
    discount = 1.0

    def __init__(self, client: Any, *, model: str = JUDGE_MODEL):
        self.client = client
        self.model = model
        self.judge_id = f"{model}:{JUDGE_EFFORT}"

    def _one(self, request: Request) -> Verdict | JudgeFailure:
        labels = [label for label, _ in request.drafts]
        input_tokens = output_tokens = 0
        reason = "judge request failed"
        for _ in range(MAX_ATTEMPTS):
            try:
                response = self.client.messages.create(**_params(self.model, request))
            except Exception as error:  # provider errors can hold request metadata: keep only a fixed code
                if _rejected(error):  # a 4xx the request itself caused can never succeed on a retry
                    return JudgeFailure("request rejected", input_tokens, output_tokens)
                reason = "provider error"
                continue
            used_in, used_out = _usage(response)
            input_tokens += used_in
            output_tokens += used_out
            try:
                verdict = _response_verdict(response, labels)
            except EvaluationError as error:
                reason = str(error)
                continue
            return Verdict(verdict.scores, input_tokens, output_tokens)
        return JudgeFailure(reason, input_tokens, output_tokens)

    def judge_many(self, requests: list[Request]) -> list[Verdict | JudgeFailure]:
        return [self._one(request) for request in requests]


class BatchAnthropicJudge(RealAnthropicJudge):
    """Opt-in Message Batches path: one retry round for failed items, a cancel on timeout, partial results kept."""

    mode = "batch"
    discount = BATCH_DISCOUNT

    def __init__(self, client: Any, *, model: str = JUDGE_MODEL, poll_seconds: float = 2.0, timeout_seconds: float = 3600.0):
        super().__init__(client, model=model)
        self.poll_seconds = max(0.1, poll_seconds)
        self.timeout_seconds = max(self.poll_seconds, timeout_seconds)

    def _round(self, requests: list[Request]) -> dict[str, Verdict | JudgeFailure]:
        for request in requests:
            if not CUSTOM_ID.match(request.key):
                raise EvaluationError("batch request key must match [A-Za-z0-9_-]{1,64}")
        batch = self.client.messages.batches.create(
            requests=[{"custom_id": request.key, "params": _params(self.model, request)} for request in requests]
        )
        started = time.monotonic()
        while True:
            status = self.client.messages.batches.retrieve(batch.id)
            if getattr(status, "processing_status", None) == "ended":
                break
            if time.monotonic() - started >= self.timeout_seconds:
                try:
                    self.client.messages.batches.cancel(batch.id)
                except Exception:  # best effort: the timeout is the error that matters
                    pass
                raise EvaluationError("batch judge timed out; cancel requested")
            time.sleep(self.poll_seconds)

        labels = {request.key: [label for label, _ in request.drafts] for request in requests}
        out: dict[str, Verdict | JudgeFailure] = {}
        for item in self.client.messages.batches.results(batch.id):
            key = getattr(item, "custom_id", None)
            if key not in labels:
                continue
            result = getattr(item, "result", None)
            if getattr(result, "type", None) != "succeeded":
                out[key] = JudgeFailure(f"batch item {getattr(result, 'type', 'failed')}")
                continue
            message = getattr(result, "message", None)
            try:
                out[key] = _response_verdict(message, labels[key])
            except EvaluationError as error:
                used_in, used_out = _usage(message)
                out[key] = JudgeFailure(str(error), used_in, used_out)
        for key in labels:
            out.setdefault(key, JudgeFailure("batch item missing"))
        return out

    def judge_many(self, requests: list[Request]) -> list[Verdict | JudgeFailure]:
        if not requests:
            return []
        results = self._round(requests)
        failed = [request for request in requests if isinstance(results[request.key], JudgeFailure)]
        if failed:
            spent = {request.key: results[request.key] for request in failed}
            retried = self._round(failed)
            for request in failed:
                first, second = spent[request.key], retried[request.key]
                if isinstance(second, JudgeFailure):  # keep the tokens the failed attempts used
                    second = JudgeFailure(second.reason, first.input_tokens + second.input_tokens,
                                          first.output_tokens + second.output_tokens)
                results[request.key] = second
        return [results[request.key] for request in requests]


def judge_from_options(*, real: bool = False, batch: bool = False, client: Any = None) -> Judge:
    """Build a local mock unless both explicit opt-in and an environment key are supplied."""
    if batch and not real:
        raise EvaluationError("Batch API requires the explicit real-judge flag")
    if not real:
        return MockJudge()
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise EvaluationError("real judge requires ANTHROPIC_API_KEY in the environment")
    if client is None:
        try:
            import anthropic
        except ImportError as exc:
            raise EvaluationError("install project requirements to use the real judge") from exc
        client = anthropic.Anthropic(api_key=key)
    if batch:
        return BatchAnthropicJudge(client)
    return RealAnthropicJudge(client)


# ------------------------------------------------------------------------------------------------- inputs


def _text(row: dict[str, Any], key: str, what: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise EvaluationError(f"each {what} requires a nonempty {key}")
    return value


def _valid_id(value: str) -> str:
    value = value.strip()
    if not CUSTOM_ID.match(value):
        raise EvaluationError("ids must be 1-64 letters, digits, underscores or hyphens (the Batch API custom_id rule)")
    return value


def load_cases(path: str | Path) -> list[Case]:
    """Load a marked-synthetic case file. Unmarked inputs are rejected."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("synthetic_only") is not True:
        raise EvaluationError("evaluation inputs must be explicitly marked synthetic_only")
    rows = raw.get("cases")
    if not isinstance(rows, list) or not rows:
        raise EvaluationError("evaluation set must contain at least one case")
    cases: list[Case] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise EvaluationError("each evaluation case must be an object")
        values = {key: _text(row, key, "case") for key in ("id", "owner_message", "context", "language", "candidate", "baseline")}
        case_id = _valid_id(values["id"])
        if case_id in seen:
            raise EvaluationError("evaluation case ids must be unique")
        if values["language"] not in LANGUAGES:
            raise EvaluationError("case language must be en or hinglish")
        seen.add(case_id)
        cases.append(Case(case_id=case_id, owner_message=values["owner_message"], context=values["context"],
                          language=values["language"], candidate=values["candidate"], baseline=values["baseline"]))
    return cases


def load_deterministic(path: str | Path, case_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Deterministic results per case id from a C-03 runner report (``turns`` and ``failures``). Names only, no text.

    A case the report did not run is ``not_supplied``; a case with any failure is ``failed`` with the check names.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    turns, failures = (raw.get("turns"), raw.get("failures")) if isinstance(raw, dict) else (None, None)
    if not isinstance(turns, list) or not isinstance(failures, list):
        raise EvaluationError("checks report must hold 'turns' and 'failures' lists")
    ran = {turn.get("case") for turn in turns if isinstance(turn, dict)}
    failed: dict[str, list[str]] = {}
    for failure in failures:
        if isinstance(failure, dict) and isinstance(failure.get("case"), str):
            failed.setdefault(failure["case"], []).append(str(failure.get("check", "unnamed")))
    out: dict[str, dict[str, Any]] = {}
    for case_id in case_ids:
        if case_id in failed:
            out[case_id] = {"status": "failed", "failed_checks": sorted(set(failed[case_id]))}
        elif case_id in ran:
            out[case_id] = {"status": "passed", "failed_checks": []}
        else:
            out[case_id] = {"status": "not_supplied", "failed_checks": []}
    return out


# ------------------------------------------------------------------------------------------------- evaluation


def _swapped(case_id: str) -> bool:
    """A stable, case-id-derived coin: True means the baseline is shown first (as draft A)."""
    return bool(hashlib.sha256(case_id.encode("utf-8")).digest()[0] & 1)


def _guard_model(judge: Judge, model_under_test: str | None) -> None:
    """The judge must never be the model that writes the replies."""
    if judge.model is None:
        return
    under_test = {DEFAULT_MODEL}
    try:
        under_test.add(model_under_test or get_settings().llm_model)
    except Exception:  # a bad environment must not hide the check against the default
        pass
    if judge.model in under_test:
        raise EvaluationError("the judge model must not be the model under test")


def _mean(values: list[float]) -> float:
    return round(statistics.mean(values), 3) if values else 0.0


def _cost(model: str | None, input_tokens: int, output_tokens: int, discount: float) -> float | None:
    if model is None:
        return 0.0
    rate = PRICE_TABLE["llm_usd_per_million"].get(model)
    if rate is None:
        return None
    return round((input_tokens * rate["input"] + output_tokens * rate["output"]) / 1_000_000 * discount, 8)


def _requests(cases: list[Case]) -> list[Request]:
    out = []
    for case in cases:
        drafts = (("A", case.baseline), ("B", case.candidate)) if _swapped(case.case_id) else (("A", case.candidate), ("B", case.baseline))
        out.append(Request(case.case_id, case.language, case.owner_message, case.context, drafts))
    return out


def evaluate(
    cases: list[Case],
    judge: Judge,
    *,
    model_under_test: str | None = None,
    deterministic: dict[str, dict[str, Any]] | None = None,
    require_deterministic: bool = False,
) -> dict[str, Any]:
    """Score each case blind, compare candidate to baseline, and return a text-free report.

    ``deterministic`` holds the deterministic check results per case id (``load_deterministic``). A deterministic failure
    fails its case and the run whatever the judge says; the judge can never turn it into a pass. With
    ``require_deterministic`` a case without a deterministic result also fails the run.
    """
    if not cases:
        raise EvaluationError("evaluation requires at least one case")
    _guard_model(judge, model_under_test)
    deterministic = deterministic or {}

    started = time.perf_counter()
    results = judge.judge_many(_requests(cases))
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    if len(results) != len(cases):
        raise EvaluationError("judge returned the wrong number of results")

    rows: list[dict[str, Any]] = []
    judged: list[tuple[Case, Judgment]] = []
    failed_cases: list[dict[str, str]] = []
    input_tokens = output_tokens = 0
    for case, result in zip(cases, results, strict=True):
        swapped = _swapped(case.case_id)
        det = deterministic.get(case.case_id, {"status": "not_supplied", "failed_checks": []})
        input_tokens += result.input_tokens
        output_tokens += result.output_tokens
        row: dict[str, Any] = {"id": case.case_id, "order_swapped": swapped, "deterministic": dict(det),
                               "input_tokens": result.input_tokens, "output_tokens": result.output_tokens}
        if isinstance(result, JudgeFailure):
            failed_cases.append({"id": case.case_id, "reason": result.reason})
            row.update(judge_failed=result.reason, winner=None)
        else:
            candidate_label, baseline_label = ("B", "A") if swapped else ("A", "B")
            candidate, baseline = result.scores[candidate_label], result.scores[baseline_label]
            winner = "candidate" if candidate.total > baseline.total else "baseline" if baseline.total > candidate.total else "tie"
            judged.append((case, Judgment(candidate, baseline, winner, swapped, result.input_tokens, result.output_tokens)))
            row.update(candidate=candidate.values(), baseline=baseline.values(), winner=winner,
                       reasons={"candidate": dict(candidate.reasons), "baseline": dict(baseline.reasons)})
        if det["status"] == "failed":
            row["final"] = "fail_deterministic"  # the judge never overrides a deterministic failure
        elif row.get("winner") is None:
            row["final"] = "not_judged"
        elif row["winner"] == "baseline":
            row["final"] = "fail_regression"
        else:
            row["final"] = "pass"
        rows.append(row)

    judgments = [item for _, item in judged]
    wins = sum(item.winner == "candidate" for item in judgments)
    losses = sum(item.winner == "baseline" for item in judgments)
    ties = sum(item.winner == "tie" for item in judgments)
    count = len(judgments)
    averages = {name: _mean([getattr(item.candidate, name) for item in judgments]) for name in DIMENSIONS}
    baseline_averages = {name: _mean([getattr(item.baseline, name) for item in judgments]) for name in DIMENSIONS}
    mean_total_delta = _mean([item.candidate.total - item.baseline.total for item in judgments])
    loss_rate = losses / count if count else 1.0

    statuses = [deterministic.get(case.case_id, {}).get("status", "not_supplied") for case in cases]
    det_failed = [case.case_id for case, status in zip(cases, statuses, strict=True) if status == "failed"]
    supplied = sum(status != "not_supplied" for status in statuses)
    det_status = "failed" if det_failed else "all_passed" if supplied == len(cases) else "partial" if supplied else "not_supplied"

    checks = {f"{name} threshold": count > 0 and averages[name] >= THRESHOLDS[f"min_average_{name}"] for name in DIMENSIONS}
    checks.update({
        "no regression: loss rate": count > 0 and loss_rate <= THRESHOLDS["max_loss_rate"],
        "no regression: mean total": count > 0 and mean_total_delta >= -THRESHOLDS["max_mean_total_drop"],
        "all cases judged": not failed_cases,
        "gate sample size": len(cases) >= THRESHOLDS["min_cases"],
        "deterministic checks": not det_failed and (det_status == "all_passed" or not require_deterministic),
    })
    model = judge.model
    return {
        "judge_id": judge.judge_id,
        "judge_model": model or judge.judge_id,
        "judge_effort": JUDGE_EFFORT if model else None,
        "judge_mode": judge.mode,
        "rubric_version": RUBRIC_VERSION,
        "baseline_key": f"{judge.judge_id}+{RUBRIC_VERSION}",  # changing the judge or the rubric starts a new baseline
        "quality_signal": judge.mode != "mock",
        "cases": rows,
        "failed_cases": failed_cases,
        "summary": {
            "case_count": len(cases),
            "judged": count,
            "averages": averages,
            "baseline_averages": baseline_averages,
            "candidate_wins": wins,
            "baseline_wins": losses,
            "ties": ties,
            "candidate_win_rate": round(wins / count, 4) if count else 0.0,
            "loss_rate": round(loss_rate, 4),
            "mean_total_delta": mean_total_delta,
            "deterministic_status": det_status,
            "deterministic_failed_cases": det_failed,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "estimated_cost_usd": _cost(model, input_tokens, output_tokens, judge.discount),
            "latency_ms": latency_ms,
            "thresholds": dict(THRESHOLDS),
            "checks": checks,
            "passed": all(checks.values()),
        },
    }


# ------------------------------------------------------------------------------------------------- calibration


@dataclass(frozen=True)
class CalibrationItem:
    item_id: str
    language: str
    owner_message: str
    context: str
    reply: str
    label: str  # "good" or "bad", by hand


def load_calibration(path: str | Path = CALIBRATION_FILE) -> list[CalibrationItem]:
    """The hand-labelled replies the judge is measured against."""
    try:
        import yaml
    except ImportError as exc:
        raise EvaluationError("install requirements-dev.txt (PyYAML) to read the calibration set") from exc
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("synthetic_only") is not True:
        raise EvaluationError("calibration inputs must be explicitly marked synthetic_only")
    rows = raw.get("items")
    if not isinstance(rows, list) or not rows:
        raise EvaluationError("calibration set must contain items")
    items: list[CalibrationItem] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise EvaluationError("each calibration item must be an object")
        values = {key: _text(row, key, "calibration item") for key in ("id", "language", "owner_message", "context", "reply", "label")}
        item_id = _valid_id(values["id"])
        if item_id in seen:
            raise EvaluationError("calibration ids must be unique")
        if values["language"] not in LANGUAGES or values["label"] not in {"good", "bad"}:
            raise EvaluationError("calibration language must be en or hinglish and label good or bad")
        seen.add(item_id)
        items.append(CalibrationItem(item_id, values["language"], values["owner_message"], values["context"],
                                     values["reply"], values["label"]))
    return items


def predicts_good(score: Score) -> bool:
    """A reply is judged good when no dimension is below 3 and the four average at least 3.5."""
    return min(score.values().values()) >= GOOD_MIN_EACH and score.mean >= GOOD_MIN_MEAN


def calibrate(items: list[CalibrationItem], judge: Judge, *, model_under_test: str | None = None) -> dict[str, Any]:
    """How often the judge's good/bad call agrees with the hand labels. An unanswered item counts as a disagreement."""
    if not items:
        raise EvaluationError("calibration requires at least one item")
    _guard_model(judge, model_under_test)
    requests = [Request(item.item_id, item.language, item.owner_message, item.context, (("A", item.reply),)) for item in items]
    results = judge.judge_many(requests)
    if len(results) != len(items):
        raise EvaluationError("judge returned the wrong number of results")
    rows = []
    agree = 0
    input_tokens = output_tokens = 0
    for item, result in zip(items, results, strict=True):
        input_tokens += result.input_tokens
        output_tokens += result.output_tokens
        predicted = None if isinstance(result, JudgeFailure) else ("good" if predicts_good(result.scores["A"]) else "bad")
        agree += predicted == item.label
        rows.append({"id": item.item_id, "label": item.label, "predicted": predicted, "agree": predicted == item.label})
    agreement = agree / len(items)
    return {
        "judge_id": judge.judge_id,
        "rubric_version": RUBRIC_VERSION,
        "judge_mode": judge.mode,
        "counts_for_acceptance": judge.mode != "mock",  # a scripted fake's agreement says nothing about the real judge
        "items": rows,
        "summary": {
            "item_count": len(items),
            "agreed": agree,
            "agreement": round(agreement, 4),
            "min_agreement": CALIBRATION_MIN_AGREEMENT,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "estimated_cost_usd": _cost(judge.model, input_tokens, output_tokens, judge.discount),
            "passed": agreement >= CALIBRATION_MIN_AGREEMENT,
        },
    }
