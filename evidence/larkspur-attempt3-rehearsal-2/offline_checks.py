import asyncio,json,sys,tempfile,shutil
from pathlib import Path
from harness.checks import Bench
from harness.config import Settings
from harness.gateway import Gateway
from harness.routing import Router
from harness.store import Store
O=Path('/ev/larkspur-attempt3-rehearsal-2/orders/local-recorded-order'); L=lambda n:json.loads((O/n).read_text(encoding='utf8'))
async def main():
    t=Path(tempfile.mkdtemp()); b=t/'b'; shutil.copytree(O/'repository/app',b/'app'); m=L('mold.json')
    (b/'mold').mkdir(); (b/'mold/mold.json').write_text(json.dumps(m),encoding='utf8')
    f=L('findings.json'); s=Store(t/'s.sqlite3'); g=Gateway(Router(Settings(),s))
    async with g.serving(), Bench(b,g,m,f['tools'],f['samples'],'1.0.0') as bench:
        for group in L('checks.json').values():
            for c in group:
                if c.get('builtin') or len(sys.argv)>1 and c['id'] not in sys.argv[1:]: continue
                r=await bench.run(c,'plain')
                print(c['id'],'PASS' if r.passed else 'FAIL',c['title'][:60],'|',json.dumps(r.problems,ensure_ascii=False)[:420],'|',r.missing,'|',json.dumps(r.answers)[:260])
                if len(sys.argv)>1: print(json.dumps({k:c[k] for k in('world','deliveries','reading','expect')},ensure_ascii=False)[:3500]); print('ACTIONS',json.dumps(r.actions)[:1500])
asyncio.run(main())
