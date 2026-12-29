import pytest
from conftest import REPO
from fastapi.testclient import TestClient

import main
from github_client import ConflictError

client = TestClient(main.app)
AUTH = {"X-App-Password": "test-password"}
FILE = {"path": "README.md", "content": "new", "sha": "a" * 40}


def test_health_is_public_and_reports_setup(monkeypatch):
    assert client.get("/health").json() == {
        "status": "ok", "service": "codepilot", "version": main.app.version, "configured": True}
    monkeypatch.delenv("GEMINI_API_KEY")
    assert client.get("/health").json()["configured"] is False


def test_page_has_strict_headers_and_no_inline_code():
    response = client.get("/")
    assert "CodePilot" in response.text
    assert "script-src 'self'" in response.headers["content-security-policy"]
    assert "<style" not in response.text and "style=" not in response.text and "<script>" not in response.text
    for asset in ("app.js", "styles.css"):
        assert f"/static/{asset}" in response.text
        assert client.get(f"/static/{asset}").status_code == 200


@pytest.mark.parametrize("method,path,body", [
    ("get", "/api/config", None), ("post", "/api/chat", {"message": "hi", "repo": REPO}),
    ("post", "/api/apply", {"repo": REPO, "files": [FILE]})])
def test_api_needs_the_password(monkeypatch, method, path, body):
    send = lambda headers: client.request(method, path, json=body, headers=headers).status_code  # noqa: E731
    assert send({}) == 401
    assert send({"X-App-Password": "wrong"}) == 401
    assert send({"X-App-Password": "pässword".encode()}) == 401
    monkeypatch.delenv("APP_PASSWORD")
    assert send(AUTH) == 503


def test_repeated_wrong_passwords_are_blocked_per_client():
    wrong = {"X-App-Password": "wrong", "CF-Connecting-IP": "203.0.113.1"}
    codes = [client.get("/api/config", headers=wrong).status_code for _ in range(9)]
    assert codes == [401] * 8 + [429]
    assert client.get("/api/config", headers={**AUTH, "CF-Connecting-IP": "203.0.113.1"}).status_code == 429
    assert client.get("/api/config", headers={**AUTH, "CF-Connecting-IP": "203.0.113.2"}).status_code == 200


def test_config_lists_repositories(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN")
    data = client.get("/api/config", headers=AUTH).json()
    assert data["repos"][0] == REPO and data["missing"] == ["GITHUB_TOKEN"]


def test_chat_passes_the_request_to_the_agent(monkeypatch):
    monkeypatch.setattr(main, "run_turn", lambda message, repo, history: {"reply": f"{repo}: {message}"})
    response = client.post("/api/chat", headers=AUTH, json={"message": "inspect", "repo": REPO})
    assert response.json() == {"reply": f"{REPO}: inspect"}


def test_apply_defaults_to_a_pull_request_and_maps_errors(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "apply_edits", lambda *args: seen.append(args) or {"status": "pull_request"})
    body = {"repo": REPO, "files": [FILE], "message": "m"}
    assert client.post("/api/apply", headers=AUTH, json=body).status_code == 200
    assert seen == [(REPO, [FILE], "m", "pull_request", None)]

    def conflict(*args):
        raise ConflictError("Changed")
    monkeypatch.setattr(main, "apply_edits", conflict)
    response = client.post("/api/apply", headers=AUTH, json=body)
    assert (response.status_code, response.json()["detail"]) == (409, "Changed")


@pytest.mark.parametrize("change", [{"files": []}, {"mode": "force"}, {"files": [{**FILE, "sha": "x"}]}])
def test_apply_rejects_bad_input(change):
    body = {"repo": REPO, "files": [FILE], **change}
    assert client.post("/api/apply", headers=AUTH, json=body).status_code == 422


def test_large_and_unsized_bodies_are_refused():
    assert client.post("/api/chat", headers=AUTH, content=b"x" * (main.MAX_BODY_BYTES + 1)).status_code == 413
    assert client.post("/api/chat", headers=AUTH, content=iter([b"x"])).status_code == 413


def test_favicon():
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    assert "image/svg" in response.headers.get("content-type", "")
