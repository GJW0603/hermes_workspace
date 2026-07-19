import os
#!/usr/bin/env python3
"""
上交所期权公告通知发送
使用飞书应用API发送消息给用户
"""

import json
import requests
from datetime import datetime
from pathlib import Path

WORKSPACE = Path("/home/gjw/.hermes/scripts")
STATE_DIR = WORKSPACE / "sse-monitor-state"
NEW_NOTICES_FILE = STATE_DIR / "new_notices.json"
LOG_FILE = WORKSPACE / "sse-options-notify.log"

# 飞书配置（与期货监控共用）
FEISHU_APP_ID = "cli_a9256ae7ab789bce"
FEISHU_APP_SECRET = os.environ.get("FEISHU_GROUP_APP_SECRET", "")
FEISHU_RECEIVE_ID = "oc_6d66301989da6b8f26c30fbf9ff22749"  # 新群组（消息通知通道）
RECEIVE_ID_TYPE = "chat_id"


def log(msg):
    """日志输出"""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_line = f"[{timestamp}] {msg}"
    print(log_line)
    with open(LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(log_line + '\n')


def get_feishu_token():
    """获取飞书tenant_access_token"""
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    data = {"app_id": FEISHU_APP_ID, "app_secret": FEISHU_APP_SECRET}
    resp = requests.post(url, json=data, timeout=10)
    result = resp.json()
    if result.get("code") == 0:
        return result.get("tenant_access_token")
    raise Exception(f"获取token失败: {result}")


def send_message_to_user(token, title, content, url):
    """发送消息卡片给用户"""
    # 构建消息卡片
    card = {
        "type": "template",
        "data": {
            "template_id": "AAqk2RIm0WiQy",  # 使用简洁卡片模板
            "template_variable": {
                "title": title,
                "content": content,
                "url": url
            }
        }
    }

    # 发送消息
    resp = requests.post(
        f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={RECEIVE_ID_TYPE}",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        },
        json={
            "receive_id": FEISHU_RECEIVE_ID,
            "msg_type": "interactive",
            "content": json.dumps(card)
        }
    )

    return resp.json()


def send_text_message(token, text):
    """发送纯文本消息"""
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
        }
    )
    return resp.json()


def send_notification(notice):
    """发送单条公告通知"""
    title = notice.get('title', '')
    url = notice.get('url', '')
    date = notice.get('date', '')
    
    try:
        token = get_feishu_token()
        
        # 发送文本消息（简单可靠）
        text = f"📊 【上交所期权监控】新公告\n\n{title}\n\n📅 日期: {date}\n🔗 链接: {url}"
        result = send_text_message(token, text)
        
        if result.get("code") == 0:
            log(f"✅ 发送成功: {title[:50]}")
            return True
        else:
            log(f"❌ 发送失败: {result}")
            
    except Exception as e:
        log(f"❌ 发送异常: {e}")
    
    return False


def main():
    """主函数"""
    log("=" * 60)
    log("上交所期权公告通知发送")
    log("=" * 60)
    
    # 检查是否有新公告
    if not NEW_NOTICES_FILE.exists():
        log("无新公告文件，跳过")
        return
    
    with open(NEW_NOTICES_FILE, 'r', encoding='utf-8') as f:
        new_notices = json.load(f)
    
    if not new_notices:
        log("新公告列表为空，跳过")
        return
    
    log(f"📢 发现 {len(new_notices)} 条新公告，准备发送通知...")
    
    # 发送通知
    success_count = 0
    for notice in new_notices:
        if send_notification(notice):
            success_count += 1
    
    log(f"\n📊 发送完成: {success_count}/{len(new_notices)} 成功")
    
    # 清空新公告文件（已处理）
    NEW_NOTICES_FILE.write_text('[]')


if __name__ == '__main__':
    main()