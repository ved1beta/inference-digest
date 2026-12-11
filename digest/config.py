import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class RepoConfig(BaseModel):
    name: str
    rule: Literal["merged", "pytorch"] = "merged"


class Models(BaseModel):
    score: str
    research: str
    compare: str


class Limits(BaseModel):
    day_usd: float
    total_usd: float
    entries: int
    per_repo: int
    addition_slots: int
    min_score: float


class Config(BaseModel):
    repos: list[RepoConfig]
    models: Models
    prices: dict[str, tuple[float, float]]
    weights: dict[str, float]
    limits: Limits


def load_config(path: Path = Path(__file__).parent.parent / "config.toml") -> Config:
    return Config(**tomllib.loads(path.read_text()))
