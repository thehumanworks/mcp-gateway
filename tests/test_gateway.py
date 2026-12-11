"""End to end: the mcp-gateway executable over stdio, in front of stdio upstreams."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

GATEWAY = Path(sys.executable).with_name("mcp-gateway")
UPSTREAM = Path(__file__).with_name("upstream.py")
# Quotes, a backslash, non-ASCII and placeholder syntax must reach the upstream as written.
ONE_KEY = 'k"e\\y é ${TWO_KEY}'
TWO_KEY = "two-key"


def upstream(name, secret):
    return {"command": sys.executable, "args": ["-I", str(UPSTREAM), name], "env": {"UPSTREAM_SECRET": secret}}


async def session(env, calls, args=()):
    async with Client(StdioTransport(command=str(GATEWAY), args=list(args), env=env)) as client:
        names = sorted(t.name for t in await client.list_tools())
        return names, {name: (await client.call_tool(name, {})).content[0].text for name in calls}


@pytest.fixture(scope="module", params=["--config", "--config-json"])
def two_upstreams(request, tmp_path_factory):
    # The gateway is given its config on the command line, as a file or inline.
    config = json.dumps({"mcpServers": {"one": upstream("one", "${ONE_KEY}"), "two": upstream("two", "Bearer ${TWO_KEY}")}})
    if request.param == "--config":
        path = tmp_path_factory.mktemp("config") / "servers.json"
        path.write_text(config)
        args = ["--config", str(path)]
    else:
        args = ["--config-json", config]
    env = {"PATH": os.environ["PATH"], "ONE_KEY": ONE_KEY, "TWO_KEY": TWO_KEY}
    calls = ["one_name", "two_name", "one_secret", "two_secret"]
    return asyncio.run(asyncio.wait_for(session(env, calls, args), 120))


def test_gateway_lists_every_upstream_tool_under_its_server(two_upstreams):
    names, results = two_upstreams
    assert names == ["one_getenv", "one_name", "one_secret", "two_getenv", "two_name", "two_secret"]
    assert (results["one_name"], results["two_name"]) == ("one", "two")


def test_each_upstream_receives_its_own_secret(two_upstreams):
    _, results = two_upstreams
    assert (results["one_secret"], results["two_secret"]) == (ONE_KEY, "Bearer " + TWO_KEY)


async def getenv(args, env, variables):
    async with Client(StdioTransport(command=str(GATEWAY), args=args, env=env)) as client:
        return {v: (await client.call_tool("one_getenv", {"variable": v})).content[0].text for v in variables}


def test_stdio_upstreams_never_see_the_gateways_doppler_token():
    # A stdio upstream gets HOME, LOGNAME, PATH, SHELL, TERM and USER plus its
    # own "env", never the rest of the gateway's environment. The config has no
    # placeholders, so the fake token is never sent to Doppler either.
    config = json.dumps({"mcpServers": {"one": upstream("one", "literal")}})
    env = {"PATH": os.environ["PATH"], "DOPPLER_TOKEN": "dp.must-not-leak", "DOPPLER_PROJECT": "p", "DOPPLER_CONFIG": "c", "OTHER_SECRET": "x"}
    seen = asyncio.run(asyncio.wait_for(getenv(["--config-json", config], env, ["DOPPLER_TOKEN", "OTHER_SECRET", "UPSTREAM_SECRET", "PATH"]), 120))
    assert seen == {"DOPPLER_TOKEN": "<unset>", "OTHER_SECRET": "<unset>", "UPSTREAM_SECRET": "literal", "PATH": os.environ["PATH"]}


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
