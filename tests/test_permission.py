import base64
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from mudrika.permission import PermissionEngine, PermissionRefused

ARGS = {"to": "asha@examplebank", "amount": 200000}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def engine(clock):
    return PermissionEngine(clock=clock)


def ask(engine, session="s1", args=ARGS):
    return engine.request("priya", session, "send_money", args, {"title": "Send money"})


def approved(engine, **kw):
    rid = ask(engine, **kw)
    engine.decide(rid, "priya", True)
    return engine.collect(rid, kw.get("session", "s1"))[1]


def refused(engine, token, user="priya", session="s1", tool="send_money", args=ARGS):
    with pytest.raises(PermissionRefused) as e:
        engine.redeem(token, user, session, tool, args)
    return e.value.reason


def test_approved_token_works_once(engine):
    token = approved(engine)
    engine.redeem(token, "priya", "s1", "send_money", ARGS)
    assert refused(engine, token) == "token was already used"


def test_no_token_before_approval(engine):
    rid = ask(engine)
    assert engine.collect(rid, "s1") == ("pending", None)
    assert refused(engine, None) == "no valid token"


def test_denied_request_never_gives_a_token(engine):
    rid = ask(engine)
    engine.decide(rid, "priya", False)
    assert engine.collect(rid, "s1") == ("denied", None)
    with pytest.raises(PermissionRefused):
        engine.decide(rid, "priya", True)


@pytest.mark.parametrize("change", [{"amount": 200001}, {"to": "thief@examplebank"}, {"extra": 1}])
def test_changed_action_is_refused(engine, change):
    token = approved(engine)
    assert refused(engine, token, args={**ARGS, **change}) == "token is for a different action"
    engine.redeem(token, "priya", "s1", "send_money", ARGS)  # a bad try does not burn it


def test_other_tool_is_refused(engine):
    assert refused(engine, approved(engine), tool="share_kyc") == "token is for a different action"


def test_other_user_or_session_is_refused(engine):
    token = approved(engine)
    assert refused(engine, token, user="ravi") == "token belongs to someone else"
    assert refused(engine, token, session="s2") == "token belongs to someone else"


def test_token_expires_after_60_seconds(engine, clock):
    token = approved(engine)
    clock.now += 60
    assert refused(engine, token) == "token has expired"


def test_unanswered_request_expires(engine, clock):
    rid = ask(engine)
    clock.now += 60
    assert engine.pending("priya") == []
    assert engine.collect(rid, "s1") == ("expired", None)
    with pytest.raises(PermissionRefused):
        engine.decide(rid, "priya", True)


def test_edited_token_is_refused(engine):
    body, signature = approved(engine).split(".")
    claim = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    claim["exp"] += 9999
    forged = base64.urlsafe_b64encode(json.dumps(claim).encode()).rstrip(b"=").decode()
    assert refused(engine, forged + "." + signature) == "token signature is not valid"


def test_token_from_another_gateway_is_refused(engine, clock):
    assert refused(engine, approved(PermissionEngine(clock=clock))) == "token signature is not valid"


@pytest.mark.parametrize("junk", ["x", "a.b", "a.b.c", ".", "é.é", 7])
def test_junk_tokens_are_refused_cleanly(engine, junk):
    assert refused(engine, junk) == "token signature is not valid"


def test_only_the_owner_can_approve(engine):
    rid = ask(engine)
    with pytest.raises(PermissionRefused):
        engine.decide(rid, "ravi", True)
    assert engine.pending("ravi") == []


def test_another_session_cannot_collect_the_token(engine):
    rid = ask(engine)
    engine.decide(rid, "priya", True)
    assert engine.collect(rid, "s2") == ("unknown", None)


def test_agent_cannot_flood_the_user(engine):
    first = ask(engine)
    assert ask(engine) == first
    with pytest.raises(PermissionRefused):
        ask(engine, args={"to": "x@examplebank", "amount": 1})
    assert len(engine.pending("priya")) == 1


def test_simultaneous_replays_run_once(tmp_path):
    engine = PermissionEngine(str(tmp_path / "p.db"))
    token = approved(engine)

    def attempt(_):
        try:
            engine.redeem(token, "priya", "s1", "send_money", ARGS)
            return 1
        except PermissionRefused:
            return 0

    with ThreadPoolExecutor(20) as pool:
        assert sum(pool.map(attempt, range(100))) == 1
