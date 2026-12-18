"""将已确认的域名写入两个独立文件，供管理员审核，不触碰正在运行的服务。"""

import argparse
import re
from pathlib import Path


def site_files(domain):
    domain = domain.lower()
    labels = domain.split(".")
    if (
        len(domain) > 253
        or len(labels) < 2
        or not all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
        or labels[-1].isdigit()
        or labels[-1] in ("example", "invalid", "localhost", "test", "local")
        or ".".join(labels[-2:]) in ("example.com", "example.net", "example.org")
    ):
        raise ValueError("请填写实际域名，例如已完成备案的网站主机名，不含协议、端口或路径。")
    template = Path(__file__).with_name("Caddyfile").read_text(encoding="utf-8")
    if template.count("travel.example.com") != 1:
        raise ValueError("Caddy 文件模板异常。")
    return {
        "site.conf": f"[Service]\nEnvironment=TRAVELMIND_HOST={domain}\nEnvironment=TRAVELMIND_PORT=443\n",
        "Caddyfile": template.replace("travel.example.com", domain),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("domain")
    parser.add_argument("output", type=Path, help="一个不存在的目录")
    args = parser.parse_args()
    try:
        files = site_files(args.domain)
        args.output.mkdir(mode=0o700)
        for name, content in files.items():
            (args.output / name).write_text(content, encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("已生成待审核文件，尚未发布。请按 UPGRADE.md 配置代理并验收。")
