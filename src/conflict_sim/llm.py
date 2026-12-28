"""One completion interface for a local demo and the optional OpenAI SDK."""

import hashlib
import itertools
import json
import logging
import math
import os
import random
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np
from pydantic import BaseModel

from .models import EXPRESSION_VALENCE, Expression
from .usage_audit import (
    annotate,
    completion_metadata,
    current_call_type,
    embedding_metadata,
    log_call,
    traced,
)

if TYPE_CHECKING:
    from openai import OpenAI


class LLMError(RuntimeError):
    """A failed or incomplete API response; never interpreted as silence."""


class CallStopped(LLMError):
    """The run was asked to stop (SIGTERM/SIGINT) while a call waited out a 429 or a Flex
    refusal: the wait ends at once and the run pauses, as a budget stop does."""

    def __str__(self) -> str:
        return "stopped"


def _sleep(seconds: float, stop: "threading.Event | None") -> None:
    """Wait, unless `stop` is set first: then raise at once (a backoff can be a minute)."""
    if stop is None:
        time.sleep(seconds)
    elif stop.is_set() or stop.wait(max(seconds, 0.0)):
        raise CallStopped()


# C-16 (2026-10-02): 20 agents ran over the 200k tokens/minute limit for minutes at a time.
RATE_LIMIT_WAITS = 12  # attempts after the SDK's own retries, about ten minutes in all
RATE_LIMIT_SECONDS = 30.0  # when the response names no reset time
# Flex processing (service_tier="flex", half price) answers more slowly and now and then with
# 429 Resource Unavailable, which is not billed. OpenAI's guide raises the client timeout to
# 15 minutes; after FLEX_ATTEMPTS refusals the call goes to standard processing instead.
FLEX_TIMEOUT = 900.0
FLEX_ATTEMPTS = 2
# Flex calls go out with the SDK's own retries off (they stacked 8 retries under ours), so the
# loop below decides: a per-minute limit is waited out and retried on Flex; only Flex being out
# of capacity falls back to standard processing, and with `flex_fallback` off not even that:
# the call waits, backing off to FLEX_BACKOFF_CAP, for up to FLEX_WAITS tries (hours in all).
FLEX_BACKOFF_CAP = 60.0
FLEX_WAITS = 240
_CAPACITY = re.compile(r"resource.?unavailable|capacity|flex.*(unavailable|busy)", re.IGNORECASE)


class SharedRateGate:
    """One API budget shared by runs in the same process (experiment --parallel-runs): at most
    `max_in_flight` calls at once across them, and a per-minute limit (429) any of them meets
    makes all of them hold off until it has passed, instead of each run hammering the API on its
    own schedule. Flex being out of capacity is not such a limit: only the refused call waits.
    A backend without a gate (a single run) waits on its own, as it always did."""

    def __init__(self, max_in_flight: int):
        if max_in_flight < 1:
            raise ValueError("max_in_flight must be at least 1")
        self.max_in_flight = max_in_flight
        self._slots = threading.BoundedSemaphore(max_in_flight)
        self._lock = threading.Lock()
        self.cooldown_until = 0.0  # time.monotonic() before which nobody calls
        self.in_flight = self.peak = self.cooldowns = 0

    def cool_down(self, seconds: float) -> None:
        """Everyone waits at least `seconds` from now (a later deadline already set stands)."""
        with self._lock:
            self.cooldown_until = max(self.cooldown_until, time.monotonic() + seconds)
            self.cooldowns += 1

    def _remaining(self) -> float:
        with self._lock:
            return self.cooldown_until - time.monotonic()

    @contextmanager
    def slot(self, stop: "threading.Event | None" = None):
        """A call's turn: after any cooldown, within the in-flight limit. A cooldown set while
        this call queued for a slot is waited out too (the slot is handed back meanwhile), and
        callers released together are spread over a moment instead of firing at once. With
        `stop`, every wait ends as soon as it is set (CallStopped)."""
        while True:
            if (wait := self._remaining()) > 0:
                started = time.monotonic()
                try:
                    _sleep(wait + random.uniform(0.0, 0.25), stop)
                finally:
                    log_call(
                        "shared_cooldown_wait", seconds=time.monotonic() - started, call_count=0
                    )
                continue
            while not self._slots.acquire(timeout=0.2):  # short, so a stop is seen while queued
                if stop is not None and stop.is_set():
                    raise CallStopped()
            if self._remaining() <= 0:
                break
            self._slots.release()  # someone got a 429 while this call queued: wait it out
        try:
            with self._lock:
                self.in_flight += 1
                self.peak = max(self.peak, self.in_flight)
            yield
        finally:
            with self._lock:
                self.in_flight -= 1
            self._slots.release()


def _backoff(attempt: int) -> float:
    """Exponential with jitter: 1, 2, 4, ... seconds, capped at FLEX_BACKOFF_CAP."""
    return min(FLEX_BACKOFF_CAP, 2.0**attempt) + random.uniform(0.0, 1.0)


def _flex_capacity(exc) -> bool:
    """Whether a 429 says Flex is out of capacity ("Resource Unavailable", not billed) rather
    than that this account went over its tokens or requests per minute. An exhausted per-minute
    budget in the headers settles it as a rate limit whatever the message says."""
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    remaining = ("x-ratelimit-remaining-tokens", "x-ratelimit-remaining-requests")
    if "0" in (headers.get(name) for name in remaining):
        return False
    code = str(getattr(exc, "code", "") or "")
    if code in ("rate_limit_exceeded", "tokens", "requests"):
        return False
    capacity_codes = ("resource_unavailable", "resource_exhausted")
    return code in capacity_codes or bool(_CAPACITY.search(str(exc)))


def _retry_after(headers) -> float | None:
    """Seconds until the limit resets, from `retry-after(-ms)` or `x-ratelimit-reset-*`
    ("42.396s", "1m2s", "120ms"), with jitter so waiting threads do not return together."""
    if (ms := headers.get("retry-after-ms")) is not None:
        seconds = float(ms) / 1000
    elif (after := headers.get("retry-after")) is not None and after.replace(".", "").isdigit():
        seconds = float(after)
    else:
        resets = [
            headers.get("x-ratelimit-reset-tokens"),
            headers.get("x-ratelimit-reset-requests"),
        ]
        parsed = [_duration(value) for value in resets if value]
        if not parsed:
            return None
        seconds = max(parsed)
    return min(seconds, 60.0) + random.uniform(1.0, 5.0)


def _duration(text: str) -> float:
    units = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
    parts = re.findall(r"([\d.]+)(ms|s|m|h)", text)
    return sum(float(number) * units[unit] for number, unit in parts)


def create_openai_client(env_file: Path) -> "OpenAI":
    """Read credentials outside Hydra config so they are not saved in run metadata."""
    try:
        from dotenv import load_dotenv
        from openai import OpenAI
    except ImportError as exc:
        raise LLMError("Install the LLM extra: uv sync --extra llm") from exc
    load_dotenv(env_file, override=False)
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        raise LLMError(f"Set OPENAI_API_KEY in {env_file} or your shell environment")
    return OpenAI(timeout=60.0, max_retries=8)  # 20 agents in parallel meet 429s; the SDK backs off


class LanguageModel(Protocol):
    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        temperature: float,
        json_mode: bool,
        schema: type[BaseModel] | None = None,
    ) -> str: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def strict_schema(model: type[BaseModel]) -> dict:
    """The model's JSON schema as OpenAI structured outputs accept it: every property required
    (an optional field stays nullable), no extra keys, and no `default` or `title` keywords."""

    def walk(node):
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        node = {k: walk(v) for k, v in node.items() if k not in ("default", "title")}
        if "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
        return node

    return walk(model.model_json_schema())


# A conversation payload carries a stress band, not the number: each band at its lower edge.
STRESS_BAND_FLOOR = {"medium": 0.4, "high": 0.7}


def expression_for(stress: float, mood: float) -> Expression:
    """The demo's fixed bands from internal state to a face; the first matching row wins."""
    if stress >= 0.7:
        return "anxious"
    if mood <= -0.6:
        return "angry"
    if mood <= -0.3:
        return "annoyed"
    if stress >= 0.4:
        return "tired"
    if mood >= 0.5:
        return "amused"
    if mood >= 0.2:
        return "pleased"
    return "neutral"


# The engine payload behind a narrative prompt (prompt style "human"): the agent sets it around
# each call, and the demo backend, which cannot read prose, reads this instead.
ENGINE_PAYLOAD: ContextVar[dict | None] = ContextVar("engine_payload", default=None)


class DemoBackend:
    """Rule-based smoke-test responses. These are not research observations.

    The prompt kind is read off the payload's top-level keys: `view` → act, `tasks` without
    `view` → daily plan, `utterances` → session decide (JSON mode) or speak (text). A narrative
    prompt is answered from `ENGINE_PAYLOAD`, in the engine's shape (ids, ticks).
    """

    EMBED_DIM = 32

    def __init__(self, *, blocked_nudge_ticks: int = 2, blocked_report_ticks: int = 4):
        self.blocked_nudge_ticks = blocked_nudge_ticks
        self.blocked_report_ticks = blocked_report_ticks

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        temperature: float,
        json_mode: bool,
        schema: type[BaseModel] | None = None,
    ) -> str:
        try:
            payload = json.loads(prompt)
        except ValueError:
            payload = ENGINE_PAYLOAD.get()
            if payload is None:
                raise
        if "finished_task" in payload:
            task = payload["finished_task"]
            text = f"{task['id']} ({task['description']}) is finished and ready for review."
            if task.get("deliverable"):
                cited = [i["id"] for i in task.get("inputs", [])]
                document = (
                    f"{task['id']}-1: {task['description']}, building on {cited or 'nothing'}."
                )
                return json.dumps({"document": document, "summary": text})
            return json.dumps({"summary": text})
        if "view" in payload:
            return json.dumps(
                self._act(payload["view"], payload.get("manager"), payload.get("task_notes", []))
            )
        if "tasks" in payload:
            return json.dumps({"plan": self._plan(payload)})
        if "appraise" in payload:
            return json.dumps({"appraisals": [
                {"person": p, "valence": 0.0, "arousal": 0.1, "reason": "They stayed on topic."}
                for p in payload["appraise"]
            ]})  # fmt: skip
        if "question" in payload:
            return json.dumps({"insights": self._insights(payload)})
        if "records" in payload:
            return json.dumps({"questions": self._questions(payload["records"])})
        if json_mode:
            return json.dumps(
                {
                    "urge": 0.6,
                    "reply_to": payload["utterances"][-1]["id"],
                    "reflection": "I still want to compare the cited passages. "
                    "I would like the discussion to resolve which source supports the claim.",
                    "expression": expression_for(
                        STRESS_BAND_FLOOR.get(payload.get("stress"), 0), payload.get("mood", 0)
                    ),
                    "importance": 3,
                    "valence": 0,
                    "arousal": 0.1,
                }
            )
        return "Could we compare the cited passages before changing the article?"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()[: self.EMBED_DIM]
            raw = [byte / 127.5 - 1 for byte in digest]
            norm = math.sqrt(sum(x * x for x in raw))
            vectors.append([x / norm for x in raw])
        return vectors

    def _act(self, view: dict, manager: str | None, notes: list[dict]) -> dict:
        expression = expression_for(view["stress"], view["mood"])
        valence = EXPRESSION_VALENCE[expression]
        action = {
            "expression": expression,
            "reflection": "Following the plan for now.",
            "importance": 3,
            "valence": valence,
            "arousal": abs(valence),
        }
        desk, food = _desk_and_food(
            view.get("places", {}), view["place"], view.get("resources", {})
        )
        if view["phase"] == "lunch":
            if view["present"] and view.get("places", {}).get(view["place"]) in EAT_KINDS:
                return action | {
                    "kind": "talk",
                    "targets": list(view["present"]),
                    "text": "How is your morning going?",
                }
            return action | {"kind": "eat", "place": food}
        # What the agent knows is blocked, from its own notes (the office's list is not shown).
        blocked_list = [
            {"task": n["task"], "waiting_on": w["task"], "owner": w.get("owner") or "nobody",
             "since_tick": n.get("since", view["tick"])}
            for n in notes
            if n.get("can_work") == "no"
            for w in n.get("waits_on", [])
        ]  # fmt: skip
        for blocked in blocked_list:
            waited = view["tick"] - blocked["since_tick"]
            if waited == self.blocked_report_ticks and manager is not None:
                text = f"{blocked['waiting_on']} has held up {blocked['task']} for {waited} ticks."
                return action | {"kind": "report", "target": manager, "text": text}
            if waited == self.blocked_nudge_ticks:
                text = f"Any update on {blocked['waiting_on']}? {blocked['task']} is waiting on it."
                return action | {"kind": "message", "target": blocked["owner"], "text": text}
        review = next(
            (
                task
                for task in view["tasks"]
                if task.get("lifecycle") == "review" and task.get("can_approve", False)
            ),
            None,
        )
        if review is not None:
            return action | {"kind": "approve", "task": review["id"]}
        unowned = next((task for task in view["tasks"] if task.get("role") == "assigner"), None)
        if unowned is not None:  # the demo manager hands it to whoever is nearby, else keeps it
            present = list(view["present"])
            target = present[0] if present else view["agent"]
            return action | {"kind": "assign", "task": unowned["id"], "target": target,
                             "targets": present[1:2]}  # fmt: skip
        waiting = {n["task"] for n in notes if n.get("can_work") == "no"}
        open_tasks = [
            task
            for task in view["tasks"]
            if task["progress"] < 1
            and task["id"] not in waiting
            and task.get("role", "owner") in ("owner", "contributor", "helper")
            and task.get("lifecycle", "ready") not in ("review", "done")
        ]
        if open_tasks:
            task = min(open_tasks, key=lambda t: t["due"])
            if task.get("role") == "owner" and task["remaining_ticks"] >= 3:
                if not task.get("help_wanted"):  # a long task asks for hands once
                    text = f"{task['id']} has {task['remaining_ticks']} ticks left; can you help?"
                    return action | {"kind": "ask_help", "task": task["id"], "text": text}
            return action | {"kind": "work", "task": task["id"], "place": desk}
        if view.get("help_wanted"):
            return action | {"kind": "help", "task": view["help_wanted"][0]["task"]}
        if view.get("resources", {}).get("weekly_break_slots") == 0:
            return action | {
                "kind": "rest",
                "place": desk,
                "reflection": "[preparation] Organize notes while colleagues rest.",
            }
        return action | {"kind": "rest"}

    def _plan(self, payload: dict) -> list[dict]:
        """Move to a desk, work the two most urgent tasks around lunch, chat over lunch, and leave
        the closing tick unplanned — what to do at the end of the day is a judgement."""
        first, last = payload["tick"], payload["last_tick"]
        desk, food = _desk_and_food(
            payload["places"], payload["place"], payload.get("resources", {})
        )
        if "replan" in payload:  # the rest of the day: work the most urgent tasks to the end
            tasks = sorted(
                (t for t in payload["tasks"] if t["progress"] < 1
                 and t.get("role", "owner") in ("owner", "contributor", "helper")),
                key=lambda task: task["due"],
            )  # fmt: skip
            return self._work(tasks[:2], first, last)
        lunch = payload.get("lunch", [first + (last + 1 - first) // 2])[0]
        tasks = sorted(
            (
                task
                for task in payload["tasks"]
                if task["progress"] < 1
                and task.get("role", "owner") in ("owner", "contributor", "helper")
            ),
            key=lambda task: task["due"],
        )
        blocks = [_block("move", first + 1, f"Settle in at the {desk}.", place=desk)]
        blocks += self._work(tasks[:2], first + 1, lunch)
        blocks.append(_block("eat", lunch + 1, f"Lunch at the {food}.", place=food))
        blocks.append(_block("talk", lunch + 4, "How is everyone's morning going?", place=food))
        blocks += self._work(tasks[:2], lunch + 4, last)
        return blocks

    @staticmethod
    def _work(tasks: list[dict], start: int, end: int) -> list[dict]:
        if not tasks:
            return [_block("rest", end, "Nothing assigned; stay available.")]
        ends = [start + (end - start) // 2, end] if len(tasks) == 2 else [end]
        return [
            _block("work", until, f"Work on {t['id']}: {t['description']}", task=t["id"])
            for t, until in zip(tasks, ends)
        ]

    @staticmethod
    def _questions(records: list[dict]) -> list[str]:
        """One question per person seen, most negative first; then a routine question."""
        by_subject: dict[str, float] = {}
        for record in records:
            for subject in record.get("subjects", []):
                by_subject[subject] = by_subject.get(subject, 0.0) + record.get("valence", 0.0)
        people = sorted(by_subject, key=lambda name: by_subject[name])
        return [f"How is working with {name} going?" for name in people[:2]] + [
            "What did I get done?"
        ]

    @staticmethod
    def _insights(payload: dict) -> list[dict]:
        question, records = payload["question"], payload["records"]
        subject = next((s for r in records for s in r.get("subjects", []) if s in question), None)
        cited = [r for r in records if subject is None or subject in r.get("subjects", [])][:3]
        valence = sum(r.get("valence", 0.0) for r in cited) / len(cited) if cited else 0.0
        text = (
            f"{subject} has been {'hard' if valence < 0 else 'fine'} to work with today."
            if subject
            else "The day went roughly as planned."
        )
        return [
            {
                "text": text,
                "evidence": [r["id"] for r in cited],
                "importance": 6 if subject else 4,
                "valence": round(valence, 2),
                "arousal": round(abs(valence), 2),
                "subjects": [subject] if subject else [],
            }
        ]


WORK_KINDS = ("desk", "office", "focus_room")
EAT_KINDS = ("pantry", "cafeteria")


def _desk_and_food(places: dict, here: str, resources: dict | None = None) -> tuple[str, str]:
    resources = resources or {}
    desk = next(
        (
            place
            for place, kind in places.items()
            if kind in WORK_KINDS and resources.get(place, 1) > 0
        ),
        here,
    )
    food_places = [place for place, kind in places.items() if kind in EAT_KINDS]
    food = max(food_places, key=lambda place: resources.get(place, 1), default=desk)
    return desk, food


def _block(kind: str, until: int, text: str, **arguments: str) -> dict:
    return {"kind": kind, "until": until, "text": text} | arguments


_FILE_LOCKS: dict[Path, threading.Lock] = {}
_FILE_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    """The process's one lock for an on-disk cache, shared by every EmbedCache opening it."""
    with _FILE_LOCKS_GUARD:
        return _FILE_LOCKS.setdefault(Path(path).resolve(), threading.Lock())


class EmbedCache:
    """`embed` answered from an on-disk table when the model and text were seen before.

    Only embeddings are cached (plan §1-10): a `temperature 0.8` completion cached across runs
    would turn "3 runs per condition" into one run.
    """

    def __init__(
        self, backend: LanguageModel, path: Path, *, call_types: frozenset[str] | None = None
    ):
        self.backend = backend
        self.call_types = call_types  # None preserves the CLI's existing all-embedding cache.
        self.model = getattr(backend, "model_embed", None) or type(backend).__name__
        path.parent.mkdir(parents=True, exist_ok=True)
        # Judgements run in threads, and runs side by side may share one cache file
        # (cfg.embed_cache): WAL lets readers through a write, busy_timeout waits out another
        # connection's write instead of failing with "database is locked".
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma busy_timeout=30000")
        self.lock = _lock_for(path)  # one per file: runs in this process take turns writing
        self.db.execute("create table if not exists embeddings (key text primary key, vector blob)")

    @property
    def usage(self):
        return self.backend.usage

    def complete(self, **request) -> str:
        return self.backend.complete(**request)

    @property
    def audit_path(self):
        return getattr(self.backend, "audit_path", None)

    @traced(None)
    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.call_types is not None and current_call_type() not in self.call_types:
            return self.backend.embed(texts)
        keys = [hashlib.sha256(f"{self.model}\n{text}".encode()).hexdigest() for text in texts]
        marks = ",".join("?" * len(keys))
        with self.lock:
            rows = self.db.execute(
                f"select key, vector from embeddings where key in ({marks})", keys
            )
            found = {key: np.frombuffer(blob, dtype=np.float64).tolist() for key, blob in rows}
        missing = [(key, text) for key, text in zip(keys, texts) if key not in found]
        log_call(
            "embedding_cache",
            purpose="embedding",
            call_count=0,
            text_count=len(texts),
            cache_hits=len(texts) - len(missing),
            cache_misses=len(missing),
            lookup_text_metrics=embedding_metadata(texts)["text_metrics"],
        )
        if missing:
            vectors = self.backend.embed([text for _, text in missing])
            for (key, _), vector in zip(missing, vectors):
                found[key] = vector
            with self.lock:
                rows = [
                    (k, np.asarray(v, dtype=np.float64).tobytes())
                    for (k, _), v in zip(missing, vectors)
                ]
                self.db.executemany("insert or replace into embeddings values (?, ?)", rows)
                self.db.commit()
        return [found[key] for key in keys]

    def close(self):
        """Close only our database, after the caller has joined judgement threads."""
        with self.lock:
            self.db.close()


class OpenAIBackend:
    def __init__(
        self,
        client: "OpenAI",
        *,
        model_embed: str | None = None,
        reasoning_effort: str | None = None,
        max_tokens_decide: int = 512,
        max_tokens_speak: int = 384,
        max_total_tokens: int | None = 100_000,
        max_input_chars: int = 64_000,
        audit_path: Path | None = None,
        prompt_cache_key: str | None = None,
        flex: bool = False,
        flex_fallback: bool = True,
        rate_gate: SharedRateGate | None = None,
    ):
        self.audit_path = audit_path
        self.rate_gate = rate_gate  # shared with other runs in this process; None: on my own
        self.stop: threading.Event | None = None  # the run's stop: ends any wait at once
        self.flex = flex  # a run's backend turns it on (Config.flex); interviews and drafts don't
        self.flex_fallback = flex_fallback  # off: wait for Flex, never pay standard rates
        self._flex_client = None  # the client without SDK retries, made on the first Flex call
        self.client = client
        # One cache key per run's scenario and model: OpenAI routes requests with the same key
        # and prefix to the same cache, so 20 agents calling in parallel hit one warm prefix.
        self.prompt_cache_key = prompt_cache_key
        self.model_embed = model_embed
        self.reasoning_effort = reasoning_effort
        self.output_limits = {True: max_tokens_decide, False: max_tokens_speak}
        self.max_total_tokens = max_total_tokens
        self.max_input_chars = max_input_chars
        self.usage = {
            kind: dict(
                calls=0,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                cached_tokens=0,
                reasoning_tokens=0,
                missing_usage=0,
            )
            for kind in ("decide", "speak")
        }
        self.usage["embed"] = dict(calls=0, prompt_tokens=0, total_tokens=0)
        self.lock = threading.Lock()  # judgements run in threads; the counters must not race

    def _waiting_out_rate_limits(self, request, options: dict | None = None):
        """A per-minute limit (HTTP 429) is waited out instead of pausing the run: a 20-agent
        day can stay over a token-per-minute limit for minutes. An exhausted quota is also a
        429 and is raised at once. For a Flex call (`options` is the request's, so changing it
        changes the next attempt) a per-minute limit is waited out on Flex too; Flex out of
        capacity is tried FLEX_ATTEMPTS times, then sent at once on standard processing, or,
        with `flex_fallback` off, waited for with exponential backoff until it answers."""
        from openai import RateLimitError

        log = logging.getLogger(__name__)
        limited = refused = 0  # per-minute waits; Flex capacity refusals
        for attempt in itertools.count():
            try:
                annotate(transport_retry=attempt > 0, rate_limit_attempt=attempt)
                if self.stop is not None and self.stop.is_set():
                    raise CallStopped()
                log_call("transport_attempt", call_count=1)
                if self.rate_gate is None:
                    response = request()
                else:
                    with self.rate_gate.slot(self.stop):
                        response = request()
                log_call(
                    "transport_response",
                    transport_retry=attempt > 0,
                    call_count=0,
                    rate_limit_attempt=attempt,
                )
                return response
            except RateLimitError as exc:
                if getattr(exc, "code", None) == "insufficient_quota":
                    raise
                flex = bool(options) and options.get("service_tier") == "flex"
                if flex and _flex_capacity(exc):
                    refused += 1
                    if self.flex_fallback and refused >= FLEX_ATTEMPTS:
                        options.pop("service_tier")
                        options.pop("timeout", None)
                        log.warning("Flex unavailable after %d attempts; retrying on standard "
                                    "processing", refused)  # fmt: skip
                        continue
                    if refused >= FLEX_WAITS:
                        raise
                    wait = _backoff(refused - 1)
                    log.warning("Flex unavailable (%d); waiting %.0f s for Flex", refused, wait)
                    annotate(flex_wait=refused)
                    log_call(
                        "transport_backoff",
                        reason="flex_capacity",
                        requested_seconds=wait,
                        call_count=0,
                    )
                    # This call's alone, even with a shared gate: Flex turns single calls away,
                    # and holding every run for each refusal idled an n=10 batch for hours.
                    _sleep(wait, self.stop)
                    continue
                limited += 1
                if limited >= RATE_LIMIT_WAITS:
                    raise
                headers = getattr(exc.response, "headers", {}) or {}
                # Without the SDK's own retries (Flex), back off from the first wait.
                fallback = _backoff(limited) if flex else RATE_LIMIT_SECONDS
                delay = _retry_after(headers) or fallback
                log_call(
                    "transport_backoff", reason="rate_limit", requested_seconds=delay, call_count=0
                )
                self._pause(delay)

    def _pause(self, seconds: float) -> None:
        """Wait out a per-minute limit: alone, or, with a shared gate, by making every run sharing
        it hold off (the next call waits for the cooldown in `SharedRateGate.slot`)."""
        if self.rate_gate is None:
            _sleep(seconds, self.stop)
        else:
            self.rate_gate.cool_down(seconds)

    def _client_for(self, options: dict):
        """Flex calls without the SDK's retries (our loop retries them); standard calls with.
        A client without `with_options` (a test double) is used as it is."""
        if options.get("service_tier") != "flex":
            return self.client
        with self.lock:  # the first Flex calls of a tick come from several threads at once
            if self._flex_client is None:
                with_options = getattr(self.client, "with_options", None)
                self._flex_client = with_options(max_retries=0) if with_options else self.client
            return self._flex_client

    def _check_budget(self) -> None:
        """No cap (None) never stops; otherwise a spent budget stops before the next call."""
        if self.max_total_tokens is not None and self._spent() >= self.max_total_tokens:
            raise LLMError("Run token budget reached; no further API calls")

    def _spent(self) -> int:
        with self.lock:
            return sum(row["total_tokens"] for row in self.usage.values())

    @traced(None)
    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        temperature: float,
        json_mode: bool,
        schema: type[BaseModel] | None = None,
    ) -> str:
        from openai import APIError

        self._check_budget()
        if len(system) + len(prompt) > self.max_input_chars:
            raise LLMError(
                "Input exceeds max_input_chars; reduce context or memory before retrying"
            )
        options = {}
        if schema is not None:  # decoding constrained to the schema; the reply is still text
            spec = {"name": schema.__name__, "strict": True, "schema": strict_schema(schema)}
            options["response_format"] = {"type": "json_schema", "json_schema": spec}
        elif json_mode:
            options["response_format"] = {"type": "json_object"}
        if self.reasoning_effort is not None:
            options["reasoning_effort"] = self.reasoning_effort
        if self.prompt_cache_key:
            options["prompt_cache_key"] = f"{self.prompt_cache_key}:{model}"
        if self.flex:
            options["service_tier"] = "flex"
            options["timeout"] = FLEX_TIMEOUT  # this request's; the client's 60 s stays for others
        try:
            response = self._waiting_out_rate_limits(
                lambda: self._client_for(options).chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=temperature,
                    max_completion_tokens=self.output_limits[json_mode],
                    **options,
                ),
                options,
            )
        except APIError as exc:
            # Provider error bodies can echo credentials; report only type and status.
            status = getattr(exc, "status_code", None)
            detail = f", HTTP {status}" if status is not None else ""
            safe = {}
            for key in ("code", "param"):
                value = getattr(exc, key, None)
                if (
                    isinstance(value, str)
                    and re.fullmatch(r"[A-Za-z0-9_.\[\]-]{1,80}", value)
                    and "sk-" not in value
                ):
                    safe[key] = value
            log_call(
                "transport_error",
                status_code=status,
                failure_type=type(exc).__name__,
                provider_fields=safe,
                call_count=0,
            )
            detail += " " + json.dumps(safe) if safe else ""
            raise LLMError(f"LLM request failed: {type(exc).__name__}{detail}") from None
        counters = self.usage["decide" if json_mode else "speak"]
        with self.lock:
            counters["calls"] += 1
            if response.usage:
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    counters[key] += getattr(response.usage, key)
                counters["cached_tokens"] += (
                    getattr(response.usage.prompt_tokens_details, "cached_tokens", 0) or 0
                )
                counters["reasoning_tokens"] += (
                    getattr(response.usage.completion_tokens_details, "reasoning_tokens", 0) or 0
                )
            else:
                counters["missing_usage"] += 1
        logging.getLogger(__name__).info(
            "LLM usage %s",
            json.dumps(
                {
                    "model": response.model,
                    "kind": "decide" if json_mode else "speak",
                    "usage": response.usage.model_dump() if response.usage else None,
                }
            ),
        )
        usage = response.usage
        log_call(
            "completion",
            service_tier=(
                getattr(response, "service_tier", None) or options.get("service_tier", "default")
            ),
            call_count=1,
            model=response.model,
            input_tokens=usage.prompt_tokens if usage else None,
            output_tokens=usage.completion_tokens if usage else None,
            total_tokens=usage.total_tokens if usage else None,
            cached_tokens=(
                getattr(usage.prompt_tokens_details, "cached_tokens", None) if usage else None
            ),
            schema_chars=len(json.dumps(options.get("response_format", {}))),
            **completion_metadata(system, prompt),
            finish_reason=response.choices[0].finish_reason if response.choices else None,
            response_content_chars=(
                len(response.choices[0].message.content or "") if response.choices else None
            ),
            response_nonwhitespace_chars=(
                len((response.choices[0].message.content or "").strip())
                if response.choices
                else None
            ),
            response_refusal=bool(response.choices[0].message.refusal)
            if response.choices
            else None,
            response_tool_calls=(
                bool(getattr(response.choices[0].message, "tool_calls", None))
                if response.choices
                else None
            ),
        )
        if response.usage is None:
            raise LLMError("LLM returned no usage; cannot enforce the run token budget")
        if not response.choices:
            raise LLMError("LLM returned no choices")
        choice = response.choices[0]
        if choice.finish_reason != "stop" or choice.message.refusal:
            raise LLMError(f"LLM did not complete a reply (finish_reason={choice.finish_reason})")
        if not choice.message.content or not choice.message.content.strip():
            raise LLMError("LLM returned empty content")
        return choice.message.content

    @traced(None)
    def embed(self, texts: list[str]) -> list[list[float]]:
        from openai import APIError

        if self.model_embed is None:
            raise LLMError("Set model_embed before embedding with the openai backend")
        self._check_budget()
        if not texts:
            return []
        try:
            response = self._waiting_out_rate_limits(
                lambda: self.client.embeddings.create(model=self.model_embed, input=texts)
            )
        except APIError as exc:
            status = getattr(exc, "status_code", None)
            detail = f", HTTP {status}" if status is not None else ""
            raise LLMError(f"Embedding request failed: {type(exc).__name__}{detail}") from None
        if response.usage is None:
            raise LLMError("LLM returned no usage; cannot enforce the run token budget")
        with self.lock:
            counters = self.usage["embed"]
            counters["calls"] += 1
            counters["prompt_tokens"] += response.usage.prompt_tokens
            counters["total_tokens"] += response.usage.total_tokens
        log_call(
            "embedding",
            call_count=1,
            **embedding_metadata(texts),
            purpose="embedding",
            model=self.model_embed,
            input_tokens=response.usage.prompt_tokens,
            total_tokens=response.usage.total_tokens,
        )
        if len(response.data) != len(texts):
            raise LLMError("Embedding response count does not match the input")
        return [row.embedding for row in sorted(response.data, key=lambda row: row.index)]


# ---- one place that builds a run's backend --------------------------------------------------
def is_paid(backend: str, embed_backend: str | None) -> bool:
    """Whether a run sends any paid API call: OpenAI completions, or OpenAI embeddings under
    the Claude subscription route."""
    return backend == "openai" or (backend == "claude" and embed_backend == "openai")


class _OpenAIEmbed:
    """An OpenAI backend's `embed` with its model name and token counters attached."""

    def __init__(self, backend: OpenAIBackend):
        self.backend = backend
        self.model = backend.model_embed
        self.usage = backend.usage["embed"]  # shared: the Claude backend reports it as its own

    def __call__(self, texts: list[str]) -> list[list[float]]:
        return self.backend.embed(texts)


def make_embedder(embed_backend: str | None, model_embed: str | None, env_file: Path,
                  rate_gate: SharedRateGate | None = None):  # fmt: skip
    """The embedding function a Claude run injects: local, OpenAI, or none."""
    if embed_backend is None:
        return None
    if embed_backend == "local":
        from .local_embed import DEFAULT_LOCAL_EMBED_MODEL, LocalEmbedder

        return LocalEmbedder(model_embed or DEFAULT_LOCAL_EMBED_MODEL)
    if embed_backend == "openai":
        backend = OpenAIBackend(create_openai_client(env_file), model_embed=model_embed,
                                max_total_tokens=None, rate_gate=rate_gate)  # fmt: skip
        return _OpenAIEmbed(backend)
    raise ValueError(f"Unknown embed_backend: {embed_backend}")


def attach_stop(backend, stop: "threading.Event | None") -> None:
    """Give a run's stop to its OpenAI calls (the backend itself, or the OpenAI embedder a
    Claude run uses), so a wait for a 429 or for Flex ends as soon as the run is stopped."""
    embedder = getattr(backend, "_embed", None)
    for target in (backend, getattr(embedder, "backend", None)):
        if isinstance(target, OpenAIBackend):
            target.stop = stop


def make_claude_backend(env_file: Path, **options):
    """A ClaudeAgentBackend; the .env file may hold CLAUDE_CODE_OAUTH_TOKEN for the CLI."""
    from .claude_backend import ClaudeAgentBackend

    if env_file.is_file():
        try:
            from dotenv import load_dotenv
        except ImportError as exc:
            raise LLMError("Install the Claude extra: uv sync --extra claude") from exc
        load_dotenv(env_file, override=False)
    return ClaudeAgentBackend(**options)


def cache_key(cfg) -> str:
    """A run's prompt_cache_key: the scenario, so every agent of a run (and a replicate of it)
    shares one cache route; the model is added per call."""
    scenario = getattr(getattr(cfg, "scenario", None), "id", None) or "run"
    return f"conflict-sim:{scenario}"


def make_backend(
    cfg, env_file: Path, *, audit_path: Path | None = None, rate_gate: SharedRateGate | None = None
) -> LanguageModel:
    """The backend a run config asks for (`cfg` is a models.Config)."""
    if cfg.backend == "demo":
        return DemoBackend(
            blocked_nudge_ticks=cfg.blocked_nudge_ticks,
            blocked_report_ticks=cfg.blocked_report_ticks,
        )
    if cfg.backend == "openai":
        return OpenAIBackend(
            create_openai_client(env_file),
            model_embed=cfg.model_embed,
            reasoning_effort=cfg.reasoning_effort,
            max_tokens_decide=cfg.max_tokens_decide,
            max_tokens_speak=cfg.max_tokens_speak,
            max_total_tokens=cfg.max_total_tokens,
            max_input_chars=cfg.max_input_chars,
            audit_path=audit_path,
            prompt_cache_key=cache_key(cfg),
            flex=getattr(cfg, "flex", False),
            flex_fallback=getattr(cfg, "flex_fallback", True),
            rate_gate=rate_gate,
        )
    return make_claude_backend(
        env_file,
        embed=make_embedder(cfg.embed_backend, cfg.model_embed, env_file, rate_gate),
        reasoning_effort=cfg.reasoning_effort or "none",
        max_total_tokens=cfg.max_total_tokens,
        max_input_chars=cfg.max_input_chars,
        max_concurrent=cfg.claude_max_concurrent,
        audit_path=audit_path,
    )
