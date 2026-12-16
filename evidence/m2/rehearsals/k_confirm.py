import asyncio,json,glob,sys,shutil,copy
from pathlib import Path
sys.path[:0]=["/app/src"]
from harness.config import Settings
from harness.store import Store
from harness.routing import Router
from harness.gateway import Gateway
from harness.checks import Bench
d=glob.glob("/data/orders/*/")[0]; L=lambda n: json.load(open(d+n+".json"))
m,f=L("mold"),L("findings"); checks=[c for v in L("checks").values() for c in v if not c.get("builtin")]
bad=set(L("gates")[-1]["failed_checks"]); yes=[r["name"] for r in m["readings"] if r["type"]=="yes_no"]
print("checks",len(checks),"that leave out a yes/no fact:",[(c["id"],[y for y in yes if (c.get("reading") or {}).get(y) is None]) for c in checks if any((c.get("reading") or {}).get(y) is None for y in yes)])
async def main():
    t=Path("/tmp/x/app0"); t.mkdir(parents=True); shutil.copytree(d+"repository/app",t/"app"); (t/"mold").mkdir(); shutil.copy(d+"repository/mold/mold.json",t/"mold")
    s=Settings.from_env(); store=Store(Path("/tmp/x/s/a.sqlite3")); g=Gateway(Router(s,store))
    async with g.serving(), Bench(t,g,m,f["tools"],f["samples"],m["version"]) as b:
        for c in checks:
            if c["id"] not in bad: continue
            print(c["id"],"as written:",(await b.run(c,"plain")).passed)
            x=copy.deepcopy(c); r=x.setdefault("reading",{})
            for y in yes:
                if r.get(y) is None: r[y]= y=="wants_deposit_refund"
            print(c["id"],"with every yes/no fact stated:",(await b.run(x,"plain")).passed)
GW=True
asyncio.run(main())
