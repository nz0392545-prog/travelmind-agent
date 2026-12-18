"""统一的服务配置。只从项目 .env 和进程环境读取，系统变量优先。"""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
URL_KEYS = (
    "AMAP_MCP_URL",
    "TRAVEL_MCP_URL",
    "MCP_URL",
    "BAILIAN_MCP_URL",
    "DASHSCOPE_MCP_URL",
    "MCP_AMAP_URL",
    "AMAP_MCP_SERVER_URL",
    "MCP_SERVER_URL",
)
DEFAULT_MCP = "https://dashscope.aliyuncs.com/api/v1/mcps/amap-maps/mcp"


class SetupError(ValueError):
    """可安全展示的本地配置错误。"""


def setting(name, default, low, high):
    try:
        value = int(os.getenv(name, "").strip() or default)
        if low <= value <= high:
            return value
    except ValueError:
        pass
    raise SetupError(f"{name} 须为 {low} 到 {high} 之间的整数。")


def validate_url(url):
    try:
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.netloc == parts.hostname
            and re.fullmatch(
                r"dashscope\.aliyuncs\.com|[a-z0-9-]+\.[a-z0-9-]+\.maas\.aliyuncs\.com", parts.netloc
            )
            and parts.path.rstrip("/") == "/api/v1/mcps/amap-maps/mcp"
            and not parts.query
            and not parts.fragment
            and not any(c.isspace() for c in url)
        ):
            return url.rstrip("/")
    except ValueError:
        pass
    raise SetupError("请将百炼高德服务的 HTTPS 地址完整填入 AMAP_MCP_URL，应以 /amap-maps/mcp 结尾。")


def secret(key):
    value = os.getenv(key, "").strip()
    if not re.fullmatch(r"[!-~]{12,256}", value) or "replace" in value.lower():
        raise SetupError(f"请检查 .env 的 {key}，保存后重启服务。")
    return value


class Config:
    @property
    def api_key(self):
        return secret("DASHSCOPE_API_KEY")

    @property
    def mcp_url(self):
        return validate_url(
            next((os.environ[k].strip() for k in URL_KEYS if os.getenv(k, "").strip()), DEFAULT_MCP)
        )

    @property
    def deadline(self):
        return setting("TRAVEL_TIMEOUT", 120, 15, 300)

    def model_options(self):
        provider = os.getenv("TRAVEL_MODEL_PROVIDER", "dashscope").strip().lower()
        if provider not in ("deepseek", "dashscope"):
            raise SetupError("TRAVEL_MODEL_PROVIDER 请选择 deepseek 或 dashscope。")
        deep = provider == "deepseek"
        name = os.getenv("TRAVEL_MODEL", "").strip() or ("deepseek-v4-flash" if deep else "qwen3-max")
        if not re.fullmatch(r"[\w.-]{1,80}", name, re.ASCII) or (
            deep and not name.startswith("deepseek-")
        ):
            raise SetupError("请检查 TRAVEL_MODEL 与模型服务商是否匹配。")
        options = {
            "api_key": secret("DEEPSEEK_API_KEY") if deep else self.api_key,
            "base_url": "https://api.deepseek.com"
            if deep
            else "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": name,
            "timeout": min(70, self.deadline),
            "max_retries": 0,
            "max_tokens": setting("TRAVEL_MAX_OUTPUT", 4800, 512, 8192),
        }
        if deep and name != "deepseek-reasoner":
            options["extra_body"] = {"thinking": {"type": "disabled"}}
        return options

    def check(self):
        _ = self.api_key, self.mcp_url
        self.model_options()
        self.limits()

    def limits(self):
        return {
            "per_account": setting("TRAVEL_ACCOUNT_PLANS", 10, 1, 5000),
            "workers": setting("TRAVEL_CONCURRENCY", 3, 1, 50),
            "daily": setting("TRAVEL_DAILY_MODEL_CALLS", 100, 1, 100000),
            "tools": setting("TRAVEL_TOOL_LIMIT", 16, 1, 50),
            "interval": setting("AMAP_INTERVAL_MS", 1100, 100, 60000) / 1000,
        }


CONFIG = Config()
