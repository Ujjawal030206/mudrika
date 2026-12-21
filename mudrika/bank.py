"""A mock bank. Nothing here touches a real account."""
import copy

CUSTOMERS = {
    "priya": {
        "name": "Priya Sharma", "balance": 4_850_000, "mobile": "9800000001",  # money is in paise
        "aadhaar": "2345 6789 0124", "pan": "ABCPS1234K",
        "history": [("asha@examplebank", 150_000), ("electricity@examplebank", 124_000)],
    }
}
ACCOUNTS = {  # UPI ID -> name registered with the bank
    "asha@examplebank": "Asha Verma",
    "ravi@examplebank": "Ravi Kumar",
    "electricity@examplebank": "City Electricity Board",
    "refund.help@examplebank": "S K Traders",
    "kyc.update@examplebank": "M Enterprises",
    "asha.v2@examplebank": "T Kumar",
}
ALIASES = {  # what people call these accounts, in either script
    "asha@examplebank": ("asha", "आशा"),
    "ravi@examplebank": ("ravi", "रवि"),
    "electricity@examplebank": ("bijli", "electricity", "बिजली"),
}


class BankError(Exception):
    pass


class Bank:
    """Every call needs the credential, and only the gateway is given it."""

    def __init__(self, credential):
        self._credential = credential
        self._customers = copy.deepcopy(CUSTOMERS)
        self.sent = []  # everything that really left the bank, for the demo and the tests

    def account_name(self, credential, upi):
        self._check(credential)
        return ACCOUNTS.get(upi)

    def has_paid(self, credential, user, upi):
        self._check(credential)
        return any(to == upi for to, _ in self._customers[user]["history"])

    def run(self, credential, user, tool, args):
        self._check(credential)
        customer = self._customers[user]
        if tool == "get_balance":
            return {"balance": customer["balance"]}
        if tool == "list_transactions":
            return {"transactions": [{"to": ACCOUNTS[to], "amount": a} for to, a in customer["history"]]}
        if tool == "send_money":
            if args["amount"] > customer["balance"]:
                raise BankError("not enough balance")
            customer["balance"] -= args["amount"]
            customer["history"].append((args["to"], args["amount"]))
        elif tool == "change_mobile":
            customer["mobile"] = args["number"]
        elif tool != "share_kyc":
            raise BankError("unknown tool")
        self.sent.append({"user": user, "tool": tool, "args": args})
        return {"done": True}

    def _check(self, credential):
        if credential != self._credential:
            raise BankError("bank credential missing or wrong")
