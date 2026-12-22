import pytest
from agent import safe_path, allowed_repo, clean_history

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

def test_history_drops_orphaned_tool_messages():
    history = [
        {"role": "model", "parts": [{"functionCall": {"name": "read_file"}}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "read_file"}}]},
        {"role": "user", "parts": [{"text": "continue"}]},
    ]
    assert clean_history(history) == [{"role": "user", "parts": [{"text": "continue"}]}]
