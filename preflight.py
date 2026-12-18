"""只读配置核对与本机运行目录检查。不会向地图或模型供应商发送请求。"""

import argparse
import os
import stat
import sys
import tomllib

import accounts
from config import CONFIG, ROOT, URL_KEYS
from coordination import coordinator


def check_settings(settings):
    server = settings.get("server", {})
    return {
        "网页只监听本机": server.get("address") == "127.0.0.1",
        "启用 CORS 防护和 XSRF 防护": server.get("enableCORS") is True
        and server.get("enableXsrfProtection") is True,
        "停用静态文件服务": server.get("enableStaticServing") is False,
        "浏览器不展示内部异常": settings.get("client", {}).get("showErrorDetails") == "none",
        "限制上传和消息大小": 0 < server.get("maxUploadSize", 999) <= 1
        and 0 < server.get("maxMessageSize", 999) <= 8,
    }


def restricted(path, mask):
    return path.exists() and not path.is_symlink() and not stat.S_IMODE(path.stat().st_mode) & mask


def verify(server=False):
    os.chdir(ROOT)
    errors = []

    def check(label, func):
        try:
            passed = bool(func())
        except Exception:
            passed = False
        print("[通过]" if passed else "[待处理]", label)
        if not passed:
            errors.append(label)

    try:
        with (ROOT / ".streamlit/config.toml").open("rb") as stream:
            settings = tomllib.load(stream)
        for label, ok in check_settings(settings).items():
            check(label, lambda ok=ok: ok)
    except Exception:
        check("检查 .streamlit/config.toml 格式", lambda: False)
    check(
        "没有 STREAMLIT_ 环境变量覆盖安全设置",
        lambda: not any(k.startswith("STREAMLIT_") for k in os.environ),
    )
    check("至少一个已启用的账号（先运行账号管理）", lambda: accounts.active_count() > 0)
    check("协调存储可读写", lambda: storage_check())
    check("并发与额度配置在有效范围内", lambda: CONFIG.limits())
    required = any(os.getenv(key) for key in ["DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY", *URL_KEYS])
    if required or server:
        check("百炼、模型配置和专属高德地址格式", lambda: online_check())
    else:
        print("[跳过] 未填写在线配置，仅检查本机离线条件。")
    if server:
        check("专用非 root 服务账号", lambda: os.name == "posix" and os.geteuid() != 0)
        check(
            "服务账号不能修改代码和配置",
            lambda: all(
                not os.access(ROOT / name, os.W_OK)
                for name in (
                    ".",
                    "app.py",
                    "accounts.py",
                    "preflight.py",
                    ".streamlit/config.toml",
                    ".env",
                )
            ),
        )
        check(".env 仅管理员和服务组可读", lambda: restricted(ROOT / ".env", 0o037))
        check(
            "账号数据目录与数据库无其他用户权限",
            lambda: (
                restricted(ROOT / ".runtime", 0o077)
                and restricted(ROOT / ".runtime/accounts.sqlite", 0o077)
            ),
        )
        check(
            "未加载额外的用户级 Streamlit 配置",
            lambda: not (accounts.DIRECTORY / ".streamlit/config.toml").exists(),
        )
    print("本机检查通过。" if not errors else f"有 {len(errors)} 项需要处理，请查阅 PILOT.md。")
    print("本检查不验证供应商余额、证书、外网防火墙或域名。")
    return 1 if errors else 0


def storage_check():
    with coordinator().lease("preflight", 5):
        return True


def online_check():
    CONFIG.check()
    return any(os.getenv(k, "").strip() for k in URL_KEYS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", action="store_true", help="Linux 服务器专用权限检查")
    sys.exit(verify(parser.parse_args().server))
