"""网页与在线命令行共用的规划入口。"""

import asyncio
import logging
import time
from datetime import datetime
from uuid import uuid4

from agents.planner import ModelError, TripPlanner
from amap_limits import AmapServiceError, amap_failure_message, amap_planning_scope
from config import CONFIG, SetupError
from coordination import CST, ServiceBusy, StoreDown, coordinator
from demo import DemoPlanner
from harness import run_with_replan
from request_spec import InputError
from telemetry import CURRENT, Trace

# 避免第三方库以 INFO 级别打印带工作空间地址的 HTTP 请求。
for source in ("httpx", "httpcore", "mcp.client", "langchain_mcp_adapters"):
    logging.getLogger(source).setLevel(logging.CRITICAL)


class PlanningFailed(RuntimeError):
    def __init__(self, message, code, trace):
        super().__init__(message)
        self.code, self.trace = code, trace.summary()


def classify(exc):
    if isinstance(exc, AmapServiceError):
        return exc.issue.code, amap_failure_message(exc)
    if isinstance(exc, ModelError):
        return exc.code, str(exc)
    if isinstance(exc, TimeoutError):
        return "PLAN_TIMEOUT", "本次规划超过总时限，请减少天数或稍后再试。"
    for cls, code in (
        (SetupError, "CONFIG"),
        (InputError, "INPUT"),
        (ServiceBusy, "CAPACITY"),
        (StoreDown, "COORDINATION"),
    ):
        if isinstance(exc, cls):
            return code, str(exc)
    from harness import ValidationFailure

    if isinstance(exc, ValidationFailure):
        return "VALIDATION", "行程未通过校验。" + str(exc)
    return "INTERNAL", "规划服务出现异常，请保留请求编号以便排查。"


async def execute(spec, offline, state, report=None, force=False):
    trace = Trace("offline" if offline else "online", report)
    token = CURRENT.set(trace)
    trace.event("start")
    code = "OK"
    try:
        spec = spec.validated(datetime.now(CST).date())
        if offline and spec.city != "杭州":
            raise InputError("离线演示仅提供杭州示例。")
        if offline:
            plan = await run_with_replan(
                DemoPlanner(spec.start, spec.end), "杭州", spec.start, spec.end, trace.say
            )
        else:
            CONFIG.check()
            cached = state.get("last_online")
            if (
                cached
                and not force
                and cached[0] == spec.fingerprint()
                and 0 <= time.monotonic() - cached[1] < 300
            ):
                trace.counts["plan_reused"] += 1
                trace.say("复用本会话 5 分钟内的相同计划，未重新请求地图或模型")
                plan = cached[2]
            else:
                session = state.setdefault("client_id", uuid4().hex)
                with coordinator().admission(session, CONFIG.limits()["workers"], CONFIG.deadline):
                    async with asyncio.timeout(CONFIG.deadline):
                        with amap_planning_scope(CONFIG.deadline):
                            coordinator().check_model_budget(CONFIG.limits()["daily"])
                            fingerprint = (session, spec.fingerprint())
                            previous = state.get("pending_searches")
                            if (
                                force
                                or not previous
                                or previous[0] != fingerprint
                                or not 0 <= time.monotonic() - previous[1] < 300
                            ):
                                state["pending_searches"] = (fingerprint, time.monotonic(), {})
                            planner = TripPlanner(spec, trace, state["pending_searches"][2])
                            await planner.prepare()
                            plan = await run_with_replan(
                                planner,
                                "",
                                spec.start,
                                spec.end,
                                trace.say,
                                finalize=planner.finalize,
                                attempts=2,
                            )
                state.pop("pending_searches", None)
                state["last_online"] = (spec.fingerprint(), time.monotonic(), plan)
        return plan, trace.summary()
    except asyncio.CancelledError:
        code = "CANCELLED"
        raise
    except Exception as exc:
        code, message = classify(exc)
        trace.event("failed", code)
        raise PlanningFailed(message, code, trace) from None
    finally:
        trace.event("finish", code)
        CURRENT.reset(token)
