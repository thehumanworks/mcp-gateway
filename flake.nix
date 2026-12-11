{
  description = "MCP gateway application and uv development shell";

  inputs = {
    nixpkgs.url = "https://flakehub.com/f/NixOS/nixpkgs/0";
    pyproject-nix.url = "github:pyproject-nix/pyproject.nix";
    pyproject-nix.inputs.nixpkgs.follows = "nixpkgs";
    uv2nix.url = "github:pyproject-nix/uv2nix";
    uv2nix.inputs.nixpkgs.follows = "nixpkgs";
    uv2nix.inputs.pyproject-nix.follows = "pyproject-nix";
    pyproject-build-systems.url = "github:pyproject-nix/build-system-pkgs";
    pyproject-build-systems.inputs.nixpkgs.follows = "nixpkgs";
    pyproject-build-systems.inputs.pyproject-nix.follows = "pyproject-nix";
    pyproject-build-systems.inputs.uv2nix.follows = "uv2nix";
  };

  outputs =
    {
      self,
      nixpkgs,
      pyproject-nix,
      uv2nix,
      pyproject-build-systems,
      ...
    }:
    let
      inherit (nixpkgs) lib;
      eachSystem =
        f:
        lib.genAttrs [ "x86_64-linux" "aarch64-linux" "aarch64-darwin" ] (
          system: f nixpkgs.legacyPackages.${system}
        );
      workspace = uv2nix.lib.workspace.loadWorkspace { workspaceRoot = ./.; };
      clientLibraries =
        pkgs: [ pkgs.libpq ] ++ lib.optional pkgs.stdenv.hostPlatform.isDarwin pkgs.openssl;
      pythonSetFor =
        pkgs:
        (pkgs.callPackage pyproject-nix.build.packages { python = pkgs.python313; }).overrideScope (
          lib.composeManyExtensions [
            pyproject-build-systems.overlays.wheel
            (workspace.mkPyprojectOverlay { sourcePreference = "wheel"; })
            (final: prev: {
              mcp-gateway = prev.mcp-gateway.overrideAttrs (_: {
                src = lib.fileset.toSource {
                  root = ./.;
                  fileset = lib.fileset.unions [
                    ./pyproject.toml
                    (lib.fileset.fileFilter (f: f.hasExt "py" || f.hasExt "json") ./src)
                  ];
                };
              });
              psycopg2 = prev.psycopg2.overrideAttrs (old: {
                nativeBuildInputs =
                  old.nativeBuildInputs ++ [ pkgs.libpq.pg_config ] ++ final.resolveBuildSystem { setuptools = [ ]; };
                buildInputs = (old.buildInputs or [ ]) ++ clientLibraries pkgs;
              });
            })
          ]
        );
    in
    {
      packages = eachSystem (pkgs: {
        default = (pythonSetFor pkgs).mkVirtualEnv "mcp-gateway" workspace.deps.default;
      });

      apps = eachSystem (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/mcp-gateway";
          meta.description = "Start the MCP gateway over stdio";
        };
      });

      checks = eachSystem (
        pkgs:
        let
          app = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
          # The package plus the dev dependency group (pytest, hegeltest).
          devEnv = (pythonSetFor pkgs).mkVirtualEnv "mcp-gateway-dev" workspace.deps.all;
        in
        {
          # Property-based (hegel) and end-to-end tests, against the packaged
          # server. The live Radius test skips: the sandbox has no Doppler token.
          tests = pkgs.runCommand "mcp-gateway-tests" { } ''
            export HOME="$TMPDIR"
            cp -r ${./tests} tests
            chmod -R u+w tests
            ${devEnv}/bin/python -m pytest -q -p no:cacheprovider tests
            touch "$out"
          '';
          # Lean checks the proofs; warningAsError turns a `sorry` into a failure.
          proofs = pkgs.runCommand "mcp-gateway-proofs" { nativeBuildInputs = [ pkgs.lean4 ]; } ''
            export HOME="$TMPDIR"
            lean -DwarningAsError=true ${./proofs/Namespacing.lean}
            touch "$out"
          '';
          smoke = pkgs.runCommand "mcp-gateway-smoke" { } ''
            export HOME="$TMPDIR"
            # The build sandbox sets SSL_CERT_FILE to a nonexistent file.
            export SSL_CERT_FILE="${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
            ${app}/bin/python -Ic 'from dopplersdk import DopplerSDK; import psycopg2'
            # The bundled config needs RADIUS_API_KEY: without Doppler or the
            # variable it must refuse to start; with it, it serves until EOF.
            if env -u DOPPLER_TOKEN -u RADIUS_API_KEY ${app}/bin/mcp-gateway </dev/null 2>err; then
              echo "started without its secrets" >&2; exit 1
            fi
            grep -q 'RADIUS_API_KEY not found' err
            RADIUS_API_KEY=smoke-placeholder ${app}/bin/mcp-gateway </dev/null
            # A config given on the command line replaces the bundled one.
            ${app}/bin/mcp-gateway --config-json '{"mcpServers": {"x": {"url": "https://example.invalid/mcp"}}}' </dev/null
            ${app}/bin/mcp-gateway --help | grep -q -- --config-json
            touch "$out"
          '';
        }
      );

      devShells = eachSystem (pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.uv
            pkgs.python313
            pkgs.libpq.pg_config
            pkgs.nixfmt
            pkgs.lean4
          ];
          buildInputs = clientLibraries pkgs;
          UV_PYTHON = pkgs.python313.interpreter;
          shellHook = ''
            export PS1="[mcp-gateway] $PS1"
          '';
        };
      });
      formatter = eachSystem (pkgs: pkgs.nixfmt);
    };
}
