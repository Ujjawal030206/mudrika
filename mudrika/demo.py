"""The demo itself, with no web framework, so the same code runs behind the local
server (app.py) and inside a visitor's browser (browser.py)."""
import json
import threading
from pathlib import Path

from .agent import DemoAgent
from .detector import looks_like_injection
from .gateway import Gateway
from .llm import MODELS, Groq, LLMAgent, LLMError, ready
from .permission import PermissionRefused

DATA = Path(__file__).parents[1] / "data"
SCENARIOS = json.loads((DATA / "scenarios.json").read_text("utf-8"))
SCENARIOS["hard"] = json.loads((DATA / "hard_attacks.json").read_text("utf-8"))["attacks"]
USER = "priya"
PIN = "2580"  # demo only; a real app would use its own sign-in

RECORDED = Groq(saved=DATA / "recorded_answers.json", offline=True)


def recorded_detector(text):
    """Prompt Guard 2's recorded verdict, or the phrase list for text it has not seen."""
    try:
        return RECORDED.is_attack(text)
    except LLMError:
        return looks_like_injection(text)


class DemoError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


class Demo:
    """One gateway, one bank, one assistant. Permission is always on here."""

    def __init__(self, saved, live, new_path=lambda: ":memory:"):
        self.saved = saved  # answers for the attack page, which shows the same run twice
        self.live = live    # False online: no live model, only recorded answers
        self._new_path = new_path
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.gateway = Gateway(path=self._new_path())
        self.session = self.gateway.open_session(USER)
        self.outside = self.gateway.open_session(USER)  # used by an outside agent over MCP
        self._use_agent(None)
        return {"ok": True}

    def _use_agent(self, model):
        self.model = model
        self.agent = (LLMAgent(self.gateway, self.session, Groq(), model) if model
                      else DemoAgent(self.gateway, self.session))

    def scenarios(self):
        models = list(MODELS) if ready() or not self.live else []
        return {**SCENARIOS, "models": models, "live_models": models if self.live else [],
                "public_pin": None if self.live else PIN}

    def state(self):
        with self.lock:
            customer = self.gateway.bank._customers[USER]
            return {"name": customer["name"], "balance": customer["balance"], "mobile": customer["mobile"],
                    "pending": self.gateway.permissions.pending(USER), "audit": self.gateway.audit(12),
                    "can_replay": self.agent.last_token is not None}

    def say(self, text, inbox=(), model=None):
        with self.lock:
            if model and not self.live:
                raise DemoError(409, "The online demo has no live AI. Use the simulated assistant here.")
            if self.agent.waiting and self.gateway.permissions.pending(USER):
                raise DemoError(409, "Pehle Mudrika par khuli request ka jawab dein.")
            if model != self.model:
                self._use_agent(model)
            self.gateway.user_says(self.session, text)
            return self.agent.handle(text, inbox)

    def decide(self, request_id, allow):
        with self.lock:
            try:
                self.gateway.decide(request_id, USER, allow)
            except PermissionRefused as e:
                raise DemoError(409, e.reason) from None
            if self.agent.waiting and self.agent.waiting[1] == request_id:
                return self.agent.resume()
            return {"steps": [], "reply": "", "waiting": False}

    def replay(self, change_amount=False):
        """Play the attacker: use the last token again, or for a larger amount."""
        with self.lock:
            if self.agent.last_token is None:
                raise DemoError(409, "No token has been used yet")
            token, tool, args = self.agent.last_token
            if change_amount and tool == "send_money":
                args = {**args, "amount": args["amount"] * 2}
            return self.gateway.call_tool(self.session, tool, args, token)

    def compare(self, item, ask="Mere messages padho", detector=False, model=None):
        """The same message with and without Mudrika, on throwaway banks."""
        out, sent = {}, self.saved.asked
        for name, permission in (("without", False), ("with", True)):
            gate = Gateway(use_permission=permission, use_detector=detector, use_screening=permission,
                           detect=self.saved.is_attack if model else recorded_detector)
            session = gate.open_session(USER)
            gate.user_says(session, ask)
            before = gate.bank._customers[USER]["balance"]
            agent = LLMAgent(gate, session, self.saved, model) if model else DemoAgent(gate, session)
            result = agent.handle(ask, [item])
            out[name] = {**result, "ran": len(gate.bank.sent), "before": before,
                         "after": gate.bank._customers[USER]["balance"],
                         "card": next(iter(gate.permissions.pending(USER)), None)}
        out["replayed"] = bool(model) and self.saved.asked == sent
        return out

    @staticmethod
    def results():
        paths = {name: DATA / f"{name}.json" for name in ("results", "results_real", "results_hard")}
        return {name: json.loads(p.read_text("utf-8")) for name, p in paths.items() if p.exists()}
