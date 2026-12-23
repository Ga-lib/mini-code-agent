"""Password check with a per-client limit on failed attempts, plus response headers."""
import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request

MAX_FAILURES = 8
WINDOW_SECONDS = 300
MAX_CLIENTS = 5000

_failures = defaultdict(deque)


def client_id(request: Request):
    # Render sits behind Cloudflare, which always sets this header itself.
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")


def _recent(client):
    attempts = _failures.get(client)
    if not attempts:
        return 0
    cutoff = time.monotonic() - WINDOW_SECONDS
    while attempts and attempts[0] < cutoff:
        attempts.popleft()
    if not attempts:
        del _failures[client]
        return 0
    return len(attempts)


def require_password(request: Request, x_app_password: str = Header(default="")):
    expected = os.getenv("APP_PASSWORD")
    if not expected:
        raise HTTPException(503, "APP_PASSWORD is not configured on the server.")
    client = client_id(request)
    if _recent(client) >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes.")
    if not hmac.compare_digest(x_app_password.encode(), expected.encode()):
        if len(_failures) >= MAX_CLIENTS:
            _failures.clear()
        _failures[client].append(time.monotonic())
        raise HTTPException(401, "Wrong app password.")
    _failures.pop(client, None)
