#!/bin/bash
# 上交所期权监控统一执行脚本（Hermes版，独立运行）
WORKSPACE="/home/gjw/.hermes/scripts"
cd "$WORKSPACE" || exit 1

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 开始执行上交所期权监控..."

/usr/bin/python3 is_trading_day.py
if [ $? -ne 0 ]; then
    echo "今日非交易日，跳过"
    exit 0
fi

echo "今日为交易日，继续执行..."

/usr/bin/python3 sse-options-monitor.py
/usr/bin/python3 sse-options-notify.py

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 上交所期权监控执行完成"
