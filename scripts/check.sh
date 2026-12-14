#!/bin/sh
# Dependencies must already be installed; do not sync or start services here.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root/backend"
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy
uv run --no-sync pytest -ra
cd "$root/frontend"
pnpm check
