#!/usr/bin/env bash
# Stop the local backend. The local database is kept for next time.
set -euo pipefail
cd "$(dirname "$0")/.."
docker rm -f rallytally_files >/dev/null 2>&1 || true
supabase stop
