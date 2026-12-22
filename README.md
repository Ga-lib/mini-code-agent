# CodePilot — GitHub-native coding agent

A small, permissioned coding agent that works against GitHub repositories through the GitHub REST API. It runs remotely; no local checkout or terminal is required.

## Features
- Lists repository files and reads text files.
- Uses Gemini function calling to inspect a task and prepare a proposed file replacement.
- Shows the proposed content for review. A human must click Approve and commit before any write occurs.
- No shell execution, arbitrary network access, automatic deletion, or unreviewed commits.
- agent.py is the compact agent core (under 400 lines).

## Stack
FastAPI, Python, Gemini API, GitHub REST API, Docker, Render free web service.

## Deploy on Render (free prototype)
1. Open Render and create a Web Service from this repository. Select the Docker runtime and Free instance.
2. Set secrets: APP_PASSWORD, GEMINI_API_KEY, GITHUB_TOKEN.
3. Set ALLOWED_REPOS to the comma-separated repositories you want this agent to access.
4. Use a fine-grained GitHub token restricted to only those repositories with Contents read/write permission.
5. Keep Gemini billing disabled; use only the account's free API quota. If the free quota is unavailable or exhausted, requests should fail rather than fall back to paid usage.

The included render.yaml documents the service and required environment variables. Free Render services sleep after 15 minutes idle and cold-start on the next request.

## Security
- Never commit API keys or GitHub tokens.
- Set a strong, unique APP_PASSWORD; the UI sends it in a request header and does not save it.
- Restrict ALLOWED_REPOS and GitHub token scope.
- Review every diff. Treat model-generated edits as untrusted.
- Public repositories can be read without a token, but writes still require your scoped token and explicit approval.

## Tests
pytest -q checks path validation and repository allowlisting. GitHub Actions runs tests on pushes and pull requests.

## Status
Code scaffold pushed. Live use requires hosting secrets and a Render deployment. No live URL is claimed until verified.