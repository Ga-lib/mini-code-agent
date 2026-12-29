# CodePilot

[![CodePilot checks](https://github.com/Ga-lib/mini-code-agent/actions/workflows/checks.yml/badge.svg)](https://github.com/Ga-lib/mini-code-agent/actions/workflows/checks.yml)

A small coding agent for GitHub repositories. It reads the code, proposes edits as a diff, and saves nothing until a person approves.

**Live:** <https://codepilot-se23.onrender.com> (press **Try the demo**, no password needed; the first load can take a minute)

![CodePilot showing a conversation next to a two-file diff](docs/screenshot.png)

## How it works

1. You sign in with the app password and describe a task.
2. Gemini uses five tools: `list_files`, `find_files`, `read_file`, `replace_text` and `write_file`. The last two only create proposals.
3. You see the complete diff and choose which files to keep.
4. The approved files are saved as **one commit**, either in a new pull request (default) or on the default branch.

| File | Purpose |
| --- | --- |
| `agent.py` | The Gemini tool loop and proposals. CI keeps it under 400 lines. |
| `github_client.py` | GitHub REST calls, repository allowlist, path rules, atomic commits |
| `security.py` | Password check and failed-attempt limit |
| `demo.py` | Daily limits for the public demo |
| `main.py` | FastAPI routes, response headers, request size limit |
| `static/` | Interface in plain HTML, CSS and JavaScript |

## Fix a GitHub issue

Paste an issue link from an allowed repository, for example `https://github.com/owner/repo/issues/12`. You can add a short note after the link. CodePilot reads the title, description and first comments, finds the files and proposes a diff. After you approve it, it opens a pull request that says `Closes #12`. An issue fix is never committed straight to the default branch.

![An issue link on the left and the proposed fix with a test on the right](docs/issue-fix.png)

The screenshot is a real run on the live demo, for [issue #2](https://github.com/Ga-lib/mini-code-agent/issues/2). With the proposed change applied, the full test suite passed.

That issue became [pull request #3](https://github.com/Ga-lib/mini-code-agent/pull/3), opened from the live app.

**Result on 5 small issues: 5 of 5 fixes were correct** (29 December 2026, default model, live app). The issues are in [codepilot-testbed](https://github.com/Ga-lib/codepilot-testbed/issues). Each fix was checked with a script written before the run, which failed on the original code. Each issue got one try, except issue 5, which was sent again after a temporary Gemini error (503). These are one-function bugs with clear descriptions, so expect a lower rate on real, larger issues.

Anyone can write an issue, so its text is treated as untrusted:

- It is passed to the model as marked data, with an instruction not to follow orders in it.
- It gives no new powers. The tools stay the same: no shell, no other repository, no `.env` files, no GitHub Actions edits, and nothing is saved without approval.
- You can read the issue text next to the diff, and changes to build or deploy files carry a warning.

The model can still be fooled into a bad edit, so read the diff. [A test](tests/test_issues.py) covers an issue that tries to give orders.

## Safety rules

- The model has no shell, no network access and no way to write to GitHub.
- Each request is tied to one repository, which must be in `ALLOWED_REPOS`.
- A save is refused if the file changed on GitHub after the diff was made. Branches are never force-pushed.
- Files that usually hold credentials (`.env`, `*.pem`, `id_rsa` and similar) are never opened or sent to Gemini.
- GitHub Actions files can be read but not edited.
- Eight wrong passwords from one address block it for five minutes.
- API keys are sent in headers, so they cannot appear in error messages or logged URLs.

Text inside a repository can still try to mislead the model. Read every diff before you approve it.

## Public demo

Visitors can try CodePilot without a password. They ask about one public repository, or paste one of its issue links, and see the proposed diff. The demo has no route that saves, so nothing they do can reach GitHub.

To protect the free Gemini quota, each visitor gets 6 requests a day and everyone together gets `DEMO_DAILY_LIMIT`. The counts are kept in memory, so they start again when the server restarts or wakes up. When the quota is used up anyway, visitors see a saved example that is marked as one.

## Settings

| Variable | Required | Notes |
| --- | --- | --- |
| `APP_PASSWORD` | yes | Long and unique. Without it the API stays locked. |
| `GEMINI_API_KEY` | yes | From Google AI Studio. Keep billing off to stay on the free tier. |
| `GITHUB_TOKEN` | yes | Fine-grained token for the allowed repositories only: **Contents** read/write, **Pull requests** read/write and **Issues** read |
| `ALLOWED_REPOS` | yes | Comma-separated `owner/repository` names |
| `DEMO_REPO` | no | The repository for the demo. It must be public and in `ALLOWED_REPOS`. |
| `DEMO_DAILY_LIMIT` | no | Demo requests per day for everyone. Default `0`, which turns the demo off. |
| `GEMINI_MODEL` | no | Default `gemini-3.5-flash-lite` |
| `GEMINI_BACKUP_MODEL` | no | Default `gemini-3.1-flash-lite`. Used when the free quota of the first model is used up. |
| `GEMINI_THINKING_LEVEL` | no | Default `low`. Set it to an empty value for models without thinking levels. |

## Deploy on Render (free)

`render.yaml` describes a free Docker web service. In Render choose **New → Blueprint**, select this repository, and enter the three secrets when asked. Later deploys wait for the GitHub checks to pass.

A free service sleeps after 15 minutes without traffic, so the first request can take about a minute. `GET /health` shows `"configured": true` once the three secrets are set.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install python-dotenv          # needed for --env-file
cp .env.example .env               # then fill in your values
uvicorn main:app --env-file .env --reload
```

## Tests

```bash
ruff check . && pytest --cov=.
```

Tests use fake Gemini and GitHub servers, so they need no keys. CI also audits dependencies, builds the Docker image, and checks that the container runs as a non-root user and stays locked without a password.

## Limits

- Text files up to 120 KB.
- Files cannot be deleted or renamed.
- Free Gemini quota is limited, and Google may use free-tier content to improve its products. Do not use it with confidential code.

## License

[MIT](LICENSE)
