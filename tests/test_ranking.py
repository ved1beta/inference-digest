import pytest
from digest.config import load_config
from digest.llm import BadOutput, BudgetExceeded
from digest.ranking import score_prs, select, total
from factories import make_pr, make_score
C = load_config()
def many(n, repo="vllm-project/vllm", **s):
    prs = [make_pr(repo=repo, number=i + 1) for i in range(n)]
    return prs, {p.key: make_score(**s) for p in prs}

def test_weighted_total(): assert total(make_score(impact=5, reach=4, lesson=2), C) == pytest.approx(3.8)
def test_below_bar_never_pads():
    prs = [make_pr(repo=f"r/{i}", number=i) for i in range(20)]
    s = {p.key: make_score(impact=1, reach=1, lesson=1) for p in prs}
    for p in prs[:3]: s[p.key] = make_score()
    assert len(select(prs, s, C)) == 3
def test_exactly_three_qualifies():
    prs, s = many(1, impact=3, reach=3, lesson=3)
    assert len(select(prs, s, C)) == 1
def test_four_per_repo(): assert len(select(*many(9), C)) == 4
def test_ten_overall_and_ranked():
    prs = [make_pr(repo=f"r/{i}") for i in range(15)]
    e = select(prs, {p.key: make_score(impact=5 if p.repo == "r/7" else 4) for p in prs}, C)
    assert [x.rank for x in e] == list(range(1, 11)) and e[0].pr.repo == "r/7"
def test_silent_wrong_output_wins_tie():
    prs, s = many(2); s[prs[1].key] = make_score(silent_wrong_output=True)
    assert select(prs, s, C)[0].pr.number == 2
def test_cherry_pick_merged():
    prs = [make_pr(number=5), make_pr(number=9, title="[cherry-pick] Fix (#5)")]
    e = select(prs, {prs[0].key: make_score(), prs[1].key: make_score(impact=3)}, C)
    assert len(e) == 1 and e[0].pr.number == 5 and e[0].related == [9]
def test_ghstack_merged():
    prs = [make_pr(number=51), make_pr(number=52, body="Stack from [ghstack](x):\n* __->__ #52\n* #51\n\nText")]
    e = select(prs, {p.key: make_score() for p in prs}, C)
    assert len(e) == 1 and len(e[0].related) == 1
def test_unrelated_mention_not_merged():
    prs = [make_pr(number=51), make_pr(number=52, body="Follow-up to #51")]
    assert len(select(prs, {p.key: make_score() for p in prs}, C)) == 2

class FakeLLM:
    def __init__(self, bad=None): self.bad = bad or {}; self.prompts = []
    def structured(self, model, system, user, schema, reserve):
        self.prompts.append(user)
        for k, e in self.bad.items():
            if f"#{k}\n" in user: raise e
        return make_score()
def test_failed_score_is_absent():
    prs, _ = many(3)
    assert set(score_prs(prs, FakeLLM({2: BadOutput()}), C)) == {prs[0].key, prs[2].key}
def test_budget_stop_keeps_partial_scores():
    prs, _ = many(3)
    assert prs[0].key in score_prs(prs, FakeLLM({3: BudgetExceeded()}), C)
def test_long_body_is_cut():
    f = FakeLLM(); score_prs([make_pr(body="x" * 50_000)], f, C)
    assert len(f.prompts[0]) < 12_000
def mixed(bugs, adds, add_impact=3):
    prs = [make_pr(repo=f"r/{i}", number=i) for i in range(bugs + adds)]
    return prs, {p.key: make_score(kind="bug" if i < bugs else "addition", impact=5 if i < bugs else add_impact) for i, p in enumerate(prs)}
def test_three_slots_go_to_additions():
    e = select(*mixed(15, 5), C)
    assert [x.score.kind for x in e] == ["bug"] * 7 + ["addition"] * 3 and [x.rank for x in e] == list(range(1, 11))
def test_additions_below_bar_get_no_slot():
    assert all(x.score.kind == "bug" for x in select(*mixed(15, 5, add_impact=0), C))
def test_unused_addition_slots_go_to_bugs(): assert len(select(*mixed(15, 1), C)) == 10
