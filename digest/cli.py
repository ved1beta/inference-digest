import argparse
import html
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from . import pipeline
from .config import load_config
from .llm import BudgetExceeded
from .models import Claim, Day
from .site import build_site

ROOT = Path(".")


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _claims(entry) -> list[tuple[str, Claim]]:
    return [(k, c) for k, c in entry.research if isinstance(c, Claim) and c.text] if entry.research else []


def run(a):
    day = pipeline.run_day(a.date, load_config(), until=a.until, fresh=a.fresh, root=ROOT)
    for e in day.entries:
        print(f"{e.rank:2} {e.total:.1f} {e.score.kind:11} {e.pr.repo}#{e.pr.number} {e.confidence or '-'}  {e.score.one_liner}")
    print(f"{day.date}: {len(day.entries)} entries, {len(day.others)} others, {day.noise_count} noise; failed: {day.failed_repos or 'none'}")


def review(a):
    cfg = load_config()
    for d in _days(a.start, a.end):
        day, _ = pipeline.pick(d, cfg, pipeline.github(), pipeline.make_llm(cfg, d, ROOT), ROOT)
        print(f"\n## {d}")
        for e in day.entries:
            s = e.score
            print(f"{e.rank:2}. [{e.total:.1f}] {e.pr.repo}#{e.pr.number} ({s.kind}) {s.one_liner}\n"
                  f"     impact {s.impact}: {s.impact_why} | reach {s.reach}: {s.reach_why} | lesson {s.lesson}: {s.lesson_why}")


def claims(a):
    pool = []
    for d in _days(a.start, a.end):
        path = ROOT / f"data/days/{d}.json"
        if path.exists():
            pool += [(e.pr.key, k, c) for e in Day.model_validate_json(path.read_text()).entries for k, c in _claims(e)]
    for key, k, c in random.sample(pool, min(a.n, len(pool))):
        print(f"\n{key} / {k}\n  CLAIM  {c.text}\n  QUOTE  {c.quote}\n  SOURCE {c.source_url}")


def compare(a):
    cfg = load_config()
    gh, llm = pipeline.github(), pipeline.make_llm(cfg, a.date, ROOT)
    cache = ROOT / "data/cache" / str(a.date)
    models = [cfg.models.research, cfg.models.compare]
    columns = []
    for model in models:
        day, _ = pipeline.pick(a.date, cfg, gh, llm, ROOT)
        for e in day.entries:
            try:
                pipeline.research_entry(e, gh, llm, model, cache)
            except BudgetExceeded as err:
                print(f"compare stopped: {err}", file=sys.stderr)
                break
        columns.append(day.entries)
    esc = html.escape
    rows = ""
    for pair in zip(*columns):
        rows += f"<tr><th colspan=2><a href='{esc(pair[0].pr.url)}'>{esc(pair[0].pr.title)}</a></th></tr><tr>"
        for e in pair:
            r = e.research
            cell = "not researched" if not r else (
                f"<b>{esc(r.headline)}</b><p>{esc(r.why_it_matters)}</p><p>{esc(r.lesson)}</p>" +
                "".join(f"<p><i>{k}</i>: {esc(c.text)}</p>" for k, c in _claims(e)) +
                f"<p><i>paper</i>: {esc(r.paper.title) if r.paper else 'none'}</p><p>confidence {e.confidence}</p>")
            rows += f"<td>{cell}</td>"
        rows += "</tr>"
    out = ROOT / f"out/compare-{a.date}.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text("<meta charset=utf-8><style>body{font:15px/1.5 sans-serif}td{vertical-align:top;width:50%;padding:12px}"
                   f"th{{text-align:left;padding:12px;background:#eee}}</style><table><tr><td>{models[0]}<td>{models[1]}</tr>{rows}</table>")
    print(out)


def main():
    p = argparse.ArgumentParser(prog="digest")
    sub = p.add_subparsers(required=True)
    s = sub.add_parser("run", help="build one day")
    s.add_argument("date", type=date.fromisoformat)
    s.add_argument("--until", choices=["select", "publish"], default="publish")
    s.add_argument("--fresh", action="store_true")
    s.set_defaults(fn=run)
    for name, fn in (("review", review), ("claims", claims)):
        s = sub.add_parser(name)
        s.add_argument("start", type=date.fromisoformat)
        s.add_argument("end", type=date.fromisoformat)
        s.add_argument("-n", type=int, default=20)
        s.set_defaults(fn=fn)
    s = sub.add_parser("compare", help="both research models side by side")
    s.add_argument("date", type=date.fromisoformat)
    s.set_defaults(fn=compare)
    s = sub.add_parser("site", help="rebuild public/")
    s.set_defaults(fn=lambda a: build_site(ROOT / "data/days", ROOT / "public"))
    a = p.parse_args()
    a.fn(a)
