"""Small GitHub REST client with an allowlist, path rules and safe error messages."""
import base64
import logging
import os
import re
import secrets
from urllib.parse import quote

import requests

logger = logging.getLogger("codepilot.github")

API = "https://api.github.com"
MAX_FILE_BYTES = 120_000
MAX_LISTED = 300
TIMEOUT = 20
# Issue text is written by anyone on GitHub, so only a limited amount is read.
MAX_ISSUE_BODY = 6000
MAX_COMMENT = 1500
MAX_COMMENTS = 20
MAX_COMMENTS_TOTAL = 6000
ISSUE_LINK = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/([0-9]{1,9})/?(?:[?#]\S*)?(?:\s+(.*))?", re.S)

# Files that usually hold credentials. They are never sent to the model.
SECRET_FILE = re.compile(
    r"(^|/)(\.env(\.(?!example$|sample$|template$)[^/]*)?|\.npmrc|\.pypirc|\.netrc|id_(rsa|dsa|ecdsa|ed25519)"
    r"|[^/]+\.(pem|key|p12|pfx|keystore))$", re.I)
# Paths that run code with repository privileges. The agent may read but not change them.
READ_ONLY = re.compile(r"^\.github/(workflows|actions)/", re.I)


class AgentError(Exception):
    """An error whose message is safe to show to the user."""

    status = 400


class UpstreamError(AgentError):
    status = 502


class QuotaError(UpstreamError):
    """The free Gemini quota of one model is used up."""


class SetupError(AgentError):
    status = 503


class ConflictError(AgentError):
    status = 409


def allowed_repos():
    return [r.strip() for r in os.getenv("ALLOWED_REPOS", "").split(",") if r.strip()]


def check_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""):
        raise AgentError("Invalid repository name. Use owner/repository.")
    for allowed in allowed_repos():
        if allowed.lower() == repo.lower():
            return allowed
    raise AgentError("This repository is not in ALLOWED_REPOS.")


def check_path(path, writing=False):
    path = (path or "").strip().strip("/")
    parts = path.split("/")
    if (not path or len(path) > 500 or "\\" in path or re.search(r"[\x00-\x1f\x7f]", path)
            or any(p in ("", ".", "..") or p.lower() == ".git" for p in parts)):
        raise AgentError("Invalid repository path.")
    if SECRET_FILE.search(path):
        raise AgentError("This file may contain credentials, so CodePilot will not open it.")
    if writing and READ_ONLY.search(path):
        raise AgentError("CodePilot does not edit GitHub Actions files. Change them yourself.")
    return path


def request(method, path, **kwargs):
    token = os.getenv("GITHUB_TOKEN")
    if not token and method != "GET":
        raise SetupError("GITHUB_TOKEN is not configured on the server, so changes cannot be saved.")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.request(method, API + path, headers=headers, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as exc:
        logger.warning("GitHub request failed: %s", type(exc).__name__)
        raise UpstreamError("Could not reach GitHub. Try again in a moment.") from None
    if response.status_code < 400:
        return response.json() if response.content else {}
    logger.warning("GitHub %s returned %s", method, response.status_code)
    if response.status_code == 401:
        raise SetupError("GitHub rejected the server's GITHUB_TOKEN. It may be expired.")
    if response.status_code in (403, 429):
        raise UpstreamError("GitHub refused the request. Check the token's permissions or wait for the rate limit.")
    if response.status_code == 404:
        raise AgentError("Not found on GitHub, or the token has no access to it.")
    if response.status_code in (409, 422):
        raise ConflictError("GitHub could not apply this change. The file may have changed. Ask for a fresh proposal.")
    raise UpstreamError(f"GitHub returned an error ({response.status_code}).")


def _contents(repo, path):
    return f"/repos/{repo}/contents" + (f"/{quote(path, safe='/')}" if path else "")


def list_files(repo, path=""):
    repo = check_repo(repo)
    path = check_path(path) if path.strip("/ ") else ""
    data = request("GET", _contents(repo, path))
    items = data if isinstance(data, list) else [data]
    return {"items": [{"path": x["path"], "type": x["type"], "size": x.get("size", 0)}
                      for x in items[:MAX_LISTED]], "truncated": len(items) > MAX_LISTED}


def find_files(repo, query):
    repo = check_repo(repo)
    needle = (query or "").strip().lower()
    tree = request("GET", f"/repos/{repo}/git/trees/HEAD", params={"recursive": "1"})
    paths = [x["path"] for x in tree.get("tree", []) if x["type"] == "blob" and needle in x["path"].lower()]
    return {"paths": paths[:MAX_LISTED],
            "truncated": len(paths) > MAX_LISTED or bool(tree.get("truncated"))}


def read_file(repo, path):
    repo, path = check_repo(repo), check_path(path)
    item = request("GET", _contents(repo, path))
    if isinstance(item, list) or item.get("type") != "file":
        raise AgentError("This path is not a file.")
    if item.get("size", 0) > MAX_FILE_BYTES:
        raise AgentError("This file is too large for CodePilot (limit 120 KB).")
    try:
        content = base64.b64decode(item["content"]).decode("utf-8")
    except UnicodeDecodeError:
        raise AgentError("This is a binary file, so CodePilot cannot edit it.") from None
    return {"path": item["path"], "content": content, "sha": item["sha"]}


def issue_link(message):
    """(repo, number, note) when the message starts with an issue link, otherwise None."""
    found = ISSUE_LINK.fullmatch((message or "").strip())
    return (found[1], int(found[2]), (found[3] or "").strip()) if found else None


def _issue(repo, number):
    data = request("GET", f"/repos/{repo}/issues/{int(number)}")
    if "pull_request" in data:
        raise AgentError("This number is a pull request, not an issue.")
    return data


def read_issue(repo, number):
    """Title, body and first comments of one issue in an allowed repository."""
    repo = check_repo(repo)
    data = _issue(repo, number)
    body = data.get("body") or ""
    truncated = len(body) > MAX_ISSUE_BODY or data.get("comments", 0) > MAX_COMMENTS
    comments, room = [], MAX_COMMENTS_TOTAL
    if data.get("comments"):
        for item in request("GET", f"/repos/{repo}/issues/{int(number)}/comments",
                            params={"per_page": MAX_COMMENTS}):
            text = item.get("body") or ""
            kept = text[:min(MAX_COMMENT, room)]
            truncated = truncated or len(kept) < len(text)
            room -= len(kept)
            if kept:
                comments.append({"author": (item.get("user") or {}).get("login", "unknown"),
                                 "role": item.get("author_association", "NONE"), "body": kept})
    return {"repo": repo, "number": int(number), "url": f"https://github.com/{repo}/issues/{int(number)}",
            "title": (data.get("title") or "")[:300], "body": body[:MAX_ISSUE_BODY],
            "comments": comments, "truncated": truncated}


def _tree_entries(repo, head, files):
    """Check each file against the version that was reviewed and build one Git tree."""
    tree = request("GET", f"/repos/{repo}/git/trees/{head}", params={"recursive": "1"})
    current = {x["path"]: x for x in tree.get("tree", [])}
    entries = []
    for file in files:
        path = check_path(file["path"], writing=True)
        if len(file["content"].encode()) > MAX_FILE_BYTES:
            raise AgentError(f"{path} is too large to save (limit 120 KB).")
        existing = current.get(path)
        if (existing or {}).get("sha") != file.get("sha"):
            raise ConflictError(f"{path} changed on GitHub after this proposal was made. Ask for a fresh proposal.")
        mode = existing["mode"] if existing else "100644"
        if mode not in ("100644", "100755"):
            raise AgentError(f"{path} is not a regular file.")
        entries.append({"path": path, "mode": mode, "type": "blob", "content": file["content"]})
    if len({e["path"] for e in entries}) != len(entries):
        raise AgentError("The same file was sent twice.")
    return entries


def apply_edits(repo, files, message, mode="pull_request", issue=None):
    """Save the approved files as one commit, on a new branch with a pull request or directly."""
    repo = check_repo(repo)
    if not files:
        raise AgentError("Choose at least one file.")
    if issue is not None:
        if mode != "pull_request":
            raise AgentError("A fix for an issue can only be saved as a pull request.")
        _issue(repo, issue)
    message = " ".join(message.split())[:120] or f"Update {files[0]['path']}"[:120]
    base = request("GET", f"/repos/{repo}")["default_branch"]
    base_ref = quote(base, safe="/")
    head = request("GET", f"/repos/{repo}/git/ref/heads/{base_ref}")["object"]["sha"]
    entries = _tree_entries(repo, head, files)
    base_tree = request("GET", f"/repos/{repo}/git/commits/{head}")["tree"]["sha"]
    tree = request("POST", f"/repos/{repo}/git/trees", json={"base_tree": base_tree, "tree": entries})
    commit = request("POST", f"/repos/{repo}/git/commits",
                     json={"message": message, "tree": tree["sha"], "parents": [head]})
    if mode == "commit":
        # Without force, GitHub refuses this if the branch moved in the meantime.
        request("PATCH", f"/repos/{repo}/git/refs/heads/{base_ref}", json={"sha": commit["sha"], "force": False})
        return {"status": "committed", "url": commit["html_url"]}

    branch = f"codepilot/{secrets.token_hex(4)}"
    request("POST", f"/repos/{repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    paths = "\n".join(f"- `{e['path']}`" for e in entries)
    link = "" if issue is None else f"Closes #{int(issue)}\n\n"
    try:
        pull = request("POST", f"/repos/{repo}/pulls", json={
            "title": message, "head": branch, "base": base,
            "body": f"{link}Changed files:\n{paths}\n\nReviewed and approved in CodePilot."})
    except AgentError:
        try:
            request("DELETE", f"/repos/{repo}/git/refs/heads/{branch}")
        except AgentError:
            logger.warning("Could not remove the unused branch %s", branch)
        raise
    return {"status": "pull_request", "url": pull["html_url"]}
