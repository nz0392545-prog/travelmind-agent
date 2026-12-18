"""固定样例用于观察一次错误和一次修正，不访问任何外部服务。"""

import json
from datetime import timedelta

from trip_check import trip_days


class DemoPlanner:
    def __init__(self, start, end):
        self.start = start
        self.end = end
        self.calls = 0

    async def invoke(self, request):
        self.calls += 1
        count = trip_days(self.start, self.end)
        places = [("西湖", "断桥残雪"), ("运河", "拱宸桥"), ("西溪", "湿地公园")]
        days = []
        for i in range(count):
            area, spot = places[i % len(places)]
            days.append(
                {
                    "date": (self.start + timedelta(days=i)).isoformat(),
                    "description": f"{area}漫步",
                    "transportation": "公共交通及步行",
                    "transport_cost": 20,
                    "hotel": {"name": "示例酒店", "estimated_cost": 300} if i < count - 1 else {},
                    "attractions": [{"name": spot, "visit_duration": 90, "ticket_price": 0}],
                    "meals": [{"type": "lunch", "name": "示例午餐", "estimated_cost": 50}],
                }
            )
        total = 300 * (count - 1) + 70 * count
        return json.dumps(
            {
                "city": "杭州（离线示例）",
                "start_date": self.start.isoformat(),
                "end_date": self.end.isoformat(),
                "days": days,
                "overall_suggestions": "模拟行程与价格仅用于测试校验流程。",
                "budget": {
                    "total_attractions": 0,
                    "total_hotels": 300 * (count - 1),
                    "total_meals": 50 * count,
                    "total_transportation": 20 * count,
                    "total": total + 100 if self.calls == 1 else total,
                },
            },
            ensure_ascii=False,
        )
