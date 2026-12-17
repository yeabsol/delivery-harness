"""Product repositories, issues and commits, made by the harness under its own identity.

Two homes for a product:
* GitHubForge: the harness's machine account on GitHub.
* DirectoryForge: a plain Git remote, with issues kept as files. How the sandbox's
  SIMHOURS_GIT_REMOTE is laid out is an open question, so this one takes a base address.

Commits use real UTC time. The scenario's clock must never reach a commit.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx2

from .redact import redact_text

_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,90}")


class ForgeError(Exception):
    def __init__(self, message: str):
        super().__init__(redact_text(message))


@dataclass(frozen=True)
class Repository:
    name: str
    web_url: str
    push_url: str


@dataclass(frozen=True)
class Identity:
    name: str
    email: str


def check_name(name: str) -> str:
    if not _NAME.fullmatch(name) or name.endswith(".git") or ".." in name:
        raise ForgeError(f"unsafe repository name {name!r}")
    return name


class Git:
    """Runs git without prompts, hooks, or the machine's own configuration and credentials."""

    def __init__(self, identity: Identity, username: str | None = None, token: str | None = None):
        self.identity, self._username, self._token = identity, username, token

    def run(self, *args: str, cwd: Path | None = None) -> str:
        with tempfile.TemporaryDirectory() as home:
            env = {"PATH": os.environ.get("PATH", ""), "HOME": home, "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
                   "GIT_AUTHOR_NAME": self.identity.name, "GIT_AUTHOR_EMAIL": self.identity.email,
                   "GIT_COMMITTER_NAME": self.identity.name, "GIT_COMMITTER_EMAIL": self.identity.email}
            if self._token:
                # The token travels in the environment of this one process: not in a URL, argument or file.
                helper = Path(home) / "askpass"
                helper.write_text('#!/bin/sh\ncase "$1" in Username*) echo "$FORGE_USER";; *) echo "$FORGE_TOKEN";; esac\n')
                helper.chmod(stat.S_IRWXU)
                env |= {"GIT_ASKPASS": str(helper), "FORGE_USER": self._username or "", "FORGE_TOKEN": self._token}
            done = subprocess.run(["git", "-c", f"core.hooksPath={os.devnull}", "-c", "credential.helper=", *args],
                                  cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
        if done.returncode:
            raise ForgeError(f"git {args[0]} failed: {done.stderr.strip()[:500]}")
        return done.stdout.strip()

    def init(self, path: Path, push_url: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self.run("init", "-q", "-b", "main", cwd=path)
        self.run("remote", "add", "origin", push_url, cwd=path)
        try:  # a run that was cut off after its first push: go on from that commit, never over it
            self.run("fetch", "-q", "origin", "refs/heads/main", cwd=path)
        except ForgeError:
            return
        self.run("update-ref", "refs/heads/main", "FETCH_HEAD", cwd=path)

    def commit(self, path: Path, message: str, *, issue: str, run_id: str, empty: bool = False) -> str:
        """Commit everything in the folder. Every commit names its issue and the run that made it."""
        for label, value in (("issue", issue), ("run", run_id)):
            if not value.strip() or "\n" in value:
                raise ForgeError(f"a commit needs a one-line {label} identifier")
        self.run("add", "--all", cwd=path)
        self.run("commit", "-q", *(["--allow-empty"] if empty else []), "-m", message, "-m", f"Issue: {issue}\nRun: {run_id}", cwd=path)
        return self.run("rev-parse", "HEAD", cwd=path)

    def push(self, path: Path, branch: str = "main") -> None:
        self.run("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=path)

    def remote_has(self, push_url: str, sha: str, branch: str = "main") -> bool:
        """Fetch the branch fresh from the remote and look for the commit in it."""
        with tempfile.TemporaryDirectory() as folder:
            self.run("init", "-q", cwd=Path(folder))
            self.run("fetch", "-q", push_url, f"refs/heads/{branch}", cwd=Path(folder))
            return sha in self.run("rev-list", "FETCH_HEAD", cwd=Path(folder)).split()


class GitHubForge:
    def __init__(self, owner: str, token: str, *, api: str = "https://api.github.com",
                 transport: httpx2.BaseTransport | None = None):
        if not owner or not token:
            raise ForgeError("HARNESS_GITHUB_OWNER and HARNESS_GITHUB_TOKEN must both be set")
        self.owner = owner
        self._http = httpx2.Client(base_url=api, timeout=30, transport=transport, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "verified-delivery-harness"})
        # Refuse a token from any other account, such as a person's own.
        user = self._call("GET", "/user")
        if user["login"].lower() != owner.lower():
            raise ForgeError("the GitHub token does not belong to the configured machine account")
        identity = Identity(user["login"], f"{user['id']}+{user['login']}@users.noreply.github.com")
        self.git = Git(identity, user["login"], token)

    def _call(self, method: str, path: str, body: dict | None = None):
        try:
            response = self._http.request(method, path, json=body)
        except httpx2.HTTPError as error:
            raise ForgeError(f"GitHub {method} {path}: {type(error).__name__}") from error
        if response.status_code >= 300:
            raise ForgeError(f"GitHub {method} {path}: HTTP {response.status_code} {response.text[:300]}")
        return response.json()

    def create_repository(self, name: str, description: str, private: bool = True) -> Repository:
        made = self._call("POST", "/user/repos", {
            "name": check_name(name), "description": description, "private": private, "auto_init": False})
        return Repository(made["name"], made["html_url"], made["clone_url"])

    def create_issue(self, repository: Repository, title: str, body: str) -> str:
        made = self._call("POST", f"/repos/{self.owner}/{repository.name}/issues", {"title": title, "body": body})
        return f"#{made['number']}"

    def verify_commit(self, repository: Repository, sha: str) -> bool:
        seen = self._call("GET", f"/repos/{self.owner}/{repository.name}/commits/{sha}")
        return seen["sha"] == sha and self.git.remote_has(repository.push_url, sha)


class DirectoryForge:
    """Bare repositories under one folder, for local tests and as a base for the sandbox remote."""

    def __init__(self, base: Path, identity: Identity = Identity("verified-delivery-harness", "harness@localhost")):
        self.base, self.git = base, Git(identity)

    def create_repository(self, name: str, description: str, private: bool = True) -> Repository:
        path = self.base / f"{check_name(name)}.git"
        if path.exists():
            raise ForgeError(f"repository {name!r} already exists")
        path.mkdir(parents=True)
        self.git.run("init", "-q", "--bare", "-b", "main", cwd=path)
        (path / "description").write_text(description + "\n", encoding="utf-8")
        return Repository(name, str(path), str(path))

    def create_issue(self, repository: Repository, title: str, body: str) -> str:
        """Issues live on their own branch, so they never mix with the product's code."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            self.git.init(path, repository.push_url)
            if self.git.run("ls-remote", "origin", "refs/heads/issues", cwd=path):
                self.git.run("fetch", "-q", "origin", "refs/heads/issues", cwd=path)
                self.git.run("reset", "-q", "--hard", "FETCH_HEAD", cwd=path)
            number = len(list(path.glob("[0-9]*.md"))) + 1
            (path / f"{number:04d}.md").write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
            self.git.commit(path, f"Open issue {number}: {title}", issue=f"#{number}", run_id="issue-tracker")
            self.git.push(path, "issues")
        return f"#{number}"

    def verify_commit(self, repository: Repository, sha: str) -> bool:
        return self.git.remote_has(repository.push_url, sha)
