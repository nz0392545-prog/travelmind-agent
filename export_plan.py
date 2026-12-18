"""仅生成文本和本地表格，禁止把模型返回的 Markdown 链接和 HTML 写成活动内容。"""

import re
from html import escape

from travel_weather import periods

BUDGET_ITEMS = (
    ("景点门票", "total_attractions"),
    ("酒店住宿", "total_hotels"),
    ("餐饮美食", "total_meals"),
    ("交通出行", "total_transportation"),
)
MEAL_LABELS = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}
SOURCE_LABELS = {
    "maps_text_search": "高德地点搜索",
    "maps_search_detail": "高德地点详情",
    "maps_weather": "高德天气",
    "maps_direction_walking": "高德步行（坐标）",
    "maps_direction_driving": "高德驾车（坐标）",
    "maps_direction_transit_integrated": "高德公交（坐标）",
    "maps_direction_walking_by_address": "高德步行",
    "maps_direction_driving_by_address": "高德驾车",
    "maps_direction_transit_integrated_by_address": "高德公交",
}


def money(value):
    return f"¥{value:,.2f}".rstrip("0").rstrip(".")


def plain(value):
    text = escape(" ".join(str(value).split()))
    return re.sub(r"([\\*_\[\]()!#|\x60~])", r"\\\1", text)


def markdown(plan):
    meta = plan.get("meta", {})
    lines = [f"# {plain(plan['city'])}旅行计划", f"{plan['start_date']} 至 {plan['end_date']}", ""]
    if meta:
        lines += [
            f"{meta['people']} 人 · {meta['pace']} · 生成于 {meta['generated']}",
            meta["notice"],
            *[f"- {plain(w)}" for w in meta["warnings"]],
        ]
        lines += [f"- {SOURCE_LABELS[key]} · 查询于 {t}" for key, t in meta["sources"].items()]
    else:
        lines += ["离线模拟数据，仅用于校验演示。"]
    lines += ["", "## 费用估算", "", "| 项目 | 金额 |", "|---|---:|"]
    for label, key in (*BUDGET_ITEMS, ("合计", "total")):
        lines.append(f"| {label} | {money(plan['budget'][key])} |")
    if plan.get("weather_info"):
        lines += ["", "## 天气预报", ""]
        for w in plan["weather_info"]:
            lines.append(f"- {w['date']} · " + plain(" · ".join(periods(w))))
    for day in plan["days"]:
        lines += [
            "",
            f"## {day['date']} {plain(day['description'])}",
            "",
            f"- {plain(day['transportation'])}",
        ]
        hotel = day.get("hotel", {})
        if hotel:
            lines.append(
                f"- 住宿 · {plain(hotel['name'])} {plain(hotel.get('address', ''))} {money(hotel['estimated_cost'])}/晚"
            )
        for stop in day["attractions"]:
            if stop.get("transfer"):
                lines.append(f"- 转场 · {plain(stop['transfer'])}")
            if stop.get("lunch_before"):
                lines.append("- 预留午餐 60 分钟")
            lines.append(
                f"- {stop.get('slot', '')} {plain(stop['name'])} · {stop['visit_duration']} 分钟 · 预估 {money(stop['ticket_price'])}"
            )
            if stop.get("hours_unverified"):
                lines.append("  - 开放时段待核实")
            if "locality" in stop and not stop["locality"]:
                lines.append("  - 高德未返回所属城市，请核对地址")
            for field in ("address", "hours", "description"):
                if stop.get(field):
                    lines.append("  - " + plain(stop[field]))
        for meal in day.get("meals", []):
            lines.append(
                f"- {MEAL_LABELS[meal['type']]} · {plain(meal['name'])} {money(meal['estimated_cost'])}"
            )
    lines += ["", "## 提示"]
    lines += ["- " + plain(t) for t in plan.get("overall_suggestions", "").split("；") if t]
    return "\n".join(lines) + "\n"
