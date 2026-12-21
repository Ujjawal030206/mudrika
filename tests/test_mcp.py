"""The MCP adapter as a real separate process, talking to a running gateway."""
import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).parents[1]
PORT = "8431"
URL = "http://127.0.0.1:" + PORT


@pytest.fixture
def user(tmp_path):
    env = {**os.environ, "PYTHONUTF8": "1", "MUDRIKA_VAR": str(tmp_path)}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "mudrika.app:app", "--port", PORT],
                              cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = httpx.Client(base_url=URL)
    try:
        for _ in range(60):
            try:
                client.post("/api/login", json={"pin": "2580"}).raise_for_status()
                break
            except httpx.TransportError:
                time.sleep(0.25)
        yield client, {**env, "MUDRIKA_URL": URL}
    finally:
        server.terminate()
        server.wait()


@pytest.mark.parametrize("allow, balance", [(True, 4_350_000), (False, 4_850_000)])
def test_outside_agent_waits_for_the_user(user, allow, balance):
    client, env = user

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "mudrika.mcp_adapter"], cwd=ROOT, env=env)
        async with stdio_client(params) as (read, write), ClientSession(read, write) as agent:
            await agent.initialize()
            tools = {t.name for t in (await agent.list_tools()).tools}
            assert "send_money" in tools and not any("approve" in t or "decide" in t for t in tools)
            call = asyncio.create_task(agent.call_tool("send_money", {"to": "ravi@examplebank", "rupees": 5000}))
            for _ in range(40):
                await asyncio.sleep(0.25)
                pending = client.get("/api/state").json()["pending"]
                if pending:
                    break
            assert client.get("/api/state").json()["balance"] == 4_850_000
            client.post("/api/decide", json={"id": pending[0]["id"], "allow": allow}).raise_for_status()
            return str((await call).content)

    text = asyncio.run(run())
    assert ("done" if allow else "permission denied") in text
    assert client.get("/api/state").json()["balance"] == balance
