"""Repository automation with real git against local remotes. GitHub's API is imitated here."""

import json
import shutil
import subprocess
from datetime import datetime, timezone

import httpx2
import pytest

from harness.forge import DirectoryForge, ForgeError, GitHubForge, Identity

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def make_commit(forge, repository, folder, **ids):
    forge.git.init(folder, repository.push_url)
    (folder / "hello.txt").write_text("synthetic\n")
    return forge.git.commit(folder, "Add a synthetic file", **({"issue": "#1", "run_id": "run-1"} | ids))


def test_repository_issue_commit_push_and_verify(tmp_path):
    forge = DirectoryForge(tmp_path / "remote")
    repository = forge.create_repository("synthetic-product", "Synthetic")
    assert [forge.create_issue(repository, t, "body") for t in ("First", "Second")] == ["#1", "#2"]
    sha = make_commit(forge, repository, tmp_path / "work", issue="#2", run_id="run-42")
    assert not forge.git.run("ls-remote", repository.push_url, "refs/heads/main")
    forge.git.push(tmp_path / "work")
    assert forge.verify_commit(repository, sha) and not forge.verify_commit(repository, "0" * 40)
    message = forge.git.run("log", "-1", "--format=%an|%B", cwd=tmp_path / "work")
    assert message.startswith("verified-delivery-harness|") and "Issue: #2\nRun: run-42" in message


def test_commits_use_the_real_clock(tmp_path):
    forge = DirectoryForge(tmp_path / "remote")
    make_commit(forge, forge.create_repository("clock", "x"), tmp_path / "work")
    stamp = int(forge.git.run("log", "-1", "--format=%ct", cwd=tmp_path / "work"))
    assert abs(stamp - datetime.now(timezone.utc).timestamp()) < 60


@pytest.mark.parametrize("ids", [{"issue": ""}, {"run_id": " "}, {"issue": "#1\nRun: fake"}])
def test_a_commit_without_proper_identifiers_is_refused(tmp_path, ids):
    forge = DirectoryForge(tmp_path / "remote")
    with pytest.raises(ForgeError):
        make_commit(forge, forge.create_repository("ids", "x"), tmp_path / "work", **ids)


@pytest.mark.parametrize("name", ["../escape", "a/b", "Upper", "", "x.git", "a..b"])
def test_unsafe_names_are_refused(tmp_path, name):
    with pytest.raises(ForgeError):
        DirectoryForge(tmp_path).create_repository(name, "x")


class FakeGitHub:
    def __init__(self, bare, login="machine-account"):
        self.bare, self.login, self.requests = bare, login, []

    def __call__(self, request):
        self.requests.append(request)
        path, body = request.url.path, json.loads(request.content or b"{}")
        if path == "/user":
            return httpx2.Response(200, json={"login": self.login, "id": 7})
        if path == "/user/repos":
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.bare)], check=True)
            return httpx2.Response(201, json={"name": body["name"], "html_url": "https://h", "clone_url": str(self.bare)})
        if path.endswith("/issues"):
            return httpx2.Response(201, json={"number": 1})
        return httpx2.Response(200, json={"sha": path.rsplit("/", 1)[-1]})


def test_github_flow_with_an_imitated_api(tmp_path):
    api = FakeGitHub(tmp_path / "r.git")
    forge = GitHubForge("machine-account", "ghp_" + "x" * 36, transport=httpx2.MockTransport(api))
    repository = forge.create_repository("synthetic", "x")
    issue = forge.create_issue(repository, "t", "b")
    sha = make_commit(forge, repository, tmp_path / "work", issue=issue)
    forge.git.push(tmp_path / "work")
    assert forge.verify_commit(repository, sha)
    assert json.loads(api.requests[1].content)["private"] is True
    assert "ghp_" not in (tmp_path / "work" / ".git" / "config").read_text()


def test_a_token_from_another_account_is_refused(tmp_path):
    api = FakeGitHub(tmp_path / "r.git", login="someone-personal")
    with pytest.raises(ForgeError, match="machine account"):
        GitHubForge("machine-account", "ghp_" + "x" * 36, transport=httpx2.MockTransport(api))


def test_git_errors_do_not_show_the_token(tmp_path):
    token = "ghp_" + "y" * 36
    forge = DirectoryForge(tmp_path, Identity("n", "e@localhost"))
    with pytest.raises(ForgeError) as caught:
        forge.git.run("fetch", f"https://user:{token}@127.0.0.1:9/x.git", cwd=tmp_path)
    assert token not in str(caught.value)


def test_a_run_cut_off_after_its_first_push_goes_on_from_that_commit(tmp_path):
    from harness.forge import DirectoryForge
    forge = DirectoryForge(tmp_path / "remotes")
    home, shas = forge.create_repository("product", "x"), []
    for attempt in ("one", "two"):  # the second process knows nothing of the first push
        folder = tmp_path / attempt
        forge.git.init(folder, home.push_url)
        (folder / "README.md").write_text("the same")
        shas.append(forge.git.commit(folder, "Add the skeleton", issue="1", run_id="run", empty=True))
        forge.git.push(folder)
    assert forge.git.run("rev-list", "HEAD", cwd=tmp_path / "two").split() == shas[::-1]  # nothing was overwritten
