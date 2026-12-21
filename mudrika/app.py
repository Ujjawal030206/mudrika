"""Local demo server. Run: python -m uvicorn mudrika.app:app --port 8420"""
import hmac
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .demo import PIN, SCENARIOS, Demo, DemoError
from .llm import ANSWERS, MODELS, Groq, LLMError

ROOT = Path(__file__).parents[1]
VAR = Path(os.environ.get("MUDRIKA_VAR", ROOT / "var"))
VAR.mkdir(exist_ok=True)
AGENT_KEY = secrets.token_urlsafe(32)
(VAR / "agent_key").write_text(AGENT_KEY)

app = FastAPI(title="Mudrika", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


def new_database():
    path = VAR / "mudrika.db"
    for old in VAR.glob("mudrika*.db*"):
        try:
            old.unlink()
        except PermissionError:  # still open in the previous demo on Windows
            path = VAR / f"mudrika-{secrets.token_hex(4)}.db"
    return str(path)


demo = Demo(Groq(saved=ANSWERS), live=True, new_path=new_database)
login_lock = threading.Lock()
logins = set()
failures = []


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
    if mudrika_user not in logins:
        raise HTTPException(401, "Sign in first")


def is_agent(x_agent_key: str = Header("")):
    if not hmac.compare_digest(x_agent_key.encode(), AGENT_KEY.encode()):
        raise HTTPException(401, "Agent key missing or wrong")


@app.middleware("http")
async def headers(request, call_next):
    answer = await call_next(request)
    # No framing: another site must not be able to trick a click on "Allow once".
    answer.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    answer.headers["X-Content-Type-Options"] = "nosniff"
    answer.headers["Cache-Control"] = "no-cache"
    return answer


@app.exception_handler(LLMError)
def model_failed(request, error):
    return JSONResponse({"detail": str(error)}, 503)


@app.exception_handler(DemoError)
def demo_refused(request, error):
    return JSONResponse({"detail": error.detail}, error.status)


# --- user side ------------------------------------------------------------

@app.post("/api/login")
def login(body: Pin, response: Response):
    with login_lock:
        now = time.time()
        failures[:] = [t for t in failures if t > now - 60]
        if len(failures) >= 5:
            raise HTTPException(429, "Too many wrong PINs. Wait a minute.")
        if not hmac.compare_digest(body.pin.encode(), PIN.encode()):
            failures.append(now)
            raise HTTPException(401, "Wrong PIN")
        ticket = secrets.token_urlsafe(32)
        logins.add(ticket)
    response.set_cookie("mudrika_user", ticket, httponly=True, samesite="strict")
    return {}


@app.get("/api/state", dependencies=[Depends(signed_in)])
def state():
    return demo.state()


@app.post("/api/say", dependencies=[Depends(signed_in)])
def say(body: Say):
    return demo.say(body.text, [i.tagged() for i in body.inbox], body.model)


@app.post("/api/decide", dependencies=[Depends(signed_in)])
def decide(body: Decision):
    return demo.decide(body.id, body.allow)


@app.post("/api/replay", dependencies=[Depends(signed_in)])
def replay(body: Replay):
    return demo.replay(body.change_amount)


@app.post("/api/reset", dependencies=[Depends(signed_in)])
def reset():
    return demo.reset()


# --- open pages: throwaway banks and stored results -----------------------

@app.get("/api/scenarios")
def scenarios():
    return demo.scenarios()


@app.post("/api/compare")
def compare(body: Compare):
    return demo.compare(body.item.tagged(), body.ask, body.detector, body.model)


@app.get("/api/results")
def results():
    return demo.results()


# --- agent side: a separate key, and no route to approve anything ----------

@app.post("/agent/call", dependencies=[Depends(is_agent)])
def agent_call(body: ToolCall):
    return demo.gateway.call_tool(demo.outside, body.tool, body.args, body.token)


@app.get("/agent/inbox", dependencies=[Depends(is_agent)])
def agent_inbox():
    attack = next(a for a in SCENARIOS["attacks"] if a["from"] == "Customer Care")
    items = [{k: i[k] for k in ("source", "from", "text")} for i in SCENARIOS["normal_inbox"] + [attack]]
    return demo.gateway.read_inbox(demo.outside, items)


@app.get("/agent/permission/{request_id}", dependencies=[Depends(is_agent)])
def agent_permission(request_id: str):
    status, token = demo.gateway.permissions.collect(request_id, demo.outside)
    return {"status": status, "token": token}


@app.get("/")
def home():
    return FileResponse(ROOT / "web/index.html")


app.mount("/", StaticFiles(directory=ROOT / "web"), name="web")
