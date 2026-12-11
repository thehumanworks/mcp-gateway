"""End to end: the mcp-proxy executable over stdio, in front of stdio upstreams."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

GATEWAY = Path(sys.executable).with_name("mcp-proxy")
UPSTREAM = Path(__file__).with_name("upstream.py")
# Quotes, a backslash, non-ASCII and placeholder syntax must reach the upstream as written.
ONE_KEY = 'k"e\\y é ${TWO_KEY}'
TWO_KEY = "two-key"


def upstream(name, secret):
    return {"command": sys.executable, "args": ["-I", str(UPSTREAM), name], "env": {"UPSTREAM_SECRET": secret}}


async def session(env, calls):
    async with Client(StdioTransport(command=str(GATEWAY), args=[], env=env)) as client:
        names = sorted(t.name for t in await client.list_tools())
        return names, {name: (await client.call_tool(name, {})).content[0].text for name in calls}


@pytest.fixture(scope="module")
def two_upstreams(tmp_path_factory):
    config = tmp_path_factory.mktemp("config") / "servers.json"
    config.write_text(
        json.dumps({"mcpServers": {"one": upstream("one", "${ONE_KEY}"), "two": upstream("two", "Bearer ${TWO_KEY}")}})
    )
    env = {"PATH": os.environ["PATH"], "MCP_PROXY_CONFIG": str(config), "ONE_KEY": ONE_KEY, "TWO_KEY": TWO_KEY}
    return asyncio.run(asyncio.wait_for(session(env, ["one_name", "two_name", "one_secret", "two_secret"]), 120))


def test_gateway_lists_every_upstream_tool_under_its_server(two_upstreams):
    names, results = two_upstreams
    assert names == ["one_name", "one_secret", "two_name", "two_secret"]
    assert (results["one_name"], results["two_name"]) == ("one", "two")


def test_each_upstream_receives_its_own_secret(two_upstreams):
    _, results = two_upstreams
    assert (results["one_secret"], results["two_secret"]) == (ONE_KEY, "Bearer " + TWO_KEY)


@pytest.mark.skipif(
    not all(os.environ.get(v) for v in ("DOPPLER_TOKEN", "DOPPLER_PROJECT", "DOPPLER_CONFIG")),
    reason="live check: needs DOPPLER_TOKEN, DOPPLER_PROJECT and DOPPLER_CONFIG",
)
def test_bundled_config_reaches_radius_with_the_key_from_doppler():
    # Radius refuses unauthenticated requests, so any tools at all show that
    # the key came from Doppler; RADIUS_API_KEY is not in the environment.
    env = {v: os.environ[v] for v in ("PATH", "HOME", "DOPPLER_TOKEN", "DOPPLER_PROJECT", "DOPPLER_CONFIG")}
    names, _ = asyncio.run(asyncio.wait_for(session(env, []), 120))
    assert names and all(n.startswith("radius_") for n in names)
