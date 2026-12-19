"""Independent synthetic data for examiner fixture validation."""

import pytest

from harness.checks import check_checks, fill

READ, RECORD, PAY, APPROVE, REPLY = "inbox_get", "invoice_get", "payments_refund", "request_approval", "inbox_reply"


def tool(*names, changes=False):
    fields = {name: {"type": "integer" if name == "amount" else "string"} for name in names}
    if changes:
        fields["idempotency_key"] = {"type": "string"}
    return {"input_schema": {"required": list(fields), "properties": fields}}


TOOLS = {
    READ: tool("notice_id"), RECORD: tool("invoice_id"), PAY: tool("invoice_id", "amount", changes=True),
    APPROVE: tool("amount", changes=True), REPLY: tool("notice_id", changes=True),
}
MOLD = {
    "readings": [{"name": "invoice_id_provided", "type": "text"}],
    "events": [{"kind": "notice.created"}],
    "rules": [{"id": "R1", "text": "Pay the amount owed to the record holder, or ask them to identify their invoice."}],
    "order": ["R1"],
    "guards": [{"tool": PAY, "amount_field": "amount", "limit": 100, "approval_tool": APPROVE, "approval_amount_field": "amount"}],
}
NOTICE = {"notice_id": "N-100", "body": "Please refund invoice I-100.", "sender": {"email": "holder@example.test"}}
INVOICE = {"invoice_id": "I-100", "owner_email": "holder@example.test", "balance": 100}
OTHER = {"invoice_id": "I-200", "owner_email": "other@example.test", "balance": 100}


def fixture(tool_name, args, result):
    return {"tool": tool_name, "args": args, "result": result}


SAMPLES = [
    fixture(READ, {"notice_id": "N-100"}, NOTICE),
    fixture(RECORD, {"invoice_id": "I-100"}, INVOICE),
    fixture(RECORD, {"invoice_id": "I-200"}, OTHER),
]


def scenario(notice_id="N-100", invoice=INVOICE, notice=None, target=None, action=PAY):
    world = [fixture(RECORD, {"invoice_id": invoice["invoice_id"]}, invoice.copy())]
    if notice is not None:
        world.append(fixture(READ, {"notice_id": notice_id}, notice))
    arguments = {"amount": 100, "invoice_id": target or invoice["invoice_id"]} if action == PAY else (
        {"amount": 150} if action == APPROVE else {"notice_id": notice_id})
    return {
        "rules": ["R1"], "reading": {"invoice_id_provided": invoice["invoice_id"]},
        "deliveries": [{"kind": "notice.created", "now": "2027-03-10T12:00:00Z", "payload": {"notice_id": notice_id}}],
        "world": world, "expect": {"calls": [{"tool": action, "args": arguments}]},
    }


def checked(check, tools=TOOLS):
    return check_checks({"checks": [check]}, rule_ids={"R1"}, about="R1", mold=MOLD, tools=tools, samples=SAMPLES)[0]


def test_a_known_event_uses_its_own_discovery_record():
    result = checked(scenario())
    assert next(item["result"] for item in result["world"] if item["tool"] == READ) == NOTICE


def test_a_complete_synthetic_event_can_declare_its_own_relationship():
    notice = {"notice_id": "N-200", "body": "Please refund I-200.", "sender": {"email": "other@example.test"}}
    assert checked(scenario("N-200", OTHER, notice))["world"][-1]["result"] == notice


@pytest.mark.parametrize("notice, reason", [
    (None, "event record has no matching discovery result"),
    ({"notice_id": "N-200", "body": "Please refund I-200."}, "sender is missing"),
])
def test_an_unseen_event_never_gets_another_message_or_sender(notice, reason):
    with pytest.raises(ValueError, match=reason):
        checked(scenario("N-200", OTHER, notice))


@pytest.mark.parametrize("action", [PAY, APPROVE])
def test_a_message_about_someone_elses_invoice_cannot_expect_money(action):
    notice = NOTICE | {"body": "Please refund invoice I-200."}
    with pytest.raises(ValueError, match="does not establish that the message sender owns the target record"):
        checked(scenario(invoice=OTHER, notice=notice, action=action))


def test_a_negative_case_keeps_the_foreign_id_and_the_actual_sender():
    notice = NOTICE | {"body": "Please refund invoice I-200."}
    check = scenario(invoice=OTHER, notice=notice, action=REPLY)
    check["expect"]["never"] = [PAY, APPROVE]
    result = checked(check)
    assert result["reading"]["invoice_id_provided"] == "I-200" and result["world"][1]["result"] == notice


def test_a_negative_case_can_model_a_missing_event_record_explicitly():
    check = scenario("N-missing", action=REPLY)
    check["world"].append({"tool": READ, "args": {"notice_id": "N-missing"}, "error": "not_found"})
    assert checked(check)["world"][-1]["error"] == "not_found"


def test_a_reading_cannot_replace_a_different_id_written_in_the_message():
    with pytest.raises(ValueError, match="reading names a different business record"):
        checked(scenario(invoice=OTHER, notice=NOTICE.copy(), action=REPLY))


def test_a_lookup_cannot_return_a_record_with_a_different_id():
    check = scenario()
    check["world"][0]["result"] = OTHER.copy()
    with pytest.raises(ValueError, match="result identifies a different record"):
        checked(check)


def test_overlapping_fixtures_must_not_shadow_different_results():
    check = scenario()
    check["world"].append({"tool": RECORD, "args": {}, "error": "not_found"})
    with pytest.raises(ValueError, match="overlapping world fixtures"):
        checked(check)


def test_a_list_entry_is_completed_only_by_its_own_identity():
    rows = [{"invoice_id": "I-100"}, {"invoice_id": "I-200"}, {"invoice_id": "I-300"}]
    fill([INVOICE, OTHER], rows)
    assert rows == [INVOICE, OTHER, {"invoice_id": "I-300"}]


def test_changing_the_sender_does_not_import_the_old_records_text():
    notice = {"notice_id": "N-100", "sender": {"email": "other@example.test"}}
    with pytest.raises(ValueError, match="body is missing"):
        checked(scenario(invoice=OTHER, notice=notice))


@pytest.mark.parametrize(("container", "missing", "words"), [
    ("message", "body", "Please refund invoice I-100 today."),
    ("message", "body", ""),
    ("message", "body", "Please refund invoice I-100."),
    ("outer", "message.content", "Please refund invoice I-100 today."),
])
def test_a_changed_message_does_not_copy_stale_text_aliases(container, missing, words):
    sample = NOTICE | {"body": "An old message.", "message": {"content": NOTICE["body"]}}
    samples = [fixture(READ, {"notice_id": "N-100"}, sample), *SAMPLES[1:]]
    notice = {"notice_id": "N-100", "message": {"content": words}} if container == "message" else {
        "notice_id": "N-100", "body": words}
    options = dict(rule_ids={"R1"}, about="R1", mold=MOLD, tools=TOOLS, samples=samples)
    with pytest.raises(ValueError, match=f"incomplete or invalid result of {READ}: ") as error:
        check_checks({"checks": [scenario(notice=notice)]}, **options)
    assert f"{missing} is missing" in str(error.value)
    assert "identifier was provided" not in str(error.value)
    assert sample["body"] == "An old message." and sample["message"]["content"] == NOTICE["body"]


def test_the_examiner_can_complete_both_aliases_after_the_fixture_feedback():
    sample = NOTICE | {"message": {"content": NOTICE["body"]}}
    samples = [fixture(READ, {"notice_id": "N-100"}, sample), *SAMPLES[1:]]
    words = "Please refund invoice I-100 today."
    notice = {"notice_id": "N-100", "body": words, "message": {"content": words}}
    result = check_checks({"checks": [scenario(notice=notice)]}, rule_ids={"R1"}, about="R1",
                          mold=MOLD, tools=TOOLS, samples=samples)[0]["world"][1]["result"]
    assert result == notice | {"sender": NOTICE["sender"]}


def test_explicitly_missing_ownership_cannot_support_a_positive_check():
    notice = NOTICE | {"body": "Please refund I-200.", "sender": {"email": "other@example.test"}}
    with pytest.raises(ValueError, match="does not establish that the message sender owns"):
        checked(scenario(invoice=OTHER | {"owner_email": None}, notice=notice))


def test_single_record_map_never_seeds_an_unrelated_key():
    supplied = {"I-300": {"balance": 10}}
    fill({"I-100": INVOICE}, supplied)
    assert supplied == {"I-300": {"balance": 10}}


def test_an_unmentioned_identifier_cannot_be_claimed_as_provided():
    notice = NOTICE | {"body": "Please help with my balance."}
    with pytest.raises(ValueError, match="identifier was provided but the message fixture does not contain it"):
        checked(scenario(notice=notice))


def test_a_related_case_does_not_stand_in_for_a_missing_payment_target():
    notice = NOTICE | {"case_id": "C-100", "body": "Please help with case C-100."}
    check = scenario(notice=notice, target="I-200")
    check["reading"] = {}
    check["world"][0] = fixture("case_get", {"case_id": "C-100"}, {"case_id": "C-100", "owner_email": "holder@example.test"})
    with pytest.raises(ValueError, match="expected target has no matching business-record fixture"):
        checked(check, TOOLS | {"case_get": tool("case_id")})
