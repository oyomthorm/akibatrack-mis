#!/usr/bin/env sh
set -e

echo "Waiting for Postgres..."
python - <<'PY'
import os, time, socket
url = os.environ.get("DATABASE_URL", "")
host = "db"
for _ in range(60):
    try:
        socket.create_connection((host, 5432), timeout=1).close()
        break
    except Exception:
        time.sleep(1)
else:
    raise SystemExit("Postgres not reachable")
PY

echo "Applying migrations..."
flask db upgrade

exec "$@"