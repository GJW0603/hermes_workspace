#!/usr/bin/env python3
"""
上交所期权公告监控 - ETF期权关键字监控
数据源：上海证券交易所官方网站

监控页面：https://www.sse.com.cn/disclosure/optioninfo/update/
关键字：ETF期权、沪深300、300ETF

定时执行：工作日 9:00-17:00 每小时一次
"""

import json
import re
import time
from datetime import datetime
from pathlib import Path
import requests
from bs4 import BeautifulSoup

# 配置
SSE_OPTIONS_URL = "https://www.sse.com.cn/disclosure/optioninfo/update/"
SSE_LIST_URL = "https://www.sse.com.cn/assortment/options/disclo/update/s_list.shtml"
KEYWORDS = ["ETF期权", "沪深300", "300ETF", "沪深300ETF"]  # 监控关键字
WORKSPACE = Path("/home/gjw/.hermes/scripts")
STATE_DIR = WORKSPACE / "sse-monitor-state"
STATE_DIR.mkdir(exist_ok=True)
SENT_NOTICES_FILE = STATE_DIR / "sent_notices.json"


def log(msg):
    """日志输出"""
    log_file = WORKSPACE / "sse-options-monitor.log"
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_line = f"[{timestamp}] {msg}"
    print(log_line)
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(log_line + '\n')


def load_sent_notices():
    """加载已发送公告记录"""
    if SENT_NOTICES_FILE.exists():
        with open(SENT_NOTICES_FILE, 'r', encoding='utf-8') as f:
            return set(json.load(f))
    return set()


def save_sent_notices(sent_set):
    """保存已发送公告记录"""
    with open(SENT_NOTICES_FILE, 'w', encoding='utf-8') as f:
        json.dump(list(sent_set), f, ensure_ascii=False, indent=2)


def fetch_option_notices():
    """获取期权公告列表"""
    log(f"🌐 访问上交所期权公告页面: {SSE_OPTIONS_URL}")
    
    notices = []
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Referer': SSE_OPTIONS_URL,
    }
    
    try:
        # 直接获取公告列表页面
        resp = requests.get(SSE_LIST_URL, headers=headers, timeout=30)
        resp.raise_for_status()
        resp.encoding = 'utf-8'
        
        soup = BeautifulSoup(resp.text, 'html.parser')
        
        # 提取所有公告链接
        links = []
        for a_tag in soup.find_all('a', href=True):
            title = a_tag.get('title', '').strip() or a_tag.get_text(strip=True)
            href = a_tag['href'].strip()
            if title and href:
                # 构造完整URL
                if href.startswith('/'):
                    href = 'https://www.sse.com.cn' + href
                links.append({'title': title, 'href': href})
        
        log(f"  📄 页面共 {len(links)} 个链接")
        
        # 提取公告
        for link in links:
            title = link.get('title', '').strip()
            url = link.get('href', '').strip()
            
            # 必须是公告类链接
            if not any(kw in title for kw in ['公告', '通知', '通告', '调整', '合约']):
                continue
            
            # 必须包含关键字
            if not any(kw in title for kw in KEYWORDS):
                continue
            
            # 提取日期（从URL）
            date = ''
            date_match = re.search(r'/(\d{8})_', url)
            if date_match:
                d = date_match.group(1)
                date = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
            
            notices.append({
                'title': title,
                'url': url,
                'date': date,
                'exchange': '上交所',
                'type': '期权公告'
            })
        
        log(f"  ✅ 找到 {len(notices)} 条相关公告")
        
        # 保存原始数据
        output_file = STATE_DIR / "latest_notices.json"
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump({
                'fetch_time': datetime.now().isoformat(),
                'total_links': len(links),
                'filtered_notices': len(notices),
                'notices': notices
            }, f, ensure_ascii=False, indent=2)
        
    except Exception as e:
        log(f"  ❌ 访问失败: {e}")
    
    return notices


def check_new_notices():
    """检查新公告"""
    log("=" * 60)
    log("上交所期权公告监控 - ETF期权")
    log("=" * 60)
    log(f"关键字: {', '.join(KEYWORDS)}")
    
    # 获取公告
    notices = fetch_option_notices()
    
    if not notices:
        log("未找到相关公告")
        return []
    
    # 加载已发送记录
    sent_notices = load_sent_notices()
    
    # 筛选新公告
    new_notices = []
    for notice in notices:
        notice_id = notice['url'].split('/')[-1].replace('.shtml', '')
        if notice_id not in sent_notices:
            new_notices.append(notice)
            sent_notices.add(notice_id)
    
    # 保存更新后的记录
    save_sent_notices(sent_notices)
    
    if new_notices:
        log(f"\n🆕 发现 {len(new_notices)} 条新公告:")
        for notice in new_notices:
            log(f"  📢 {notice['title']}")
            log(f"     {notice['url']}")
    else:
        log("\n✅ 无新公告")
    
    # 输出到文件供后续处理
    if new_notices:
        new_file = STATE_DIR / "new_notices.json"
        with open(new_file, 'w', encoding='utf-8') as f:
            json.dump(new_notices, f, ensure_ascii=False, indent=2)
    
    return new_notices


def main():
    """主函数"""
    new_notices = check_new_notices()
    
    print("\n" + "=" * 60)
    print("📊 监控结果")
    print("=" * 60)
    print(f"关键字: {', '.join(KEYWORDS)}")
    print(f"新公告: {len(new_notices)} 条")
    
    if new_notices:
        print("\n新公告列表:")
        for i, notice in enumerate(new_notices, 1):
            print(f"{i}. {notice['title']}")
            print(f"   {notice['url']}")
    
    return new_notices


if __name__ == '__main__':
    main()
