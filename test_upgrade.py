"""模拟供应商边界，覆盖天气、地点和地图请求恢复。"""

import asyncio
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

import httpx

from agents.specialist import Specialists, forecasts, location_fields, objects
from amap_limits import AmapServiceError, amap_planning_scope, discover_tools
from export_plan import markdown
from render import format_plan_cli
from schedule import windows
from service import PlanningFailed
from telemetry import Trace, aggregate
from test_reliability import DAILY_LIMIT, ROUTE, SEARCH, Harness, result
from travel_weather import activity_text, periods

WEATHER = "maps_weather"


class RealData(Harness, unittest.IsolatedAsyncioTestCase):
    def mock_weather(self, data):
        original = self.gw.call_tool

        async def respond(name, args, **kw):
            if name == WEATHER:
                self.gw.calls.append((name, args))
                return result(json.dumps(data))
            return await original(name, args, **kw)

        self.gw.call_tool = respond

    async def test_overcast_conflicting_tips(self):
        self.mock_weather([dict(date=str(self.today), dayweather="阴", daytemp="2", nighttemp="-3")])
        self.draft["tips"] = "傍晚有小雨，必须实名预约"
        self.draft["days"][0]["theme"] = "雨中漫步"
        self.draft["days"][0]["stops"][0]["note"] = "傍晚有小雨"
        plan, trace = await self.run_plan()
        self.assertEqual(trace["counts"]["model_calls"], 1)
        for output in (markdown(plan), format_plan_cli(json.dumps(plan))):
            self.assertIn("白天 阴 2°C", output)
            self.assertIn("夜间 暂无预报 -3°C", output)
            self.assertIn("保暖", output)
            self.assertNotIn("雨", output)
            self.assertNotIn("必须实名", output)

    async def test_night_forecast_is_distinct(self):
        self.mock_weather(
            {
                "forecasts": [
                    {
                        "city": "合肥市",
                        "casts": [
                            dict(
                                date=str(self.today), dayweather="阴", night_weather="小雨", daytemp="22"
                            )
                        ],
                    }
                ]
            }
        )
        plan, _ = await self.run_plan()
        self.assertIn("夜间 小雨", markdown(plan))
        self.assertIn("夜间外出备好雨具", markdown(plan))
        self.assertNotIn("傍晚", str(plan))
        self.assertNotIn("白天外出备好雨具", markdown(plan))

    async def test_wrong_city_forecast_and_no_forecast(self):
        self.mock_weather(
            {"forecasts": [{"city": "武汉市", "casts": [dict(date=str(self.today), dayweather="雷雨")]}]}
        )
        self.draft["tips"] = "晴，建议防晒"
        plan, _ = await self.run_plan()
        self.assertEqual(plan["weather_info"], [])
        self.assertIn("天气覆盖 0/1", markdown(plan))
        self.assertNotIn("防晒", markdown(plan))

    def test_temperature_and_missing_night(self):
        day = str(self.today)
        rows = objects([dict(date=day, day_weather="晴", day_temp="999", night_temp="nan")])
        item = forecasts(rows, [day], "合肥")[0]
        self.assertEqual(periods(item), ["白天 晴", "夜间 暂无预报"])

    def test_preserve_verified_place_names(self):
        self.assertEqual(activity_text("登晴川阁观江", names=["晴川阁"]), "登晴川阁观江")
        self.assertEqual(activity_text("登晴川阁时有雨", names=["晴川阁"]), "")

    async def test_night_only(self):
        self.mock_weather([dict(date=str(self.today), nightweather="小雪")])
        plan, _ = await self.run_plan()
        self.assertIn("白天 暂无预报", markdown(plan))
        self.assertIn("夜间 小雪", markdown(plan))
        self.assertIn("夜间出行注意防滑", markdown(plan))

    def test_opening_windows(self):
        self.assertEqual(windows("每周一闭馆", "2026-12-14"), [])
        self.assertIsNone(windows("每周一闭馆", "2026-12-15"))
        self.assertEqual(
            windows("周一闭馆；周二至周日 8:30-11:30,13:00-18:00", "2026-12-15"),
            [(510, 690), (780, 1080)],
        )
        self.assertEqual(windows("每天另行通知", "2026-12-15"), None)
        self.assertEqual(windows("00:00-24:00", "2026-12-15"), [(0, 1440)])
        self.assertIsNone(windows("09:00-24:30", "2026-12-15"))
        self.assertIsNone(windows("节假日 08:00-17:00", "2026-12-15"))

    async def test_lunch_gap(self):
        self.gw.period = "09:00-11:00，13:00-17:00"
        plan, _ = await self.run_plan()
        stop = plan["days"][0]["attractions"][1]
        self.assertEqual(stop["slot"], "13:00–14:30")
        self.assertTrue(stop["lunch_before"])

    async def test_coordinate_tool(self):
        from types import SimpleNamespace

        tool = SimpleNamespace(
            name="maps_direction_transit_integrated",
            args_schema={"properties": dict.fromkeys(["origin", "destination", "city", "cityd"])},
            ainvoke=AsyncMock(return_value={"paths": [{"cost": {"duration": "930"}}]}),
        )
        maps = Specialists([tool], Trace("test"))
        a, b = {"name": "甲", "location": [117, 31]}, {"name": "乙", "location": [117, 32]}
        self.assertEqual(await maps.minutes(a, b, self.spec), 16)
        args = tool.ainvoke.await_args.args[0]["args"]
        self.assertEqual(args["origin"], "117.000000,31.000000")
        self.assertEqual(args["cityd"], "合肥")
        self.assertIsNone(await maps.minutes(a, {"name": "丙"}, self.spec))

    async def test_discard_mismatched_details(self):
        from trip_check import OutputError

        item = dict(name="公园", amap_id="POI1", locality="", **location_fields({}))
        maps = Specialists([], Trace("test"))
        maps.read = AsyncMock(return_value=[dict(id="OTHER", name="公园", opentime="全天")])
        await maps.enrich(item, "合肥")
        self.assertFalse(item["hours"])
        maps.read.return_value = [dict(id="POI1", cityname="武汉市")]
        with self.assertRaises(OutputError):
            await maps.enrich(item, "合肥")
        maps.read.return_value = [
            dict(id="POI1", cityname="合肥市", business={"opentime_week": "10:00-16:00"})
        ]
        await maps.enrich(item, "合肥")
        self.assertEqual(item["locality"], "合肥市")
        self.assertEqual(item["hours"], "10:00-16:00")


class Recovery(Harness, unittest.IsolatedAsyncioTestCase):
    def fail_tools(self, failures):
        original = self.gw.call_tool

        async def respond(name, args, **kw):
            if failures.get(name, 0) > 0:
                self.gw.calls.append((name, args))
                failures[name] -= 1
                raise httpx.ReadTimeout("redacted")
            return await original(name, args, **kw)

        self.gw.call_tool = respond

    async def test_search_timeout_recovers(self):
        self.fail_tools({SEARCH: 1})
        plan, trace = await self.run_plan()
        self.assertEqual(trace["counts"]["map_retries"], 1)
        self.assertEqual(len(self.gw.calls), 4)
        self.assertFalse(plan["meta"]["degraded"])
        self.assertEqual(len(self.model_messages), 1)

    async def test_network_timeout_stops_on_second_failure(self):
        self.fail_tools({SEARCH: 5})
        with self.assertRaises(PlanningFailed) as ctx:
            await self.run_plan()
        self.assertEqual(ctx.exception.code, "AMAP_TIMEOUT")
        self.assertEqual(len(self.gw.calls), 2)
        self.assertFalse(self.model_messages)
        self.assertNotIn("redacted", str(self.records))

    async def test_discovery_retry_and_cancellation(self):
        operation = AsyncMock(side_effect=[TimeoutError(), ["safe"]])
        self.assertEqual(await discover_tools(operation, cooldown=0), ["safe"])
        self.assertEqual(operation.await_count, 2)
        with self.assertRaises(asyncio.CancelledError):
            await discover_tools(AsyncMock(side_effect=asyncio.CancelledError()), cooldown=0)
        with amap_planning_scope(1), self.assertRaises(AmapServiceError):
            await discover_tools(AsyncMock(side_effect=TimeoutError()), cooldown=0)

    async def test_optional_failure_isolated(self):
        self.fail_tools({WEATHER: 3})
        plan, trace = await self.run_plan()
        self.assertEqual(plan["weather_info"], [])
        self.assertTrue(plan["meta"]["degraded"])
        self.assertIn("AMAP_TIMEOUT", str(plan["meta"]["warnings"]))
        self.assertIn("高德参考", markdown(plan))
        self.assertEqual(trace["counts"]["partial"], 1)

    async def test_route_failure_keeps_prior_data(self):
        self.fail_tools({ROUTE: 2})
        plan, trace = await self.run_plan()
        self.assertTrue(plan["weather_info"])
        self.assertIn("估算，待核实", markdown(plan))
        self.assertEqual(trace["counts"]["map_retries"], 1)
        self.assertEqual([k for k, _ in self.gw.calls].count(SEARCH), 1)

    async def test_max_retries_and_counters(self):
        self.fail_tools({SEARCH: 1, WEATHER: 1, ROUTE: 1})
        plan, trace = await self.run_plan()
        self.assertEqual(trace["counts"]["map_calls"], 5)
        self.assertEqual(trace["counts"]["map_retries"], 2)
        self.assertTrue(plan["meta"]["degraded"])

    async def test_never_retries_terminal_or_budget(self):
        for error in ("INVALID_USER_KEY", DAILY_LIMIT):
            self.gw.errors = [error]
            with self.assertRaises(PlanningFailed) as ctx:
                await self.run_plan()
            self.assertEqual(ctx.exception.code, error)
        self.assertEqual(len(self.gw.calls), 2)

    async def test_retry_never_breaks_tool_budget(self):
        self.fail_tools({SEARCH: 2})
        with patch.dict(os.environ, TRAVEL_TOOL_LIMIT="1"), self.assertRaises(PlanningFailed) as ctx:
            await self.run_plan()
        self.assertEqual(ctx.exception.code, "AMAP_TIMEOUT")
        self.assertEqual(len(self.gw.calls), 1)
        self.assertNotIn("map_retries", ctx.exception.trace["counts"])

    async def test_resume_only_same_plan_in_session(self):
        self.state["client_id"] = "alpha"
        self.model_status = 503
        with self.assertRaises(PlanningFailed):
            await self.run_plan()
        self.model_status = 200
        _, trace = await self.run_plan()
        self.assertEqual(trace["counts"]["map_reused"], 1)
        self.assertNotIn("pending_searches", self.state)
        self.assertEqual([k for k, _ in self.gw.calls].count(SEARCH), 1)

    async def test_force_expiry_account_or_request_change(self):
        for key in ("force", "expired", "other", "changed"):
            self.state = {}
            self.model_status = 503
            with self.assertRaises(PlanningFailed):
                await self.run_plan()
            if key == "expired":
                fingerprint, at, items = self.state["pending_searches"]
                self.state["pending_searches"] = (fingerprint, at - 301, items)
            if key == "other":
                self.state["client_id"] = "beta"
            if key == "changed":
                self.spec = replace(self.spec, people=2)
            self.model_status = 200
            _, trace = await self.run_plan(force=key == "force")
            self.assertNotIn("map_reused", trace["counts"])

    def test_performance_counts(self):
        rows = [
            dict(event="finish", mode="online", code=code, ms=ms, metrics=metrics)
            for code, ms, metrics in [
                ("OK", 2, {"plan_reused": 1}),
                ("OK", 400, {"map_retries": 1}),
                ("OK", 140, {"partial": 1}),
                ("CAPACITY", 0, {}),
                ("AMAP_TIMEOUT", 99, {}),
            ]
        ]
        report = next(iter(aggregate(rows).values()))
        self.assertEqual(report["提交"], 3)
        self.assertEqual(report["成功率%"], 66.67)
        self.assertEqual(report["成功P95毫秒"], 400)
        self.assertEqual(report["成功P50毫秒"], 140)
        self.assertEqual(report["重试后返回行程"], 1)
        self.assertEqual(report["含未完成地图查询的行程"], 1)
