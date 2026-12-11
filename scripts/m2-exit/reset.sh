#!/bin/bash
# Fresh install for one mode: drop and recreate the database, migrate, admin, empty bucket.
# Usage: MODE=on|off scripts/m2-exit/reset.sh   (stop serve.sh first)
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/env.sh"
cd "$HERE/../../apps/api"
docker exec aksaracorenetwork-postgres-1 psql -U acnetwork -d acnetwork -qc "DROP DATABASE IF EXISTS acnetwork_m2_$MODE WITH (FORCE)" -c "CREATE DATABASE acnetwork_m2_$MODE"
.venv/bin/python -m alembic upgrade head >/dev/null 2>&1
ADMIN_PASSWORD='M2-exit-admin!' .venv/bin/python -m app.cli.create_admin admin@example.org --name "Ana Admin" 2>&1 | tail -1
.venv/bin/python - <<'EOF'
from app.services.storage_service import StorageService
s = StorageService()
try:
    s.client.create_bucket(Bucket=s.bucket)
except Exception:
    pass
for o in s.client.list_objects_v2(Bucket=s.bucket).get("Contents", []):
    s.client.delete_object(Bucket=s.bucket, Key=o["Key"])
print("bucket", s.bucket, "empty")
EOF
redis-cli -n 5 FLUSHDB >/dev/null 2>&1 || docker exec aksaracorenetwork-redis-1 redis-cli -n 5 FLUSHDB >/dev/null
echo "fresh: acnetwork_m2_$MODE"
