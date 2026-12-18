"""将模型选中的地点转成可检查的时间表。金额以人民币分为单位累加。"""

import re
from datetime import date
from decimal import Decimal
from math import asin, ceil, cos, radians, sin, sqrt

from agents.specialist import field, stamp
from request_spec import PACE
from travel_weather import activity_text, suggestions
from trip_check import OutputError

MODES = {"步行": 4, "骑行": 12, "公共交通": 19, "自驾": 26, "打车/网约车": 25}
MEALS = ("breakfast", "lunch", "dinner")


class PlanError(OutputError):
    """只含本地生成的修正建议，允许反馈给模型。"""


def cents(value):
    if type(value) not in (int, float) or not 0 <= value <= 100000:
        raise PlanError("每项费用须为非负数且不超过 10 万元")
    pennies = Decimal(str(value)) * 100
    if pennies != int(pennies):
        raise PlanError("金额最多保留两位小数")
    return int(pennies)


def text(value, size=120):
    result = field(value, size)
    if not result:
        raise PlanError("缺少必要说明，或文本包含不允许的内容")
    return result


def clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def opening(value):
    # 只将明确、无曜日和条件的单一区间用作约束。
    if value in ("全天", "全天开放", "24小时开放", "24小时营业"):
        return 0, 1440
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)\s*[-~至–]\s*([01]?\d|2[0-4]):([0-5]\d)", value)
    if match:
        a, b, c, d = map(int, match.groups())
        if a * 60 + b < c * 60 + d <= 1440:
            return a * 60 + b, c * 60 + d
    return None


def windows(value, day):
    """明确关闭返回空列表，无法判断返回 None。只解析完整的同日规则。"""
    weekday = date.fromisoformat(day).weekday()
    week = "一二三四五六日"
    slots = []
    unknown = False
    for part in re.split(r"[;；]", value.replace("星期", "周").replace("周天", "周日")):
        part = part.strip()
        rule = re.fullmatch(
            r"(?:每)?周([一二三四五六日])(?:\s*[-至~]\s*周?([一二三四五六日]))?\s*(.+)", part
        )
        if rule:
            first, last, part = rule.groups()
            begin = week.index(first)
            if (weekday - begin) % 7 > (week.index(last or first) - begin) % 7:
                continue
        if re.fullmatch(
            r"(?:临时|全天|今日)?(?:闭馆|休馆|闭园|不开放|暂停开放|歇业|休息|暂停营业)", part
        ):
            return []
        for item in re.split(r"[,，、]", part):
            span = opening(item.strip())
            if span:
                slots.append(span)
            else:
                unknown = True
    return sorted(slots) if slots and not unknown else None


def haversine(a, b):
    x, y = map(radians, a)
    u, v = map(radians, b)
    h = sin((y - v) / 2) ** 2 + cos(y) * cos(v) * sin((x - u) / 2) ** 2
    return 12742 * asin(sqrt(min(1, h)))


async def transfer(a, b, spec, maps):
    mode = spec.transport[0]
    distance = None
    if a.get("location") and b.get("location"):
        distance = haversine(a["location"], b["location"])
        if distance > {"步行": 6, "骑行": 22}.get(mode, 80):
            raise PlanError("相邻景点距离过远，请改选同一区域或减少景点")
    minutes = await maps.minutes(a, b, spec)
    if minutes is None:
        minutes = 45 if distance is None else max(15, ceil(distance * 1.4 / MODES[mode] * 60))
        source = "估算，待核实"
    else:
        source = "高德参考"
    minutes += 15
    if minutes > 180:
        raise PlanError("景点间转场超过三小时，请改选相近地点")
    return minutes, f"{mode}约 {minutes} 分钟（{source}，含 15 分钟余量）"


def select(ref, kind, catalog):
    if not isinstance(ref, str) or not ref.startswith(kind) or ref not in catalog:
        raise PlanError("只能使用候选清单中的有效编号，景点用 P，酒店用 H")
    return catalog[ref]


def checking(rows, spec, catalog):
    if (
        not isinstance(rows, list)
        or len(rows) != spec.count
        or not all(isinstance(d, dict) for d in rows)
    ):
        raise PlanError("每日行程数量与请求不符")
    if [d.get("date") for d in rows] != spec.dates:
        raise PlanError("日期须逐日递增，包含首尾两天")
    ids = set()
    totals = dict(total_attractions=0, total_hotels=0, total_meals=0, total_transportation=0)
    days = []
    for i, row in enumerate(rows, 1):
        refs = row.get("stops")
        if not isinstance(refs, list) or not 1 <= len(refs) <= PACE[spec.pace][0]:
            raise PlanError(f"第 {i} 天景点数量与旅行节奏不符")
        spots = []
        for ref in refs:
            if not isinstance(ref, dict):
                raise PlanError("景点格式错误")
            point = select(ref.get("id"), "P", catalog)
            if ref["id"] in ids:
                raise PlanError(f"第 {i} 天重复使用景点编号，请改选")
            ids.add(ref["id"])
            duration = ref.get("minutes")
            if type(duration) is not int or not 15 <= duration <= 300:
                raise PlanError("每处游览时间须为 15 到 300 分钟的整数")
            amount = cents(ref.get("ticket")) * spec.people
            totals["total_attractions"] += amount
            spots.append(
                {
                    **point,
                    "ticket_price": amount / 100,
                    "visit_duration": duration,
                    "description": activity_text(field(ref.get("note"), 80), names=[point["name"]]),
                }
            )
        meals = row.get("meals")
        if not isinstance(meals, list) or len(meals) != 3 or not all(isinstance(m, dict) for m in meals):
            raise PlanError("每天给出早中晚三餐和每人费用")
        dining = []
        for meal, kind in zip(meals, MEALS, strict=True):
            amount = cents(meal.get("price")) * spec.people
            totals["total_meals"] += amount
            dining.append(
                dict(
                    name=activity_text(text(meal.get("name"), 36), "当地餐食待选"),
                    type=kind,
                    estimated_cost=amount / 100,
                )
            )
        hotel = {}
        if i != spec.count:
            if any(k.startswith("H") for k in catalog):
                hotel = dict(select(row.get("hotel"), "H", catalog))
            else:
                hotel = {"name": "酒店待定"}
            amount = cents(row.get("room")) * ceil(spec.people / 2)
            if amount == 0:
                raise PlanError("过夜请预留合理房费")
            totals["total_hotels"] += amount
            hotel["estimated_cost"] = amount / 100
        transit = cents(row.get("transit")) * spec.people
        totals["total_transportation"] += transit
        days.append(
            dict(
                date=row["date"],
                description=activity_text(
                    text(row.get("theme"), 40), f"第 {i} 天行程", [s["name"] for s in spots]
                ),
                hotel=hotel,
                attractions=spots,
                meals=dining,
                transportation=spec.transport[0],
                transport_cost=transit / 100,
            )
        )
    total = sum(totals.values())
    if spec.cap and total > spec.cap * 100:
        raise PlanError(f"预计合计 {total / 100:.2f} 元，超出全团预算 {spec.cap} 元，请优先减少收费项目")
    totals["total"] = total
    return days, {k: v / 100 for k, v in totals.items()}


async def schedule(days, spec, maps):
    unknown = estimates = 0
    for i, day in enumerate(days, 1):
        now, previous, ate = 540, None, False
        for stop in day["attractions"]:
            await maps.enrich(stop, spec.city)
            if previous:
                minutes, info = await transfer(previous, stop, spec, maps)
                estimates += int("估算" in info)
                now += minutes
                stop["transfer"] = info
            if day["date"] == stamp()[:10] and stop.get("today_hours"):
                stop["hours"] = stop["today_hours"]
            spans = windows(stop["hours"], day["date"])
            if spans == []:
                raise PlanError(f"第 {i} 天有地点标明关闭，请改选其他景点")
            if spans is None:
                unknown += 1
                stop["hours_unverified"] = True
            duration = stop["visit_duration"]
            for start, end in spans or [(0, 1440)]:
                arrival = max(now, start)
                lunch = not ate and arrival + duration > 13 * 60 and arrival >= 11 * 60
                if lunch:
                    arrival = max(start, max(now, 11 * 60) + 60)
                if arrival + duration <= end:
                    now = arrival
                    if lunch:
                        ate = True
                        stop["lunch_before"] = True
                    break
            else:
                raise PlanError(f"第 {i} 天的游览超出开放时间，请换顺序或减少景点")
            stop["slot"] = f"{clock(now)}–{clock(now + duration)}"
            now += duration
            previous = stop
        if now - 540 > PACE[spec.pace][1]:
            raise PlanError(f"第 {i} 天游览和转场总时长超出所选节奏，请减少景点")
    if unknown:
        maps.warnings.append(f"{unknown} 处景点缺少可解析的开放时段，请查官网确认开放日与预约。")
    if estimates:
        maps.warnings.append(f"{estimates} 段交通采用估算。缺少坐标时暂按 60 分钟预留。")


async def assemble(draft, spec, maps, catalog, weather):
    days, budget = checking(draft.get("days"), spec, catalog)
    await schedule(days, spec, maps)
    for day in days:
        if day["hotel"].get("amap_id"):
            await maps.enrich(day["hotel"], spec.city)
    warnings = list(dict.fromkeys(maps.warnings))
    points = [p for d in days for p in [*d["attractions"], d["hotel"]] if "locality" in p]
    if any(not p.get("locality") for p in points):
        warnings.append("部分地点未返回所属城市，请核对同名景点和具体地址。")
    return {
        "city": spec.city,
        "start_date": spec.dates[0],
        "end_date": spec.dates[-1],
        "days": days,
        "budget": budget,
        "weather_info": weather,
        "overall_suggestions": suggestions(days, weather),
        "meta": {
            "generated": stamp(),
            "sources": dict(maps.sources),
            "warnings": warnings,
            "degraded": bool(maps.trace.counts["partial"]),
            "people": spec.people,
            "cap": spec.cap,
            "pace": spec.pace,
            "notice": "地点与预报来自高德查询，时刻为建议。餐饮、门票、住宿及交通费均为估算，按全团汇总，每两人一间房。请复核票价、余房、临时闭馆和路况。",
        },
    }
