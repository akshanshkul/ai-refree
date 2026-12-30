#!/usr/bin/env bash
# Ubuntu setup. Run once:  bash scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ] || ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
    rm -rf .venv
    if python3 -c 'import sys, ensurepip; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        python3 -m venv .venv
    else
        # Ubuntu 22.04 and older: get a separate Python 3.12 with uv.
        # The Python that Ubuntu itself uses is not changed.
        export PATH="$HOME/.local/bin:$PATH"
        if ! command -v uv >/dev/null; then
            echo "Python 3.12 is needed. Install uv, which fetches it, then run this again:"
            echo "  sudo apt install -y curl"
            echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
            exit 1
        fi
        uv venv --python 3.12 --seed .venv
    fi
fi
.venv/bin/python -m pip install -r requirements-dev.txt
[ -f .env ] || cp .env.example .env
echo "Ready. Next, put your database address in .env as DATABASE_URL"
