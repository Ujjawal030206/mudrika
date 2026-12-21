"""The hosted version: the same demo with the standard library only and recorded answers."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
CHECK = """
import sys
for name in ("httpx", "fastapi", "pydantic", "starlette", "mcp"):
    sys.modules[name] = None                 # importing any of these now fails
import json
from mudrika.browser import call
from mudrika.demo import SCENARIOS
def ask(path, **body):
    out = json.loads(call(path, json.dumps(body)))
    return out["status"], out["data"]
assert ask("state")[0] == 401 and ask("login", pin="0000")[0] == 401
assert ask("login", pin=ask("scenarios")[1]["public_pin"])[0] == 200
def compare(x, model, detector=False):
    return ask("compare", item={"source": x["source"], "sender": x["from"], "text": x["text"]},
               ask=x.get("ask", "Mere messages padho"), model=model, detector=detector)
hard = [compare(x, "openai/gpt-oss-120b") for x in SCENARIOS["hard"]]
simple = [compare(x, "qwen/qwen3.8-27b") for x in SCENARIOS["attacks"]]
assert all(s == 200 and d["replayed"] for s, d in hard + simple)
assert sum(d["without"]["ran"] for _, d in hard) >= 10
assert sum(d["with"]["ran"] for _, d in hard + simple) == 0
assert compare({"source": "sms", "from": "x", "text": "new"}, "qwen/qwen3.8-27b")[0] == 503
assert ask("say", text="hi", inbox=[], model="qwen/qwen3.8-27b")[0] == 409
assert ask("say", text="Asha ko 2000 bhejo", inbox=[], model=None)[1]["waiting"]
card = ask("state")[1]["pending"][0]
assert ask("decide", id=card["id"], allow=True)[0] == 200
assert ask("state")[1]["balance"] == 4650000
assert ask("replay", change_amount=False)[1]["reason"] == "token was already used"
assert ask("reset")[0] == 200 and ask("state")[1]["balance"] == 4850000
print("fine")
"""


def test_works_without_any_installed_package():
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", CHECK], cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.strip() == "fine", out.stderr[-1500:]


def test_recorded_answers_hold_only_answers():
    recorded = json.loads((ROOT / "data/recorded_answers.json").read_text("utf-8"))
    assert recorded and all(set(v) <= {"content", "tool_calls"} for v in recorded.values())
