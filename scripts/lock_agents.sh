#!/usr/bin/env bash
# Regenerate agents/*/requirements.lock from the root uv.lock, so each Cloud Run image
# installs exactly the versions the local tests and live runs used.
set -euo pipefail
cd "$(dirname "$0")/.."
constraints=$(mktemp)
trap 'rm -f "$constraints"' EXIT
uv export --frozen --no-hashes --no-dev --no-emit-project --no-header > "$constraints"
for agent in brand_strategist copywriter designer critic project_manager; do
  uv pip compile "agents/$agent/pyproject.toml" -c "$constraints" \
    --python-version 3.12 --python-platform x86_64-manylinux_2_28 \
    --no-header --no-annotate -q -o "agents/$agent/requirements.lock"
  echo "locked $agent"
done
