"""可选的共享协调验证。仅在配置 Redis 的部署环境运行。"""

import os
from uuid import uuid4

from coordination import Coordinator, RedisStore, ServiceBusy


def verify(url):
    namespace = "tm_test_" + uuid4().hex
    one, two = [Coordinator(RedisStore(url), namespace) for _ in range(2)]
    with one.lease("test", 10):
        try:
            with two.lease("test", 10):
                raise RuntimeError("并发限制未生效")
        except ServiceBusy:
            pass
    with two.lease("test", 10):
        if one.op("increment", "counter", 10) != 1 or two.op("increment", "counter", 10) != 2:
            raise RuntimeError("计数错误")
    print("两条连接的租约互斥、释放与共享计数通过。")


if __name__ == "__main__":
    if not os.getenv("TRAVEL_REDIS_URL"):
        raise SystemExit("当前未启用 Redis。单机版本无需此项测试。")
    try:
        verify(os.environ["TRAVEL_REDIS_URL"])
    except Exception:
        raise SystemExit("共享协调检查失败。请检查 Redis 依赖、连接权限和服务状态。") from None
