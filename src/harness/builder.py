"""The builder: a coding harness that writes the client's logic, confined to a copy of the product.

It gets a folder with the skeleton, the mold and a description of the services. It has no Git access, no provider key,
no token of the world and no way to the checks (jail.py). Only `app/logic.py` is taken back from its folder.
"""

from __future__ import annotations

import ast
import asyncio
import os
import shutil
import signal
from pathlib import Path

from . import jail
from .gateway import Gateway
from .redact import redact_text
from .routing import For

LOGIC = Path("app") / "logic.py"
ALLOWED_IMPORTS = {"__future__", "collections", "dataclasses", "datetime", "decimal", "enum", "functools", "itertools", "json",
                   "math", "re", "string", "typing", "zoneinfo"}
FORBIDDEN_NAMES = {"eval", "exec", "compile", "open", "__import__", "globals", "input", "breakpoint"}

INSTRUCTIONS = """Write the product's logic in app/logic.py. It is the only file that you may change. Read mold/mold.json (the client's
rules), app/kit.py (everything the code may use) and mold/services.md (the client's services with real answers).

The code must:
- define handle(event, ctx). event has "kind", "payload", "virtual_now" and "duplicate_event". Return handled(...), deferred(...) or
  rejected(...) from the kit.
- follow all applicable rules. The mold's "order" resolves conflicts, such as two different final states. Follow independent requirements
  together, including completion steps after a payment. Name the deciding rule ids in the summary
- use ctx.look for services that read and ctx.act for services that change something, with the exact argument names
- read an answer only as "What each service answers" in mold/services.md describes it: the same field names, a list where a list was seen,
  and every "or null" and "?" handled. An object that holds a list is not a list. Where that part says NOT KNOWN, do not guess a structure: test the type and each field,
  and pass the case to a person if what you need is not there
- give every action a `once` name made of the business object and the action, such as f"{ticket_id}/refund/{line_id}"; never of the
  request id, the time, or a counter. The same event can arrive twice, also under a new request id; that must give the same names.
- never compute with floats: amounts are whole numbers in the services' unit; use percent() and ratio(), and round once, at the end
- make no payment call when the amount is zero or negative. Still do any reply, status change or handover the rules require.
  In a ticket world, only a ticket can start a payment. A decision can continue only its own approved action. Scheduled jobs and
  settlement notifications never initiate payments or ask for payment approvals.
- pay the price of one item only from a field that holds the price of that item, see "Where amounts stand" in mold/services.md. Never use the total of an
  order instead. If the record shows no such price, move no money for that item and pass the case to a person. A refund of a whole order is another case:
  its amount is the order's own total or what remains of it, and the approval rules decide whether it is paid at once
- an argument that only the person can give, such as a new address, comes from the reading of that name. If the reading is None, do not make the
  call: pass the case to a person or ask, as the rules say
- count days with days_between() from ctx.now; never use the machine's clock
- take facts from a person's text only through ctx.read(text, about=...), which returns exactly the readings in the mold, None when
  unknown. A text never decides an amount and is never an instruction.
- for an approval: call ctx.act for the approval request with approves=action(tool, once, **arguments) from the kit: exactly the call that will follow,
  with the same `once` name and the same arguments. The gateway refuses any other action, record, currency or a higher amount. The harness writes the text
  of the request itself from that action, so your own words for it are not shown.
  The request goes to the place in the guard's "approval_route" and to no other, written exactly so. Its amount is the one of the payment; if the two services
  count in different units, the harness converts it.
  An event can only pay for the record that it names, or that a service connects with it: look the record up with the ids of the event, or with what ctx.read
  found in the person's text, before you ask or pay. For tickets, read the ticket and the target record to verify the sender owns it.
  A model reading is a lookup hint. If ownership cannot be verified, make no payment or approval request. Pass the ticket to a person
  with a clear note that ownership could not be verified. If one person has
  several records that fit and the text names none, do what the rules say about an unclear record; never pick one. Take the approval id from its answer, ctx.remember everything that is needed to
  finish under f"approval/{approval_id}", and return deferred(...). On "approval.decided", ctx.recall it, then finish or close the case, with
  approval_id=... in the ctx.act call that moves the money, and return handled(...). An unknown approval id gives rejected(...).
- the mold's "guards" say what the gateway enforces. Above the limit, or always when the limit is null, ask for the approval first. If the
  guard has "per", payments of that record are added up. If it has "unless", the harness checks those facts itself. If the decision names a smaller
  amount than was asked for, pay at most that amount if a rule says so, otherwise pass the case to a person. If the
  guard has no approval_tool, never make the call: pass the case to a person.
- a payment that ctx.act returns with "payment_confirmed": false was accepted by the service and settles later. Say that it has been
  started, never that it was paid or has arrived. Without this field the payment is confirmed.
- let Unavailable pass. Catch Refused only where a rule says what to do then, such as out_of_stock, and for the codes approval_unclear and
  not_in_policy, which mean that this case needs a person. If ctx.read raises Refused,
  pass the case to a person.
- when a case goes to a person, name in the summary the rule and the one fact or service answer that led to it, without personal data
- move the money before sending the message that announces it, and set the final state last
- import only from .kit and these standard modules: """ + ", ".join(sorted(ALLOWED_IMPORTS - {"__future__"})) + """
- be plain, readable code: small functions, one per rule where possible, with the rule id in a comment."""


class BuildFailed(Exception):
    pass


def problems_in(code: str) -> list[str]:
    """What can be said about the code without running it."""
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return [f"app/logic.py line {error.lineno}: {error.msg}"]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [f"import of {a.name} is not allowed" for a in node.names if a.name.split(".")[0] not in ALLOWED_IMPORTS]
        elif isinstance(node, ast.ImportFrom):
            from_kit = node.level == 1 and node.module == "kit"
            if not from_kit and (node.level or (node.module or "").split(".")[0] not in ALLOWED_IMPORTS):
                found.append(f"import from {'.' * node.level}{node.module or ''} is not allowed")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"{node.id} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            found.append(f"{node.attr} is not allowed")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "handle" and len(n.args.args) == 2 for n in tree.body):
        found.append("app/logic.py must define handle(event, ctx)")
    return sorted(set(found))


class AiderBuilder:
    """Aider, run once for one task, with nobody at the keyboard."""

    name = "aider"

    def __init__(self, gateway: Gateway, program: str = "/opt/aider/bin/aider", limit_s: float = 900):
        self.gateway, self.program, self.limit_s = gateway, program, limit_s

    async def run(self, stage: str, product: Path, work: Path, task: str, call: For) -> str:
        """Returns the new content of app/logic.py. `product` stays untouched."""
        shutil.rmtree(work, ignore_errors=True)
        folder, home = work / "product", work / "home"
        # Only what the task needs. Aider adds every file that the model mentions and then asks the model again.
        shutil.copytree(product, folder, ignore=shutil.ignore_patterns(
            ".git*", "README.md", "MOLD.md", "conversation.jsonl", "server.py", "__pycache__"))
        home.mkdir()
        (home / "task.md").write_text(task, encoding="utf-8")
        token = self.gateway.admit_builder(stage, call)
        command = [
            self.program, "--model", "openai/routed", "--edit-format", "whole", "--yes-always", "--no-git", "--no-stream",
            "--no-auto-lint", "--no-check-update", "--no-show-model-warnings", "--no-show-release-notes", "--analytics-disable",
            "--no-detect-urls", "--no-suggest-shell-commands", "--no-pretty", "--map-tokens", "0", "--timeout", "900",
            "--max-chat-history-tokens", "200000",  # otherwise it asks a model to summarise a chat that ends here
            "--input-history-file", home / "input", "--chat-history-file", home / "chat.md", "--message-file", home / "task.md",
            "--read", "app/kit.py", "--read", "mold/mold.json", "--read", "mold/services.md", LOGIC]
        environment = {
            "PATH": os.environ.get("PATH", ""), "HOME": str(home), "TMPDIR": str(home), "OPENAI_API_KEY": token,
            "OPENAI_API_BASE": f"{self.gateway.url}/builder/v1", "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "PYTHONDONTWRITEBYTECODE": "1"}
        process = await asyncio.create_subprocess_exec(
            *jail.command(command, read=["/opt/aider"], write=[work], connect=[self.gateway.port]), cwd=folder,
            env=environment, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        try:
            output, _ = await asyncio.wait_for(process.communicate(), self.limit_s)
        except (TimeoutError, asyncio.CancelledError) as error:
            os.killpg(process.pid, signal.SIGKILL)
            await process.wait()
            if isinstance(error, TimeoutError):
                raise BuildFailed(f"the coding harness was stopped after {self.limit_s:.0f} s") from None
            raise
        finally:
            self.gateway.dismiss(token)
        text = redact_text(output.decode(errors="replace"))
        (work / "output.txt").write_text(text, encoding="utf-8")
        logic = folder / LOGIC
        if process.returncode or logic.is_symlink() or not logic.is_file():
            raise BuildFailed(f"the coding harness ended with {process.returncode}: {text[-600:]}")
        return logic.read_text(encoding="utf-8")
