"""The corrected harness against rehearsal K's saved evidence. No model call, no change to the evidence."""
import copy,glob,json,sys
sys.path[:0]=["/app/src"]
from harness.checks import check_checks, Result
from harness.mold import check_order
from harness.pipeline import _report, _unmoved
d=glob.glob("/data/orders/*/")[0]; L=lambda n: json.load(open(d+n+".json"))
m,f,checks,gates=L("mold"),L("findings"),L("checks"),L("gates")
ids={r["id"] for r in m["rules"]}
def verdict(c):
    try: check_checks({"checks":[copy.deepcopy(c)]},rule_ids=ids,about=c["rules"][0],mold=m,tools=f["tools"],samples=f["samples"]); return "accepted"
    except ValueError as e: return "REFUSED: "+str(e)[:330]
print("1. MOLD:", check_order(m))
print("2. THE FOUR CHECKS THAT FAILED")
for g in checks.values():
    for c in g:
        if c["id"] in gates[-1]["failed_checks"]:
            print("  ",c["id"],"as written:",verdict(c))
            x=copy.deepcopy(c); r=x.setdefault("reading",{})
            for y in m["readings"]:
                if y["type"]=="yes_no" and r.get(y["name"]) is None: r[y["name"]]=y["name"]=="wants_deposit_refund"
            print("  ",c["id"],"with every fact stated:",verdict(x))
print("3. REPORT TO THE BUILDER\n"+_report(m,[Result(**r) for r in L("results-5")],checks,f["tools"]))
print("4. STOPS AFTER", next(n for n in range(1,6) if _unmoved([g|({"fix_issue":"x"}) for g in gates[:n]],L("corrections"))),"rounds instead of",len(gates))
