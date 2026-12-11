"""Published names: the links between proofs/Namespacing.lean and the code.

The proofs show that `<server>_<name>` and `<scheme>://<server>/<path>` are
unique when server names satisfy `validName`. These tests check what a proof
cannot: that `check_server_names` accepts exactly `validName`, and that the real
FastMCP gateway publishes those forms and routes each name to its own upstream.
"""

import asyncio
import string

import hegel
import pytest
from fastmcp import Client, FastMCP
from hegel import generators as gs
from pydantic import ValidationError

from mcp_gateway.main import ConfigError, build, check_server_names, mount_all

ALLOWED = set(string.ascii_lowercase + string.digits + "-")


def valid_name(name):
    """`validName` from proofs/Namespacing.lean."""
    return name[:1] in set(string.ascii_lowercase) and all(c in ALLOWED for c in name) and not name.startswith("xn--")


SERVER = gs.from_regex(r"[a-z][a-z0-9-]*", fullmatch=True).filter(lambda s: not s.startswith("xn--"))
# MCP tool and prompt names: 1 to 128 of A-Z a-z 0-9 _ - .
NAME = gs.from_regex(r"[A-Za-z0-9_.-]{1,128}", fullmatch=True)
# Characters that look allowed or are separators: "_" "/" ":" newline,
# non-ASCII letters and digits that str.isalnum() accepts, NUL.
HOSTILE = gs.sampled_from(["_", "/", ":", ".", " ", "\n", "\x00", "é", "ß", "Ａ", "²", "١", "\u212a", "A", "Z"])


@gs.composite
def near_valid(tc):
    """A valid name with one hostile character inserted, a leading digit or
    hyphen, or an `xn--` prefix."""
    name = tc.draw(SERVER)
    how = tc.draw(gs.sampled_from(["insert", "lead", "punycode"]))
    if how == "lead":
        return tc.draw(gs.sampled_from("0123456789-")) + name
    if how == "punycode":
        return "xn--" + name
    at = tc.draw(gs.integers(0, len(name)))
    return name[:at] + tc.draw(HOSTILE) + name[at:]


@hegel.test(test_cases=3000)
def test_server_name_check_accepts_exactly_valid_names(tc):
    name = tc.draw(gs.one_of(gs.text(), SERVER, near_valid()))
    try:
        check_server_names([name])
        accepted = True
    except ConfigError:
        accepted = False
    assert accepted == valid_name(name)


@gs.composite
def servers_with_names(tc):
    """{server: [names]} where names often start with another server's name
    and "_", the shape that collides when server names may contain "_"."""
    servers = tc.draw(gs.lists(SERVER, min_size=1, max_size=4, unique=True))
    prefixed = gs.sampled_from(servers).flat_map(lambda s: NAME.map(lambda n: (s + "_" + n)[:128]))
    names = gs.lists(gs.one_of(NAME, prefixed), min_size=1, max_size=4, unique=True)
    return {s: tc.draw(names) for s in servers}


def marker(text):
    def fn() -> str:
        return text

    return fn


def upstream(server, tools=(), prompts=(), resources=()):
    up = FastMCP(server)
    for t in tools:
        up.tool(marker(f"{server}/{t}"), name=t)
    for p in prompts:
        up.prompt(marker(f"{server}/{p}"), name=p)
    for uri in resources:
        up.resource(uri)(marker(f"{server}/{uri}"))
    return up


async def published_tools(gateway):
    async with Client(gateway) as c:
        names = [t.name for t in await c.list_tools()]
        return names, {n: (await c.call_tool(n, {})).content[0].text for n in names}


async def published_prompts(gateway):
    async with Client(gateway) as c:
        names = [p.name for p in await c.list_prompts()]
        return names, {n: (await c.get_prompt(n)).messages[0].content.text for n in names}


@hegel.test(test_cases=300)
def test_each_tool_is_published_once_as_server_underscore_tool(tc):
    servers = tc.draw(servers_with_names())
    names, results = asyncio.run(published_tools(mount_all({s: upstream(s, tools=ts) for s, ts in servers.items()})))
    expected = {f"{s}_{t}": f"{s}/{t}" for s, ts in servers.items() for t in ts}
    assert sorted(names) == sorted(expected) and results == expected


@hegel.test(test_cases=300)
def test_each_prompt_is_published_once_as_server_underscore_prompt(tc):
    servers = tc.draw(servers_with_names())
    names, results = asyncio.run(published_prompts(mount_all({s: upstream(s, prompts=ps) for s, ps in servers.items()})))
    expected = {f"{s}_{p}": f"{s}/{p}" for s, ps in servers.items() for p in ps}
    assert sorted(names) == sorted(expected) and results == expected


# Special schemes put the server name in the URL host, where parsing can rewrite it.
SCHEME = gs.one_of(
    gs.sampled_from(["http", "https", "ws", "wss", "ftp", "file"]),
    gs.from_regex(r"[a-z][a-z0-9+.-]{0,8}", fullmatch=True),
)
# A first segment of "." or ".." is left out because of a FastMCP finding:
# see test_fastmcp_cannot_read_namespaced_dot_resources below.
PATH = gs.from_regex(r"[a-z0-9._~-]{1,12}(/[a-z0-9._~-]{1,12}){0,2}", fullmatch=True).filter(
    lambda p: p.split("/")[0] not in (".", "..")
)


@gs.composite
def servers_with_resources(tc):
    servers = tc.draw(gs.lists(SERVER, min_size=1, max_size=3, unique=True))
    # Paths often start with another server's name, as a namespaced path does.
    path = gs.one_of(PATH, gs.tuples(gs.sampled_from(servers), PATH).map(lambda sp: sp[0].lower() + "/" + sp[1]))
    uris = gs.lists(gs.tuples(SCHEME, path).map(lambda sp: f"{sp[0]}://{sp[1]}"), min_size=1, max_size=3, unique=True)
    return {s: tc.draw(uris) for s in servers}


async def listed_resources(server):
    async with Client(server) as c:
        uris = [str(r.uri) for r in await c.list_resources()]
        return uris, {u: (await c.read_resource(u))[0].text for u in uris}


@hegel.test(test_cases=200)
def test_each_resource_is_published_once_under_its_server(tc):
    servers = tc.draw(servers_with_resources())
    try:
        upstreams = {s: upstream(s, resources=us) for s, us in servers.items()}
    except ValidationError:
        tc.reject()  # not a valid URL (e.g. "http://.0"): no upstream can expose it
    expected = {}
    for s, up in upstreams.items():
        # Compare with the URIs each upstream itself lists, after any
        # normalisation FastMCP applies, in the documented scheme://server/path form.
        own, contents = asyncio.run(listed_resources(up))
        for uri in own:
            scheme, path = uri.split("://", 1)
            expected[f"{scheme}://{s}/{path}"] = contents[uri]
    uris, contents = asyncio.run(listed_resources(mount_all(upstreams)))
    assert sorted(uris) == sorted(expected) and contents == expected


@hegel.test(test_cases=500)
def test_mount_all_refuses_invalid_server_names(tc):
    bad = tc.draw(gs.one_of(gs.text().filter(lambda s: not valid_name(s)), near_valid()))
    good = tc.draw(gs.lists(SERVER, max_size=3, unique=True))
    with pytest.raises(ConfigError, match="server names must be"):
        mount_all({name: FastMCP(name) for name in [*good, bad]})


@hegel.test(test_cases=500)
def test_build_refuses_invalid_server_names_before_reading_entries(tc):
    # The naming error comes first, even when the entry itself is malformed.
    bad = tc.draw(gs.one_of(gs.text().filter(lambda s: not valid_name(s)), near_valid()))
    entry = tc.draw(gs.one_of(gs.just({"url": "https://example.invalid/mcp"}), gs.integers(), gs.none()))
    with pytest.raises(ConfigError, match="server names must be"):
        build({"mcpServers": {bad: entry}})


@pytest.mark.xfail(strict=True, reason="FastMCP finding, not this gateway's")
@pytest.mark.parametrize("uri", ["a://.", "a://.."])
def test_fastmcp_cannot_read_namespaced_dot_resources(uri):
    # FastMCP 4.2.8 lists upstream resource "a://." as "a://ns/." but
    # normalises the URI of a read request to "a://ns/", which then matches no
    # resource. Strict: when FastMCP fixes this, this test fails, and the
    # exclusion in PATH above should go.
    up = upstream("ns", resources=[uri])
    uris, contents = asyncio.run(listed_resources(mount_all({"ns": up})))
    assert contents == {uris[0]: f"ns/{uri}"}
