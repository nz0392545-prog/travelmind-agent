"""单机邀请制账号。只有在服务器本机运行此文件的管理员能增改账号。"""

import getpass
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import warnings
from contextlib import closing, contextmanager
from dataclasses import dataclass
from uuid import uuid4

from config import ROOT

DIRECTORY = ROOT / ".runtime"
IDLE = 30 * 60
ABSOLUTE = 8 * 3600
_HASH_SLOTS = threading.BoundedSemaphore(3)
_DUMMY = secrets.token_bytes(32)


class TemporarilyBusy(Exception):
    pass


@dataclass(frozen=True)
class Login:
    uid: str
    name: str
    version: str
    started: float
    last: float


def username(value):
    value = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,31}", value):
        raise ValueError("账号限 3 到 32 位英文字母、数字、下划线或短横线，开头需为字母或数字。")
    return value


def derive(password, salt):
    # scrypt，约 32 MiB 工作内存，独立随机盐。修改参数须迁移已有密码。
    return hashlib.scrypt(
        password.encode(), salt=salt, n=32768, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024
    )


@contextmanager
def connection():
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(DIRECTORY / "accounts.sqlite", timeout=3)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS users (
            name TEXT PRIMARY KEY, uid TEXT UNIQUE NOT NULL, salt BLOB NOT NULL,
            digest BLOB NOT NULL, version TEXT NOT NULL, active INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS attempts (
            bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, until REAL NOT NULL)""")
        yield db


def active_count():
    with connection() as db:
        return db.execute("SELECT count(*) FROM users WHERE active=1").fetchone()[0]


def manage(action, name, password=None):
    name = username(name)
    if action not in ("create", "reset", "disable"):
        raise ValueError("请选择创建、重置或停用账号。")
    version = uuid4().hex
    if action != "disable":
        if (
            not password
            or not 15 <= len(password) <= 128
            or len(password.strip()) < 15
            or len(set(password)) < 6
        ):
            raise ValueError("请使用 15 到 128 位的独立长密码，避免重复字符和首尾空格。")
        salt = secrets.token_bytes(16)
        digest = derive(password, salt)
    with connection() as db:
        if action == "create":
            try:
                db.execute(
                    "INSERT INTO users VALUES(?,?,?,?,?,1)", (name, uuid4().hex, salt, digest, version)
                )
            except sqlite3.IntegrityError:
                raise ValueError("账号已存在，请使用重置功能。") from None
        elif action == "reset":
            if not db.execute(
                "UPDATE users SET salt=?,digest=?,version=?,active=1 WHERE name=?",
                (salt, digest, version, name),
            ).rowcount:
                raise ValueError("没有这个账号。")
        elif not db.execute(
            "UPDATE users SET active=0,version=? WHERE name=?", (version, name)
        ).rowcount:
            raise ValueError("没有这个账号。")
        db.execute("DELETE FROM attempts WHERE bucket=?", (bucket(name),))


def bucket(name):
    return hashlib.sha256(name.encode()).hexdigest()


def authenticate(name, password):
    """登录窗口按账号和整机计数。密码计算在事务外进行，限制并行内存占用。"""
    try:
        name = username(name)
    except ValueError:
        return None
    if not 1 <= len(password) <= 128:
        return None
    if not _HASH_SLOTS.acquire(timeout=2):
        raise TemporarilyBusy
    try:
        with connection() as db:
            now = time.time()
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM attempts WHERE until<=?", (now,))
            locked = False
            for key, seconds, limit in (("global", 60, 40), (bucket(name), 300, 5)):
                db.execute(
                    """INSERT INTO attempts VALUES (?,1,?)
                    ON CONFLICT(bucket) DO UPDATE SET count=count+1""",
                    (key, now + seconds),
                )
                if db.execute("SELECT count FROM attempts WHERE bucket=?", (key,)).fetchone()[0] > limit:
                    locked = True
                    break
            row = db.execute(
                "SELECT salt,digest,uid,version FROM users WHERE name=? AND active=1", (name,)
            ).fetchone()
        if locked:
            raise TemporarilyBusy
        salt, digest, uid, version = row or (_DUMMY[:16], _DUMMY, "", "")
        matched = hmac.compare_digest(derive(password, salt), digest)
        if not matched or not uid:
            return None
        with connection() as db:
            db.execute("DELETE FROM attempts WHERE bucket=?", (bucket(name),))
        t = time.monotonic()
        return validate(Login(uid, name, version, t, t))
    finally:
        _HASH_SLOTS.release()


def validate(login):
    if not isinstance(login, Login):
        return None
    now = time.monotonic()
    if not (0 <= now - login.last < IDLE and 0 <= now - login.started < ABSOLUTE):
        return None
    with connection() as db:
        found = db.execute(
            "SELECT 1 FROM users WHERE uid=? AND name=? AND version=? AND active=1",
            (login.uid, login.name, login.version),
        ).fetchone()
    return Login(login.uid, login.name, login.version, login.started, now) if found else None


def console():
    print("TravelMind 账号管理  ·  仅操作本目录中的本机账号")
    print("1  创建账号     2  重置密码并启用账号     3  停用账号     4  列出账号")
    choice = input("请输入序号并按回车 > ").strip()
    if choice == "4":
        with connection() as db:
            for name, active in db.execute("SELECT name,active FROM users ORDER BY name"):
                print(name, "可用" if active else "停用")
        return
    action = {"1": "create", "2": "reset", "3": "disable"}.get(choice)
    if not action:
        raise ValueError("序号无效，未操作。")
    name = username(input("账号名（例如 demo01）> "))
    password = None
    if action != "create" and input(f"确认修改 {name} 请输入 YES > ") != "YES":
        raise ValueError("已取消。")
    if action != "disable":
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("新密码（15 到 128 位，输入时不显示）> ")
        if password != getpass.getpass("再输入一次 > "):
            raise ValueError("两次密码不同。")
    manage(action, name, password)
    print("操作成功。网页登录使用此账号。重置或停用后，旧会话下次交互需重新登录。")


if __name__ == "__main__":
    if os.name == "posix":
        os.umask(0o077)
    try:
        console()
    except ValueError as e:
        raise SystemExit(str(e)) from None
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        raise SystemExit("操作取消。请在本机命令行中交互操作。") from None
    except (OSError, sqlite3.Error):
        raise SystemExit("无法访问账号库，请检查 .runtime 目录权限。") from None
