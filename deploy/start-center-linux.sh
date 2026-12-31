#!/usr/bin/env bash
# BPSP v2.5 教师机 / Linux 服务器“中心模式”前台启动（局域网直接访问，端口 8780）
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data
export BPSP_MODE=center
export BPSP_DATA_DIR="$(pwd)/data"
# 如需固定对外正式地址（域名 / HTTPS），取消下一行注释并改成实际地址：
# export BPSP_PUBLIC_URL="https://bpsp.example.com"
exec python3 run_bpsp.py --direct --center --host 0.0.0.0 --port 8780
