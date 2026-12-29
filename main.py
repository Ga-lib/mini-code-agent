"""CodePilot web API."""
import logging
import os
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import demo
from agent import DEFAULT_MODEL, MAX_MESSAGE, run_turn
from github_client import MAX_FILE_BYTES, AgentError, QuotaError, allowed_repos, apply_edits, issue_link
from security import client_id, require_password

logging.basicConfig(level=logging.INFO)

STATIC = Path(__file__).parent / "static"
MAX_BODY_BYTES = 1_500_000
DEMO_ROUNDS = 6
SECRETS = ("APP_PASSWORD", "GEMINI_API_KEY", "GITHUB_TOKEN")
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000",
    "Cache-Control": "no-store",
}

app = FastAPI(title="CodePilot", version="1.1.0", docs_url=None, redoc_url=None, openapi_url=None)


class Turn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    repo: str = Field(min_length=3, max_length=200)
    history: list[dict] = Field(default_factory=list, max_length=20)


class DemoTurn(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[dict] = Field(default_factory=list, max_length=8)


class ApprovedFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=MAX_FILE_BYTES)
    sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")


class Approval(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    files: list[ApprovedFile] = Field(min_length=1, max_length=20)
    message: str = Field(default="", max_length=500)
    mode: Literal["pull_request", "commit"] = "pull_request"
    issue: int | None = Field(default=None, ge=1, le=999_999_999)


@app.middleware("http")
async def guard(request: Request, call_next):
    size = request.headers.get("content-length", "0")
    if request.method == "POST" and ("content-length" not in request.headers or not size.isdigit()
                                     or int(size) > MAX_BODY_BYTES):
        response = JSONResponse({"detail": "The request is too large."}, 413)
    else:
        response = await call_next(request)
    response.headers.update(HEADERS)
    return response


@app.exception_handler(AgentError)
async def agent_error(_request, exc: AgentError):
    return JSONResponse({"detail": str(exc)}, exc.status)


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    return {"status": "ok", "service": "codepilot", "version": app.version,
            "configured": all(os.getenv(name) for name in SECRETS)}


@app.get("/api/config", dependencies=[Depends(require_password)])
def config():
    return {"repos": allowed_repos(), "model": os.getenv("GEMINI_MODEL", DEFAULT_MODEL),
            "missing": [name for name in SECRETS if not os.getenv(name)]}


@app.post("/api/chat", dependencies=[Depends(require_password)])
def chat(body: Turn):
    link = issue_link(body.message)
    # An issue link names its own repository. It must still be in ALLOWED_REPOS.
    return run_turn(body.message, link[0] if link else body.repo, body.history)


@app.post("/api/apply", dependencies=[Depends(require_password)])
def apply(body: Approval):
    return apply_edits(body.repo, [f.model_dump() for f in body.files], body.message, body.mode, body.issue)


def demo_repo():
    """The public repository that visitors may ask about, or None while the demo is off."""
    repo = os.getenv("DEMO_REPO", "").strip()
    return repo if repo in allowed_repos() and demo.demo_limit() else None


@app.get("/api/demo")
def demo_info():
    return {"repo": demo_repo()}


@app.post("/api/demo/chat")
def demo_chat(body: DemoTurn, request: Request):
    """Ask without a password. There is no demo route that saves, so nothing can reach GitHub."""
    repo = demo_repo()
    if not repo:
        raise HTTPException(404, "The demo is not available.")
    link = issue_link(body.message)
    if link and link[0].lower() != repo.lower():
        raise HTTPException(400, f"The demo can only read issues of {repo}.")
    if problem := demo.counter.refuse(client_id(request)):
        raise HTTPException(429, problem)
    try:
        return run_turn(body.message, repo, body.history, DEMO_ROUNDS)
    except QuotaError:
        return demo.saved_example()


@app.api_route("/", methods=["GET", "HEAD"])
def home():
    return FileResponse(STATIC / "index.html")


@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
def favicon():
    return FileResponse(STATIC / "icon.svg")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
