import json
from datetime import date
from types import SimpleNamespace as NS
import pytest
from pydantic import BaseModel
from digest.config import load_config
from digest.llm import LLM, BadOutput, Budget, BudgetExceeded

DAY, GLM = date(2026, 12, 10), "zai-org/GLM-5.4"
class Out(BaseModel): a: int

def reply(text, pin=1000, pout=100, finish="stop", usage=True, extra=None):
    return NS(choices=[NS(message=NS(content=text), finish_reason=finish)], model_extra=extra,
              usage=NS(prompt_tokens=pin, completion_tokens=pout) if usage else None)

class Fake:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = NS(completions=NS(create=self._create))
    def _create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception): raise r
        return r

def budget(tmp_path, spent=None):
    p = tmp_path / "spend.json"
    if spent: p.write_text(json.dumps(spent))
    return Budget(p, DAY, 4.0, 95.0)

def setup(tmp_path, *replies, spent=None):
    f, b = Fake(*replies), budget(tmp_path, spent)
    return LLM(load_config(), b, f), f, b

def go(llm, reserve=.05): return llm.structured(GLM, "s", "u", Out, reserve)
def saved(tmp_path): return json.loads((tmp_path / "spend.json").read_text())

def test_cost_from_usage(tmp_path):
    llm, _, _ = setup(tmp_path, reply('{"a":1}', 100_000, 10_000))
    assert go(llm).a == 1
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(0.184)

def test_day_limit_blocks_before_call(tmp_path):
    llm, f, _ = setup(tmp_path, spent={"2026-12-10": 3.99})
    with pytest.raises(BudgetExceeded): go(llm)
    assert f.calls == []

def test_total_limit_blocks(tmp_path):
    llm, f, _ = setup(tmp_path, spent={f"2026-11-{i:02}": 3.8 for i in range(1, 26)})
    with pytest.raises(BudgetExceeded): go(llm)

def test_concurrent_reservations_count(tmp_path):
    b = budget(tmp_path, {"2026-12-10": 3.5})
    b.reserve(.4)
    with pytest.raises(BudgetExceeded): b.reserve(.4)

def test_spend_survives_and_rerun_adds(tmp_path):
    for _ in range(2): go(setup(tmp_path, reply('{"a":1}', 100_000, 10_000))[0])
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(0.368)

def test_invalid_json_retries_once_then_raises(tmp_path):
    llm, f, _ = setup(tmp_path, reply("nope"), reply("nope"))
    with pytest.raises(BadOutput): go(llm)
    assert len(f.calls) == 2 and saved(tmp_path)["2026-12-10"] > 0

def test_truncated_output_retries(tmp_path):
    llm, f, _ = setup(tmp_path, reply('{"a":1}', finish="length"), reply('{"a":2}'))
    assert go(llm).a == 2

def test_null_content_retries(tmp_path):
    assert go(setup(tmp_path, reply(None), reply('{"a":2}'))[0]).a == 2

def test_fenced_json_accepted(tmp_path):
    assert go(setup(tmp_path, reply('```json\n{"a":3}\n```'))[0]).a == 3

def test_missing_usage_charges_reservation(tmp_path):
    go(setup(tmp_path, reply('{"a":1}', usage=False))[0])
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(.05)

def test_failed_call_still_charged(tmp_path):
    llm, _, b = setup(tmp_path, RuntimeError("timeout"))
    with pytest.raises(RuntimeError): go(llm)
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(.05)

def test_search_request_and_cost(tmp_path):
    extra = {"baseten": {"iterations": [{"usage": {"prompt_tokens": 50_000, "completion_tokens": 0}}] * 2}}
    llm, f, _ = setup(tmp_path, reply("notes", 1000, 0, extra=extra))
    assert llm.with_search(GLM, "s", "u", .2) == "notes"
    assert f.calls[0]["extra_headers"] == {"x-baseten-server-tools": "true"}
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(0.14 + 0.06)

def api_error(code):
    import httpx, openai
    r = httpx.Response(code, request=httpx.Request("POST", "https://x"))
    return openai.APIStatusError("e", response=r, body=None)

@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    import digest.llm; monkeypatch.setattr(digest.llm.time, "sleep", lambda s: None)

def test_rate_limit_retried_free(tmp_path):
    llm, f, _ = setup(tmp_path, api_error(429), reply('{"a":1}', 0, 0)); go(llm)
    assert len(f.calls) == 2 and saved(tmp_path)["2026-12-10"] == 0
def test_server_error_is_charged_per_attempt(tmp_path):
    llm, _, _ = setup(tmp_path, api_error(504), reply('{"a":1}', 0, 0)); go(llm)
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(.05)
def test_bad_request_not_retried_or_charged(tmp_path):
    llm, f, _ = setup(tmp_path, api_error(400))
    with pytest.raises(Exception): go(llm)
    assert len(f.calls) == 1 and saved(tmp_path)["2026-12-10"] == 0
def test_two_processes_share_spend(tmp_path):
    a, b = budget(tmp_path), budget(tmp_path)
    for x in (a, b, a): x.reserve(.1); x.settle(.1, .1)
    assert saved(tmp_path)["2026-12-10"] == pytest.approx(.3)
