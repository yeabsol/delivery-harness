"""Live check of the harness's machine account: repository, issue, commit, push, verify.

Creates one private repository named harness-selftest-<time>. It holds nothing about any client.

    docker compose run --rm --entrypoint python harness scripts/verify_github.py
"""

import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from harness.config import Settings
from harness.forge import ForgeError, GitHubForge
from harness.timeutil import utc_now_iso


def main() -> dict:
    settings = Settings.from_env()
    if not settings.github_owner or not settings.github_token:
        return {"result": "BLOCKED", "reason": "HARNESS_GITHUB_OWNER and HARNESS_GITHUB_TOKEN are not set", "at": utc_now_iso()}
    run_id = "selftest-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    steps = {}
    try:
        forge = GitHubForge(settings.github_owner, settings.github_token)
        repository = forge.create_repository(f"harness-{run_id.lower()}", "Synthetic self-test of the delivery harness")
        steps["repository"] = repository.web_url
        steps["issue"] = issue = forge.create_issue(repository, "Synthetic self-test", f"Opened by the harness in {run_id}.")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            forge.git.init(path, repository.push_url)
            (path / "README.md").write_text("Synthetic repository made by the harness to test its own access.\n")
            steps["commit"] = sha = forge.git.commit(path, "Add a synthetic file", issue=issue, run_id=run_id)
            forge.git.push(path)
        steps["remote has the commit"] = forge.verify_commit(repository, sha)
        result = "PASS" if steps["remote has the commit"] else "FAIL"
        return {"result": result, "account": settings.github_owner, "run_id": run_id, "steps": steps, "at": utc_now_iso()}
    except ForgeError as error:
        return {"result": "FAIL", "error": str(error), "steps": steps, "at": utc_now_iso()}


if __name__ == "__main__":
    report = main()
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["result"] == "PASS" else 1)
