# Show the available commands.
_default:
    @just --list

# Fetch Rust dependencies from Cargo.lock.
[group('environment')]
init-rust:
    cargo fetch --locked

# Install every Python workspace member and development group from uv.lock.
[group('environment')]
init-python:
    uv sync --locked --all-packages --all-groups

# Install Node tooling from pnpm-lock.yaml.
[group('environment')]
init-node:
    pnpm install --frozen-lockfile

# Install the Git hook using the project's Python and Node tooling.
[group('environment')]
init-precommit: init-python init-node
    uv run --locked --all-packages pre-commit install --install-hooks

# Initialise all project environments, the native launcher and Git hooks.
[group('environment')]
init: init-rust init-python init-node init-precommit

# Refresh Cargo.lock within the constraints in Cargo.toml.
[group('environment')]
update-rust:
    cargo update

# Upgrade Python dependencies within their declared constraints and sync the workspace.
[group('environment')]
update-python:
    uv sync --all-packages --all-groups --upgrade

# Update Node dependencies within their declared constraints.
[group('environment')]
update-node:
    pnpm update

# Update Rust first so the Python sync rebuilds the launcher when needed.
[group('environment')]
update: update-rust update-python update-node

# Remove the Python environment, caches and distribution artifacts.
[group('environment')]
nuke-python:
    rm -rf -- .venv .pytest_cache .ruff_cache dist

# Remove the local Node environment.
[group('environment')]
nuke-node:
    rm -rf -- node_modules

# Remove Rust build artifacts.
[group('environment')]
nuke-rust:
    cargo clean

# Remove all project environments and build artifacts.
[group('environment')]
scorch: nuke-python nuke-node nuke-rust

# Run the CLI from this checkout, forwarding arguments unchanged.
[group('workflow')]
[positional-arguments]
run *args:
    uv run cortez "$@"

# Check repository hygiene and Prettier formatting without rewriting files.
[group('workflow')]
check-precommit:
    uv run --locked --all-packages pre-commit run --all-files --hook-stage manual

# Check repository hygiene, formatting, the native CLI and both Python packages.
[group('workflow')]
check: check-precommit
    just --fmt --check --unstable
    cargo fmt --check
    cargo test --locked
    uv run --locked --all-packages ruff check --no-fix .
    uv run --locked --all-packages ruff format --check .
    uv run --locked --all-packages ty check
    uv run --locked --all-packages pytest

# Keep this checkout's .venv up to date.
[group('workflow')]
watch:
    uvx watchfiles 'uv sync --all-packages' src Cargo.toml Cargo.lock pyproject.toml packages/cortez-core/src/cortez/profile.sql

# Install this checkout as a uv tool and refresh its native binary on save.
[group('workflow')]
watch-tool:
    uvx watchfiles 'uv tool install --python {{ trim(read(".python-version")) }} --editable .' src Cargo.toml Cargo.lock pyproject.toml packages/cortez-core/src/cortez/profile.sql

# Format this Justfile with just's formatter.
[group('workflow')]
lint-just:
    just --fmt --unstable
