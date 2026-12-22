# CodePilot — GitHub-native coding agent

A small, permissioned coding agent that works against GitHub repositories through the GitHub REST API. It runs remotely; no local checkout or terminal is required.

## Design
- FastAPI service with a compact agent core (`agent.py`, kept under 400 lines).
- Gemini API for planning and tool selection. The API key is optional until configured; use a provider account's genuinely free quota and disable paid billing.
- GitHub App/PAT token is server-side only. Never expose it to browser JavaScript or commit it.
- Tools: list files, read files, propose edits, apply approved edits. No shell execution, arbitrary network access, or automatic destructive changes.
- Repository allowlist and path traversal protection.

## Run remotely
Deploy the API to a free-tier Python host that supports Docker. Set `GEMINI_API_KEY`, `GITHUB_TOKEN`, and `ALLOWED_REPOS` as host secrets. A free service may sleep when idle. The browser UI is served by the API.

## Security
This is a portfolio prototype, not an unrestricted autonomous production agent. Review every proposed diff. Use a fine-grained GitHub token limited to the selected repositories and Contents read/write access. Rotate it if exposed.

## Development
`pytest -q` runs the tests. `python -m app` starts the API locally for maintainers, but end users can use the deployed web URL.

## Status
Initial repository scaffold. Deployment requires your hosting account's secret configuration; no paid service is assumed.