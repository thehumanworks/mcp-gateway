# MCP gateway

One stdio MCP server in front of several others. The client configures a single server and supplies a single credential, a Doppler token; the gateway reads every upstream server's key from Doppler and serves all their tools together.

Run it straight from GitHub with [uv](https://docs.astral.sh/uv/) or Nix; neither needs a checkout.

## Run from GitHub

With uv (it fetches Python 3.12 or 3.13 if you have neither; every dependency installs from a wheel, so no compiler is needed):

```sh
uvx git+https://github.com/thehumanworks/mcp-gateway
```

With Nix and flakes enabled:

```sh
nix run github:thehumanworks/mcp-gateway
```

This starts a server, not a command prompt: it waits for an MCP client on standard input. It needs these variables in its environment:

| Variable | Meaning |
|---|---|
| `DOPPLER_TOKEN` | The one credential: a Doppler token that can read the config below |
| `DOPPLER_PROJECT`, `DOPPLER_CONFIG` | The Doppler config holding the upstream servers' keys |

## Choose the servers

Without options, the gateway serves the servers in the bundled [`servers.json`](src/mcp_gateway/servers.json). To serve your own list without changing the repository, give it the config as a file or inline. `uvx` passes everything after the package to the gateway; `nix run` passes everything after `--`:

```sh
uvx git+https://github.com/thehumanworks/mcp-gateway --config ~/servers.json
nix run github:thehumanworks/mcp-gateway -- --config ~/servers.json
nix run github:thehumanworks/mcp-gateway -- --config-json '{"mcpServers": {"radius": {"url": "https://radius.pi.dev/mcp", "headers": {"Authorization": "Bearer ${RADIUS_API_KEY}"}}}}'
```

| Option | Environment variable | Gives |
|---|---|---|
| `--config PATH` | `MCP_GATEWAY_CONFIG` | a file holding the config; `~` is expanded, and a relative path is relative to the directory the client starts the gateway in |
| `--config-json JSON` | `MCP_GATEWAY_CONFIG_JSON` | the config itself |

An option wins over the environment variables; setting both options, or both variables, is an error. Errors name where the config came from, e.g. `mcp-gateway: no servers under mcpServers in --config-json`.

## Use it from an MCP client

For a client that uses `mcpServers`, with the bundled servers:

```json
{
  "mcpServers": {
    "radius": {
      "command": "nix",
      "args": ["run", "github:thehumanworks/mcp-gateway"]
    }
  }
}
```

With your own servers file, run by uv or by Nix:

```json
{
  "mcpServers": {
    "gateway": {
      "command": "uvx",
      "args": ["git+https://github.com/thehumanworks/mcp-gateway", "--config", "/Users/me/servers.json"]
    }
  }
}
```

```json
{
  "mcpServers": {
    "gateway": {
      "command": "nix",
      "args": ["run", "github:thehumanworks/mcp-gateway", "--", "--config", "/Users/me/servers.json"]
    }
  }
}
```

Or with the config inline, so the client's file is all you need:

```json
{
  "mcpServers": {
    "gateway": {
      "command": "nix",
      "args": [
        "run", "github:thehumanworks/mcp-gateway", "--",
        "--config-json", "{\"mcpServers\": {\"radius\": {\"url\": \"https://radius.pi.dev/mcp\", \"headers\": {\"Authorization\": \"Bearer \\u0024{RADIUS_API_KEY}\"}}}}"
      ]
    }
  }
}
```

Some clients, Claude Code among them, replace `${VAR}` in `args` themselves before starting the gateway, which would put the key in the arguments or fail when the client has no such variable. Writing `$` as the JSON escape `\u0024` inside the inline config, as above, hides the placeholder from the client; the gateway decodes the JSON before filling in secrets, so it still sees `${RADIUS_API_KEY}`. A file given with `--config` needs no escaping.

The client passes its own environment on, so start it where `DOPPLER_TOKEN`, `DOPPLER_PROJECT` and `DOPPLER_CONFIG` are set, or add them under `env`. To pin a revision, use `git+https://github.com/thehumanworks/mcp-gateway@COMMIT_SHA` with uvx, or `github:thehumanworks/mcp-gateway/COMMIT_SHA` with Nix. Nix reuses an unpinned `github:` reference for up to an hour (its `tarball-ttl`), so a new commit can take that long to reach an unpinned client. To build without starting the server, use `nix build github:thehumanworks/mcp-gateway`; the executable is `./result/bin/mcp-gateway`.

## Add a server

Upstream servers are listed in the config (the bundled [`src/mcp_gateway/servers.json`](src/mcp_gateway/servers.json) or your own), in the usual `mcpServers` format: `url` and `headers` for remote servers, `command`, `args` and `env` for local ones. Write each secret as `${NAME}` in a string value; the gateway fills it in with the Doppler secret `NAME`, or, if Doppler has none, with the environment variable `NAME`. An empty value counts as missing, and the gateway refuses to start if any `${NAME}` in the file is missing. Keys are never filled in, a secret's value is inserted as it is (a `${...}` inside it stays literal), and a file that repeats a key is refused.

Server names must be lowercase letters, digits and `-`, start with a letter and not start with `xn--`, for example `radius` or `github-2`.

```json
{
  "mcpServers": {
    "radius": {
      "url": "https://radius.pi.dev/mcp",
      "headers": { "Authorization": "Bearer ${RADIUS_API_KEY}" }
    },
    "github": {
      "command": "docker",
      "args": ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN", "ghcr.io/github/github-mcp-server"],
      "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}" }
    }
  }
}
```

A local (stdio) server such as `github` above runs as a child process of the gateway, on the machine the gateway runs on, so its command must be installed there. It gets `HOME`, `LOGNAME`, `PATH`, `SHELL`, `TERM` and `USER` from the gateway's environment and the variables in its `env`, nothing else: `DOPPLER_TOKEN` never reaches it, and a key reaches it only through its `env`, `args` or `command`.

Every tool and prompt is published under its server's name, so tool `search` of server `radius` becomes `radius_search`, and adding a server doesn't rename the others. Resources become `scheme://server/path`; a resource URI without `scheme://` is published unchanged, so two servers offering the same such URI hide one another. Each upstream negotiates its own MCP protocol version, so a client on a newer version still reaches older servers.

## Develop locally

```sh
nix develop
uv sync --locked
uv run mcp-gateway
uv run pytest
```

The shell provides Python 3.13, uv, nixfmt and Lean. Use `uv add` to change dependencies and commit `pyproject.toml` and `uv.lock` together. The Nix package uses the same lock; it does not read `.venv` or install dependencies at startup.

Run `nix flake check` to build the package, run the tests and check the proofs, without contacting Doppler or Radius. The flake exposes outputs for Apple Silicon macOS, x86-64 Linux, and ARM64 Linux.

## Tests and proofs

`uv run pytest` runs the tests in [`tests/`](tests/). Most are property-based tests written with [Hegel](https://hegel.dev) (`hegeltest`), which draw thousands of configs, secrets and names, including quotes, backslashes, NUL, lone surrogates and placeholder syntax:

- secrets: every `${NAME}` in a string value becomes its secret and nothing else changes; keys are left alone; values are never expanded again; each secret resolves Doppler first, then the environment, else the gateway refuses to start and names exactly what is missing; a malformed Doppler response is an error, never a traceback;
- the config: exactly the well-formed configs load, repeated keys are refused, `--config`, `--config-json` and their two variables load any config the same way, and `main()` either starts or exits with one `mcp-gateway: ...` line, whatever the config holds and however it is given;
- names: the name check accepts exactly the names the proof assumes, and the real FastMCP gateway publishes every tool, prompt and resource once, under its server, routed back to it;
- end to end: the `mcp-gateway` executable over stdio, given its config by `--config` and by `--config-json`, in front of two upstreams, each receiving its own secret. With `DOPPLER_TOKEN`, `DOPPLER_PROJECT` and `DOPPLER_CONFIG` set, one more test reaches Radius with the key from Doppler.

[`proofs/Namespacing.lean`](proofs/Namespacing.lean) proves in Lean 4 that published names are unique when server names contain no `_` or `/`, and that without that rule two servers can publish the same tool name (server `a` with tool `b_c`, server `a_b` with tool `c`). Check it with `lean proofs/Namespacing.lean` in `nix develop`.
