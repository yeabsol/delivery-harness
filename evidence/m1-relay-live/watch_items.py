"""Prints the structure of each relay item while the harness still holds it. Opens the inbox read-only.
Names and types only. Values are shown only for a few top-level fields that cannot hold a secret. Ends after the kind given."""
import json, sqlite3, sys, time
SAFE = {"kind", "tool", "type", "deadline", "sent_wall_ms", "contract_version"}
def structure(value, name="", top=False):
    if isinstance(value, dict):
        return {k: structure(v, k if top else "") for k, v in value.items()}
    if isinstance(value, list):
        return [structure(v) for v in value[:1]]
    return f"{type(value).__name__}: {value}" if name in SAFE else type(value).__name__
path, until, seconds = sys.argv[1], sys.argv[2], float(sys.argv[3])
db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
known = {r[0] for r in db.execute("SELECT message_id FROM messages")}
shown, end = set(), time.time() + seconds
print(json.dumps({"watching": True, "messages before": len(known)}), flush=True)
while time.time() < end:
    for mid, kind, item, reply, settled, received, at in db.execute("SELECT * FROM messages"):
        if mid in known: continue
        if item and mid not in shown:
            shown.add(mid); print(json.dumps({"received_at": received, "item": structure(json.loads(item), top=True)}), flush=True)
        if settled:
            known.add(mid)
            print(json.dumps({"kind": kind, "structure captured": mid in shown, "settled_as": settled, "received_at": received, "settled_at": at,
                              "reply": structure(json.loads(reply))}), flush=True)
            if kind == until: sys.exit(0)
    time.sleep(0.01)
print(json.dumps({"ended": "no such message in time"}))
