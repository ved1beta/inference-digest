import contextlib
import fcntl
import json
import os
import re
import threading
import time
from datetime import date
from pathlib import Path
from typing import TypeVar

from openai import APIConnectionError, APIStatusError, OpenAI
from pydantic import BaseModel, ValidationError

from .config import Config

T = TypeVar("T", bound=BaseModel)
BASE_URL = "https://inference.baseten.co/v1"
SEARCH_USD = 0.06  # flat allowance per search request; Parallel charges about $0.001 a call
SEARCH_TOOLS = [{"type": "baseten__parallel__web_search"}, {"type": "baseten__parallel__web_fetch"}]


class BudgetExceeded(Exception):
    pass


class BadOutput(Exception):
    pass


class Budget:
    """Spend per digest day, saved after every call so a crash or re-run cannot forget it."""

    def __init__(self, path: Path, day: date, day_limit: float, total_limit: float):
        self._path, self._day = path, str(day)
        self._day_limit, self._total_limit = day_limit, total_limit
        self._held = 0.0
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def _spend(self):
        """The spend file's contents, locked against other threads and processes."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, open(self._path.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield json.loads(self._path.read_text()) if self._path.exists() else {}

    def reserve(self, usd: float) -> None:
        with self._spend() as spent:
            pending = self._held + usd
            if spent.get(self._day, 0) + pending > self._day_limit:
                raise BudgetExceeded("daily limit reached")
            if sum(spent.values()) + pending > self._total_limit:
                raise BudgetExceeded("total limit reached")
            self._held += usd

    def settle(self, reserved: float, actual: float) -> None:
        with self._spend() as spent:
            self._held -= reserved
            spent[self._day] = spent.get(self._day, 0) + actual
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: round(v, 5) for k, v in sorted(spent.items())}, indent=1) + "\n")
            tmp.replace(self._path)


class LLM:
    def __init__(self, cfg: Config, budget: Budget, client: OpenAI | None = None):
        self._cfg, self._budget = cfg, budget
        self._client = client or OpenAI(api_key=os.environ["BASETEN_API_KEY"], base_url=BASE_URL,
                                        max_retries=0, timeout=300)

    def _call(self, model: str, reserve: float, search: bool, **kw):
        """Retries here, not in the SDK, so that every attempt that might be billed is budgeted."""
        for attempt in range(6):
            try:
                return self._attempt(model, reserve, search, **kw)
            except APIStatusError as e:
                if (e.status_code == 429 and attempt < 5) or (e.status_code >= 500 and attempt < 2):
                    time.sleep(min(60, 5 * 2 ** attempt))
                    continue
                raise
            except APIConnectionError:
                if attempt >= 1:
                    raise

    def _attempt(self, model: str, reserve: float, search: bool, **kw):
        allowance = SEARCH_USD if search else 0.0
        held = reserve + allowance
        self._budget.reserve(held)
        cost = held  # charged in full when we cannot tell what the call cost
        try:
            r = self._client.chat.completions.create(model=model, **kw)
            tokens = _tokens(r)
            if tokens:
                price_in, price_out = self._cfg.prices[model]
                cost = (tokens[0] * price_in + tokens[1] * price_out) / 1e6 + allowance
            return r
        except APIStatusError as e:
            if e.status_code < 500:
                cost = 0.0  # rejected, not billed
            raise
        finally:
            self._budget.settle(held, cost)

    def structured(self, model: str, system: str, user: str, schema: type[T], reserve: float) -> T:
        fmt = {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}}
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for _ in range(2):
            r = self._call(model, reserve, False, messages=messages, response_format=fmt, max_tokens=16_000)
            choice = r.choices[0]
            text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", choice.message.content or "")
            if choice.finish_reason == "length":
                continue
            try:
                return schema.model_validate_json(text)
            except ValidationError:
                continue
        raise BadOutput(f"{model} gave no valid {schema.__name__}")

    def with_search(self, model: str, system: str, user: str, reserve: float) -> str:
        r = self._call(
            model, reserve, True, max_tokens=8_000,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            extra_headers={"x-baseten-server-tools": "true"},
            extra_body={"tools": SEARCH_TOOLS,
                        "baseten": {"tool_settings": {"max_react_iterations": 6, "max_tool_calls_per_iteration": 4}}})
        return r.choices[0].message.content or ""


def _tokens(r) -> tuple[int, int] | None:
    """Billed tokens: whichever is larger, the top-level usage or the sum over search iterations."""
    if not r.usage:
        return None
    top = (r.usage.prompt_tokens, r.usage.completion_tokens)
    steps = ((r.model_extra or {}).get("baseten") or {}).get("iterations") or []
    used = [s.get("usage") or {} for s in steps]
    loop = (sum(u.get("prompt_tokens", 0) for u in used), sum(u.get("completion_tokens", 0) for u in used))
    return max(top, loop, key=sum)
