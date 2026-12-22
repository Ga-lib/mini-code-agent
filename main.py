import hmac
import os
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from agent import run_turn, apply_edit

app = FastAPI(title="CodePilot", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET","POST"],
                   allow_headers=["Content-Type","X-App-Password"])

def require_password(value):
    expected = os.getenv("APP_PASSWORD")
    if not expected:
        raise HTTPException(503, "APP_PASSWORD is not configured on the server.")
    if not value or not hmac.compare_digest(value, expected):
        raise HTTPException(401, "Invalid app password.")

class Turn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    history: list = Field(default_factory=list)

class Approval(BaseModel):
    repo: str
    path: str
    content: str
    sha: str
    message: str = "Apply approved CodePilot edit"

@app.get("/health")
def health():
    return {"status":"ok", "service":"codepilot"}

@app.post("/api/chat")
def chat(body: Turn, x_app_password: str = Header(default="")):
    require_password(x_app_password)
    try:
        return run_turn(body.message, body.history)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.post("/api/apply")
def apply(body: Approval, x_app_password: str = Header(default="")):
    require_password(x_app_password)
    try:
        result = apply_edit(body.repo, body.path, body.content, body.sha, body.message)
        return {"status":"committed", "commit":result.get("commit",{}).get("html_url")}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()
