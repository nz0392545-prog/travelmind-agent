import os
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from config import SetupError
from preflight import check_settings, online_check, restricted


class ReleaseChecks(unittest.TestCase):
    def test_defaults(self):
        data = tomllib.loads((Path(__file__).parent / ".streamlit/config.toml").read_text("utf-8"))
        self.assertTrue(all(check_settings(data).values()))
        for key, bad in (
            ("enableCORS", False),
            ("enableXsrfProtection", False),
            ("address", "0.0.0.0"),
            ("enableStaticServing", True),
            ("maxUploadSize", 500),
        ):
            self.assertFalse(
                all(check_settings(dict(data, server={**data["server"], key: bad})).values())
            )
        self.assertFalse(all(check_settings({}).values()))

    def test_online_no_network(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "dummy_secret_for_local_tests"}, clear=True):
            self.assertFalse(online_check())
            os.environ["AMAP_MCP_URL"] = (
                "https://demo.cn-beijing.maas.aliyuncs.com/api/v1/mcps/amap-maps/mcp"
            )
            self.assertTrue(online_check())
            os.environ["AMAP_MCP_URL"] = "http://example.invalid"
            with self.assertRaises(SetupError):
                online_check()

    @unittest.skipUnless(os.name == "posix", "Linux 权限检查")
    def test_permissions(self):
        with TemporaryDirectory() as folder:
            secret = Path(folder) / "key"
            secret.touch(mode=0o600)
            self.assertTrue(restricted(secret, 0o037))
            secret.chmod(0o644)
            self.assertFalse(restricted(secret, 0o037))
