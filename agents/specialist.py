"""地点、住宿、天气和路线检索。由程序决定工具和参数，模型仅能选择候选编号。"""

import asyncio
import json
import math
import re
from datetime import datetime
from uuid import uuid4

from langsmith import tracing_context

from amap_limits import READ_ONLY_TOOLS, AmapIssue, AmapServiceError, remaining_seconds
from coordination import CST
from request_spec import INJECTION, PRIVATE
from trip_check import OutputError

KEYWORDS = {
    "自然风光": "公园",
    "历史文化": "博物馆",
    "美食探店": "美食街",
    "休闲度假": "风景名胜",
    "艺术展览": "美术馆",
    "购物逛街": "购物中心",
    "亲子乐园": "游乐园",
}
ROUTES = {
    "公共交通": "transit_integrated",
    "自驾": "driving",
    "打车/网约车": "driving",
    "步行": "walking",
}


def stamp():
    return datetime.now(CST).isoformat(timespec="seconds")


def field(value, size=90):
    if not isinstance(value, str) or PRIVATE.search(value) or INJECTION.search(value):
        return ""
    return " ".join(value.split())[:size]


def objects(value, depth=0, *, city=""):
    """兼容 MCP 文本、结构化内容和常见的高德 JSON 包装。限制层数及遍历数量。"""
    if depth > 8:
        return
    if isinstance(value, str):
        if len(value) > 500000 or not value.strip().startswith(("{", "[")):
            return
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return
    if isinstance(value, list):
        for item in value[:60]:
            yield from objects(item, depth + 1, city=city)
    if isinstance(value, dict):
        if city and not value.get("city") and not value.get("cityname"):
            value = {**value, "city": city}
        yield value
        for k in (
            "text",
            "data",
            "result",
            "results",
            "pois",
            "poi",
            "forecasts",
            "casts",
            "weather",
            "route",
            "paths",
            "transits",
            "response",
            "content",
        ):
            if k in value:
                parent = (
                    field(value.get("cityname") or value.get("city"))
                    if k in ("casts", "forecasts", "weather")
                    else city
                )
                yield from objects(value[k], depth + 1, city=parent)


def coordinates(value):
    if isinstance(value, dict):
        value = [value.get("longitude"), value.get("latitude")]
    if isinstance(value, str):
        value = value.split(",")
    if isinstance(value, (tuple, list)) and len(value) == 2:
        try:
            lon, lat = map(float, value)
            if -180 <= lon <= 180 and -90 <= lat <= 90 and (lon or lat):
                return [lon, lat]
        except (ValueError, TypeError, OverflowError):
            pass
    return None


def location_fields(row):
    biz = row.get("business") if isinstance(row.get("business"), dict) else {}
    ext = row.get("biz_ext") if isinstance(row.get("biz_ext"), dict) else {}
    return {
        "location": coordinates(row.get("location")),
        "hours": field(
            row.get("opentime")
            or row.get("opening_hours")
            or row.get("opentime_week")
            or biz.get("opentime_week")
            or ext.get("open_time"),
            180,
        ),
        "today_hours": field(row.get("opentime_today") or biz.get("opentime_today"), 120),
    }


def matches_city(locality, city):
    return not locality or locality.removesuffix("市") == city.removesuffix("市")


def places(rows, city):
    seen = set()
    for row in rows:
        name = field(row.get("name"), 60)
        locality = field(row.get("cityname") or row.get("city"))
        if not name or name in seen or not matches_city(locality, city):
            continue
        if not any(k in row for k in ("id", "address", "location", "typecode")):
            continue
        seen.add(name)
        yield {
            "name": name,
            "address": field(row.get("address")),
            "amap_id": field(row.get("id"), 40),
            "locality": locality,
            **location_fields(row),
        }


def forecasts(rows, dates, city):
    weather = {}
    for row in rows:
        when = field(row.get("date"))
        day = field(row.get("dayweather") or row.get("day_weather"), 20)
        locality = field(row.get("cityname") or row.get("city"))
        night = field(row.get("nightweather") or row.get("night_weather"), 20)
        if not (day or night) or when not in dates or not matches_city(locality, city):
            continue
        item = dict(
            date=when,
            day_weather=day,
            night_weather=night,
            wind_direction=field(row.get("daywind") or row.get("day_wind"), 12),
            wind_power=field(row.get("daypower") or row.get("day_power"), 10),
        )
        for key, source in (("day_temp", "daytemp"), ("night_temp", "nighttemp")):
            text = str(row.get(source, row.get(key)))
            if re.fullmatch(r"-?\d{1,2}(\.\d)?", text) and -80 <= float(text) <= 60:
                item[key] = float(text)
        weather[when] = item
    return [weather[d] for d in dates if d in weather]


class Specialists:
    def __init__(self, tools, trace, searches=None):
        self.tools = {t.name: t for t in tools if t.name in READ_ONLY_TOOLS}
        self.trace = trace
        self.memo = {}
        self.searches = searches if searches is not None else {}
        self.skipped = set()
        self.warnings = []
        self.sources = {}
        self.blocked = False
        self.detail_ids = set()
        self.route_keys = set()

    def incomplete(self, name, issue):
        if issue.kind in {"timeout", "unavailable"}:
            self.skipped.add(name)
        elif issue.kind != "tool":
            self.blocked = True
        label = {
            "maps_weather": "天气预报",
            "maps_text_search": "地点搜索",
            "maps_search_detail": "地点详情",
        }.get(name, "交通路线")
        self.warnings.append(f"{label}查询未完成（{issue.code}），已保留其他可用数据。")
        self.trace.counts["partial"] += 1
        return []

    async def read(self, name, args, *, optional=False, reserve=3):
        key = (name, tuple(sorted(args.items())))
        if key in self.memo:
            self.trace.counts["map_reused"] += 1
            return self.memo[key]
        if optional and (self.blocked or name in self.skipped or name not in self.tools):
            return []
        if name not in self.tools:
            raise AmapServiceError(AmapIssue("tool", "MISSING_SEARCH_TOOL"))
        try:
            budget = remaining_seconds() - reserve
            if optional and budget < 1:
                return self.incomplete(name, AmapIssue("timeout", "AMAP_TIME_BUDGET"))
            async with asyncio.timeout(budget if optional else None):
                with tracing_context(enabled=False):
                    result = await self.tools[name].ainvoke(
                        {"type": "tool_call", "id": uuid4().hex, "name": name, "args": args}
                    )
            payload = getattr(result, "artifact", None) or {}
            raw = payload.get("structured_content") or getattr(result, "content", result)
            rows = list(objects(raw))
        except TimeoutError:
            if not optional:
                raise
            return self.incomplete(name, AmapIssue("timeout", "AMAP_TIME_BUDGET"))
        except AmapServiceError as exc:
            if not optional:
                raise
            return self.incomplete(name, exc.issue)
        if rows:
            self.sources[name] = stamp()
        self.memo[key] = rows
        return rows

    async def search(self, city, keyword, *, optional):
        # 失败后重试仅复用已筛选的非空地点列表，不保存原始响应或模型文本。
        key = (city, keyword)
        if key in self.searches:
            items, when = self.searches[key]
            self.sources["maps_text_search"] = when
            self.trace.counts["map_reused"] += 1
            self.trace.say("复用本会话已查到的地点，继续未完成的规划")
            return items
        rows = await self.read(
            "maps_text_search", {"keywords": keyword, "city": city}, optional=optional, reserve=15
        )
        items = list(places(rows, city))[:24]
        if items:
            self.searches[key] = (items, self.sources["maps_text_search"])
        return items

    async def catalog(self, spec):
        self.trace.say("高德地图 · 查找目的地和住宿候选")
        keys = [KEYWORDS[p] for p in spec.preferences] + ["风景名胜", "公园", "博物馆"]
        pool = {}
        for key in list(dict.fromkeys(keys))[:3]:
            items = await self.search(spec.city, key, optional=len(pool) >= spec.count)
            for item in items:
                pool.setdefault(item["name"], item)
            if len(pool) >= max(5, spec.count * 3):
                break
        if len(pool) < spec.count:
            raise AmapServiceError(AmapIssue("tool", "TOO_FEW_PLACES"))
        catalog = {f"P{i}": p for i, p in enumerate(list(pool.values())[:24], 1)}
        if spec.count > 1:
            term = {"不限": "酒店", "民宿/客栈": "民宿"}.get(spec.hotel, spec.hotel)
            hotels = (await self.search(spec.city, term, optional=True))[:5]
            catalog.update({f"H{i}": h for i, h in enumerate(hotels, 1)})
            if not hotels:
                self.warnings.append("未取得酒店候选，住宿仅预留费用，需单独确认。")
        self.trace.say("核对预报日期和可用数据")
        weather = []
        if (spec.start - datetime.now(CST).date()).days <= 3:
            rows = await self.read("maps_weather", {"city": spec.city}, optional=True, reserve=15)
            weather = forecasts(rows, spec.dates, spec.city)
        if len(weather) < spec.count:
            self.warnings.append(
                f"天气覆盖 {len(weather)}/{spec.count} 天。缺少预报的日期请临行前复查。"
            )
        return catalog, weather

    async def enrich(self, item, city):
        ident = item["amap_id"]
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]{4,40}", ident)
            or (len(self.detail_ids) >= 3 and ident not in self.detail_ids)
            or (item["hours"] and item["location"] and item["locality"])
        ):
            return
        self.detail_ids.add(ident)
        rows = await self.read("maps_search_detail", {"id": ident}, optional=True)
        for row in rows:
            if row.get("id") == ident or (not row.get("id") and row.get("name") == item["name"]):
                locality = field(row.get("cityname") or row.get("city"))
                if not matches_city(locality, city):
                    raise OutputError("地点详情与目的地城市不符，请更换该地点")
                if locality:
                    item["locality"] = locality
                if not item.get("address"):
                    item["address"] = field(row.get("address"))
                for key, value in location_fields(row).items():
                    if value:
                        item[key] = value
                break

    async def minutes(self, a, b, spec):
        mode = spec.transport[0]
        route_key = (a["name"], b["name"])
        if mode not in ROUTES or (len(self.route_keys) >= 5 and route_key not in self.route_keys):
            return None
        base = f"maps_direction_{ROUTES[mode]}"
        for name in (base, base + "_by_address"):
            if name not in self.tools or name in self.skipped:
                continue
            args = self.route_args(name, a, b, spec.city)
            if args is not None:
                break
        else:
            return None
        self.route_keys.add(route_key)
        rows = await self.read(name, args, optional=True)
        for row in rows:
            cost = row.get("cost") if isinstance(row.get("cost"), dict) else {}
            duration = str(row.get("duration", cost.get("duration", "")))
            if re.fullmatch(r"\d{1,6}", duration) and int(duration) > 0:
                return math.ceil(int(duration) / 60)
        return None

    def route_args(self, name, a, b, city):
        tool = self.tools[name]
        schema = tool.args_schema if isinstance(tool.args_schema, dict) else {}
        props = schema.get("properties", {})
        args = {}
        for side, point in (("origin", a), ("destination", b)):
            if not name.endswith("_by_address"):
                if side not in props or not point.get("location"):
                    return None
                lon, lat = point["location"]
                args[side] = f"{lon:.6f},{lat:.6f}"
                continue
            key = next((k for k in (side + "_address", side, side + "Address") if k in props), None)
            if not key:
                return None
            args[key] = city + point["name"]
        for key in ("city", "cityd", "origin_city", "destination_city", "originCity", "destinationCity"):
            if key in props:
                args[key] = city
        if set(schema.get("required", [])) - args.keys():
            return None
        return args
