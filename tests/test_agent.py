import pytest
from agent import safe_path, allowed_repo

def test_safe_path_accepts_nested_file():
    assert safe_path("src/main.py") == "src/main.py"

@pytest.mark.parametrize("path", ["", "../secret", "src/../secret", "./secret", r"src\\secret"])
def test_safe_path_rejects_traversal(path):
    with pytest.raises(ValueError):
        safe_path(path)

def test_repo_allowlist(monkeypatch):
    monkeypatch.setenv("ALLOWED_REPOS", "Ga-lib/mini-code-agent")
    assert allowed_repo("Ga-lib/mini-code-agent") == "Ga-lib/mini-code-agent"
    with pytest.raises(ValueError):
        allowed_repo("someone/else")
