"""导入旧项目的服务设置。只读取指定字段，绝不执行旧项目的 Python 代码。"""

import ast
import re
import sys
from pathlib import Path

from dotenv import dotenv_values

from config import ROOT, URL_KEYS, SetupError, validate_url

DEFAULT_SOURCE = Path(r"D:\Travel\TravelMind\TravelMind")
FIELDS = ("DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY", "TRAVEL_MODEL_PROVIDER", "TRAVEL_MODEL")


def import_old(source, destination=ROOT):
    target = destination / ".env"
    if target.exists():
        raise SetupError("新目录已有 .env，未覆盖。修改配置后重启即可。")
    if not (source / ".env").is_file():
        raise SetupError("未找到旧项目的 .env。可将旧项目文件夹拖到 2_import.bat 上。")
    old = dotenv_values(source / ".env", encoding="utf-8-sig", interpolate=False)
    fields = {k: old[k].strip() for k in FIELDS if old.get(k)}
    if "DASHSCOPE_API_KEY" not in fields:
        raise SetupError("原 .env 缺少 DASHSCOPE_API_KEY。请使用 .env.example 手动配置。")
    url = next((old[k].strip() for k in URL_KEYS if old.get(k)), "")
    if not url:
        url = next(
            (
                v.strip()
                for v in old.values()
                if v and ".maas.aliyuncs.com/api/v1/mcps/amap-maps/mcp" in v
            ),
            "",
        )
    if not url and (source / "config.py").is_file():
        tree = ast.parse((source / "config.py").read_text(encoding="utf-8-sig"))
        urls = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value.startswith("https://")
            and "/amap-maps/mcp" in n.value
        ]
        if urls:
            url = next((v for v in urls if ".maas.aliyuncs.com" in v), urls[0])
    if url:
        fields["AMAP_MCP_URL"] = validate_url(url)
    if not all(re.fullmatch(r"[a-zA-Z0-9._~:/+=-]+", v) for v in fields.values()):
        raise SetupError("原配置包含占位文字或不支持的字符。请参考 .env.example 检查。")
    with target.open("x", encoding="utf-8") as file:
        for key, value in fields.items():
            print(f"{key}={value}", file=file)
    print("已导入", "、".join(fields), "。未显示任何密钥。")
    if ".maas.aliyuncs.com" not in url:
        print("未识别到专属地址，请检查 .env 的 AMAP_MCP_URL 是否为百炼控制台当前提供的地址。")


if __name__ == "__main__":
    try:
        import_old(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE)
    except SetupError as error:
        print(error)
        sys.exit(1)
    except (OSError, UnicodeError, SyntaxError):
        print("读取旧配置或写入新文件失败。请按 README.md 手动配置。")
        sys.exit(1)
