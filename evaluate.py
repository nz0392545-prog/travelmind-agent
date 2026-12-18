"""可重复的离线评测。使用真实适配器、生成流程和校验器，替换外部 I/O。"""

import asyncio
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from coordination import CST
from export_plan import markdown
from request_spec import TripRequest
from service import PlanningFailed
from telemetry import performance
from test_reliability import ROUTE, SEARCH, Harness, draft, result

# 固定输入只作回归使用。用于校验程序逻辑，模拟点位、时长、票价不作实际旅行依据。
CITIES = {
    "武汉": ("黄鹤楼", "晴川阁", "东湖", "湖北省博物馆", "古琴台", "汉口江滩"),
    "合肥": ("包公园", "逍遥津公园", "安徽博物院", "李鸿章故居", "合肥植物园", "天鹅湖"),
    "杭州": ("西湖", "灵隐寺", "西溪湿地", "拱宸桥", "雷峰塔", "岳王庙"),
    "北京": ("故宫", "景山公园", "天坛", "颐和园", "北海公园", "国家博物馆"),
    "成都": ("武侯祠", "锦里", "杜甫草堂", "人民公园", "金沙遗址博物馆", "望江楼公园"),
}
WEATHER = "maps_weather"


class Sample(Harness, unittest.TestCase):
    async def run_case(self, city, days, people, fault, failures):
        self.spec = TripRequest(
            city, self.today, self.today + timedelta(days=days - 1), people=people, cap=1000 * days
        )
        self.draft = draft(self.spec.dates)
        self.draft["tips"] = "今日傍晚有小雨"
        for day in self.draft["days"]:
            day["theme"] = city + "漫步"
        if city == "武汉" and days == 1:
            day = self.draft["days"][0]
            day["stops"] = [
                dict(id=f"P{i}", ticket=price, minutes=duration)
                for i, (price, duration) in enumerate(((70, 120), (15, 90), (0, 60)), 1)
            ]
            day["transit"] = 25
            for meal, price in zip(day["meals"], (8, 68, 12), strict=True):
                meal["price"] = price

        remaining = failures
        original = self.gw.call_tool

        async def call(name, args, **kw):
            nonlocal remaining
            if name == fault and remaining:
                remaining -= 1
                raise httpx.ReadTimeout("simulated")
            if name == SEARCH:
                names = ["示例酒店"] if "酒店" in args["keywords"] else CITIES[city]
                return result(
                    json.dumps(
                        {
                            "pois": [
                                dict(
                                    name=place,
                                    id=f"DEMO{i}",
                                    cityname=city + "市",
                                    address=city + "示例路",
                                    opentime="08:00-18:00",
                                )
                                for i, place in enumerate(names)
                            ]
                        }
                    )
                )
            if name == WEATHER:
                return result(
                    json.dumps(
                        {
                            "forecasts": [
                                {
                                    "city": city,
                                    "casts": [
                                        dict(
                                            date=d,
                                            dayweather="阴",
                                            nightweather="多云",
                                            daytemp=2,
                                            nighttemp=-3,
                                        )
                                        for d in self.spec.dates
                                    ],
                                }
                            ]
                        }
                    )
                )
            return await original(name, args, **kw)

        self.gw.call_tool = call
        with patch.dict(os.environ, TRAVEL_MODEL_PROVIDER="dashscope", TRAVEL_MODEL="qwen-plus"):
            try:
                plan, trace = await self.run_plan()
            except PlanningFailed as exc:
                return False, exc.trace
        expected = (
            396
            if city == "武汉" and days == 1
            else round(80.01 * days * people + (days - 1) * 300 * ((people + 1) // 2), 2)
        )
        passed = all(
            (
                not remaining,
                plan["budget"]["total"] == expected,
                plan["meta"]["degraded"] == (failures == 2),
                [d["date"] for d in plan["days"]] == self.spec.dates,
                "小雨" not in markdown(plan),
                len(plan["weather_info"]) == (0 if fault == WEATHER and failures == 2 else days),
                all(a["name"] in CITIES[city] for day in plan["days"] for a in day["attractions"]),
                trace["counts"].get("map_retries", 0) == int(bool(failures)),
                trace["counts"]["model_calls"] == 1,
            )
        )
        return passed, trace


async def run():
    cases, completed = [], []
    for city in CITIES:
        for days, people in ((1, 2), (2, 3), (3, 1)):
            for tool, n in ((None, 0), {1: (SEARCH, 1), 2: (WEATHER, 2), 3: (ROUTE, 2)}[days]):
                sample = Sample()
                try:
                    sample.setUp()
                    passed, trace = await sample.run_case(city, days, people, tool, n)
                    record = sample.records[-1]
                    completed.append(record)
                    cases.append(
                        dict(
                            城市=city,
                            天数=days,
                            人数=people,
                            模拟超时工具=tool,
                            注入超时次数=n,
                            毫秒=trace["ms"],
                            结果=record["code"],
                            地图调用=trace["counts"].get("map_calls", 0),
                            断言通过=passed,
                        )
                    )
                finally:
                    sample.doCleanups()
    return {
        "时间": datetime.now(CST).isoformat(timespec="seconds"),
        "说明": "模拟地图和模型，无真实网络延时、限流间隔或重试等待。只测程序处理时间。成功包含标记了缺失项的行程。",
        "统计": performance(completed),
        "断言通过数": sum(c["断言通过"] for c in cases),
        "样本": cases,
    }


if __name__ == "__main__":
    report = asyncio.run(run())
    path = Path(__file__).parent / ".runtime" / "evaluation.json"
    path.parent.mkdir(exist_ok=True, mode=0o700)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(report["说明"])
    print(report["统计"])
    print(f"断言通过 {report['断言通过数']}/{len(report['样本'])}。详情见 .runtime/evaluation.json")
    sys.exit(0 if report["断言通过数"] == len(report["样本"]) else 1)
