"""在 PyCharm 中右键运行此文件，离线查看自动重规划。"""

import asyncio
import json
from datetime import date, timedelta

from demo import DemoPlanner
from harness import run_with_replan
from render import format_plan_cli


async def main():
    start = date.today()
    end = start + timedelta(days=1)
    print("杭州两日游 · 离线演示，第一次故意把总预算多写 100 元")
    planner = DemoPlanner(start, end)
    plan = await run_with_replan(planner, "杭州两日游", start, end)
    print(format_plan_cli(json.dumps(plan, ensure_ascii=False)))


if __name__ == "__main__":
    asyncio.run(main())
