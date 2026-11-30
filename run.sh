#!/usr/bin/env sh
# Linux/macOS/WSL2 start script. The backend serves the built web app (run `cd frontend && npm ci && npm run build` once).
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
[ -f frontend/dist/index.html ] || echo "Note: web app not built; run: (cd frontend && npm ci && npm run build)"
echo "NEXORA AI -> http://127.0.0.1:8000"
exec .venv/bin/python -m nexora
