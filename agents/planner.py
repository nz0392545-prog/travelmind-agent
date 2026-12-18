"""规划 Agent 负责组合候选，工具由受限的专职模块执行。"""

import asyncio
import json

import httpx

from agents.specialist import Specialists
from config import CONFIG
from coordination import coordinator
from mcp_client import McpClientManager
from prompts import PLANNER_AGENT_PROMPT
from request_spec import PACE
from schedule import assemble


class ModelError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


async def complete(messages, trace):
    """显式使用 OpenAI 兼容聊天接口。关闭自动重试，不把上游报文展示给用户。"""
    opts = CONFIG.model_options()
    body = dict(model=opts["model"], messages=messages, max_tokens=opts["max_tokens"])
    body.update(opts.get("extra_body", {}))
    if len(json.dumps(body, ensure_ascii=False)) > 20000:
        raise ModelError("MODEL_INPUT_LIMIT", "模型输入过长，请缩短行程或补充说明。")
    coordinator().reserve_model(CONFIG.limits()["daily"])
    trace.counts["model_calls"] += 1
    trace.event("model_start")
    try:
        async with (
            asyncio.timeout(opts["timeout"]),
            httpx.AsyncClient(timeout=opts["timeout"]) as client,
        ):
            response = await client.post(
                opts["base_url"] + "/chat/completions",
                headers={"Authorization": "Bearer " + opts["api_key"]},
                json=body,
            )
    except (TimeoutError, httpx.TimeoutException):
        raise ModelError("MODEL_TIMEOUT", "模型响应超时，请缩短行程后重试。") from None
    except httpx.HTTPError:
        raise ModelError("MODEL_NETWORK", "模型连接失败，请检查网络。") from None
    if response.status_code != 200:
        error = {
            401: "模型密钥无效，请检查对应服务商的 Key。",
            402: "模型余额不足。",
            403: "没有所选模型的使用权限。",
            404: "未找到模型，请检查 TRAVEL_MODEL。",
            429: "模型服务限流，请稍后重试。",
            400: "请检查模型 ID、参数和输出长度限制。",
        }
        raise ModelError(
            f"MODEL_HTTP_{response.status_code}",
            error.get(response.status_code, "模型服务异常，请稍后重试。"),
        )
    try:
        data = response.json()
        usage = (data.get("usage") or {}).get("total_tokens")
        if type(usage) is int:
            trace.counts["tokens"] += usage
        trace.event("model_end")
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ModelError("MODEL_LENGTH", "模型回复达到长度上限，请缩短天数。")
        return choice["message"]["content"]
    except (ValueError, KeyError, AttributeError, IndexError, TypeError):
        raise ModelError("MODEL_RESPONSE", "模型返回格式异常。") from None


class TripPlanner:
    def __init__(self, spec, trace, searches=None):
        self.searches = searches
        self.spec, self.trace = spec, trace

    async def prepare(self):
        self.trace.say("连接百炼高德地图服务")
        tools = await McpClientManager().get_all_tools()
        self.maps = Specialists(tools, self.trace, self.searches)
        self.catalog, self.weather = await self.maps.catalog(self.spec)
        spec = self.spec
        # 仅发送选择所需的信息，不给模型传密钥、用户标识、工具脚本或原始响应。
        self.context = {
            "city": spec.city,
            "dates": spec.dates,
            "transport": spec.transport,
            "preferences": spec.preferences,
            "extra": spec.extra,
            "pace": spec.pace,
            "hotel": spec.hotel,
            "cap": spec.cap,
            "people": spec.people,
            "max_stops": PACE[spec.pace][0],
            "places": {
                k: {f: v[f] for f in ("name", "address", "location", "hours")}
                for k, v in self.catalog.items()
            },
            "weather": self.weather,
        }

    async def invoke(self, correction):
        self.trace.say("模型正在编排行程")
        content = json.dumps(dict(self.context, correction=correction), ensure_ascii=False)
        return await complete(
            [{"role": "system", "content": PLANNER_AGENT_PROMPT}, {"role": "user", "content": content}],
            self.trace,
        )

    async def finalize(self, draft):
        self.trace.say("核对地点、转场、开放时段与费用")
        return await assemble(draft, self.spec, self.maps, self.catalog, self.weather)
