"""Runs the demo inside a visitor's browser, through Pyodide. Standard library only.

The gateway code is the same as on a server. What changes is where it runs: here the
visitor's own browser holds it, which is fine for a made-up bank and would not be for a
real one. Real-model answers are recorded, so there is no key anywhere.
"""
import json

from .demo import DATA, PIN, Demo, DemoError
from .llm import Groq, LLMError

demo = Demo(Groq(saved=DATA / "recorded_answers.json", offline=True), live=False)
signed_in = False


def _items(items):
    return [{"source": i["source"], "from": i["sender"], "text": i["text"]} for i in items]


def _run(path, body):
    global signed_in
    if path == "login":
        if body["pin"] != PIN:
            raise DemoError(401, "Wrong PIN")
        signed_in = True
        return {}
    if path == "compare":
        return demo.compare(_items([body["item"]])[0], body["ask"], body["detector"], body["model"])
    if path == "results":
        return demo.results()
    if path == "scenarios":
        return demo.scenarios()
    if not signed_in:
        raise DemoError(401, "Sign in first")
    if path == "state":
        return demo.state()
    if path == "say":
        return demo.say(body["text"], _items(body["inbox"]), body["model"])
    if path == "decide":
        return demo.decide(body["id"], body["allow"])
    if path == "replay":
        return demo.replay(body["change_amount"])
    if path == "reset":
        return demo.reset()
    raise DemoError(404, "Unknown request")


def call(path, body="{}"):
    """One request as text, one answer as text: {"status": ..., "data": ...}."""
    try:
        status, data = 200, _run(path, json.loads(body))
    except DemoError as e:
        status, data = e.status, {"detail": e.detail}
    except LLMError as e:
        status, data = 503, {"detail": str(e)}
    return json.dumps({"status": status, "data": data}, ensure_ascii=False)
