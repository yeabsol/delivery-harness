"""Rehearsal L's 25 saved checks under the new consistency rules. Offline, no model call. Run in the test image:
docker run --rm -i --network none trp2-harness:test python - < evidence/friday-preparation/rehearsal_l_checks.py"""
import json
import sys
sys.path.insert(0, "/app/src")
from harness.checks import check_checks  # noqa: E402

L = json.load(open("/app/tests/fixtures/rehearsal_l.json"))
accepted, refused = [], 0
for group in L["checks"].values():
    for check in (c for c in group if not c.get("builtin")):
        about = check["id"].partition("-")[0]
        about = about if about in check["rules"] else check["rules"][0]
        try:
            accepted += check_checks({"checks": [check]}, rule_ids={r["id"] for r in L["mold"]["rules"]}, about=about, mold=L["mold"],
                                     tools=L["tools"], samples=L["samples"], others=accepted)
            print(check["id"], "accepted")
        except ValueError as error:
            refused += 1
            print(check["id"], "REFUSED:", str(error)[:260])
print(len(accepted), "accepted,", refused, "refused")
