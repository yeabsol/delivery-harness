from harness.checks import Result, add_event_records, base_records
from harness.pipeline import Folder, Pipeline


ORDER = {"input_schema": {"required": ["order_id"], "properties": {"order_id": {"type": "string"}}}}


def test_event_order_requires_a_fixture_even_without_a_successful_sample():
    tools = {"orders_get": ORDER, "payments_get": ORDER}
    check = {"deliveries": [{"kind": "ticket.created", "payload": {"ticket_id": "T-1", "order_id": "O-1"}}]}
    assert add_event_records(check, tools, [], {}) == [
        "orders_get: event record has no matching discovery result; provide a complete world fixture or an explicit lookup error"
    ]
    check["world"] = [{"tool": "orders_get", "args": {"order_id": "O-1"}, "error": "not_found"}]
    assert not add_event_records(check, tools, [], {})


def test_event_order_uses_matching_discovery_only():
    tools = {"orders_get": ORDER}
    samples = [{"tool": "orders_get", "arguments": {"order_id": "O-1"}, "result": {"order_id": "O-1"}}]
    check = {"deliveries": [{"payload": {"order_id": "O-1"}}]}
    assert not add_event_records(check, tools, samples, base_records(samples))
    assert check["world"][0]["result"] == {"order_id": "O-1"}
    unknown = {"deliveries": [{"payload": {"order_id": "O-2"}}]}
    assert add_event_records(unknown, tools, samples, base_records(samples))
    assert unknown["world"] == []


def test_missing_lookup_quarantines_the_entire_check_and_keeps_the_review_record(tmp_path):
    folder = Folder(tmp_path, "run")
    checks = {"R6": [{"id": "R6-1"}, {"id": "R6-2"}]}
    incomplete = Result("R6-1", ["R6"], "plain", False, missing=["orders_get()"])
    other_mode = Result("R6-1", ["R6"], "repeat", True)
    valid = Result("R6-2", ["R6"], "plain", True)
    assert Pipeline._exclude_missing_fixtures(folder, checks, [incomplete, other_mode, valid]) == [valid]
    assert checks == {"R6": [{"id": "R6-2"}]}
    refusal, = folder.read("refused-checks")
    assert refusal["outcome"] == "missing_fixture" and refusal["about"] == "R6"
    assert refusal["problems"] == ["Missing lookup fixture: orders_get()"]
    assert len(refusal["runs"]) == 2
