import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from . import verify as v
from .config import Config
from .dossier import build_dossier
from .filter import drop_reason
from .github import GitHub, collect
from .llm import LLM, Budget, BudgetExceeded
from .models import PR, Claim, Day, Entry, Other, Research, Score
from .ranking import score_prs, select, total
from .research import research


def github() -> GitHub:
    token = os.environ.get("GITHUB_TOKEN") or subprocess.run(
        ["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    return GitHub(token)


def make_llm(cfg: Config, day: date, root: Path) -> LLM:
    return LLM(cfg, Budget(root / "data/spend.json", day, cfg.limits.day_usd, cfg.limits.total_usd))


def _load(path: Path, fresh: bool):
    return json.loads(path.read_text()) if path.exists() and not fresh else None


def _save(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def pick(day: date, cfg: Config, gh: GitHub, llm: LLM, root: Path, fresh: bool = False) -> tuple[Day, list[PR]]:
    cache = root / "data/cache" / str(day)
    if saved := _load(cache / "prs.json", fresh):
        prs, failed = [PR(**p) for p in saved], []
    else:
        prs, failed = collect(gh, cfg, day)
        if not failed:
            _save(cache / "prs.json", [p.model_dump(mode="json") for p in prs])
    kept = [p for p in prs if drop_reason(p, cfg) is None]
    scores = {k: Score(**s) for k, s in (_load(cache / "scores.json", fresh) or {}).items()}
    scores |= score_prs([p for p in kept if p.key not in scores], llm, cfg)
    _save(cache / "scores.json", {k: s.model_dump() for k, s in scores.items()})
    done = sum(p.key in scores for p in kept)
    if done < 0.8 * len(kept):
        # Publishing now would call an outage or a spent budget a quiet day.
        raise RuntimeError(f"only {done} of {len(kept)} pull requests were scored")

    entries = select(kept, scores, cfg)
    shown = {(e.pr.repo, n) for e in entries for n in [e.pr.number, *e.related]}
    others = [Other(pr_key=p.key, repo=p.repo, number=p.number, title=p.title, url=p.url,
                    one_liner=scores[p.key].one_liner if p.key in scores else p.title,
                    total=total(scores[p.key], cfg) if p.key in scores else None)
              for p in kept if (p.repo, p.number) not in shown]
    others.sort(key=lambda o: -(o.total or 0))
    return Day(date=day, entries=entries, others=others, noise_count=len(prs) - len(kept), failed_repos=failed), prs


def research_entry(e: Entry, gh: GitHub, llm: LLM, model: str, cache: Path, fresh: bool = False) -> None:
    """Fills e.research and e.confidence. Leaves them None if research fails twice. Raises BudgetExceeded."""
    path = cache / f"research-{model.split('/')[-1]}-{e.pr.key}.json"
    if saved := _load(path, fresh):
        e.research, e.confidence = Research(**saved["research"]), saved["confidence"]
        return
    for _ in range(2):
        try:
            dossier = build_dossier(gh, e.pr)
            found, removed = v.verify(research(e.pr, e.score, dossier, llm, model), e.pr, dossier, v.fetch)
        except BudgetExceeded:
            raise
        except Exception as err:
            print(f"research: {e.pr.key}: {type(err).__name__}: {err}"[:300], file=sys.stderr)
            continue
        kept = sum(bool(c.text) for _, c in found if isinstance(c, Claim))
        e.research, e.confidence = found, v.confidence(removed, kept)
        _save(path, {"research": found.model_dump(mode="json"), "confidence": e.confidence, "removed": removed})
        return


def mark_reverts(gh: GitHub, root: Path, day: date, prs: list[PR]) -> None:
    for i in range(31):
        path = root / f"data/days/{day - timedelta(days=i)}.json"
        if not path.exists():
            continue
        d = Day.model_validate_json(path.read_text())
        changed = False
        for e in d.entries:
            try:
                url = gh.find_revert(e.pr, prs)
                relanded = e.reverted_by == e.pr.url and not url  # PyTorch reverts in place, and can undo it
                if relanded or (url and not e.reverted_by):
                    e.reverted_by = url
                    changed = True
            except Exception as err:
                print(f"revert check: {e.pr.key}: {type(err).__name__}", file=sys.stderr)
        if changed:
            path.write_text(d.model_dump_json(indent=1) + "\n")


def run_day(day: date, cfg: Config, until: Literal["select", "publish"] = "publish", fresh: bool = False,
            gh: GitHub | None = None, llm: LLM | None = None, root: Path = Path(".")) -> Day:
    gh, llm = gh or github(), llm or make_llm(cfg, day, root)
    cache = root / "data/cache" / str(day)
    result, prs = pick(day, cfg, gh, llm, root, fresh)
    if until == "select":
        return result
    path = root / f"data/days/{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    old = Day.model_validate_json(path.read_text()) if path.exists() else Day(date=day)
    before = {e.pr.key: e for e in old.entries}
    for e in result.entries:
        if e.pr.key in before:
            e.reverted_by = before[e.pr.key].reverted_by
            if not fresh:
                e.research, e.confidence = before[e.pr.key].research, before[e.pr.key].confidence

    def save() -> None:
        """Saved after every entry, but never over a version of the day with more research in it."""
        if _researched(result) >= _researched(old):
            path.write_text(result.model_dump_json(indent=1) + "\n")

    save()
    for e in result.entries:
        if e.research:
            continue
        try:
            research_entry(e, gh, llm, cfg.models.research, cache, fresh)
        except BudgetExceeded as err:
            print(f"research stopped: {err}", file=sys.stderr)
            break
        save()
    mark_reverts(gh, root, day, prs)
    return result


def _researched(d: Day) -> int:
    return sum(e.research is not None for e in d.entries)
