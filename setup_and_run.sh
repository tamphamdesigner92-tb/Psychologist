#!/usr/bin/env bash
# Checks the environment, installs/downloads what's missing, launches the app,
# and opens the browser. Safe to re-run (idempotent).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

MODEL_NAME="${MODEL_NAME:-gemma4:e4b}"
OLLAMA_URL="${OLLAMA_URL:-http://127.0.0.1:11434}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8765}"
APP_URL="http://${HOST}:${PORT}"
PYTHON_BIN="${PYTHON_BIN:-}"

log() { printf '\033[1;35m==>\033[0m %s\n' "$1"; }
err() { printf '\033[1;31mLỗi:\033[0m %s\n' "$1" >&2; }

# --- 1. Ollama binary -------------------------------------------------------
if ! command -v ollama >/dev/null 2>&1; then
  err "Không tìm thấy Ollama. Cài đặt tại https://ollama.com/download rồi chạy lại script này."
  exit 1
fi

# --- 2. Ollama API reachable -------------------------------------------------
if curl -sf "${OLLAMA_URL}/api/version" >/dev/null 2>&1; then
  log "Ollama đang chạy tại ${OLLAMA_URL}"
else
  log "Ollama chưa chạy, đang khởi động (ollama serve)..."
  nohup ollama serve >/tmp/ollama_serve.log 2>&1 &
  for _ in $(seq 1 15); do
    curl -sf "${OLLAMA_URL}/api/version" >/dev/null 2>&1 && break
    sleep 1
  done
  curl -sf "${OLLAMA_URL}/api/version" >/dev/null 2>&1 || {
    err "Ollama không phản hồi sau 15s. Kiểm tra /tmp/ollama_serve.log"
    exit 1
  }
  log "Ollama đã sẵn sàng"
fi

# --- 3. Model present ---------------------------------------------------------
if ollama list | awk '{print $1}' | grep -qx "${MODEL_NAME}"; then
  log "Model ${MODEL_NAME} đã có sẵn"
else
  log "Đang tải model ${MODEL_NAME} (có thể mất vài phút)..."
  ollama pull "${MODEL_NAME}"
fi

# --- 4. Python 3.12 -----------------------------------------------------------
if [ -z "$PYTHON_BIN" ]; then
  for candidate in python3.12 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12; do
    if command -v "$candidate" >/dev/null 2>&1; then
      PYTHON_BIN="$(command -v "$candidate")"
      break
    fi
  done
fi
if [ -z "$PYTHON_BIN" ]; then
  err "Không tìm thấy Python 3.12. Cài bằng: brew install python@3.12"
  exit 1
fi
log "Dùng Python: $PYTHON_BIN ($($PYTHON_BIN --version))"

# --- 5. Virtualenv -------------------------------------------------------------
if [ ! -d .venv ]; then
  log "Đang tạo virtualenv (.venv)..."
  "$PYTHON_BIN" -m venv .venv
fi
VENV_PY="$SCRIPT_DIR/.venv/bin/python"
VENV_PIP="$SCRIPT_DIR/.venv/bin/pip"

# --- 6. Base dependencies -------------------------------------------------------
log "Đang cài đặt các thư viện nền tảng (fastapi, uvicorn, httpx, numpy)..."
"$VENV_PIP" install --upgrade pip --quiet
"$VENV_PIP" install -r requirements.txt --quiet

# --- 7. VieNeu-TTS (Metal-accelerated on Apple Silicon) --------------------------
if "$VENV_PY" -c "import vieneu" >/dev/null 2>&1; then
  log "Gói vieneu đã được cài đặt"
else
  log "Đang cài đặt vieneu[gpu] (llama-cpp-python bản Metal, có thể mất vài phút)..."
  "$VENV_PIP" install "vieneu[gpu]" \
    --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/metal/
fi

# --- 8. Warm-download VieNeu-TTS v2 weights + smoke test ------------------------
log "Đang kiểm tra / tải trọng số VieNeu-TTS v2 (lần đầu có thể vài GB)..."
"$VENV_PY" - <<'PY'
from vieneu import Vieneu

tts = Vieneu(mode="standard")
voices = tts.list_preset_voices()
print(f"VieNeu-TTS v2 sẵn sàng — {len(voices)} giọng đọc có sẵn.")
tts.close()
PY

# --- 9. Launch --------------------------------------------------------------
if curl -sf "$APP_URL" >/dev/null 2>&1; then
  log "Ứng dụng đã đang chạy tại $APP_URL"
  open "$APP_URL"
  exit 0
fi

log "Đang khởi động Bác sĩ Hoa Súng tại $APP_URL ..."
"$SCRIPT_DIR/.venv/bin/uvicorn" backend.main:app --host "$HOST" --port "$PORT" &
UVICORN_PID=$!
trap 'kill "$UVICORN_PID" 2>/dev/null || true' EXIT

for _ in $(seq 1 30); do
  curl -sf "$APP_URL" >/dev/null 2>&1 && break
  sleep 0.5
done

if ! curl -sf "$APP_URL" >/dev/null 2>&1; then
  err "Server không phản hồi sau khi khởi động. Xem log ở trên."
  exit 1
fi

log "Đã sẵn sàng! Đang mở trình duyệt..."
open "$APP_URL"

wait "$UVICORN_PID"
