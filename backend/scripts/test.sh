#!/usr/bin/env bash
# Run every backend check. Starts the backend first if needed.
#   scripts/test.sh          keep the local database
#   scripts/test.sh --clean  rebuild the database from the migrations first
set -euo pipefail
cd "$(dirname "$0")/.."

./scripts/start.sh
if [[ "${1:-}" == --clean ]]; then supabase db reset --local; fi

logs="$(mktemp -d)"
trap 'rm -rf "$logs"' EXIT
names=() pids=()
check() { # name, command...
  local name="$1"; shift
  "$@" >"$logs/$name" 2>&1 &
  names+=("$name"); pids+=("$!")
}
# These do not depend on each other, so they run at the same time.
check format    deno fmt --check unit e2e supabase/functions
check lint      deno lint
check types     deno check unit e2e supabase/functions
check unit      deno test -A unit
check database  supabase test db
check e2e       deno test -A --parallel e2e

failed=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then
    echo "ok    ${names[$i]}"
  else
    failed=1
    echo "FAIL  ${names[$i]}"
    cat "$logs/${names[$i]}"
  fi
done
exit "$failed"
