#!/bin/sh
set -eu
cd "$(dirname "$0")"
petmind_python="${PETMIND_PYTHON:-.venv/bin/python}"
if [ ! -x "$petmind_python" ]; then
  echo '请先创建 .venv 并安装 requirements.txt，或用 PETMIND_PYTHON 指定已有环境的 Python。'
  exit 1
fi
exec "$petmind_python" -m uvicorn server.app:app --host 127.0.0.1 --port "${PETMIND_PORT:-5174}"
