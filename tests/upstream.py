"""A stdio MCP server for the end-to-end tests: `python upstream.py NAME`.

Its tool `secret` returns the UPSTREAM_SECRET it was started with, and `name`
returns NAME, so a test can see which upstream answered and with what key."""

import os
import sys

from fastmcp import FastMCP

server = FastMCP(sys.argv[1])


@server.tool
def secret() -> str:
    return os.environ.get("UPSTREAM_SECRET", "")


@server.tool
def name() -> str:
    return sys.argv[1]


server.run(show_banner=False)
