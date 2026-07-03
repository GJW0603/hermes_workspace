#!/usr/bin/env python3
"""按任务规范执行 jin10 search_flash 多关键词搜索，去重过滤后输出。"""
import http.client
import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import urlparse

import yaml

# ===== 配置 =====
CONFIG_FILE = os.path.expanduser("~/.hermes/config.yaml")
SEEN_FILE = "/home/gjw/.hermes/scripts/jin10_announced.json"

KEYWORDS = ["保证金", "手续费", "涨跌停板", "休市", "交易所公告"]

EXCHANGE_NAMES = [
    "上期所", "上期能源", "郑商所", "大商所", "中金所", "广期所", "上金所",
    "上海黄金交易所", "上海期货交易所", "大连商品交易所", "郑州商品交易所",
    "中国金融期货交易所", "广州期货交易所"
]

# 排除关键词（股票/基金/银行手续费/碳排放权等非期货交易所公告）
EXCLUDE_KEYWORDS = [
    "股票", "A股", "港股", "美股", "股市", "上证", "深证", "创业板", "科创板",
    "基金", "ETF", "QDII", "公募", "私募",
    "银行卡", "信用卡", "银行手续费", "转账手续费", "汇款手续费", "ATM",
    "碳排放权", "碳交易", "碳市场", "碳积分",
    "期货公司", "期货资管", "期货居间",  # 期货公司业务不算交易所公告
]


def load_token():
    with open(CONFIG_FILE) as f:
        cfg = yaml.safe_load(f)
    return cfg['mcp_servers']['jin10']['headers']['Authorization']


def call_jin10(tool_name, args=None):
    """调用金十 MCP 工具（独立连接）"""
    url = 'https://mcp.jin10.com/mcp'
    token = load_token()
    parsed = urlparse(url)

    hdrs_base = {
        'Authorization': token,
        'Content-Type': 'application/json',
        'Accept': 'application/json, text/event-stream'
    }

    conn = http.client.HTTPSConnection(parsed.netloc, timeout=20)

    # 1. initialize
    init_body = json.dumps([{
        'jsonrpc': '2.0', 'method': 'initialize',
        'params': {
            'protocolVersion': '2024-11-05',
            'capabilities': {},
            'clientInfo': {'name': 'hermes-jin10-search', 'version': '1.0'}
        }, 'id': 0
    }])
    conn.request('POST', parsed.path, body=init_body.encode(), headers=hdrs_base)
    resp = conn.getresponse()
    resp.read()
    session_id = resp.getheader('Mcp-Session-Id')

    # 2. notifications/initialized
    hdrs = dict(hdrs_base, **{'Mcp-Session-Id': session_id})
    conn.request('POST', parsed.path,
        body=json.dumps([{'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}}]).encode(),
        headers=hdrs)
    conn.getresponse().read()

    # 3. tools/call
    body2 = json.dumps({
        'jsonrpc': '2.0', 'method': 'tools/call',
        'params': {'name': tool_name, 'arguments': args or {}}, 'id': 1
    })
    conn.request('POST', parsed.path, body=body2.encode(), headers=hdrs)
    r = conn.getresponse()
    raw = r.read().decode('utf-8')
    conn.close()

    # parse SSE
    for line in raw.split('\n'):
        if line.startswith('data: '):
            try:
                return json.loads(line[6:])
            except json.JSONDecodeError:
                return {}
    return {}


def parse_items(result):
    """解析 search_flash/list_flash 通用结构"""
    try:
        if not result or 'result' not in result:
            print(f"[parse_items] no result key, got: {json.dumps(result, ensure_ascii=False)[:300] if isinstance(result, dict) else type(result)}", file=sys.stderr)
            return []
        content = result.get('result', {}).get('content', [])
        if not content:
            print(f"[parse_items] empty content, result keys: {list(result.get('result', {}).keys())}", file=sys.stderr)
            return []
        text = content[0].get('text', '')
        print(f"[parse_items] text repr: {repr(text)[:200]}", file=sys.stderr)
        if not text:
            print(f"[parse_items] empty text, content[0] keys: {list(content[0].keys())}", file=sys.stderr)
            return []
        data = json.loads(text)
        # 兼容 data.items 或 data.data.items
        if 'data' in data and isinstance(data['data'], dict) and 'items' in data['data']:
            return data['data']['items']
        if 'items' in data:
            return data['items']
        if isinstance(data, list):
            return data
        print(f"[parse_items] no items, data keys: {list(data.keys()) if isinstance(data, dict) else type(data)}", file=sys.stderr)
    except Exception as e:
        print(f"[parse_items] {e}", file=sys.stderr)
    return []


def is_futures_exchange_announcement(item):
    """严格判定：期货交易所公告"""
    title = item.get('title', '') or ''
    content = item.get('content', '') or ''
    text = title + ' ' + content

    # 必须命中期货交易所关键词
    has_exchange = any(kw in text for kw in EXCHANGE_NAMES)
    if not has_exchange:
        return False

    # 必须命中公告类型关键词
    type_kws = ["保证金", "手续费", "涨跌停板", "休市", "交易限额", "最小开仓",
                "风险提示", "交割", "合约调整", "涨停", "跌停", "单边市",
                "风险控制", "公告", "通知"]
    has_type = any(kw in text for kw in type_kws)
    if not has_type:
        return False

    # 排除股票/基金/银行手续费/碳排放权等
    for ex in EXCLUDE_KEYWORDS:
        if ex in text:
            return False

    return True


def get_item_url(item):
    url = item.get('url') or item.get('link') or item.get('source_url') or ''
    if url:
        return url
    item_id = item.get('id', '')
    if item_id:
        return f"https://flash.jin10.com/detail/{item_id}"
    return ''


def get_item_time(item):
    return item.get('time', '') or item.get('pub_time', '') or item.get('ctime', '')


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return []
    try:
        with open(SEEN_FILE) as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def save_seen(urls):
    with open(SEEN_FILE, 'w') as f:
        json.dump(urls, f, ensure_ascii=False, indent=2)


def format_time(time_str):
    for fmt in ['%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S',
                '%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S+08:00']:
        try:
            dt = datetime.strptime(time_str.replace('Z', '+00:00') if 'T' in time_str else time_str, fmt)
            return dt.strftime('%Y-%m-%d %H:%M')
        except ValueError:
            continue
    return time_str


def extract_exchange(text):
    for name in EXCHANGE_NAMES:
        if name in text:
            return name
    return "期货交易所"


def summarize(content, n=2):
    """从内容提取 n 条要点"""
    if not content:
        return ["详见原文"]
    # 去掉HTML标签
    text = re.sub(r'<[^>]+>', ' ', content)
    text = re.sub(r'\s+', ' ', text).strip()
    # 优先按句号切
    parts = [p.strip() for p in re.split(r'[。；\n]', text) if p.strip() and len(p.strip()) > 5]
    if not parts:
        parts = [text[:60]]
    return parts[:n]


def main():
    today = datetime.now()
    today_str = today.strftime("%Y-%m-%d")

    # 1. 多关键词搜索
    all_items = []
    seen_ids = set()
    for kw in KEYWORDS:
        print(f"[search] {kw}", file=sys.stderr)
        # search_flash 严格只接受 keyword 参数
        result = call_jin10('search_flash', {'keyword': kw})

        items = parse_items(result)
        print(f"  → {len(items)} 条", file=sys.stderr)
        for it in items:
            iid = it.get('url') or it.get('id') or ''
            if iid and iid not in seen_ids:
                seen_ids.add(iid)
                it['_kw'] = kw
                all_items.append(it)

    print(f"[total] {len(all_items)} 条候选", file=sys.stderr)

    # 2. 日期过滤（今天）
    today_items = []
    for item in all_items:
        t = get_item_time(item)
        if t.startswith(today_str):
            today_items.append(item)
    print(f"[today] {today_str} 共 {len(today_items)} 条", file=sys.stderr)

    # 3. 期货交易所公告过滤
    fut_ann = [it for it in today_items if is_futures_exchange_announcement(it)]
    print(f"[futures-exchange] {len(fut_ann)} 条", file=sys.stderr)

    # 4. 去重
    seen_urls = load_seen()
    new_items = []
    for it in fut_ann:
        url = get_item_url(it)
        if url and url not in seen_urls:
            new_items.append((it, url))

    print(f"[new] {len(new_items)} 条新增", file=sys.stderr)

    # 5. 静默逻辑
    if not new_items:
        # 无新增则不输出任何内容
        return

    # 6. 格式化输出
    now_str = today.strftime("%Y-%m-%d %H:%M")
    print(f"📢 **期货交易所公告（{now_str}）**")
    print()
    print("━━━━━━━━━━━━━━━━━━━━")
    print()

    new_urls = []
    for item, url in new_items:
        title = item.get('title', '') or ''
        content = item.get('content', '') or ''
        time_str = get_item_time(item)
        text = title + ' ' + content
        exchange = extract_exchange(text)
        title_summary = title if title else (content[:80] + ('...' if len(content) > 80 else ''))
        bullets = summarize(content)

        print(f"**【{exchange}】{title_summary}**")
        print(f"📅 {format_time(time_str)}")
        for b in bullets:
            print(f"📌 {b}")
        print(f"🔗 {url}")
        print()
        print("━━━━━━━━━━━━━━━━━━━━")
        print()
        new_urls.append(url)

    # 7. 更新已推送列表
    all_urls = seen_urls + new_urls
    save_seen(all_urls)
    print(f"[state] 已更新，新增 {len(new_urls)} 条", file=sys.stderr)


if __name__ == '__main__':
    main()