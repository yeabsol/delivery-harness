from harness.approvals import approval_unit, convert, service_unit
from harness.consent import currency_in


def test_generic_minor_unit_examples_do_not_imply_sterling():
    def tool(description):
        return {"input_schema": {"properties": {"idempotency_key": {}, "amount": {"description": description}}}}

    tools = {"payments_refund": tool("Minor units (pence, cent)."),
             "teamchat_request_approval": tool("Minor units."), "billing_charge": tool("Pence.")}
    terms = ["All amounts are in euros."]
    pay = service_unit("payments_refund", "amount", tools, terms, explicit=True)
    ask = approval_unit("teamchat_request_approval", "amount", pay, tools, terms)
    assert pay == ask == (True, "EUR")
    assert convert(30000, ask, pay) == 30000
    assert convert(300, (False, "EUR"), pay) == 30000
    assert convert(30000, (True, "GBP"), pay) is None
    assert service_unit("billing_charge", "amount", tools, terms, explicit=True) == (True, "GBP")
    assert currency_in({"refundCurrencyCode": "eur"}) == "EUR"
    assert currency_in({"currency": "EUR", "refundCurrencyCode": "GBP"}) is None

def test_interview_stops_after_two_repeated_replies_and_reaches_four_people(tmp_path):
    import asyncio
    from test_shared_improvements import Talk, desk

    class Repeats(Talk):
        async def call(self, tool, arguments):
            answer = await super().call(tool, arguments)
            if arguments["persona_id"] == "p0" and arguments["question"] != "a":
                return {"answer": "Same answer as before."}
            return answer

    talk = Repeats()
    _, discovery = desk(tmp_path, talk, team=4)
    discovery.findings.view["personas"][-1]["suggested_questions"] = []
    asyncio.run(discovery.survey())
    asyncio.run(discovery._ask_all([("p0", "A!", ""), ("p0", "c", ""), ("p0", "d", "")]))
    assert {person for person, _ in talk.asked} == {"p0", "p1", "p2", "p3"}
    assert [question for person, question in talk.asked if person == "p0"] == ["a", "b", "c"]


def test_review_outage_removes_the_unverified_check_from_app_evaluation(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from harness import pipeline
    from harness.models import ModelError

    class ExaminerUnavailable:
        def __init__(self, *args):
            pass

        async def look_again(self, *args, **kwargs):
            raise ModelError("timeout")

    monkeypatch.setattr(pipeline, "Examiner", ExaminerUnavailable)
    pipe = SimpleNamespace(router=None, bundled=False)
    checks = {"R5": [{"id": "R5-1", "rules": ["R5"]}, {"id": "R5-2", "rules": ["R5"]}]}
    results = [SimpleNamespace(check_id="R5-2", passed=False, way="plain")]
    audit = []
    assert asyncio.run(pipeline.Pipeline._look_again(pipe, {}, SimpleNamespace(tools={}, samples=[]), checks, results, audit, None))
    assert [check["id"] for check in checks["R5"]] == ["R5-1"]
    assert audit[0]["outcome"] == "review_unavailable"
    assert audit[0]["before"]["id"] == "R5-2"


def test_explicit_safety_status_open_is_required():
    from harness.checks import missing_required_states

    mold = {"rules": [{"id": "R6", "text": "Route the ticket to a person, set status to open, and post an alert."}]}
    tools = {"helpdesk_set_status": {"input_schema": {"properties": {
        "status": {"enum": ["pending", "open"]}, "idempotency_key": {}}}}}
    assert missing_required_states(mold, tools, "R6", []) == ["open"]
    checks = [{"rules": ["R6"], "expect": {"calls": [{"tool": "helpdesk_set_status", "args": {"status": "open"}}]}}]
    assert not missing_required_states(mold, tools, "R6", checks)

def test_examiner_uses_the_other_strong_provider_after_overload(tmp_path):
    import asyncio
    from harness.config import Settings
    from harness.routing import Router
    from test_pipeline import Clock, Provider, store_in

    settings = Settings(gemini_api_key="synthetic", groq_api_key="synthetic",
                        builder_model="gemini:gemini-3.6-flash",
                        examiner_model="gemini:gemini-3.1-flash-lite")
    provider = Provider({"openai/gpt-oss-120b": 503})
    clock = Clock()
    router = Router(settings, store_in(tmp_path), transport=provider, clock=clock, sleep=clock.sleep)
    answer = asyncio.run(router.complete("examine", "check", max_tokens=100))
    assert provider.asked == ["openai/gpt-oss-120b", "gemini-3.8-flash"]
    assert answer.requested_model == "gemini-3.8-flash"
