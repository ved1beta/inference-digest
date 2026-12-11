"""Gathers the evidence for one PR: its text, diff, discussion, and what it references."""
import re
from dataclasses import dataclass, field

import httpx

from .github import GitHub
from .models import PR

BODY, DIFF, TALK, REF, TOTAL = 20_000, 40_000, 15_000, 8_000, 100_000
MAX_REFS = 12
TESTS = re.compile(r"(^|/)tests?/|(^|/)test_|_test\.")


@dataclass
class Dossier:
    sources: dict[str, str]  # URL -> text
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(f"=== SOURCE {u} ===\n{t}" for u, t in self.sources.items())


def norm_url(url: str) -> str:
    """One spelling per GitHub issue/PR and per arXiv paper, so equivalent links compare equal."""
    u = re.sub(r"[#?].*$", "", url.strip()).rstrip("/")
    if m := re.match(r"https?://github\.com/([^/]+/[^/]+)/(?:pull|issues)/(\d+)", u, re.I):
        return f"github:{m[1].lower()}#{m[2]}"
    if m := re.match(r"https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/([\w./-]+?)(?:v\d+)?(?:\.pdf)?$", u, re.I):
        return f"arxiv:{m[1]}"
    return u


def _cut(text: str, limit: int, what: str, notes: list[str]) -> str:
    if len(text) <= limit:
        return text
    notes.append(f"{what} cut at {limit:,} characters")
    return text[:limit] + "\n[cut]"


def _refs(text: str, repo: str) -> list[tuple[str, str, int]]:
    pattern = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/(pull|issues)/(\d+)|"
                         r"(?<![\w/.-])([\w.-]+/[\w.-]+)#(\d+)|(?<![\w/#&])#(\d{2,})\b")
    out = []
    for m in pattern.finditer(text):
        if m[1]:
            out.append((m[1], m[2], int(m[3])))
        elif m[4]:
            out.append((m[4], "issues", int(m[5])))
        else:
            out.append((repo, "issues", int(m[6])))
    return out


def _talk(gh: GitHub, *paths: str) -> str:
    parts = []
    for path in paths:
        try:
            for c in gh.get_json(path):
                user = c.get("user") or {}
                if c.get("body") and user.get("type") != "Bot":
                    parts.append(f"[{user.get('login', 'ghost')}] {c['body']}")
        except httpx.HTTPError:
            pass
    return "\n\n".join(parts)


def _diff(gh: GitHub, pr: PR, notes: list[str]) -> str:
    try:
        raw = gh.get_text(f"/repos/{pr.repo}/pulls/{pr.number}", "application/vnd.github.diff")
    except httpx.HTTPError:
        notes.append("diff unavailable")
        return ""
    files = [f for f in re.split(r"(?m)^(?=diff --git )", raw) if f.strip()]
    files.sort(key=lambda f: (bool(TESTS.search(f.split("\n", 1)[0])), -len(f)))
    return _cut("".join(f if len(f) <= 15_000 else f[:15_000] + "\n[file cut]\n" for f in files), DIFF, "diff", notes)


def build_dossier(gh: GitHub, pr: PR) -> Dossier:
    notes: list[str] = []
    base = f"/repos/{pr.repo}"
    sources = {pr.url: f"{pr.title}\n\n" + _cut(pr.body, BODY, "PR body", notes)}
    if diff := _diff(gh, pr, notes):
        sources[pr.url + "/files"] = diff
    talk = _talk(gh, f"{base}/issues/{pr.number}/comments?per_page=50", f"{base}/pulls/{pr.number}/reviews?per_page=50",
                 f"{base}/pulls/{pr.number}/comments?per_page=50")
    if talk:
        sources[pr.url + "#discussion"] = _cut(talk, TALK, "discussion", notes)

    seen = {(pr.repo.lower(), pr.number)}
    public: dict[str, bool] = {}
    tried = 0
    queue = [(r, 1) for r in _refs(pr.body + "\n" + talk, pr.repo)]
    while queue and tried < MAX_REFS:
        (repo, kind, number), hop = queue.pop(0)
        if (repo.lower(), number) in seen or any(set(part) == {"."} for part in repo.split("/")):
            continue
        seen.add((repo.lower(), number))
        tried += 1
        try:
            # A token may see private repos; never copy their contents onto a public site.
            if repo != pr.repo and repo not in public:
                public[repo] = gh.get_json(f"/repos/{repo}")["private"] is False
            if not public.get(repo, repo == pr.repo):
                continue
            item = gh.get_json(f"/repos/{repo}/issues/{number}")
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            continue
        text = f"{item['title']} ({item['state']})\n\n{item['body'] or ''}"
        if hop == 1:
            text += "\n\n" + _talk(gh, f"/repos/{repo}/issues/{number}/comments?per_page=10")
            queue += [(r, 2) for r in _refs(item["body"] or "", repo)]
        sources[f"https://github.com/{repo}/{kind}/{number}"] = _cut(text.strip(), REF, f"{repo}#{number}", notes)

    d = Dossier(sources, notes)
    while len(d.text) > TOTAL:
        last = list(sources)[-1]
        del sources[last]
        notes.append(f"left out {last}")
    return d
