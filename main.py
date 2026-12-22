import hmac
import os
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from agent import run_turn, apply_edit

app = FastAPI(title="CodePilot", version="0.2.0")


def require_password(value):
    expected = os.getenv("APP_PASSWORD")
    if not expected:
        raise HTTPException(503, "APP_PASSWORD is not configured on the server.")
    if not value or not hmac.compare_digest(value, expected):
        raise HTTPException(401, "Invalid app password.")


class Turn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    history: list = Field(default_factory=list, max_length=12)


class Approval(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=120000)
    sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    message: str = Field(default="Apply approved CodePilot edit", max_length=120)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
def health():
    return {"status": "ok", "service": "codepilot", "version": app.version}


@app.post("/api/chat")
def chat(body: Turn, x_app_password: str = Header(default="")):
    require_password(x_app_password)
    try:
        return run_turn(body.message, body.history)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:500])


@app.post("/api/apply")
def apply(body: Approval, x_app_password: str = Header(default="")):
    require_password(x_app_password)
    try:
        result = apply_edit(body.repo, body.path, body.content, body.sha, body.message)
        return {"status": "committed", "commit": result.get("commit", {}).get("html_url")}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:500])


@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()
