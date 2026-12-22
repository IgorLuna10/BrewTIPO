#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
PORT="${BREWTIPO_PORT:-8000}"
LOCAL_ONLY=false

if [[ "${1:-}" == "--local-only" ]]; then
  LOCAL_ONLY=true
fi

# Load optional backend/.env (e.g. Supabase DATABASE_URL + Storage so Mac shares data with Netlify/Render)
if [[ -f "$BACKEND_DIR/.env" ]]; then
  echo "==> Loading environment from backend/.env"
  set -a
  # shellcheck disable=SC1091
  source "$BACKEND_DIR/.env"
  set +a
fi

# Apple Silicon MPS + SAM 2.1 defaults tuned for 16 GB M2 (~1-1.5 min/video)
export PYTORCH_ENABLE_MPS_FALLBACK=1
export HF_HUB_DISABLE_XET=1
export BREWTIPO_BACKGROUND_THREADS="${BREWTIPO_BACKGROUND_THREADS:-true}"
export BREWTIPO_Q_SYNC="${BREWTIPO_Q_SYNC:-true}"
export BREWTIPO_TRUST_PROXY_HEADERS=true
export BREWTIPO_ANALYSIS_MAX_LONG_SIDE="${BREWTIPO_ANALYSIS_MAX_LONG_SIDE:-640}"
export BREWTIPO_ANALYSIS_MAX_FRAMES="${BREWTIPO_ANALYSIS_MAX_FRAMES:-120}"
export BREWTIPO_ANALYSIS_STALE_TIMEOUT_S="${BREWTIPO_ANALYSIS_STALE_TIMEOUT_S:-600}"
export BREWTIPO_CORS_ALLOWED_ORIGINS="${BREWTIPO_CORS_ALLOWED_ORIGINS:-https://brewtipo.netlify.app,http://localhost:5173,http://127.0.0.1:5173}"
export BREWTIPO_CSRF_TRUSTED_ORIGINS="${BREWTIPO_CSRF_TRUSTED_ORIGINS:-https://brewtipo.netlify.app,http://localhost:5173,http://127.0.0.1:5173}"

# Allow Cloudflare Quick Tunnel subdomains (*.trycloudflare.com) cleanly even when DEBUG=false
if [[ -n "${BREWTIPO_ALLOWED_HOSTS:-}" ]]; then
  if [[ "$BREWTIPO_ALLOWED_HOSTS" != *".trycloudflare.com"* ]]; then
    export BREWTIPO_ALLOWED_HOSTS="${BREWTIPO_ALLOWED_HOSTS},.trycloudflare.com,localhost,127.0.0.1"
  fi
else
  export BREWTIPO_ALLOWED_HOSTS="localhost,127.0.0.1,.trycloudflare.com"
fi

PYTHON_BIN="$BACKEND_DIR/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "ERROR: backend/.venv not found. Run: cd backend && SAM2_BUILD_CUDA=0 uv sync --extra vision"
  exit 1
fi

echo "==> Verifying SAM 2.1 + OWLv2 + SigLIP vision stack..."
"$PYTHON_BIN" "$BACKEND_DIR/scripts/setup_vision.py" --check-only || true

echo "==> Running database migrations..."
(cd "$BACKEND_DIR" && "$PYTHON_BIN" manage.py migrate --noinput)

SERVER_PID=""
TUNNEL_PID=""
TUNNEL_LOG=""

cleanup() {
  echo ""
  echo "==> Shutting down BrewTIPO Mac Vision Server..."
  if [[ -n "$TUNNEL_PID" ]] && kill -0 "$TUNNEL_PID" 2>/dev/null; then
    kill "$TUNNEL_PID" 2>/dev/null || true
  fi
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
  fi
  if [[ -n "$TUNNEL_LOG" && -f "$TUNNEL_LOG" ]]; then
    rm -f "$TUNNEL_LOG"
  fi
}
trap cleanup INT TERM EXIT

echo "==> Starting Django API with Apple Silicon MPS on http://127.0.0.1:${PORT} ..."
(cd "$BACKEND_DIR" && "$PYTHON_BIN" manage.py runserver "0.0.0.0:${PORT}" --noreload) &
SERVER_PID=$!

sleep 2

if [[ "$LOCAL_ONLY" == "true" ]]; then
  echo ""
  echo "================================================================="
  echo " BrewTIPO Mac MPS Vision Server (Local Only)"
  echo " API URL: http://127.0.0.1:${PORT}"
  echo " Press Ctrl+C to stop."
  echo "================================================================="
  wait "$SERVER_PID"
  exit 0
fi

if ! command -v cloudflared >/dev/null 2>&1; then
  echo ""
  echo "WARNING: cloudflared is not installed (run: brew install cloudflared)."
  echo "Running locally on http://127.0.0.1:${PORT} without public tunnel."
  wait "$SERVER_PID"
  exit 0
fi

TUNNEL_LOG="$(mktemp -t brewtipo-tunnel.XXXXXX)"
cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${PORT}" >"$TUNNEL_LOG" 2>&1 &
TUNNEL_PID=$!

PUBLIC_URL=""
for _ in $(seq 1 30); do
  PUBLIC_URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$TUNNEL_LOG" | head -n 1 || true)"
  if [[ -n "$PUBLIC_URL" ]]; then
    break
  fi
  sleep 1
done

echo ""
echo "================================================================="
echo " BrewTIPO Mac MPS Vision Server (SAM 2.1 + OWLv2 + SigLIP)"
echo "================================================================="
echo " Local API : http://127.0.0.1:${PORT}"
if [[ -n "$PUBLIC_URL" ]]; then
  echo " Phone URL : ${PUBLIC_URL}"
  echo "-----------------------------------------------------------------"
  echo " On your phone or desktop (https://brewtipo.netlify.app):"
  echo "   1. Open Me -> Backend server URL (or 'Connect to a custom server' on Sign in)"
  echo "   2. Paste: ${PUBLIC_URL}"
  echo "   3. Save, sign in, and upload/re-analyze a brew for real SAM 2.1!"
else
  echo " Tunnel starting... check log: $TUNNEL_LOG"
fi
echo " Press Ctrl+C to stop both server and tunnel."
echo "================================================================="
echo ""

wait "$SERVER_PID"
