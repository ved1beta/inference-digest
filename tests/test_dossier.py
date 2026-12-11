import httpx
from digest.dossier import build_dossier, norm_url
from factories import make_pr
R = "vllm-project/vllm"

class FakeGH:
    """issues: number -> body. private: repos that are private."""
    def __init__(self, issues=None, diff="", comments=None, private=(), diff_fails=False):
        self.issues, self.diff, self.comments, self.private, self.diff_fails = issues or {}, diff, comments or [], private, diff_fails
        self.asked = []
    def get_json(self, path):
        self.asked.append(path)
        parts = path.split("?")[0].strip("/").split("/")
        if len(parts) == 3: return {"private": f"{parts[1]}/{parts[2]}" in self.private}
        if parts[-1] in ("comments", "reviews"): return self.comments if parts[-1] == "comments" and parts[-2] == "1" and "issues" in path else []
        n = int(parts[-1])
        if n not in self.issues: raise httpx.HTTPStatusError("404", request=None, response=None)
        return {"title": f"Issue {n}", "body": self.issues[n], "state": "closed"}
    def get_text(self, path, accept):
        if self.diff_fails: raise httpx.HTTPStatusError("406", request=None, response=None)
        return self.diff

def build(body="", **kw): return build_dossier(FakeGH(**kw), make_pr(number=1, body=body))

def test_follows_two_hops_not_three():
    d = build("Fixes #20", issues={20: "see #30", 30: "see #40", 40: "deep"})
    assert "Issue 20" in d.text and "Issue 30" in d.text and "Issue 40" not in d.text
def test_reference_cycle_terminates():
    d = build("#20", issues={20: "#30", 30: "#20 #1"})
    assert d.text.count("Issue 20") == 1
def test_cross_repo_and_url_references():
    d = build("pytorch/pytorch#20 https://github.com/a/b/pull/30", issues={20: "x", 30: "y"})
    assert "https://github.com/pytorch/pytorch/issues/20" in d.text and "https://github.com/a/b/pull/30" in d.text
def test_missing_reference_skipped(): assert "nope" not in build("#999 nope2").notes
def test_private_repo_never_read():
    d = build("secret/repo#20", issues={20: "PRIVATE"}, private=("secret/repo",))
    assert "PRIVATE" not in d.text
def test_cap_keeps_pr_body():
    d = build("IMPORTANT BODY #20 #21 #22 #23 #24 #25 #26 #27 #28 #29 #30 #31 #32", issues={i: "z" * 30_000 for i in range(20, 33)}, diff="diff --git a/x.py b/x.py\n" + "q" * 90_000)
    assert "IMPORTANT BODY" in d.text and len(d.text) <= 100_000 and d.notes
def test_tests_come_last_in_diff():
    diff = "diff --git a/tests/test_a.py b/tests/test_a.py\n+T\n" + "diff --git a/core.py b/core.py\n+C\n"
    t = build(diff=diff).text
    assert t.index("core.py") < t.index("test_a.py")
def test_missing_diff_noted():
    assert any("diff" in n for n in build(diff_fails=True).notes)
def test_comments_included_bots_skipped():
    d = build(comments=[{"body": "human says", "user": {"login": "a", "type": "User"}}, {"body": "bot says", "user": {"login": "b", "type": "Bot"}}, {"body": None, "user": None}])
    assert "human says" in d.text and "bot says" not in d.text
def test_norm_url():
    same = {norm_url(u) for u in ("https://github.com/A/b/pull/5", "https://github.com/a/b/issues/5#x", "https://github.com/a/b/pull/5/files")}
    assert len(same) == 1
    assert norm_url("https://arxiv.org/pdf/2309.06180v2.pdf") == norm_url("http://arxiv.org/abs/2309.06180")
def test_path_tricks_ignored(): assert "Issue 20" not in build("../user#20", issues={20: "x"}).text
