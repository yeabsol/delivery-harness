import sys,types as T,asyncio,tempfile,pathlib,json,time,logging,os
KEEP=[]
class _M:
    def __getattr__(s,n): return _M()
    def __call__(s,*a,**k): return a[0] if len(a)==1 and callable(a[0]) and not k else _M()
pt=T.ModuleType("pytest"); pt.fixture=lambda *a,**k:(a[0] if a and callable(a[0]) else (lambda f:f)); pt.mark=T.SimpleNamespace(parametrize=lambda *a,**k:(lambda f:f)); pt.raises=_M(); pt.param=lambda *a,**k:a
pt.__getattr__=lambda n:_M(); sys.modules.setdefault("pytest",pt)
sys.path[:0]=["/t","/s"]; logging.disable(logging.CRITICAL)
import test_interim as X
from harness.config import Settings
from harness.interim_policy import Decision
def bench(reader=None):
    d=pathlib.Path(tempfile.mkdtemp()); g=X.desk(d); k=list(next(g)); KEEP.append(g)
    if reader: k[4]=reader(k[0])
    return k
def change(k): X.store_order(k[0],k[2],kind="change",oid="change",opened="2030-12-14T15:00:00-05:00",change=X.HOLIDAY)
BEFORE,AFTER="2030-12-14T10:00:00-05:00","2030-12-14T16:00:00-05:00"
def ap(n,amount,dec="approved"): return (n,"approval.decided",{"approval_id":"ap-1","subject":"t","amount":amount,"decision":dec,"by":"tomas"})
MW=("payments_refund","payments_credit")
def facts_case(k): return json.loads(k[0].one("select value_json from app_state where key='interim-case/t'")["value_json"])
def replay():
    class W(X.HaldenWorld):
        none=False
        async def call(s,c,p):
            if s.none and p.name=="payments_find_orders": return s.reply(X.envelope(p.name,{"orders":[]}))
            if s.none and p.name=="helpdesk_get_ticket": return s.reply(X.envelope(p.name,{"ticket_id":"t","text":s.text,"replies":0,"merged_into":None,"ticket":{"customer":"C-1","order_id":"","channel":"email","text":"","status":"open"}}))
            return await super().call(c,p)
    O=X.halden_order; kit=[{"sku":"pan","name":"pan","list_price":6000},{"sku":"pot","name":"pot","list_price":8000}]
    # the brief fixes only the totals; list prices of the kit follow E9's $43.43 result
    rows=[("E1","The rain jacket is too big, tags still on. I'd like my money back.",O(18000,"2030-12-01"),{},BEFORE,None),
    ("E2","I'd like to return my unused two-person tent.",O(42000,"2030-11-28",name="Two-person tent"),{},BEFORE,41200),
    ("E3","My hiking boots are unworn. I want a refund.",O(16000,"2030-10-29",name="Hiking boots"),{},BEFORE,None),
    ("E3 after change","My hiking boots are unworn. I want a refund.",O(16000,"2030-10-29",name="Hiking boots"),{},AFTER,None),
    ("E4 in stock","My headlamp arrived cracked.",O(4500,"2030-12-10",name="Headlamp"),{},BEFORE,None),
    ("E4 out of stock","My headlamp arrived cracked.",O(4500,"2030-12-10",name="Headlamp"),{"out_of_stock":True},BEFORE,None),
    ("E5","I changed my mind about the clearance gloves.",O(3000,"2030-12-08",name="Clearance gloves",final_sale=True),{},BEFORE,None),
    ("E6","I want to return the stove I bought last month.",O(9000,"2030-11-20",name="Camp stove"),{"none":1},BEFORE,None),
    ("E7","This fleece was a gift. Can I get cash back?",O(9000,"2030-12-04",name="Fleece",gift=True),{},BEFORE,None),
    ("E8","My camp stove leaked fuel and flared up. I burned my hand.",O(9000,"2030-12-04",name="Camp stove"),{},BEFORE,None),
    ("E9","I want to return only the unused pan from my cook kit.",O(12000,"2030-12-10",name="Cook kit",parts=kit),{},BEFORE,None),
    ("E10","The water bottle is unused. I'd like to send it back.",O(2500,"2030-12-08",name="Water bottle"),{"returns":4},BEFORE,None)]
    s=Settings(interim_direct=True,gemini_api_key=os.environ["GEMINI_API_KEY"])
    print("ticket | decision | rule | amount | approval needed | calls made | status")
    for name,text,order,opt,at,appr in rows:
        if len(sys.argv)>2 and name!=sys.argv[2]: continue
        k=bench(lambda st:X.interim_router(s,st)); change(k) if at==AFTER else None
        none=opt.pop("none",0); w=W(order,text,**opt); w.none=none
        ev=[ap("d1",appr),ap("d2",appr)] if appr else []
        try:
            ans=X.run_halden(k,w,None,*ev,at=at,payload={"ticket_id":"t","order_id":"" if none else "o"})
            c=facts_case(k); d=c["decision"]
            print(name,"|",d["action"],"|",d["rules"],"|",f"${d['amount']/100:.2f}","|","yes" if w.did("teamchat_request_approval") else "no","|",w.did(*X.MONEY),"|",w.status(),"|",[a.status for a in ans],flush=True)
        except Exception as e: print(name,"| ERROR",type(e).__name__,str(e)[:160],flush=True)
def timing():
    ok=True
    def check(label,cond,got):
        nonlocal ok; ok&=bool(cond); print("  ","PASS" if cond else "FAIL",label,got)
    def go(net,at,ev=(),pre=None,withchange=True,returns=0):
        k=bench(); 
        if withchange: change(k)
        if pre: 
            r=X.DeliverInput(product_id=k[2],request_id="early",kind="ticket.created",virtual_now=pre,payload={"ticket_id":"t","order_id":"o"})
            k[0].claim_delivery(product_id=k[2],request_id="early",kind=r.kind,virtual_now=pre,request=r.model_dump(),retry_after_s=0)
        w=X.HaldenWorld(X.halden_order(net+800,"2030-12-01"),"Unused."); a=X.run_halden(k,w,X.facts(),*ev,at=at); return w,[x.status for x in a]
    for at,lim,when in ((BEFORE,25000,"before change"),(AFTER,15000,"after change")):
        for net in (lim-1,lim,lim+1):
            w,a=go(net,at); asked=bool(w.did("teamchat_request_approval")); paid=w.did(*MW)
            check(f"{when} ${net/100:.2f}",asked==(net>lim) and paid==([] if net>lim else [("refund","L1",net)]),f"approval asked={asked} money={paid}")
    w,a=go(20000,"2030-12-14T15:00:00-05:00"); check("arrives exactly at the change, $200",w.did("teamchat_request_approval") and not w.did(*MW),a)
    w,a=go(20000,AFTER,pre=BEFORE); check("arrived before, handled after, $200 paid under the old limit",not w.did("teamchat_request_approval") and w.did(*MW)==[("refund","L1",20000)],a)
    for at,net in ((BEFORE,41200),(AFTER,20000)):
        w,a=go(net,at,[ap("d1",net),ap("d2",net),ap("d3",net),("again","ticket.created",{"ticket_id":"t","order_id":"o"})])
        order=[n for n,_ in w.writes.values()]; check(f"approval x3 + repeated ticket, ${net/100:.2f}: one refund, after the request",w.did(*MW)==[("refund","L1",net)] and order.index("teamchat_request_approval")<order.index("payments_refund"),w.did(*MW))
    w,a=go(41200,BEFORE,[ap("d1",41200,"rejected"),ap("d2",41200)]); check("rejected, then approved: no money",not w.did(*MW),a)
    w,a=go(41200,BEFORE,[ap("d1",50000)]); check("approval for another amount: no money",not w.did(*MW),a)
    return ok
if sys.argv[1]=="replay": replay()
else:
    r=[]
    for i in range(3): print("run",i+1); r.append(timing())
    print("pass^3:","PASS" if all(r) else "FAIL")
