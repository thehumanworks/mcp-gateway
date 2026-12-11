"""One MCP server in front of many.

Reads an `mcpServers` config (the bundled servers.json, or the file named by
MCP_PROXY_CONFIG), fills `${NAME}` placeholders with secrets from Doppler, and
serves every upstream server over stdio under its own name: tool `search` of
server `radius` becomes `radius_search`. The client supplies one credential,
DOPPLER_TOKEN, with DOPPLER_PROJECT and DOPPLER_CONFIG naming the Doppler config
that holds the upstream keys.
"""

import json
import os
import re
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

from dopplersdk import DopplerSDK
from fastmcp import FastMCP
from fastmcp.server import create_proxy

PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(Exception):
    pass


def load_config() -> dict[str, Any]:
    path = os.environ.get("MCP_PROXY_CONFIG")
    if path:
        text = Path(path).expanduser().read_text()
    else:
        text = files("mcp_proxy").joinpath("servers.json").read_text()
    config = json.loads(text)
    if not config.get("mcpServers"):
        raise ConfigError(f"no servers under mcpServers in {path or 'servers.json'}")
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
    except Exception as e:
        raise ConfigError(f"reading Doppler {project}/{config}: {e}") from e
    return {name: s.get("computed") or s.get("raw") for name, s in listed.items() if name in names}


def fill_secrets(config: dict[str, Any]) -> dict[str, Any]:
    """Replace each ${NAME} with Doppler's value, else the environment's."""
    text = json.dumps(config)
    names = set(PLACEHOLDER.findall(text))
    if not names:
        return config
    values = {n: os.environ[n] for n in names if os.environ.get(n)}
    values |= {n: v for n, v in doppler_secrets(names).items() if v}
    missing = sorted(names - values.keys())
    if missing:
        where = "Doppler or the environment" if os.environ.get("DOPPLER_TOKEN") else "the environment (DOPPLER_TOKEN is not set)"
        raise ConfigError(f"{', '.join(missing)} not found in {where}")
    return json.loads(PLACEHOLDER.sub(lambda m: json.dumps(values[m[1]])[1:-1], text))


def build(config: dict[str, Any]) -> FastMCP:
    gateway = FastMCP("mcp-proxy")
    for name, server in config["mcpServers"].items():
        # mode="auto": negotiate each upstream's protocol era on its own instead of
        # mirroring the client's, so a client on a newer era still reaches older servers.
        upstream = create_proxy({"mcpServers": {name: server}}, name=name, mode="auto")
        gateway.mount(upstream, namespace=name)
    return gateway


def main():
    try:
        gateway = build(fill_secrets(load_config()))
    except (ConfigError, OSError, ValueError) as e:
        sys.exit(f"mcp-proxy: {e}")
    gateway.run()


if __name__ == "__main__":
    main()
