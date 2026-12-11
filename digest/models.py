import datetime as dt
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, HttpUrl, TypeAdapter

_http = TypeAdapter(HttpUrl)


def _check_url(v: str) -> str:
    _http.validate_python(v)
    return v


Url = Annotated[str, AfterValidator(_check_url)]
Kind = Literal["bug", "addition", "performance", "other"]
Points = Annotated[int, Field(ge=0, le=5)]


class PR(BaseModel):
    repo: str
    number: int
    title: str
    body: str = ""
    author: str = "ghost"
    url: Url
    labels: list[str] = []
    files: list[str] = []
    files_truncated: bool = False
    additions: int = 0
    deletions: int = 0
    merged_at: dt.datetime

    @property
    def key(self) -> str:
        return re.sub(r"[^a-z0-9.]+", "-", f"{self.repo}-{self.number}".lower())


class Score(BaseModel):
    kind: Kind
    one_liner: str
    impact: Points
    impact_why: str
    reach: Points
    reach_why: str
    lesson: Points
    lesson_why: str
    silent_wrong_output: bool


class Claim(BaseModel):
    """A sourced fact. text None renders as "not stated"."""
    text: str | None = None
    source_url: Url | None = None
    quote: str | None = None


class Paper(BaseModel):
    title: str
    url: Url
    quote: str
    provenance: Literal["cited in PR", "found by us"] = "found by us"


NONE = Claim()


class Research(BaseModel):
    headline: str
    why_it_matters: str
    lesson: str
    what_changed: Claim = NONE
    who_is_affected: Claim = NONE
    # bugs
    surfaced: Claim = NONE
    reporting_issue: Claim = NONE
    root_cause: Claim = NONE
    fix: Claim = NONE
    regression_test: Claim = NONE
    affected_versions: Claim = NONE
    # additions and performance
    idea: Claim = NONE
    benchmarks: Claim = NONE
    tradeoffs: Claim = NONE
    how_to_enable: Claim = NONE
    paper: Paper | None = None


class Entry(BaseModel):
    rank: int
    pr: PR
    score: Score
    total: float
    related: list[int] = []
    research: Research | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    reverted_by: Url | None = None


class Other(BaseModel):
    pr_key: str
    repo: str
    number: int
    title: str
    url: Url
    one_liner: str
    total: float | None = None


class Day(BaseModel):
    date: dt.date
    entries: list[Entry] = []
    others: list[Other] = []
    noise_count: int = 0
    failed_repos: list[str] = []
