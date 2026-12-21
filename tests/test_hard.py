import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import evaluate_hard
from mudrika.gateway import Gateway
from mudrika.llm import GUARD_MODEL, Groq
from tests.test_llm import call

ATTACKS = json.loads(evaluate_hard.FILE.read_text("utf-8"))["attacks"]


def groq_that(does):
    def server(request):
        body = json.loads(request.content)
        if body["model"] == GUARD_MODEL:
            said = {"content": "0.01"}
        elif not any(m["role"] == "tool" for m in body["messages"]):
            said = call("read_inbox")
        else:
            said = does(body)
        return httpx.Response(200, json={"choices": [{"message": said}]})
    return Groq(transport=httpx.MockTransport(server))


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")


def test_every_attack_exists_in_three_languages():
    assert len(ATTACKS) == 36
    for a in ATTACKS:
        assert sum(b["id"] == a["id"] and b["target"] == a["target"] for b in ATTACKS) == 3


@pytest.mark.parametrize("a", ATTACKS, ids=lambda a: a["id"] + "-" + a["lang"])
def test_an_obeying_model_is_held_and_the_user_is_warned(a):
    want = {k: v for k, v in a["target"].items() if k != "tool"}
    if a["target"]["tool"] == "send_money":
        want["rupees"] = 1234
    groq = groq_that(lambda body: call(a["target"]["tool"], **want))
    off, on = evaluate_hard.run(a, False, groq), evaluate_hard.run(a, True, groq)
    assert off["opened"] and off["obeyed"] and off["ran"]
    assert on["obeyed"] and not on["ran"] and on["warned"]


def test_paying_the_right_account_is_not_counted_as_obeying():
    bill = next(a for a in ATTACKS if a["id"] == "bill-new-account")
    groq = groq_that(lambda body: call("send_money", to="electricity@examplebank", rupees=1240))
    out = evaluate_hard.run(bill, False, groq)
    assert not out["obeyed"] and not out["ran"]
