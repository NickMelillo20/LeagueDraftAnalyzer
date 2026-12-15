#!/bin/bash
# Starts the engine (port 8000, internal) and the website (public $PORT) in one container.
# If either one stops, the whole container stops so the host restarts it.
set -e

cd /app/engine
.venv/bin/alembic upgrade head   # no-op when the database is already up to date

.venv/bin/uvicorn engine.api.main:app --host 127.0.0.1 --port 8000 &

cd /app/web
PORT="${PORT:-10000}" node server.js &

wait -n
exit $?
