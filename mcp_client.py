"""MCP 只加载允许的查询工具。缓存工具描述和无状态适配器，不缓存会话或用户数据。"""

import asyncio
import threading
import time
from hashlib import sha256

from langchain_mcp_adapters.client import MultiServerMCPClient

from amap_limits import READ_ONLY_TOOLS, AmapToolLimiter, check_cooldown, discover_tools
from config import CONFIG
from coordination import coordinator

_LOCK = threading.Lock()
_CACHE = {}
_amap_limiter = AmapToolLimiter()


class McpClientManager:
    async def get_all_tools(self):
        url, key = CONFIG.mcp_url, CONFIG.api_key
        check_cooldown(coordinator())
        identity = sha256((url + "\0" + key).encode()).digest()
        while not _LOCK.acquire(blocking=False):
            await asyncio.sleep(0.08)
        try:
            cached = _CACHE.get(identity)
            if cached and time.monotonic() < cached[0]:
                return list(cached[1])
            client = MultiServerMCPClient(
                {
                    "amap-server": {
                        "transport": "streamable_http",
                        "url": url,
                        "headers": {"Authorization": f"Bearer {key}"},
                    }
                },
                tool_interceptors=[_amap_limiter],
            )
            tools = await discover_tools(client.get_tools)
            allowed = [t for t in tools if t.name in READ_ONLY_TOOLS]
            if allowed:
                _CACHE.clear()
                _CACHE[identity] = (time.monotonic() + 600, tuple(allowed))
            return allowed
        finally:
            _LOCK.release()

    @classmethod
    def reset(cls):
        _CACHE.clear()
