from datetime import date
import json
import httpx, pytest, respx
from digest.config import RepoConfig, load_config
from digest import github
from digest.github import GitHub, collect
from factories import make_pr

GQL = "https://api.github.com/graphql"
DAY = date(2026, 12, 10)
VLLM = RepoConfig(name="vllm-project/vllm")
TORCH = RepoConfig(name="pytorch/pytorch", rule="pytorch")

def node(n, **kw):
    d = dict(number=n, title=f"PR {n}", body="b", author={"login": "al", "__typename": "User"},
             url=f"https://github.com/vllm-project/vllm/pull/{n}", labels={"nodes": [{"name": "bug"}]},
             files={"nodes": [{"path": "a.py"}], "totalCount": 1}, additions=1, deletions=1,
             mergedAt="2026-12-10T01:00:00Z", closedAt="2026-12-10T01:00:00Z")
    return {**d, **kw}

def page(nodes, cursor=None):
    return httpx.Response(200, json={"data": {"search": {"nodes": nodes,
        "pageInfo": {"hasNextPage": bool(cursor), "endCursor": cursor}}}})

@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    naps = []
    monkeypatch.setattr(github.time, "sleep", naps.append)
    return naps

@respx.mock
def test_paginates():
    respx.post(GQL).mock(side_effect=[page([node(1), node(2)], "c"), page([node(2), node(3)])])
    assert [p.number for p in GitHub("t").merged_prs(VLLM, DAY)] == [1, 2, 3]

@respx.mock
def test_pytorch_uses_merged_label_query():
    r = respx.post(GQL).mock(return_value=page([node(1, mergedAt=None, timelineItems={"nodes": [{"closer": {"__typename": "Commit"}}]})]))
    prs = GitHub("t").merged_prs(TORCH, DAY)
    q = json.loads(r.calls[0].request.content)["variables"]["q"]
    assert "label:Merged" in q and "is:closed" in q and "is:merged" not in q
    assert prs[0].merged_at.day == 10

@respx.mock
def test_query_covers_whole_utc_day():
    r = respx.post(GQL).mock(return_value=page([]))
    GitHub("t").merged_prs(VLLM, DAY)
    q = json.loads(r.calls[0].request.content)["variables"]["q"]
    assert "merged:2026-12-10T00:00:00Z..2026-12-10T23:59:59Z" in q

@respx.mock
def test_null_body_and_author():
    respx.post(GQL).mock(return_value=page([node(1, body=None, author=None, files=None)]))
    p = GitHub("t").merged_prs(VLLM, DAY)[0]
    assert (p.body, p.author, p.files) == ("", "ghost", [])

@respx.mock
def test_bot_author_marked():
    respx.post(GQL).mock(return_value=page([node(1, author={"login": "dependabot", "__typename": "Bot"})]))
    assert GitHub("t").merged_prs(VLLM, DAY)[0].author == "dependabot[bot]"

@respx.mock
def test_files_truncated():
    respx.post(GQL).mock(return_value=page([node(1, files={"nodes": [{"path": "a"}], "totalCount": 300})]))
    assert GitHub("t").merged_prs(VLLM, DAY)[0].files_truncated

class Fake:
    def __init__(self, bad): self.bad = bad
    def merged_prs(self, repo, day):
        if self.bad == "all" or repo.name == self.bad: raise httpx.ConnectError("x")
        return [make_pr(repo=repo.name)]

def test_one_repo_failure_is_reported():
    cfg = load_config()
    prs, failed = collect(Fake("sgl-project/sglang"), cfg, DAY)
    assert len(prs) == len(cfg.repos) - 1 and failed == ["sgl-project/sglang"]

def test_all_repos_failing_raises():
    with pytest.raises(RuntimeError): collect(Fake("all"), load_config(), DAY)

@respx.mock
def test_retry_after_is_honoured(no_sleep):
    respx.post(GQL).mock(side_effect=[httpx.Response(429, headers={"retry-after": "7"}), page([node(1)])])
    assert len(GitHub("t").merged_prs(VLLM, DAY)) == 1
    assert no_sleep == [7]

@respx.mock
def test_graphql_errors_raise():
    respx.post(GQL).mock(return_value=httpx.Response(200, json={"errors": [{"message": "bad"}]}))
    with pytest.raises(RuntimeError): GitHub("t").merged_prs(VLLM, DAY)

def test_revert_pr_found():
    orig = make_pr(number=12, title="Add fast path")
    rev = make_pr(number=40, title='Revert "Add fast path"', body="Reverts vllm-project/vllm#12")
    assert GitHub("t").find_revert(orig, [rev]) == str(rev.url)

def test_revert_number_prefix_does_not_match():
    rev = make_pr(number=40, title="Revert other", body="Reverts #123")
    assert GitHub("t").find_revert(make_pr(number=12, title="Add fast path"), [rev]) is None

def test_revert_in_other_repo_ignored():
    rev = make_pr(repo="sgl-project/sglang", title="Revert x", body="#12")
    assert GitHub("t").find_revert(make_pr(number=12), [rev]) is None

EVENTS = "https://api.github.com/repos/pytorch/pytorch/issues/5/events"
LAND = {"event": "closed", "commit_id": "abc", "created_at": "2026-12-10T01:00:00Z"}
def label(when): return {"event": "labeled", "label": {"name": "Reverted"}, "created_at": when}

@pytest.mark.parametrize("events,reverted", [
    ([LAND, label("2026-12-10T05:00:00Z")], True),
    ([label("2026-12-09T05:00:00Z"), LAND], False),   # re-landed
    ([LAND], False)])
@respx.mock
def test_pytorch_revert_is_newer_than_landing(events, reverted):
    respx.get(url__startswith=EVENTS).mock(return_value=httpx.Response(200, json=events))
    pr = make_pr(repo="pytorch/pytorch", number=5)
    assert GitHub("t").find_revert(pr, []) == (str(pr.url) if reverted else None)

def closed(kind): return {"nodes": [{"closer": kind and {"__typename": kind}}]}

@respx.mock
def test_pytorch_pr_closed_by_hand_is_not_merged():
    respx.post(GQL).mock(return_value=page([node(1, timelineItems=closed(None)), node(2, timelineItems=closed("Commit"))]))
    assert [p.number for p in GitHub("t").merged_prs(TORCH, DAY)] == [2]

def rev(title, body=""): return GitHub("t").find_revert(make_pr(number=1234, title="Add fast path"), [make_pr(number=40, title=title, body=body)])
def test_revert_by_url(): assert rev("Revert fast path", "Reverts https://github.com/vllm-project/vllm/pull/1234")
def test_mention_in_revert_is_not_a_revert(): assert rev("Revert other", "Reverts #1200; conflicts with #1234") is None
def test_reland_is_not_a_revert(): assert rev('Revert "Revert "Add fast path (#1234)""', "Reverts #1300") is None
