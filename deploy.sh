#!/bin/bash
# deploy.sh —— 在 VM 上执行：build → 重建 → 健康检查
set -e

cd "$(dirname "$0")"

echo "== 构建/重建容器 =="
docker compose up -d --build

echo "== 健康检查 =="
sleep 3
for i in 1 2 3; do
  code=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8090/healthz || true)
  [ "$code" = "200" ] && break
  sleep 2
done
echo "== /healthz → HTTP $code"
[ "$code" = "200" ] && echo "✅ 部署成功" || { echo "❌ 健康检查失败"; exit 1; }

echo "== 容器状态 =="
docker compose ps
