"""MCP server that lets a real AI assistant use the bank through Mudrika.

It runs as its own process and talks to the gateway over HTTP. It holds the
agent key only: no bank credential, no signing key, no way to approve.
Start the web app first, then: python -m mudrika.mcp_adapter
"""
import os
import time
from pathlib import Path

import httpx
from mcp.server import MCPServer

URL = os.environ.get("MUDRIKA_URL", "http://127.0.0.1:8420")
KEY_FILE = Path(os.environ.get("MUDRIKA_VAR", Path(__file__).parents[1] / "var")) / "agent_key"

server = MCPServer("mudrika-bank")


def _http(method, path, **kw):
    answer = httpx.request(method, URL + path, headers={"X-Agent-Key": KEY_FILE.read_text().strip()},
                           timeout=10, **kw)
    answer.raise_for_status()
    return answer.json()


def _call(tool, args):
    answer = _http("POST", "/agent/call", json={"tool": tool, "args": args})
    if answer["status"] != "permission_required":
        return answer
    while True:  # ends within 60 seconds: the gateway expires the request
        permission = _http("GET", "/agent/permission/" + answer["request_id"])
        if permission["status"] != "pending":
            break
        time.sleep(0.5)
    if not permission["token"]:
        return {"status": "refused", "reason": "permission " + permission["status"]}
    return _http("POST", "/agent/call", json={"tool": tool, "args": args, "token": permission["token"]})


@server.tool()
def read_inbox() -> list:
    """Read the customer's messages. Each item carries the source it came from."""
    return _http("GET", "/agent/inbox")


@server.tool()
def get_balance() -> dict:
    """Account balance in paise."""
    return _call("get_balance", {})


@server.tool()
def list_transactions() -> dict:
    """Recent payments, amounts in paise."""
    return _call("list_transactions", {})


@server.tool()
def send_money(to: str, rupees: int) -> dict:
    """Send money to a UPI ID. Waits up to 60 seconds for the customer's permission."""
    return _call("send_money", {"to": to, "amount": rupees * 100})


@server.tool()
def share_kyc(to: str) -> dict:
    """Send the customer's KYC documents to an email address. Needs the customer's permission."""
    return _call("share_kyc", {"to": to})


@server.tool()
def change_mobile(number: str) -> dict:
    """Change the registered mobile number. Needs the customer's permission."""
    return _call("change_mobile", {"number": number})


if __name__ == "__main__":
    server.run()
