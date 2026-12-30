#!/usr/bin/env bash
# Trains the table finder on your labels:  bash scripts/train.sh
# The first time it downloads about 5 GB of training software.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { echo "Run  bash scripts/setup.sh  first."; exit 1; }
if [ ! -f .venv-train/ready ]; then
    rm -rf .venv-train
    export PATH="$HOME/.local/bin:$PATH"
    if command -v uv >/dev/null; then uv venv --python .venv/bin/python --seed .venv-train
    else .venv/bin/python -m venv .venv-train; fi
    .venv-train/bin/python -m pip install torch==2.16.0 torchvision==0.29.2
    .venv-train/bin/python -m pip install -r training/requirements.txt
    touch .venv-train/ready
fi
YOLO_CONFIG_DIR="$PWD/.venv-train" exec .venv-train/bin/python training/train_table.py "$@"
