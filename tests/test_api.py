from fastapi.testclient import TestClient
import main

client = TestClient(main.app)


def test_health_is_public():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "codepilot"


def test_chat_requires_password(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    response = client.post("/api/chat", json={"message": "hello"})
    assert response.status_code == 401


def test_chat_calls_agent_after_auth(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    monkeypatch.setattr(main, "run_turn", lambda message, history: {
        "reply": "Inspected.", "history": [], "proposals": []})
    response = client.post("/api/chat", headers={"X-App-Password": "secret"},
                           json={"message": "inspect"})
    assert response.status_code == 200
    assert response.json()["reply"] == "Inspected."


def test_apply_requires_password(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    response = client.post("/api/apply", json={
        "repo": "Ga-lib/mini-code-agent", "path": "README.md",
        "content": "new", "sha": "a" * 40})
    assert response.status_code == 401


def test_home_serves_frontend():
    response = client.get("/")
    assert response.status_code == 200
    assert "CodePilot" in response.text
