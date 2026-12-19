"""From an order to a running version: discover, mold, plan, implement, examine, gate, deploy.

Every step leaves its result in the order's folder, so after a restart the work goes on from the last finished step.
Every step that uses a model is one entry in the ledger. Only the gate can release a version.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .apps import AppHost
from .builder import INSTRUCTIONS, LOGIC, AiderBuilder, BuildFailed, problems_in
from .checks import missing_required_states, Bench, Result, impossible, money_tools
from .discovery import Discovery, Findings, answers_text, describe_tools, never_seen, samples_text
from .evidence import _file_name
from .examiner import CheckDoubted, Examiner
from .templates import uncovered
from .forge import DirectoryForge, GitHubForge, Repository
from .gateway import Gateway, takes_key
from .mold import check_approvals, defaults, render
from .models import ModelError
from .redact import redact_text
from .records import amounts_text
from .routing import For, RunStopped, Router
from .store import CredentialStore, Store
from .timeutil import utc_now_iso
from .world import WorldClient

log = logging.getLogger(__name__)
SKELETON = Path(__file__).parent / "skeleton"
MAX_FIXES = 4
DIRECT = "direct"  # a model called by the harness itself, without a coding harness around it
STATES = ["queued", "discovering", "building", "testing", "deploying", "live"]

PLAN = """Split the work on a small product into issues for a programmer. The programmer gets the whole specification with every issue and
writes one file. Use as few issues as sensible: one for a small product, two for a larger one, never more than three. The first issue
must give a complete product for the most common events. Every rule id belongs to exactly one issue. Return only JSON:
{"issues": [{"title": "...", "rules": ["R1"], "done_when": "what can be seen from outside"}]}"""


CHANGE_TASK = """This product is live. Change app/logic.py only as far as this change needs: {change}
Changed, new or removed rules: {rules}. mold/mold.json already holds the new state.
Cases that the live code has open are finished by your code: keep its `once` names, its ctx.remember keys and the fields stored under them,
and treat a stored field that is missing as the old rule. An approval that was requested before is completed with the stored amount."""


class GateRefused(Exception):
    """No version passed the gate, so nothing is released."""

    final = True


class Folder:
    """The private folder of one order. No builder and no app can reach it."""

    def __init__(self, base: Path, order_id: str):
        self.path = base / _file_name(order_id)
        self.path.mkdir(parents=True, exist_ok=True)

    def read(self, name: str) -> Any:
        file = self.path / f"{name}.json"
        return json.loads(file.read_text(encoding="utf-8")) if file.exists() else None

    def write(self, name: str, value: Any) -> Any:
        partial = self.path / f"{name}.partial"
        partial.write_text(redact_text(json.dumps(value, ensure_ascii=False, indent=1)), encoding="utf-8")
        partial.replace(self.path / f"{name}.json")
        return value


class Pipeline:
    """The order processor of the front door."""

    bundled = True  # tests are made from bundles of real records; False keeps the examiner's own records (only for old tests)

    def __init__(self, workdir: Path, store: Store, credentials: CredentialStore, router: Router, gateway: Gateway,
                 host: AppHost, open_forge: Callable[[], GitHubForge | DirectoryForge], builder: AiderBuilder, *,
                 world_options: dict[str, Any] | None = None, local_world: bool = False):
        self.workdir, self.store, self.credentials, self.router = workdir, store, credentials, router
        self.gateway, self.host, self.open_forge, self.builder = gateway, host, open_forge, builder
        self.forge: GitHubForge | DirectoryForge | None = None  # opened at the first order: it calls GitHub
        self.world_options, self.local_world = world_options or {}, local_world
        self.bundled = Pipeline.bundled
        self._one_build = asyncio.Lock()  # the free limits and the laptop do not allow two builds at a time

    def _may_go_on(self, order: dict[str, Any]) -> None:
        if reason := self.store.stopped(order["run_id"]):
            raise RunStopped(f"run {order['run_id']} is stopped: {reason}")

    async def _outside(self, order: dict[str, Any], work: Callable[..., Any], *args) -> Any:
        self._may_go_on(order)
        return await asyncio.to_thread(work, *args)

    # --- the whole way ------------------------------------------------------------------------------
    async def process(self, order_id: str) -> None:
        order = self.store.order(order_id)
        address = json.loads(order["public_json"])["world"].get("mcp_url") or ""
        if order["state"] == "live":
            return
        self._may_go_on(order)
        if not address.startswith(("https://", "http://127.0.0.1:") if self.local_world else "https://"):  # such as in Check contract
            self.store.set_order_state(order_id, "queued", "no_world", "This order has no reachable world; nothing is built.")
        else:
            async with self._one_build:
                await (self._build(order) if order["kind"] == "new_product" else self._change(order))

    async def _build(self, order: dict[str, Any]) -> None:
        order_id = order["order_id"]
        self.forge = self.forge or await asyncio.to_thread(self.open_forge)
        folder = Folder(self.workdir / "orders", order_id)
        client = WorldClient.for_order(self.store, self.credentials, order_id, "factory", **self.world_options)
        self._state(order_id, "discovering", "discover", "Asking the client's people and reading the documents.")
        findings = await self._discover(order, folder, client)
        mold = folder.read("mold")
        if mold is None:
            self._state(order_id, "discovering", "mold", "Writing the specification.")
            async with self._stage(order, "mold", route="mold") as entry:
                mold = folder.write("mold", await self._discovery(order, folder, client, findings, entry).make_mold("1.0.0"))
                entry["note"] = f"{len(mold['rules'])} rules, {len(defaults(mold))} of them defaults"
        self._state(order_id, "building", "plan", f"The specification has {len(mold['rules'])} rules.")
        repository, product = await self._home(order, folder, mold, findings)
        # Checks and code come from the same mold but never meet: different models make them at the same time.
        examined = asyncio.create_task(self._examine(order, folder, mold, findings))
        try:
            self._state(order_id, "building", "implement", "The builder is writing the product.")
            await self._implement(order, folder, mold, product)
            checks = await examined
        finally:
            examined.cancel()
        commit = await self._gate(order, folder, mold, findings, checks, repository, product)
        await self._release(order, folder, mold, commit, repository, product, client)

    async def _change(self, order: dict[str, Any]) -> None:
        """A new version beside the live one, which keeps answering until the new one has passed the gate and is healthy.
        Only the changed rules get new checks; the others keep theirs, and the gate runs all of them."""
        order_id, product_id = order["order_id"], order["product_id"]
        self.forge = self.forge or await asyncio.to_thread(self.open_forge)
        folder = Folder(self.workdir / "orders", order_id)
        client = WorldClient.for_order(self.store, self.credentials, order_id, "factory", **self.world_options)
        base = folder.read("base") or self.store.live_release(product_id)
        if base is None:
            raise GateRefused("there is no live version to change")
        folder.write("base", base)
        before = Folder(self.workdir / "orders", base["order_id"])
        self._state(order_id, "discovering", "change", "Working out what changes.")
        old = before.read("mold")
        findings = Findings(**(folder.read("findings") or before.read("findings")))
        mold = folder.read("mold")
        if mold is None:
            async with self._stage(order, "mold", route="mold") as entry:
                findings.view, findings.tools = await client.call("view"), await client.tools()
                client.reads = await self._reads(client, product_id)
                folder.write("findings", asdict(findings))
                mold = folder.write("mold", await self._discovery(order, folder, client, findings, entry).change_mold(
                    old, _next_version(base["version"])))
                entry["note"] = f"{len(mold['changed_rules'])} rules changed or new, {len(mold['removed_rules'])} removed"
        self._state(order_id, "building", "plan", mold["change"])
        repository, product = await self._change_home(order, folder, before, mold, findings)
        if folder.read("checks") is None:
            stale = {*mold["changed_rules"], *mold["removed_rules"]}
            # An old check can contradict a new limit although its own rule is unchanged. Then its rule gets new checks.
            folder.write("checks", {r: group for r, group in before.read("checks").items()
                                    if r not in stale and not any(impossible(c, mold) for c in group)})
        examined = asyncio.create_task(self._examine(order, folder, mold, findings))
        try:
            self._state(order_id, "building", "implement", "The builder is changing the product; the old version keeps serving.")
            await self._implement(order, folder, mold, product)
            checks = await examined
        finally:
            examined.cancel()
        commit = await self._gate(order, folder, mold, findings, checks, repository, product, base)
        await self._release(order, folder, mold, commit, repository, product, client, base)

    async def _change_home(self, order, folder: Folder, before: Folder, mold, findings) -> tuple[Repository, Path]:
        """The same repository with one more issue and the new mold. The work happens in the change's own copy."""
        product, home = folder.path / "repository", folder.read("home") or folder.write("home", before.read("home"))
        repository = Repository(**home)
        if folder.read("plan") is None:
            texts = {r["id"]: r["text"] for r in mold["rules"]}
            body = "\n".join([f"Mold {mold['version']}, order `{order['order_id']}`, run `{order['run_id']}`.", "", mold["change"], "",
                              *(f"- **{r}** {texts[r]}" for r in mold["changed_rules"]), *(f"- **{r}** is removed" for r in mold["removed_rules"])])
            number = await self._outside(order, self.forge.create_issue, repository, f"Change: {mold['change'][:100]}", body)
            folder.write("plan", [{"number": number, "title": f"Change: {mold['change'][:100]}", "change": True,
                                   "rules": [r["id"] for r in mold["rules"]], "done_when": "the changed rules decide new cases"}])
        if folder.read("scaffold") is None:
            issue = folder.read("plan")[0]["number"]
            shutil.rmtree(product, ignore_errors=True)
            shutil.copytree(before.path / "repository", product)
            self._write_mold(order, product, mold, findings)
            async with self._stage(order, "scaffold", issue=issue) as entry:
                entry["commit"] = await self._commit(order, product, f"Change the mold to {mold['version']}", issue)
            folder.write("scaffold", entry["commit"])
        return repository, product

    def _state(self, order_id: str, state: str, stage: str, note: str) -> None:
        """Move forward. After a restart the order may already be further than the step that is looked at again."""
        now = self.store.order(order_id)["state"]
        if now == "failed":
            self.store.set_order_state(order_id, "queued")
            now = "queued"
        if STATES.index(state) >= STATES.index(now) or (now, state) == ("testing", "building"):
            for step in STATES[STATES.index(now) + 1:STATES.index(state)]:
                self.store.set_order_state(order_id, step, stage, note)
            self.store.set_order_state(order_id, state, stage, note)
        log.info("order %s: %s", order_id, stage)

    @asynccontextmanager
    async def _stage(self, order: dict[str, Any], stage: str, *, harness: str = DIRECT, issue: str | None = None,
                     route: str | None = None):
        """One ledger entry. Its tokens and cost are the sum of its model calls."""
        self._may_go_on(order)
        planned = self.router.candidates(route)[0] if route else "none"
        entry_id = self.store.start_stage(product_id=order["product_id"], order_id=order["order_id"], run_id=order["run_id"],
                                          stage=stage, harness=harness, model=planned, issue=issue)
        entry: dict[str, Any] = {"id": entry_id, "note": "", "commit": None,
                                 "call": For(order["run_id"], order["product_id"], entry_id)}
        started, outcome = time.monotonic(), "failed"
        try:
            yield entry
            outcome = entry.get("outcome", "ok")
        except asyncio.CancelledError:
            outcome = "interrupted"
            raise
        except Exception as error:
            entry["note"] = f"{entry['note']} {type(error).__name__}: {error}".strip()[:500]
            raise
        finally:
            used = self.store.stage_usage(entry_id)
            self.store.finish_stage(
                entry_id, outcome=outcome, duration_ms=round((time.monotonic() - started) * 1000),
                input_tokens=used["input_tokens"], output_tokens=used["output_tokens"], cost_usd=used["cost_usd"],
                commit_sha=entry["commit"], note=entry["note"], model=used["models"])

    # --- discovery ------------------------------------------------------------------------------------
    def _discovery(self, order, folder: Folder, client: WorldClient, findings: Findings, entry) -> Discovery:
        return Discovery(self.store, self.router, client, order, entry["call"], findings,
                         lambda found: folder.write("findings", asdict(found)))

    async def _discover(self, order: dict[str, Any], folder: Folder, client: WorldClient) -> Findings:
        found = Findings(**(folder.read("findings") or {}))
        if found.complete:
            return found
        async with self._stage(order, "discover", route="interview") as entry:
            client.reads = await self._reads(client, order["product_id"])
            discovery = self._discovery(order, folder, client, found, entry)
            await discovery.survey()
            closed = await discovery.find_records()
            await discovery.ask_directly()
            await discovery.interview()
            unknown = await discovery.complete_samples()
            await discovery.reset_practice()
            found.complete = True  # only now: a restart before this point samples what is missing and resets again
            folder.write("findings", asdict(found))
            entry["note"] = (f"{len(self.store.conversation(order['order_id']))} questions, "
                             f"{len(found.samples)} practice calls, {len(found.documents)} documents"
                             + (f"; answers never seen: {', '.join(unknown)}" if unknown else "")
                             + (f"; no real record opened before the interview by: {', '.join(closed)}" if closed else ""))
        return found

    async def _reads(self, client: WorldClient, product_id: str) -> frozenset[str]:
        """Official: "every mutating call takes idempotency_key". So a service without that argument only reads."""
        reads = frozenset(name for name, tool in (await client.tools()).items() if not takes_key(tool))
        file = self.host.releases / product_id / "reads.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(sorted(reads)), encoding="utf-8")
        return reads

    # --- repository and issues --------------------------------------------------------------------------
    async def _home(self, order, folder: Folder, mold, findings: Findings) -> tuple[Repository, Path]:
        """The product's repository with the skeleton and the mold, and one issue for each part of the plan."""
        product = folder.path / "repository"
        home = folder.read("home")
        if home is None:
            name = f"{_slug(order['client_name'])}-{order['product_id'].removeprefix('prd-')}"
            made = await self._outside(order, self.forge.create_repository, name,
                                           f"Built by verified-delivery-harness for {order['client_name']}")
            home = folder.write("home", asdict(made))
        repository = Repository(**home)
        if folder.read("plan") is None:
            folder.write("plan", await self._plan(order, mold))
        issues = folder.read("plan")
        texts = {r["id"]: r["text"] for r in mold["rules"]}
        for issue in issues:
            if "number" not in issue:
                body = "\n".join([f"From mold {mold['version']}, order `{order['order_id']}`, run `{order['run_id']}`.", "",
                                  *(f"- **{r}** {texts[r]}" for r in issue["rules"]), "", f"Done when: {issue['done_when']}"])
                issue["number"] = await self._outside(order, self.forge.create_issue, repository, issue["title"], body)
                folder.write("plan", issues)
        if folder.read("scaffold") is None:
            shutil.rmtree(product, ignore_errors=True)
            shutil.copytree(SKELETON, product, ignore=shutil.ignore_patterns("__pycache__"))
            self.forge.git.init(product, repository.push_url)
            self._write_mold(order, product, mold, findings)
            (product / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
            (product / "README.md").write_text(
                f"# {mold['client']}\n\n{mold['purpose']}\n\nBuilt by verified-delivery-harness from [mold/MOLD.md](mold/MOLD.md). "
                "`app/kit.py` and `app/server.py` come from the harness and are the same in every product; `app/logic.py` was "
                "written by the builder for this client.\n", encoding="utf-8")
            async with self._stage(order, "scaffold", issue=issues[0]["number"]) as entry:
                entry["commit"] = await self._commit(order, product, f"Add the mold {mold['version']} and the skeleton",
                                                     issues[0]["number"], empty=True)
            folder.write("scaffold", entry["commit"])
        return repository, product

    async def _plan(self, order, mold) -> list[dict[str, Any]]:
        rule_ids = [r["id"] for r in mold["rules"]]

        def check(value: Any) -> list[dict[str, Any]]:
            issues = value["issues"]
            if not 1 <= len(issues) <= 3 or sorted(r for i in issues for r in i["rules"]) != sorted(rule_ids):
                raise ValueError(f"1 to 3 issues must hold each of these rules exactly once: {rule_ids}")
            return [{"title": " ".join(str(i["title"]).split())[:120], "rules": i["rules"], "done_when": str(i["done_when"])}
                    for i in issues]

        async with self._stage(order, "plan", route="plan") as entry:
            issues = await self.router.complete_json("plan", f"{PLAN}\n\nSPECIFICATION\n{json.dumps(mold)}", check,
                                                     call=entry["call"], max_tokens=3000)
            entry["note"] = f"{len(issues)} issues"
        return issues

    def _write_mold(self, order, product: Path, mold, findings: Findings) -> None:
        folder = product / "mold"
        folder.mkdir(exist_ok=True)

        def write(name: str, text: str) -> None:
            (folder / name).write_text(redact_text(text), encoding="utf-8")

        write("mold.json", json.dumps(mold, ensure_ascii=False, indent=1))
        write("MOLD.md", render(mold))
        write("conversation.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n"
                                            for r in self.store.conversation(order["order_id"])))
        write("services.md", "# The client's services\n\nRead from the world for this order. `?` marks an optional argument. The kit "
              f"adds the idempotency key.\n\n{describe_tools(findings.tools, text=400)}\n\n## What each service answers\n\n"
              f"{answers_text(findings.tools, findings.samples)}\n\n## Where amounts stand\n\n"
              f"{amounts_text(findings.samples, findings.tools)}\n\n## Real answers of the practice copy\n\n"
              f"```\n{samples_text(findings.samples, limit=1500)}\n```\n")

    async def _commit(self, order, product: Path, message: str, issue: str, empty: bool = False) -> str:
        sha = await asyncio.to_thread(self.forge.git.commit, product, message, issue=issue, run_id=order["run_id"], empty=empty)
        await self._outside(order, self.forge.git.push, product)
        return sha

    # --- building -----------------------------------------------------------------------------------------
    async def _implement(self, order, folder: Folder, mold, product: Path) -> None:
        issues = folder.read("plan")
        done: list[str] = []
        for issue in issues:
            done += issue["rules"]
            if issue.get("commit"):
                continue
            rest = [r["id"] for r in mold["rules"] if r["id"] not in done]
            task = "\n".join([
                INSTRUCTIONS, "", *([CHANGE_TASK.format(
                    change=mold["change"], rules=", ".join(mold["changed_rules"] + mold["removed_rules"]))] if issue.get("change") else []), f"ISSUE {issue['number']}: {issue['title']}", f"Rules of this issue: {', '.join(issue['rules'])}.",
                f"Done when: {issue['done_when']}",
                f"Rules {', '.join(rest)} follow in a later issue; until then pass such cases to a person." if rest
                else "Every rule of the mold must work now.", "Send the complete file app/logic.py."])
            issue["commit"] = await self._write_code(order, folder, product, "implement", task, issue["number"], issue["title"])
            folder.write("plan", issues)

    async def _write_code(self, order, folder: Folder, product: Path, stage: str, task: str, issue: str, title: str) -> str:
        """One ledger entry for each run of the coding harness, also for a run whose code cannot be used."""
        problems: list[str] = []
        for _ in range(3):
            async with self._stage(order, stage, harness=self.builder.name, issue=issue, route=stage) as entry:
                try:
                    code = await self.builder.run(stage, product, folder.path / "workshop", task, entry["call"])
                    problems = problems_in(code)
                    if code == (product / LOGIC).read_text(encoding="utf-8"):
                        problems = ["app/logic.py was not changed"]
                except BuildFailed as error:
                    problems = [str(error)]
                if not problems:
                    (product / LOGIC).write_text(code, encoding="utf-8", newline="\n")
                    entry["commit"] = await self._commit(order, product, title, issue)
                    return entry["commit"]
                entry["outcome"], entry["note"] = "failed", "; ".join(problems)[:500]
            task += "\n\nYour last answer could not be used: " + "; ".join(problems)[:1500]
        raise BuildFailed(f"no usable code for issue {issue}: {problems}")

    # --- checking -----------------------------------------------------------------------------------------
    async def _examine(self, order, folder: Folder, mold, findings: Findings) -> dict[str, list[dict[str, Any]]]:
        """Checks for every rule, kept by rule in the order's private folder. A rule that has checks but lacks an essential
        behaviour is examined again for that behaviour only; the checks that it has are kept."""
        checks = folder.read("checks") or {}
        examiner = Examiner(self.router, mold, findings.tools, findings.samples, self.bundled)
        refused, new = folder.read("refused-checks") or [], set()
        testgen = folder.read("testgen") or {"rules": {}}
        testgen |= {"mode": "bundles" if examiner.bundles.bundles else "legacy", "bundles": [b.id for b in examiner.bundles.bundles],
                    "refused_joins": examiner.bundles.refused}
        lacking = uncovered(mold, findings.tools, checks) if examiner.bundles.bundles else {}
        fixture_refusals = [r for r in refused if r.get("outcome") == "missing_fixture" and not r.get("regenerated")]
        removed = folder.read("corrections") or []
        doubted = {r["check"].rpartition("-")[0] for r in removed if _open_review(r) and r.get("doubted")}
        missing_states = {rule for r in removed if r.get("outcome") == "review_unavailable"
                          for rule in r["before"]["rules"]
                          if missing_required_states(mold, findings.tools, rule, [c for group in checks.values() for c in group])}
        for rule in (r for r in mold["rules"] if not checks.get(r["id"]) or lacking.get(r["id"]) or r["id"] in missing_states
                     or r["id"] in doubted or any(item["about"] == r["id"] for item in fixture_refusals)):
            have = checks.get(rule["id"], [])
            async with self._stage(order, "examine", route="examine") as entry:
                entry["note"] = f"rule {rule['id']}"
                try:
                    written = await examiner.write(rule, entry["call"], _settled(checks, mold, new), prior_refusals=refused, have=have)
                except ModelError as error:
                    # The rule stays without a check, which the gate does not accept. It is tried once more there.
                    log.warning("no check for rule %s: %s", rule["id"], error)
                    entry["outcome"], entry["note"] = "failed", f"rule {rule['id']}: {error}"[:500]
                    continue
                finally:  # nothing is left out silently
                    if examiner.refused:
                        refused += examiner.refused
                        examiner.refused = []
                        folder.write("refused-checks", refused)
                    if rule["id"] in examiner.report:
                        testgen["rules"][rule["id"]] = _accumulate(testgen["rules"].get(rule["id"]), examiner.report[rule["id"]])
                        folder.write("testgen", testgen)
                if written:
                    for item in fixture_refusals:
                        if item["about"] == rule["id"]:
                            item["regenerated"] = True
                    folder.write("refused-checks", refused)
                    if rule["id"] in doubted:
                        for item in removed:
                            if _open_review(item) and item.get("doubted") and item["check"].rpartition("-")[0] == rule["id"]:
                                item["resolved"] = "replaced by a new check"
                        folder.write("corrections", removed)
                prior = [r["check"] for r in fixture_refusals if r["about"] == rule["id"]]
                start = max((int(c["id"].rpartition("-")[2]) for c in [*have, *prior]
                             if c["id"].rpartition("-")[2].isdigit()), default=0)
                checks[rule["id"]] = [*have, *(c | {"id": f"{rule['id']}-{start + n}"} for n, c in enumerate(written, 1))]
                new.add(rule["id"])
                entry["note"] += f": {len(written)} checks"
                folder.write("checks", checks)
        folder.write("testgen", testgen)
        return checks

    async def run_checks(self, product: Path, mold, findings: Findings, checks: dict[str, list[dict[str, Any]]], *,
                         plain_only: bool = False, live: dict[str, Any] | None = None) -> list[Result]:
        """Every check against this code. The candidate runs from a copy without its history, in the jail."""
        money = money_tools(findings.tools, mold)
        bundle = self.workdir / "candidate" / str(time.time_ns())
        _bundle(product, bundle)
        results = []
        try:
            async with Bench(bundle, self.gateway, mold, findings.tools, findings.samples, mold["version"]) as bench:
                for check in (c for group in checks.values() for c in group if not c.get("builtin")):
                    moves = any(c["tool"] in money for c in check["expect"]["calls"])
                    ways = ("plain",) if plain_only else ("plain", "repeat", "fault") if moves else ("plain", "repeat")
                    results += [await bench.run(check, way) for way in ways]
                waiting = [c for group in checks.values() for c in group if not c.get("builtin")
                           and c["deliveries"][-1]["kind"] == "approval.decided"]
                if live and waiting:  # cases that the live version has open at the moment of the switch
                    folder = self.host.folder(live["product_id"], live["version"])
                    old_mold = json.loads((folder / "mold" / "mold.json").read_text(encoding="utf-8"))
                    async with Bench(folder, self.gateway, old_mold, findings.tools, findings.samples, live["version"]) as old:
                        results += [await bench.handover(check, old) for check in waiting]
        finally:
            shutil.rmtree(bundle, ignore_errors=True)
        return results

    async def _gate(self, order, folder: Folder, mold, findings, checks, repository: Repository, product: Path,
                    live: dict[str, Any] | None = None) -> str:
        order_id = order["order_id"]
        if wrong := check_approvals(mold, findings.tools):
            raise GateRefused("approvals are not enforced: " + "; ".join(wrong)[:600])
        gates, corrections = folder.read("gates") or [], folder.read("corrections") or []
        fixes, written_again = sum("fix_issue" in g for g in gates), False
        while True:
            self._state(order_id, "testing", "gate", f"Checking version {mold['version']}, round {len(gates) + 1}.")
            async with self._stage(order, "evaluate", route="review_check") as entry:
                results = await self.run_checks(product, mold, findings, checks, live=live)
                results = self._exclude_missing_fixtures(folder, checks, results)
                if await self._look_again(mold, findings, checks, results, corrections, entry["call"]):
                    results = self._exclude_missing_fixtures(
                        folder, checks, await self.run_checks(product, mold, findings, checks, live=live))
                folder.write("corrections", corrections), folder.write("checks", checks)
                commit = await asyncio.to_thread(self.forge.git.run, "rev-parse", "HEAD", cwd=product)
                gate = verdict(mold, checks, results, folder.read("testgen"), findings.tools) | {"at": utc_now_iso(), "version": mold["version"], "commit": commit,
                                                               "answers_never_seen": never_seen(findings.tools, findings.samples)}
                for rule in {rule for r in corrections if r.get("outcome") == "review_unavailable" for rule in r["before"]["rules"]}:
                    if targets := missing_required_states(mold, findings.tools, rule, [c for group in checks.values() for c in group]):
                        gate["rules_uncovered"].setdefault(rule, []).append("required status " + " or ".join(targets))
                        gate["test_data"][rule]["uncovered"] = gate["rules_uncovered"][rule]
                        gate["released"] = False
                if waiting := sorted({r["check"] for r in corrections if _open_review(r)}):
                    gate["released"], gate["unreviewed_checks"] = False, waiting  # a failed check that nobody could judge settles nothing
                if dropped := {c["id"]: c["removed_prohibitions"] for group in checks.values() for c in group if c.get("removed_prohibitions")}:
                    gate["removed_prohibitions"] = dropped
                missing = [r for r in folder.read("refused-checks") or []
                           if r.get("outcome") == "missing_fixture" and not r.get("regenerated")]
                for refusal in missing:
                    gate["rules_uncovered"].setdefault(refusal["about"], []).append("missing check fixtures")
                if missing:
                    gate["released"] = False
                entry["commit"], entry["outcome"] = commit, "ok" if gate["released"] else "failed"
                entry["note"] = (f"gate {'passed' if gate['released'] else 'refused'}: {gate['failed_runs']} of {gate['runs']} runs "
                                 f"failed, {len(gate['rules_without_check'])} rules without a check, {len(gate['rules_uncovered'])} with uncovered behaviours")
            gates.append(gate)
            folder.write("gates", gates), folder.write(f"results-{len(gates)}", [asdict(r) for r in results])
            if gate["released"]:
                return commit
            if missing and not written_again:
                written_again, checks = True, await self._examine(order, folder, mold, findings)
                continue
            if not gate["failed_runs"]:  # only checks are missing
                if written_again:
                    raise GateRefused(f"rules without a check: {gate['rules_without_check']}; behaviours without a valid check: {gate['rules_uncovered']}; "
                                      f"failed checks that could not be reviewed: {gate.get('unreviewed_checks', [])}")
                for item in corrections:  # nobody could be asked then: the check runs again, and is judged again if it fails again
                    if _open_review(item) and not item.get("doubted"):
                        checks.setdefault(item["check"].rpartition("-")[0], []).append(item["before"])
                        item["resolved"] = "runs again"
                folder.write("checks", checks), folder.write("corrections", corrections)
                written_again, checks = True, await self._examine(order, folder, mold, findings)
                corrections = folder.read("corrections") or []
                continue
            if still := _unmoved(gates, corrections):
                raise GateRefused(f"two corrections did not help with {still}")
            if fixes >= MAX_FIXES:
                raise GateRefused(f"still {len(gate['failed_checks'])} failed checks after {fixes} corrections")
            fixes += 1
            self._state(order_id, "building", "fix", f"Correcting {len(gate['failed_checks'])} failed checks.")
            report = _report(mold, results, checks, findings.tools)
            issue = await self._outside(order, self.forge.create_issue, repository,
                                            f"The gate refused version {mold['version']}, round {len(gates)}", report)
            gate["fix_issue"] = issue
            folder.write("gates", gates)
            await self._write_code(
                order, folder, product, "fix", f"{INSTRUCTIONS}\n\nISSUE {issue}: the product was tested and breaks the rules below. "
                "Find the cause in app/logic.py, compare it with the mold, and correct it without breaking other rules.\n\n"
                f"{report}\n\nSend the complete corrected file app/logic.py.", issue,
                f"Correct the rules that the gate refused in round {len(gates)}")

    @staticmethod
    def _exclude_missing_fixtures(folder, checks, results: list[Result]) -> list[Result]:
        invalid = {result.check_id for result in results if result.missing}
        if not invalid:
            return results
        refused = folder.read("refused-checks") or []
        for rule, group in checks.items():
            for check in group[:]:
                if check["id"] not in invalid:
                    continue
                attempts = [r for r in results if r.check_id == check["id"]]
                refused.append({"about": rule, "check": check, "outcome": "missing_fixture",
                                "problems": sorted({f"Missing lookup fixture: {call}" for r in attempts for call in r.missing}),
                                "runs": [asdict(r) for r in attempts]})
                group.remove(check)
        folder.write("refused-checks", refused)
        return [result for result in results if result.check_id not in invalid]

    async def _look_again(self, mold, findings, checks, results: list[Result], corrections: list[dict[str, Any]], call: For) -> bool:
        """The examiner looks at most twice at each failed check, from the rules alone, before the builder is blamed.
        Every second look is recorded with the check before and after. Says whether a check changed."""
        examiner = Examiner(self.router, mold, findings.tools, findings.samples, self.bundled)
        changed = False
        looks = [c["check"] for c in corrections if c.get("outcome") != "review_unavailable"]
        doubtful = {r.check_id for r in results if not r.passed and r.way != "handover"}
        for check_id in sorted(doubtful):
            if looks.count(check_id) >= 2:
                continue
            group, place = next((g, i) for g in checks.values() for i, c in enumerate(g) if c["id"] == check_id)
            failed = [r for r in results if r.check_id == check_id and not r.passed]
            try:
                right, working, better = await examiner.look_again(
                    group[place], failed, call, second=check_id in looks,
                    others=[c for g in checks.values() for c in g if c.get("id") not in doubtful])
            except ModelError as error:
                log.warning("check %s could not be looked at again: %s", check_id, error)
                inactive = group.pop(place)
                corrections.append({"check": check_id, "at": utc_now_iso(), "before": inactive, "after": None,
                                    "outcome": "review_unavailable", "doubted": isinstance(error, CheckDoubted), "working": str(error)})
                doubtful.discard(check_id)
                changed = True
                continue
            corrections.append({"check": check_id, "at": utc_now_iso(), "check_was_right": right, "working": working,
                                "before": group[place], "after": better})
            doubtful.discard(check_id)  # looked at again, so from here on the others must agree with it
            if better:
                group[place], changed = better | {"id": check_id}, True
        return changed

    # --- release ----------------------------------------------------------------------------------------------
    async def _release(self, order, folder: Folder, mold, commit: str, repository: Repository, product: Path,
                       client: WorldClient, live: dict[str, Any] | None = None) -> None:
        order_id, product_id, version = order["order_id"], order["product_id"], mold["version"]
        self._state(order_id, "deploying", "deploy", f"Starting version {version}.")
        async with self._stage(order, "deploy") as entry:
            entry["commit"], entry["note"] = commit, f"version {version}"
            if not await asyncio.to_thread(self.forge.verify_commit, repository, commit):
                raise GateRefused(f"commit {commit} is not in the product's repository")
            target = self.host.folder(product_id, version)
            if not target.exists():
                _bundle(product, target)
            if self.store.one("SELECT 1 FROM releases WHERE product_id=? AND version=?", product_id, version) is None:
                self.store.add_release(product_id=product_id, version=version, order_id=order_id, run_id=order["run_id"],
                                       repo_url=repository.web_url, commit_sha=commit,
                                       notes=f"Released by gate round {len(folder.read('gates'))}")
            release = self.store.release_for_order(order_id)
            if not await self.host.healthy(release):
                raise GateRefused(f"version {version} is not healthy")
            if release["state"] == "built":
                self.store.mark_release_healthy(product_id, version)
            self._may_go_on(order)  # the kill switch also holds back a version that passed the gate
            if release["state"] != "live":
                self.store.activate_release(product_id, version)
            if live:
                await client.call("report_change_live", {"order_id": order_id, "version": version, "commit_sha": commit})
            else:  # the last step: from here on Sim Hours sends the shift
                await client.call("mark_build_complete", {"order_id": order_id, "release": {
                    "product_id": product_id, "version": version, "repo_url": repository.web_url, "commit_sha": commit,
                    "notes": mold["purpose"][:300]}})
        self._state(order_id, "live", "live", f"Version {version} is live.")
        if live:
            await self.host.drain(product_id, live["version"])


def verdict(mold, checks: dict[str, list[dict[str, Any]]], results: list[Result], testgen: dict[str, Any] | None = None,
            tools: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Release only if every check passed in every way, every rule has at least one check, and no essential behaviour of
    any rule is left without a valid check. `rules` of the record show, for each rule, its tests, how many are valid, how
    often they were regenerated and what stays uncovered."""
    failed = [r for r in results if not r.passed]
    ways = {r.way for r in results}
    builtin = {rule for group in checks.values() for c in group if c.get("builtin") for rule in c["rules"]
               if c["builtin"] in ways or c["builtin"] == "approval_limit" and mold["guards"]}
    coverage = {r["id"]: sorted({x.check_id for x in results if r["id"] in x.rules}) or
                (["builtin"] if r["id"] in builtin else []) for r in mold["rules"]}
    missing = [rule for rule, found in coverage.items() if not found]
    lacking = {rule: items for rule, items in uncovered(mold, tools or {}, checks).items() if rule not in missing} if tools is not None else {}
    stats = ((testgen or {}).get("rules")) or {}
    test_data = {r["id"]: {"tests": stats.get(r["id"], {}).get("tests", 0),
                           "valid": sum(not c.get("builtin") for c in checks.get(r["id"], [])),
                           "regenerated": stats.get(r["id"], {}).get("regenerated", 0),
                           "uncovered": sorted({*lacking.get(r["id"], []), *(["applies"] if r["id"] in missing else [])})}
                 for r in mold["rules"]}
    return {"released": bool(results) and not failed and not missing and not lacking, "checks": len({r.check_id for r in results}),
            "runs": len(results), "failed_runs": len(failed), "failed_checks": sorted({r.check_id for r in failed}),
            "rules_without_check": missing, "rules_uncovered": lacking, "test_data": test_data,
            "test_data_mode": (testgen or {}).get("mode"), "coverage": coverage,
            "runs_of_money_rules": {r["id"]: sum(r["id"] in x.rules for x in results) for r in mold["rules"] if r["kind"] == "money"}}


def _open_review(correction: dict[str, Any]) -> bool:
    """A failed check was taken out because the examiner could not judge it, and nothing has settled it since. It blocks the release."""
    return correction.get("outcome") == "review_unavailable" and not correction.get("resolved")


def _accumulate(before: dict[str, Any] | None, now: dict[str, Any]) -> dict[str, Any]:
    before = before or {}
    return {"mode": now["mode"], "tests": before.get("tests", 0) + now["tests"], "valid": before.get("valid", 0) + now["valid"],
            "regenerated": before.get("regenerated", 0) + now["regenerated"], "uncovered": now["uncovered"]}


def _settled(checks: dict[str, list[dict[str, Any]]], mold: dict[str, Any], new: set[str]) -> list[dict[str, Any]]:
    """The checks that a new one must not contradict. After a change, an old check that a changed rule decides may be outdated:
    it still runs in the gate, but it has no say about the new ones."""
    changed = {*mold.get("changed_rules", ()), *mold.get("removed_rules", ())}
    return [c for rule, group in checks.items() for c in group if rule in new or not changed & set(c["rules"])]


def _next_version(version: str) -> str:
    major, minor, _ = version.split(".")
    return f"{major}.{int(minor) + 1}.0"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "client"


def _bundle(product: Path, target: Path) -> None:
    """Only what the app needs: its code and its mold. No history, no conversation."""
    shutil.copytree(product / "app", target / "app", ignore=shutil.ignore_patterns("__pycache__"))
    (target / "mold").mkdir()
    shutil.copy(product / "mold" / "mold.json", target / "mold" / "mold.json")


def _unmoved(gates: list[dict[str, Any]], corrections: list[dict[str, Any]]) -> list[str]:
    """Checks that failed unchanged before and after two corrections of the product. A third one costs quota and has never helped."""
    if len(gates) < 3 or not all("fix_issue" in g for g in gates[-3:-1]):
        return []
    renewed = {c["check"] for c in corrections if c["after"] and c["at"] >= gates[-3]["at"]}
    return sorted(set.intersection(*(set(g["failed_checks"]) for g in gates[-3:])) - renewed)


def _report(mold, results: list[Result], checks: dict[str, list[dict[str, Any]]], tools: dict[str, dict[str, Any]]) -> str:
    """What the builder may know: the rule under test, what its own app did and answered, and what kind of fault that is.
    Not the situation and not what was expected: values that are not in the mold come from the check and are masked."""
    texts = {r["id"]: r["text"] for r in mold["rules"]}
    by_id = {c["id"]: c for group in checks.values() for c in group}
    public = json.dumps([mold, tools], ensure_ascii=False)
    found: list[str] = []
    for result in (r for r in results if not r.passed):
        def clean(text: Any) -> str:
            return _mask(str(text), by_id.get(result.check_id) or {}, public)[:700]

        tested = result.check_id.rpartition("-")[0]
        rules = [r for r in dict.fromkeys([tested, *result.rules]) if r in texts]
        did = "; ".join(f"{a['tool']}({json.dumps(a['arguments'], ensure_ascii=False)[:300]})" for a in result.actions) or "nothing"
        said = "; ".join(f"{a.get('status')}, \"{a.get('summary', '')}\"" for a in result.answers if isinstance(a, dict)) or "nothing"
        faults = ["an action that these rules require is missing" if p.startswith("the app did not call ") else
                  "an action is not what these rules require" if p.endswith(", which is not what the rules say") else
                  "an action is not allowed by these rules" if p.startswith("the rules do not allow this call here") else clean(p)
                  for p in result.problems]
        entry = "\n".join([f"- Rule under test: {tested}", *(f"  {r}: {texts[r]}" for r in rules), f"  Your app did: {clean(did)}",
                           f"  Your app answered: {clean(said)}", f"  Fault: {'; '.join(dict.fromkeys(faults))}"])
        if entry not in found:
            found.append(entry)
    return "\n".join(found[:12])


def _mask(text: str, check: dict[str, Any], public: str) -> str:
    """Replace what the app took from the test situation: its ids, dates, amounts and texts. Words of the mold stay."""
    def values(item: Any):
        if isinstance(item, dict):
            yield from (v for x in item.values() for v in values(x))
        elif isinstance(item, list):
            yield from (v for x in item for v in values(x))
        elif isinstance(item, str) and len(item) > 2:
            yield item
    hidden = {v for v in values([check.get(k) for k in ("reading", "world", "deliveries")]) if v not in public}
    for value in sorted(hidden, key=len, reverse=True):
        text = text.replace(value, "<value>")
    return re.sub(r"(?<![\w.,:-])(?<!line )[$]?\d[\d.,:T+-]*\d(?!\w)", lambda m: m[0] if f" {m[0]} " in public else "<value>", text)
