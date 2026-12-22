"""Permissioned GitHub coding agent. Keep this core below 400 lines."""
import json
import os
import re
from urllib.parse import quote

import requests

GITHUB = "https://api.github.com"
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
MAX_FILE_BYTES = 120_000
MAX_TOOL_ROUNDS = 4

TOOLS = [{
    "functionDeclarations": [
        {"name": "list_files", "description": "List files in a repository directory.",
         "parameters": {"type": "OBJECT", "properties": {
             "repo": {"type": "STRING"}, "path": {"type": "STRING"}},
             "required": ["repo"]}},
        {"name": "read_file", "description": "Read a text file from a repository.",
         "parameters": {"type": "OBJECT", "properties": {
             "repo": {"type": "STRING"}, "path": {"type": "STRING"}},
             "required": ["repo", "path"]}},
        {"name": "propose_edit", "description": "Prepare a complete replacement for an existing text file. This never commits it.",
         "parameters": {"type": "OBJECT", "properties": {
             "repo": {"type": "STRING"}, "path": {"type": "STRING"},
             "content": {"type": "STRING"}, "reason": {"type": "STRING"}},
             "required": ["repo", "path", "content", "reason"]}}
    ]
}]


def allowed_repo(repo):
    allowed = {x.strip().lower() for x in os.getenv("ALLOWED_REPOS", "").split(",") if x.strip()}
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
        raise ValueError("Invalid repository name.")
    if repo.lower() not in allowed:
        raise ValueError("Repository is not in ALLOWED_REPOS.")
    return repo


def safe_path(path):
    path = (path or "").strip().strip("/")
    if not path or any(p in ("..", ".") for p in path.split("/")) or "\\" in path:
        raise ValueError("Invalid repository path.")
    return path


def gh_request(method, repo, path="", **kwargs):
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not configured on the server.")
    repo = allowed_repo(repo)
    url = f"{GITHUB}/repos/{repo}/contents"
    if path:
        url += "/" + quote(safe_path(path), safe="/")
    response = requests.request(method, url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }, timeout=20, **kwargs)
    if response.status_code >= 400:
        raise RuntimeError(f"GitHub API {response.status_code}: {response.text[:500]}")
    return response.json() if response.content else {}


def list_files(repo, path=""):
    repo = allowed_repo(repo)
    url = f"{GITHUB}/repos/{repo}/contents"
    if path:
        url += "/" + quote(safe_path(path), safe="/")
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not configured.")
    r = requests.get(url, headers={"Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json"}, timeout=20)
    if r.status_code == 404:
        return {"items": [], "message": "Directory not found or empty."}
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):
        data = [data]
    return {"items": [{"name": x["name"], "path": x["path"], "type": x["type"]}
                      for x in data[:100]]}


def read_file(repo, path):
    item = gh_request("GET", repo, path)
    if item.get("type") != "file":
        raise ValueError("Path is not a file.")
    import base64
    content = base64.b64decode(item["content"]).decode("utf-8", errors="replace")
    if len(content.encode()) > MAX_FILE_BYTES:
        raise ValueError("File is too large to read safely.")
    return {"path": item["path"], "content": content, "sha": item["sha"]}


def propose_edit(repo, path, content, reason):
    current = read_file(repo, path)
    if len(content.encode()) > MAX_FILE_BYTES:
        raise ValueError("Proposed file exceeds size limit.")
    return {"proposal": {"repo": allowed_repo(repo), "path": current["path"],
        "content": content, "sha": current["sha"], "reason": reason,
        "before": current["content"][:12000], "after": content[:12000]}}


def apply_edit(repo, path, content, sha, message):
    if len(content.encode()) > MAX_FILE_BYTES:
        raise ValueError("File exceeds size limit.")
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        raise ValueError("Invalid GitHub file version. Request a fresh proposal.")
    return gh_request("PUT", repo, path, json={"message": message[:120],
        "content": __import__("base64").b64encode(content.encode()).decode(),
        "sha": sha})


def execute_tool(name, args):
    if name == "list_files":
        return list_files(args["repo"], args.get("path", ""))
    if name == "read_file":
        return read_file(args["repo"], args["path"])
    if name == "propose_edit":
        return propose_edit(args["repo"], args["path"], args["content"], args["reason"])
    raise ValueError("Tool not permitted.")


def clean_history(history):
    """Keep only complete plain-text turns; never replay orphaned tool-call messages."""
    cleaned = []
    for item in (history or [])[-12:]:
        if not isinstance(item, dict) or item.get("role") not in ("user", "model"):
            continue
        parts = [{"text": p["text"][:4000]} for p in item.get("parts", [])
                 if isinstance(p, dict) and isinstance(p.get("text"), str)]
        if parts:
            cleaned.append({"role": item["role"], "parts": parts})
    return cleaned[-6:]


def run_turn(message, history=None):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in your hosting provider's secret settings.")
    system = ("You are CodePilot, a careful GitHub coding assistant. Use tools to inspect before "
        "proposing edits. Never claim a change was committed. propose_edit only creates a reviewable "
        "proposal; a human must approve it with /apply. Never request secrets. Work only in ALLOWED_REPOS. "
        "Keep changes small and explain trade-offs. Do not invent file contents.")
    contents = clean_history(history) + [{"role": "user", "parts": [{"text": message[:8000]}]}]
    pending = []
    for _ in range(MAX_TOOL_ROUNDS):
        payload = {"system_instruction": {"parts": [{"text": system}]},
            "contents": contents, "tools": TOOLS,
            "tool_config": {"function_calling_config": {"mode": "AUTO"}}}
        r = requests.post(GEMINI_URL, params={"key": key}, json=payload, timeout=60)
        r.raise_for_status()
        candidate = r.json()["candidates"][0]["content"]
        contents.append(candidate)
        calls = [p["functionCall"] for p in candidate.get("parts", []) if "functionCall" in p]
        if not calls:
            answer = " ".join(p.get("text", "") for p in candidate.get("parts", []))
            return {"reply": answer or "No text response returned.", "proposals": pending,
                    "history": clean_history(contents)}
        results = []
        for call in calls:
            try:
                result = execute_tool(call["name"], call.get("args", {}))
                if "proposal" in result:
                    pending.append(result["proposal"])
                    result = {"proposal_created": True, "path": result["proposal"]["path"],
                              "message": "Review and explicitly apply this proposal."}
            except Exception as exc:
                result = {"error": str(exc)}
            results.append({"functionResponse": {"name": call["name"], "response": result}})
        contents.append({"role": "user", "parts": results})
    return {"reply": "I reached the tool-call limit. Please narrow the task.", "proposals": pending,
            "history": clean_history(contents)}
