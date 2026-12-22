FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_URL="postgresql+asyncpg://newsedge:newsedge@127.0.0.1:5432/newsedge" \
    REDIS_URL="redis://127.0.0.1:6379/0" \
    ENABLE_BACKGROUND_WORKERS="true" \
    PORT="8080"

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    postgresql \
    redis-server \
    && rm -rf /var/lib/apt/lists/*

# Pre-initialize a dedicated PostgreSQL cluster for fast Cloud Run cold starts
RUN PG_BIN="$(dirname "$(find /usr/lib/postgresql -name initdb -type f | head -n 1)")" \
    && mkdir -p /var/lib/postgresql/newsedge /var/run/postgresql \
    && chown -R postgres:postgres /var/lib/postgresql/newsedge /var/run/postgresql \
    && su -s /bin/bash postgres -c "${PG_BIN}/initdb -D /var/lib/postgresql/newsedge --encoding=UTF8 --locale=C.UTF-8" \
    && su -s /bin/bash postgres -c "${PG_BIN}/pg_ctl -D /var/lib/postgresql/newsedge -l /tmp/pg_init.log -o '-k /var/run/postgresql -h 127.0.0.1 -p 5432' start" \
    && su -s /bin/bash postgres -c "psql -h 127.0.0.1 -p 5432 -c \"CREATE USER newsedge WITH PASSWORD 'newsedge' SUPERUSER;\"" \
    && su -s /bin/bash postgres -c "psql -h 127.0.0.1 -p 5432 -c \"CREATE DATABASE newsedge OWNER newsedge;\"" \
    && su -s /bin/bash postgres -c "${PG_BIN}/pg_ctl -D /var/lib/postgresql/newsedge stop -m fast" \
    && rm -f /tmp/pg_init.log

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 8080

ENTRYPOINT ["/app/docker-entrypoint.sh"]
