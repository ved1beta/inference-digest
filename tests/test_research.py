from digest.dossier import Dossier
from digest.llm import BadOutput
from digest.research import Draft, research
from factories import make_pr, make_score
class FakeLLM:
    def __init__(self, **draft): self.draft, self.prompts = draft, []
    def with_search(self, m, s, u, r): self.prompts.append(u); return "NOTES"
    def structured(self, m, s, u, schema, r):
        self.prompts.append(u)
        base = {k: ({"text": None, "source_url": None, "quote": None} if k not in ("headline", "why_it_matters", "lesson", "paper") else (None if k == "paper" else "x")) for k in Draft.model_fields}
        return schema(**{**base, **self.draft})
def go(llm): return research(make_pr(), make_score(), Dossier({"https://github.com/a/b/pull/1": "DOSSIER"}, []), llm, "m")
def test_notes_and_dossier_reach_second_call():
    f = FakeLLM(); go(f); assert "NOTES" in f.prompts[1] and "DOSSIER" in f.prompts[1]
def test_bad_url_becomes_not_stated():
    r = go(FakeLLM(fix={"text": "t", "source_url": "not stated", "quote": "q"})); assert r.fix.text is None
def test_bad_paper_url_becomes_none():
    assert go(FakeLLM(paper={"title": "T", "url": "n/a"})).paper is None
def test_search_failure_still_writes_up():
    class NoSearch(FakeLLM):
        def with_search(self, *a): raise BadOutput()
    assert go(NoSearch()).headline == "x"
