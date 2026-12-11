#!/bin/sh
set -eu
cd "$(dirname "$0")"
petmind_python="${PETMIND_BACKEND_PYTHON:-backend/.venv-vision/bin/python}"
if [ ! -x "$petmind_python" ]; then
  echo '请安装后台依赖，或通过PETMIND_BACKEND_PYTHON指定后台Python环境。'
  exit 1
fi
exec "$petmind_python" scripts/run_dev.py "$@"
