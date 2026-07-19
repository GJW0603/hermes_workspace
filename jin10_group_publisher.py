#!/usr/bin/env python3
"""
jin10 公告群组投递器
从 stdin 读取公告文本，调飞书 API 投到消息群组
凭证从 futures-monitor-notify-simple.py 动态导入（避免重复 hardcode）
"""
import sys
import os
import json
import re
import requests

# 从专用环境变量（或 ~/.hermes/.env）读取群组机器人凭证；
# 兼容旧版 notify 脚本中的配置，避免与 Hermes 私聊机器人凭证混用。
def _dotenv_value(name):
    env_path = os.path.expanduser("~/.hermes/.env")
    try:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                m = re.match(rf'^\s*(?:export\s+)?{re.escape(name)}\s*=\s*(.*)\s*$', line)
                if m:
                    return m.group(1).strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _load_feishu_creds():
    notify_path = "/home/gjw/.hermes/scripts/futures-monitor-notify-simple.py"
    with open(notify_path, encoding="utf-8") as f:
        content = f.read()

    group_app_id = os.environ.get("FEISHU_GROUP_APP_ID") or _dotenv_value("FEISHU_GROUP_APP_ID")
    group_app_secret = os.environ.get("FEISHU_GROUP_APP_SECRET") or _dotenv_value("FEISHU_GROUP_APP_SECRET")
    group_chat_id = os.environ.get("FEISHU_GROUP_CHAT_ID") or _dotenv_value("FEISHU_GROUP_CHAT_ID")
    if group_app_id and group_app_secret and group_chat_id:
        return group_app_id, group_app_secret, group_chat_id

    app_id = re.search(r'^FEISHU_APP_ID\s*=\s*"([^"]+)"', content, re.M).group(1)
    # 兼容两种写法：字面量 "xxx" 或 os.environ.get("FEISHU_APP_SECRET", "fallback")
    m = re.search(r'^FEISHU_APP_SECRET\s*=\s*"([^"]+)"', content, re.M)
    if m:
        app_secret = m.group(1)
    else:
        m2 = re.search(r'^FEISHU_APP_SECRET\s*=\s*os\.environ\.get\(\s*["\']FEISHU_APP_SECRET["\']', content, re.M)
        if m2:
            app_secret = os.environ.get("FEISHU_APP_SECRET", "")
        else:
            raise RuntimeError("无法从 notify 脚本解析 FEISHU_APP_SECRET")
    chat_id = re.search(r'^FEISHU_RECEIVE_ID\s*=\s*"([^"]+)"', content, re.M).group(1)
    return app_id, app_secret, chat_id

try:
    APP_ID, APP_SECRET, CHAT_ID = _load_feishu_creds()
except Exception as e:
    print(f"❌ 凭证加载失败: {e}", file=sys.stderr)
    sys.exit(1)

# stdin 读取
message = sys.stdin.read().strip()
if not message:
    print("⚠️ 无内容，不投递", file=sys.stderr)
    sys.exit(0)

# 取 token
try:
    auth = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": APP_ID, "app_secret": APP_SECRET},
        timeout=10
    )
    token = auth.json().get("tenant_access_token")
    if not token:
        print(f"❌ 获取 token 失败: {auth.json()}", file=sys.stderr)
        sys.exit(1)
except Exception as e:
    print(f"❌ token 请求异常: {e}", file=sys.stderr)
    sys.exit(1)

# 发送
try:
    r = requests.post(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "receive_id": CHAT_ID,
            "msg_type": "text",
            "content": json.dumps({"text": message})
        },
        timeout=30
    )
    result = r.json()
    if result.get("code") == 0:
        print(f"✅ 已投到群组 {CHAT_ID} (message_id: {result['data']['message_id']})", file=sys.stderr)
    else:
        print(f"❌ 群组投递失败: {result.get('msg','')}", file=sys.stderr)
        sys.exit(1)
except Exception as e:
    print(f"❌ 投递异常: {e}", file=sys.stderr)
    sys.exit(1)
