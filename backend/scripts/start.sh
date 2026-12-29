#!/usr/bin/env bash
# Start the whole backend on this computer. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."

FILES_IMAGE=ghcr.io/versity/versitygw:v1.12.0
FILES=rallytally_files
# Parts of Supabase this project does not use. STUDIO=1 also starts the database web page.
SKIP=mailpit,imgproxy,logflare,vector,supavisor,realtime,storage-api
[[ "${STUDIO:-}" == 1 ]] || SKIP+=,studio,postgres-meta

docker info >/dev/null 2>&1 || { echo "Docker is not running. On a Mac: colima start --cpu 4 --memory 6"; exit 1; }
[[ -f supabase/functions/.env ]] || cp .env.example supabase/functions/.env
set -a; source supabase/functions/.env; set +a

log="$(mktemp)"
supabase start -x "$SKIP" >"$log" 2>&1 || { tail -30 "$log"; exit 1; }
rm -f "$log"

# Stand-in for Cloudflare R2: same S3 protocol, and it checks signatures like the real thing.
if [[ -z "$(docker ps -q -f "name=^${FILES}$")" ]]; then
  docker rm -f "$FILES" >/dev/null 2>&1 || true
  docker run -d --name "$FILES" --network supabase_network_rallytally -p 127.0.0.1:54390:7070 \
    -e ROOT_ACCESS_KEY="$R2_ACCESS_KEY_ID" -e ROOT_SECRET_KEY="$R2_SECRET_ACCESS_KEY" -e VGW_REGION=auto \
    --entrypoint sh "$FILES_IMAGE" -c "mkdir -p /data/$R2_BUCKET && exec versitygw posix /data" >/dev/null
fi
for _ in $(seq 50); do curl -s -o /dev/null http://127.0.0.1:54390/ && break; sleep 0.2; done
curl -s -o /dev/null http://127.0.0.1:54390/ || { docker logs "$FILES"; exit 1; }
echo "Backend is running at http://127.0.0.1:54321"
