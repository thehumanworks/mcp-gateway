# MCP proxy

A stdio MCP server that forwards requests to Radius. With Nix and flakes enabled, you don't need a checkout, Python, uv, or PostgreSQL installed to run it.

## Run from GitHub

Replace `OWNER/REPO` with the GitHub repository containing this flake:

```sh
nix run github:OWNER/REPO
```

This starts a server, not a command prompt. It waits for an MCP client on standard input. For protected Radius requests, make `RADIUS_API_KEY` available in the server process's environment. Keep the key out of the repository and Nix expressions.

For an MCP client that uses `mcpServers`, configure the stdio command as follows:

```json
{
  "mcpServers": {
    "radius-proxy": {
      "command": "nix",
      "args": ["run", "github:OWNER/REPO"]
    }
  }
}
```

Use `github:OWNER/REPO/COMMIT_SHA` instead of the default branch to pin a deployment. To build without starting the server, use `nix build github:OWNER/REPO`; the executable is `./result/bin/mcp-proxy`.

## Develop locally

```sh
nix develop
uv sync --locked
uv run mcp-proxy
```

The shell provides Python 3.13, uv, a compiler, `pg_config`, and the libraries needed to build `psycopg2` from source. Use `uv add` to change dependencies and commit `pyproject.toml` and `uv.lock` together. The Nix package uses the same lock; it does not read `.venv` or install dependencies at startup.

Run `nix flake check` to build the package, import the Doppler SDK and PostgreSQL driver, and start the packaged server without contacting Radius. The flake exposes outputs for Apple Silicon macOS, x86-64 Linux, and ARM64 Linux.
