import re

from .config import Config
from .models import PR

BUMP = re.compile(r"\b(bump|update dependency|upgrade)\b", re.I)
NOISE = re.compile(r"(^|/)docs?/|\.(md|rst)$|^\.(github|buildkite|ci|circleci)/|(^|/)tests?/|(^|/)test_[^/]*\.py$|_test\.(py|cpp)$")
RELEVANT = re.compile(r"sdpa|attention|inductor|dynamo|compile|cuda|cudnn|rocm|\bhip|distributed|c10d|nccl|quantiz|memory|alloc|export|aoti|triton|int8|int4|float8|bfloat16|kv.?cache", re.I)


def drop_reason(pr: PR, cfg: Config) -> str | None:
    if pr.author.endswith("[bot]") and BUMP.search(pr.title):
        return "dependency bump"
    paths_known = pr.files and not pr.files_truncated
    if paths_known and all(NOISE.search(f) for f in pr.files):
        return "docs, CI or tests only"
    if any(r.name == pr.repo and r.rule == "pytorch" for r in cfg.repos):
        text = " ".join([pr.title, *(l for l in pr.labels if not l.startswith("ciflow/")), *pr.files])
        if paths_known and not RELEVANT.search(text):
            return "not inference-relevant"
    return None
