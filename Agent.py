"""在线命令行入口，沿用网页的配额、超时、校验和日志策略。"""

import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta

from coordination import CST
from render import format_plan_cli
from request_spec import TripRequest
from service import PlanningFailed, execute


def main():
    parser = argparse.ArgumentParser(description="TravelMind 在线规划，会消耗地图与模型额度")
    parser.add_argument("city", help="一个城市名")
    parser.add_argument("--days", type=int, choices=range(1, 8), default=1)
    parser.add_argument("--people", type=int, default=1)
    parser.add_argument("--budget", type=int, default=0)
    parser.add_argument("--no-stream", action="store_true", help="只显示最终结果")
    args = parser.parse_args()
    start = datetime.now(CST).date()
    spec = TripRequest(
        args.city, start, start + timedelta(days=args.days - 1), people=args.people, cap=args.budget
    )
    try:
        plan, trace = asyncio.run(execute(spec, False, {}, None if args.no_stream else print))
    except PlanningFailed as error:
        print("未完成", error, error.trace["id"])
        return 1
    print(format_plan_cli(json.dumps(plan, ensure_ascii=False)))
    print("生成时间", plan["meta"]["generated"], "请求编号", trace["id"])
    print(plan["meta"]["notice"])
    for issue in plan["meta"]["warnings"]:
        print(issue)
    return 0


if __name__ == "__main__":
    sys.exit(main())
