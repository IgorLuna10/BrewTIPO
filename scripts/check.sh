#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> [1/3] Python checks (ruff, pyright, django, pytest)"
cd "$ROOT_DIR/backend"
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest -v

echo "==> [2/3] Contracts idempotency check"
BEFORE_HASH="$(find "$ROOT_DIR/contracts" -type f | sort | xargs shasum -a 256)"
uv run python scripts/export_contracts.py
AFTER_HASH="$(find "$ROOT_DIR/contracts" -type f | sort | xargs shasum -a 256)"
if [[ "$BEFORE_HASH" != "$AFTER_HASH" ]]; then
  echo "ERROR: contracts/ changed after running export_contracts.py"
  exit 1
fi
if git -C "$ROOT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git -C "$ROOT_DIR" diff --exit-code contracts/
fi

echo "==> [3/3] Web checks (eslint, vitest, vite build)"
cd "$ROOT_DIR/web"
npm run lint
npm test
npm run build

echo "All BrewTIPO quality gates passed!"
