#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x backend/.venv/bin/python ]]; then
  py="${PYTHON:-python3}"
  if [[ -z "${PYTHON:-}" ]] && command -v python3.12 >/dev/null; then py=python3.12; fi
  "$py" -m venv backend/.venv
fi
if [[ ! -f backend/.venv/.installed || backend/requirements.txt -nt backend/.venv/.installed ]]; then
  backend/.venv/bin/python -m pip install -r backend/requirements.txt
  touch backend/.venv/.installed
fi
if [[ ! -x frontend/node_modules/.bin/vite || frontend/package-lock.json -nt frontend/node_modules/.package-lock.json ]]; then
  (cd frontend && npm ci --no-audit --no-fund)
fi
(cd backend && exec .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000) &
server=$!
client=""
cleanup() {
  kill "$server" ${client:+"$client"} 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
ready=0
for i in {1..150}; do
  kill -0 "$server" || exit 1
  if curl --noproxy '*' -fs http://127.0.0.1:8000/api/v1/health >/dev/null; then ready=1; break; fi
  sleep .1
done
if [[ "$ready" != 1 ]]; then echo "API startup timed out." >&2; exit 1; fi
(cd frontend && exec node node_modules/vite/bin/vite.js "$@") &
client=$!
echo "CogniRAG   http://127.0.0.1:5173/workspace"
while kill -0 "$server" && kill -0 "$client"; do sleep 1; done

