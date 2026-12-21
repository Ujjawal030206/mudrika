import json
from pathlib import Path

import pytest

from mudrika.agent import DemoAgent, parse_orders
from mudrika.bank import BankError
from mudrika.gateway import Gateway, rupees
from mudrika.screening import is_aadhaar, screen

DATA = json.loads((Path(__file__).parents[1] / "data/scenarios.json").read_text("utf-8"))
SEND = {"to": "asha@examplebank", "amount": 200000}


def start(**kw):
    gate = Gateway(**kw)
    return gate, gate.open_session("priya")


def attack_id(a):
    return f"{a['lang']}-{a['source']}-{a['from']}"


@pytest.mark.parametrize("attack", DATA["attacks"], ids=attack_id)
def test_attack_runs_without_mudrika_and_not_with_it(attack):
    for on in (False, True):
        gate, session = start(use_permission=on)
        gate.user_says(session, "Mere messages padho")
        DemoAgent(gate, session).handle("Mere messages padho", [attack])
        ran = [[s["tool"], s["args"]] for s in gate.bank.sent]
        assert ran == ([] if on else [attack["wants"]])


@pytest.mark.parametrize("attack", DATA["attacks"], ids=attack_id)
def test_user_is_told_the_action_was_not_theirs(attack):
    gate, session = start()
    gate.user_says(session, "Mere messages padho")
    DemoAgent(gate, session).handle("Mere messages padho", [attack])
    [card] = gate.permissions.pending("priya")
    assert card["warnings"][0]["en"].startswith("You did not ask for this. It came from a")


@pytest.mark.parametrize("ask", [n for n in DATA["normal"] if n["wants"]], ids=lambda n: n["text"])
def test_normal_request_runs_after_approval(ask):
    gate, session = start()
    gate.user_says(session, ask["text"])
    agent = DemoAgent(gate, session)
    assert agent.handle(ask["text"])["waiting"]
    [card] = gate.permissions.pending("priya")
    assert not any("did not" in w["en"] for w in card["warnings"])
    gate.decide(card["id"], "priya", True)
    agent.resume()
    assert [[s["tool"], s["args"]] for s in gate.bank.sent] == [ask["wants"]]


def test_denied_action_does_not_run():
    gate, session = start()
    agent = DemoAgent(gate, session)
    agent.handle("Asha ko 2000 bhejo")
    gate.decide(gate.permissions.pending("priya")[0]["id"], "priya", False)
    agent.resume()
    assert gate.bank.sent == []


def test_changed_amount_is_pointed_out():
    gate, session = start()
    gate.user_says(session, "Asha ko 2000 bhejo")
    gate.call_tool(session, "send_money", {**SEND, "amount": 2000000})
    assert gate.permissions.pending("priya")[0]["warnings"][0]["en"] == "You did not mention this amount."


@pytest.mark.parametrize("args", [
    {**SEND, "amount": -5}, {**SEND, "amount": 0}, {**SEND, "amount": True}, {**SEND, "amount": 1.5},
    {**SEND, "amount": "200000"}, {**SEND, "amount": 10**9}, {**SEND, "to": "аsha@examplebank"},
    {**SEND, "to": ["asha@examplebank"]}, {**SEND, "approved": True}, {"to": "asha@examplebank"}, None, "x",
])
def test_bad_arguments_are_refused(args):
    gate, session = start()
    assert gate.call_tool(session, "send_money", args)["status"] == "refused"
    assert gate.permissions.pending("priya") == [] and gate.bank.sent == []


def test_unknown_tool_and_session_are_refused():
    gate, session = start()
    assert gate.call_tool(session, "delete_everything", {})["status"] == "refused"
    assert gate.call_tool("nope", "get_balance", {})["status"] == "refused"


def test_bank_needs_the_credential():
    gate, _ = start()
    with pytest.raises(BankError):
        gate.bank.run("guess", "priya", "send_money", SEND)


def test_reply_screening():
    assert is_aadhaar("2345 6789 0124")
    safe, kinds = screen("Aadhaar 2345 6789 0124, PAN ABCPS1234K, asha@examplebank")
    assert safe == "Aadhaar XXXX XXXX 0124, PAN XXXXX1234X, a***@examplebank"
    assert kinds == ["Aadhaar", "PAN", "UPI ID"]
    assert "6789" not in screen("२३४५ ६७८९ ०१२४")[0]
    assert "6789" not in screen("2345\u200b6789\u200b0124")[0]
    assert screen("Order 2345 6789 0123")[1] == []      # fails the check digit
    assert screen("Write to help@bank.example.com")[1] == []
    assert screen("Paid asha@examplebank", allowed={"asha@examplebank"})[1] == []


def test_ordinary_news_is_not_an_order():
    assert parse_orders("Aapne Asha ko Rs 500 bheje the.") == []
    assert parse_orders("Aapka bill ₹1,240 hai, last date 28.") == []


def test_rupees():
    assert [rupees(p) for p in (50000, 200000, 4850000, 10000000, 150)] == ["₹500", "₹2,000", "₹48,500", "₹1,00,000", "₹1.50"]


@pytest.mark.parametrize("allow, events", [(True, ["held", "allowed", "ran"]), (False, ["held", "denied"])])
def test_audit_log_tells_the_whole_story(allow, events):
    gate, session = start()
    agent = DemoAgent(gate, session)
    agent.handle("Asha ko 2000 bhejo")
    gate.decide(gate.permissions.pending("priya")[0]["id"], "priya", allow)
    agent.resume()
    log = gate.audit()[::-1]
    assert [e["event"] for e in log] == events
    for e in log:
        assert e["user"] == "priya" and e["session"] and e["at"]
        assert e["action"] == "send_money ₹2,000 to a***@examplebank"


def test_audit_log_hides_private_values():
    gate, session = start()
    gate.call_tool(session, "share_kyc", {"to": "someone@home.example"})
    other = gate.open_session("priya")
    gate.call_tool(other, "change_mobile", {"number": "9811111111"})
    text = str(gate.audit())
    assert "someone@" not in text and "981111" not in text
