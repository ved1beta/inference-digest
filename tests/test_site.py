import json, re
from datetime import date
from digest.models import Claim, Day, Entry, Other, Paper, Research
from digest.site import build_site
from factories import make_pr, make_score

def entry(rank=1, research=True, **kw):
    r = Research(headline="Cache returned stale blocks", why_it_matters="Bad outputs.", lesson="Key on everything.",
                 fix=Claim(text="The hash now covers it", source_url="https://github.com/vllm-project/vllm/pull/1", quote="q" * 20)) if research else None
    d = dict(rank=rank, pr=make_pr(number=rank), score=make_score(), total=4.0, research=r, confidence="high" if r else None)
    return Entry(**{**d, **kw})
def build(tmp_path, *days):
    src, out = tmp_path / "days", tmp_path / "public"
    src.mkdir()
    for d in days: (src / f"{d.date}.json").write_text(d.model_dump_json())
    build_site(src, out)
    return out
def day(n=10, **kw): return Day(**{**dict(date=date(2026, 12, n), entries=[entry()]), **kw})
def home(out): return (out / "index.html").read_text()

def test_script_in_title_is_escaped(tmp_path):
    out = build(tmp_path, day(entries=[entry(research=False, score=make_score(one_liner="<script>alert(1)</script>"))]))
    for f in out.rglob("*.html"): assert "<script>alert" not in f.read_text()
def test_search_json_is_complete(tmp_path):
    out = build(tmp_path, day(others=[Other(pr_key="k", repo="a/b", number=5, title="T", url="https://github.com/a/b/pull/5", one_liner="other thing", total=1)]))
    rows = json.loads((out / "search.json").read_text())
    assert len(rows) == 2 and {r["text"] for r in rows} >= {"other thing"}
def test_missing_claim_says_not_stated(tmp_path): assert "not stated" in home(build(tmp_path, day()))
def test_claim_links_to_source(tmp_path):
    h = home(build(tmp_path, day())); assert "The hash now covers it" in h and 'href="https://github.com/vllm-project/vllm/pull/1"' in h
def test_bug_hides_addition_fields(tmp_path):
    h = home(build(tmp_path, day())); assert "Root cause" in h and "Benchmarks" not in h
def test_addition_shows_paper(tmp_path):
    e = entry(score=make_score(kind="addition")); e.research.paper = Paper(title="Great Paper", url="https://arxiv.org/abs/1", quote="x", provenance="found by us")
    h = home(build(tmp_path, day(entries=[e]))); assert "Great Paper" in h and "found by us" in h and "Root cause" not in h
def test_quiet_day_message(tmp_path): assert "Nothing cleared the bar on" in home(build(tmp_path, day(entries=[])))
def test_failed_repo_named(tmp_path): assert "Could not check: a/b." in home(build(tmp_path, day(failed_repos=["a/b"])))
def test_revert_banner(tmp_path):
    h = home(build(tmp_path, day(entries=[entry(reverted_by="https://github.com/x/y/pull/7")]))); assert "Reverted" in h and "x/y/pull/7" in h
def test_one_liner_entry_renders(tmp_path): assert "Fixes a thing." in home(build(tmp_path, day(entries=[entry(research=False)])))
def test_home_is_latest_and_nav_skips_missing_days(tmp_path):
    out = build(tmp_path, day(5), day(10))
    assert "10 Dec 2026" in home(out) and 'href="d/2026-12-05.html"' in home(out)
    assert 'href="../d/2026-12-10.html"' in (out / "d/2026-12-05.html").read_text()
def test_no_days_builds(tmp_path): assert "No digest yet" in home(build(tmp_path))
def test_stale_pages_removed(tmp_path):
    (tmp_path / "public").mkdir(); (tmp_path / "public/old.html").write_text("x")
    assert not (build(tmp_path, day()) / "old.html").exists()
def test_all_internal_links_relative_and_exist(tmp_path):
    out = build(tmp_path, day(5), day(10, entries=[entry(1), entry(2)]))
    for f in out.rglob("*.html"):
        for u in re.findall(r'(?:href|src)="([^"]+)"', f.read_text()):
            if u.startswith(("http", "#", "data:")): continue
            assert not u.startswith("/") and (f.parent / u.split("#")[0]).resolve().exists(), (f, u)
