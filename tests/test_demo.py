import pytest
from conftest import REPO
from fastapi.testclient import TestClient

import demo
import main
from github_client import QuotaError

client = TestClient(main.app)


@pytest.fixture
def turns(monkeypatch):
    calls = []
    monkeypatch.setenv("DEMO_REPO", REPO)
    monkeypatch.setenv("DEMO_DAILY_LIMIT", "10")
    monkeypatch.setattr(main, "run_turn", lambda *args: calls.append(args) or {"reply": "ok"})
    return calls


def ask(address="203.0.113.1", **body):
    return client.post("/api/demo/chat", json={"message": "hi", **body}, headers={"CF-Connecting-IP": address})


def test_demo_answers_without_a_password_on_the_demo_repository_only(turns):
    assert client.get("/api/demo").json() == {"repo": REPO}
    assert ask(repo="Ga-lib/other").status_code == 200
    assert turns == [("hi", REPO, [], main.DEMO_ROUNDS)]


def test_demo_cannot_save(turns):
    body = {"repo": REPO, "files": [{"path": "a.py", "content": "x"}]}
    assert client.post("/api/apply", json=body).status_code == 401
    assert client.post("/api/demo/apply", json=body).status_code == 404


@pytest.mark.parametrize("name,value", [
    ("DEMO_REPO", ""), ("DEMO_REPO", "Ga-lib/private"), ("DEMO_DAILY_LIMIT", "0"), ("DEMO_DAILY_LIMIT", "abc")])
def test_demo_is_off_unless_it_is_set_up(turns, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert client.get("/api/demo").json() == {"repo": None}
    assert ask().status_code == 404 and not turns


def test_each_visitor_and_the_whole_day_have_a_limit(turns, monkeypatch):
    assert [ask().status_code for _ in range(7)] == [200] * 6 + [429]
    assert [ask("203.0.113.2").status_code for _ in range(5)] == [200] * 4 + [429]
    assert len(turns) == 10
    monkeypatch.setattr(demo.time, "time", lambda: 86400 * 40000)
    assert ask().status_code == 200


def test_long_messages_are_refused(turns):
    assert ask(message="x" * 501).status_code == 422


def test_a_marked_example_is_shown_when_the_quota_is_used_up(turns, monkeypatch):
    def no_quota(*args):
        raise QuotaError("used up")
    monkeypatch.setattr(main, "run_turn", no_quota)
    data = ask().json()
    assert "saved example" in data["reply"] and data["history"] == []
    proposal = data["proposals"][0]
    added = [line for line in proposal["diff"].split("\n")[2:] if line.startswith("+")]
    assert len(added) == proposal["additions"]
