"""One MCP server in front of many.

Reads an `mcpServers` config (from --config PATH, --config-json JSON, the
MCP_GATEWAY_CONFIG or MCP_GATEWAY_CONFIG_JSON variable, else the bundled
servers.json), fills `${NAME}` placeholders with secrets from Doppler, and
serves every upstream server over stdio under its own name: tool `search` of
server `radius` becomes `radius_search`. The client supplies one credential,
DOPPLER_TOKEN, with DOPPLER_PROJECT and DOPPLER_CONFIG naming the Doppler config
that holds the upstream keys.
"""

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Iterable
from importlib.resources import files
from pathlib import Path
from typing import Any

from dopplersdk import DopplerSDK
from fastmcp import FastMCP
from fastmcp.server import create_proxy

PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Tools and prompts are published as "<server>_<name>" and resources as
# "<scheme>://<server>/<path>". Without "_" or "/" in server names those are
# unique (proofs/Namespacing.lean): server "a" with tool "b_c" and server "a_b"
# with tool "c" would both publish "a_b_c", hiding one. For http(s), ws and
# similar schemes the server name is the URL's host, which URL parsing
# rewrites unless it is lowercase, starts with a letter and is not punycode
# ("Radius" -> "radius", "123" -> "0.0.0.123"), and a rewritten name no longer
# routes back to its server.
SERVER_NAME = re.compile(r"(?!xn--)[a-z][a-z0-9-]*")


class ConfigError(Exception):
    pass


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise ConfigError(f"duplicate keys in the config: {', '.join(map(repr, duplicates))}")
    return dict(pairs)


def _read(path: str) -> str:
    return Path(path).expanduser().read_text(encoding="utf-8-sig")


def config_text(path: str | None = None, text: str | None = None) -> tuple[str, str]:
    """The config's text and where it came from. Arguments (--config,
    --config-json) come first, then MCP_GATEWAY_CONFIG_JSON or MCP_GATEWAY_CONFIG,
    then the bundled servers.json."""
    if text is not None:
        return text, "--config-json"
    if path is not None:
        if not path:
            raise ConfigError("--config needs a path")
        return _read(path), path
    env_text = os.environ.get("MCP_GATEWAY_CONFIG_JSON")
    env_path = os.environ.get("MCP_GATEWAY_CONFIG")
    if env_text and env_path:
        raise ConfigError("MCP_GATEWAY_CONFIG and MCP_GATEWAY_CONFIG_JSON are both set; set one of them")
    if env_text:
        return env_text, "MCP_GATEWAY_CONFIG_JSON"
    if env_path:
        return _read(env_path), env_path
    return files("mcp_gateway").joinpath("servers.json").read_text(encoding="utf-8"), "the bundled servers.json"


def load_config(path: str | None = None, text: str | None = None) -> dict[str, Any]:
    """The config from `config_text(path, text)`, checked to hold servers."""
    text, source = config_text(path, text)
    config = json.loads(text, object_pairs_hook=_unique_keys)
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if not servers or not isinstance(servers, dict):
        raise ConfigError(f"no servers under mcpServers in {source}")
    return config


def doppler_secrets(names: set[str]) -> dict[str, str]:
    """Values of `names` from Doppler, or {} when DOPPLER_TOKEN is unset."""
    token = os.environ.get("DOPPLER_TOKEN")
    if not token:
        return {}
    project = os.environ.get("DOPPLER_PROJECT")
    config = os.environ.get("DOPPLER_CONFIG")
    if not (project and config):
        raise ConfigError("set DOPPLER_PROJECT and DOPPLER_CONFIG to the Doppler config holding the upstream keys")
    try:
        listed = DopplerSDK(access_token=token).secrets.list(config=config, project=project).secrets
        # "computed" is the value with Doppler references resolved; "raw" may
        # still hold a reference, so it is never used.
        found = {name: listed[name]["computed"] for name in names if name in listed}
    except Exception as e:
        raise ConfigError(f"reading Doppler {project}/{config}: {e!r}") from e
    return {name: value for name, value in found.items() if isinstance(value, str)}


def map_strings(value: Any, f: Callable[[str], str]) -> Any:
    """`value` with `f` applied to every string in it except object keys."""
    if isinstance(value, str):
        return f(value)
    if isinstance(value, list):
        return [map_strings(v, f) for v in value]
    if isinstance(value, dict):
        return {k: map_strings(v, f) for k, v in value.items()}
    return value


def fill_secrets(config: Any) -> Any:
    """Replace each ${NAME} in a string value with Doppler's value, else the
    environment's. Keys are left alone; an empty value counts as missing."""
    names: set[str] = set()
    map_strings(config, lambda s: names.update(PLACEHOLDER.findall(s)) or s)
    if not names:
        return config
    values = {n: os.environ[n] for n in names if os.environ.get(n)}
    values |= {n: v for n, v in doppler_secrets(names).items() if v}
    missing = sorted(names - values.keys())
    if missing:
        where = "Doppler or the environment" if os.environ.get("DOPPLER_TOKEN") else "the environment (DOPPLER_TOKEN is not set)"
        raise ConfigError(f"{', '.join(missing)} not found in {where}")
    return map_strings(config, lambda s: PLACEHOLDER.sub(lambda m: values[m[1]], s))


def check_server_names(names: Iterable[str]) -> None:
    bad = [name for name in names if not SERVER_NAME.fullmatch(name)]
    if bad:
        raise ConfigError(
            "server names must be lowercase letters, digits and '-', start with a letter and not with 'xn--',"
            f" so that published names stay unique and routable: {', '.join(map(repr, bad))}"
        )


def mount_all(upstreams: dict[str, FastMCP]) -> FastMCP:
    """Serve every upstream's tools and prompts as `<server>_<name>`."""
    check_server_names(upstreams)
    gateway = FastMCP("mcp-gateway")
    for name, upstream in upstreams.items():
        gateway.mount(upstream, namespace=name)
    return gateway


def build(config: dict[str, Any]) -> FastMCP:
    servers = config["mcpServers"]
    check_server_names(servers)
    # mode="auto": negotiate each upstream's protocol era on its own instead of
    # mirroring the client's, so a client on a newer era still reaches older servers.
    return mount_all(
        {name: create_proxy({"mcpServers": {name: server}}, name=name, mode="auto") for name, server in servers.items()}
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="mcp-gateway",
        description="Serve several MCP servers as one, over stdio, with their keys from Doppler.",
        epilog="Without --config or --config-json, MCP_GATEWAY_CONFIG (a path) or MCP_GATEWAY_CONFIG_JSON "
        "(the config itself) is used if set, else the bundled servers.json.",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--config", metavar="PATH", help="read the mcpServers config from this file")
    source.add_argument("--config-json", metavar="JSON", help="the mcpServers config itself, as JSON")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None):
    args = parse_args(argv)
    try:
        gateway = build(fill_secrets(load_config(args.config, args.config_json)))
    except (ConfigError, OSError, ValueError) as e:
        sys.exit(f"mcp-gateway: {e}")
    gateway.run()


if __name__ == "__main__":
    main()
