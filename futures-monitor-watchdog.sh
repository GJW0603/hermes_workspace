#!/bin/bash
# ~/.hermes/scripts/futures-monitor-watchdog.sh
#
# 期货公告监控 watchdog —— meta-monitor
# 监控：
#   1. 6 个 state 文件 mtime（30 分钟内应有更新）
#   2. Chromium 浏览器可用性
#   3. 抓取脚本是否在最近一次运行中崩溃
# 触发频率：每 10 分钟（交易时段 15-20 点）
# 静默：正常时无输出（不投递）；异常时输出告警，cron 投到 DM 私聊
#
# 为什么需要这个：之前 chromium 失效导致期货公告监控静默失败 4 天，
# 而通知脚本输出"无新公告"掩盖了真实故障。这个 watchdog 能在 10 分钟
# 内发现"该有数据但没有"的情况，主动推送告警到 DM。

set -u

LOG_FILE="/home/gjw/.hermes/logs/futures-monitor-watchdog.log"
mkdir -p "$(dirname "$LOG_FILE")"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

# === 只在交易时段工作日检查（15-20 点）===
HOUR=$(date +%H)
DOW=$(date +%u)  # 1-5 = Mon-Fri
if [ "$DOW" -ge 6 ] || [ "$HOUR" -lt 15 ] || [ "$HOUR" -ge 21 ]; then
  exit 0
fi

STATE_DIR="/home/gjw/.hermes/scripts/futures-monitor-state"
CHROME="/home/gjw/bin/chromium/chrome-linux/chrome"
THRESHOLD_SECONDS=2400  # 40 分钟（留余量，cron 30 分钟一次）

ERRORS=()

# === 检查 1: 6 个 state 文件 mtime ===
EXCHANGES=("shfe" "ine" "czce" "dce" "gfex" "cffex")
EXCHANGE_NAMES=("上期所" "上海能源所" "郑商所" "大商所" "广期所" "中金所")

for i in "${!EXCHANGES[@]}"; do
  code="${EXCHANGES[$i]}"
  name="${EXCHANGE_NAMES[$i]}"
  fp="$STATE_DIR/${code}_official_notices.json"
  if [ ! -f "$fp" ]; then
    ERRORS+=("❌ $name state 文件不存在: $fp")
    continue
  fi
  MTIME=$(stat -c %Y "$fp")
  NOW=$(date +%s)
  AGE=$(( NOW - MTIME ))
  if [ $AGE -gt $THRESHOLD_SECONDS ]; then
    AGE_MIN=$(( AGE / 60 ))
    ERRORS+=("❌ $name state 文件已 ${AGE_MIN} 分钟未更新（阈值 ${THRESHOLD_SECONDS}s）")
  fi
done

# === 检查 2: Chromium 可用性 ===
if [ ! -f "$CHROME" ]; then
  ERRORS+=("❌ Chromium 二进制不存在: $CHROME")
elif [ ! -x "$CHROME" ]; then
  ERRORS+=("❌ Chromium 无执行权限: $CHROME")
else
  # 用 --version 快速验证（已设 LD_LIBRARY_PATH）
  if ! LD_LIBRARY_PATH="/home/gjw/lib/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}" \
       timeout 10 "$CHROME" --version --no-sandbox >/dev/null 2>&1; then
    ERRORS+=("❌ Chromium --version 失败（可能 LD_LIBRARY_PATH 或 libasound 缺失）")
  fi
fi

# === 检查 3: 最近一次抓取是否有致命错误（读 log 找关键失败信号）===
OFFICIAL_LOG="/home/gjw/.hermes/scripts/futures-monitor-official.log"
if [ -f "$OFFICIAL_LOG" ]; then
  # 看最近 50 行有无 "💥" 或 "致命错误"
  if tail -50 "$OFFICIAL_LOG" 2>/dev/null | grep -qE "💥|致命错误|chromium 不可用"; then
    ERRORS+=("❌ 抓取日志最近出现致命错误（请检查 $OFFICIAL_LOG）")
  fi
fi

# === 输出结果 ===
if [ ${#ERRORS[@]} -eq 0 ]; then
  # 正常：写入静默日志（debug 级别，不投递到用户）
  log "OK: 6 交易所 state 全部新鲜，chromium 正常，无致命错误" >> "$LOG_FILE"
  exit 0
fi

# 异常：输出告警到 stdout（cron 投递到 DM 私聊）
echo "🚨 期货公告监控 watchdog 告警"
echo "时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo ""
echo "检测到 ${#ERRORS[@]} 项异常："
for err in "${ERRORS[@]}"; do
  echo "  $err"
done
echo ""
echo "📋 排查指引："
echo "  1. 看 /home/gjw/.hermes/scripts/futures-monitor-official.log 末尾 50 行"
echo "  2. 手动跑: bash /home/gjw/.hermes/scripts/run-futures-monitor.sh"
echo "  3. 检查 chromium 权限: ls -la /home/gjw/bin/chromium/chrome-linux/chrome*"
echo ""
echo "（此告警由 cron job b58dc124b40c 同类型 watchdog 推送，"
echo " 期货 watchdog 新增，频率 10 分钟 1 次）"
exit 0
