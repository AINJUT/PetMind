#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo '请先按照 README 创建 .venv 并安装 requirements.txt。'
  exit 1
fi
exec .venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port "${PETMIND_PORT:-5174}"
