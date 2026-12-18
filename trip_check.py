"""旅行计划校验。只用 Python 标准库，便于离线测试。"""

import json
from datetime import timedelta
from decimal import Decimal


class OutputError(ValueError):
    pass


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise OutputError("请勿重复输出同一字段")
    return result


def reject_constant(_):
    raise OutputError("JSON 不能包含非有限数字")


def trip_days(start, end):
    if end < start:
        raise OutputError("结束日期不能早于开始日期")
    return (end - start).days + 1


def parse_final(text):
    if not isinstance(text, str):
        raise OutputError("规划器返回的内容不是文本")
    if len(text) > 96000:
        raise OutputError("行程过长，请精简")
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text[3:-3].strip().removeprefix("json").strip()
    try:
        plan = json.loads(text, object_pairs_hook=unique_keys, parse_constant=reject_constant)
    except (ValueError, RecursionError) as error:
        raise OutputError("最终回复需要只包含一个完整的行程 JSON") from error
    if not isinstance(plan, dict):
        raise OutputError("行程必须是 JSON 对象")
    return plan


def verify(plan, start, end):
    expected = [(start + timedelta(days=i)).isoformat() for i in range(trip_days(start, end))]
    if plan.get("start_date") != expected[0] or plan.get("end_date") != expected[-1]:
        raise OutputError("行程起止日期与请求不一致")
    days = plan.get("days")
    if not isinstance(days, list) or not all(isinstance(day, dict) for day in days):
        raise OutputError("缺少有效的每日行程")
    if [day.get("date") for day in days] != expected:
        raise OutputError("每日行程须按日期排列，不能漏天或重复")
    budget = plan.get("budget")
    if not isinstance(budget, dict):
        raise OutputError("缺少预算信息")
    amounts = []
    for key in ("total_attractions", "total_hotels", "total_meals", "total_transportation", "total"):
        value = budget.get(key)
        if type(value) not in (int, float) or not Decimal(str(value)).is_finite() or value < 0:
            raise OutputError(f"预算字段 {key} 必须是非负数")
        amounts.append(Decimal(str(value)))
    if sum(amounts[:4]) != amounts[4]:
        raise OutputError(f"四项费用合计 {sum(amounts[:4])} 元，与总预算 {amounts[4]} 元不符")
