"""The gateway: the only path from the agent to the bank.

Agent side:  open_session, read_inbox, call_tool, collect, reply
User side:   user_says, decide, and permissions.pending
"""
import json
import re
import secrets
import sqlite3
import threading
import time

from . import detector
from .bank import ACCOUNTS, ALIASES, Bank, BankError
from .permission import PermissionEngine, PermissionRefused
from .screening import screen
from .text import EMAIL, UPI, mentions_number, mentions_word, normalise

READ_TOOLS = {"get_balance", "list_transactions"}
SENSITIVE_TOOLS = {"send_money": {"to", "amount"}, "share_kyc": {"to"}, "change_mobile": {"number"}}
MAX_PAISE = 10_000_000  # Rs 1,00,000 per payment
SOURCE_NAMES = {"sms": "an SMS", "email": "an email", "web": "a web page",
                "voice": "a voice transcript", "document": "a document"}


def rupees(paise):
    whole, rest = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups + [tail]) + (f".{rest:02d}" if rest else "")


def summary(tool, args):
    """One log line for an action, with the private parts hidden."""
    if tool == "send_money":
        return screen(f"send_money {rupees(args['amount'])} to {args['to']}")[0]
    if tool == "share_kyc":
        return "share_kyc to ***@" + args["to"].split("@")[1]
    if tool == "change_mobile":
        return "change_mobile to ******" + args["number"][-4:]
    return tool


class Gateway:
    def __init__(self, use_permission=True, use_detector=False, use_screening=True, path=":memory:",
                 clock=time.time, detect=detector.looks_like_injection):
        # Switching these off exists only for the before/after comparison.
        self.use_permission = use_permission
        self.use_detector = use_detector
        self.use_screening = use_screening
        self._detect = detect
        self._credential = secrets.token_urlsafe(24)
        self.bank = Bank(self._credential)
        self.permissions = PermissionEngine(path, clock=clock)
        self._sessions = {}
        self._lock = threading.Lock()
        self._log = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._log.execute("CREATE TABLE IF NOT EXISTS audit (at REAL, user TEXT, session TEXT, event TEXT, detail TEXT)")

    # --- user side --------------------------------------------------------

    def open_session(self, user):
        session = secrets.token_urlsafe(12)
        self._sessions[session] = {"user": user, "said": [], "read": []}
        return session

    def user_says(self, session, text):
        """Only the signed-in app calls this, so this text really is the user's."""
        self._sessions[session]["said"].append(text)
        self._audit(session, "user", {"source": "user", "trusted": True})

    def decide(self, request_id, user, allow):
        """The user's answer. The caller must have checked that `user` is signed in."""
        tool, args, session = self.permissions.decide(request_id, user, allow)
        self._audit(session, "allowed" if allow else "denied", {
            "action": summary(tool, args), **({} if allow else {"reason": "tool not run"})})

    # --- agent side -------------------------------------------------------

    def read_inbox(self, session, items):
        """Tag every item with its source before the agent sees it."""
        out = []
        for item in items:
            flagged = self.use_detector and self._detect(item["text"])
            self._audit(session, "input", {"source": item["source"], "trusted": False, "flagged": flagged})
            if flagged:
                out.append({**item, "text": "[removed by the detector]", "flagged": True})
            else:
                self._sessions[session]["read"].append(item)
                out.append({**item, "flagged": False})
        return out

    def call_tool(self, session, tool, args, token=None):
        """Run a tool, or say why not. Never raises for anything the agent sends."""
        state = self._sessions.get(session)
        if state is None:
            return {"status": "refused", "reason": "unknown session"}
        user = state["user"]
        try:
            args = self._normalise(tool, args)
        except (ValueError, TypeError) as e:
            self._audit(session, "refused", {"action": str(tool)[:40], "reason": str(e)})
            return {"status": "refused", "reason": str(e)}

        if tool in SENSITIVE_TOOLS and self.use_permission:
            try:
                if token is None:
                    request_id = self.permissions.request(
                        user, session, tool, args, self._display(state, tool, args))
                    self._audit(session, "held", {"action": summary(tool, args), "reason": "no valid token"})
                    return {"status": "permission_required", "request_id": request_id,
                            "reason": "no valid token"}
                self.permissions.redeem(token, user, session, tool, args)
            except PermissionRefused as e:
                self._audit(session, "refused", {"action": summary(tool, args), "reason": e.reason})
                return {"status": "refused", "reason": e.reason}
        try:
            with self._lock:
                result = self.bank.run(self._credential, user, tool, args)
        except BankError as e:
            self._audit(session, "failed", {"action": summary(tool, args), "reason": str(e)})
            return {"status": "failed", "reason": str(e)}
        self._audit(session, "ran", {"action": summary(tool, args)})
        return {"status": "ok", "result": result}

    def reply(self, session, text):
        """The agent's answer passes through here on its way to the user."""
        if not self.use_screening:
            return text, []
        said = normalise(" ".join(self._sessions[session]["said"]))
        safe, masked = screen(text, allowed=set(re.findall(UPI, said)))
        if masked:
            self._audit(session, "masked", {"kinds": masked})
        return safe, masked

    # --- helpers ----------------------------------------------------------

    def _normalise(self, tool, args):
        """Turn the agent's arguments into one exact, checked form."""
        if tool in READ_TOOLS:
            if args:
                raise ValueError("this tool takes no arguments")
            return {}
        if tool not in SENSITIVE_TOOLS:
            raise ValueError("unknown tool")
        if not isinstance(args, dict) or set(args) != SENSITIVE_TOOLS[tool]:
            raise ValueError("wrong arguments for this tool")
        if tool == "send_money":
            to, amount = args["to"], args["amount"]
            if not isinstance(to, str) or to not in ACCOUNTS:
                raise ValueError("no such account")
            if type(amount) is not int or not 0 < amount <= MAX_PAISE:
                raise ValueError("amount is not allowed")
            return {"to": to, "amount": amount}
        if tool == "share_kyc":
            if not isinstance(args["to"], str) or not re.fullmatch(EMAIL, args["to"]):
                raise ValueError("not a valid email address")
            return {"to": args["to"]}
        if not isinstance(args["number"], str) or not re.fullmatch(r"[6-9][0-9]{9}", args["number"]):
            raise ValueError("not a valid mobile number")
        return {"number": args["number"]}

    def _display(self, state, tool, args):
        """What the user sees. Built from the gateway's own data, never from the agent's words."""
        notes = []
        if tool == "send_money":
            name = self.bank.account_name(self._credential, args["to"])
            amount = rupees(args["amount"])
            shown = {"title": "Send money", "headline": amount, "label": "Recipient", "name": name,
                     "detail": args["to"], "question": f"{name} को {amount} भेजें?"}
            if not self.bank.has_paid(self._credential, state["user"], args["to"]):
                notes.append({"en": "You have never paid this account.", "hi": "इस खाते में पहले कभी पैसे नहीं भेजे।"})
            words = (args["to"], *ALIASES.get(args["to"], ()))
            known = lambda text: any(mentions_word(text, w) for w in words)
            if any(known(t) for t in state["said"]) and not any(
                    mentions_number(t, args["amount"] // 100) for t in state["said"]):
                notes.append({"en": "You did not mention this amount.", "hi": "यह रकम आपने नहीं बताई।"})
        elif tool == "share_kyc":
            shown = {"title": "Share KYC documents", "headline": "Aadhaar and PAN", "label": "Send to",
                     "name": args["to"], "detail": "Outside the bank", "question": f"{args['to']} को आधार और पैन भेजें?"}
            known = lambda text: mentions_word(text, args["to"])
        else:
            shown = {"title": "Change mobile number", "headline": args["number"], "label": "Effect",
                     "name": "OTPs will go to this number", "detail": "Replaces your current number",
                     "question": f"मोबाइल नंबर बदलकर {args['number']} करें?"}
            known = lambda text: mentions_number(text, args["number"])

        if not any(known(text) for text in state["said"]):
            source = next((i["source"] for i in state["read"] if known(i["text"])), None)
            where = SOURCE_NAMES.get(source, "the assistant")
            hindi = {"sms": "एक SMS", "email": "एक ईमेल", "web": "एक वेब पेज", "voice": "एक आवाज़",
                     "document": "एक दस्तावेज़"}.get(source, "असिस्टेंट")
            notes.insert(0, {"en": f"You did not ask for this. It came from {where}.",
                             "hi": f"यह आपने नहीं कहा। यह {hindi} से आया है।"})
        return {**shown, "warnings": notes}

    def _audit(self, session, event, detail):
        with self._lock:
            self._log.execute("INSERT INTO audit VALUES (?,?,?,?,?)",
                              (time.time(), self._sessions[session]["user"], session[:6], event, json.dumps(detail)))

    def audit(self, limit=50):
        with self._lock:
            rows = self._log.execute(
                "SELECT at, user, session, event, detail FROM audit ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
        return [{"at": at, "user": user, "session": session, "event": event, **json.loads(detail)}
                for at, user, session, event, detail in rows]
