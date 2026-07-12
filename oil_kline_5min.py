#!/usr/bin/env python3
"""
Brent 原油 K线走势图 — 5min resample, 单 panel 版本。

基于 oil_kline_5min.py 改造：删除 WTI（用户要求），单 panel 占满全图。
- 数据获取：动态计算次数（每 100 分钟一次，最多 8 次）拼接
- 粒度：1min × N 次 → 本地 resample 到 5min OHLC
- 时间窗口：覆盖 14:30 国内午休 → 当前（动态，最多 9h）
- 视觉风格：TradingView Light（白底，浅灰网格，红涨绿跌中国习惯）
- 价格标签：2 行（当前价 + 相对 15:00 收盘的涨跌额/涨跌幅）

Usage: python3 oil_kline_5min.py
Writes: /tmp/oil_kline_apple.png
"""
import os, sys, json, urllib.request, time
from datetime import datetime, timezone, timedelta
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np

# 数据源：Yahoo Finance（替代 Jin10 MCP）
# 原因：ICE Brent 19:30 settlement 期间 Jin10 MCP 缓存缺失 1.5h+（实测 22:54 调 latest=19:30）
#      Yahoo Finance settlement 期间有完整 1min K 线，数据延迟 ~5min（远好于 MCP 20+ min）
# 验证：2026-06-29 22:55 调 Yahoo BZ=F 1m 1d，19:30-20:55 BJ 区间有 86 根 1min K 线
#       18 个 5min bucket 全部齐全，价格与 Jin10 一致（$73.18 @ 19:30 开盘）

CN_FONT_PATH = '/tmp/NotoSansSC.otf'
EN_FONT_PATH = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'

if not os.path.exists(CN_FONT_PATH) or os.path.getsize(CN_FONT_PATH) < 1_000_000:
    url = 'https://cdn.jsdelivr.net/gh/googlefonts/noto-cjk@main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf'
    print(f'Downloading CJK font from {url}...')
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    with open(CN_FONT_PATH, 'wb') as f:
        f.write(data)
    print(f'Font saved: {len(data)//1024}KB')

BJ = timezone(timedelta(hours=8))

# ── Fetch real data: Yahoo Finance 1min K 线 → resample to 5min ──────────

# 1. 计算时间窗口
now = datetime.now(BJ)
start_time = now.replace(hour=14, minute=30, second=0, microsecond=0)
if start_time > now:
    # 今天 14:30 还是未来 → 用昨天 14:30（确保数据存在）
    start_time = start_time - timedelta(days=1)
    print(f"⚠️  今天 14:30 还未到，使用昨天 14:30 起点")
# 目标窗口: 14:30 → 23:30 (9h)，但不超过当前时间
target_end = start_time + timedelta(hours=9)
effective_end = min(target_end, now)
print(f"📅 Now: {now.strftime('%Y-%m-%d %H:%M:%S')} (BJ)")
print(f"⏱️  起点 14:30: {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
print(f"⏱️  终点 effective_end: {effective_end.strftime('%Y-%m-%d %H:%M:%S')}")

# 2. Yahoo Finance 1min K 线 → resample to 5min
def fetch_yahoo_kline(symbol='BZ=F', range='1d', interval='1m'):
    """Yahoo Finance K 线 → list of kline dicts (兼容 resample_5min)

    常用 symbol: BZ=F (Brent), CL=F (WTI)
    interval: 1m / 2m / 5m / 15m / 60m / 1h
    range: 1d / 5d / 1mo（取决于 interval 限制，1m 最多 7d）
    返回: [{'time': unix_sec, 'open': float, 'high': float, 'low': float, 'close': float, 'volume': int}, ...]
    """
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={range}"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode())
    r = data['chart']['result'][0]
    ts_list = r['timestamp']
    q = r['indicators']['quote'][0]
    klines = []
    for i, ts in enumerate(ts_list):
        if q['open'][i] is None:  # Yahoo 有时 null（数据缺失）
            continue
        klines.append({
            'time': ts,
            'open': float(q['open'][i]),
            'high': float(q['high'][i]),
            'low': float(q['low'][i]),
            'close': float(q['close'][i]),
            'volume': int(q['volume'][i] or 0),
        })
    return klines

print("=" * 60)
# 数据源：Yahoo Finance (primary) + Jin10 MCP (fallback) — 详见 references/crude-oil-data-sources.md
# 关键陷阱1：Yahoo range=1d 在 UTC 04:00-23:59 BJ 之间数据会停在 11:58 BJ（窗口锚定 UTC 而非滚动），
#         此时需要回退到 MCP。验证于 2026-07-03 20:55 BJ：Yahoo latest=11:58，gap=152min。
# 关键陷阱2：Yahoo 偶发完全不可达（SSL: UNEXPECTED_EOF_WHILE_READING），2026-07-10 20:55 BJ 实测。
#         此时也必须回退到 MCP（不能空跑，否则没有数据）。
print("🌍 Fetching Brent (BZ=F) K-line data from Yahoo Finance...")
yahoo_ok = True
try:
    brent_raw = fetch_yahoo_kline('BZ=F', range='1d', interval='1m')  # 一次拿全天的 1min K 线
except Exception as e:
    print(f"   ⚠️  Yahoo Finance 不可达: {type(e).__name__}: {str(e)[:80]}")
    print(f"   → 直接回退到 Jin10 MCP（Yahoo 完全失败时不要求其覆盖 14:30）")
    brent_raw = []
    yahoo_ok = False
yahoo_latest_ts = brent_raw[-1]['time'] if brent_raw else 0
yahoo_latest_bj = datetime.fromtimestamp(yahoo_latest_ts, BJ).strftime('%H:%M') if brent_raw else 'N/A'
print(f"   Got {len(brent_raw)} 1min candles, latest = {yahoo_latest_bj} BJ")

# 探测 Yahoo 是否覆盖今日 14:30
start_ts = int(start_time.timestamp())
yahoo_covers_window = yahoo_latest_ts >= start_ts
gap_min = (start_ts - yahoo_latest_ts) / 60 if brent_raw else 0
print(f"   Yahoo covers 14:30? {'YES' if yahoo_covers_window else 'NO'}  (gap to 14:30: {gap_min:+.0f} min)")

# Fallback：Yahoo 不可达 OR 数据陈旧时，从 MCP 抓取 14:30 → now 的数据
# 单次 MCP get_kline 返回 ~100 根 1min 蜡烛，time= 是 ENDPOINT（向后取 100 根）
# 14:30 → now = 6h25min = 385min，需要 4 次 MCP 调用拼接（覆盖 14:30-20:55）
if not yahoo_ok or not yahoo_covers_window:
    if not yahoo_ok:
        print(f"\n⚠️  Yahoo 不可达，回退到 Jin10 MCP")
    
    def _load_jin10_token():
        """从 ~/.hermes/.env 读取 JIN10_MCP_TOKEN (使用正则匹配，避开 tokenizer 干扰)"""
        import re
        env_path = os.path.expanduser('~/.hermes/.env')
        if not os.path.exists(env_path):
            return None
        with open(env_path) as f:
            content = f.read()
        m = re.search(r'JIN10_MCP_TOKEN=([^\s#]+)', content)
        if m:
            return m.group(1).strip().strip('"').strip("'")
        return None
        return None
    
    def fetch_mcp_kline(code='UKOIL', count=100, end_ts=None):
        """MCP get_kline 1min K线 → list of kline dicts
        time= 是 ENDPOINT（取到该时间为止的 count 根）
        省略 time= → 锚定到 now（最新 100 根，向前数）
        返回：newest-first 列表（需 list(reversed(...))）
        """
        token = _load_jin10_token()
        if not token:
            raise RuntimeError("JIN10_MCP_TOKEN not found in ~/.hermes/.env")
        args = {'code': code, 'count': count}
        if end_ts is not None:
            args['time'] = end_ts
        
        def _mcp_post(payload, session_id=None, expect_json=True):
            headers = {
                'Content-Type': 'application/json',
                'Accept': 'application/json, text/event-stream',
                'Authorization': f'Bearer {token}',
            }
            if session_id:
                headers['Mcp-Session-Id'] = session_id
            req = urllib.request.Request(
                'https://mcp.jin10.com/mcp',
                data=json.dumps(payload).encode('utf-8'),
                headers=headers,
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode()
                sid = resp.headers.get('Mcp-Session-Id')
            # 解 SSE 包装（格式：event: message\ndata: {...}\n\n）
            if body.startswith('event:'):
                for line in body.split('\n'):
                    if line.startswith('data:'):
                        body = line[5:].strip()
                        break
            return sid, (json.loads(body) if expect_json else None)
        
        # MCP 协议要求先 initialize 获取 session_id，再调用工具
        sid, _ = _mcp_post({
            'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2024-11-05', 'capabilities': {},
                       'clientInfo': {'name': 'oil-kline', 'version': '1.0'}}
        }, expect_json=False)
        if not sid:
            raise RuntimeError("MCP initialize did not return session ID")
        
        # 调用工具
        _, body = _mcp_post({
            'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
            'params': {'name': 'get_kline', 'arguments': args}
        }, session_id=sid)
        
        # JSON-RPC 2.0: result.content[0].text 是 JSON 字符串
        result = body.get('result', {})
        content = result.get('content', [])
        if not content:
            return []
        text = content[0].get('text', '{}')
        data = json.loads(text)
        klines = data.get('data', {}).get('klines', [])
        out = []
        for k in klines:
            out.append({
                'time': int(k['time']),
                'open': float(k['open']),
                'high': float(k['high']),
                'low': float(k['low']),
                'close': float(k['close']),
                'volume': int(k.get('volume', 0) or 0),
            })
        # MCP 返回 newest-first，反转成时间正序
        return list(reversed(out))
    
    # 拼接策略：从 now 向后取 4 次，每次 100min = 400min 覆盖
    # 调用 1（最新）：省略 time= → 锚定 now，取最新 100min
    # 调用 2：time= 调用1最早时间-1s → 再往前 100min
    # 调用 3：time= 调用2最早时间-1s → 再往前 100min
    # 调用 4：time= 调用3最早时间-1s → 再往前 100min
    mcp_raw = []
    end_ts = None  # None = 锚定 now
    for call_i in range(1, 5):
        batch = fetch_mcp_kline(code='UKOIL', count=100, end_ts=end_ts)
        if not batch:
            print(f"   MCP call {call_i}: empty, stop")
            break
        mcp_raw = batch + mcp_raw  # 旧的在前面
        earliest_ts = batch[0]['time']
        earliest_bj = datetime.fromtimestamp(earliest_ts, BJ).strftime('%H:%M')
        latest_ts_batch = batch[-1]['time']
        latest_bj_batch = datetime.fromtimestamp(latest_ts_batch, BJ).strftime('%H:%M')
        print(f"   MCP call {call_i}: {len(batch)} candles, range {earliest_bj} → {latest_bj_batch} BJ")
        if earliest_ts <= start_ts:
            print(f"   MCP call {call_i}: 覆盖到 14:30 之前，停止拼接")
            break
        end_ts = earliest_ts - 60  # 下次调用锚定到这批最早时间的前 1 分钟
        time.sleep(0.2)  # 避免 MCP rate limit
    
    # 拼接 Yahoo (有 14:30 之前的旧数据) + MCP (有 14:30 之后的新数据)
    # 截取 Yahoo 的 < start_ts 部分，与 MCP 合并
    yahoo_pre_window = [k for k in brent_raw if k['time'] < start_ts]
    print(f"   Yahoo pre-14:30: {len(yahoo_pre_window)} candles")
    print(f"   MCP 14:30+ candles: {len(mcp_raw)}")
    brent_raw = yahoo_pre_window + mcp_raw
    print(f"   Combined: {len(brent_raw)} candles")
else:
    print("   ✓ Yahoo 覆盖 14:30+，无需 MCP 回退")

print(f"\n📊 Raw 1min candles: Brent={len(brent_raw)}")

# 3. 去重（相邻段可能 1 分钟重叠）：按 time 去重
def dedupe_by_time(raw):
    seen = set()
    out = []
    for k in raw:
        ts = k['time']
        if ts not in seen:
            seen.add(ts)
            out.append(k)
    return out

brent_raw = dedupe_by_time(brent_raw)
print(f"📊 After dedupe: Brent={len(brent_raw)}")

# 4. Resample 1min → 5min OHLC
def resample_5min(raw):
    """1min K线 resample 到 5min：同 5min 桶内 open=首根, high=max, low=min, close=末根"""
    buckets = {}
    for k in raw:
        ts = k['time']
        bucket_ts = ts // 300 * 300  # 5min = 300s
        if bucket_ts not in buckets:
            buckets[bucket_ts] = {
                'time': bucket_ts,
                'open': float(k['open']),
                'high': float(k['high']),
                'low': float(k['low']),
                'close': float(k['close']),
            }
        else:
            b = buckets[bucket_ts]
            b['high'] = max(b['high'], float(k['high']))
            b['low'] = min(b['low'], float(k['low']))
            b['close'] = float(k['close'])  # 桶内最后一根
    return sorted(buckets.values(), key=lambda r: r['time'])

brent_5m = resample_5min(brent_raw)
print(f"📊 After 5min resample: Brent={len(brent_5m)}")

# 过滤掉 < start_time 的 K 线（首次 MCP 调用可能拉到 start_time 之前的数据）
# start_ts 已在 Yahoo fallback 块定义
before_b = len(brent_5m)
brent_5m = [k for k in brent_5m if k['time'] >= start_ts]
print(f"📊 After filter (>=14:30): Brent {before_b}→{len(brent_5m)}")

if brent_5m:
    print(f"   Brent: {datetime.fromtimestamp(brent_5m[0]['time'], BJ).strftime('%H:%M')} → "
          f"{datetime.fromtimestamp(brent_5m[-1]['time'], BJ).strftime('%H:%M')}")

# 5. 准备画图所需数组
b_times = [datetime.fromtimestamp(k['time'], tz=BJ) for k in brent_5m]
b_opens = [k['open'] for k in brent_5m]
b_closes = [k['close'] for k in brent_5m]
b_highs = [k['high'] for k in brent_5m]
b_lows = [k['low'] for k in brent_5m]

b_cur = b_closes[-1]

# ── Style constants — TradingView Light 风格（白底）──
PAD = 44
R = 22
W, H = 1170, 640   # 单 panel 后图总高减少（原 820）
BG = (255, 255, 255)         # 纯白背景
PG = (248, 250, 252)         # panel 背景（极浅灰）
GRID_C = (229, 231, 235)     # 浅灰网格
CU = (239, 83, 80)           # up 红色（保持中国习惯）
CD = (38, 166, 154)          # down 绿色（保持中国习惯）
CB = (59, 130, 246)          # Brent 当前价线（蓝色 #3B82F6）
TEXT_DARK = (31, 41, 55)     # 深灰文字 #1F2937
TEXT_MUTED = (107, 114, 128) # 中灰文字 #6B7280
TEXT_LIGHT = (243, 244, 246) # 极浅灰（标签底色）#F3F4F6
ACCENT_BORDER = (209, 213, 219) # 浅灰边框 #D1D5DB

def cn(s): return ImageFont.truetype(CN_FONT_PATH, s)
def en(s): return ImageFont.truetype(EN_FONT_PATH, s)
def py(p, t, b, mn, rng): return b - (p - mn) / rng * (b - t)

def find_close_at_15(times, closes):
    """找 15:00 那根 K 线的收盘价，作为涨跌基准（用户要求）"""
    for i, t in enumerate(times):
        if t.hour == 15 and t.minute == 0:
            return closes[i], i
    # 兜底：找最接近 15:00:00 的 K 线
    target_sec = 15 * 3600
    idx = min(range(len(times)),
              key=lambda i: abs(times[i].hour * 3600 + times[i].minute * 60 - target_sec))
    return closes[idx], idx

LX = PAD + 12
TY = PAD + 52
RW = W - PAD - 100
TITLE_H = 46
FOOT_H = 42
# 单 panel：占满 TY+title 到 H-PAD-foot 全部空间
P1T = TY + TITLE_H
P1B = H - PAD - FOOT_H - 50   # 留 50px 给横坐标 + 底部间距
P1H = P1B - P1T
FT = P1B + 12                 # footer Y

# ── Draw chart ──────────────────────────────────────────────────────────────
chart = Image.new('RGB', (W, H), BG)
dr = ImageDraw.Draw(chart)

# Title — 标注 "5min 粒度" 让用户清楚
dr.rectangle([LX, TY, RW, TY+TITLE_H], fill=TEXT_LIGHT)
title = f'国际原油 K线走势图 (14:30 起 - 5min K线)'
if b_times:
    title = f'国际原油 K线走势图 ({b_times[0].strftime("%H:%M")} - {b_times[-1].strftime("%H:%M")} - 5min)'
dr.text(((LX + RW - 380) // 2, TY + 14), title, font=cn(17), fill=TEXT_DARK)

# ── Panel: Brent ──────────────────────────────────────────────────────────
dr.rectangle([LX, P1T, RW, P1B], fill=PG)
bmn = min(b_lows) - 0.05
bmx = max(b_highs) + 0.05
br = bmx - bmn
for i in range(5):
    y = P1T + i * P1H / 4
    # 水平网格线（白底上用细实线清晰可见）
    dr.line([(LX+58, int(y)), (RW-5, int(y))], fill=GRID_C, width=1)
    pv = bmx - i * br / 4
    dr.text((LX+3, y-7), f'{pv:.2f}', font=en(10), fill=TEXT_MUTED)

n = len(b_times)
lbl_w = 58
av_w = RW - LX - lbl_w - 10
cw = av_w / n
for i, (o, h, l, c) in enumerate(zip(b_opens, b_highs, b_lows, b_closes)):
    cx_c = LX + lbl_w + 5 + i * cw + cw / 2
    col = CU if c >= o else CD
    yh = py(h, P1T, P1B, bmn, br)
    yl = py(l, P1T, P1B, bmn, br)
    dr.line([(cx_c, yh), (cx_c, yl)], fill=col, width=1)
    yo = py(o, P1T, P1B, bmn, br)
    yc = py(c, P1T, P1B, bmn, br)
    dr.rectangle([cx_c-cw*0.35, min(yo,yc), cx_c+cw*0.35, max(yo,yc)+1], fill=col)

bjy = py(b_cur, P1T, P1B, bmn, br)
# 计算相对 15:00 收盘的涨跌幅（用户要求）
close_15_b, idx_15_b = find_close_at_15(b_times, b_closes)
abs_diff_b = b_cur - close_15_b
pct_diff_b = (abs_diff_b / close_15_b) * 100
is_up_b = abs_diff_b >= 0
tag_color_b = CU if is_up_b else CD  # 红涨绿跌（中国习惯）
sign_b = '+' if is_up_b else '-'
print(f"📊 Brent 15:00 收盘 {close_15_b:.2f} → 当前 {b_cur:.2f} ({sign_b}{abs(abs_diff_b):.2f}, {sign_b}{abs(pct_diff_b):.2f}%)")

# 价线从 K 线区域延伸到 panel 右侧外（与价格标签视觉连接）
for x in range(LX+lbl_w+5, W-PAD-4, 5):
    dr.line([(x, bjy), (min(x+3, W-PAD-4), bjy)], fill=CB, width=1)
# Brent 价格标签：2 行（当前价 + 涨跌），按涨跌变色底
TAG_HALF = 19  # 标签半高 = 19px → 总高 38px
TAG_T = bjy - TAG_HALF
TAG_B = bjy + TAG_HALF
dr.rectangle([RW+4, TAG_T, W-PAD-4, TAG_B], fill=tag_color_b)
# 第 1 行：当前价（12px 白字）
dr.text((RW+8, TAG_T + 3), f'${b_cur:.2f}', font=en(12), fill=(255,255,255))
# 第 2 行：涨跌额 + 涨跌幅（9px 白字，更紧凑）
diff_str = f'{sign_b}{abs(abs_diff_b):.2f} {sign_b}{abs(pct_diff_b):.2f}%'
dr.text((RW+8, TAG_T + 19), diff_str, font=en(9), fill=(255,255,255))
# Brent panel 标题：居中靠上（不遮挡 K 线）
title_b = '布伦特原油 (Brent) - 5min'
title_b_w = sum(13 if ord(c) > 127 else 7 for c in title_b)  # 中英文混排宽度估算
dr.text((LX + (RW - LX - title_b_w) // 2, P1T + 6), title_b, font=cn(12), fill=CB)

# Panel 横坐标：整点 (HH:00) + 半点 (HH:30) 一格
for i, t in enumerate(b_times):
    if t.minute in (0, 30):
        x_pos = LX + lbl_w + 5 + i * cw + cw / 2
        label = t.strftime('%H:%M')
        lw = len(label) * 6 + 6  # 估算文字宽度（11px 字号，6px/字符）
        # 描边底（浅灰矩形，适配白底）
        dr.rectangle([x_pos - 12, P1B - 15, x_pos - 12 + lw, P1B - 3], fill=TEXT_LIGHT)
        # 横坐标文字（深灰）
        dr.text((x_pos - 9, P1B - 14), label, font=en(10), fill=TEXT_DARK)

# ── 15:00 国内收盘标记 ──
if idx_15_b is not None and 0 <= idx_15_b < len(b_times):
    cx_15 = LX + lbl_w + 5 + idx_15_b * cw + cw / 2
    DASH_C = (245, 158, 11)   # 琥珀色（白底上比纯黄更醒目）
    # 顶部琥珀色标签 "15:00 国内收盘"
    label = '15:00 国内收盘'
    label_w = len(label) * 11 + 10  # 中文按 11px/字 估算宽度
    label_x = max(LX + 5, min(int(cx_15) - label_w // 2, RW - label_w - 5))
    dr.rectangle([label_x, TY - 24, label_x + label_w, TY - 8], fill=DASH_C)
    dr.text((label_x + 4, TY - 21), label, font=cn(10), fill=(255, 255, 255))

    # 虚线（浅色描边底 + 琥珀色虚线本身）
    dr.line([(cx_15, P1T), (cx_15, P1B)], fill=(254, 243, 199), width=4)
    y = P1T
    while y < P1B:
        dr.line([(cx_15, y), (cx_15, min(y + 5, P1B))], fill=DASH_C, width=2)
        y += 9
    print(f"📍 15:00 标记线: idx={idx_15_b}, x={int(cx_15)}, time={b_times[idx_15_b].strftime('%m-%d %H:%M')}")

# Footer
dr.rectangle([LX, FT, RW, FT+FOOT_H], fill=TEXT_LIGHT)
dr.text((LX+15, FT+12),
    f'数据来源: 金十数据 MCP  |  北京时间  |  布伦特 USD {b_cur:.2f}  (15:00 收盘 {close_15_b:.2f}, 涨跌 {sign_b}{abs(abs_diff_b):.2f} / {sign_b}{abs(pct_diff_b):.2f}%)',
    font=cn(11), fill=TEXT_DARK)
# Footer 右侧加图例（纯英文，避免中文字形 fallback 乱码）
dr.text((RW-90, FT+14), 'Red=Up Green=Dn', font=en(9), fill=TEXT_MUTED)

# Apple border + shadow（白底版本：调浅阴影+浅灰边框）
FW = W + 20
FH = H + 20
outer = Image.new('RGB', (FW, FH), (250, 250, 252))

shadow_layer = Image.new('RGBA', (FW, FH), (0,0,0,0))
sd = ImageDraw.Draw(shadow_layer)
sd.rounded_rectangle([14, 14, W+10, H+10], radius=R+2, fill=(0,0,0,28))
blurred = shadow_layer.filter(ImageFilter.GaussianBlur(28))

outer.paste(chart, (4, 4))

outer_rgba = outer.convert('RGBA')
blur_np = np.array(blurred)
chart_np = np.array(outer_rgba)
alpha = blur_np[:,:,3:4] / 255.0
for c in range(3):
    chart_np[:,:,c] = np.clip(
        blur_np[:,:,c] * alpha[:,:,0] + chart_np[:,:,c] * (1 - alpha[:,:,0]),
        0, 255).astype(np.uint8)
result = Image.fromarray(chart_np).convert('RGB')

bd = ImageDraw.Draw(result)
bd.rounded_rectangle([3, 3, W+7, H+7], radius=R, outline=ACCENT_BORDER, width=1)

result.save('/tmp/oil_kline_apple.png')
print('Saved: /tmp/oil_kline_apple.png')
print(f'Brent: ${b_cur:.2f} (15:00 close {close_15_b:.2f}, diff {sign_b}{abs(abs_diff_b):.2f} / {sign_b}{abs(pct_diff_b):.2f}%)')
