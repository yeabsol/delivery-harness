
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from test_review_880612e import Desk, LIMIT
from test_pipeline import PAY, ASK, TOOLS, Services
from harness.consent import note_terms
from harness.gateway import Refusal
from harness.mold import Guard

name = "loans_credit"
schema = deepcopy(TOOLS)
schema[name] = deepcopy(schema[PAY])
schema[name]["description"] = "Credit the loan in USD cents."

class World(Services):
    async def schemas(self):
        return schema

    async def act(self, tool, arguments, key):
        if tool == name:
            print("CREDIT SENT", arguments, key)
            return {"credit_id": "credit-" + arguments["loan_id"], "credit_status": "settled", "amount": arguments["amount"]}
        return await super().act(tool, arguments, key)

with TemporaryDirectory() as root:
    service = World()
    old = Desk(Path(root), LIMIT, version="1", services=service)
    note_terms(old.instance)
    old.event("old-origin", message_id="A", loan_id="L-A")
    new = Desk(None, LIMIT, Guard(name, "amount", 1000, ASK, "amount", "USD"), version="2", services=service, store=old.store)
    new.event("old-event", message_id="A", loan_id="L-A")
    new.event("new-event", message_id="B", loan_id="L-B")
    for event, loan in (("old-event", "L-A"), ("new-event", "L-A"), ("new-event", "L-B")):
        try:
            answer = new.act(name, event + "/" + loan, event, loan_id=loan, amount=900)
            print("OUTCOME", event, loan, answer)
        except Refusal as error:
            print("HELD", event, loan, error.code, error.message)

