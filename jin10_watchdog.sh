#!/bin/bash
# ~/.hermes/scripts/jin10_watchdog.sh
#
# 监控 Hermes Gateway 的 jin10 MCP 长连接池状态
# 当连接池出现 "unreachable after N consecutive failures" 时自动重启 gateway
#
# 触发频率：每 10 分钟（由 cron 控制，cron job id 创建时绑定）
# 误判保护：检测真正的"永久放弃"信号（unreachable），不是单次"is not connected"
# 冷却机制：重启后 5 分钟内不重复触发
# 二次确认：独立 client (hermes mcp test) 仍通时，才说明是 gateway 内部连接死
# 失败时谨慎：金十服务端宕机时（独立 client 也不通）不重启 gateway

set -u

LOCK_FILE="/tmp/jin10_watchdog.lock"
COOLDOWN_FILE="/tmp/jin10_watchdog.last_restart"
COOLDOWN_SECONDS=300       # 5 分钟内不重复重启
LOOKBACK_SECONDS=600       # 扫过去 10 分钟的日志
LOG_FILE="/home/gjw/.hermes/logs/jin10_watchdog.log"

mkdir -p "$(dirname "$LOG_FILE")"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"
}

# === 进程锁：防止多个实例同时跑 ===
if [ -f "$LOCK_FILE" ]; then
  LOCK_AGE=$(( $(date +%s) - $(stat -c %Y "$LOCK_FILE") ))
  if [ $LOCK_AGE -lt 60 ]; then
    exit 0
  else
    rm -f "$LOCK_FILE"
  fi
fi
echo $$ > "$LOCK_FILE"
trap "rm -f $LOCK_FILE" EXIT

# === 1. 扫描过去 10 分钟的 gateway 日志 ===
# 关键信号："unreachable after N consecutive failures" = 连接池永久放弃
# 排除 "is not connected"（单次失败，连接池会自动重试 5 次）
SINCE=$(date -d "@$(( $(date +%s) - LOOKBACK_SECONDS ))" '+%Y-%m-%d %H:%M:%S')

UNREACHABLE_COUNT=$(journalctl --user -u hermes-gateway --since "$SINCE" 2>/dev/null | \
  grep -c "jin10.*unreachable after.*consecutive failures" || true)

if [ "$UNREACHABLE_COUNT" -eq 0 ]; then
  exit 0
fi

log "ALERT: 检测到 ${UNREACHABLE_COUNT} 次 'unreachable' 错误（过去 10 分钟）"

# === 2. 冷却期检查 ===
if [ -f "$COOLDOWN_FILE" ]; then
  LAST_RESTART=$(cat "$COOLDOWN_FILE")
  NOW=$(date +%s)
  ELAPSED=$(( NOW - LAST_RESTART ))
  if [ $ELAPSED -lt $COOLDOWN_SECONDS ]; then
    log "SKIP: 距上次重启 ${ELAPSED}s（冷却 ${COOLDOWN_SECONDS}s 内不重复）"
    exit 0
  fi
fi

# === 3. 二次确认：独立 client 是否能通 ===
# 独立 client 走新进程，不受 gateway 连接池影响
# 独立通 + gateway 内挂 = 确认是 gateway 内部连接死
# 独立也不通 = 金十服务端本身有问题，重启也没用
INDEPENDENT_TEST=$(timeout 15 hermes mcp test jin10 2>&1)
INDEPENDENT_OK=0
if echo "$INDEPENDENT_TEST" | grep -qE "exit_code.*0|tools:.*list"; then
  INDEPENDENT_OK=1
fi

if [ "$INDEPENDENT_OK" -eq 0 ]; then
  log "DECISION: 独立 client 也不通 → 金十服务端本身可能有问题，暂不重启"
  log "  独立测试输出: $(echo "$INDEPENDENT_TEST" | tail -3 | head -c 300)"
  exit 0
fi

# === 4. 确认是 gateway 内部问题，执行重启 ===
log "DECISION: 独立 client 正常 → gateway 内部连接池死 → 重启 gateway"

systemctl --user restart hermes-gateway
RESTART_EXIT=$?
date +%s > "$COOLDOWN_FILE"

if [ $RESTART_EXIT -ne 0 ]; then
  log "ERROR: systemctl restart 失败，exit code=${RESTART_EXIT}"
  exit 1
fi

# 等待 3 秒让 gateway 完全启动
sleep 3
NEW_PID=$(cat /home/gjw/.hermes/gateway.pid 2>/dev/null)
log "OK: 重启完成，新 PID=${NEW_PID:-unknown}"

# === 5. 重启后自我验证 ===
sleep 30
POST_UNREACHABLE=$(journalctl --user -u hermes-gateway --since "40 seconds ago" 2>/dev/null | \
  grep -c "jin10.*unreachable" || true)
if [ "$POST_UNREACHABLE" -eq 0 ]; then
  log "OK: 重启后 40s 内无新 'unreachable' 错误，确认恢复"
else
  log "WARN: 重启后 40s 内又出现 ${POST_UNREACHABLE} 次 unreachable，可能问题更深"
fi
