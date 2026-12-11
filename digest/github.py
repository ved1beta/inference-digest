import re
import sys
import time
from datetime import date
from typing import Any

import httpx

from .config import Config, RepoConfig
from .models import PR

API = "https://api.github.com"
QUERY = """query($q:String!,$after:String){search(query:$q,type:ISSUE,first:50,after:$after){
 pageInfo{hasNextPage endCursor} nodes{... on PullRequest{number title body url additions deletions
 mergedAt closedAt author{login __typename} labels(first:30){nodes{name}}
 files(first:100){totalCount nodes{path}}
 timelineItems(last:1,itemTypes:[CLOSED_EVENT]){nodes{... on ClosedEvent{closer{__typename}}}}}}}}"""


class GitHub:
    def __init__(self, token: str, client: httpx.Client | None = None):
        self._http = client or httpx.Client(timeout=60, follow_redirects=True)
        self._headers = {"Authorization": f"Bearer {token}", "User-Agent": "inference-digest"}

    def _send(self, method: str, url: str, accept: str = "application/vnd.github+json", **kw) -> httpx.Response:
        for attempt in range(4):
            try:
                r = self._http.request(method, url, headers={**self._headers, "Accept": accept}, **kw)
            except httpx.TransportError:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)
                continue
            if (r.status_code in (403, 429) or r.status_code >= 500) and attempt < 3:
                wait = r.headers.get("retry-after", "")
                time.sleep(min(int(wait), 120) if wait.isdigit() else 2 ** attempt)
                continue
            r.raise_for_status()
            return r
        raise AssertionError("unreachable")

    def get_json(self, path: str) -> Any:
        return self._send("GET", f"{API}{path}").json()

    def get_text(self, path: str, accept: str) -> str:
        return self._send("GET", f"{API}{path}", accept).text

    def merged_prs(self, repo: RepoConfig, day: date) -> list[PR]:
        span = f"{day}T00:00:00Z..{day}T23:59:59Z"
        rule = f"is:closed label:Merged closed:{span}" if repo.rule == "pytorch" else f"is:merged merged:{span}"
        found: dict[int, PR] = {}
        after = None
        while True:
            variables = {"q": f"repo:{repo.name} is:pr {rule}", "after": after}
            data = self._send("POST", f"{API}/graphql", json={"query": QUERY, "variables": variables}).json()
            if data.get("errors"):
                raise RuntimeError(f"GitHub: {data['errors'][0]['message']}")
            search = data["data"]["search"]
            for n in search["nodes"]:
                if n and (repo.rule != "pytorch" or _landed(n)):
                    found[n["number"]] = _to_pr(repo.name, n)
            if not search["pageInfo"]["hasNextPage"]:
                return list(found.values())
            after = search["pageInfo"]["endCursor"]

    def find_revert(self, pr: PR, day_prs: list[PR]) -> str | None:
        claim = re.compile(rf"\breverts?:?\s+(?:https://github\.com/{re.escape(pr.repo)}/pull/|(?:{re.escape(pr.repo)})?#)"
                           rf"{pr.number}\b", re.I)
        for p in day_prs:
            if p.repo != pr.repo or p.number == pr.number or not p.title.lower().startswith("revert"):
                continue
            if len(re.findall("revert", p.title, re.I)) > 1:  # a revert of a revert puts the change back
                continue
            if claim.search(f"{p.title}\n{p.body}") or f'"{pr.title}"' in p.title or f'"{pr.title} (#' in p.title:
                return p.url
        if pr.repo == "pytorch/pytorch":
            # The Reverted label stays on after a re-land, so it only counts if it is newer than the landing.
            events = self.get_json(f"/repos/{pr.repo}/issues/{pr.number}/events?per_page=100")
            landed = max((e["created_at"] for e in events if e["event"] == "closed" and e.get("commit_id")), default="")
            if any(e["event"] == "labeled" and e["label"]["name"] == "Reverted" and e["created_at"] > landed
                   for e in events):
                return pr.url
        return None


def _landed(n: dict) -> bool:
    """PyTorch's bot lands by commit; a PR closed by hand has no closer, whatever its labels say."""
    events = (n.get("timelineItems") or {}).get("nodes") or []
    return bool(events and (events[-1].get("closer") or {}).get("__typename") == "Commit")


def _to_pr(repo: str, n: dict) -> PR:
    author = n["author"] or {"login": "ghost", "__typename": "User"}
    login = author["login"]
    if author["__typename"] == "Bot" and not login.endswith("[bot]"):
        login += "[bot]"
    files = n["files"] or {"nodes": [], "totalCount": 0}
    paths = [f["path"] for f in files["nodes"] or []]
    return PR(repo=repo, number=n["number"], title=n["title"], body=n["body"] or "", author=login, url=n["url"],
              labels=[l["name"] for l in (n["labels"] or {"nodes": []})["nodes"]], files=paths,
              files_truncated=files["totalCount"] > len(paths), additions=n["additions"],
              deletions=n["deletions"], merged_at=n["mergedAt"] or n["closedAt"])


def collect(gh: GitHub, cfg: Config, day: date) -> tuple[list[PR], list[str]]:
    prs: list[PR] = []
    failed: list[str] = []
    for repo in cfg.repos:
        try:
            prs += gh.merged_prs(repo, day)
        except Exception as e:
            print(f"collect: {repo.name} failed: {type(e).__name__}", file=sys.stderr)
            failed.append(repo.name)
    if len(failed) == len(cfg.repos):
        raise RuntimeError("every repository failed to collect")
    return prs, failed
