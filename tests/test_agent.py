import pytest
import requests
from conftest import REPO, FakeResponse

import agent
import github_client as github
from github_client import AgentError, SetupError, UpstreamError

FILES = {"app.py": "one\ntwo\n", "win.txt": "a\r\nb\r\n"}


@pytest.fixture(autouse=True)
def repository(monkeypatch):
    def read(repo, path):
        if path not in FILES:
            raise AgentError("Not found on GitHub, or the token has no access to it.")
        return {"path": path, "content": FILES[path], "sha": "a" * 40}
    monkeypatch.setattr(github, "read_file", read)


def gemini(monkeypatch, *turns):
    """Make Gemini answer with these parts, one list per call. Returns the recorded requests."""
    seen, queue = [], list(turns)

    def post(url, json, headers, timeout):
        seen.append({"url": url, "json": {**json, "contents": list(json["contents"])}, "headers": headers})
        return FakeResponse({"candidates": [{"content": {"parts": queue.pop(0)}}]})
    monkeypatch.setattr(requests, "post", post)
    return seen


def call(name, **args):
    return {"functionCall": {"name": name, "args": args, "id": "call-1"}, "thoughtSignature": "sig"}


def test_full_turn_reads_proposes_and_answers(monkeypatch):
    seen = gemini(monkeypatch,
                  [call("read_file", path="app.py")],
                  [call("replace_text", path="app.py", old_text="two", new_text="2", reason="Shorter")],
                  [{"text": "Ready to review."}])
    result = agent.run_turn("Change it", REPO)
    assert result["reply"] == "Ready to review."
    assert [(s["tool"], s["target"], s["ok"]) for s in result["steps"]] == [
        ("read_file", "app.py", True), ("replace_text", "app.py", True)]
    proposal = result["proposals"][0]
    assert proposal["content"] == "one\n2\n"
    assert (proposal["additions"], proposal["deletions"], proposal["is_new"]) == (1, 1, False)
    assert "-two" in proposal["diff"] and "+2" in proposal["diff"]
    assert not any(k.startswith("_") for k in proposal)
    replayed = seen[1]["json"]["contents"]
    assert replayed[1]["parts"][0]["thoughtSignature"] == "sig"
    assert replayed[2]["parts"][0]["functionResponse"]["id"] == "call-1"
    assert [h["role"] for h in result["history"]] == ["user", "model"]


def test_api_key_is_sent_in_a_header_only(monkeypatch):
    seen = gemini(monkeypatch, [{"text": "Hi"}])
    agent.run_turn("Hello", REPO)
    assert seen[0]["headers"]["x-goog-api-key"] == "test-gemini-key"
    assert "test-gemini-key" not in seen[0]["url"]


def test_step_limit(monkeypatch):
    gemini(monkeypatch, *[[call("read_file", path="app.py")]] * agent.MAX_TOOL_ROUNDS)
    assert "step limit" in agent.run_turn("Loop", REPO)["reply"]


def test_failed_tools_are_reported_to_the_model(monkeypatch):
    seen = gemini(monkeypatch, [call("read_file", path="missing.py"), call("run_shell", cmd="ls"),
                                call("read_file", wrong="x")], [{"text": "Sorry"}])
    result = agent.run_turn("Go", REPO)
    assert [s["ok"] for s in result["steps"]] == [False, False, False]
    answers = seen[1]["json"]["contents"][-1]["parts"]
    assert all("error" in a["functionResponse"]["response"] for a in answers)


@pytest.mark.parametrize("status,error", [(429, UpstreamError), (403, SetupError), (500, UpstreamError)])
def test_gemini_errors_are_safe(monkeypatch, status, error):
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse({"error": "raw detail"}, status))
    with pytest.raises(error) as caught:
        agent.run_turn("Hi", REPO)
    assert "raw detail" not in str(caught.value)


def test_gemini_network_error_and_empty_answer(monkeypatch):
    def broken(*args, **kwargs):
        raise requests.Timeout("test-gemini-key")
    monkeypatch.setattr(requests, "post", broken)
    with pytest.raises(UpstreamError) as caught:
        agent.run_turn("Hi", REPO)
    assert "test-gemini-key" not in str(caught.value)
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse({"promptFeedback": {}}))
    with pytest.raises(UpstreamError):
        agent.run_turn("Hi", REPO)


def test_missing_key_and_foreign_repo(monkeypatch):
    with pytest.raises(AgentError):
        agent.run_turn("Hi", "someone/else")
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(SetupError):
        agent.run_turn("Hi", REPO)


def test_second_edit_builds_on_the_first():
    space = agent.Workspace(REPO)
    space.replace_text("app.py", "one", "1", "a")
    space.replace_text("app.py", "two", "2", "b")
    assert space.run("read_file", {"path": "app.py"})["content"] == "1\n2\n"
    [proposal] = space.results()
    assert proposal["content"] == "1\n2\n" and proposal["deletions"] == 2


def test_new_file_can_be_created_and_then_edited():
    space = agent.Workspace(REPO)
    space.write_file("new.py", "x = 1\n", "Add")
    space.replace_text("new.py", "1", "2", "Fix")
    [proposal] = space.results()
    assert proposal["is_new"] and proposal["sha"] is None and proposal["content"] == "x = 2\n"


def test_windows_line_endings_are_kept():
    space = agent.Workspace(REPO)
    space.replace_text("win.txt", "a\nb", "a\nc", "x")
    assert space.results()[0]["content"] == "a\r\nc\r\n"
    space.write_file("win.txt", "z\ny\n", "x")
    assert space.results()[0]["content"] == "z\r\ny\r\n"


@pytest.mark.parametrize("args", [
    {"path": "app.py", "old_text": "none", "new_text": "x", "reason": ""},
    {"path": "app.py", "old_text": "", "new_text": "x", "reason": ""},
    {"path": "app.py", "old_text": "o", "new_text": "x", "reason": ""},
    {"path": "missing.py", "old_text": "o", "new_text": "x", "reason": ""},
    {"path": "app.py", "old_text": "one", "new_text": "one", "reason": ""},
    {"path": ".github/workflows/a.yml", "old_text": "o", "new_text": "x", "reason": ""}])
def test_bad_replacements_create_no_proposal(args):
    space = agent.Workspace(REPO)
    assert "error" in space.run("replace_text", args)
    assert space.results() == []


def test_history_keeps_only_plain_text_and_starts_with_the_user():
    text = lambda role, t: {"role": role, "parts": [{"text": t}]}  # noqa: E731
    history = [text("model", "orphan"), {"role": "user", "parts": [{"functionResponse": {}}]}, "junk",
               {"role": "user", "parts": "junk"}, {"role": "system", "parts": []}, text("user", "hello")]
    assert agent.clean_history(history) == [text("user", "hello")]
    assert agent.clean_history(None) == []


def quota_error(quota, delay):
    return FakeResponse({"error": {"details": [
        {"violations": [{"quotaId": quota}]}, {"retryDelay": delay}]}}, 429)


@pytest.mark.parametrize("quota,delay,waits", [
    ("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "12.5s", [13.5]),
    ("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "55s", []),
    ("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "12s", [])])
def test_only_a_short_quota_wait_is_retried_once(monkeypatch, quota, delay, waits):
    slept, sent = [], []
    monkeypatch.setattr(agent.time, "sleep", slept.append)
    monkeypatch.setattr(agent.requests, "post", lambda *a, **k: sent.append(1) or quota_error(quota, delay))
    with pytest.raises(agent.UpstreamError, match="quota"):
        agent.call_gemini([], REPO, "m")
    assert slept == waits and len(sent) == 1 + len(waits)


@pytest.mark.parametrize("backup,models", [(None, ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]),
                                           ("", ["gemini-3.5-flash-lite"])])
def test_a_second_model_takes_over_when_the_daily_quota_is_used_up(monkeypatch, backup, models):
    used = []

    def post(url, **kwargs):
        used.append(url.rsplit("/", 1)[1].split(":")[0])
        if len(used) == 1:
            return quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "5s")
        return FakeResponse({"candidates": [{"content": {"parts": [{"text": "Hello"}]}}]})
    monkeypatch.setattr(requests, "post", post)
    if backup is not None:
        monkeypatch.setenv("GEMINI_BACKUP_MODEL", backup)
        with pytest.raises(agent.QuotaError):
            agent.run_turn("hi", REPO)
    else:
        assert agent.run_turn("hi", REPO)["reply"] == "Hello"
    assert used == models
