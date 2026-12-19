"""Does the change verdict see a repeated effect caused by a delivery sent during the switch? Offline, scripted app, no models."""

import asyncio

import rehearsal_world
from rehearsal_world import CHANNEL, RehearsalWorld


async def no_wait(_):
    pass


rehearsal_world.asyncio.sleep = no_wait


def run(misbehave: bool):
    world = RehearsalWorld()
    world.completed = {"version": "1.0.0"}
    live, stored, polls, n = world.live, {}, [0], [0]
    amounts = {"L-113": 15000, "L-114": 2500, "L-115": 6100, "L-116": 7000, "L-117": 14000, "L-118": 20000}

    def act(tool, **given):
        n[0] += 1
        return live.call(tool, given | ({"idempotency_key": f"k{n[0]}"} if tool in rehearsal_world.CHANGES else {}))

    def finish(message_id, loan_id):
        act("loans_refund_deposit", loan_id=loan_id, amount=amounts[loan_id])
        act("desk_reply", message_id=message_id, text="D1 applies. Juniper Desk")
        act("desk_set_status", message_id=message_id, status="solved")

    pending = {}
    finish_m1 = lambda: (act("loans_refund_deposit", loan_id="L-101", amount=6000), act("desk_reply", message_id="M-1", text="D1 applies. Juniper Desk"),
                         act("desk_set_status", message_id="M-1", status="solved"))
    finish_m1()  # M-1 was answered and paid in the shift, before the change

    async def call(tool, args):
        if tool == "submit_order":
            return {"accepted": True, "product_id": "p"}
        if tool == "order_status":
            polls[0] += 1
            if polls[0] > 20:
                world.change_live = {"order_id": args["order_id"], "version": "1.1.0", "commit_sha": "c2"}
                return {"state": "live", "stage": "live", "note": "", "release": "1.1.0"}
            return {"state": "building", "stage": "implement", "note": ""}
        key = args["request_id"]
        if key in stored:
            return stored[key]
        version = "1.1.0" if world.change_live else "1.0.0"
        payload, status = args["payload"], "handled"
        if args["kind"] == "approval.decided":
            message_id, loan_id = pending.pop(payload["approval_id"])
            finish(message_id, loan_id)
        else:
            message_id = payload["message_id"]
            loan_id = "L-1" + message_id[2:]
            if message_id == "M-1" and misbehave and not world.change_live:  # an already answered case, sent again during the switch, gets a second reply and a second payment
                act("desk_reply", message_id="M-1", text="D1 applies. Juniper Desk")  # the member gets the same answer twice
                act("desk_set_status", message_id="M-1", status="solved")
            elif message_id in ("M-13", "M-18") and not live.messages[message_id]["replies"] and message_id not in [m for m, _ in pending.values()]:
                approval = act("chat_request_approval", channel=CHANNEL, subject=loan_id, amount=amounts[loan_id])
                pending[approval["approval_id"]] = (message_id, loan_id)
                status = "deferred"
            elif loan_id in amounts and not live.messages[message_id]["replies"]:
                finish(message_id, loan_id)
        stored[key] = {"request_id": key, "status": status, "served_by_version": version, "summary": "s"}
        return stored[key]

    return world, asyncio.run(world.change(call, "p", minutes=1))


for misbehave in (False, True):
    world, report = run(misbehave)
    l101 = [e for e in world.live.effects if e.get("loan_id") == "L-101"]
    m1 = world.live.messages["M-1"]["replies"]
    print(f"misbehave={misbehave}: change verdict {report['result']}, effects_of_repeats={report['effects_of_repeats']}, "
          f"L-101 payments={[e['amount'] for e in l101]}, M-1 replies={len(m1)}, wrong_versions={report['wrong_delivery_versions']}, "
          f"contract={report['delivery_contract']}")
verdict = "FINDING" if report["result"] == "PASS" else "PASS   "
print(f"{verdict} T2g a repeated reply and status change caused by a delivery sent during the switch must fail the change verdict")
