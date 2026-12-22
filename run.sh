#!/bin/bash
set -e
cd "$(dirname "$0")"
echo "수원성 사역지원실 (Ministry Workspace)을 시작합니다..."
exec python3 app/server.py
