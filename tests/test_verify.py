import httpx, pytest, respx
from digest import verify as v
from digest.dossier import Dossier
from digest.models import Claim, Paper, Research
from factories import make_pr
URL = "https://github.com/vllm-project/vllm/pull/1"
QUOTE = "stale blocks were returned after preemption"
def dossier(text="We saw that stale blocks were returned  after\npreemption in prod."): return Dossier({URL: text}, [])
def run(claim=None, paper=None, d=None, pages=None):
    r = Research(headline="h", why_it_matters="w", lesson="l", fix=claim or Claim(), paper=paper)
    return v.verify(r, make_pr(), d or dossier(), lambda u: (pages or {}).get(u))
def claim(q=QUOTE, u=URL): return Claim(text="t", source_url=u, quote=q)

def test_quote_present_kept():
    r, n = run(claim()); assert r.fix.text == "t" and n == 0
def test_quote_absent_becomes_not_stated():
    r, n = run(claim("something never said anywhere")); assert r.fix == Claim() and n == 1
def test_case_and_markdown_ignored(): assert run(claim("**Stale blocks** were `returned` after preemption"))[1] == 0
def test_diff_markers_ignored():
    assert run(claim("a = compute(b)\nc = finish(a)"), d=dossier("+a = compute(b)\n+c = finish(a)\n"))[1] == 0
def test_short_quote_rejected(): assert run(claim("stale"))[1] == 1
def test_claim_without_source_removed(): assert run(Claim(text="t"))[0].fix == Claim()
def test_web_source_fetched(): assert run(claim(u="https://x.org/a"), pages={"https://x.org/a": QUOTE})[1] == 0
def test_dead_link_removed(): assert run(claim(u="https://x.org/a"))[1] == 1
def test_issue_url_matches_pull_url(): assert run(claim(u=URL + "/files"))[1] == 0
TITLE = "Efficient Memory Management for Large Language Model Serving"
ARX = "https://arxiv.org/abs/2309.06180"
def paper(u=ARX): return Paper(title=TITLE, url=u, quote=TITLE)
def test_paper_in_dossier_is_cited_in_pr():
    r, _ = run(paper=paper(), d=dossier("implements arxiv.org/pdf/2309.06180"), pages={ARX: TITLE})
    assert r.paper.provenance == "cited in PR"
def test_paper_outside_is_found_by_us():
    assert run(paper=paper(), pages={ARX: TITLE})[0].paper.provenance == "found by us"
def test_arxiv_pdf_checked_as_abs():
    r, _ = run(paper=paper("https://arxiv.org/pdf/2309.06180v1"), pages={ARX: TITLE}); assert r.paper.url == ARX
def test_wrong_paper_removed():
    r, n = run(paper=paper(), pages={ARX: "Some other title entirely"}); assert r.paper is None and n == 1
def test_confidence(): assert [v.confidence(i, 5) for i in (0, 1, 2, 3)] == ["high", "medium", "medium", "low"]
def test_no_evidence_is_low_confidence(): assert v.confidence(0, 2) == "low"
def test_hostile_page_is_fast(monkeypatch):
    import time; t = time.time(); v._text("<" * 2_000_000); v._text("<script>" * 200_000); assert time.time() - t < 2

def dns(monkeypatch, **hosts):
    monkeypatch.setattr(v.socket, "getaddrinfo", lambda h, *a, **k: [(0, 0, 0, "", (hosts[h.replace(".", "_")], 443))])
@respx.mock
def test_fetch_strips_html(monkeypatch):
    dns(monkeypatch, x_org="93.184.216.34")
    respx.get("https://x.org/").mock(return_value=httpx.Response(200, html="<script>bad</script><p>A &amp; B</p>"))
    assert "A & B" in v.fetch("https://x.org/") and "bad" not in v.fetch("https://x.org/")
@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"])
def test_private_address_refused(monkeypatch, ip):
    dns(monkeypatch, x_org=ip); assert v.fetch("https://x.org/") is None
def test_non_http_refused(): assert v.fetch("file:///etc/passwd") is None
@respx.mock
def test_redirect_to_private_refused(monkeypatch):
    dns(monkeypatch, x_org="93.184.216.34", evil_org="127.0.0.1")
    respx.get("https://x.org/").mock(return_value=httpx.Response(302, headers={"location": "http://evil.org/"}))
    assert v.fetch("https://x.org/") is None
@respx.mock
def test_error_status_is_none(monkeypatch):
    dns(monkeypatch, x_org="93.184.216.34")
    respx.get("https://x.org/").mock(return_value=httpx.Response(404)); assert v.fetch("https://x.org/") is None
