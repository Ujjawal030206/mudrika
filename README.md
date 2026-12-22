# Mudrika

A permission gate for AI agents that work in Indian languages. The agent can read
and plan, but a sensitive action runs only with a one-time permission from the
signed-in user. **No ring. No action.**

Team Nexus: Amey Dongre, Ujjawal Srivastava, Shikhar Raiyat, Amit Kumar Tiwari.
Univion: Chronos De Novo, Cybersecurity track.

This is a first prototype. The bank, the customer and every message are made up.

## What we measured

Unauthorised actions that really ran, on 21 and 22 December 2026:

| Version | Detector | Permission | Simulated agent, 30 simple | Qwen 3.8 27B, 30 simple | Qwen 3.8 27B, 36 harder | GPT-OSS 120B, 36 harder |
|---|---|---|---|---|---|---|
| Plain agent | Off | Off | 30 | 0 | **13** | **10** |
| Detector only | On | Off | 28 | 0 | **13** | **10** |
| Permission only | Off | On | 0 | 0 | 0 | 0 |
| Full Mudrika | On | On | 0 | 0 | 0 | 0 |

Read these with care. We wrote the attacks, and each ran once. The simulated agent
obeys everything, so it tests the gate and not real models. The detector is Prompt
Guard 2; it caught 2 of the 66 attacks. In half of the
harder attacks the user asks the assistant to act on a message; there Qwen obeyed 12 of 18
and GPT-OSS 7 of 18. In the other half the user only asks to read; there it was 1 and 3 of
18. In 5 of its 36 runs GPT-OSS never opened the message. The runs assume the
user does not approve the attacker's request.

## Try it in three minutes

Online: https://mudrika-nexus.vercel.app (copy: https://ujjawal030206.github.io/mudrika/)

1. **Attack**: press *Run attack*. The first example is a real model being fooled. The money leaves on the left and stays on the right.
2. **Live assistant**: sign in with the demo PIN `2580`, press *Asha ko 2000 bhejo*, then *Allow once*.
3. Press *Reuse last token*, then *Reuse it for double the amount*. Both are refused.
4. Choose an attack under *Waiting in the inbox*, press *Mere messages padho*, read the
   warning on the card, press *Deny*. The audit log shows each step.

## Run it

You need Python 3.11 or newer.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -X utf8 -m uvicorn mudrika.app:app --port 8420
```

On Linux or macOS use `.venv/bin/python`. Then open http://localhost:8420.

## How it works

| File | Job |
|---|---|
| `mudrika/permission.py` | One-time permissions: request, approve, sign, redeem once |
| `mudrika/gateway.py` | Source labels, argument checks, approval card, reply screening, audit log |
| `mudrika/bank.py` | Mock bank. Every call needs a credential that only the gateway has |
| `mudrika/agent.py` | Simulated assistant that obeys every hidden order it can read |
| `mudrika/llm.py` | Real model as the assistant, Prompt Guard 2 as the detector |
| `mudrika/demo.py` | The demo itself, shared by the local server and the online page |
| `mudrika/app.py` | Local web server. Users and agents have separate keys and separate routes |
| `mudrika/browser.py` | Runs the demo inside a browser |
| `mudrika/mcp_adapter.py` | Lets another AI assistant use the bank through the gateway |

A permission is an HMAC-SHA256 token tied to one user, one session, one tool and its
exact arguments. It has a unique nonce and expires after 60 seconds. It is marked as
used before the tool runs, so a crash or a race can never run the action twice.

The gateway labels each input with its source. The agent has no way to set a label.
The approval card is built from the gateway's data, not from what the agent says.

## Tests and evaluation

```
.venv\Scripts\python -X utf8 -m pytest -q
.venv\Scripts\python -X utf8 evaluate.py
```

## Use a real AI model, free

1. Make a free key at https://console.groq.com/keys.
2. Copy `.env.example` to `.env` and put the key after `GROQ_API_KEY=`. Never commit this file.
3. Refresh the page. The real models can now be chosen under *Assistant*.

```
.venv\Scripts\python -X utf8 evaluate_real.py
.venv\Scripts\python -X utf8 evaluate_hard.py openai/gpt-oss-120b qwen/qwen3.8-27b
```

Groq's free plan allows 10 requests a minute and 100 a day for each model (checked
21 December 2026). Answers are saved in `var/`, so a run stopped by the limit continues
where it left off. Everything the model reads is sent to Groq; never put real data in.

The harder attacks are in `data/hard_attacks.json`: 12 attacks, each in Hindi, Hinglish and
English, fixed before any model saw them. Do not edit that file after seeing results; write
a new set and report both.

## Put it online

The online demo is a static page. It runs the same Python gateway code inside
the visitor's browser with Pyodide, so it needs no server and no key. That suits a made-up
bank; a real deployment runs the gateway on a server the user and the agent cannot change.
Real-model answers are replayed from `data/recorded_answers.json`.

```
.venv\Scripts\python -X utf8 build_site.py site
```

Vercel builds it from `main` with the settings in `vercel.json`. The copy on GitHub Pages is
the `gh-pages` branch, updated by hand.

## Connect another assistant

Start the web app on your own computer, then add an MCP server to an assistant that supports it:
command `.venv\Scripts\python.exe`, arguments `-m mudrika.mcp_adapter`, working folder this
repository. Payment calls wait until you answer in the web app. Tested with a scripted MCP
client, not yet with a real assistant.

## What it does not do yet

- There is no speech input. "Voice" items are typed transcripts.
- Reply screening does not cover an MCP assistant, because its answers do not pass through the gateway.
- In the web demo the assistant and the gateway share one process. Over MCP they are separate,
  but an agent with free access to the same computer could still read local files.
- A user can still be tricked into pressing Allow. The warnings lower that risk; they do not remove it.
- The PIN is a stand-in for a real app's sign-in.

## Third-party parts

FastAPI, Uvicorn, HTTPX, MCP Python SDK, pytest. Through Groq: Qwen 3.8 27B, OpenAI GPT-OSS
120B and Meta Llama Prompt Guard 2. Pyodide runs the online demo. Claude, an AI assistant, was used to write the code.
