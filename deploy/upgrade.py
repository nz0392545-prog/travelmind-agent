"""Ubuntu 上将手动启动的邀请版升级为回环 systemd 服务。使用系统 python3 -I 运行。"""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
APP = Path("/opt/travelmind")
UNIT = Path("/etc/systemd/system/travelmind.service")
SERVICE = "travelmind.service"
PYTHON = APP / ".venv/bin/python"


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def digest(path):
    if path.is_symlink():
        raise ValueError(f"发现符号链接，已停止 {path}")
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def manifest():
    files = json.loads((SOURCE / "deploy/changes.json").read_text(encoding="utf-8"))
    for name, hashes in files.items():
        part = Path(name)
        if (
            part.name.startswith(".")
            or part.parent not in (Path("."), Path("agents"), Path("deploy"))
            or part.suffix not in (".py", ".md", ".service")
            or not hashes["new"]
            or digest(SOURCE / part) != hashes["new"]
        ):
            raise ValueError(f"升级包文件不匹配，请重新解压 {name}")
    return files


def check_tree(files):
    for folder in (APP, APP / "agents", APP / "deploy"):
        if (
            folder.is_symlink()
            or not folder.is_dir()
            or folder.stat().st_uid != 0
            or folder.stat().st_mode & 0o022
        ):
            raise ValueError(f"请检查目录属主与权限 {folder}")
    for name, hashes in files.items():
        if digest(APP / name) not in (hashes["old"], hashes["new"]):
            raise ValueError(f"现有文件与邀请版不一致，已保留现场，请先核对 {name}")


def check_server():
    if (
        UNIT.is_symlink()
        or UNIT.exists()
        or subprocess.run(
            ["systemctl", "show", "-p", "LoadState", "--value", SERVICE],
            text=True,
            stdout=subprocess.PIPE,
        ).stdout.strip()
        != "not-found"
    ):
        raise ValueError("已配置同名服务，请先核对原有部署。此脚本只用于从手动运行版升级。")
    if UNIT.with_name(SERVICE + ".d").exists():
        raise ValueError("发现现有服务覆盖配置，请先检查。")
    run("runuser", "-u", "travelmind", "--", PYTHON, "-B", "preflight.py", "--server", cwd=APP)
    run("systemd-analyze", "verify", "--man=no", SOURCE / "deploy" / SERVICE)
    print("升级前检查通过。原有账号库、.env 和 Python 环境将保留。", flush=True)


def save_files(files, backup):
    for name in files:
        src = APP / name
        if src.exists():
            target = backup / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            run("cp", "-p", src, target)
    (backup / "saved.json").write_text(json.dumps({n: digest(backup / n) for n in files}))


def verify_backup(files, backup):
    saved = json.loads((backup / "saved.json").read_text())
    for name in files:
        if digest(backup / name) != saved[name] or digest(APP / name) not in (
            files[name]["new"],
            saved[name],
        ):
            raise ValueError(f"备份或当前代码已变化，保留现场 {name}")
    return saved


def restore_files(files, backup, saved):
    for name in files:
        if saved[name] is None:
            (APP / name).unlink(missing_ok=True)
        else:
            run("cp", "-p", backup / name, APP / name)


def install_files(files, backup):
    save_files(files, backup)
    try:
        for name in files:
            # 在同一目录原子替换，避免写入一半的文件。
            target = APP / name
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                staged = Path(folder) / "new"
                run("install", "-m", "0640", "-o", "root", "-g", "travelmind", SOURCE / name, staged)
                staged.replace(target)
        run("runuser", "-u", "travelmind", "--", PYTHON, "-B", "-c", "import app, service", cwd=APP)
        run("install", "-m", "0644", APP / "deploy" / SERVICE, UNIT)
        run("systemctl", "daemon-reload")
        run("systemctl", "start", SERVICE)
        run("systemctl", "is-active", "--quiet", SERVICE)
        run("systemctl", "enable", SERVICE)
    except (Exception, KeyboardInterrupt):
        print("升级未完成，正在回退至原手动启动版。", flush=True)
        rollback(files, backup)
        raise


def rollback(files, backup):
    saved = verify_backup(files, backup)
    if UNIT.exists():
        if digest(UNIT) != files["deploy/" + SERVICE]["new"]:
            raise ValueError("服务文件有其他改动，已停止回退。")
        run("systemctl", "disable", "--now", SERVICE)
        UNIT.unlink()
        run("systemctl", "daemon-reload")
    restore_files(files, backup, saved)
    print("已恢复原代码。请按原方式手动启动 TravelMind。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--apply", action="store_true")
    group.add_argument("--rollback", type=Path, metavar="备份目录")
    args = parser.parse_args()
    if os.geteuid() != 0 or not Path("/run/systemd/system").is_dir():
        parser.error("请在使用 systemd 的 ECS 中以 root 运行。")
    if SOURCE == APP or not SOURCE.is_relative_to("/root"):
        parser.error("请从 /root 下单独解压的升级目录运行。")
    os.umask(0o077)
    files = manifest()
    check_tree(files)
    if args.rollback:
        backup = args.rollback.resolve()
        if (
            backup.parent != Path("/root")
            or not backup.name.startswith("travelmind-backup-")
            or not (backup / "saved.json").is_file()
        ):
            parser.error("请提供本次升级打印的备份路径。")
        rollback(files, backup)
        return
    check_server()
    if args.apply:
        if subprocess.check_output(["ss", "-H", "-lnt", "sport = :8501"]).strip():
            parser.error("8501 已被占用。请先在原运行窗口按 Ctrl+C 停止前台服务。")
        backup = Path(tempfile.mkdtemp(dir="/root", prefix="travelmind-backup-"))
        print(f"原代码备份目录 {backup}", flush=True)
        install_files(files, backup)
        print("TravelMind 已通过本机健康检查并启用开机自启。继续用原 SSH 隧道访问。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"操作未完成。{error}") from None
