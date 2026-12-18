"""专用于本机的浏览器并发验收。在临时副本中运行，替换两处供应商边界，不读取真实账号。"""

import asyncio
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
# 在独立进程的临时项目中启动；业务代码没有测试开关。
SERVER = """
from datetime import datetime
from coordination import CST
import httpx
import asyncio
import json
import langchain_mcp_adapters.tools as tools
from test_reliability import draft, Gateway
import streamlit as st
from app import main

@st.cache_resource
def setup():
    tools.create_session = Gateway(datetime.now(CST).date()).session
    async def model(self, url, **kwargs):
        await asyncio.sleep(0.35)
        dates=json.loads(kwargs["json"]["messages"][-1]["content"])["dates"]
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(draft(dates))}}]})
    httpx.AsyncClient.post = model
    return True
setup()
main()
"""
CREATE = """
import accounts, sys
for i, password in enumerate(sys.stdin):
    accounts.manage("create", f"load{i}", password.strip())
"""


def clean_environment():
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            (
                "TRAVEL_",
                "AMAP_",
                "DASHSCOPE_",
                "DEEPSEEK_",
                "STREAMLIT_",
                "LANGCHAIN_",
                "LANGSMITH_",
                "MCP_",
                "BAILIAN_",
                "PYTHONPATH",
            )
        )
    }
    env.update(
        DASHSCOPE_API_KEY="test_only_local_key",
        TRAVEL_MODEL_PROVIDER="dashscope",
        AMAP_MCP_URL="https://local.test.maas.aliyuncs.com/api/v1/mcps/amap-maps/mcp",
        TRAVEL_CONCURRENCY="3",
        AMAP_INTERVAL_MS="1100",
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        NO_PROXY="127.0.0.1,localhost",
    )
    return env


async def prepare(browser, url, i, password):
    page = await browser.new_page(viewport={"width": 1250, "height": 870})
    page.set_default_timeout(30000)
    await page.goto(url)
    await page.get_by_label("账号", exact=True).fill(f"load{i}")
    await page.get_by_label("密码", exact=True).fill(password)
    await page.get_by_role("button", name="登录", exact=True).click()
    await page.get_by_text("在线规划", exact=True).click()
    city = page.get_by_label("目的地城市")
    await city.fill("合肥")
    await city.press("Enter")
    await page.get_by_text("出发前确认", exact=True).wait_for()
    return page


async def submit(page):
    t = time.monotonic()
    await page.get_by_role("button", name="开始规划").click()
    ok = page.get_by_text("包公园", exact=True)
    busy = page.get_by_text("当前在线任务较多", exact=False)
    error = page.get_by_text("请求编号 ", exact=False)
    await ok.or_(busy).or_(error).first.wait_for(timeout=75000)
    elapsed = round(time.monotonic() - t, 2)
    if await ok.is_visible():
        await page.get_by_text("¥80.01", exact=True).wait_for()
        return "ok", elapsed
    if await busy.is_visible():
        return "busy", elapsed
    return "error", elapsed


async def run_group(browser, url, count, passwords):
    pages = await asyncio.gather(*(prepare(browser, url, i, passwords[i]) for i in range(count)))
    results = await asyncio.gather(*(submit(page) for page in pages))
    durations = sorted(t for status, t in results if status == "ok")
    busy = sum(status == "busy" for status, _ in results)
    for page in pages:
        await page.get_by_role("button", name="退出登录").click()
        await page.get_by_role("button", name="登录", exact=True).wait_for()
        if await page.get_by_text("包公园", exact=True).is_visible():
            raise RuntimeError("退出后仍有行程显示。")
        await page.close()
    expectation = min(3, count)
    return {
        "并发": count,
        "成功": len(durations),
        "繁忙提示": busy,
        "异常": count - len(durations) - busy,
        "成功耗时秒": durations,
        "通过": len(durations) == expectation and busy == count - expectation,
    }


async def trial(folder):
    from playwright.async_api import async_playwright

    for name in ("assets", ".streamlit"):
        (folder / name).mkdir()
    for asset in (ROOT / "assets").iterdir():
        if asset.suffix in (".css", ".webp", ".svg"):
            shutil.copyfile(asset, folder / "assets" / asset.name)
    shutil.copyfile(ROOT / ".streamlit/config.toml", folder / ".streamlit/config.toml")
    for name in ("", "agents"):
        (folder / name).mkdir(exist_ok=True)
        for src in (ROOT / name).glob("*.py"):
            shutil.copyfile(src, folder / name / src.name)
    (folder / "trial.py").write_text(SERVER, encoding="utf-8")
    env = clean_environment()
    passwords = [secrets.token_urlsafe(24) for _ in range(6)]
    subprocess.run(
        [sys.executable, "-c", CREATE],
        input="\n".join(passwords),
        text=True,
        check=True,
        cwd=folder,
        env=env,
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "trial.py",
            "--server.headless=true",
            "--server.address=127.0.0.1",
            f"--server.port={port}",
        ],
        cwd=folder,
        env=env,
        stdout=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(timeout=1, trust_env=False) as client:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError("临时网页启动失败。")
                try:
                    if client.get(url + "/_stcore/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
            else:
                raise RuntimeError("临时网页启动超时。")
        async with async_playwright() as playwright:
            options = {}
            if os.name == "nt":
                options["channel"] = "msedge"
            elif chromium := shutil.which("chromium"):
                options["executable_path"] = chromium
            browser = await playwright.chromium.launch(headless=True, **options)
            reports = []
            try:
                for size in (1, 3, 6, 1):
                    print(f"正在测试 {size} 个同时提交的账号…", flush=True)
                    row = await run_group(browser, url, size, passwords)
                    print(row, flush=True)
                    reports.append(row)
            finally:
                await browser.close()
        events = [
            json.loads(line)
            for file in (folder / ".runtime").glob("events-*.jsonl")
            for line in file.read_text(encoding="utf-8").splitlines()
        ]
        done = [r for r in events if r["event"] == "finish"]
        counts = {k: sum(r["code"] == k for r in done) for k in ("OK", "CAPACITY")}
        passed = (
            all(r["通过"] for r in reports)
            and len(done) == 11
            and counts == {"OK": 8, "CAPACITY": 3}
            and all(r["metrics"] == {} for r in done if r["code"] == "CAPACITY")
            and all(
                r["metrics"].get("model_calls") == 1 and r["metrics"].get("map_calls", 0) > 0
                for r in done
                if r["code"] == "OK"
            )
        )
        return {
            "本机时间": datetime.now().isoformat(timespec="seconds"),
            "范围": "本机浏览器 · 模拟地图和模型 · 并发上限 3 · 地图间隔 1.1 秒",
            "各轮": reports,
            "后台计数": counts,
            "通过": passed,
        }
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    print("仅对本机新建的临时副本测试。不读取旧账号，不请求高德和模型。", flush=True)
    try:
        with tempfile.TemporaryDirectory() as temp:
            report = asyncio.run(trial(Path(temp)))
    except ImportError:
        raise SystemExit("请先安装 requirements-load.txt。") from None
    except Exception as err:
        print(
            "测试未完成，请检查 Edge 或 Chromium 是否已安装，关闭其他高占用程序再试。",
            type(err).__name__,
        )
        raise SystemExit(1) from None
    output = ROOT / ".runtime" / "load-report.json"
    output.parent.mkdir(exist_ok=True, mode=0o700)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("通过" if report["通过"] else "未达到预期", "  报告保存在 .runtime/load-report.json")
    sys.exit(0 if report["通过"] else 1)
