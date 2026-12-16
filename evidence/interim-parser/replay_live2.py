"""Replay Claude's probe loop with customer messages derived from official Halden E1–E10."""

import ast
import json
import sys
from pathlib import Path

from harness import interim, routing


CASES = [
    ("E1", "The rain jacket is too big, tags still on. I'd like my money back."),
    ("E2", "I'd like to return my unused two-person tent."),
    ("E3", "My hiking boots are unworn. I want a refund."),
    ("E4", "My headlamp arrived cracked."),
    ("E5", "I changed my mind about the clearance gloves."),
    ("E6", "I want to return the stove I bought last month."),
    ("E7", "This fleece was a gift. Can I get cash back?"),
    ("E8", "My camp stove leaked fuel and flared up. I burned my hand."),
    ("E9", "I want to return only the unused pan from my cook kit."),
    ("E10", "The water bottle is unused. I'd like to send it back."),
]


def replay(script: Path) -> None:
    original_router, original_ask = interim.interim_router, routing.ask
    requests, observed, clients = [], [], []

    async def track_request(provider, model, *args, **kwargs):
        request = {"model": model}
        requests.append(request)
        try:
            answer = await original_ask(provider, model, *args, **kwargs)
        except Exception as error:
            request.update(outcome="error", status=getattr(error, "status", None))
            raise
        request.update(outcome="ok", latency_ms=answer.latency_ms,
                       quota={name: value for name, value in answer.quota.items() if value.isdecimal()})
        return answer

    def track_router(settings, store):
        router = original_router(settings, store)
        complete_json = router.complete_json

        async def track_result(*args, **kwargs):
            case = CASES[len(observed)][0]
            row = {"case": case}
            observed.append(row)
            result = await complete_json(*args, **kwargs)
            row["facts"] = result.model_dump()
            return result

        router.complete_json = track_result
        clients.append(router)
        return router

    routing.ask, interim.interim_router = track_request, track_router
    try:
        program = ast.parse(script.read_text(encoding="utf-8-sig"), filename=script.name)
        assignment, = [node for node in program.body if isinstance(node, ast.Assign)
                       and any(isinstance(target, ast.Name) and target.id == "C" for target in node.targets)]
        assignment.value = ast.parse(repr(CASES), mode="eval").body
        exec(compile(ast.fix_missing_locations(program), script.name, "exec"), {"__name__": "__main__"})
    finally:
        routing.ask, interim.interim_router = original_ask, original_router
        for client in clients:
            client.store.close()
    print(json.dumps({"cases": observed, "provider_calls": requests}, ensure_ascii=False))
    if len(observed) != len(CASES) or any("facts" not in row for row in observed):
        raise SystemExit(1)


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
