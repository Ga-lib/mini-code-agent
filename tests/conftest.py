import pytest

import demo
import security

REPO = "Ga-lib/mini-code-agent"


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    for name in ("GEMINI_MODEL", "GEMINI_BACKUP_MODEL", "GEMINI_THINKING_LEVEL", "DEMO_REPO", "DEMO_DAILY_LIMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APP_PASSWORD", "test-password")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GITHUB_TOKEN", "test-github-token")
    monkeypatch.setenv("ALLOWED_REPOS", f"{REPO}, Ga-lib/other")
    security._failures.clear()
    demo.counter.reset()


class FakeResponse:
    def __init__(self, data=None, status=200):
        self.data, self.status_code = data, status
        self.content = b"" if data is None else b"x"

    def json(self):
        return self.data
