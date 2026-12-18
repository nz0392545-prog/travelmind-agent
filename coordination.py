"""单机多进程用 SQLite，多机可共用 Redis。仅保存随机令牌、计数和冷却时间。"""

import os
import re
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from uuid import uuid4

from config import CONFIG, ROOT, SetupError

CST = timezone(timedelta(hours=8))


class ServiceBusy(RuntimeError):
    pass


class StoreDown(RuntimeError):
    pass


class LocalStore:
    def __init__(self, path):
        self.path = path
        self._writer = threading.Lock()
        with closing(sqlite3.connect(path, timeout=2)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS limits (name TEXT PRIMARY KEY, val TEXT, until REAL)")

    @contextmanager
    def transaction(self):
        # 单进程的多个 Streamlit 线程先排短队，跨进程再由 SQLite 协调。
        with self._writer, closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM limits WHERE until<=?", (time.time(),))
            yield db

    def claim(self, key, value, ttl):
        with self.transaction() as db:
            return (
                db.execute(
                    "INSERT OR IGNORE INTO limits VALUES (?, ?, ?)", (key, value, time.time() + ttl)
                ).rowcount
                == 1
            )

    def release(self, key, token):
        with self.transaction() as db:
            db.execute("DELETE FROM limits WHERE name=? AND val=?", (key, token))

    def get(self, key):
        with closing(sqlite3.connect(self.path, timeout=3)) as db:
            row = db.execute(
                "SELECT val FROM limits WHERE name=? AND until>?", (key, time.time())
            ).fetchone()
            return row[0] if row else None

    def increment(self, key, ttl):
        with self.transaction() as db:
            db.execute(
                "INSERT INTO limits VALUES (?, '1', ?) ON CONFLICT(name) DO UPDATE SET val=val+1",
                (key, time.time() + ttl),
            )
            return int(db.execute("SELECT val FROM limits WHERE name=?", (key,)).fetchone()[0])


class RedisStore:
    def __init__(self, url):
        from redis import Redis
        from redis.backoff import NoBackoff
        from redis.retry import Retry

        self.db = Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=0.6,
            socket_connect_timeout=0.6,
            retry=Retry(NoBackoff(), 0),
        )

    def claim(self, key, value, ttl):
        return bool(self.db.set(key, value, px=max(1, round(ttl * 1000)), nx=True))

    def release(self, key, token):
        self.db.eval(
            "if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) end",
            1,
            key,
            token,
        )

    def get(self, key):
        return self.db.get(key)

    def increment(self, key, ttl):
        return self.db.eval(
            """
            local n = redis.call('incr', KEYS[1])
            if n == 1 then redis.call('expire', KEYS[1], ARGV[1]) end
            return n
        """,
            1,
            key,
            ttl,
        )


class Coordinator:
    def __init__(self, store, namespace):
        if not re.fullmatch("[a-zA-Z0-9_-]{1,50}", namespace):
            raise SetupError("请检查 TRAVEL_NAMESPACE 的格式。")
        self.store, self.prefix = store, namespace + ":"

    def op(self, method, key, *args):
        try:
            return getattr(self.store, method)(self.prefix + key, *args)
        except Exception:
            raise StoreDown("协调服务暂不可用，在线请求已暂停。请检查 Redis 或目录写入权限。") from None

    @contextmanager
    def lease(self, key, ttl, capacity=1):
        token = uuid4().hex
        for index in range(capacity):
            slot = f"{key}:{index}"
            if self.op("claim", slot, token, ttl):
                break
        else:
            raise ServiceBusy("当前在线任务较多或已提交，请稍后再试。")
        try:
            yield
        finally:
            try:
                self.op("release", slot, token)
            except StoreDown:
                pass  # 租约自动过期，保留原始结果或异常

    @contextmanager
    def admission(self, session, capacity, deadline):
        with (
            self.lease("session:" + session, deadline + 15),
            self.lease("plans", deadline + 15, capacity),
        ):
            if self.op("increment", "click:" + session, 60) > 5:
                raise ServiceBusy("本账号一分钟内已提交 5 次，请稍后再试。")
            day = datetime.now(CST).date().isoformat()
            maximum = CONFIG.limits()["per_account"]
            if self.op("increment", f"plans-day:{session}:{day}", 172800) > maximum:
                raise ServiceBusy("本账号今日在线任务已达到上限。可使用离线演示或联系管理员。")
            yield

    def check_model_budget(self, daily):
        key = "model:" + datetime.now(CST).date().isoformat()
        if int(self.op("get", key) or 0) >= daily:
            raise ServiceBusy("项目设置的每日模型调用上限已到，请检查用量。")

    def reserve_model(self, daily):
        key = "model:" + datetime.now(CST).date().isoformat()
        if self.op("increment", key, 172800) > daily:
            raise ServiceBusy("项目设置的每日模型调用上限已到，请检查用量。")


@lru_cache(maxsize=1)
def coordinator():
    url = os.getenv("TRAVEL_REDIS_URL", "").strip()
    try:
        if url:
            store = RedisStore(url)
        else:
            directory = ROOT / ".runtime"
            directory.mkdir(mode=0o700, exist_ok=True)
            store = LocalStore(directory / "control.sqlite")
    except Exception:
        raise StoreDown("协调服务初始化失败，请检查目录权限或 Redis 依赖与配置。") from None
    return Coordinator(store, os.getenv("TRAVEL_NAMESPACE", "travelmind"))
