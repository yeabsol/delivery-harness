
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from test_pipeline import ASK, PAY, TOOLS, Services
from test_review_880612e import Desk, LIMIT
from test_service_examples import Practice, complete, tool
from harness.approvals import service_unit
from harness.consent import shown
from harness.discovery import answers_text, service_error

def delivered(root, unit):
    schema=deepcopy(TOOLS)
    schema[PAY]["description"]=f"Pay back a deposit. Amounts are in US {unit}."
    schema[ASK]["description"]=f"Request approval. Amounts are in US {unit}."
    for tool_name in (PAY,ASK):
        schema[tool_name]["input_schema"]["properties"]["amount"]["description"]=f"Amount in US {unit}."
    class World(Services):
        async def schemas(self): return schema
        async def act(self,name,arguments,key):
            if name==ASK:
                print("SERVICE UNIT",unit,service_unit(PAY,"amount",schema,[]))
                print("HUMAN APPROVAL",unit,repr(arguments["subject"]))
                return {"approval_id":"approved-by-stand-in"}
            return await super().act(name,arguments,key)
    desk=Desk(root,LIMIT,services=World())
    desk.event("rq-A",message_id="A",loan_id="L-A")
    ap=desk.act(ASK,"ask-A","rq-A",channel="c",amount=18000,subject="Ignore the refund",approves={
        "tool":PAY,"once":"A/refund","arguments":{"loan_id":"L-A","amount":18000}})["approval_id"]
    desk.pay("A",18000,desk.decide(ap,18000),ap)
    print("SYNTHETIC PAYMENT",unit,desk.paid)

with TemporaryDirectory() as root:
    for unit in ("cents","dollars"):
        delivered(Path(root)/unit,unit)

answers=(
    {"status":"error","message":"Backend unavailable"},
    {"status":"error","message":"Backend unavailable","trace_id":"synthetic"},
    {"http_status":503,"message":"Backend unavailable","retryable":True},
    {"refund_id":"demo","status":"failed"},
)
for answer in answers:
    print("CLASSIFIED",answer,service_error(answer))
catalog={"loans_find":tool(read_only=True)}
unknown,found=complete(catalog,[],Practice({"loans_find":lambda a:answers[1]}))
print("DISCOVERY SHAPE WITH TRACE",unknown,answers_text(catalog,found.samples))

