#!/usr/bin/env python3
"""
期货 + 上交所期权公告监控 - 每日合并总结（20:35 执行）
"""

import json
import os
import re
import requests
from datetime import datetime
from collections import defaultdict
from pathlib import Path

# Feishu配置（使用新机器人 cli_a9256ae7ab789bce，投递到新群组）
FEISHU_APP_ID = "cli_a9256ae7ab789bce"
FEISHU_APP_SECRET = os.environ.get("FEISHU_APP_SECRET", "")
FEISHU_RECEIVE_ID = "oc_6d66301989da6b8f26c30fbf9ff22749"  # 新群组（消息通知通道）
RECEIVE_ID_TYPE = "chat_id"

FUTURES_STATE_DIR = "/home/gjw/.hermes/scripts/futures-monitor-state"
SSE_STATE_DIR = Path("/home/gjw/.hermes/scripts/sse-monitor-state")
SSE_NOTIFY_LOG = Path("/home/gjw/.hermes/scripts/sse-options-notify.log")
FUTURES_LOG_FILE = "/tmp/futures-cron.log"

EXCHANGES = {
    'shfe': '上期所', 'ine': '上海能源所', 'czce': '郑商所',
    'dce': '大商所', 'gfex': '广期所', 'cffex': '中金所'
}
EXCHANGE_ORDER = ['上期所', '上海能源所', '郑商所', '大商所', '广期所', '中金所']


def get_feishu_token():
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    data = {"app_id": FEISHU_APP_ID, "app_secret": FEISHU_APP_SECRET}
    try:
        resp = requests.post(url, json=data, timeout=10)
        result = resp.json()
        if result.get("code") == 0:
            return result.get("tenant_access_token")
    except Exception as e:
        print(f"获取token失败: {e}")
    return None


def send_card_to_feishu(token, title, content_md):
    try:
        card = {
            "header": {"title": {"tag": "plain_text", "content": title}, "template": "blue"},
            "elements": [{"tag": "markdown", "content": content_md}]
        }
        resp = requests.post(
            f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={RECEIVE_ID_TYPE}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"receive_id": FEISHU_RECEIVE_ID, "msg_type": "interactive", "content": json.dumps(card)},
            timeout=30
        )
        result = resp.json()
        if result.get("code") == 0:
            return True, ""
        return False, result.get("msg", "发送失败")
    except Exception as e:
        return False, str(e)


def get_futures_daily_counts():
    """从期货日志读取今日各交易所新公告数"""
    counts = {name: 0 for name in EXCHANGES.values()}
    if os.path.exists(FUTURES_LOG_FILE):
        try:
            today = datetime.now().strftime('%Y-%m-%d')
            with open(FUTURES_LOG_FILE, 'r') as f:
                content = f.read()
            
            # 匹配格式：新公告 N 条 (上期所: 1, 上海能源所: 2)
            for line in content.splitlines():
                if today in line and '新公告' in line:
                    for code, name in EXCHANGES.items():
                        # Regex: 交易所名: 数字
                        match = re.search(rf'{name}:\s*(\d+)', line)
                        if match:
                            counts[name] += int(match.group(1))
        except Exception as e:
            print(f"解析日志失败: {e}")
    return counts


def get_sse_new_count():
    if not SSE_NOTIFY_LOG.exists():
        return 0
    try:
        today = datetime.now().strftime('%Y-%m-%d')
        count = 0
        with open(SSE_NOTIFY_LOG, 'r') as f:
            for line in f:
                if today in line and '发送完成' in line:
                    parts = line.split('发送完成:')
                    if len(parts) > 1:
                        nums = parts[1].strip().split('/')
                        if nums:
                            count += int(nums[0].strip())
        return count
    except:
        pass
    return 0


def main():
    print("=" * 60)
    print("期货 + 期权公告 - 每日合并总结")
    print("=" * 60)

    today = datetime.now().strftime('%Y-%m-%d')
    weekday = datetime.now().weekday()
    weekday_names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
    weekday_name = weekday_names[weekday]

    # 今日新公告数据
    f_daily = get_futures_daily_counts()
    f_total_new = sum(f_daily.values())
    s_new = get_sse_new_count()
    grand_new = f_total_new + s_new

    lines = []
    lines.append(f"**📊 {today} {weekday_name} 期货&期权新公告汇总**")
    lines.append("")
    lines.append("**期货新公告**")
    lines.append("")
    lines.append("| 交易所 | 今日新增 |")
    lines.append("|---|---|")
    for exchange in EXCHANGE_ORDER:
        lines.append(f"| {exchange} | {f_daily.get(exchange, 0)} 条 |")
    lines.append("")
    lines.append(f"期货小计：**{f_total_new} 条**")
    lines.append("")
    lines.append("**上交所期权新公告**")
    lines.append(f"{s_new} 条")
    lines.append("")
    lines.append("---")
    lines.append(f"**今日合计：{grand_new} 条**")
    lines.append("")
    if grand_new > 0:
        lines.append("📌 新公告已通过即时通知发送，请注意查看。")
    else:
        lines.append("✅ 今日无重要新公告。")
    lines.append("")
    lines.append(f"*统计时间：{datetime.now().strftime('%H:%M')}*")

    content_md = "\n".join(lines)
    title = f"📊 期货&期权每日总结 - {today}"

    token = get_feishu_token()
    if not token:
        print("获取飞书token失败")
        return

    ok, err = send_card_to_feishu(token, title, content_md)
    print(f"飞书发送: {'✅ 成功' if ok else '❌ ' + err}")


if __name__ == "__main__":
    main()
