import json
from datetime import date
import pytest
from digest import pipeline
from digest.config import load_config
from digest.dossier import Dossier
from digest.llm import BadOutput, BudgetExceeded
from digest.models import Day, Research
from factories import make_pr, make_score
DAY = date(2026, 12, 10)
class GH:
    reverted = None
    def find_revert(self, pr, prs): return self.reverted
@pytest.fixture
def env(tmp_path, monkeypatch):
    prs = [make_pr(number=i, title=f"PR {i}") for i in range(1, 7)] + [make_pr(number=9, files=["README.md"])]
    calls = {"research": 0, "collect": 0, "score": 0}
    e = type("E", (), dict(root=tmp_path, calls=calls, error=None, failed=[], gh=GH()))()
    def collect(gh, cfg, day): calls["collect"] += 1; return prs, e.failed
    def score(p, llm, cfg): calls["score"] += len(p); return {x.key: make_score() for x in p}
    def research(*a):
        calls["research"] += 1
        if e.error: raise e.error
        return Research(headline="h", why_it_matters="w", lesson="l")
    monkeypatch.setattr(pipeline, "collect", collect); monkeypatch.setattr(pipeline, "score_prs", score)
    monkeypatch.setattr(pipeline, "research", research)
    monkeypatch.setattr(pipeline, "build_dossier", lambda gh, pr: Dossier({}, []))
    e.run = lambda **k: pipeline.run_day(DAY, load_config(), gh=e.gh, llm=object(), root=tmp_path, **k)
    e.day = lambda: Day.model_validate_json((tmp_path / "data/days/2026-12-10.json").read_text())
    return e
def test_writes_day(env):
    env.run(); d = env.day()
    assert len(d.entries) == 4 and d.entries[0].research.headline == "h" and d.noise_count == 1 and d.entries[0].confidence == "low"
def test_unselected_prs_listed_as_others(env):
    env.run(); assert len(env.day().others) == 2
def test_research_failure_retries_then_one_liner(env):
    env.error = BadOutput(); env.run()
    assert env.calls["research"] == 8 and all(e.research is None for e in env.day().entries)
def test_budget_stop_gives_one_liners(env):
    env.error = BudgetExceeded(); env.run()
    assert env.calls["research"] == 1 and len(env.day().entries) == 4
def test_rerun_uses_cache_without_duplicates(env):
    env.run(); env.run()
    assert env.calls == {"research": 4, "collect": 1, "score": 6} and len(env.day().entries) == 4
def test_fresh_ignores_cache(env):
    env.run(); env.run(fresh=True); assert env.calls["collect"] == 2 and env.calls["research"] == 8
def test_failed_collection_not_cached(env):
    env.failed = ["a/b"]; env.run(); env.run()
    assert env.calls["collect"] == 2 and env.day().failed_repos == ["a/b"]
def test_until_select_makes_no_research_calls(env):
    env.run(until="select"); assert env.calls["research"] == 0 and not (env.root / "data/days/2026-12-10.json").exists()
def test_revert_updates_past_day(env):
    env.run()
    old = env.day(); old.date = date(2026, 12, 1)
    (env.root / "data/days/2026-12-01.json").write_text(old.model_dump_json())
    env.gh.reverted = "https://github.com/x/y/pull/7"; env.run()
    d = json.loads((env.root / "data/days/2026-12-01.json").read_text())
    assert d["entries"][0]["reverted_by"].endswith("/7")
def test_mostly_unscored_day_fails_instead_of_publishing(env, monkeypatch):
    monkeypatch.setattr(pipeline, "score_prs", lambda p, llm, cfg: {})
    with pytest.raises(RuntimeError): env.run()
    assert not (env.root / "data/days/2026-12-10.json").exists()
def clear_cache(env):
    import shutil; shutil.rmtree(env.root / "data/cache")
def test_rerun_without_cache_reuses_published_research(env):
    env.run(); clear_cache(env); env.error = BudgetExceeded(); env.run()
    assert all(e.research for e in env.day().entries) and env.calls["research"] == 4
def test_less_researched_rerun_keeps_old_day(env, monkeypatch):
    env.run(); clear_cache(env); env.error = BadOutput()
    monkeypatch.setattr(pipeline, "score_prs", lambda p, llm, cfg: {x.key: make_score(impact=5 if x.number > 4 else 4) for x in p})
    env.run(); assert sum(bool(e.research) for e in env.day().entries) == 4
def test_rerun_keeps_revert_banner(env):
    env.gh.reverted = "https://github.com/x/y/pull/7"; env.run()
    env.gh.reverted = None; env.run()
    assert env.day().entries[0].reverted_by
def test_day_saved_after_each_entry(env, monkeypatch):
    real, seen = pipeline.research_entry, []
    def stop(e, *a, **k):
        if e.rank == 3: raise KeyboardInterrupt
        real(e, *a, **k)
    monkeypatch.setattr(pipeline, "research_entry", stop)
    with pytest.raises(KeyboardInterrupt): env.run()
    assert sum(bool(e.research) for e in env.day().entries) == 2
