#!/usr/bin/env bash
set -euo pipefail

export PORT="${PORT:-8080}"

# 1. Start local Redis 7 (Streams + Pub/Sub + caching) in memory
redis-server --daemonize yes --save "" --appendonly no --bind 127.0.0.1 --port 6379

# 2. Start local PostgreSQL 16 cluster on 127.0.0.1:5432
PG_BIN="$(dirname "$(find /usr/lib/postgresql -name pg_ctl -type f | head -n 1)")"
PG_DATA="/var/lib/postgresql/newsedge"
mkdir -p /var/run/postgresql
chown -R postgres:postgres /var/run/postgresql "$PG_DATA"

su -s /bin/bash postgres -c "${PG_BIN}/pg_ctl -D ${PG_DATA} -l /tmp/postgres.log -o '-k /var/run/postgresql -h 127.0.0.1 -p 5432' start"

for i in $(seq 1 30); do
  if su -s /bin/bash postgres -c "${PG_BIN}/pg_isready -h 127.0.0.1 -p 5432 -q"; then
    break
  fi
  sleep 0.5
done

# 3. Ensure migrations and factual US ticker universe are up to date (idempotent)
alembic upgrade head
python -m app.scripts.seed_tickers

# 4. Launch FastAPI + WebSockets + background ingestion/Gemini workers on $PORT
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
