#!/command/with-contenv bashio
set -eu

exec python3 -m uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${APP_PORT:-8099}" \
  --no-access-log

