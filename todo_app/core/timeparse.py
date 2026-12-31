import calendar
import datetime
import re


def parse_natural_time(text: str):
    """从输入文本中识别自然语言时间，返回 (清洗后的文本, 目标 datetime)。"""
    now = datetime.datetime.now()
    target_time = now + datetime.timedelta(hours=1)
    clean_text = text
    day_offset = 0
    if "明天" in clean_text:
        day_offset = 1
        clean_text = clean_text.replace("明天", "")
    elif "后天" in clean_text:
        day_offset = 2
        clean_text = clean_text.replace("后天", "")
    target_date = (now + datetime.timedelta(days=day_offset)).date()

    min_match = re.search(r"(\d+)\s*分钟后", clean_text)
    hour_match = re.search(r"(\d+)\s*小时后", clean_text)
    if min_match:
        target_time = now + datetime.timedelta(minutes=int(min_match.group(1)))
        return clean_text.replace(min_match.group(0), "").strip(), target_time
    if hour_match:
        target_time = now + datetime.timedelta(hours=int(hour_match.group(1)))
        return clean_text.replace(hour_match.group(0), "").strip(), target_time

    time_match = re.search(r"(上午|下午|晚上)?\s*(\d{1,2})[:点](\d{1,2})?", clean_text)
    if time_match:
        ampm = time_match.group(1)
        h = int(time_match.group(2))
        m = int(time_match.group(3)) if time_match.group(3) else 0
        if ampm in ["下午", "晚上"] and h < 12:
            h += 12
        target_time = datetime.datetime.combine(target_date, datetime.time(h, m))
        clean_text = clean_text.replace(time_match.group(0), "")
    else:
        target_time = datetime.datetime.combine(target_date, now.time())
        if day_offset > 0:
            target_time = datetime.datetime.combine(target_date, datetime.time(9, 0))
    return clean_text.strip(), target_time


def _last_day_of_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def next_occurrence(remind_time_str: str, repeat_type: str, interval: int = 1):
    """根据 remind_time 与重复规则计算下一次到期时间，返回 datetime 或 None。"""
    if not remind_time_str or not repeat_type or repeat_type == "none":
        return None
    interval = max(1, int(interval or 1))
    try:
        base = datetime.datetime.strptime(remind_time_str, "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    if repeat_type == "daily":
        return base + datetime.timedelta(days=interval)
    if repeat_type == "weekly":
        return base + datetime.timedelta(weeks=interval)
    if repeat_type == "yearly":
        try:
            return base.replace(year=base.year + interval)
        except ValueError:  # 2 月 29 日
            return base.replace(year=base.year + interval, day=28)
    if repeat_type == "monthly":
        year = base.year + (base.month - 1 + interval) // 12
        month = (base.month - 1 + interval) % 12 + 1
        day = min(base.day, _last_day_of_month(year, month))
        return base.replace(year=year, month=month, day=day)
    if repeat_type == "weekdays":
        cur = base
        remaining = interval
        while remaining > 0:
            cur = cur + datetime.timedelta(days=1)
            if cur.weekday() < 5:
                remaining -= 1
        return cur
    return None
