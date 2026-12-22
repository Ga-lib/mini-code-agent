import os
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from agent import run_turn, apply_edit

app = FastAPI(title="CodePilot", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET","POST"],
                   allow_headers=["Content-Type"])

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
def chat(body: Turn):
    try:
        return run_turn(body.message, body.history)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.post("/api/apply")
def apply(body: Approval):
    try:
        result = apply_edit(body.repo, body.path, body.content, body.sha, body.message)
        return {"status":"committed", "commit":result.get("commit",{}).get("html_url")}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.get("/", response_class=HTMLResponse)
def home():
    with open("static/index.html", encoding="utf-8") as f:
        return f.read()
