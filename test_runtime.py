import asyncio
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import accounts
from amap_limits import DAILY_LIMIT, AmapToolLimiter
from config import SetupError, validate_url
from coordination import Coordinator, LocalStore, ServiceBusy, StoreDown
from export_plan import plain
from import_config import import_old
from schedule import PlanError, cents, opening
from test_accounts import login, open_page
from test_reliability import FAKE, SEARCH, Harness
from trip_check import OutputError, parse_final


class RuntimeChecks(Harness, unittest.TestCase):
    def test_isolation(self):
        others = Coordinator(LocalStore(self.root / "control.sqlite"), "test")
        with self.shared.admission("alpha", 2, 30):
            with self.assertRaises(ServiceBusy):
                with others.admission("alpha", 2, 30):
                    self.fail()
            with others.admission("beta", 2, 30):
                with self.assertRaises(ServiceBusy):
                    with self.shared.admission("gamma", 2, 30):
                        self.fail()
        with others.admission("gamma", 2, 30):
            pass

    def test_abandoned_lease(self):
        self.shared.op("claim", "job", "old", 0.01)
        time.sleep(0.03)
        self.assertTrue(self.shared.op("claim", "job", "new", 15))
        self.shared.op("release", "job", "old")
        self.assertEqual(self.shared.op("get", "job"), "new")

    def test_unavailable_coordination_fails_closed(self):
        with patch.object(self.shared.store, "claim", side_effect=ConnectionError(FAKE)):
            with self.assertRaises(StoreDown) as exc:
                self.shared.op("claim", "user", "id", 30)
            self.assertNotIn(FAKE, str(exc.exception))

    def test_two_loops_one_amap_lease(self):
        times = []
        barrier = threading.Barrier(2)

        async def handler(request):
            times.append(("start", time.monotonic()))
            await asyncio.sleep(0.02)
            times.append(("end", time.monotonic()))

        def work(i):
            other = Coordinator(LocalStore(self.root / "control.sqlite"), "test")
            limiter = AmapToolLimiter(interval=0.15, shared=other)
            barrier.wait(timeout=5)
            asyncio.run(limiter(SimpleNamespace(name=SEARCH), handler))

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(work, range(2)))
        self.assertEqual([k for k, _ in times], ["start", "end"] * 2)
        self.assertGreaterEqual(times[2][1] - times[0][1], 0.14)

    def test_configuration_migration(self):
        target = self.root / "new"
        target.mkdir()
        url = "https://workspace.cn-beijing.maas.aliyuncs.com/api/v1/mcps/amap-maps/mcp"
        (self.root / ".env").write_text(
            "DASHSCOPE_API_KEY=" + FAKE + "\nUNRELATED=abc", encoding="utf-8"
        )
        (self.root / "config.py").write_text(f"raise Exception()\nmcp_url='{url}'", encoding="utf-8")
        import_old(self.root, target)
        out = (target / ".env").read_text(encoding="utf-8")
        self.assertIn(url, out)
        self.assertNotIn("UNRELATED", out)
        with self.assertRaises(SetupError):
            import_old(self.root, target)

    def test_allowlist(self):
        for host in (
            "evil.invalid",
            "dashscope.aliyuncs.com.evil.invalid",
            "user@dashscope.aliyuncs.com",
        ):
            with self.assertRaises(SetupError):
                validate_url(f"https://{host}/api/v1/mcps/amap-maps/mcp")

    def test_json_and_amounts(self):
        for raw in ('{"a":1,"a":2}', '{"m":NaN}', "[" * 2000):
            with self.assertRaises(OutputError):
                parse_final(raw)
        for value in (0.001, float("nan"), True, -1, "60", None):
            with self.assertRaises(PlanError):
                cents(value)
        self.assertEqual(cents(5.15), 515)
        self.assertEqual(opening("9:30-18:00"), (570, 1080))
        self.assertIsNone(opening("周三 08:00-17:00"))

    def test_markdown(self):
        text = plain("![bad](test) <script>\n# unsafe")
        self.assertNotIn("![", text)
        self.assertNotIn("<script>", text)
        self.assertNotIn("\n", text)

    def page(self):
        self.enterContext(patch.object(accounts, "DIRECTORY", self.root))
        accounts.manage("create", "test01", FAKE)
        return login(open_page(), "test01", FAKE)

    def test_page_demo(self):
        a = self.page()
        a.button[1].click().run()
        self.assertFalse(a.exception)
        self.assertEqual(a.session_state["plan_data"]["budget"]["total"], 70)
        self.assertTrue(any(m.value.startswith('<a class="tm-download"') for m in a.markdown))
        self.assertIn("离线示例 · 1 天", "".join(m.value for m in a.markdown))
        self.assertFalse(self.gw.calls)
        self.assertFalse(self.model_messages)

    def test_page_online_cache_and_switch(self):
        a = self.page()
        a.radio[0].set_value("在线规划").run()
        self.assertTrue(a.button[1].disabled)
        a.text_input[0].set_value("合肥").run()
        a.button[1].click().run()
        self.assertFalse(a.exception)
        self.assertEqual(a.session_state["plan_data"]["city"], "合肥")
        a.button[1].click().run()
        self.assertTrue(a.info)
        self.assertEqual(len(self.model_messages), 1)
        a.text_input[0].set_value("北京").run()
        self.assertFalse(any(m.value.startswith('<a class="tm-download"') for m in a.markdown))

    def test_page_daily_fallback(self):
        self.gw.errors = [DAILY_LIMIT]
        a = self.page()
        a.radio[0].set_value("在线规划").run()
        a.text_input[0].set_value("合肥").run()
        a.button[1].click().run()
        self.assertIn(DAILY_LIMIT, a.warning[0].value)
        a.button[2].click().run()
        self.assertEqual(a.radio[0].value, "离线演示")
        self.assertFalse(any(m.value.startswith('<a class="tm-download"') for m in a.markdown))

    def test_city_cover(self):
        from hero_images import destination_cover

        for city in ["合肥", "杭州市", "三亚", "上海", "北京", "成都"]:
            with self.subTest(city=city):
                cover = destination_cover(city, lambda _: self.fail("本地封面不应访问网络"))
                self.assertIn(city[:2], cover.credit)
                self.assertTrue(cover.data_uri.startswith("data:image/"))
