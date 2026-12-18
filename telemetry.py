"""只写白名单事件。日志不记录原始异常、行程、用户输入、地址、请求头或工具返回。"""

import json
import logging
import os
import re
import threading
import time
from collections import Counter
from contextvars import ContextVar
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from uuid import uuid4

LOG_DIR = Path(__file__).resolve().parent / ".runtime"
CURRENT = ContextVar("travel_trace", default=None)
_LOCK = threading.Lock()


def _logger():
    log = logging.getLogger("travelmind.audit." + str(os.getpid()))
    with _LOCK:
        if not log.handlers:
            LOG_DIR.mkdir(mode=0o700, exist_ok=True)
            handler = RotatingFileHandler(
                LOG_DIR / f"events-{os.getpid()}.jsonl", maxBytes=2**20, backupCount=2, encoding="utf-8"
            )
            log.addHandler(handler)
            log.propagate = False
            log.setLevel(logging.INFO)
    return log


class Trace:
    def __init__(self, mode, report=None):
        self.id = uuid4().hex[:12]
        self.mode = mode
        self.started = time.monotonic()
        self.counts = Counter()
        self.lines = []
        self.report = report
        self.logging_ok = True

    def say(self, line):
        self.lines.append(line)
        if self.report:
            self.report(line)

    def event(self, event, code="OK", tool=""):
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "id": self.id,
            "mode": self.mode,
            "event": event,
            "ms": round((time.monotonic() - self.started) * 1000),
            "code": code if re.fullmatch("[A-Z0-9_]{1,64}", code) else "UNKNOWN",
            "tool": tool,
            "metrics": dict(self.counts),
        }
        try:
            _logger().info(json.dumps(record, separators=(",", ":")))
        except OSError:
            self.logging_ok = False

    def summary(self):
        return dict(
            id=self.id,
            ms=round((time.monotonic() - self.started) * 1000),
            counts=dict(self.counts),
            lines=list(self.lines),
            logging_ok=self.logging_ok,
        )


def performance(completed):
    """缓存命中和限额拒绝单独统计，避免拉低新规划的耗时。"""
    successful = [r for r in completed if r["code"] == "OK"]
    durations = sorted(r["ms"] for r in successful)
    size = len(completed)

    def percentile(p):
        return durations[(p * len(durations) - 1) // 100] if durations else None

    def retried(row):
        metrics = row["metrics"]
        return metrics.get("map_retries") or metrics.get("discovery_retries")

    return {
        "提交": size,
        "成功": len(successful),
        "成功率%": round(100 * len(successful) / size, 2) if size else None,
        "成功P50毫秒": percentile(50),
        "成功P95毫秒": percentile(95),
        "含地图重试": sum(1 for r in completed if retried(r)),
        "重试后返回行程": sum(1 for r in successful if retried(r)),
        "含未完成地图查询的行程": sum(1 for r in successful if r["metrics"].get("partial")),
    }


def aggregate(records):
    completed = [r for r in records if r.get("event") == "finish" and r.get("mode") == "online"]
    failures = Counter(r["code"] for r in completed if r["code"] != "OK")
    durations = sorted(r["ms"] for r in completed)
    metrics = Counter()
    for row in completed:
        metrics.update(row["metrics"])
    fresh = [
        r
        for r in completed
        if not r["metrics"].get("plan_reused") and r["code"] not in ("CAPACITY", "INPUT", "CONFIG")
    ]
    return {
        "新规划（排除复用、限额、输入和配置错误）": performance(fresh),
        "在线提交": len(completed),
        "成功": len(completed) - sum(failures.values()),
        "失败分布": dict(failures),
        "P95毫秒": durations[(95 * len(durations) - 1) // 100] if durations else 0,
        "累计计数": dict(metrics),
    }


if __name__ == "__main__":
    rows = []
    for path in LOG_DIR.glob("events-*.jsonl*"):
        with path.open(encoding="utf-8") as file:
            for line in file:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    print(json.dumps(aggregate(rows), ensure_ascii=False, indent=2))
