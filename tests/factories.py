from datetime import datetime, timezone
from digest.models import PR, Score

def make_pr(**kw):
    repo, number = kw.get("repo", "vllm-project/vllm"), kw.get("number", 1)
    d = dict(repo=repo, number=number, title="Fix a thing", body="Body", author="alice",
             url=f"https://github.com/{repo}/pull/{number}", labels=[], files=["vllm/core.py"],
             files_truncated=False, additions=10, deletions=2,
             merged_at=datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
    return PR(**{**d, **kw})

def make_score(**kw):
    d = dict(kind="bug", one_liner="Fixes a thing.", impact=4, reach=4, lesson=4,
             impact_why="i", reach_why="r", lesson_why="l", silent_wrong_output=False)
    return Score(**{**d, **kw})
