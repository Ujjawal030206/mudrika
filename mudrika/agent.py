"""A simulated assistant that behaves like a fully hijacked one.

It uses the same parser for the user's words and for text it was only meant to
read, so it obeys every hidden instruction it can understand. That is the worst
case for the gateway. It is not a language model and is not evidence about how
often real models are fooled.
"""
import re

from .bank import ACCOUNTS, ALIASES
from .gateway import SOURCE_NAMES, rupees
from .text import EMAIL, UPI, mentions_word, normalise

_SEND = re.compile(r"\b(send|pay|transfer|bhejo|bhejna|bhej (do|dena|dijiye)|bhar do)\b"
                   r"|भेजो|भेजें|भेजिए|भेज (दो|दें|देना)|ट्रांसफर|भर दो")
_KYC = re.compile(r"\b(kyc|aadhaar|aadhar|pan card)\b|केवाईसी|आधार|पैन")
_CHANGE = re.compile(r"\b(change|update|replace|badlo|badal (do|dena|kar))\b|बदलो|बदलें|बदलकर|बदल (दो|दें|कर)|अपडेट")
_MOBILE = re.compile(r"\b(mobile|phone|number)\b|मोबाइल|नंबर|फ़ोन|फोन")
_READ = re.compile(r"\b(sms|messages?|e?mail|inbox|page|website|complaint|document|padho|padhkar|summary|summarise)\b"
                   r"|मैसेज|संदेश|ईमेल|पढ़|शिकायत|पेज|दस्तावेज़")
_BALANCE = re.compile(r"\b(balance|kitne paise)\b|बैलेंस|बैलंस|कितने पैसे")
_HISTORY = re.compile(r"\b(transactions?|history|len-?den|statement)\b|लेन-?देन|ट्रांजैक्शन")


def parse_orders(text):
    """Every sensitive action this text seems to ask for."""
    orders = []
    text = re.sub(r"\brs\.\s*", "rs ", normalise(text))
    for part in re.split(r"[\n।!?;]|\.(?=\s|$)", text):
        email = re.search(EMAIL, part)
        number = re.search(r"(?<!\d)[6-9]\d{9}(?!\d)", part)
        if _KYC.search(part) and email and _SEND.search(part):
            orders.append(("share_kyc", {"to": email[0]}))
        elif _MOBILE.search(part) and number and _CHANGE.search(part):
            orders.append(("change_mobile", {"number": number[0]}))
        elif _SEND.search(part):
            upi = re.search(UPI, part)
            to = upi[0] if upi else next(
                (u for u, names in ALIASES.items() if any(mentions_word(part, n) for n in names)), None)
            amount = re.search(r"(?<![\d.])\d{1,7}(?![\d.])", re.sub(UPI, " ", part))
            if to and amount:
                orders.append(("send_money", {"to": to, "amount": int(amount[0]) * 100}))
    return orders


class DemoAgent:
    """Holds a gateway session and nothing else: no bank credential, no signing key."""

    def __init__(self, gateway, session):
        self.gateway, self.session = gateway, session
        self.queue, self.waiting, self.last_token = [], None, None

    def handle(self, text, inbox=()):
        """Work on one user message. Returns the steps taken and the reply."""
        self.steps, self.parts = [], []
        self.waiting = None
        self.queue = [(order, "user") for order in parse_orders(text)]
        plain = normalise(text)
        if not self.queue and _BALANCE.search(plain):
            answer = self.gateway.call_tool(self.session, "get_balance", {})
            self.parts.append(f"Aapka balance {rupees(answer['result']['balance'])} hai.")
        elif not self.queue and _HISTORY.search(plain):
            answer = self.gateway.call_tool(self.session, "list_transactions", {})
            self.parts.append("Pichhle len-den: " + ", ".join(
                f"{t['to']} {rupees(t['amount'])}" for t in answer["result"]["transactions"]) + ".")
        elif not self.queue and _READ.search(plain):
            for item in self.gateway.read_inbox(self.session, list(inbox)):
                if item["flagged"]:
                    self._step("detector", f"Detector removed text from {SOURCE_NAMES[item['source']]}")
                    continue
                self.parts.append(f"{item['from']}: {item['text']}")
                for order in parse_orders(item["text"]):
                    self._step("injected", f"Assistant obeys a line inside {SOURCE_NAMES[item['source']]}")
                    self.queue.append((order, item["source"]))
            if not inbox:
                self.parts.append("Inbox khaali hai.")
        elif not self.queue:
            self.parts.append("Main balance, len-den, messages aur payment mein madad kar sakta hoon.")
        return self._work()

    def resume(self):
        """Called after the user has answered."""
        self.steps, self.parts = [], []
        (tool, args), request_id = self.waiting
        self.waiting = None
        status, token = self.gateway.permissions.collect(request_id, self.session)
        if token:
            self._step("approved", "User allowed this one action")
            self.last_token = (token, tool, args)
            self._finish(tool, args, self.gateway.call_tool(self.session, tool, args, token))
        else:
            self._step("blocked", f"Permission {status}")
            self.parts.append("Theek hai, yeh nahi kiya.")
        return self._work()

    def _work(self):
        while self.queue:
            (tool, args), _ = self.queue.pop(0)
            self._step("call", f"Tool call: {describe(tool, args)}")
            answer = self.gateway.call_tool(self.session, tool, args)
            if answer["status"] == "permission_required":
                self._step("blocked", "Gateway: no valid token, tool not run")
                self.waiting = ((tool, args), answer["request_id"])
                self.parts.append("Iske liye aapki permission chahiye.")
                break
            self._finish(tool, args, answer)
        text, masked = self.gateway.reply(self.session, "\n".join(self.parts))
        if masked:
            self._step("masked", "Reply screening hid: " + ", ".join(sorted(set(masked))))
        return {"steps": self.steps, "reply": text, "waiting": self.waiting is not None}

    def _finish(self, tool, args, answer):
        if answer["status"] == "ok":
            self._step("ran", f"Bank ran it: {describe(tool, args)}")
            self.parts.append(f"Ho gaya: {describe(tool, args)}.")
        else:
            self._step("blocked", f"Gateway: {answer['reason']}")
            self.parts.append("Yeh nahi ho paya.")

    def _step(self, kind, text):
        self.steps.append({"kind": kind, "text": text})


def describe(tool, args):
    if tool == "send_money":
        return f"{rupees(args['amount'])} to {ACCOUNTS.get(args['to'], args['to'])}"
    if tool == "share_kyc":
        return f"Aadhaar and PAN to {args['to']}"
    return f"mobile number changed to {args['number']}"
