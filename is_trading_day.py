#!/usr/bin/env python3
"""判断今天是否为期货交易日（A股交易日，排除周末和法定节假日）"""
import datetime
import sys

# 法定节假日清单（2026-2027）
# ⚠️ 注意：这是基于日历推断的近似日期，不是国务院官方公告
# 每年 12 月会发布次年节假日正式通知，届时需要更新
# 缺失/错误日期的最坏情况：节假日当天会跑一次（输出"无新公告"无副作用）
# 不会破坏任何系统功能
HOLIDAYS_2026_2027 = {
    # === 2026 年 ===
    datetime.date(2026, 1, 1):   "元旦",
    datetime.date(2026, 1, 2):   "元旦",
    datetime.date(2026, 1, 3):   "元旦",
    # 春节（农历除夕-初六，2026 年春节是 2/17）
    datetime.date(2026, 2, 17):  "春节",
    datetime.date(2026, 2, 18):  "春节",
    datetime.date(2026, 2, 19):  "春节",
    datetime.date(2026, 2, 20):  "春节",
    datetime.date(2026, 2, 21):  "春节",
    datetime.date(2026, 2, 22):  "春节",
    datetime.date(2026, 2, 23):  "春节",
    # 清明
    datetime.date(2026, 4, 4):   "清明",
    datetime.date(2026, 4, 5):   "清明",
    datetime.date(2026, 4, 6):   "清明",
    # 劳动节
    datetime.date(2026, 5, 1):   "劳动节",
    datetime.date(2026, 5, 2):   "劳动节",
    datetime.date(2026, 5, 3):   "劳动节",
    datetime.date(2026, 5, 4):   "劳动节",
    datetime.date(2026, 5, 5):   "劳动节",
    # 端午
    datetime.date(2026, 6, 19):  "端午",
    datetime.date(2026, 6, 20):  "端午",
    datetime.date(2026, 6, 21):  "端午",
    # 中秋
    datetime.date(2026, 9, 25):  "中秋",
    datetime.date(2026, 9, 26):  "中秋",
    datetime.date(2026, 9, 27):  "中秋",
    # 国庆
    datetime.date(2026, 10, 1):  "国庆",
    datetime.date(2026, 10, 2):  "国庆",
    datetime.date(2026, 10, 3):  "国庆",
    datetime.date(2026, 10, 4):  "国庆",
    datetime.date(2026, 10, 5):  "国庆",
    datetime.date(2026, 10, 6):  "国庆",
    datetime.date(2026, 10, 7):  "国庆",

    # === 2027 年（基于 2026 推算，需以官方公告为准）===
    datetime.date(2027, 1, 1):   "元旦",
    datetime.date(2027, 1, 2):   "元旦",
    datetime.date(2027, 1, 3):   "元旦",
    # 春节（2027 年春节按农历推算 2/6，暂定）
    datetime.date(2027, 2, 6):   "春节",
    datetime.date(2027, 2, 7):   "春节",
    datetime.date(2027, 2, 8):   "春节",
    datetime.date(2027, 2, 9):   "春节",
    datetime.date(2027, 2, 10):  "春节",
    datetime.date(2027, 2, 11):  "春节",
    datetime.date(2027, 2, 12):  "春节",
    # 清明
    datetime.date(2027, 4, 4):   "清明",
    datetime.date(2027, 4, 5):   "清明",
    datetime.date(2027, 4, 6):   "清明",
    # 劳动节
    datetime.date(2027, 5, 1):   "劳动节",
    datetime.date(2027, 5, 2):   "劳动节",
    datetime.date(2027, 5, 3):   "劳动节",
    datetime.date(2027, 5, 4):   "劳动节",
    datetime.date(2027, 5, 5):   "劳动节",
    # 国庆
    datetime.date(2027, 10, 1):  "国庆",
    datetime.date(2027, 10, 2):  "国庆",
    datetime.date(2027, 10, 3):  "国庆",
    datetime.date(2027, 10, 4):  "国庆",
    datetime.date(2027, 10, 5):  "国庆",
    datetime.date(2027, 10, 6):  "国庆",
    datetime.date(2027, 10, 7):  "国庆",
}


def is_trading_day():
    today = datetime.date.today()

    # 1. 检查周末
    if today.weekday() >= 5:  # 0=周一, 5=周六, 6=周日
        return False

    # 2. 检查法定节假日
    if today in HOLIDAYS_2026_2027:
        return False

    return True


def get_holiday_name():
    """返回今天的节假日名称（用于调试/日志），非节假日返回 None"""
    return HOLIDAYS_2026_2027.get(datetime.date.today())


if __name__ == "__main__":
    result = is_trading_day()
    if not result:
        name = get_holiday_name()
        if name:
            print(f"今日为 {name}，期货交易所休市")
        else:
            print("今日为周末，期货交易所休市")
    sys.exit(0 if result else 1)
