"""CodePilot web API."""
import logging
import os
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import DEFAULT_MODEL, MAX_MESSAGE, run_turn
from github_client import MAX_FILE_BYTES, AgentError, allowed_repos, apply_edits
from security import require_password

logging.basicConfig(level=logging.INFO)

STATIC = Path(__file__).parent / "static"
MAX_BODY_BYTES = 1_500_000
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

app = FastAPI(title="CodePilot", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)


class Turn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    repo: str = Field(min_length=3, max_length=200)
    history: list[dict] = Field(default_factory=list, max_length=20)


class ApprovedFile(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = Field(max_length=MAX_FILE_BYTES)
    sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")


class Approval(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    files: list[ApprovedFile] = Field(min_length=1, max_length=20)
    message: str = Field(default="", max_length=500)
    mode: Literal["pull_request", "commit"] = "pull_request"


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
    return run_turn(body.message, body.repo, body.history)


@app.post("/api/apply", dependencies=[Depends(require_password)])
def apply(body: Approval):
    return apply_edits(body.repo, [f.model_dump() for f in body.files], body.message, body.mode)


@app.api_route("/", methods=["GET", "HEAD"])
def home():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
