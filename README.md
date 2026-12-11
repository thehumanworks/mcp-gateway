# MCP proxy

One stdio MCP server in front of several others. The client configures a single server and supplies a single credential, a Doppler token; the proxy reads every upstream server's key from Doppler and serves all their tools together.

With Nix and flakes enabled, you don't need a checkout, Python, uv, or PostgreSQL installed to run it.

## Run from GitHub

```sh
nix run github:thehumanworks/mcp-proxy
```

This starts a server, not a command prompt: it waits for an MCP client on standard input. It needs these variables in its environment:

| Variable | Meaning |
|---|---|
| `DOPPLER_TOKEN` | The one credential: a Doppler token that can read the config below |
| `DOPPLER_PROJECT`, `DOPPLER_CONFIG` | The Doppler config holding the upstream servers' keys |
| `MCP_PROXY_CONFIG` | Optional: path to your own servers file instead of the bundled `servers.json` |

For an MCP client that uses `mcpServers`:

```json
{
  "mcpServers": {
    "radius": {
      "command": "nix",
      "args": ["run", "github:thehumanworks/mcp-proxy"]
    }
  }
}
```

The client passes its own environment on, so start it where `DOPPLER_TOKEN`, `DOPPLER_PROJECT` and `DOPPLER_CONFIG` are set, or add them under `env`. Use `github:thehumanworks/mcp-proxy/COMMIT_SHA` to pin a revision. To build without starting the server, use `nix build github:thehumanworks/mcp-proxy`; the executable is `./result/bin/mcp-proxy`.

## Add a server

Upstream servers are listed in [`src/mcp_proxy/servers.json`](src/mcp_proxy/servers.json), in the usual `mcpServers` format: `url` and `headers` for remote servers, `command`, `args` and `env` for local ones. Write each secret as `${NAME}`; the proxy fills it in with the Doppler secret `NAME`, or, if Doppler has none, with the environment variable `NAME`. It refuses to start if a secret is missing.

```json
{
  "mcpServers": {
    "radius": {
      "url": "https://radius.pi.dev/mcp",
      "headers": { "Authorization": "Bearer ${RADIUS_API_KEY}" }
    },
    "github": {
      "url": "https://api.githubcopilot.com/mcp/",
      "headers": { "Authorization": "Bearer ${GITHUB_TOKEN}" }
    }
  }
}
```

Every tool is published under its server's name, so tool `search` of server `radius` becomes `radius_search`, and adding a server doesn't rename the others. Each upstream negotiates its own MCP protocol version, so a client on a newer version still reaches older servers.

## Develop locally

```sh
nix develop
uv sync --locked
uv run mcp-proxy
```

The shell provides Python 3.13, uv, a compiler, `pg_config`, and the libraries needed to build `psycopg2` from source. Use `uv add` to change dependencies and commit `pyproject.toml` and `uv.lock` together. The Nix package uses the same lock; it does not read `.venv` or install dependencies at startup.

Run `nix flake check` to build the package and check, without contacting Doppler or Radius, that the server refuses to start without its secrets and starts with them. The flake exposes outputs for Apple Silicon macOS, x86-64 Linux, and ARM64 Linux.
