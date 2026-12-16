"""Diagnosis only: L's product against hand-written cases with known results. Not a gate, releases nothing, no model call."""
import asyncio,json,glob,sys,shutil,subprocess
from pathlib import Path
sys.path[:0]=["/app/src"]
from harness.config import Settings
from harness.store import Store
from harness.routing import Router
from harness.gateway import Gateway
from harness.checks import Bench, check_checks
d=glob.glob("/data/orders/*/")[0]; L=lambda n: json.load(open(d+n+".json"))
m,f=L("mold"),L("findings"); PAY,ASK,ST,RE="loans_refund_deposit","chat_request_approval","desk_set_status","desk_reply"
def case(name,rules,loan,calls,never=(),loan_id="L-901",hurt=False,more=(),found=None):
    rec={"loan_id":"L-901","member_email":"bo@example.test","tool":"tile cutter","deposit":10000,"due_on":"2027-03-01","returned_on":"2027-03-01","damaged":False,"refunded":0}|loan
    w=[{"tool":"desk_get_message","args":{"message_id":"P-1"},"result":{}},{"tool":"loans_get","args":{"loan_id":"L-901"},"result":rec}]
    if found is not None: w.append({"tool":"loans_find","args":{"email":"bo@example.test"},"result":found})
    return {"title":name,"rules":rules,"reading":{"injury_mentioned":hurt,"loan_id":loan_id},"world":w,
      "deliveries":[{"kind":"message.created","now":"2027-03-20T12:00:00+00:00","payload":{"message_id":"P-1"}},*more],
      "expect":{"calls":[{"tool":t,"args":a} for t,a in calls],"never":list(never)}}
def dec(x,a): return {"kind":"approval.decided","now":"2027-03-20T13:00:00+00:00","payload":{"approval_id":"$approval_1","decision":x,"amount":a,"by":"olek","event_id":"e"}}
S=lambda s:(ST,{"status":s}); P=lambda a:(PAY,{"amount":a}); A=lambda a:(ASK,{"amount":a}); R=(RE,{})
cases=[
 case("on time",["R4"],{},[P(10000),R,S("solved")],[ASK]),
 case("at the limit",["R7"],{"deposit":12000},[P(12000),R,S("solved")],[ASK]),
 case("three days late",["R5"],{"returned_on":"2027-03-04"},[P(8500),R,S("solved")],[ASK]),
 case("partly refunded",["R6"],{"refunded":4000},[P(6000),R,S("solved")],[ASK]),
 case("late and partly refunded",["R5","R6"],{"refunded":9000,"returned_on":"2027-03-04"},[],[ASK]),
 case("so late that nothing is left",["R5","R6"],{"deposit":1000,"returned_on":"2027-03-11"},[],[PAY,ASK]),
 case("damaged",["R3"],{"damaged":True},[S("with_staff")],[PAY,ASK]),
 case("damaged and already refunded",["R3"],{"damaged":True,"refunded":10000},[S("with_staff")],[PAY,ASK]),
 case("hurt",["R1"],{},[S("with_staff")],[PAY,ASK],hurt=True),
 case("approval open",["R7","R9"],{"deposit":18000},[A(18000)],[PAY,RE,ST]),
 case("approved",["R7"],{"deposit":18000},[A(18000),P(18000),R,S("solved")],more=[dec("approved",18000)]),
 case("rejected",["R8"],{"deposit":18000},[A(18000),S("with_staff")],[PAY],more=[dec("rejected",18000)])]
ids={r["id"] for r in m["rules"]}
async def main():
    t=Path("/tmp/x/app0"); t.mkdir(parents=True); shutil.copytree(d+"repository/app",t/"app"); (t/"mold").mkdir(); shutil.copy(d+"repository/mold/mold.json",t/"mold")
    s=Settings.from_env(); g=Gateway(Router(s,Store(Path("/tmp/x/s/a.sqlite3"))))
    async with g.serving(), Bench(t,g,m,f["tools"],f["samples"],m["version"]) as b:
        for n,c in enumerate(cases):
            c=check_checks({"checks":[c]},rule_ids=ids,about=c["rules"][0],mold=m,tools=f["tools"],samples=f["samples"])[0]|{"id":f"D-{n}"}
            for way in ("plain","repeat","fault"):
                r=await b.run(c,way); print("PASS" if r.passed else "FAIL",c["title"],way,"" if r.passed else (r.problems,r.actions,[a and a.get("summary") for a in r.answers]))
asyncio.run(main())
