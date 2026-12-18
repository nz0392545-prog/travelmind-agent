"""执行规划、检查结果、反馈错误。只对输出校验失败进行重规划。"""

import asyncio

from trip_check import OutputError, parse_final, verify


def check_display_fields(plan):
    def records(items):
        return isinstance(items, list) and all(isinstance(item, dict) for item in items)

    for index, day in enumerate(plan["days"]):
        day["day_index"] = index
        if not isinstance(day.get("hotel", {}), dict):
            raise OutputError("无住宿时请使用空对象表示酒店")
        if not records(day.get("attractions")) or not day["attractions"]:
            raise OutputError("每天至少需要一个景点对象")
        if not records(day.get("meals", [])):
            raise OutputError("餐饮应为对象列表")
        if any(not isinstance(item.get("type", ""), str) for item in day.get("meals", [])):
            raise OutputError("餐饮类型必须是字符串")
    weather = plan.get("weather_info", [])
    if not records(weather) or any(
        not isinstance(item.get("date"), str) or not isinstance(item.get("day_weather"), str)
        for item in weather
    ):
        raise OutputError("天气记录应包含日期和天气文本，缺少数据时请返回空列表")
    if not isinstance(plan.get("overall_suggestions", ""), str):
        raise OutputError("建议应为字符串")


class ValidationFailure(ValueError):
    pass


async def run_with_replan(planner, prompt, start, end, report=print, *, finalize=None, attempts=3):
    from telemetry import CURRENT

    trace = CURRENT.get()
    instruction = prompt
    for attempt in range(1, attempts + 1):
        report(f"第 {attempt} 次规划")
        if trace:
            trace.counts["rounds"] += 1
            trace.event("round")
        # 调用失败不触发内容纠错。在线总时限由 service.execute 覆盖所有轮次。
        raw = await asyncio.wait_for(planner.invoke(instruction), timeout=90)
        try:
            plan = parse_final(raw)
            if finalize:
                plan = await finalize(plan)
            verify(plan, start, end)
            check_display_fields(plan)
        except OutputError as error:
            report(f"校验失败，{error}")
            if trace:
                trace.counts["invalid"] += 1
                trace.event("validation", "INVALID_PLAN")
            if attempt == attempts:
                raise ValidationFailure(str(error)) from None
            instruction = f"{prompt} 请修正以下问题并重新输出完整行程。{error}"
        else:
            report("日期、展示字段及预算加总校验通过")
            return plan
