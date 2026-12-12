import pytest
from pydantic import ValidationError
from digest.config import load_config
from digest.models import Claim
from factories import make_pr, make_score

def test_pr_key():
    assert make_pr(repo="NVIDIA/Megatron-LM", number=7).key == "nvidia-megatron-lm-7"
def test_key_is_filename_safe():
    assert make_pr(repo="ggml-org/llama.cpp", number=7).key == "ggml-org-llama.cpp-7"
def test_score_out_of_range_rejected():
    with pytest.raises(ValidationError): make_score(impact=6)
def test_javascript_url_rejected():
    with pytest.raises(ValidationError): Claim(text="x", source_url="javascript:alert(1)")
def test_config_matches_spec():
    c = load_config()
    assert len(c.repos) == 12 and c.weights == {"impact": .4, "reach": .3, "lesson": .3}
    assert c.limits.day_usd == 4 and c.limits.total_usd == 95
    assert [r.rule for r in c.repos if r.name == "pytorch/pytorch"] == ["pytorch"]
