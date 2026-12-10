#!/usr/bin/env bash
# Stage 10d (Gate 10d, ADR-0021): a clean install on the workspace, from nothing back to nothing.
# Usage: tools/clean_install_check.sh <install name>. The install must not exist yet; it is removed at the end,
# whatever happened before.
set -uo pipefail
name="${1:?usage: clean_install_check.sh <install name>}"
install() { uv run --frozen python tools/databricks_install.py "$@" --install "$name"; }

planned="$(install plan)" || { echo "$planned"; exit 1; }
echo "$planned"
# The jobs' service principal is the account's and outlives a removed install (ADR-0021): it may be kept.
if grep '^keep' <<<"$planned" | grep -qv 'service principal'; then
  echo "close-$name already has objects: remove it first (tools/databricks_install.py remove)"
  exit 1
fi
status=0
install apply --sample-data || status=1
# The install has sample data, so its checks reveal a landed token too (the checking user reads it for that check only).
[ "$status" -eq 0 ] && { install verify --check-personal-data || status=1; }
install remove --confirm "close-$name" || status=1
exit "$status"
