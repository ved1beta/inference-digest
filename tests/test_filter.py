import pytest
from digest.config import load_config
from digest.filter import drop_reason
from factories import make_pr
C = load_config()
def why(**kw): return drop_reason(make_pr(**kw), C)

def test_bot_bump(): assert why(author="dependabot[bot]", title="Bump ruff from 1 to 2", files=["pyproject.toml"]) == "dependency bump"
@pytest.mark.parametrize("files", [["docs/a.py", "README.md"], [".github/workflows/x.yml"], [".buildkite/a"], ["tests/x/y.json", "vllm/test_a.py"], ["test/cpp/foo_test.cpp"]])
def test_noise_paths(files): assert why(files=files) == "docs, CI or tests only"
def test_pytorch_irrelevant(): assert why(repo="pytorch/pytorch", title="Fix typo in optimizer", files=["torch/optim/adam.py"]) == "not inference-relevant"
def test_mixed_tests_and_source_kept(): assert why(files=["tests/a.py", "vllm/a.py"]) is None
def test_truncated_files_kept(): assert why(files=["docs/a.md"], files_truncated=True) is None
def test_empty_files_kept(): assert why(files=[]) is None
def test_human_bump_kept(): assert why(author="alice", title="Bump default max batch size") is None
def test_pytorch_sdpa_kept(): assert why(repo="pytorch/pytorch", title="[cuDNN][SDPA] Zero query gradients", files=["aten/x.cpp"]) is None
def test_source_with_test_in_name_kept(): assert why(files=["vllm/latest/core.py"]) is None
def test_pytorch_ci_labels_do_not_count(): assert why(repo="pytorch/pytorch", title="Fix typo", files=["torch/optim/adam.py"], labels=["ciflow/inductor"]) == "not inference-relevant"
def test_pytorch_int8_kept(): assert why(repo="pytorch/pytorch", title="Vectorize int8 _int_mm", files=["aten/x.cpp"]) is None
