#!/usr/bin/env bash
# Render build step for NEXORA AI (one web service serving the React app and the FastAPI API).
#   1. install the pinned Python dependencies
#   2. make sure Node.js >= 22.12 exists (Vite 7 needs it). Render's Python runtime is not documented to ship Node, so when a suitable Node is not on
#      PATH it is installed from PyPI (package nodejs-wheel-binaries), which needs no extra permissions.
#   3. npm ci + production build  ->  frontend/dist (served by the backend at "/")
# Set FORCE_NODE_WHEEL=1 to skip the system Node and use the PyPI one (used to test that branch).
set -euo pipefail
cd "$(dirname "$0")"

echo "==> Python: $(python --version)"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

node_ok() {
  command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 && [ "${FORCE_NODE_WHEEL:-0}" != "1" ] &&
    node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=12)?0:1)'
}

if node_ok; then
  echo "==> Using system Node $(node --version)"
  NPM=(npm)
else
  echo "==> Installing Node 22 from PyPI (nodejs-wheel-binaries)"
  python -m pip install "nodejs-wheel-binaries>=22.12,<23"
  NODE_ROOT="$(python -c 'import nodejs_wheel, os; print(os.path.dirname(nodejs_wheel.__file__))')"
  export PATH="$NODE_ROOT/bin:$PATH"
  # The wheel's own `npm` launcher is a stub; run npm's real entry point with the bundled node instead.
  NPM=(node "$NODE_ROOT/lib/node_modules/npm/bin/npm-cli.js")
  echo "==> Node $(node --version), npm $("${NPM[@]}" --version)"
fi

cd frontend
"${NPM[@]}" ci --no-audit --no-fund
# Cap Node's heap so the build stays modest on small build machines.
NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=450}" "${NPM[@]}" run build

test -f dist/index.html || { echo "ERROR: frontend/dist/index.html was not produced" >&2; exit 1; }
echo "==> Frontend built: $(du -sh dist | cut -f1)"
