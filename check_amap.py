"""TravelMind 高德单项检查。放在 mcp_client.py 旁边，用 py -3.12 check_amap.py 运行。"""

import asyncio
import json
import logging
from pathlib import Path


def diagnose(data):
    """只返回简短的判定信息，避免输出地址、请求头和密钥。"""
    text = str(data)
    if "USER_DAILY_QUERY_OVER_LIMIT" in text:
        print("日额度已用完（USER_DAILY_QUERY_OVER_LIMIT）。请等额度恢复后再试。")
        return 2
    for code in (
        "USER_QPS_HAS_EXCEEDED_THE_LIMIT",
        "INVALID_USER_KEY",
        "SERVICE_NOT_AVAILABLE",
        "INVALID_USER_SCODE",
        "INVALID_PARAMS",
    ):
        if code in text:
            print(f"地图返回错误 {code}。")
            return 3
    if isinstance(data, BaseException):
        print(f"检查失败（{type(data).__name__}）。请保留上方的阶段和工具名。")
        return 3
    if any(word in text for word in ("调用失败", "错误", '"status": "0"', "'status': '0'")):
        print("地图返回错误，未确认搜索成功。")
        return 3
    if has_lake(data):
        print("景点搜索通过，返回了名称含“西湖”的地点。")
        return 0
    print("已收到响应，但未识别到西湖地点。暂时无法确认搜索成功。")
    return 4


def has_lake(value):
    # 兼容直接返回的 JSON 和 MCP 的嵌套文本块。
    if isinstance(value, str):
        try:
            return has_lake(json.loads(value))
        except ValueError:
            return False
    if isinstance(value, list):
        return any(has_lake(item) for item in value)
    if isinstance(value, dict):
        if str(value.get("status")) == "0" or value.get("isError"):
            return False
        if "西湖" in str(value.get("name", "")):
            return True
        return any(has_lake(item) for item in value.values())
    return False


async def probe():
    root = Path(__file__).resolve().parent
    if not (root / "mcp_client.py").is_file():
        print("请把 check_amap.py 放到 TravelMind 中与 mcp_client.py 相同的文件夹。")
        return 1
    print("正在读取 TravelMind 的地图工具列表……")
    from mcp_client import McpClientManager

    tools = await McpClientManager().get_all_tools()
    candidates = [t for t in tools if t.name.endswith("maps_text_search")]
    if len(candidates) != 1:
        print("没有找到唯一的 maps_text_search，未发起地点搜索。")
        print("可用工具名", [t.name for t in tools])
        return 1
    tool = candidates[0]
    print(f"当前工具 {tool.name}，检查杭州西湖搜索。短时限流或超时时最多重试一次。")
    from langsmith import tracing_context

    with tracing_context(enabled=False):
        reply = await tool.ainvoke(
            {
                "type": "tool_call",
                "name": tool.name,
                "id": "check",
                "args": {"keywords": "西湖", "city": "杭州"},
            }
        )
    return diagnose((reply.artifact or {}).get("structured_content") or reply.content)


def main():
    logging.disable(logging.CRITICAL)
    try:
        return asyncio.run(asyncio.wait_for(probe(), timeout=45))
    except ModuleNotFoundError as exc:
        print(f"当前 Python 缺少模块 {exc.name}，请先运行安装脚本。")
        return 1
    except TimeoutError:
        print("检查超时，未判断额度状态。")
        return 1
    except Exception as error:
        from config import SetupError
        from coordination import StoreDown

        if isinstance(error, (SetupError, StoreDown)):
            print(error)
            return 1
        from amap_limits import amap_failure_message

        message = amap_failure_message(error)
        if message:
            print(message)
            return 2 if "USER_DAILY_QUERY_OVER_LIMIT" in message else 3
        return diagnose(error)


if __name__ == "__main__":
    raise SystemExit(main())
