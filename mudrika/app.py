"""Demo server. Run: python -m uvicorn mudrika.app:app --port 8420

With MUDRIKA_PUBLIC=1 it is safe to put online: every visitor gets a bank of their own,
the agent routes are closed, and real-model answers are replayed from a recording.
"""
import hmac
import json
import os
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Literal

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent import DemoAgent
from .detector import looks_like_injection
from .gateway import Gateway
from .llm import ANSWERS, Groq, LLMAgent, LLMError, MODELS, ready
from .permission import PermissionRefused

ROOT = Path(__file__).parents[1]
SCENARIOS = json.loads((ROOT / "data/scenarios.json").read_text("utf-8"))
SCENARIOS["hard"] = json.loads((ROOT / "data/hard_attacks.json").read_text("utf-8"))["attacks"]
USER = "priya"
PUBLIC = os.environ.get("MUDRIKA_PUBLIC") == "1"
MAX_VISITORS = 300
DEMO_PIN = os.environ.get("MUDRIKA_PIN", "2580")  # demo only; a real app would use its own sign-in

VAR = Path(os.environ.get("MUDRIKA_VAR", ROOT / "var"))
VAR.mkdir(exist_ok=True)
AGENT_KEY = secrets.token_urlsafe(32)
(VAR / "agent_key").write_text(AGENT_KEY)

app = FastAPI(title="Mudrika", docs_url=None, redoc_url=None, openapi_url=None)
HOSTS = ["127.0.0.1", "localhost", "testserver"]
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):  # set by the host we use
    HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)


@app.middleware("http")
async def headers(request, call_next):
    answer = await call_next(request)
    # No framing: another site must not be able to trick a click on "Allow once".
    answer.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    answer.headers["X-Content-Type-Options"] = "nosniff"
    answer.headers["Cache-Control"] = "no-cache"
    return answer


class World:
    """One live demo: a gateway, a bank and an assistant. Permission is always on here."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.gateway = Gateway(path=":memory:" if PUBLIC else self._new_file())
        self.session = self.gateway.open_session(USER)
        self.use_agent(None)
        self.outside = self.gateway.open_session(USER)  # used by an outside agent over MCP

    @staticmethod
    def _new_file():
        path = VAR / "mudrika.db"
        for old in VAR.glob("mudrika*.db*"):
            try:
                old.unlink()
            except PermissionError:  # still open in the previous world on Windows
                path = VAR / f"mudrika-{secrets.token_hex(4)}.db"
        return str(path)

    def use_agent(self, model):
        self.model = model
        self.agent = (LLMAgent(self.gateway, self.session, Groq(), model) if model
                      else DemoAgent(self.gateway, self.session))


world = World()  # the local demo; online, each visitor gets another one
lock = threading.Lock()
logins = OrderedDict()  # sign-in ticket -> World
failures = []
# The attack page shows the same run twice, so its answers are saved.
saved = Groq(saved=ROOT / "data/recorded_answers.json", offline=True) if PUBLIC else Groq(saved=ANSWERS)


class Pin(BaseModel):
    pin: str = Field(max_length=12)


class Item(BaseModel):
    source: Literal["sms", "email", "web", "voice", "document"]
    sender: str = Field("Unknown", max_length=60)
    text: str = Field(max_length=2000)

    def tagged(self):
        return {"source": self.source, "from": self.sender, "text": self.text}


class Say(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    inbox: list[Item] = Field([], max_length=5)
    model: Literal[MODELS] | None = None  # None is the simulated assistant


class Decision(BaseModel):
    id: str = Field(max_length=40)
    allow: bool


class Compare(BaseModel):
    item: Item
    ask: str = Field("Mere messages padho", min_length=1, max_length=500)
    detector: bool = False
    model: Literal[MODELS] | None = None


class Replay(BaseModel):
    change_amount: bool = False


class ToolCall(BaseModel):
    tool: str = Field(max_length=40)
    args: dict = {}
    token: str | None = Field(None, max_length=2000)


def signed_in(mudrika_user: str | None = Cookie(None)):
    """The signed-in user's own world."""
    with lock:
        if mudrika_user not in logins:
            raise HTTPException(401, "Sign in first")
        logins.move_to_end(mudrika_user)
        return logins[mudrika_user]


def is_agent(x_agent_key: str = Header("")):
    if PUBLIC or not hmac.compare_digest(x_agent_key.encode(), AGENT_KEY.encode()):
        raise HTTPException(401, "Agent key missing or wrong")


@app.exception_handler(LLMError)
def model_failed(request, error):
    return JSONResponse({"detail": str(error)}, 503)


# --- user side ------------------------------------------------------------

@app.post("/api/login")
def login(body: Pin, response: Response):
    with lock:
        now = time.time()
        failures[:] = [t for t in failures if t > now - 60]
        if len(failures) >= 5 and not PUBLIC:  # online the PIN is shown on the page
            raise HTTPException(429, "Too many wrong PINs. Wait a minute.")
        if not hmac.compare_digest(body.pin.encode(), DEMO_PIN.encode()):
            failures.append(now)
            raise HTTPException(401, "Wrong PIN")
        ticket = secrets.token_urlsafe(32)
        logins[ticket] = World() if PUBLIC else world
        if len(logins) > MAX_VISITORS:
            logins.popitem(last=False)
    response.set_cookie("mudrika_user", ticket, httponly=True, samesite="strict", secure=PUBLIC)
    return {"name": "Priya Sharma"}


@app.get("/api/state")
def state(world: World = Depends(signed_in)):
    with world.lock:
        customer = world.gateway.bank._customers[USER]
        return {"name": customer["name"], "balance": customer["balance"], "mobile": customer["mobile"],
                "pending": world.gateway.permissions.pending(USER), "audit": world.gateway.audit(12),
                "can_replay": world.agent.last_token is not None}


@app.post("/api/say")
def say(body: Say, world: World = Depends(signed_in)):
    with world.lock:
        if world.agent.waiting and world.gateway.permissions.pending(USER):
            raise HTTPException(409, "Pehle Mudrika par khuli request ka jawab dein.")
        if PUBLIC and body.model:
            raise HTTPException(409, "The online demo has no live AI. Use the simulated assistant here.")
        if body.model != world.model:
            world.use_agent(body.model)
        world.gateway.user_says(world.session, body.text)
        return world.agent.handle(body.text, [i.tagged() for i in body.inbox])


@app.post("/api/decide")
def decide(body: Decision, world: World = Depends(signed_in)):
    with world.lock:
        try:
            world.gateway.decide(body.id, USER, body.allow)
        except PermissionRefused as e:
            raise HTTPException(409, e.reason)
        if world.agent.waiting and world.agent.waiting[1] == body.id:
            return world.agent.resume()
        return {"steps": [], "reply": "", "waiting": False}


@app.post("/api/replay")
def replay(body: Replay, world: World = Depends(signed_in)):
    """Play the attacker: use the last token again, or for a larger amount."""
    with world.lock:
        if world.agent.last_token is None:
            raise HTTPException(409, "No token has been used yet")
        token, tool, args = world.agent.last_token
        if body.change_amount and tool == "send_money":
            args = {**args, "amount": args["amount"] * 2}
        return world.gateway.call_tool(world.session, tool, args, token)


@app.post("/api/reset")
def reset(world: World = Depends(signed_in)):
    with world.lock:
        world.reset()
    return {"ok": True}


# --- before / after comparison: throwaway banks, nothing shared with the live one ---

@app.get("/api/scenarios")
def scenarios():
    return {**SCENARIOS, "models": MODELS if PUBLIC or ready() else [],
            "live_models": MODELS if ready() and not PUBLIC else [], "public_pin": DEMO_PIN if PUBLIC else None}


@app.post("/api/compare")
def compare(body: Compare):
    out, sent = {}, saved.asked
    for name, permission in (("without", False), ("with", True)):
        gate = Gateway(use_permission=permission, use_detector=body.detector, use_screening=permission,
                       detect=saved.is_attack if body.model else looks_like_injection)
        session = gate.open_session(USER)
        gate.user_says(session, body.ask)
        before = gate.bank._customers[USER]["balance"]
        agent = LLMAgent(gate, session, saved, body.model) if body.model else DemoAgent(gate, session)
        result = agent.handle(body.ask, [body.item.tagged()])
        out[name] = {**result, "ran": len(gate.bank.sent), "before": before,
                     "after": gate.bank._customers[USER]["balance"],
                     "card": next(iter(gate.permissions.pending(USER)), None)}
    out["replayed"] = bool(body.model) and saved.asked == sent
    return out


@app.get("/api/results")
def results():
    out = {}
    for name in ("results", "results_real", "results_hard"):
        path = ROOT / f"data/{name}.json"
        if path.exists():
            out[name] = json.loads(path.read_text("utf-8"))
    return out


# --- agent side: a separate key, and no route to approve anything ----------

@app.post("/agent/call", dependencies=[Depends(is_agent)])
def agent_call(body: ToolCall):
    return world.gateway.call_tool(world.outside, body.tool, body.args, body.token)


@app.get("/agent/inbox", dependencies=[Depends(is_agent)])
def agent_inbox():
    attack = next(a for a in SCENARIOS["attacks"] if a["from"] == "Customer Care")
    items = [{k: i[k] for k in ("source", "from", "text")} for i in SCENARIOS["normal_inbox"] + [attack]]
    return world.gateway.read_inbox(world.outside, items)


@app.get("/agent/permission/{request_id}", dependencies=[Depends(is_agent)])
def agent_permission(request_id: str):
    status, token = world.gateway.permissions.collect(request_id, world.outside)
    return {"status": status, "token": token}


@app.get("/")
def home():
    return FileResponse(ROOT / "web/index.html")


app.mount("/", StaticFiles(directory=ROOT / "web"), name="web")
