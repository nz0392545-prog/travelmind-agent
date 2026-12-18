"""Rate limiting and safe error handling for the Amap MCP connection."""

import asyncio
import json
import random
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import httpx
from mcp.shared.exceptions import McpError

from config import CONFIG
from coordination import ServiceBusy, coordinator
from telemetry import CURRENT

DAILY_LIMIT = "USER_DAILY_QUERY_OVER_LIMIT"
QPS_LIMITS = frozenset(
    {
        "CUQPS_HAS_EXCEEDED_THE_LIMIT",
        "CKQPS_HAS_EXCEEDED_THE_LIMIT",
        "CQPS_HAS_EXCEEDED_THE_LIMIT",
        "USER_QPS_HAS_EXCEEDED_THE_LIMIT",
        "QPS_HAS_EXCEEDED_THE_LIMIT",
    }
)
AUTH_ERRORS = frozenset(
    {
        "INVALID_USER_KEY",
        "INVALID_USER_SCODE",
        "INVALID_USER_SIGNATURE",
        "USERKEY_PLAT_NOMATCH",
        "INVALID_USER_IP",
        "INVALID_USER_DOMAIN",
        "INSUFFICIENT_PRIVILEGES",
    }
)
READ_ONLY_TOOLS = frozenset(
    {
        "maps_text_search",
        "maps_search_detail",
        "maps_weather",
        "maps_direction_walking",
        "maps_direction_driving",
        "maps_direction_transit_integrated",
        "maps_direction_walking_by_address",
        "maps_direction_driving_by_address",
        "maps_direction_transit_integrated_by_address",
    }
)
ERROR_MESSAGES = {
    "budget": "本次地图调用次数已到项目设定的上限，请缩短行程。",
    "tool": "地图工具未能提供所需数据，请更换关键词或稍后再试。",
    "daily": "高德地图今日调用额度已用完。额度恢复后再试。",
    "qps": "高德地图请求仍过于频繁。请稍等片刻后再试。",
    "gateway_limit": "地图网关返回限流。请稍等片刻后再试。",
    "auth": "地图服务鉴权或权限检查失败。请核对百炼服务的开通状态、Key 和调用权限。",
    "endpoint": "未找到地图 MCP 服务。请核对百炼控制台的服务地址、地域和工作空间。",
    "timeout": "地图服务响应超时。请稍后再试。",
    "unavailable": "暂时无法连接地图服务，或地图服务发生异常。请稍后再试。",
}


@dataclass(frozen=True)
class AmapIssue:
    kind: str
    code: str


class AmapServiceError(RuntimeError):
    """An Amap failure safe to show without a raw response or credentials."""

    def __init__(self, issue: AmapIssue):
        self.issue = issue
        super().__init__(issue.code)


@dataclass
class _PlanningScope:
    issue: AmapIssue | None = None
    calls: int = 0
    retries: int = 0
    until: float = float("inf")


_scope: ContextVar[_PlanningScope | None] = ContextVar("amap_planning_scope", default=None)


@contextmanager
def amap_planning_scope(deadline=None):
    """Share the first terminal map failure across one planning request's tasks."""
    until = time.monotonic() + deadline if deadline is not None else float("inf")
    token = _scope.set(_PlanningScope(until=until))
    try:
        yield
    finally:
        _scope.reset(token)


def remaining_seconds():
    scope = _scope.get()
    return scope.until - time.monotonic() if scope else float("inf")


def retry_delay(issue, attempt, cooldown, timeout, max_calls=None):
    """每个只读操作最多重试一次，单次规划最多额外发出两次。"""
    transient = issue.kind in {"timeout", "qps"} or issue.code in {
        "AMAP_CONNECTION_ERROR",
        "MCP_SESSION_TERMINATED",
        "HTTP_502",
        "HTTP_503",
    }
    if attempt != 1 or not transient or issue.code == "AMAP_QUEUE_TIMEOUT":
        return None
    scope = _scope.get()
    delay = cooldown if issue.kind == "qps" else min(0.6, cooldown)
    delay += random.uniform(0, delay / 4)
    if scope:
        if scope.retries >= 2 or (max_calls is not None and scope.calls >= max_calls):
            return None
        if remaining_seconds() < delay + timeout + 3:
            return None
        scope.retries += 1
    return delay


async def discover_tools(operation, *, timeout=15, cooldown=0.6):
    """工具发现有独立计数，重试也计入整个请求的重试上限。"""
    try:
        return await call_amap(operation, timeout=timeout)
    except AmapServiceError as exc:
        delay = retry_delay(exc.issue, 1, cooldown, timeout)
        if delay is None:
            raise
        trace = CURRENT.get()
        if trace:
            trace.event("discovery_retry", exc.issue.code)
            trace.say("地图服务连接暂时中断，正在重新连接")
        await asyncio.sleep(delay)
        if trace:
            trace.counts["discovery_retries"] += 1
        return await call_amap(operation, timeout=timeout)


def _exception_chain(error):
    pending = [error]
    seen = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        if isinstance(current, BaseExceptionGroup):
            pending.extend(reversed(current.exceptions))
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        elif current.__context__ is not None and not current.__suppress_context__:
            pending.append(current.__context__)


def _provider_issue(value):
    codes = set(re.findall(r"[A-Z][A-Z0-9_]+", str(value)))
    if DAILY_LIMIT in codes:
        return AmapIssue("daily", DAILY_LIMIT)
    if codes & AUTH_ERRORS:
        return AmapIssue("auth", min(codes & AUTH_ERRORS))
    if codes & QPS_LIMITS:
        return AmapIssue("qps", min(codes & QPS_LIMITS))
    if "AMAP_TIMEOUT" in codes:
        return AmapIssue("timeout", "AMAP_TIMEOUT")
    return None


def _transport_issue(error):
    exceptions = list(_exception_chain(error))
    for item in exceptions:
        if isinstance(item, AmapServiceError):
            return item.issue
        issue = _provider_issue(item)
        if issue:
            return issue
        if isinstance(item, httpx.HTTPStatusError):
            status = item.response.status_code
            kind = {
                401: "auth",
                403: "auth",
                404: "endpoint",
                408: "timeout",
                429: "gateway_limit",
                504: "timeout",
            }.get(status)
            if kind:
                return AmapIssue(kind, f"HTTP_{status}")
            if 500 <= status < 600:
                return AmapIssue("unavailable", f"HTTP_{status}")
    for item in exceptions:
        if isinstance(item, (TimeoutError, httpx.TimeoutException)):
            return AmapIssue("timeout", "AMAP_TIMEOUT")
        if isinstance(item, (ConnectionError, httpx.TransportError)):
            return AmapIssue("unavailable", "AMAP_CONNECTION_ERROR")
        if isinstance(item, McpError) and item.error.message in {
            "Session terminated",
            "Connection closed",
        }:
            return AmapIssue("unavailable", "MCP_SESSION_TERMINATED")
    return None


def _result_issue(result):
    if getattr(result, "isError", False):
        return _provider_issue(result) or AmapIssue("tool", "MCP_TOOL_ERROR")

    # Some tools put Amap's business error in a JSON payload on a successful MCP response.
    payloads = [getattr(result, "structuredContent", None)]
    for block in getattr(result, "content", ()):
        raw = getattr(block, "text", "")
        if not raw.lstrip().startswith("{") and (issue := _provider_issue(raw)):
            return issue
        if raw.lstrip().startswith("{"):
            try:
                payloads.append(json.loads(raw))
            except (ValueError, RecursionError):
                continue
    for payload in payloads:
        if isinstance(payload, dict) and str(payload.get("status")) == "0":
            issue = _provider_issue(payload.get("info", ""))
            return issue or AmapIssue("tool", "AMAP_BUSINESS_ERROR")
    return None


def amap_failure_message(error):
    """Recognize failures already attributed to Amap, even inside task groups."""
    for item in _exception_chain(error):
        if isinstance(item, AmapServiceError):
            return f"{ERROR_MESSAGES[item.issue.kind]}（{item.issue.code}）"
    return None


async def call_amap(operation, *, timeout=20.0):
    """Apply a deadline to one upstream operation and sanitize known failures."""
    try:
        async with asyncio.timeout(timeout):
            return await operation()
    except Exception as error:
        issue = _transport_issue(error)
        if issue:
            raise AmapServiceError(issue) from None
        raise AmapServiceError(AmapIssue("unavailable", "MCP_ERROR")) from None


def check_cooldown(shared, tool=None):
    blocked = shared.op("get", "blocked")
    if not blocked and tool:
        blocked = shared.op("get", "blocked:" + tool)
    if blocked:
        kind, code = blocked.split(":", 1)
        raise AmapServiceError(AmapIssue(kind, code))


class AmapToolLimiter:
    """跨线程、进程或节点协调真实发出的请求。排队时可取消，网络调用有独立截止时间。"""

    def __init__(self, interval=None, cooldown=2.0, timeout=15, shared=None):
        self.interval, self.cooldown, self.timeout = interval, cooldown, timeout
        self.shared = shared

    async def __call__(self, request, handler):
        if request.name not in READ_ONLY_TOOLS:
            raise AmapServiceError(AmapIssue("tool", "TOOL_NOT_ALLOWED"))
        shared = self.shared or coordinator()
        limits = CONFIG.limits()
        interval = self.interval if self.interval is not None else limits["interval"]
        scope, trace = _scope.get(), CURRENT.get()
        delay = 0
        for attempt in (1, 2):
            if delay:
                await asyncio.sleep(delay)
            until = time.monotonic() + 25
            while True:
                if scope and scope.issue:
                    raise AmapServiceError(scope.issue)
                if scope and scope.calls >= limits["tools"]:
                    raise AmapServiceError(AmapIssue("budget", "AMAP_CALL_BUDGET"))
                if time.monotonic() >= until:
                    raise AmapServiceError(AmapIssue("timeout", "AMAP_QUEUE_TIMEOUT"))
                try:
                    with shared.lease("amap", self.timeout + 8):
                        check_cooldown(shared, request.name)
                        if not interval or shared.op("claim", "pacing", "1", interval):
                            if scope:
                                scope.calls += 1
                            if trace:
                                trace.counts["map_calls"] += 1
                                if attempt == 2:
                                    trace.counts["map_retries"] += 1
                                trace.event("map_start", tool=request.name)
                            try:
                                result = await call_amap(lambda: handler(request), timeout=self.timeout)
                                issue = _result_issue(result)
                            except AmapServiceError as error:
                                issue = error.issue
                            if not issue:
                                if trace:
                                    trace.event("map_end", tool=request.name)
                                return result
                            if trace:
                                trace.event("map_end", issue.code, request.name)
                            delay = retry_delay(
                                issue, attempt, self.cooldown, self.timeout, limits["tools"]
                            )
                            if delay is not None:
                                if trace:
                                    reason = {"qps": "短时限流", "timeout": "响应超时"}.get(
                                        issue.kind, "连接中断"
                                    )
                                    trace.say(f"地图{reason}，稍后自动重试一次")
                                if issue.kind == "qps":
                                    # 限流时保留租约。网络超时则先释放租约，其他请求可继续。
                                    await asyncio.sleep(delay)
                                    delay = 0
                                break
                            delay = {
                                "daily": 300,
                                "qps": 8,
                                "gateway_limit": 15,
                                "timeout": 5,
                                "unavailable": 8,
                            }.get(issue.kind)
                            # 天气或路线单项超时不应阻断其他工具。
                            local = issue.kind in {"timeout", "unavailable"}
                            if delay:
                                key = "blocked:" + request.name if local else "blocked"
                                shared.op("claim", key, issue.kind + ":" + issue.code, delay)
                            if scope and not local and issue.kind != "tool":
                                scope.issue = issue
                            raise AmapServiceError(issue)
                except ServiceBusy:
                    pass
                await asyncio.sleep(0.12)
