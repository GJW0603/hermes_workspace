#!/bin/bash
# 期货监控统一执行脚本（Hermes版，独立运行）
WORKSPACE="/home/gjw/.hermes/scripts"
cd "$WORKSPACE" || exit 1

# 使用 hermes-agent venv 的 python（包含 playwright 等依赖）
PYTHON="/home/gjw/.hermes/hermes-agent/venv/bin/python3"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 开始执行期货监控..."

$PYTHON is_trading_day.py
if [ $? -ne 0 ]; then
    echo "今日非交易日，跳过"
    exit 0
fi

echo "今日为交易日，继续执行..."

# 抓取官方网站公告 —— 区分 exit code：
#   0 = 抓取成功（不论是否有新公告）
#   2 = 致命错误（chromium 不可用等，监控整体失效）
#   3 = 全部交易所都失败
#   其他 = 部分失败
$PYTHON futures-monitor-official-only.py
OFFICIAL_EXIT=$?

if [ $OFFICIAL_EXIT -eq 0 ]; then
    # 抓取成功，正常走通知流程
    $PYTHON futures-monitor-notify-simple.py
elif [ $OFFICIAL_EXIT -eq 2 ] || [ $OFFICIAL_EXIT -eq 3 ]; then
    # 监控彻底失效 —— 显式输出错误，不要让"无新公告"掩盖问题
    echo ""
    echo "💥💥💥 期货监控失效！💥💥💥"
    echo "原因：6 个交易所全部抓取失败（exit code $OFFICIAL_EXIT）"
    echo "请检查："
    echo "  1. /home/gjw/bin/chromium/chrome-linux/chrome 是否存在且可执行"
    echo "  2. LD_LIBRARY_PATH 是否包含 /home/gjw/lib/usr/lib/x86_64-linux-gnu"
    echo "  3. hermes-agent venv 是否安装了 playwright"
    echo ""
    echo "⚠️  跳过通知脚本，避免推送'今日无新公告'掩盖真实故障"
    # 仍然 exit 0 让 cron 不报错，但内容已经写到日志/标准输出
    # （如果 cron 配置了脚本输出通知，会推送这条故障信息）
else
    # 部分失败 —— 走通知流程但保留 fetch_errors 信息
    echo "⚠️  部分交易所抓取失败（exit code $OFFICIAL_EXIT），继续走通知流程"
    $PYTHON futures-monitor-notify-simple.py
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 期货监控执行完成"
