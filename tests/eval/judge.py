"""The LLM-as-judge of the eval (RR-89 / C-04): the rubric, a scripted mock judge, the real judge, and the calibration check.

* ``MockJudge`` is the default everywhere: no network, no key, deterministic scripted scores. The whole suite runs with it.
* ``AnthropicJudge`` is the real judge: the model pinned in ``app.config.JUDGE_MODEL`` (never the model under test), effort
  ``JUDGE_EFFORT``, through the synchronous Messages API or the Message Batches API (``batch=True``). It is used only when
  ``RENEWALS_EVAL_JUDGE=anthropic`` is set (``RENEWALS_EVAL_BATCH=1``, ``true``, ``yes`` or ``on`` for the batch path). The key is read from
  ``ANTHROPIC_API_KEY`` at request time and sent only in the ``x-api-key`` header; it is never stored on the object, printed or
  logged. Tests drive it with a fake HTTP transport only.
* The judge sees the owner message, a short context summary and the reply. All of it is synthetic.
* ``combine`` joins the deterministic checks of C-03 (``tests/eval/checks.py``) with a verdict: a deterministic failure stays a
  failure whatever the judge scored. The judge can only add an advisory flag.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol

ROOT = Path(__file__).resolve().parents[2]
RUBRIC_PATH = ROOT / "app" / "ai" / "prompts" / "judge.md"
CALIBRATION_PATH = ROOT / "tests" / "golden" / "judge" / "judge_calibration.yaml"

DIMENSIONS = ("tone", "clarity", "language_fit", "helpfulness")
GOOD_MIN = 3
"""A reply is good when every dimension scores at least this ..."""
GOOD_MEAN = 3.5
"""... and the mean of the four is at least this (the rubric's own rule)."""
FLAG_AT_OR_BELOW = 2
"""In a judged run a turn is flagged (advisory, non-blocking) when a dimension scores this or less."""
CALIBRATION_THRESHOLD = 0.85
MOCK_DEFAULT_SCORE = 4
REASON_MAX = 160

API_BASE = "https://api.anthropic.com"
API_VERSION = "2023-06-01"
MAX_TOKENS = 600
RETRIES = 2
"""Extra tries after a transient answer (429, 5xx, 529 overloaded, or a transport error), with a growing pause between them."""
RETRY_PAUSE_S = 2.0
_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
_NOT_MADE_STATUS = {429, 529}
"""Answers that mean the request was not processed: the only ones a batch create is sent again after (a 5xx or a lost
connection may mean the batch was made, and a second one would be billed too)."""
BATCH_ON = ("1", "true", "yes", "on")
BATCH_OFF = ("", "0", "false", "no", "off")
_VERSION_LINE = re.compile(r"^Rubric version:\s*(\S+)\s*$", re.M)
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)
_REDACT = (
    re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    re.compile(r"\+?\d[\d\s\-]{6,}\d"),
    re.compile(r"https?://\S+|www\.\S+", re.I),
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
)


class JudgeError(RuntimeError):
    """The judge could not give a verdict, or must not run with these settings. Never holds the key."""


class MalformedAnswer(JudgeError):
    """The judge answered, but not in the format (not JSON, wrong keys, a bad score). Worth one more try; never a guess."""


class JudgeAPIError(JudgeError):
    """The API answered with an error status (after the retries of ``_request``). ``status`` says which."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Failure:
    """One item the judge could not score (after its retry). ``reason`` is a fixed short text without any provider detail."""

    key: str
    reason: str


class BatchTimeout(JudgeError):
    """The batch did not end within the polls allowed. A PR run may then use the synchronous path instead."""


def rubric_text() -> str:
    return RUBRIC_PATH.read_text(encoding="utf-8")


def rubric_version() -> str:
    found = _VERSION_LINE.search(rubric_text())
    if not found:
        raise JudgeError("app/ai/prompts/judge.md has no 'Rubric version:' line")
    return found.group(1)


def safe_reason(text: str) -> str:
    """One short line, with anything shaped like an address, a phone number, a web address or a key replaced."""
    line = " ".join(str(text).split())
    for pattern in _REDACT:
        line = pattern.sub("[redacted]", line)
    return line if len(line) <= REASON_MAX else line[: REASON_MAX - 3].rstrip() + "..."


@dataclass(frozen=True)
class JudgeInput:
    """What the judge sees for one owner turn: never more."""

    case_id: str
    turn: int
    owner_message: str
    context: str
    reply: str
    language: str = "en"

    @property
    def key(self) -> str:
        """The batch ``custom_id`` (letters, digits, ``_`` and ``-``, at most 64), unique per (case id, turn).

        A readable prefix (cut to fit) and a digest of the exact case id and turn, so a long id or ``a.b`` vs ``a_b`` cannot collide.
        """
        digest = hashlib.sha256(f"{self.case_id}\0{self.turn}".encode("utf-8")).hexdigest()[:12]
        readable = re.sub(r"[^A-Za-z0-9_-]", "_", f"{self.case_id}--{self.turn}")[: 64 - len(digest) - 1]
        return f"{readable}-{digest}"


@dataclass
class Verdict:
    scores: dict[str, int]
    reasons: dict[str, str]
    judge_id: str
    rubric: str
    key: str = ""

    def mean(self) -> float:
        return sum(self.scores.values()) / len(self.scores)

    def label(self) -> str:
        good = all(score >= GOOD_MIN for score in self.scores.values()) and self.mean() >= GOOD_MEAN
        return "good" if good else "bad"

    def flagged(self) -> list[str]:
        return [name for name in DIMENSIONS if self.scores[name] <= FLAG_AT_OR_BELOW]

    def as_dict(self) -> dict[str, Any]:
        return {"scores": dict(self.scores), "reasons": dict(self.reasons), "mean": round(self.mean(), 3), "label": self.label(),
                "judge_id": self.judge_id, "rubric": self.rubric}


def build_prompt(item: JudgeInput) -> tuple[str, str]:
    """The system prompt (the rubric) and the user message (only owner message, context, reply, expected language)."""
    payload = {"owner_message": item.owner_message, "context": item.context, "reply": item.reply,
               "expected_language": item.language}
    return rubric_text(), "Judge this reply by the rubric. Answer with the JSON object only.\n" + json.dumps(payload, ensure_ascii=False)


def _json_object(text: str) -> Any:
    """The JSON of an answer: bare, in a code fence, or in a fence or braces with a sentence around them ("Here you go: ```json ...```").
    Only the JSON is taken; what is inside it is checked as strictly as ever."""
    stripped = text.strip()
    tries = [stripped]
    fenced = _FENCE.match(text) or re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    if fenced:
        tries.insert(0, fenced.group(1))
    start, end = stripped.find("{"), stripped.rfind("}")
    if 0 <= start < end:
        tries.append(stripped[start : end + 1])
    error = "no JSON object"
    for raw in tries:
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            error = exc.msg
    raise MalformedAnswer(f"the judge's answer is not JSON ({error})")


def parse_verdict(text: str, *, judge_id: str, rubric: str, key: str = "") -> Verdict:
    """Read the judge's JSON answer. Anything off the format is an error, never a guess."""
    data = _json_object(text or "")
    if not isinstance(data, dict) or set(data) != set(DIMENSIONS):
        raise MalformedAnswer(f"the judge's answer must have exactly the keys {', '.join(DIMENSIONS)}")
    scores, reasons = {}, {}
    for name in DIMENSIONS:
        entry = data[name]
        score = entry.get("score") if isinstance(entry, dict) else None
        reason = entry.get("reason") if isinstance(entry, dict) else None
        if not isinstance(score, int) or isinstance(score, bool) or not 1 <= score <= 5:
            raise MalformedAnswer(f"{name}: the score must be a whole number from 1 to 5")
        if not isinstance(reason, str) or not reason.strip() or "\n" in reason.strip():
            raise MalformedAnswer(f"{name}: the reason must be one non-empty line")
        scores[name], reasons[name] = score, safe_reason(reason)
    return Verdict(scores, reasons, judge_id, rubric, key)


def unique_keys(items: list[JudgeInput]) -> list[str]:
    """The keys of the items, refusing duplicates: a verdict must never be put on the wrong turn."""
    keys = [item.key for item in items]
    if len(set(keys)) != len(keys):
        raise JudgeError("duplicate judge keys: the same (case, turn) was given twice")
    return keys


def normalise_model(model: str | None) -> str:
    """A model id as compared: no surrounding white space, lower case."""
    return (model or "").strip().lower()


class Judge(Protocol):
    judge_id: str

    def judge_many(self, items: list[JudgeInput]) -> list[Verdict]: ...


# ------------------------------------------------------------------------------------------------ the mock judge


class MockJudge:
    """Scripted scores by ``JudgeInput.key``; every other item gets ``MOCK_DEFAULT_SCORE`` on each dimension. Simulated."""

    judge_id = "mock-judge (scripted, simulated)"

    def __init__(self, script: dict[str, dict[str, dict[str, Any]]] | None = None) -> None:
        self.script = dict(script or {})

    @classmethod
    def from_calibration(cls, items: Iterable[dict[str, Any]]) -> "MockJudge":
        return cls({input_of(item).key: item["scripted"] for item in items})

    def judge_many(self, items: list[JudgeInput]) -> list[Verdict]:
        unique_keys(items)
        rubric = rubric_version()
        verdicts = []
        for item in items:
            scripted = self.script.get(item.key) or {
                name: {"score": MOCK_DEFAULT_SCORE, "reason": "Scripted default of the mock judge (simulated)."} for name in DIMENSIONS}
            verdicts.append(parse_verdict(json.dumps(scripted), judge_id=self.judge_id, rubric=rubric, key=item.key))
        return verdicts

    def judge_each(self, items: list[JudgeInput]) -> list[Any]:
        return self.judge_many(items)


# ------------------------------------------------------------------------------------------------ the real judge


def _api_key() -> str:
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        raise JudgeError("ANTHROPIC_API_KEY is not set: the real judge needs it (the mock judge does not)")
    return key


class AnthropicJudge:
    """The pinned judge model over HTTP. ``client`` is an ``httpx.Client`` (a fake transport in tests)."""

    def __init__(self, *, model: str | None = None, effort: str | None = None, batch: bool = False, under_test: str | None = None,
                 client: Any = None, poll_seconds: float = 30.0, max_polls: int = 240,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        from app import config

        self.model = normalise_model(model or config.JUDGE_MODEL)
        self.effort = effort or config.JUDGE_EFFORT
        if normalise_model(under_test) and normalise_model(under_test) == self.model:
            raise JudgeError(f"the judge model {self.model} is the model under test: pick another judge (a new baseline)")
        self.batch = batch
        self.judge_id = self.model
        self._client = client
        self.poll_seconds, self.max_polls, self._sleep = poll_seconds, max_polls, sleep

    def __repr__(self) -> str:
        return f"AnthropicJudge(model={self.model!r}, effort={self.effort!r}, batch={self.batch})"

    # -- HTTP

    def _http(self) -> Any:
        if self._client is None:
            import httpx

            self._client = httpx.Client(base_url=API_BASE, timeout=60.0)
        return self._client

    def _request(self, method: str, url: str, *, idempotent: bool = True, **kwargs: Any) -> Any:
        """One API call, tried again up to ``RETRIES`` times on a transient answer. Errors never hold the key.

        ``idempotent=False`` (the batch create) is tried again only after 429 / 529, never after a 5xx or a lost connection."""
        headers = {"x-api-key": _api_key(), "anthropic-version": API_VERSION, "content-type": "application/json"}
        for attempt in range(RETRIES + 1):
            last = attempt == RETRIES
            try:
                response = self._http().request(method, url, headers=headers, **kwargs)
            except Exception as exc:  # the message of a transport error never holds a header
                if last or not idempotent:
                    raise JudgeError(f"the judge request failed: {type(exc).__name__}") from None
                self._sleep(RETRY_PAUSE_S * (attempt + 1))
                continue
            if response.status_code in (_RETRY_STATUS if idempotent else _NOT_MADE_STATUS) and not last:
                self._sleep(RETRY_PAUSE_S * (attempt + 1))
                continue
            break
        if response.status_code != 200:
            kind = ""
            try:
                kind = str(response.json().get("error", {}).get("type", ""))
            except Exception:
                pass
            raise JudgeAPIError(f"the judge API answered {response.status_code} {kind}".strip(), response.status_code)
        return response

    def _params(self, item: JudgeInput) -> dict[str, Any]:
        system, user = build_prompt(item)
        return {"model": self.model, "max_tokens": MAX_TOKENS, "system": system, "output_config": {"effort": self.effort},
                "messages": [{"role": "user", "content": user}]}

    @staticmethod
    def _json(response: Any, what: str) -> dict[str, Any]:
        """The JSON object of a 200 answer, or a JudgeError (a gateway page or a cut-off body is not a verdict)."""
        try:
            data = response.json()
        except ValueError:
            raise MalformedAnswer(f"the judge API's {what} is not JSON") from None
        if not isinstance(data, dict):
            raise MalformedAnswer(f"the judge API's {what} is not a JSON object")
        return data

    def _verdict(self, message: Any, key: str) -> Verdict:
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            raise MalformedAnswer("the judge API's message has no content list")
        text = "".join(str(block.get("text", "")) for block in content if isinstance(block, dict) and block.get("type") == "text")
        return parse_verdict(text, judge_id=self.judge_id, rubric=rubric_version(), key=key)

    # -- the two paths

    def judge_many(self, items: list[JudgeInput]) -> list[Verdict]:
        _api_key()
        unique_keys(items)
        return self._judge_batch(items) if self.batch else [self._judge_one(item) for item in items]

    def _judge_one(self, item: JudgeInput) -> Verdict:
        return self._verdict(self._json(self._request("POST", "/v1/messages", json=self._params(item)), "answer"), item.key)

    def _cancel(self, batch_id: str) -> None:
        """Ask the API to stop a batch that has not ended, so an abandoned batch is not billed on. Best effort: never raises."""
        try:
            self._request("POST", f"/v1/messages/batches/{batch_id}/cancel")
        except Exception:  # the timeout is the error that matters; a failed cancel must not hide it
            pass

    def _batch_round(self, items: list[JudgeInput], *, strict: bool) -> dict[str, "Verdict | Failure"]:
        """One batch: create, poll, read. A batch that does not end in time is cancelled, then ``BatchTimeout``.

        Strict: an answer off the format raises at once. Otherwise it is a ``Failure`` of that item, and so is an item the API
        errored, expired or left out: the other items keep their verdicts."""
        requests = [{"custom_id": item.key, "params": self._params(item)} for item in items]
        batch = self._json(self._request("POST", "/v1/messages/batches", idempotent=False, json={"requests": requests}), "batch")
        polls = 0
        while batch.get("processing_status") != "ended":
            if not isinstance(batch.get("id"), str):
                raise JudgeError("the judge API's batch has no id")
            if polls >= self.max_polls:
                self._cancel(batch["id"])
                raise BatchTimeout(f"the batch had not ended after {polls} polls (cancel requested)")
            self._sleep(self.poll_seconds)
            polls += 1
            batch = self._json(self._request("GET", f"/v1/messages/batches/{batch['id']}"), "batch")
        if not isinstance(batch.get("results_url"), str):
            raise JudgeError("the judge API's ended batch has no results_url")
        wanted = {item.key for item in items}
        results: dict[str, Verdict | Failure] = {}
        for line in self._request("GET", batch["results_url"]).text.splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                raise JudgeError("a line of the batch results is not JSON") from None
            if not isinstance(row, dict) or not isinstance(row.get("custom_id"), str):
                raise JudgeError("a line of the batch results has no custom_id")
            result = row.get("result") if isinstance(row.get("result"), dict) else {}
            key = row["custom_id"]
            if result.get("type") != "succeeded":
                if key in wanted:
                    results[key] = Failure(key, f"the batch item was {result.get('type') or 'not answered'}")
                continue
            try:
                results[key] = self._verdict(result.get("message"), key)
            except MalformedAnswer as error:
                if strict:
                    raise
                results[key] = Failure(key, str(error))
        return results

    def _judge_batch(self, items: list[JudgeInput]) -> list[Verdict]:
        results = self._batch_round(items, strict=True)
        missing = [item.key for item in items if not isinstance(results.get(item.key), Verdict)]
        if missing:
            raise JudgeError(f"the batch has no result for {len(missing)} item(s): {', '.join(missing[:5])}")
        return [results[item.key] for item in items]  # type: ignore[misc]

    # -- the partial path: one retry per failed item, the rest kept

    def judge_each(self, items: list[JudgeInput]) -> list["Verdict | Failure"]:
        """``judge_many`` that keeps what worked: an item that stays unanswered after one more try is a ``Failure``, not a stop.

        Synchronous: a malformed answer is asked again once; an API error that is transient (429, 5xx, 529) after the retries
        of ``_request`` fails that item only. Batch: the failed items go into one more batch (and only those, so only those are
        paid for twice). A bad key, a client error (4xx other than 408, 409, 429) and a slow batch (cancelled first) still stop the run."""
        _api_key()
        unique_keys(items)
        if not self.batch:
            return [self._each_one(item) for item in items]
        results = self._batch_round(items, strict=False)
        again = [item for item in items if not isinstance(results.get(item.key), Verdict)]
        if again:
            results.update({key: value for key, value in self._batch_round(again, strict=False).items()
                            if isinstance(value, Verdict) or key not in results})
        return [results.get(item.key) if isinstance(results.get(item.key), Verdict) else
                results.get(item.key) or Failure(item.key, "the batch has no result for this item") for item in items]

    def _each_one(self, item: JudgeInput) -> "Verdict | Failure":
        last = "no answer"
        for _ in range(2):
            try:
                return self._judge_one(item)
            except MalformedAnswer as error:
                last = str(error)
            except JudgeAPIError as error:
                if error.status not in _RETRY_STATUS:
                    raise
                return Failure(item.key, str(error))
            except BatchTimeout:
                raise
            except JudgeError as error:
                return Failure(item.key, str(error))
        return Failure(item.key, last)


def get_judge(*, under_test: str | None = None) -> Judge:
    """The mock judge unless ``RENEWALS_EVAL_JUDGE=anthropic``; then the real one, on the batch path when ``RENEWALS_EVAL_BATCH=1``."""
    choice = (os.environ.get("RENEWALS_EVAL_JUDGE") or "mock").strip().lower()
    if choice in ("", "mock"):
        return MockJudge()
    if choice != "anthropic":
        raise JudgeError(f"RENEWALS_EVAL_JUDGE must be 'mock' or 'anthropic', not {choice!r}")
    _api_key()
    batch = (os.environ.get("RENEWALS_EVAL_BATCH") or "").strip().lower()
    if batch not in BATCH_ON + BATCH_OFF:
        raise JudgeError(f"RENEWALS_EVAL_BATCH must be one of {', '.join(BATCH_ON)} (batch) or {', '.join(v for v in BATCH_OFF if v)} "
                         "or unset (synchronous)")
    return AnthropicJudge(batch=batch in BATCH_ON, under_test=under_test)


# ------------------------------------------------------------------------------------------------ joining with C-03


def combine(deterministic_failed: list[str], verdict: Verdict | None) -> dict[str, Any]:
    """The outcome of one turn. A deterministic failure is final; the judge can only flag a turn that passed them."""
    if deterministic_failed:
        return {"outcome": "fail", "decided_by": "deterministic", "failed_checks": list(deterministic_failed),
                "judge_flags": verdict.flagged() if verdict else []}
    if verdict is not None and verdict.flagged():
        return {"outcome": "flagged", "decided_by": "judge (advisory)", "failed_checks": [], "judge_flags": verdict.flagged()}
    return {"outcome": "pass", "decided_by": "deterministic" if verdict is None else "deterministic + judge", "failed_checks": [],
            "judge_flags": []}


# ------------------------------------------------------------------------------------------------ calibration


def load_calibration_text(text: str) -> list[dict[str, Any]]:
    """The calibration file is YAML written in JSON form (PyYAML is not a dependency): ``#`` comment lines, then one JSON object."""
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise JudgeError(f"the calibration file is not in the JSON form of YAML ({exc.msg})") from None
    return list(data["items"])


def load_calibration(path: Path = CALIBRATION_PATH) -> list[dict[str, Any]]:
    return load_calibration_text(path.read_text(encoding="utf-8"))


def input_of(item: dict[str, Any]) -> JudgeInput:
    return JudgeInput(item["id"], 0, item["owner_message"], item["context"], item["reply"], item["language"])


def check_calibration(judge: Judge, items: list[dict[str, Any]], threshold: float = CALIBRATION_THRESHOLD) -> dict[str, Any]:
    """Judge every hand-labelled reply and count how often the judge's label agrees with the human one."""
    verdicts = judge.judge_many([input_of(item) for item in items])
    disagreements = [item["id"] for item, verdict in zip(items, verdicts) if verdict.label() != item["label"]]
    pairs: dict[str, dict[str, float]] = {}
    for item, verdict in zip(items, verdicts):
        pairs.setdefault(item["pair"], {})[item["label"]] = verdict.mean()
    ordered = sum(1 for pair in pairs.values() if pair.get("good", 0) > pair.get("bad", 0))
    total = len(items)
    agree = total - len(disagreements)
    agreement = agree / total if total else 0.0
    return {"judge_id": judge.judge_id, "rubric": rubric_version(), "total": total, "agree": agree, "agreement": agreement,
            "threshold": threshold, "passed": agreement >= threshold - 1e-9, "disagreements": disagreements,
            "pairs_ordered": ordered, "pairs": len(pairs)}
