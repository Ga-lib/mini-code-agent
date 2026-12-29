# Plan: fix a GitHub issue

A signed-in user pastes an issue link. CodePilot reads the issue, proposes a diff,
and opens a pull request that links the issue once the user approves.

## Steps

1. `github_client.py`: parse issue links and read title, body and comments, for `ALLOWED_REPOS` only.
2. `agent.py`: a message that is an issue link becomes an issue task. The model finds the files and proposes a diff.
3. Approval: the pull request body says `Closes #<number>`. Issue fixes can only be saved as a pull request.
4. Treat issue text as untrusted: mark it off as data, show it to the reviewer, and test an issue that gives orders.
5. Demo: issue links work for the demo repository only and count against the same daily limits.
6. Run 5 small issues from a test repository and count the correct fixes.
7. README: screenshot and the result.

## Safety rules that stay

- No shell for the model, and no tool that reaches any other repository.
- Nothing is saved without approval.
- `agent.py` stays under 400 lines. Test coverage stays at 85% or more.

## Done when

- `ruff check .`, `pytest --cov=. --cov-fail-under=85` and CI pass.
- The change is pushed and deployed.
- One issue has become a pull request on the live app.
