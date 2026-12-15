#!/bin/bash
# 启动视频转写工作台
cd "$(dirname "$0")"
PORT="${STUDIO_PORT:-8765}"
if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  echo "已在运行：http://127.0.0.1:$PORT"
  open "http://127.0.0.1:$PORT" 2>/dev/null
  exit 0
fi
nohup python3 server.py > /tmp/studio.log 2>&1 &
sleep 2
echo "已启动：http://127.0.0.1:$PORT"
open "http://127.0.0.1:$PORT" 2>/dev/null
