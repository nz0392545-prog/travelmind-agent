"""隔离的部署文件检查，永不访问系统服务、真实账号或公网。"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy import health, prepare_https, upgrade


class Deployment(unittest.TestCase):
    def test_site_generation(self):
        files = prepare_https.site_files("Tm.MY-Site.cn")
        self.assertIn("TRAVELMIND_HOST=tm.my-site.cn", files["site.conf"])
        self.assertIn("TRAVELMIND_PORT=443", files["site.conf"])
        self.assertIn("tm.my-site.cn {", files["Caddyfile"])
        self.assertIn("reverse_proxy 127.0.0.1:8501", files["Caddyfile"])
        self.assertIn("no-store", files["Caddyfile"])
        for invalid in [
            "http://foo.cn",
            "foo.cn/app",
            "0.0.0.0",
            "*.site.cn",
            "x.cn\n}",
            "travel.example.com",
            "localhost",
            "www.cn:80",
            "xn--.cn",
        ]:
            with self.assertRaises(ValueError):
                prepare_https.site_files(invalid)

    def test_private_defaults(self):
        unit = (Path(__file__).parent / "deploy/travelmind.service").read_text("utf-8")
        self.assertIn("User=travelmind", unit)
        self.assertIn("Restart=on-failure", unit)
        self.assertIn("deploy/health.py", unit)
        self.assertIn("--server.address=127.0.0.1", unit)
        self.assertIn("Environment=TRAVELMIND_HOST=127.0.0.1", unit)
        self.assertNotIn("example.com", unit)

    def test_health_rejects_public_listener(self):
        for endpoints in (["0.0.0.0:8501"], ["127.0.0.1:8501", "[::]:8501"]):
            with (
                patch.object(health, "listeners", return_value=endpoints),
                self.assertRaises(RuntimeError),
            ):
                health.wait_ready(timeout=1)

    def test_health_only_accepts_ok(self):
        with (
            patch.object(health, "listeners", return_value=["127.0.0.1:8501"]),
            patch.object(health.http.client, "HTTPConnection") as client,
        ):
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"ok"
            health.wait_ready()
            client.return_value.request.assert_called_once_with("GET", "/_stcore/health")
            response.read.return_value = b"login page"
            with (
                patch.object(health.time, "monotonic", side_effect=[1, 1, 50]),
                patch.object(health.time, "sleep"),
                self.assertRaises(RuntimeError),
            ):
                health.wait_ready()


@unittest.skipUnless(os.name == "posix", "Linux 文件升级检查")
class UpgradeTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = root / "app"
        self.source = root / "source"
        self.backup = root / "backup"
        self.backup.mkdir()
        for folder in (self.target, self.source):
            (folder / "deploy").mkdir(parents=True)
        (self.target / "app.py").write_bytes(b"prior")
        (self.target / ".env").write_bytes(b"private")
        (self.target / ".runtime").mkdir()
        (self.target / ".runtime/accounts.sqlite").write_bytes(b"accounts")
        self.files = {}
        for name in ("app.py", "travel_weather.py", "deploy/travelmind.service"):
            (self.source / name).write_bytes(b"new")
            self.files[name] = dict(
                old=upgrade.digest(self.target / name), new=upgrade.digest(self.source / name)
            )
        self.unit = root / "travelmind.service"
        self.enterContext(patch.multiple(upgrade, APP=self.target, SOURCE=self.source, UNIT=self.unit))
        self.fail_start = False
        self.enterContext(patch.object(upgrade, "run", self.safe_run))

    def safe_run(self, *cmd, **kw):
        if cmd[0] in ("cp", "install"):
            # 仅复制到本测试目录，服务命令均由本函数模拟。
            self.assertTrue(Path(cmd[-1]).is_relative_to(self.target.parent))
            shutil.copy2(cmd[-2], cmd[-1])
        elif cmd[:2] == ("systemctl", "start") and self.fail_start:
            raise subprocess.CalledProcessError(1, cmd)
        elif cmd[0] not in ("systemctl", "runuser"):
            self.fail("未预期的调用")

    def restored(self):
        self.assertFalse(self.unit.exists())
        self.assertEqual((self.target / "app.py").read_bytes(), b"prior")
        self.assertFalse((self.target / "travel_weather.py").exists())
        self.assertEqual((self.target / ".env").read_bytes(), b"private")
        self.assertEqual((self.target / ".runtime/accounts.sqlite").read_bytes(), b"accounts")
        self.assertFalse((self.backup / ".env").exists())

    def test_install_rollback(self):
        upgrade.install_files(self.files, self.backup)
        self.assertEqual((self.target / "app.py").read_bytes(), b"new")
        self.assertTrue(self.unit.exists())
        upgrade.rollback(self.files, self.backup)
        self.restored()

    def test_start_failure_auto_restore(self):
        self.fail_start = True
        with self.assertRaises(subprocess.CalledProcessError):
            upgrade.install_files(self.files, self.backup)
        self.restored()

    def test_protect_changed_files(self):
        upgrade.install_files(self.files, self.backup)
        (self.target / "app.py").write_bytes(b"local edit")
        with self.assertRaises(ValueError):
            upgrade.rollback(self.files, self.backup)
        self.assertEqual((self.target / "app.py").read_bytes(), b"local edit")
        self.assertTrue(self.unit.exists())
