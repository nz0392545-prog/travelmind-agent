import secrets
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import accounts
from coordination import Coordinator, LocalStore, ServiceBusy


def open_page():
    return AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=20).run()


def login(page, name, password):
    page.text_input[0].set_value(name)
    page.text_input[1].set_value(password)
    page.button[0].click().run()
    return page


class InviteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(accounts, "DIRECTORY", self.root))
        self.secret = secrets.token_urlsafe(24)
        accounts.manage("create", "demo01", self.secret)

    def test_no_default_credentials(self):
        with patch.object(accounts, "DIRECTORY", self.root / "empty"):
            a = login(open_page(), "demo01", self.secret)
            self.assertFalse(a.radio)
            self.assertTrue(a.error)
            self.assertEqual(accounts.active_count(), 0)
            self.assertNotIn("_login", a.session_state)

    def test_password_storage(self):
        accounts.manage("create", "demo02", self.secret)
        with accounts.connection() as db:
            rows = db.execute("SELECT digest,salt FROM users").fetchall()
        self.assertNotEqual(rows[0][0], rows[1][0])
        self.assertNotIn(self.secret.encode(), (self.root / "accounts.sqlite").read_bytes())
        with self.assertRaises(ValueError):
            accounts.manage("create", "demo03", "short")

    def test_reset_disable_revoke(self):
        old = accounts.authenticate("DEMO01", self.secret)
        self.assertTrue(old)
        accounts.manage("disable", "demo01")
        self.assertIsNone(accounts.validate(old))
        self.assertIsNone(accounts.authenticate("demo01", self.secret))
        new = secrets.token_urlsafe(24)
        accounts.manage("reset", "demo01", new)
        self.assertIsNone(accounts.validate(old))
        self.assertIsNone(accounts.authenticate("demo01", self.secret))
        self.assertEqual(accounts.authenticate("demo01", new).uid, old.uid)

    def test_expiry(self):
        session = accounts.authenticate("demo01", self.secret)
        self.assertIsNone(accounts.validate(replace(session, last=session.last - 1801)))
        self.assertIsNone(accounts.validate(replace(session, started=session.started - 28801)))

    def test_throttle(self):
        with patch("accounts.derive", return_value=b"incorrect") as calls:
            for _ in range(5):
                self.assertIsNone(accounts.authenticate("demo01", "wrong"))
            with self.assertRaises(accounts.TemporarilyBusy):
                accounts.authenticate("demo01", self.secret)
            self.assertEqual(calls.call_count, 5)

    def test_login_logout(self):
        page = open_page()
        self.assertFalse(page.radio)
        page = login(page, "demo01", "incorrect")
        self.assertTrue(page.error)
        self.assertFalse(page.radio)
        page = login(page, "demo01", self.secret)
        self.assertTrue(page.radio)
        page.button[1].click().run()
        self.assertIn("plan_data", page.session_state)
        page.button[0].click().run()
        self.assertNotIn("plan_data", page.session_state)
        self.assertNotIn("client_id", page.session_state)
        self.assertFalse(page.radio)
        self.assertFalse(page.exception)

    def test_ui_fails_closed(self):
        page = login(open_page(), "demo01", self.secret)
        with patch("accounts.validate", side_effect=sqlite3.OperationalError("private")):
            page.run()
        self.assertFalse(page.radio)
        self.assertTrue(page.error)
        self.assertNotIn("private", page.error[0].value)
        self.assertNotIn("_login", page.session_state)

    def test_ui_disable(self):
        page = login(open_page(), "demo01", self.secret)
        accounts.manage("disable", "demo01")
        page.button[1].click().run()
        self.assertFalse(page.radio)
        self.assertNotIn("plan_data", page.session_state)

    def test_identity_limits_shared(self):
        db = Coordinator(LocalStore(self.root / "slots.sqlite"), "checks")
        user1 = accounts.authenticate("demo01", self.secret).uid
        user2 = accounts.authenticate("demo01", self.secret).uid
        with patch.dict("os.environ", {"TRAVEL_ACCOUNT_PLANS": "1"}):
            with db.admission(user1, 3, 30):
                with self.assertRaises(ServiceBusy):
                    with db.admission(user2, 3, 30):
                        self.fail()
            with self.assertRaisesRegex(ServiceBusy, "今日"):
                with db.admission(user2, 3, 30):
                    self.fail()
            with db.admission("different", 3, 30):
                pass


class ParallelStoreTests(unittest.TestCase):
    def test_six_threads_sharing_three_slots(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        with tempfile.TemporaryDirectory() as temp:
            control = Coordinator(LocalStore(Path(temp) / "test.sqlite"), "test")
            start = Barrier(6, timeout=10)
            finish = Barrier(6, timeout=10)

            def submit(i):
                start.wait()
                try:
                    with control.admission(str(i), 3, 120):
                        finish.wait()
                        return True
                except ServiceBusy:
                    finish.wait()
                    return False

            with ThreadPoolExecutor(max_workers=6) as pool:
                self.assertEqual(sum(pool.map(submit, range(6))), 3)
            with control.admission("after", 3, 120):
                pass
