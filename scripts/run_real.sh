#!/usr/bin/env bash
# One-command real-model run. SENTRY_DSN comes from the environment only.
# Usage: SENTRY_DSN='...' scripts/run_real.sh
set -euo pipefail
cd "$(dirname "$0")/.."

MODEL_DIR="${PRICETRUTH_MODEL_DIR:-$HOME/.cache/pricetruth-models}"
MODEL_FILE="qwen2.5-0.5b-instruct-q4_k_m.gguf"
MODEL_URL="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/${MODEL_FILE}"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
.venv/bin/pip install -q llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu

mkdir -p "$MODEL_DIR"
if [ ! -s "$MODEL_DIR/$MODEL_FILE" ]; then
  echo "Downloading $MODEL_FILE (one-time, ~397 MB)..."
  curl -L --fail -o "$MODEL_DIR/$MODEL_FILE.part" "$MODEL_URL"
  mv "$MODEL_DIR/$MODEL_FILE.part" "$MODEL_DIR/$MODEL_FILE"
fi

export MODEL_PATH="$MODEL_DIR/$MODEL_FILE"
export MODEL_NAME="Qwen2.5-0.5B-Instruct Q4_K_M"
export MODEL_PROVIDER="llama.cpp"
export REQUIRE_REAL_MODEL=1

.venv/bin/python src/agent.py --version v1 --out runs/v1-real.json
.venv/bin/python src/agent.py --version v2 --out runs/v2-real.json
echo "Real-model runs written to runs/v1-real.json and runs/v2-real.json"
