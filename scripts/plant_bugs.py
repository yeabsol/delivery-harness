"""Plant one bug at a time in a copy of the code and see whether the tests notice.

    python scripts/plant_bugs.py            (inside the test image)
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
BUGS = [
    ("signature is not checked", "auth.py", "Webhook(secret).verify(body, headers, json_parse=False)", "pass"),
    ("fractional timestamps are accepted", "auth.py", 'if headers.get("webhook-timestamp") and not', "if False and not"),
    ("missing secret opens the door", "auth.py", "if not secret:", "if not secret and (await self.app(scope, receive, send)) is None and False:"),
    ("repeated orders start again", "service.py", "        if created:\n            log.info", "        if True:\n            asyncio.create_task(self.processor.process(order.order_id))\n            log.info"),
    ("each repeat runs the app", "service.py", "        if task is None:", "        if True:"),
    ("the stored answer is ignored", "service.py", '        if row["response_json"]:\n', '        if False:\n'),
    ("a later answer replaces the first", "store.py", "answered_at=?\n                      WHERE product_id=? AND request_id=? AND response_json IS NULL", "answered_at=?\n                      WHERE product_id=? AND request_id=?"),
    ("the deadline is ignored", "service.py", "await asyncio.wait({task}, timeout=budget)", "await asyncio.wait({task})"),
    ("the app may claim any version", "service.py", '"served_by_version": release["version"]})', "})"),
    ("live without a release", "store.py", 'if state == "live" and not db.execute(', 'if False and not db.execute('),
    ("unhealthy release goes live", "store.py", 'if not row or row["state"] not in ("healthy", "retired"):', "if not row:"),
    ("idempotency key reused for another action", "store.py", 'if row["input_hash"] != fingerprint:', "if False:"),
    ("unfinished work is lost in a restart", "service.py", "self.store.recover())", "{})"),
    ("tokens are stored with the order", "service.py", "public, secrets = split_secrets(order.model_dump())", "public, secrets = order.model_dump(), split_secrets(order.model_dump())[1]"),
    ("logs are not redacted", "redact.py", "return redact_text(super().format(record))", "return super().format(record)"),
    ("app client gets the factory token", "world.py", 'f"world.{role}_token"', '"world.factory_token"'),
    ("a change without a key is sent", "world.py", "            if not idempotency_key:", "            if False:"),
    ("lost answers are always repeated", "world.py", "if not repeatable():", "if False:"),
    ("commits without identifiers", "forge.py", 'if not value.strip() or "\\n" in value:', "if False:"),
    ("any GitHub account is accepted", "forge.py", 'if user["login"].lower() != owner.lower():', "if False:"),
    ("builder and examiner may match", "models.py", "if ids[0] == ids[1]:", "if False:"),
    # For the corrections after the first review
    ("a switch changes who served a request", "service.py", 'served_by_version=stored["served_by_version"]', 'served_by_version=(self.store.live_release(request.product_id) or {}).get("version")'),
    ("a later attempt rewrites who answered", "store.py", "served_by_version=?\n                          WHERE product_id=? AND request_id=? AND response_json IS NULL", "served_by_version=?\n                          WHERE product_id=? AND request_id=?"),
    ("rejected orders leave tokens", "service.py", "                self.credentials.delete(order.order_id)\n", "                pass\n"),
    ("old tokens win over the accepted order's", "store.py", '            db.execute("DELETE FROM credentials WHERE order_id=?", (order_id,))\n            for', "            for"),
    ("orphan tokens survive a restart", "service.py", "        self.credentials.keep_only(", "        str("),
    ("existing state stays readable", "store.py", "            item.chmod(mode)", "            pass"),
    ("links are followed", "store.py", "found = item.lstat()", "found = item.stat()"),
    ("an outage is taken as proof of no action", "world.py", "repeatable=lambda: not once or not sent)", "repeatable=lambda: True)"),
    ("any origin is accepted", "auth.py", "if any(origin not in self.allowed_origins for origin in origins):", "if False:"),
    ("a missing origin is refused", "auth.py", "if any(origin not in self.allowed_origins for origin in origins):", "if not origins or any(origin not in self.allowed_origins for origin in origins):"),
    ("evidence is never exported", "service.py", "                self.exporter.export_if_changed()\n", ""),
    ("the last records are not exported", "server.py", "            self.service.exporter.export_if_changed(now=True)\n", ""),
    # For the last corrections
    ("a change without a key field is sent", "world.py", "        if not (takes_key or once or tool in CONTROL_REPEATABLE", "        if False and not (takes_key or once or tool in CONTROL_REPEATABLE"),
    ("our list overrules the world's marking", "world.py", "return tool in self.reads if marked is None else marked", "return tool in self.reads or bool(marked)"),
    ("an uncertain operation is sent again", "world.py", 'if known["status"] == "started":', "if False:"),
    ("uncertain operations are forgotten", "world.py", "            if not was_sent():", "            if True:"),
    ("the worker repeats an uncertain order", "service.py", "final = uncertain or attempts", "final = attempts"),
    ("the worker repeats an uncertain delivery", "service.py", "            if uncertain:  #", "            if False:  #"),
    ("a queued order moves deliveries to its run", "store.py", "WHERE product_id=?1 ORDER BY created_at, rowid LIMIT 1", "WHERE product_id=?1 ORDER BY created_at DESC, rowid DESC LIMIT 1"),
    ("the live release does not decide the run", "store.py", "WHERE product_id=?1 AND live_at<=?2 ORDER BY", "WHERE product_id=?1 AND live_at<=?2 AND 0 ORDER BY"),
    ("runs share a file", "evidence.py", 'Path(kind, _file_name(row["run_id"]), ', 'Path(kind, "all", '),
    # For the published Factory contract v1
    ("a retry runs again instead of getting the first result", "auth.py", 'if known["result"] is not None:', "if False:"),
    ("a webhook id can be reused for another request", "auth.py", 'if known["conflict"]:', "if False:"),
    ("simultaneous retries all run", "auth.py", "        if task is None:", "        if True:"),
    ("errors are kept as results", "auth.py", 'and not result.get("isError"):', "and True:"),
    ("a later clock makes a retry a conflict", "auth.py", 'frozenset({"virtual_now", ', "frozenset({"),
    ("the retry keeps the old message id", "auth.py", '{"jsonrpc": "2.0", "id": message.get("id"), "result"', '{"jsonrpc": "2.0", "id": 1, "result"'),
    ("release is an object", "service.py", 'release=row["version"] if row else None)', 'release=str(row) if row else None)'),
    ("summary has no limit", "contracts.py", "s[:MAX_SUMMARY] if", "s if"),
    ("empty optional fields are sent as null", "tools.py", "model_dump(exclude_none=True)", "model_dump()"),
    ("a repeated ticket looks new", "service.py", '"ticket.created": [payload.get("ticket_id")],', ""),
    ("every scheduled job is one event", "service.py", '.get(request.kind, [])', '.get(request.kind, ["same"])'),
    ("mark_build_complete is sent only once", "world.py", '"practice_reset", "mark_build_complete"})', '"practice_reset"})'),
    ("report_change_live is repeated", "world.py", 'CONTROL_ONCE = frozenset({"ask_person", "report_change_live"})', 'CONTROL_ONCE = frozenset({"ask_person"})'),
    # For the Relay transport
    ("relay messages are acknowledged before they are kept", "relay.py", '        self.inbox.keep(message_id, str(kind), item)  # before the acknowledgement; see the top of this file\n', '        first = asyncio.create_task(self._acknowledge(message_id, Deadline(time.time() + 5.0, 5.0)))\n        first.add_done_callback(lambda _: (self.inbox.keep(message_id, str(kind), item), self._start(message_id)))\n        return\n'),
    ("unfinished relay messages are forgotten in a restart", "relay.py", "for message_id in self.inbox.unsettled():", "for message_id in []:"),
    ("a message offered again runs again", "relay.py", 'if row["reply_json"] is None:', "if row['item_json'] or True:"),
    ("a lost reply is not sent again", "relay.py", "                if refusals >= MAX_REFUSALS:", "                if True:"),
    ("an unexpected error ends the message", "relay.py", "for attempt in range(1, 4):", "for attempt in range(1, 2):"),
    ("the deadline in the message is ignored", "relay.py", 'due = _moment(item.get("deadline"))', "due = None"),
    ("a late delivery gets the full time again", "service.py", "budget = max(0.0, self.answer_budget_s(request.product_id) - spent_s)", "budget = self.answer_budget_s(request.product_id) - spent_s\n        budget = budget if budget > 0 else self.answer_budget_s(request.product_id)"),
    ("a reply waits for its acknowledgement", "relay.py", "timeout=max(0.0, deadline.left() - REPLY_RESERVE_S))", "timeout=None)"),
    ("a lost reply uses up the deadline", "relay.py", "0.5 if deadline.left() > REPLY_RESERVE_S else 1.0", "1.0"),
    ("near the deadline a call gets its normal time", "relay.py", "return max(0.0, min(normal_s, self.left() * part))", "return normal_s if self.left() < 0.2 else min(normal_s, self.left() * part)"),
    ("on-time replies go on after the deadline", "relay.py", "while late or deadline.left() > 0:", "while True:"),
    ("an expired message is acknowledged", "relay.py", "            if deadline.left() <= 0:\n                return\n", ""),
    ("a missed reply is dropped", "relay.py", "await self._reply(message_id, kind, reply, deadline, late=True)", "pass"),
    ("the recovery runs the tool again", "relay.py", "                if not settled:\n", "                if not settled:\n                    reply = await self._answer(kind, item, call, deadline)\n"),
    ("a clock that runs ahead gives extra time", "relay.py", "min(due, received + limit_s)", "due"),
    ("one message holds up the others", "relay.py", "                                self._receive(answer[\"item\"])", "                                self._receive(answer[\"item\"])\n                                await asyncio.gather(*self._tasks.values())"),
    ("a call is read from other field names", "relay.py", 'item.get("tool"), item.get("args")', 'item.get("tool"), item.get("args", item.get("input"))'),
    ("a probe is answered with describe", "relay.py", 'return _error("probe_not_supported")', 'return {"output": await run_tool(self.service, "describe", {}, 0)}'),
    ("fields are found wherever they are", "relay.py", '    name, arguments = item.get("tool"), item.get("args")\n', '    item = next((v for v in item.values() if isinstance(v, dict) and "tool" in v), item)\n    name, arguments = item.get("tool"), item.get("args")\n'),
    ("run tokens stay in the relay file", "relay.py", "item_json=CASE kind WHEN 'webhook' THEN item_json END", "item_json=item_json"),
    ("relay webhooks are called handled", "relay.py", 'return _error("webhook_not_supported")', 'return {"output": {}}'),
    ("the relay key may travel unencrypted", "config.py", 'if not re.match(r"https://|http://127\\.0\\.0\\.1:", settings.relay_url):', "if False:"),
    ("older databases lose the webhook migration", "store.py", "            self._add_results_to_webhook_ids()\n", "            pass\n"),
]


# For the approval record, the settlement and the events (review of 880612e). `python scripts/plant_bugs.py consent` plants only these, against their tests.
CONSENT = [
    ("an approval serves any action", "consent.py", 'if action["tool"] != guard.tool or action["key"] != key:', "if False:"),
    ("an approval serves any case", "consent.py", 'if record["case"] and case and _main(record["case"]) != _main(case):', "if False:"),
    ("an approval serves any record", "consent.py", "        if meant != sent and not all(", "        if False and not all("),
    ("the approved amount is not read", "consent.py", '[record["amount"], *_told(decision)]', '[record["amount"]]'),
    ("the approved currency is not read", "consent.py", "if currencies and currencies != {paid}:", "if False:"),
    ("the currency of a limit is ignored", "consent.py", "    if any(CURRENCY.search(str(k)) for k in arguments) and", "    if False and"),
    ("the limit counts for each payment", "consent.py", "        amount += sum(", "        amount += 0 * sum("),
    ("a change moves every open case", "consent.py", "    if opened in (None, instance.version) or", "    if True or"),
    ("other terms do not matter", "consent.py", 'if record["policy"]["guard"] != snapshot(guard):', "if False:"),
    ("a condition is taken as given", "consent.py", '        if found is None or type(found) is not type(condition["is"]) or found != condition["is"]:', "        if False:"),
    ("a conditional exemption is plain", "approvals.py", "if _conditional(words[r]) or _left(words[r], tool)]:", "if False]:"),
    ("a settlement of another order counts", "payments.py", "    return all(not (told[name] - known[name])", "    return all(True or not (told[name] - known[name])"),
    ("one settlement proves two payments", "store.py", '(product_id, tool, *sorted(payment_ids), key)).fetchone():', '(product_id, tool, *sorted(payment_ids), key)).fetchone() and False:'),
    ("any event settles a payment", "payments.py", "or not _SETTLES.search(kind):", "or False:"),
    ("the event of an action is not judged", "checks.py", "if due and not due[0] <= found[\"event\"] <= due[1]:", "if False:"),
    ("a case may close while it waits", "checks.py", "            if closed and asked <=", "            if False and asked <="),
]

# The corrections after the review of 89749a2, the guardrails and the service answers.
LATEST = [
    ("the person does not see the action", "gateway.py", "arguments, record, tool, await instance.world.schemas()) if record else arguments", "arguments, record, tool, {}) if False else arguments"),
    ("another loan than the event names", "consent.py", "if about.get(_plain_key(name), value) != value:\n            raise Denied(\"approval_unclear\", f\"this event is about {_plain_key(name)} {about[_plain_key(name)]}, but the action", "if False:\n            raise Denied(\"approval_unclear\", f\"this event is about {_plain_key(name)} {about[_plain_key(name)]}, but the action"),
    ("any text with a space may change", "consent.py", "if meant != sent and not (FREE_TEXT.search(name) and all(", "if meant != sent and not (all("),
    ("unknown old terms count as the new ones", "consent.py", "return opened, [replace(g, limit=None, unless=()) for g in instance.guards]", "return instance.version, instance.guards"),
    ("a new payment for an old case", "gateway.py", "if not mine and not allowed_before(instance, version, tool) and (", "if False and ("),
    ("an event pays for another record", "consent.py", "if about.get(_plain_key(name), value) != value:\n            raise Denied(\"approval_unclear\", f\"this event is about {_plain_key(name)} {about[_plain_key(name)]}, but the payment", "if False:\n            raise Denied(\"approval_unclear\", f\"this event is about {_plain_key(name)} {about[_plain_key(name)]}, but the payment"),
    ("an unknown unit is shown as it is", "consent.py", "        if unit is None:\n", "        if unit is None:\n            continue\n        if False:\n"),
    ("a call is counted only after it came back", "store.py", '"outcome": "started"}', '"outcome": "recorded"}'),
    ("discovery goes on although the run is stopped", "discovery.py", "        self._may_go_on()\n        return await", "        return await"),
    ("a retry leaves after the stop", "world.py", "if reason := self._stopped():", "if reason := None:"),
    ("a failed reset with another status passes", "discovery.py", "if answer not in (None, \"\") and not did_reset(answer):", "if answer == {'ok': False}:"),
    ("details are cut off", "consent.py", "isinstance(longest := (fields.get(n) or {}).get(\"maxLength\"), int) and len(text) > longest", "False"),
    ("text of the app under another name", "consent.py", "re.search(r\"\\s\", value.strip()) is not None", "False"),
    ("an error is a sample", "discovery.py", 'if "result" in sample and (wrong := service_error(sample["result"])) is not None:  # an error', "if False:  # an error"),
    ("discovery is complete after the interview", "pipeline.py", "        if found.complete:\n", "        if found.finished:\n"),
    ("contradicting amounts", "payments.py", "or not _amounts_agree(result, part, kinds, arguments)", ""),
    ("the event of the request is not read", "checks.py", "found.append((place, place) if place >= 0 else None)", "found.append((0, 0))"),
    ("a stop during the approval check", "gateway.py", "if reason := store.stopped(instance.run_id):  # again", "if reason := None:  # again"),
    ("a stopped version goes live", "pipeline.py", 'if reason := self.store.stopped(order["run_id"]):', "if reason := None:"),
    ("a stop of everything misses later runs", "store.py", "run_id or EVERYTHING, EVERYTHING, EVERYTHING)", 'run_id or "", "", "")'),
    ("a stopped build fails for good", "service.py", "attempts >= MAX_ATTEMPTS and not waits or", "attempts >= MAX_ATTEMPTS or"),
    ("a stop uses up the tries", "service.py", "            if waits:\n                self.store.uncount", "            if False:\n                self.store.uncount"),
    ("a stop uses up the tries of an event", "service.py", 'if getattr(error, "waits", False):\n                    self', 'if False:\n                    self'),
    ("an unknown price is zero", "routing.py", 'if run_id and used["unknown"]:', "if False:"),
    ("a paid model is used", "routing.py", 'in known and is_free(n)]', 'in known]'),
    ("a changing service is tried", "discovery.py", 'if takes_key(tools[name]) or tools[name].get("read_only") is False:', "if False:"),
    ("an unknown answer is not named", "discovery.py", "        if name in unknown:\n", "        if False:\n"),
]


def main() -> int:
    chosen = {"consent": (CONSENT, ["tests/test_review_880612e.py", "tests/test_review_5f1d853.py"]),
              "latest": (LATEST, ["tests/test_review_5878c6f.py", "tests/test_review_89749a2.py", "tests/test_guardrails.py", "tests/test_service_examples.py"])}
    results, (bugs, tests) = [], chosen.get(" ".join(sys.argv[1:]), ([*BUGS, *CONSENT, *LATEST], []))
    for name, file, old, new in bugs:
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "repo"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "data", "__pycache__", "evidence"))
            target = copy / "src" / "harness" / file
            text = target.read_text(encoding="utf-8")
            if text.count(old) != 1:
                sys.exit(f"cannot plant {name!r}: the code has changed")
            target.write_text(text.replace(old, new), encoding="utf-8")
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(copy / "src")}
            run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests], cwd=copy,
                                 env=env, capture_output=True, text=True, timeout=400)
            failed = [line.split(" - ")[0] for line in run.stdout.splitlines() if line.startswith("FAILED")]
            results.append({"bug": name, "file": file, "caught": run.returncode == 1 and bool(failed),
                            "by": failed[0].removeprefix("FAILED ") if failed else None})
            print(json.dumps(results[-1]), flush=True)
    caught = sum(r["caught"] for r in results)
    print(json.dumps({"planted": len(results), "caught": caught}))
    return caught != len(results)


if __name__ == "__main__":
    sys.exit(main())
