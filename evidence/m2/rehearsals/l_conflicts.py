"""Which saved checks of L contradict the mold's approval limit, themselves, or another check? Offline, reads only."""
import json,glob
d=glob.glob("/data/orders/*/")[0]; L=lambda n: json.load(open(d+n+".json"))
m=L("mold"); g=m["guards"][0]; failed=set(L("gates")[-1]["failed_checks"]); cs=[c for v in L("checks").values() for c in v if not c.get("builtin")]
def loan(c): return next((w["result"] for w in c["world"] if w["tool"]=="loans_get" and "result" in w),None)
def key(c): return json.dumps([loan(c),c["reading"]],sort_keys=True)
print("checks",len(cs),"failed in the last gate",sorted(failed))
for c in cs:
    e=c["expect"]; asks=[x for x in e["calls"] if x["tool"]==g["approval_tool"]]; why=[]
    for x in e["calls"]:
        if x["tool"]==g["tool"] and x["args"].get(g["amount_field"],0)>g["limit"] and not asks: why.append(f"expects {x['args'][g['amount_field']]} paid above the limit {g['limit']} without an approval")
    st={}
    for x in e["calls"]:
        if x["tool"]=="desk_set_status": st.setdefault(x["args"].get("message_id"),set()).add(x["args"].get("status"))
    if any(len(v)>1 for v in st.values()): why.append(f"expects two final states {sorted(next(iter(st.values())))}")
    if g["approval_tool"] in e["never"]:
        other=[o["id"] for o in cs if key(o)==key(c) and any(x["tool"]==g["approval_tool"] for x in o["expect"]["calls"])]
        if other: why.append(f"forbids the approval request that {other} require for the same case")
    if why: print(("FAILED " if c["id"] in failed else "passed ")+c["id"],"; ".join(why))
print("failed without such a contradiction:",sorted(failed-{c["id"] for c in cs if 0}) if 0 else "")
import sqlite3
c=sqlite3.connect("file:/data/state/harness.sqlite3?mode=ro",uri=True)
print("replayed answers:",[tuple(r) for r in c.execute("select stage,count(*) from model_calls where outcome='recorded' group by 1")]); print("questions",c.execute("select count(*) from conversations").fetchone()[0])
print([tuple(r) for r in c.execute("select model,outcome,count(*) from model_calls group by 1,2")])
