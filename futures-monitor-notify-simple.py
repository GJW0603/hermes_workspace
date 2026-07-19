#!/usr/bin/env python3
"""
期货公告监控 - 简洁通知版（标题+链接，按交易所分组）
使用新机器人 cli_a9256ae7ab789bce 投递到新群组（消息通知通道）
"""

import json
import os
import re
import requests
from datetime import datetime, timedelta
from collections import defaultdict

# Feishu配置（使用新机器人，投递到新群组）
FEISHU_APP_ID = "cli_a9256ae7ab789bce"
FEISHU_GROUP_APP_SECRET = os.environ.get("FEISHU_GROUP_APP_SECRET", "")
FEISHU_RECEIVE_ID = "oc_6d66301989da6b8f26c30fbf9ff22749"  # 新群组
RECEIVE_ID_TYPE = "chat_id"

STATE_DIR = "/home/gjw/.hermes/scripts/futures-monitor-state"
SENT_NOTICES_FILE = "/home/gjw/.hermes/scripts/futures-monitor-state/sent_notices.json"
LAST_CUTOFF_FILE = "/home/gjw/.hermes/scripts/futures-monitor-state/last_sent_cutoff.txt"

# 备用：只推送 N 天内的新公告（首次运行或找不到cutoff时使用）
DAYS_THRESHOLD = 7

# 重要公告关键词
IMPORTANT_KEYWORDS = [
    '保证金', '手续费', '限额', '限仓', '涨跌停板',
    '交割', '仓库', '新品种', '上市', '规则', '细则',
    '风险控制', '交易时间', '合约', '期权', '仿真',
    '征求意见', '调整', '暂停', '恢复', '注销',
    '自律监管', '违规', '处理'
]

# 排除关键词
EXCLUDE_KEYWORDS = ['交易综述', '期权交易综述', '培训', '活动通知', '月月谈', '表彰', '征文']


def get_feishu_token():
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    data = {"app_id": FEISHU_APP_ID, "app_secret": FEISHU_GROUP_APP_SECRET}
    try:
        resp = requests.post(url, json=data, timeout=10)
        result = resp.json()
        if result.get("code") == 0:
            return result.get("tenant_access_token")
    except Exception as e:
        print(f"获取token失败: {e}")
    return None


def build_notice_text(notices_by_exchange, total_count):
    """构建分组格式的消息文本"""
    lines = []
    lines.append("📦 【期货监控】新公告通知")
    lines.append("")
    lines.append(f"📊 共 {total_count} 条新公告")
    lines.append("")

    exchange_order = ['上期所', '上海能源所', '郑商所', '大商所', '广期所', '中金所']

    for exchange in exchange_order:
        if exchange not in notices_by_exchange:
            continue

        notices = notices_by_exchange[exchange]
        lines.append(f"【{exchange}】")
        for n in notices:
            title = n['title'].strip()
            url = n['url'].strip()
            lines.append(f"• {title}")
            lines.append(f"  {url}")
        lines.append("")

    return '\n'.join(lines)


def send_text_to_feishu(token, text):
    """发送文本消息"""
    try:
        resp = requests.post(
            f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={RECEIVE_ID_TYPE}",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json"
            },
            json={
                "receive_id": FEISHU_RECEIVE_ID,
                "msg_type": "text",
                "content": json.dumps({"text": text})
            },
            timeout=30
        )
        result = resp.json()
        if result.get("code") == 0:
            return True, ""
        return False, result.get("msg", "发送失败")
    except Exception as e:
        return False, str(e)


def load_sent_notices():
    """加载已发送公告记录（URL去重，支持http/https协议归一化）"""
    if os.path.exists(SENT_NOTICES_FILE):
        try:
            with open(SENT_NOTICES_FILE, 'r', encoding='utf-8') as f:
                return set(json.load(f))
        except Exception:
            pass
    return set()


def save_sent_notices(sent_set):
    """保存已发送公告记录"""
    with open(SENT_NOTICES_FILE, 'w', encoding='utf-8') as f:
        json.dump(list(sent_set), f, ensure_ascii=False, indent=2)


def get_last_cutoff():
    """获取上次发送的最新公告时间"""
    if os.path.exists(LAST_CUTOFF_FILE):
        try:
            with open(LAST_CUTOFF_FILE, 'r') as f:
                cutoff_str = f.read().strip()
            if cutoff_str:
                return datetime.strptime(cutoff_str, '%Y-%m-%d %H:%M:%S')
        except Exception:
            pass
    return None  # 首次运行无cutoff，信任日期过滤


def save_last_cutoff(dt):
    """保存最新公告时间"""
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LAST_CUTOFF_FILE, 'w') as f:
        f.write(dt.strftime('%Y-%m-%d %H:%M:%S'))


def normalize_url(url):
    """将URL协议归一化为https，去重时使用"""
    if url.startswith('https://'):
        return url
    if url.startswith('http://'):
        return 'https://' + url[7:]
    return url


def is_new_notice(date_str, cutoff):
    """判断公告是否比指定的cutoff更新

    支持三种日期格式：
    - YYYY-MM-DD HH:MM:SS（完整）
    - YYYY-MM-DD（天级精度，视为当天 00:00:00）
    - YYYY-MM（仅月，视为该月1号 00:00:00）

    cutoff为None时：信任URL去重，只做关键词过滤。
    """
    if not date_str:
        return False
    if cutoff is None:
        return True  # 首次运行，URL去重兜底

    # 完整格式：YYYY-MM-DD HH:MM:SS
    if len(date_str) >= 19:
        try:
            notice_date = datetime.strptime(date_str[:19], '%Y-%m-%d %H:%M:%S')
        except (ValueError, IndexError):
            notice_date = None
    else:
        notice_date = None

    # 天级格式：YYYY-MM-DD
    if notice_date is None and len(date_str) >= 10:
        try:
            notice_date = datetime.strptime(date_str[:10], '%Y-%m-%d')
            notice_date = notice_date.replace(hour=0, minute=0, second=0)
        except (ValueError, IndexError):
            notice_date = None

    # 仅月格式：YYYY-MM → 视为该月1号
    if notice_date is None and len(date_str) == 7:
        try:
            notice_date = datetime.strptime(date_str, '%Y-%m')
            notice_date = notice_date.replace(hour=0, minute=0, second=0)
        except (ValueError, IndexError):
            notice_date = None

    if notice_date is None:
        return False  # 无法解析的日期不发送（避免误报）

    return notice_date >= cutoff


def clean_title(title):
    """清理公告标题末尾重复的日期字符串（如大商所来源页面问题）"""
    # 匹配末尾的 "YYYY-MM-DD" 或 "YYYY-MM-DD HH:MM:SS"
    cleaned = re.sub(r'\s+\d{4}-\d{2}-\d{2}(\s+\d{2}:\d{2}:\d{2})?$', '', title)
    return cleaned.strip()


def main():
    # 工作日检查（周一=0, 周日=6，周六=5）
    weekday = datetime.now().weekday()
    if weekday >= 5:
        print("今日为周末，期货交易所休市，跳过监控")
        return

    print("=" * 60)
    print("期货公告监控 - 简洁通知版（分组+过滤）")
    print("=" * 60)

    if not os.path.exists(STATE_DIR):
        print("状态目录不存在")
        return

    # 交易所映射
    exchanges = {
        'shfe': '上期所',
        'ine': '上海能源所',
        'czce': '郑商所',
        'dce': '大商所',
        'gfex': '广期所',
        'cffex': '中金所'
    }

    # 收集所有公告并过滤
    all_filtered = []
    sent_notices = load_sent_notices()
    # 构建sent_notices的协议归一化版本
    sent_normalized = {normalize_url(u) for u in sent_notices}
    cutoff = get_last_cutoff()

    for code, name in exchanges.items():
        filepath = f"{STATE_DIR}/{code}_official_notices.json"
        if not os.path.exists(filepath):
            continue

        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                notices = json.load(f)

            for notice in notices:
                title = notice.get('title', '')
                date = notice.get('date', '')
                url = notice.get('url', '')

                # 清理标题末尾重复的日期
                title = clean_title(title)

                # URL去重：已发送过的不再发送（协议归一化）
                normalized = normalize_url(url)
                if normalized in sent_normalized:
                    continue
                if url in sent_notices:
                    continue

                # 按日期过滤：只比上次发送更新的
                if not is_new_notice(date, cutoff):
                    continue

                # 关键词过滤
                is_important = any(kw in title for kw in IMPORTANT_KEYWORDS)
                is_excluded = any(kw in title for kw in EXCLUDE_KEYWORDS)

                if is_important and not is_excluded:
                    all_filtered.append({
                        'title': title,
                        'exchange': name,
                        'url': url,
                        'date': date
                    })
                    # 立即标记为已处理（同时记录原URL和归一化URL）
                    sent_notices.add(url)
                    sent_normalized.add(normalized)
        except Exception as e:
            print(f"读取 {code} 失败: {e}")

    if not all_filtered:
        print("无新公告")
        return

    # 取最新公告时间作为下次cutoff（只取能解析的日期）
    parseable = [n['date'] for n in all_filtered if n['date'] and len(n['date']) >= 7]
    if parseable:
        newest_date_str = max(parseable)
        try:
            if len(newest_date_str) >= 19:
                newest_dt = datetime.strptime(newest_date_str[:19], '%Y-%m-%d %H:%M:%S')
            elif len(newest_date_str) == 7:
                newest_dt = datetime.strptime(newest_date_str, '%Y-%m')
            else:
                newest_dt = datetime.strptime(newest_date_str[:10], '%Y-%m-%d')
        except:
            newest_dt = datetime.now()
    else:
        newest_dt = datetime.now()
        newest_date_str = "unknown"

    print(f"发现 {len(all_filtered)} 条新公告（最新: {newest_date_str[:10]}）")

    # 按交易所分组
    by_exchange = defaultdict(list)
    for n in all_filtered:
        by_exchange[n['exchange']].append(n)

    # 构建消息文本
    message = build_notice_text(by_exchange, len(all_filtered))

    # 发送到飞书
    token = get_feishu_token()
    if not token:
        print("获取飞书token失败")
        return

    print("发送中...")

    # 发送到飞书
    feishu_ok, feishu_err = send_text_to_feishu(token, message)
    print(f"  飞书: {'✅' if feishu_ok else '⚠️ ' + feishu_err}")

    # 只有发送成功时才更新cutoff和sent记录，防止公告未送达却错过
    if feishu_ok:
        save_last_cutoff(newest_dt)
        save_sent_notices(sent_notices)
        print(f"✅ 已更新cutoff: {newest_dt.strftime('%Y-%m-%d %H:%M:%S')}")
    else:
        print(f"⚠️ 发送失败，未更新cutoff，下次将重新发送这批公告")

    # 记录各交易所明细，供总结脚本统计
    ex_counts = [f"{ex}: {len(n)}" for ex, n in by_exchange.items()]
    counts_str = ", ".join(ex_counts)

    with open('/tmp/futures-cron.log', 'a') as log:
        log.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} 飞书:{'✅' if feishu_ok else '⚠️'} 新公告 {len(all_filtered)} 条 ({counts_str})\n")


if __name__ == "__main__":
    main()