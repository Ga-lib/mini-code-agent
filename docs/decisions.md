# Decisions

## 2026-12-29: fix a GitHub issue

- An issue is started by pasting its link into the normal message box. No new route or screen.
- The link picks the repository, which must be in `ALLOWED_REPOS`. The demo accepts `DEMO_REPO` only.
- Issue text is sent for one turn only, as JSON between random markers. The chat history keeps the link, not the text.
- The real protection is in code, not in the prompt: the model's tools did not change.
- Issue fixes can be saved as a pull request only. The description starts with `Closes #N`.
- Changes to build and deploy files are warned about, not blocked, because some real fixes need them.
- The model gets the file list with the issue. The first live try used all 6 demo rounds on searching for files.
- The 5 test issues live in a separate repository, `codepilot-testbed`, which is in `ALLOWED_REPOS` but not in the demo.
- Issue requests use the same demo counters as other requests.
