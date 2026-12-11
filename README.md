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

Upstream servers are listed in [`src/mcp_proxy/servers.json`](src/mcp_proxy/servers.json), in the usual `mcpServers` format: `url` and `headers` for remote servers, `command`, `args` and `env` for local ones. Write each secret as `${NAME}` in a string value; the proxy fills it in with the Doppler secret `NAME`, or, if Doppler has none, with the environment variable `NAME`. An empty value counts as missing, and the proxy refuses to start if any `${NAME}` in the file is missing. Keys are never filled in, a secret's value is inserted as it is (a `${...}` inside it stays literal), and a file that repeats a key is refused.

Server names must be lowercase letters, digits and `-`, start with a letter and not start with `xn--`, for example `radius` or `github-2`.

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

Every tool and prompt is published under its server's name, so tool `search` of server `radius` becomes `radius_search`, and adding a server doesn't rename the others. Resources become `scheme://server/path`; a resource URI without `scheme://` is published unchanged, so two servers offering the same such URI hide one another. Each upstream negotiates its own MCP protocol version, so a client on a newer version still reaches older servers.

## Develop locally

```sh
nix develop
uv sync --locked
uv run mcp-proxy
uv run pytest
```

The shell provides Python 3.13, uv, a compiler, `pg_config`, and the libraries needed to build `psycopg2` from source. Use `uv add` to change dependencies and commit `pyproject.toml` and `uv.lock` together. The Nix package uses the same lock; it does not read `.venv` or install dependencies at startup.

Run `nix flake check` to build the package, run the tests and check the proofs, without contacting Doppler or Radius. The flake exposes outputs for Apple Silicon macOS, x86-64 Linux, and ARM64 Linux.

## Tests and proofs

`uv run pytest` runs the tests in [`tests/`](tests/). Most are property-based tests written with [Hegel](https://hegel.dev) (`hegeltest`), which draw thousands of configs, secrets and names, including quotes, backslashes, NUL, lone surrogates and placeholder syntax:

- secrets: every `${NAME}` in a string value becomes its secret and nothing else changes; keys are left alone; values are never expanded again; each secret resolves Doppler first, then the environment, else the proxy refuses to start and names exactly what is missing; a malformed Doppler response is an error, never a traceback;
- the servers file: exactly the well-formed files load, repeated keys are refused, and `main()` either starts or exits with one `mcp-proxy: ...` line, whatever the file holds;
- names: the name check accepts exactly the names the proof assumes, and the real FastMCP gateway publishes every tool, prompt and resource once, under its server, routed back to it;
- end to end: the `mcp-proxy` executable over stdio in front of two upstreams, each receiving its own secret. With `DOPPLER_TOKEN`, `DOPPLER_PROJECT` and `DOPPLER_CONFIG` set, one more test reaches Radius with the key from Doppler.

[`proofs/Namespacing.lean`](proofs/Namespacing.lean) proves in Lean 4 that published names are unique when server names contain no `_` or `/`, and that without that rule two servers can publish the same tool name (server `a` with tool `b_c`, server `a_b` with tool `c`). Check it with `lean proofs/Namespacing.lean` in `nix develop`.
