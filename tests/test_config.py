"""Loading the servers file, and how main() fails."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import hegel
import pytest
from fastmcp import FastMCP
from hegel import generators as gs

from mcp_proxy.main import ConfigError, load_config, main
from support import NAMES, environment, json_values, text_with_placeholders

SERVER_NAMES = gs.one_of(gs.from_regex(r"[a-z][a-z0-9-]*", fullmatch=True), gs.text())


def load_text(text, encoding="utf-8"):
    """load_config() on a servers file holding `text`."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "servers.json"
        path.write_bytes(text if isinstance(text, bytes) else text.encode(encoding, "surrogatepass"))
        with environment({"MCP_PROXY_CONFIG": str(path)}):
            return load_config()


def well_formed(value):
    return isinstance(value, dict) and isinstance(value.get("mcpServers"), dict) and bool(value["mcpServers"])


@gs.composite
def configs(tc):
    """Any JSON value, or an object with mcpServers holding any entries."""
    strings = text_with_placeholders(NAMES)
    if tc.draw(gs.booleans()):
        return tc.draw(json_values(strings))
    entry = gs.one_of(
        json_values(strings),
        gs.fixed_dicts({"url": strings}, optional={"headers": gs.dicts(strings, strings, max_size=2)}),
        gs.fixed_dicts({"command": strings}, optional={"args": gs.lists(strings, max_size=3), "env": gs.dicts(strings, strings, max_size=2)}),
    )
    servers = tc.draw(gs.dicts(SERVER_NAMES, entry, max_size=3))
    return {"mcpServers": servers} | tc.draw(gs.dicts(strings, json_values(strings), max_size=2))


@hegel.test(test_cases=2000)
def test_load_config_returns_exactly_well_formed_files(tc):
    value = tc.draw(configs())
    text = json.dumps(value)
    try:
        loaded = load_text(text)
    except ConfigError:
        assert not well_formed(value)
        return
    assert well_formed(value) and json.dumps(loaded) == text


@gs.composite
def duplicated(tc):
    """A servers file in which one object, at one of several depths, repeats a key."""
    key = tc.draw(gs.text())
    others = tc.draw(gs.lists(gs.text().filter(lambda k: k != key), max_size=3, unique=True))
    pairs = [(k, 1) for k in others] + [(key, 1), (key, 2)]
    pairs = tc.draw(gs.permutations(pairs))
    obj = "{" + ", ".join(f"{json.dumps(k)}: {v}" for k, v in pairs) + "}"
    template = tc.draw(gs.sampled_from(["{{\"mcpServers\": {0}}}", "{{\"mcpServers\": {{\"s\": {{\"headers\": {0}}}}}}}", "{0}"]))
    return key, template.format(obj)


@hegel.test(test_cases=1000)
def test_duplicate_keys_are_refused_and_named(tc):
    # json.loads keeps the last of two equal keys, which would silently drop a
    # server or a header; the loader refuses the file instead.
    key, text = tc.draw(duplicated())
    with pytest.raises(ConfigError, match="duplicate keys") as error:
        load_text(text)
    assert repr(key) in str(error.value)


@gs.composite
def servers_files(tc):
    """Bytes of a servers file: arbitrary bytes, text, or JSON of any config."""
    kind = tc.draw(gs.sampled_from(["bytes", "text", "json", "startable"]))
    if kind == "startable":
        name = gs.from_regex(r"[a-z][a-z0-9-]*", fullmatch=True).filter(lambda s: not s.startswith("xn--"))
        entry = gs.one_of(gs.fixed_dicts({"url": gs.text()}), gs.fixed_dicts({"command": gs.text(), "args": gs.lists(gs.text())}))
        return json.dumps({"mcpServers": tc.draw(gs.dicts(name, entry, min_size=1, max_size=3))}).encode()
    if kind == "bytes":
        return tc.draw(gs.binary())
    if kind == "text":
        return tc.draw(gs.text()).encode("utf-8", "surrogatepass")
    return json.dumps(tc.draw(configs())).encode()


@hegel.test(test_cases=1000)
def test_main_never_fails_with_a_traceback(tc):
    # Whatever the servers file and environment hold, main() either starts the
    # gateway or exits with one "mcp-proxy: ..." line.
    content = tc.draw(servers_files())
    env = tc.draw(gs.dicts(NAMES.filter(lambda n: n != "MCP_PROXY_CONFIG"), gs.text(alphabet="ab${}", max_size=4), max_size=3))
    with tempfile.TemporaryDirectory() as d, mock.patch.object(FastMCP, "run") as run:
        path = Path(d) / "servers.json"
        path.write_bytes(content)
        with environment(env | {"MCP_PROXY_CONFIG": str(path)}):
            try:
                main()
            except SystemExit as e:
                tc.event("exited")
                assert isinstance(e.code, str) and e.code.startswith("mcp-proxy: ")
                return
    tc.event("started")
    run.assert_called_once()


def test_bundled_config_serves_radius_with_its_key():
    with environment():
        assert load_config() == {
            "mcpServers": {
                "radius": {
                    "url": "https://radius.pi.dev/mcp",
                    "headers": {"Authorization": "Bearer ${RADIUS_API_KEY}"},
                }
            }
        }


def test_servers_file_with_byte_order_mark_loads():
    assert load_text('﻿{"mcpServers": {"a": {"url": "u"}}}') == {"mcpServers": {"a": {"url": "u"}}}


def test_servers_file_path_expands_home(tmp_path):
    (tmp_path / "s.json").write_text('{"mcpServers": {"a": {"url": "u"}}}')
    with environment({"HOME": str(tmp_path), "MCP_PROXY_CONFIG": "~/s.json"}):
        assert load_config() == {"mcpServers": {"a": {"url": "u"}}}


def test_missing_servers_file_exits_with_one_line(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-c", "from mcp_proxy.main import main; main()"],
        env={"PATH": os.environ["PATH"], "MCP_PROXY_CONFIG": str(tmp_path / "absent.json")},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )
    assert result.returncode == 1
    assert result.stderr.startswith("mcp-proxy: [Errno 2] No such file or directory") and result.stderr.count("\n") == 1
