#!/usr/bin/env python3
"""国际原油 K 线图的微信拆分投递器（方案 C）。

工作日 20:55 由 Hermes cron 调用：
1. 生成布伦特 5min K 线图；
2. 先发送一行价格摘要；
3. 等待 30 秒；
4. 再单独发送图片。

成功或非工作日时保持 stdout 为空，避免 cron 产生第三条自动投递消息。
运行日志写入 oil-kline-split-delivery.log。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

HERMES_REPO = Path("/home/gjw/.hermes/hermes-agent")
PYTHON = HERMES_REPO / "venv/bin/python3"
CHART_SCRIPT = Path("/home/gjw/.hermes/scripts/oil_kline_5min.py")
IMAGE_PATH = Path("/tmp/oil_kline_apple.png")
MEDIA_CACHE = Path("/home/gjw/.hermes/media_cache/oil_kline_apple.png")
LOG_PATH = Path("/home/gjw/.hermes/scripts/oil-kline-split-delivery.log")
TARGET = "weixin"
MIN_IMAGE_BYTES = 10 * 1024
SPLIT_DELAY_SECONDS = 30


def log(message: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(f"[{timestamp}] {message}\n")


def is_workday() -> bool:
    try:
        import chinese_calendar as cc

        return bool(cc.is_workday(date.today()))
    except Exception as exc:
        # 与旧任务保持一致：日历检查异常时继续，避免误漏交易日。
        log(f"WARN calendar check failed; continue: {type(exc).__name__}: {exc}")
        return True


def generate_chart() -> str:
    proc = subprocess.run(
        [str(PYTHON), str(CHART_SCRIPT)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=120,
        check=False,
    )
    output = proc.stdout or ""
    log(f"chart exit={proc.returncode}; output={output[-4000:].replace(chr(10), ' | ')}")
    if proc.returncode != 0:
        raise RuntimeError(f"绘图脚本失败，exit={proc.returncode}")
    return output


def validate_image() -> Path:
    """校验并落地到 Hermes 媒体缓存，返回最终用于 MEDIA 引用的路径。

    图表生成后 `/tmp/...` mtime 是昨天会触发 recency 窗口外的静默丢弃。
    ``send_message_tool`` 默认会按白名单 + recency 校验路径；放回
    ``~/.hermes/media_cache/`` 是白名单根目录之一，同时也是即时新写的文件，
    跳过 recency 检查也不会被拒。
    """
    if not IMAGE_PATH.is_file():
        raise RuntimeError(f"图片不存在：{IMAGE_PATH}")
    size = IMAGE_PATH.stat().st_size
    if size < MIN_IMAGE_BYTES:
        raise RuntimeError(f"图片过小：{size} bytes < {MIN_IMAGE_BYTES} bytes")

    from PIL import Image

    with Image.open(IMAGE_PATH) as image:
        image.verify()
    log(f"image verified: path={IMAGE_PATH}; size={size}")

    MEDIA_CACHE.parent.mkdir(parents=True, exist_ok=True)
    # 用 PIL 重新编码，确保输出 mtime 在投递窗口内（白名单根 + 新鲜文件双保险）。
    with Image.open(IMAGE_PATH) as image:
        image.save(MEDIA_CACHE, format="PNG", optimize=False)
    cache_size = MEDIA_CACHE.stat().st_size
    log(f"image copied: path={MEDIA_CACHE}; size={cache_size}")
    return MEDIA_CACHE


def build_summary(output: str) -> str:
    # 生产脚本末行格式：
    # Brent: $86.18 (15:00 close 84.38, diff +1.80 / +2.13%)
    match = re.search(
        r"Brent:\s*\$(?P<current>\d+(?:\.\d+)?)\s*"
        r"\(15:00 close\s+(?P<close>\d+(?:\.\d+)?),\s*"
        r"diff\s+(?P<diff>[+-]\d+(?:\.\d+)?)\s*/\s*"
        r"(?P<pct>[+-]\d+(?:\.\d+)?)%\)",
        output,
    )
    if not match:
        raise RuntimeError("无法从绘图脚本输出解析布伦特价格摘要")

    range_match = re.search(r"Brent:\s*(\d{2}:\d{2})\s*→\s*(\d{2}:\d{2})", output)
    data_end = range_match.group(2) if range_match else "最新"
    current = match.group("current")
    diff = match.group("diff")
    pct = match.group("pct")
    direction = "上涨" if not diff.startswith("-") else "下跌"
    return (
        f"🛢️ 布伦特 ${current}｜较15:00 {direction} "
        f"{diff}（{pct}%）｜数据截至 {data_end}（北京时间）"
    )


def _send_raw(message: str) -> dict:
    # 复用 Hermes 的官方平台适配器；裸平台名固定发往微信 Home DM。
    sys.path.insert(0, str(HERMES_REPO))
    from tools.send_message_tool import send_message_tool

    raw = send_message_tool({"action": "send", "target": TARGET, "message": message})
    try:
        return json.loads(raw)
    except Exception as exc:
        raise RuntimeError(f"send_message 返回非 JSON：{raw!r}") from exc


def send_with_retry(message: str, *, label: str, retry_delay: int) -> None:
    last_result: dict | None = None
    for attempt in range(1, 3):
        result = _send_raw(message)
        last_result = result
        log(f"send {label} attempt={attempt}: {json.dumps(result, ensure_ascii=False)}")
        if result.get("success") and not result.get("error"):
            return

        error_text = str(result.get("error") or result)
        retryable = any(
            token in error_text.lower()
            for token in ("rate limit", "rate limited", "timeout", "tempor", "429")
        )
        if attempt == 1 and retryable:
            time.sleep(retry_delay)
            continue
        break

    raise RuntimeError(f"{label}发送失败：{last_result}")


def main() -> int:
    if not is_workday():
        log("SKIP non-workday")
        return 0

    try:
        output = generate_chart()
        media_path = validate_image()
        summary = build_summary(output)

        # 方案 C：短文本先行，图片严格延后 30 秒，降低 iLink 连续媒体限流概率。
        send_with_retry(summary, label="summary", retry_delay=30)
        time.sleep(SPLIT_DELAY_SECONDS)
        send_with_retry(
            f"MEDIA:{media_path} [[as_document]]",
            label="image",
            retry_delay=60,
        )
        log(f"SUCCESS summary={summary}; media={media_path}")
        return 0
    except Exception as exc:
        log(f"ERROR {type(exc).__name__}: {exc}")
        print(f"oil-kline split delivery failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
