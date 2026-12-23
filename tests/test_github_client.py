import base64

import pytest
import requests
from conftest import REPO, FakeResponse

import github_client as github
from github_client import AgentError, ConflictError, SetupError, UpstreamError

SHA = "a" * 40


class FakeGitHub:
    """Answers the Git calls apply_edits makes and records every write."""

    def __init__(self, fail_on=None):
        self.writes, self.fail_on = [], fail_on
        self.tree = [{"path": "app.py", "type": "blob", "sha": SHA, "mode": "100755"},
                     {"path": "link", "type": "blob", "sha": "b" * 40, "mode": "120000"}]

    def __call__(self, method, url, headers=None, timeout=None, json=None, params=None):
        path = url.removeprefix(f"{github.API}/repos/{REPO}")
        if method != "GET":
            self.writes.append((method, path, json))
        if self.fail_on == (method, path):
            return FakeResponse({}, 422)
        answers = {
            ("GET", ""): {"default_branch": "main"},
            ("GET", "/git/ref/heads/main"): {"object": {"sha": "head"}},
            ("GET", "/git/trees/head"): {"tree": self.tree},
            ("GET", "/git/commits/head"): {"tree": {"sha": "root"}},
            ("POST", "/git/trees"): {"sha": "newtree"},
            ("POST", "/git/commits"): {"sha": "newcommit", "html_url": "https://github.com/commit"},
            ("POST", "/pulls"): {"html_url": "https://github.com/pull/1"},
        }
        return FakeResponse(answers.get((method, path), {}))


@pytest.fixture
def fake(monkeypatch):
    server = FakeGitHub()
    monkeypatch.setattr(requests, "request", server)
    return server


def edit(path="app.py", content="new\n", sha=SHA):
    return {"path": path, "content": content, "sha": sha}


@pytest.mark.parametrize("path", ["src/main.py", ".github/workflows/x.yml", ".env.example", "docs/key.md"])
def test_check_path_accepts_normal_files(path):
    assert github.check_path(path) == path


@pytest.mark.parametrize("path", ["", "../x", "a/../x", "./x", "a//b", "a\\b", "a\nb", ".git/config", "x" * 501])
def test_check_path_rejects_unsafe_paths(path):
    with pytest.raises(AgentError):
        github.check_path(path)


@pytest.mark.parametrize("path", [".env", "app/.env.local", "id_rsa", "certs/server.pem", ".npmrc"])
def test_check_path_blocks_credential_files(path):
    with pytest.raises(AgentError, match="credentials"):
        github.check_path(path)


def test_workflows_are_read_only():
    with pytest.raises(AgentError, match="Actions"):
        github.check_path(".github/workflows/checks.yml", writing=True)


def test_repo_allowlist_ignores_case_and_blocks_others():
    assert github.check_repo("ga-lib/MINI-code-agent") == REPO
    for repo in ("someone/else", "no-slash", "a/b/c", ""):
        with pytest.raises(AgentError):
            github.check_repo(repo)


def test_pull_request_is_one_commit_and_leaves_main_alone(fake):
    files = [edit(), edit("docs/new.md", "hi", None)]
    result = github.apply_edits(REPO, files, "Improve\n app")
    assert result == {"status": "pull_request", "url": "https://github.com/pull/1"}
    assert [w[:2] for w in fake.writes] == [
        ("POST", "/git/trees"), ("POST", "/git/commits"), ("POST", "/git/refs"), ("POST", "/pulls")]
    tree = fake.writes[0][2]
    assert tree["base_tree"] == "root"
    assert [(e["path"], e["mode"]) for e in tree["tree"]] == [("app.py", "100755"), ("docs/new.md", "100644")]
    assert fake.writes[1][2]["message"] == "Improve app"


def test_direct_commit_never_forces(fake):
    assert github.apply_edits(REPO, [edit()], "x", "commit")["status"] == "committed"
    assert fake.writes[-1] == ("PATCH", "/git/refs/heads/main", {"sha": "newcommit", "force": False})


@pytest.mark.parametrize("file", [edit(sha="c" * 40), edit(sha=None), edit("gone.py")])
def test_stale_proposals_are_refused_before_any_write(fake, file):
    with pytest.raises(ConflictError):
        github.apply_edits(REPO, [file], "x")
    assert fake.writes == []


@pytest.mark.parametrize("files", [
    [], [edit(), edit()], [edit("link", sha="b" * 40)], [edit(content="x" * 120_001)],
    [edit(".github/workflows/a.yml")]])
def test_invalid_edits_are_refused_before_any_write(fake, files):
    with pytest.raises(AgentError):
        github.apply_edits(REPO, files, "x")
    assert fake.writes == []


def test_unused_branch_is_removed_when_the_pull_request_fails(fake):
    fake.fail_on = ("POST", "/pulls")
    with pytest.raises(ConflictError):
        github.apply_edits(REPO, [edit()], "x")
    assert fake.writes[-1][0] == "DELETE"
    assert fake.writes[-1][1].startswith("/git/refs/heads/codepilot/")


@pytest.mark.parametrize("status,error", [
    (401, SetupError), (403, UpstreamError), (404, AgentError), (409, ConflictError), (500, UpstreamError)])
def test_github_errors_are_mapped(monkeypatch, status, error):
    monkeypatch.setattr(requests, "request", lambda *a, **k: FakeResponse({"message": "raw detail"}, status))
    with pytest.raises(error) as caught:
        github.list_files(REPO)
    assert "raw detail" not in str(caught.value)


def test_writes_need_a_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN")
    with pytest.raises(SetupError):
        github.request("POST", "/x")


def test_network_errors_do_not_leak_details(monkeypatch):
    def broken(*args, **kwargs):
        raise requests.ConnectionError("test-github-token")
    monkeypatch.setattr(requests, "request", broken)
    with pytest.raises(UpstreamError) as caught:
        github.list_files(REPO)
    assert "test-github-token" not in str(caught.value)


def file_item(data, **extra):
    return {"type": "file", "path": "a", "sha": SHA, "size": len(data),
            "content": base64.b64encode(data).decode(), **extra}


def test_read_file_decodes_text(monkeypatch):
    monkeypatch.setattr(github, "request", lambda *a, **k: file_item("hé\r\n".encode()))
    assert github.read_file(REPO, "a")["content"] == "hé\r\n"


@pytest.mark.parametrize("item", [
    file_item(b"\xff\xfe\x00"), file_item(b"", size=200_000), [{"type": "file"}], {"type": "submodule"}])
def test_read_file_refuses_what_it_cannot_edit(monkeypatch, item):
    monkeypatch.setattr(github, "request", lambda *a, **k: item)
    with pytest.raises(AgentError):
        github.read_file(REPO, "a")


def test_listing_reports_truncation(monkeypatch):
    many = [{"path": f"f{i}.py", "type": "blob"} for i in range(400)]
    monkeypatch.setattr(github, "request", lambda *a, **k: many)
    assert github.list_files(REPO)["truncated"] is True
    monkeypatch.setattr(github, "request", lambda *a, **k: {"tree": many})
    assert github.find_files(REPO, "F1.PY")["paths"] == ["f1.py"]
    assert github.find_files(REPO, "")["truncated"] is True
