#!/usr/bin/env python3
"""
期货公告监控 - 官方网站专用版（6个交易所）
严格只使用官方网站，不使用任何第三方数据源

✅ API接口（高效稳定）：
  - 上期所：https://www.shfe.com.cn/api/search/
  - 上海能源所：https://www.ine.cn/api/search/
  - 郑商所：https://app.czce.com.cn/cmsapp/notice

✅ HTML解析（结构化抓取）：
  - 广期所：服务端渲染，直接解析
  - 大商所：HTTP 412绕过
  - 中金所：服务端渲染，直接解析
"""

import json
import re
import time
import requests
from datetime import datetime
from pathlib import Path
# 设置自定义 chrome 所需的库路径
import os
import glob
import shutil
os.environ["LD_LIBRARY_PATH"] = "/home/gjw/lib/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright


# ============================================================
# Chromium 浏览器路径解析
# ============================================================
# 为什么需要这个：playwright 1.60 不支持 Ubuntu 26.04 官方 chromium 安装，
# 所以我们用持久化位置 /home/gjw/bin/chromium/ 的预解压 chromium。
# 之前脚本硬编码 /tmp/chrome-linux/chrome，但 /tmp 会被系统清理导致脚本
# 每天静默失败 —— 这是修复的根本原因。
#
# 探测优先级：
#   1. /home/gjw/bin/chromium/chrome-linux/chrome  ← 持久化主路径
#   2. ~/.cache/ms-playwright/chromium-*/chrome-linux/chrome  ← playwright 默认
#   3. /tmp/chrome-linux/chrome  ← 兼容历史
#   4. 系统 PATH 中的 chromium/google-chrome/chrome
# ============================================================
def _get_chrome_path():
    candidates = [
        "/home/gjw/bin/chromium/chrome-linux/chrome",
    ]
    # playwright 默认持久化位置（glob 匹配版本目录）
    candidates.extend(sorted(glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium-*/chrome-linux/chrome"))))
    candidates.append("/tmp/chrome-linux/chrome")
    # 系统 PATH 兜底
    for name in ("chromium", "google-chrome", "chrome", "chromium-browser"):
        p = shutil.which(name)
        if p:
            candidates.append(p)
    for p in candidates:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    raise RuntimeError(
        "未找到可用的 Chromium 浏览器二进制文件。\n"
        "已尝试以下路径:\n  - " + "\n  - ".join(candidates) + "\n"
        "请将 chromium 解压到 /home/gjw/bin/chromium/chrome-linux/chrome "
        "(原始压缩包: /home/gjw/bin/chromium/chromium-linux.zip)"
    )


def precheck_chrome():
    """脚本启动时检查 chrome 是否可用，缺失时立即报错而非静默失败"""
    try:
        path = _get_chrome_path()
        # 用 --version 快速验证可执行
        import subprocess
        r = subprocess.run(
            [path, "--version", "--no-sandbox"],
            env={**os.environ, "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")},
            capture_output=True, text=True, timeout=15
        )
        ver = (r.stdout or r.stderr).strip()
        log(f"✓ Chromium 自检通过: {path} ({ver})")
        return True
    except Exception as e:
        log(f"❌ Chromium 自检失败: {e}")
        raise


# 官方网站配置
EXCHANGES_OFFICIAL = {
    "上期所": {
        "url": "https://www.shfe.com.cn/",
        "api_url": "https://www.shfe.com.cn/api/search/",
        "api_payload": {"chlid": 1003, "page": 1, "size": 20, "searchword": "docchannel=2384", "orderby": "-docreltime"},
        "id": "shfe",
        "use_api": True
    },
    "上海能源所": {
        "url": "https://www.ine.cn/",
        "api_url": "https://www.ine.cn/api/search/",
        "api_payload": {"chlid": 1003, "page": 1, "size": 20, "searchword": "siteid=ine", "orderby": "-docreltime"},
        "id": "ine",
        "use_api": True
    },
    "广期所": {
        "url": "http://www.gfex.com.cn/",
        # 2026-06-26 修复：原 /gfex/tzts/ 是首页聚合页（含品种专栏/媒体聚焦等噪音链接），
        # 真正的"通知公告"栏目地址是 /gfex/tzts/list_yw.shtml，结构干净、按时间倒序
        "notice_url": "http://www.gfex.com.cn/gfex/tzts/list_yw.shtml",
        # 翻页：list_yw.shtml 是首页，list_yw_2.shtml 是第 2 页... 最多 42 页
        # 默认只抓首页（8 条够覆盖最近 1 个月），如需翻页调整此值
        "max_pages": 1,
        "id": "gfex",
        "use_api": False
    },
    "郑商所": {
        "url": "https://www.czce.com.cn/",
        "api_url": "https://app.czce.com.cn/cmsapp/notice",
        "id": "czce",
        "use_api": True
    },
    "大商所": {
        "url": "http://www.dce.com.cn/",
        "notice_url": "http://www.dce.com.cn/dce/channel/list/244.html",
        "id": "dce",
        "use_api": False
    },
    "中金所": {
        "url": "http://www.cffex.com.cn/",
        "notice_urls": [
            "http://www.cffex.com.cn/jysgg/",  # 交易所公告
            "http://www.cffex.com.cn/jystz/",  # 交易所通知
        ],
        "id": "cffex",
        "use_api": False
    }
}

WORKSPACE = Path("/home/gjw/.hermes/scripts")
STATE_DIR = WORKSPACE / "futures-monitor-state"
STATE_DIR.mkdir(exist_ok=True)


def log(msg):
    log_file = WORKSPACE / "futures-monitor-official.log"
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_line = f"[{timestamp}] {msg}"
    print(log_line)
    with open(log_file, 'a', encoding='utf-8') as f:
        f.write(log_line + '\n')


def fetch_shfe_api_notices(config):
    """
    上期所/能源所API获取
    通过搜索API直接获取公告列表
    支持WAF拦截检测 + 重试 + Playwright兜底
    """
    api_url = config.get('api_url')
    payload = config.get('api_payload', {})
    exchange_name = "上期所" if 'shfe' in api_url else "上海能源所"
    
    log(f"🌐 {exchange_name} - 使用API接口获取公告")
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }
    
    def _parse_api_response(r):
        """解析API响应，返回(notices列表, 错误信息)"""
        text = r.text.strip()
        # WAF/防火墙拦截页面特征检测
        if not text or text.startswith('<!DOCTYPE') or text.startswith('<html'):
            return None, "WAF拦截或HTML页面"
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None, f"JSON解析失败: {text[:100]}"
        
        if data.get('code') == 20000:
            content = data['data'].get('content', [])
            notices = []
            
            for item in content:
                title = item.get('doctitle', '')
                date_raw = item.get('docreltime', '')[:10].replace('.', '-')
                # 补全为标准 YYYY-MM-DD 格式（API有时返回 2026-05-9 而非 2026-05-09）
                date_parts = date_raw.split('-')
                if len(date_parts) == 3 and len(date_parts[2]) == 1:
                    date_parts[2] = '0' + date_parts[2]
                date = '-'.join(date_parts)
                docid = item.get('docid', '')
                
                docpuburl = item.get('docpuburl', '')
                if docpuburl and '/publicnotice/notice/' not in docpuburl:
                    continue  # 跳过非公告内容
                
                if docpuburl:
                    if 'shfe' in api_url:
                        url = f"https://www.shfe.com.cn{docpuburl}"
                    else:
                        url = f"https://www.ine.cn{docpuburl}"
                else:
                    date_ym = date[:4] + date[5:7]
                    if 'shfe' in api_url:
                        url = f"https://www.shfe.com.cn/publicnotice/notice/{date_ym}/t{date_ym}_{docid}.html"
                    else:
                        url = f"https://www.ine.cn/publicnotice/notice/{date_ym}/t{date_ym}_{docid}.html"
                
                notices.append({
                    'title': title,
                    'url': url,
                    'date': date,
                    'exchange': exchange_name,
                    'source': 'API接口'
                })
            
            return notices, None
        return None, f"API code={data.get('code')}"
    
    # 首次尝试 + 重试逻辑
    for attempt in range(3):
        try:
            r = requests.post(api_url, headers=headers, json=payload, timeout=15)
            
            notices, err = _parse_api_response(r)
            if err:
                if attempt < 2:
                    wait = 5 * (attempt + 1)
                    log(f"  ⚠️ {err}，{wait}秒后重试（第{attempt+2}次）...")
                    time.sleep(wait)
                    continue
                else:
                    # 重试耗尽，使用Playwright兜底
                    log(f"  ⚠️ API不稳定，使用Playwright兜底...")
                    return _fetch_shfe_with_playwright(api_url, exchange_name)
            
            log(f"  ✅ 提取 {len(notices)} 条公告")
            return notices
            
        except requests.exceptions.Timeout:
            if attempt < 2:
                log(f"  ⚠️ 请求超时，5秒后重试...")
                time.sleep(5)
                continue
            log(f"  ⚠️ 超时，使用Playwright兜底...")
            return _fetch_shfe_with_playwright(api_url, exchange_name)
        except Exception as e:
            log(f"  ❌ 错误: {e}")
            return []
    
    return []


def _fetch_shfe_with_playwright(api_url, exchange_name):
    """
    Playwright兜底：浏览器模拟访问，绕过WAF
    """
    base_url = "https://www.shfe.com.cn" if 'shfe' in api_url else "https://www.ine.cn"
    notice_url = f"{base_url}/publicnotice/notice/"
    
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=_get_chrome_path(), 
                headless=True,
                args=[
                    '--disable-blink-features=AutomationControlled',
                    '--disable-features=IsolateOrigins,site-per-process',
                    '--no-sandbox',
                    '--disable-setuid-sandbox',
                    '--disable-web-security'
                ]
            )
            context = browser.new_context(
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                viewport={'width': 1920, 'height': 1080},
                locale='zh-CN',
                java_script_enabled=True
            )
            page = context.new_page()
            
            try:
                page.goto(base_url, timeout=30000, wait_until='networkidle')
                time.sleep(3)
                
                # 访问公告列表
                page.goto(notice_url, timeout=30000, wait_until='networkidle')
                time.sleep(3)
                
                links = page.eval_on_selector_all('a', '''
                    links => links.map(link => ({
                        text: link.textContent?.trim(),
                        href: link.href
                    })).filter(l =>
                        l.text &&
                        l.href &&
                        l.href.includes('/publicnotice/notice/') &&
                        l.text.length > 10
                    )
                ''')
                
                notices = []
                seen = set()
                for link in links:
                    if link['href'] in seen:
                        continue
                    seen.add(link['href'])
                    
                    # 优先从URL中提取完整日期 t20260513 → 2026-05-13
                    date = ''
                    t_match = re.search(r't(\d{8})', link['href'])
                    if t_match:
                        d = t_match.group(1)
                        date = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
                    else:
                        date_match = re.search(r'/(\d{6})/', link['href'])
                        if date_match:
                            d = date_match.group(1)
                            date = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
                    
                    notices.append({
                        'title': ' '.join(link['text'].split()),
                        'url': link['href'],
                        'date': date,
                        'exchange': exchange_name,
                        'source': 'Playwright兜底'
                    })
                
                log(f"  ✅ Playwright兜底提取 {len(notices)} 条公告")
                return notices
                
            except Exception as e:
                log(f"  ❌ Playwright兜底失败: {e}")
                return []
            finally:
                browser.close()
    except Exception as e:
        log(f"  ❌ Playwright启动失败: {e}")
        return []


def fetch_czce_notices(config):
    """
    郑商所专用抓取函数
    通过访问主站获取cookie，然后访问API接口获取列表
    详情页需要特殊处理：完整浏览器模拟 + 长等待
    """
    log("🌐 郑商所 - 使用API接口获取公告")
    
    api_url = config.get('api_url', 'https://app.czce.com.cn/cmsapp/notice')
    main_url = config.get('url', 'https://www.czce.com.cn/')
    
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(), 
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-web-security'
            ]
        )
        
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            viewport={'width': 1920, 'height': 1080},
            locale='zh-CN',
            java_script_enabled=True
        )
        
        page = context.new_page()
        
        try:
            # 访问主站获取cookie（重要：需要长等待）
            page.goto(main_url, timeout=60000, wait_until='networkidle')
            time.sleep(5)  # 关键：等待JS验证完成
            
            # 访问API接口
            page.goto(api_url, timeout=60000, wait_until='networkidle')
            time.sleep(3)
            
            # 获取内容
            text = page.inner_text('body')
            
            if len(text) < 100:
                log("  ⚠️ API内容为空")
                return []
            
            # 提取公告
            notices = []
            rows = page.query_selector_all('tr')
            
            for row in rows:
                try:
                    row_text = row.inner_text()
                    link = row.query_selector('a')
                    
                    if link:
                        title = link.inner_text().strip()
                        href = link.get_attribute('href') or ''
                        
                        # 提取日期
                        date_match = re.search(r'(\d{4}-\d{2}-\d{2})', row_text)
                        date = date_match.group(1) if date_match else ''
                        
                        if title and len(title) > 5 and '查询' not in title:
                            if href.startswith('/'):
                                href = 'https://www.czce.com.cn' + href
                            
                            notices.append({
                                'title': title,
                                'url': href,
                                'date': date,
                                'exchange': '郑商所',
                                'source': 'API接口'
                            })
                except:
                    pass
            
            # 去重
            seen = set()
            unique = []
            for n in notices:
                if n['title'] not in seen:
                    seen.add(n['title'])
                    unique.append(n)
            
            log(f"  ✅ 提取 {len(unique)} 条公告")
            return unique
            
        except Exception as e:
            log(f"  ❌ 错误: {e}")
            return []
            
        finally:
            browser.close()


def fetch_czce_detail(url):
    """
    郑商所详情页获取（专用函数）
    使用完整浏览器模拟 + 长等待突破反爬限制
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(), 
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-web-security'
            ]
        )
        
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            viewport={'width': 1920, 'height': 1080},
            locale='zh-CN',
            java_script_enabled=True
        )
        
        page = context.new_page()
        
        try:
            # 先访问主站获取cookie
            page.goto('https://www.czce.com.cn/', timeout=60000, wait_until='networkidle')
            time.sleep(5)  # 关键：等待JS验证完成
            
            # 访问详情页
            page.goto(url, timeout=60000, wait_until='networkidle')
            time.sleep(5)
            
            content = page.inner_text('body')
            return content
            
        except Exception as e:
            return f"获取失败: {e}"
            
        finally:
            browser.close()


def fetch_dce_notices(config):
    """
    大商所专用抓取函数
    使用HTTP 412绕过方法：完整浏览器模拟 + 长等待
    详情页需要先访问列表页再访问详情页
    """
    log("🌐 大商所 - 使用HTTP 412绕过方法")
    
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(), 
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-web-security'
            ]
        )
        
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            viewport={'width': 1920, 'height': 1080},
            locale='zh-CN',
            java_script_enabled=True
        )
        
        page = context.new_page()
        
        try:
            # 访问公告列表页（关键：不访问首页，直接访问列表页）
            url = config.get('notice_url', 'http://www.dce.com.cn/dce/channel/list/244.html')
            page.goto(url, timeout=30000, wait_until='domcontentloaded')
            time.sleep(5)
            
            # 提取公告
            notices = []
            all_links = page.eval_on_selector_all('a', '''
                links => links.map(link => ({
                    text: link.textContent?.trim(),
                    href: link.href
                })).filter(l => l.text && l.text.includes('关于') && l.href.includes('.html'))
            ''')
            
            for link in all_links:
                text = link['text']
                href = link['href']
                
                if text and href and len(text) > 10:
                    # 清理标题中的换行和多余空格
                    text = ' '.join(text.split())
                    
                    # 提取日期
                    date_match = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                    date = date_match.group(1) if date_match else ''
                    
                    if 'dce.com.cn' in href:
                        notices.append({
                            'title': text,
                            'url': href,
                            'date': date,
                            'exchange': '大商所',
                            'source': '官方网站'
                        })
            
            # 去重
            seen = set()
            unique = []
            for n in notices:
                if n['url'] not in seen:
                    seen.add(n['url'])
                    unique.append(n)
            
            log(f"  ✅ 提取 {len(unique)} 条公告")
            return unique
            
        except Exception as e:
            log(f"  ❌ 错误: {e}")
            return []
            
        finally:
            browser.close()


def fetch_dce_detail(url):
    """
    大商所详情页获取（专用函数）
    关键：先访问列表页，再访问详情页
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(), 
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--no-sandbox'
            ]
        )
        
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            viewport={'width': 1920, 'height': 1080},
            locale='zh-CN'
        )
        
        page = context.new_page()
        
        try:
            # 关键：先访问列表页
            page.goto('http://www.dce.com.cn/dce/channel/list/244.html', 
                      timeout=30000, wait_until='domcontentloaded')
            time.sleep(3)
            
            # 再访问详情页
            page.goto(url, timeout=30000, wait_until='domcontentloaded')
            time.sleep(3)
            
            content = page.inner_text('body')
            return content
            
        except Exception as e:
            return f"获取失败: {e}"
            
        finally:
            browser.close()


def fetch_cffex_notices(config):
    """
    中金所专用抓取函数
    解析公告页面，提取结构化数据
    """
    log("🌐 中金所 - 解析公告页面")
    
    notices = []
    notice_urls = config.get('notice_urls', ["http://www.cffex.com.cn/jysgg/"])
    
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(), headless=True)
        page = browser.new_page()
        
        for notice_url in notice_urls:
            try:
                log(f"  访问: {notice_url}")
                page.goto(notice_url, timeout=30000, wait_until='networkidle')
                time.sleep(2)
                
                # 提取公告链接
                links = page.eval_on_selector_all('a', '''
                    links => links.map(link => ({
                        text: link.textContent?.trim(),
                        href: link.href
                    })).filter(l => l.text && l.text.includes('关于') && l.text.length > 10)
                ''')
                
                for link in links:
                    title = link['text']
                    href = link['href']
                    
                    # 提取日期（从URL或标题）
                    date_match = re.search(r'/(\d{8})/', href)
                    if date_match:
                        date_str = date_match.group(1)
                        date = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"
                    else:
                        date = ''
                    
                    # 确定类型
                    notice_type = "公告" if "jysgg" in notice_url else "通知"
                    
                    notices.append({
                        'title': title,
                        'url': href,
                        'date': date,
                        'exchange': '中金所',
                        'type': notice_type,
                        'source': '官方网站'
                    })
                
            except Exception as e:
                log(f"    ⚠️ 访问失败: {e}")
        
        browser.close()
    
    # 去重
    seen = set()
    unique = []
    for n in notices:
        if n['url'] not in seen:
            seen.add(n['url'])
            unique.append(n)
    
    log(f"  ✅ 提取 {len(unique)} 条公告")
    return unique


def fetch_gfex_notices(config):
    """
    广期所专用抓取函数
    直接访问"通知公告"栏目页 list_yw.shtml，避免首页聚合页的噪音链接
    列表结构：每个 <li> 含
      <div class="item_time">
        <span class="dd">18</span>      ← 日
        <span class="yyMM">2026.06</span> ← 年月
      </div>
      <div class="item_main">
        <a href="/gfex/tzts/202606/<hash>.shtml">标题</a>
      </div>
    分页：list_yw.shtml = 第 1 页，list_yw_2.shtml = 第 2 页... 共 N 页
    """
    log("🌐 广期所 - 解析通知公告栏目")

    base_url = config.get('url', 'http://www.gfex.com.cn/').rstrip('/')
    max_pages = config.get('max_pages', 1)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(),
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-features=IsolateOrigins,site-per-process',
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-web-security'
            ]
        )
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            viewport={'width': 1920, 'height': 1080},
            locale='zh-CN',
            java_script_enabled=True
        )
        page = context.new_page()

        all_notices = []
        try:
            # 从 HTML 注释中读 totalPage（如 createPageHTML('page_div', 42, 1, ...)）
            # 只读一次（首页就有），不用每页读
            notice_url_1 = f"{base_url}/gfex/tzts/list_yw.shtml"
            page.goto(notice_url_1, timeout=30000, wait_until='domcontentloaded')
            time.sleep(3)

            html = page.content()
            tp_match = re.search(r"createPageHTML\s*\(\s*'page_div'\s*,\s*(\d+)\s*,", html)
            total_page_reported = int(tp_match.group(1)) if tp_match else None
            if total_page_reported:
                log(f"  📄 列表总页数: {total_page_reported}（配置 max_pages={max_pages}）")
                if max_pages < total_page_reported:
                    log(f"  ⚠️ 仅抓前 {max_pages} 页（共 {total_page_reported} 页），如需更早历史调大 max_pages")

            # 抓取前 N 页
            for page_num in range(1, max_pages + 1):
                if page_num == 1:
                    notice_url = notice_url_1
                else:
                    notice_url = f"{base_url}/gfex/tzts/list_yw_{page_num}.shtml"

                if page_num > 1:
                    page.goto(notice_url, timeout=30000, wait_until='domcontentloaded')
                    time.sleep(2)

                # 提取 li（含日期 + 链接）
                items = page.eval_on_selector_all('li', '''
                    items => items.map(li => {
                        const a = li.querySelector('a[href*="/gfex/tzts/"]');
                        if (!a) return null;
                        const href = a.href;
                        const title = a.textContent?.trim();
                        // 日期结构：span.dd (日) + span.yyMM (年.月)
                        const dd = li.querySelector('span.dd')?.textContent?.trim() || '';
                        const yyMM = li.querySelector('span.yyMM')?.textContent?.trim() || '';
                        return {href, title, dd, yyMM};
                    }).filter(x => x && x.title && x.href && x.href.includes('.shtml'))
                ''')

                page_count = 0
                for item in items:
                    href = item['href']
                    title = ' '.join(item['title'].split())
                    dd = item.get('dd', '')
                    yymm = item.get('yyMM', '')

                    # 跳过栏目导航自身
                    if href.endswith('/list_yw.shtml') or href.endswith('/tzts/'):
                        continue
                    # 跳过空标题或过短标题
                    if len(title) < 10:
                        continue
                    # 必须含通知/公告/通告关键词
                    if not any(kw in title for kw in ['通知', '公告', '通告']):
                        continue
                    # URL 必须是真正的公告（YYYYMM/<hash>.shtml 格式）
                    if not re.search(r'/gfex/tzts/\d{6}/[a-f0-9]+\.shtml', href):
                        continue

                    # 日期组合：yyMM=2026.06, dd=18 → 2026-06-18
                    date = ''
                    if yymm and dd:
                        # 2026.06 → 2026-06；dd 补零 1 → 01
                        ym_parts = yymm.replace('年', '-').replace('月', '').replace('.', '-').strip('-').split('-')
                        if len(ym_parts) == 2:
                            year, month = ym_parts
                            day = dd.zfill(2) if dd.isdigit() else dd
                            date = f"{year}-{month}-{day}"
                    if not date:
                        # 兜底：从 URL 取 YYYY-MM
                        ym_match = re.search(r'/(\d{6})/', href)
                        if ym_match:
                            date = ym_match.group(1)[:4] + '-' + ym_match.group(1)[4:6]

                    all_notices.append({
                        'title': title,
                        'url': href,
                        'date': date,
                        'exchange': '广期所',
                        'source': '官方网站'
                    })
                    page_count += 1

                log(f"  📄 第 {page_num} 页: {page_count} 条")

            # 全局去重（理论上不会跨页重复）
            seen = set()
            unique = []
            for n in all_notices:
                if n['url'] not in seen:
                    seen.add(n['url'])
                    unique.append(n)

            log(f"  ✅ 提取 {len(unique)} 条公告")
            return unique

        except Exception as e:
            log(f"  ❌ 错误: {e}")
            return []
        finally:
            browser.close()


def fetch_official_notices(exchange_name, config):
    """从官方网站抓取公告"""
    # 上期所和能源所使用API接口
    if config.get('use_api') and exchange_name in ["上期所", "上海能源所"]:
        return fetch_shfe_api_notices(config)

    # 郑商所使用专门的抓取函数
    if exchange_name == "郑商所":
        return fetch_czce_notices(config)

    # 大商所使用专门的抓取函数
    if exchange_name == "大商所":
        return fetch_dce_notices(config)

    # 中金所使用专门的抓取函数
    if exchange_name == "中金所":
        return fetch_cffex_notices(config)

    # 广期所使用专门的抓取函数（2026-06-26 新增）
    if exchange_name == "广期所":
        return fetch_gfex_notices(config)

    log(f"🌐 {exchange_name} - 访问官方网站")

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_get_chrome_path(), 
            headless=True,
            args=['--disable-blink-features=AutomationControlled']
        )
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            viewport={'width': 1920, 'height': 1080},
            locale='zh-CN'
        )
        page = context.new_page()

        try:
            # 先访问首页获取cookie（关键：反爬虫绕过）
            page.goto(config['url'], timeout=30000, wait_until='domcontentloaded')
            page.wait_for_timeout(5000)
            
            # 访问公告页面
            notice_url = config.get('notice_url', config['url'])
            page.goto(notice_url, timeout=30000, wait_until='domcontentloaded')
            page.wait_for_timeout(3000)

            # 检查是否成功访问
            page_text = page.inner_text('body')
            if len(page_text) < 100:
                log(f"  ⚠️ 页面内容过小: {len(page_text)} 字符")
                return []

            # 提取公告链接
            links = page.eval_on_selector_all('a', '''
                links => links.map(link => ({
                    title: link.textContent?.trim(),
                    href: link.href
                })).filter(link =>
                    link.href &&
                    link.title &&
                    link.title.length > 10
                )
            ''')

            # 筛选公告
            notices = []
            seen_urls = set()

            for link in links:
                href = link['href']
                title = link['title']

                # 补全相对URL
                if href.startswith('/'):
                    href = config['url'].rstrip('/') + href

                # 去重
                if href in seen_urls:
                    continue
                seen_urls.add(href)
                
                # 提取日期（从URL或标题）
                date = ''
                # 从URL提取日期（广期所格式: /202603/）
                date_match = re.search(r'/(\d{6})/', href)
                if date_match:
                    d = date_match.group(1)
                    date = f"{d[:4]}-{d[4:6]}"  # 202603 -> 2026-03
                else:
                    # 从标题提取日期
                    date_match = re.search(r'(\d{4}-\d{2}-\d{2})', title)
                    if date_match:
                        date = date_match.group(1)

                # 筛选公告
                if any(kw in title for kw in ['公告', '通知', '通告']):
                    notices.append({
                        'title': title,
                        'url': href,
                        'date': date,
                        'exchange': exchange_name,
                        'source': '官方网站'
                    })

                if len(notices) >= 20:
                    break

            log(f"  ✓ 提取 {len(notices)} 条公告（来源：官方网站）")
            return notices

        except Exception as e:
            log(f"  ❌ 访问失败: {e}")
            return []

        finally:
            browser.close()


def main():
    """主函数"""
    print("=" * 70)
    print("期货公告监控 - 官方网站专用版（6个交易所）")
    print("=" * 70)
    print()
    print("📊 数据源说明：")
    print("  ✅ API接口：上期所、能源所、郑商所")
    print("  ✅ HTML解析：广期所、大商所、中金所")
    print()

    # 启动时立即验证 chromium 可用 —— 缺失则显式报错，不再静默失败
    try:
        precheck_chrome()
    except Exception as e:
        log(f"💥 致命错误: chromium 不可用，监控终止。原因: {e}")
        print(f"\n💥 致命错误: chromium 不可用")
        print(f"   原因: {e}")
        print(f"\n📋 抓取结果: 0/6 交易所成功（全部跳过）")
        raise SystemExit(2) from e

    all_notices = {}
    fetch_errors = {}  # 记录每个交易所的失败原因
    today = datetime.now().strftime('%Y-%m-%d')

    for exchange_name, config in EXCHANGES_OFFICIAL.items():
        # 单个交易所失败不影响其他 —— 之前广期所崩溃导致其他交易所全部漏跑
        try:
            notices = fetch_official_notices(exchange_name, config)

            if notices:
                all_notices[exchange_name] = notices

                # 保存到文件
                output_file = STATE_DIR / f"{config['id']}_official_notices.json"
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(notices, f, ensure_ascii=False, indent=2)

                # 追加到历史快照（jsonl 格式，append-only）
                # 用于回溯"昨天抓到了什么"，纯加法，不影响现有 state
                try:
                    history_file = STATE_DIR / "notices_history.jsonl"
                    with open(history_file, 'a', encoding='utf-8') as hf:
                        snapshot = {
                            "timestamp": datetime.now().isoformat(),
                            "exchange": exchange_name,
                            "id": config['id'],
                            "count": len(notices),
                            "notices": notices
                        }
                        hf.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
                except Exception as hist_err:
                    log(f"  ⚠️ 历史快照写入失败（不影响主流程）: {hist_err}")
        except Exception as e:
            err_msg = f"{type(e).__name__}: {e}"
            log(f"💥 {exchange_name} 抓取崩溃（已跳过，不影响其他交易所）: {err_msg}")
            fetch_errors[exchange_name] = err_msg

    # 汇总结果
    print("\n" + "=" * 70)
    print("📊 抓取结果汇总")
    print("=" * 70)

    success_count = len(all_notices)
    fail_count = len(fetch_errors)
    total = success_count + fail_count

    for exchange_name, notices in all_notices.items():
        print(f"\n{exchange_name}: {len(notices)} 条")
        for notice in notices[:3]:
            print(f"  • {notice['title'][:60]}")

    # 失败明细（关键！之前失败被"无新公告"掩盖）
    if fetch_errors:
        print("\n" + "-" * 70)
        print(f"⚠️  失败交易所 ({fail_count}/{total}):")
        for ex, err in fetch_errors.items():
            print(f"  ❌ {ex}: {err[:100]}")

    print("\n" + "=" * 70)
    if fail_count == 0:
        print(f"✅ 官方网站抓取完成 - {success_count}/{total}个交易所全部成功！")
    elif success_count == 0:
        print(f"💥 全部失败 - 0/{total} 交易所成功，监控失效")
    else:
        print(f"⚠️  部分成功 - {success_count}/{total} 交易所成功，{fail_count} 个失败")
    print("=" * 70)
    print("\n✅ 技术方案：")
    print("  - API接口：上期所、能源所、郑商所（高效稳定）")
    print("  - HTML解析：广期所、大商所、中金所（结构化抓取）")

    # 如果全失败，返回非零 exit code 让 cron 能检测到（避免 silent failure）
    if success_count == 0:
        raise SystemExit(3)


if __name__ == '__main__':
    main()
