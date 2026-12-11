import json
import shutil
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined

from .models import Day, Entry

BUG = [("surfaced", "How it surfaced"), ("reporting_issue", "Reported in"), ("root_cause", "Root cause"), ("fix", "Fix"),
       ("regression_test", "Regression test"), ("affected_versions", "Affected versions")]
ADD = [("idea", "The idea"), ("benchmarks", "Benchmarks"), ("tradeoffs", "Tradeoffs"), ("how_to_enable", "How to turn it on")]
KINDS = {"bug": "Bug", "addition": "Addition", "performance": "Performance", "other": "Other"}


def _fields(e: Entry):
    rows = [("what_changed", "What changed")] + (BUG if e.score.kind == "bug" else ADD) + [("who_is_affected", "Who is affected")]
    return [(label, getattr(e.research, name)) for name, label in rows]


def build_site(days_dir: Path, out: Path) -> None:
    here = Path(__file__).parent
    env = Environment(loader=PackageLoader("digest"), autoescape=True, undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True)
    env.globals.update(fields=_fields, kinds=KINDS)
    env.filters["nice"] = lambda d: f"{d.day} {d:%b %Y}"
    days = [Day.model_validate_json(p.read_text()) for p in sorted(days_dir.glob("*.json"))]

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copytree(here / "static", out / "static")

    def page(path: str, template: str, **ctx) -> None:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(env.get_template(template).render(root="../" * path.count("/"), **ctx))

    rows = []
    for i, d in enumerate(days):
        ctx = dict(day=d, prev=days[i - 1].date if i else None, next=days[i + 1].date if i + 1 < len(days) else None)
        page(f"d/{d.date}.html", "day.html", **ctx)
        if i == len(days) - 1:
            page("index.html", "day.html", **ctx)
        for e in d.entries:
            page(f"e/{e.pr.key}.html", "entry.html", day=d, e=e)
            rows.append(dict(date=str(d.date), repo=e.pr.repo, number=e.pr.number, kind=e.score.kind,
                             title=e.pr.title, text=e.research.headline if e.research else e.score.one_liner,
                             url=f"e/{e.pr.key}.html", top=True))
        rows += [dict(date=str(d.date), repo=o.repo, number=o.number, kind="", title=o.title, text=o.one_liner,
                      url=o.url, top=False) for o in d.others]
    if not days:
        page("index.html", "day.html", day=None, prev=None, next=None)
    page("search.html", "search.html")
    (out / "search.json").write_text(json.dumps(rows[::-1]))
