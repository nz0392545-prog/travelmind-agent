import unittest
from datetime import date
from unittest.mock import AsyncMock

from demo import DemoPlanner
from harness import run_with_replan


class HarnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_replan(self):
        today = date.today()
        planner = DemoPlanner(today, today)
        planner.invoke = AsyncMock(wraps=planner.invoke)
        plan = await run_with_replan(planner, "杭州", today, today, lambda line: None)
        self.assertEqual(planner.calls, 2)
        self.assertIn("不符", planner.invoke.call_args.args[0])
        self.assertEqual(plan["budget"]["total"], 70)

    async def test_stop(self):
        today = date.today()
        planner = AsyncMock()
        planner.invoke.return_value = "bad"
        with self.assertRaises(ValueError):
            await run_with_replan(planner, "杭州", today, today, lambda line: None)
        self.assertEqual(planner.invoke.await_count, 3)
