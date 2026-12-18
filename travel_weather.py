"""网页、导出和建议共用已按城市及日期筛选的日预报。"""

import re

# 不让模型在行程标题和地点备注里另行预报或承诺营业、预约状态。
UNVERIFIED = re.compile(
    r"天气|预报|气温|气象|降温|升温|降水|气候|体感|雨|雪|雾|霾|雷暴|多云|阴天|晴|转阴|阴转|有风|"
    r"防晒|防寒|保暖|带伞|湿滑|寒冷|炎热|台风|大风|高温|低温|冰雹|结冰|酷暑|[℃°]|零下|\d+\s*度|"
    r"预约|闭馆|开放|营业|停售|购票|免票|免费|门票|票价|售罄|余票|排队|实时路况|"
    r"\b(?:forecast|rain\w*|snow\w*|sunny|cloudy|weather|temperature)\b",
    re.IGNORECASE,
)


def activity_text(value, default="", names=()):
    # 晴川阁、断桥残雪等由地图核实的专名不应触发天气过滤。
    rest = value
    for name in names:
        if len(name) > 1:
            rest = rest.replace(name, "")
    return default if not value or UNVERIFIED.search(rest) else value


def periods(entry):
    result = []
    for key, label in (("day", "白天"), ("night", "夜间")):
        condition = entry.get(key + "_weather") or "暂无预报"
        temp = entry.get(key + "_temp")
        degrees = f" {temp:g}°C" if temp is not None else ""
        result.append(f"{label} {condition}{degrees}")
    return result


def suggestions(days, weather):
    """只从可见预报派生天气提示。日预报没有小时粒度。"""
    by_date = {row["date"]: row for row in weather}
    tips = []
    for day in days:
        when = day["date"]
        row = by_date.get(when)
        if not row:
            continue
        advice = []
        for key, label in (("day", "白天"), ("night", "夜间")):
            condition = row.get(key + "_weather", "")
            if condition.startswith(("无", "没有")):
                continue
            if "雪" in condition or "冻雨" in condition:
                advice.append(label + "出行注意防滑")
            elif "雨" in condition:
                advice.append(label + "外出备好雨具")
        temps = [row[k] for k in ("day_temp", "night_temp") if k in row]
        if temps and min(temps) <= 5:
            advice.append("注意保暖")
        if temps and max(temps) >= 32:
            advice.append("留意防暑和补水")
        if advice:
            tips.append(when[5:] + " " + "，".join(advice) + "。")
    tips.append("出发前请通过景区官方渠道核对开放时间、票价和预约要求。")
    return "；".join(tips)
